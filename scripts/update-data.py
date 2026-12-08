#!/usr/bin/env python3
"""Fetch Japan Post KEN_ALL (UTF-8 edition) and rebuild the vendored JSON.

Shared by manual runs and the GitHub Actions workflow
(.github/workflows/update-data.yml) so both paths use one implementation.

Source: 日本郵便「郵便番号データダウンロード」
  https://www.post.japanpost.jp/zipcode/download.html
  -> 住所の郵便番号（1レコード1行、UTF-8形式） utf_ken_all.zip
The UTF-8 edition is one record per line (no split records) and its kana
fields are already full-width, so no continuation-row merging or kana
conversion is needed. Display fields are written out verbatim (no NFKC:
it would rewrite full-width parentheses in town names).

Outputs (under data/):
  data/zip/<zip3>.json   { "<zip7>": [[pref, city, town, prefKana, cityKana, townKana], ...] }
  data/pref/<pp>.json    [[zip7, pref, city, town, prefKana, cityKana, townKana], ...]  (pp = JIS pref code)
  data/prefs.json        [[pp, prefName, prefKana], ...]
  data/cities.json       [[pp, prefName, cityName, cityKana], ...]
  data/meta.json         {source, source_url, data_date, data_label, generated, generated_label, records}

Safety: the new dataset is parsed and validated COMPLETELY (including a
record-count sanity check against the previous meta.json) and written to
data/.staging/ first; only then is it swapped into place. A truncated or
corrupt download therefore never deletes or shrinks the live dataset.

Stdlib only. Run: python3 scripts/update-data.py
"""
import csv
import io
import json
import os
import shutil
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"

URLS = [
    # Current location (site restructured; /zipcode/dl/ now redirects here)
    "https://www.post.japanpost.jp/service/search/zipcode/download/utf/zip/utf_ken_all.zip",
    # Legacy location, kept as a fallback
    "https://www.post.japanpost.jp/zipcode/dl/utf/zip/utf_ken_all.zip",
]
UA = {"User-Agent": "Mozilla/5.0 (compatible; postal-search-update/1.0)"}


def fetch():
    last_err = None
    for url in URLS:
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read(), r.headers.get("Last-Modified"), url
        except Exception as e:  # noqa: BLE001 - try the next URL
            last_err = e
            print(f"fetch failed: {url}: {e}", file=sys.stderr)
    raise SystemExit(f"could not download KEN_ALL from any URL: {last_err}")


def jp_label(d: datetime) -> str:
    return f"{d.year}年{d.month}月{d.day}日"


MIN_RECORDS = 100_000  # KEN_ALL has ~124k rows; far below this means a bad source


def validate(records):
    """Abort (before anything on disk is touched) if the parsed dataset
    looks truncated or the source format changed."""
    if len(records) < MIN_RECORDS:
        raise SystemExit(
            f"only {len(records)} records parsed (< {MIN_RECORDS}) — "
            "source looks truncated or its format changed; existing data left untouched")
    prev_meta = DATA_DIR / "meta.json"
    if prev_meta.exists():
        try:
            prev = json.loads(prev_meta.read_text(encoding="utf-8"))["records"]
        except Exception:  # noqa: BLE001 - unreadable meta: absolute floor already applied
            prev = None
        if prev and len(records) < prev * 0.9:
            raise SystemExit(
                f"record count dropped from {prev} to {len(records)} (>10%) — "
                "refusing to shrink the dataset; existing data left untouched")


def swap_into_place(staging: Path):
    """Replace data/{zip,pref} and the top-level JSON files with the staged
    copies. Directories are swapped via rename so a crash mid-swap cannot
    leave a half-written directory behind."""
    for sub in ("zip", "pref"):
        new, cur, old = staging / sub, DATA_DIR / sub, DATA_DIR / f".old-{sub}"
        shutil.rmtree(old, ignore_errors=True)
        if cur.exists():
            os.replace(cur, old)
        os.replace(new, cur)
        shutil.rmtree(old, ignore_errors=True)
    for name in ("prefs.json", "cities.json", "meta.json"):
        os.replace(staging / name, DATA_DIR / name)


def main():
    blob, last_modified, used_url = fetch()
    zf = zipfile.ZipFile(io.BytesIO(blob))
    names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
    if not names:
        raise SystemExit("no CSV inside the downloaded zip")
    ken_all = [n for n in names if "ken_all" in n.lower()]
    if len(ken_all) == 1:
        names = ken_all
    elif len(names) > 1:
        raise SystemExit(f"multiple CSVs in zip and no unique ken_all file: {names}")
    text = zf.read(names[0]).decode("utf-8-sig")

    records = []  # [zip7, pref, city, town, prefKana, cityKana, townKana, pp]
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 9:
            continue
        jis, zip7 = row[0].strip(), row[2].strip()
        if len(zip7) != 7 or not zip7.isdigit():
            continue
        pref_kana, city_kana, town_kana = (row[3].strip(), row[4].strip(), row[5].strip())
        pref, city, town = row[6].strip(), row[7].strip(), row[8].strip()
        records.append([zip7, pref, city, town, pref_kana, city_kana, town_kana, jis[:2]])
    records.sort(key=lambda r: r[0])
    validate(records)  # nothing on disk has been modified yet

    # Build every output under data/.staging/ first.
    staging = DATA_DIR / ".staging"
    shutil.rmtree(staging, ignore_errors=True)
    (staging / "zip").mkdir(parents=True)
    (staging / "pref").mkdir(parents=True)
    try:
        buckets = {}
        for r in records:
            buckets.setdefault(r[0][:3], {}).setdefault(r[0], []).append(r[1:7])
        for ddd, mapping in buckets.items():
            (staging / "zip" / f"{ddd}.json").write_text(
                json.dumps(mapping, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        by_pref = {}
        for r in records:
            by_pref.setdefault(r[7], []).append(r[:7])
        prefs, cities, seen_cities = [], [], set()
        for pp in sorted(by_pref):
            rows = by_pref[pp]
            (staging / "pref" / f"{pp}.json").write_text(
                json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            prefs.append([pp, rows[0][1], rows[0][4]])
            for r in rows:
                key = (pp, r[2])
                if key not in seen_cities:
                    seen_cities.add(key)
                    cities.append([pp, r[1], r[2], r[5]])
        (staging / "prefs.json").write_text(
            json.dumps(prefs, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        (staging / "cities.json").write_text(
            json.dumps(cities, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        if last_modified:
            dt = parsedate_to_datetime(last_modified)
            data_date, data_label = dt.strftime("%Y-%m-%d"), jp_label(dt)
        else:
            data_date = data_label = "不明"
        now = datetime.now(timezone.utc)
        generated, generated_label = now.strftime("%Y-%m-%d"), jp_label(now)
        # Keep the previous generated date when the dataset itself is
        # unchanged, so no-op monthly runs produce no commit.
        prev_meta_path = DATA_DIR / "meta.json"
        if prev_meta_path.exists():
            try:
                prev_meta = json.loads(prev_meta_path.read_text(encoding="utf-8"))
                if (prev_meta.get("records") == len(records)
                        and prev_meta.get("data_date") == data_date):
                    prev_pair = (prev_meta["generated"], prev_meta["generated_label"])
                    generated, generated_label = prev_pair
            except Exception:  # noqa: BLE001 - unreadable meta: fall back to today
                pass
        meta = {
            "source": "日本郵便 郵便番号データ（KEN_ALL・UTF-8版）",
            "source_url": used_url,
            "data_date": data_date,
            "data_label": data_label,
            "generated": generated,
            "generated_label": generated_label,
            "records": len(records),
        }
        (staging / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    swap_into_place(staging)
    shutil.rmtree(staging, ignore_errors=True)
    print(f"records={len(records)} zip_files={len(buckets)} pref_files={len(by_pref)} "
          f"data_date={data_date} url={used_url}")


if __name__ == "__main__":
    main()
