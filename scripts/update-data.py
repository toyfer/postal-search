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

Stdlib only. Run: python3 scripts/update-data.py
"""
import csv
import io
import json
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


def main():
    blob, last_modified, used_url = fetch()
    zf = zipfile.ZipFile(io.BytesIO(blob))
    names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
    if not names:
        raise SystemExit("no CSV inside the downloaded zip")
    text = zf.read(names[0]).decode("utf-8")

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
    if not records:
        raise SystemExit("parsed 0 records — source format may have changed")

    # data/zip/<ddd>.json
    zip_dir = DATA_DIR / "zip"
    zip_dir.mkdir(parents=True, exist_ok=True)
    for old in zip_dir.glob("*.json"):
        old.unlink()
    buckets = {}
    for r in records:
        buckets.setdefault(r[0][:3], {}).setdefault(r[0], []).append(r[1:7])
    for ddd, mapping in buckets.items():
        (zip_dir / f"{ddd}.json").write_text(
            json.dumps(mapping, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # data/pref/<pp>.json + prefs/cities indexes
    pref_dir = DATA_DIR / "pref"
    pref_dir.mkdir(parents=True, exist_ok=True)
    for old in pref_dir.glob("*.json"):
        old.unlink()
    by_pref = {}
    for r in records:
        by_pref.setdefault(r[7], []).append(r[:7])
    prefs, cities, seen_cities = [], [], set()
    for pp in sorted(by_pref):
        rows = by_pref[pp]
        (pref_dir / f"{pp}.json").write_text(
            json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        prefs.append([pp, rows[0][1], rows[0][4]])
        for r in rows:
            key = (pp, r[2])
            if key not in seen_cities:
                seen_cities.add(key)
                cities.append([pp, r[1], r[2], r[5]])
    (DATA_DIR / "prefs.json").write_text(
        json.dumps(prefs, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (DATA_DIR / "cities.json").write_text(
        json.dumps(cities, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # meta
    if last_modified:
        dt = parsedate_to_datetime(last_modified)
        data_date, data_label = dt.strftime("%Y-%m-%d"), jp_label(dt)
    else:
        data_date = data_label = "不明"
    now = datetime.now(timezone.utc)
    meta = {
        "source": "日本郵便 郵便番号データ（KEN_ALL・UTF-8版）",
        "source_url": used_url,
        "data_date": data_date,
        "data_label": data_label,
        "generated": now.strftime("%Y-%m-%d"),
        "generated_label": jp_label(now),
        "records": len(records),
    }
    (DATA_DIR / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"records={len(records)} zip_files={len(buckets)} pref_files={len(by_pref)} "
          f"data_date={data_date} url={used_url}")


if __name__ == "__main__":
    main()
