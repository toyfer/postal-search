"use strict";

/* 郵便番号検索：静的サイト。データは日本郵便 KEN_ALL（UTF-8版）から生成した
   同梱 JSON（scripts/update-data.py が生成）。
   - 郵便番号検索: data/zip/<上3桁>.json を引く
   - 住所検索: data/cities.json で都道府県を推定し data/pref/<県コード>.json を引く
   検索インタラクション規約（live region の使い方など）は
   zengin-search の DESIGN.md に従う。 */

const state = {
  mode: "zip",
  zipCache: new Map(),   // ddd -> {zip7: [[pref,city,town,pK,cK,tK], ...]}
  prefCache: new Map(),  // pp  -> [{zip,pref,city,town,pK,cK,tK,_h}]
  prefs: null,           // [[pp, name, kana], ...]
  cities: null,          // [[pp, pref, city, cityKana], ...]
  lastSearch: null,      // エラー時の再試行用
  seq: 0,                // 検索の世代番号（遅い応答が新しい結果を上書きしないため）
};

/* ---------- 正規化 ---------- */
function norm(s) {
  if (!s) return "";
  let t = String(s).normalize("NFKC").toLowerCase();
  t = t.replace(/[ぁ-ゖ]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 0x60));
  t = t.replace(/[\s・\-‐ー－―]/g, "");
  return t;
}
function normDigits(s) {
  return String(s || "").normalize("NFKC").replace(/\D/g, "");
}
function fmtZip(zip) { return zip.slice(0, 3) + "-" + zip.slice(3); }

/* ---------- データ取得 ---------- */
async function fetchJSON(url) {
  const res = await fetch(url);
  if (!res.ok) {
    const e = new Error(url + " " + res.status);
    e.status = res.status;
    throw e;
  }
  return res.json();
}
/* Caches store promises so concurrent searches share one fetch.
   A rejected promise is evicted immediately, so the retry button (and any
   later search) genuinely re-fetches instead of replaying the failure. */
function cachePromise(map, key, factory) {
  if (!map.has(key)) {
    const p = factory();
    p.catch(() => { if (map.get(key) === p) map.delete(key); });
    map.set(key, p);
  }
  return map.get(key);
}
async function loadZipBucket(ddd) {
  return cachePromise(state.zipCache, ddd, async () => {
    try {
      return await fetchJSON(`data/zip/${ddd}.json`);
    } catch (e) {
      /* Prefixes with no assigned codes have no bucket file: that is
         "not found", not a network error. (Resolves, so it stays cached.) */
      if (e.status === 404) return {};
      throw e;
    }
  });
}
async function loadPref(pp) {
  return cachePromise(state.prefCache, pp, async () => {
    const rows = await fetchJSON(`data/pref/${pp}.json`);
    return rows.map((r) => ({
      zip: r[0], pref: r[1], city: r[2], town: r[3],
      pK: r[4], cK: r[5], tK: r[6],
      _h: norm(r[1] + r[2] + r[3] + r[4] + r[5] + r[6]),
    }));
  });
}
async function loadPrefs() {
  if (!state.prefs) state.prefs = await fetchJSON("data/prefs.json");
  return state.prefs;
}
async function loadCities() {
  if (!state.cities) state.cities = await fetchJSON("data/cities.json");
  return state.cities;
}

/* ---------- 描画 ---------- */
const $ = (id) => document.getElementById(id);
const resultsEl = () => $("results");
const statusEl = () => $("status");
const alertEl = () => $("alert");

function esc(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function copyBtn(text, label, caption) {
  return `<button type="button" class="copy" data-copy="${esc(text)}" data-label="${esc(label)}">${esc(caption)}</button>`;
}

function rowHTML(r) {
  const addr = r.pref + r.city + r.town;
  return `<tr>
    <td class="code zip">${esc(fmtZip(r.zip))}</td>
    <td>${esc(r.pref)}</td>
    <td>${esc(r.city)}</td>
    <td>${esc(r.town)}<span class="kana">${esc(r.tK)}</span></td>
    <td class="actions">${copyBtn(r.zip, "郵便番号", "郵便番号")}
      ${copyBtn(addr, "住所", "住所")}</td>
  </tr>`;
}

const TABLE_HEAD = `<table><caption></caption><thead><tr>
  <th class="code">郵便番号</th><th>都道府県</th><th>市区町村</th><th>町域</th><th></th>
  </tr></thead><tbody>`;

function render(rows, caption, cap) {
  const shown = rows.slice(0, cap);
  let html = TABLE_HEAD.replace("<caption></caption>",
    `<caption>${esc(caption)}（${rows.length}件${rows.length > cap ? `、上位${cap}件を表示` : ""}）</caption>`);
  html += shown.map(rowHTML).join("") + "</tbody></table>";
  resultsEl().innerHTML = html;
  alertEl().textContent = "";
  statusEl().textContent = `${caption}：${rows.length}件`;
}

function renderZero(caption) {
  resultsEl().innerHTML = `<p>${esc(caption)}は見つかりませんでした。</p>`;
  statusEl().textContent = "";
  alertEl().textContent = `${caption}は見つかりませんでした`;
}

function renderError() {
  statusEl().textContent = "データの読み込みに失敗しました。通信環境を確認して、再試行してください。";
  const btn = $("retry-btn");
  if (btn) btn.classList.remove("hidden");
}

/* ---------- 郵便番号から検索 ---------- */
async function zipSearch() {
  state.lastSearch = zipSearch;
  const seq = ++state.seq;
  const d = normDigits($("zip-query").value);
  resultsEl().innerHTML = "";
  statusEl().textContent = "";
  alertEl().textContent = "";
  $("retry-btn").classList.add("hidden");
  if (!d) return;
  try {
    if (d.length === 7) {
      const bucket = await loadZipBucket(d.slice(0, 3));
      if (seq !== state.seq) return;
      const recs = (bucket[d] || []).map((r) => ({
        zip: d, pref: r[0], city: r[1], town: r[2], tK: r[5],
      }));
      if (recs.length) render(recs, `郵便番号 ${fmtZip(d)}`, 200);
      else renderZero(`郵便番号 ${fmtZip(d)}`);
      return;
    }
    if (d.length === 3) {
      const bucket = await loadZipBucket(d);
      if (seq !== state.seq) return;
      const rows = [];
      for (const [zip, recs] of Object.entries(bucket)) {
        for (const r of recs) rows.push({ zip, pref: r[0], city: r[1], town: r[2], tK: r[5] });
      }
      rows.sort((a, b) => a.zip.localeCompare(b.zip));
      if (rows.length) render(rows, `郵便番号 ${d} で始まる住所`, 300);
      else renderZero(`郵便番号 ${d} で始まる住所`);
      return;
    }
    statusEl().textContent = "郵便番号7桁（または番号帯を見る場合は3桁）で入力してください。";
  } catch (e) {
    if (seq !== state.seq) return;
    renderError();
  }
}

/* ---------- 住所から検索 ---------- */
async function resolvePrefs(rawNorm, tokens) {
  // Match when the query contains the full name, or a query token is a
  // prefix of the name — e.g. 仙台 / センダイシ for 仙台市青葉区.
  // Kana prefixes of a prefecture name need ≥3 chars: 2-char kana prefixes
  // are ambiguous (フク -> 福島/福井/福岡, ミヤ -> 宮城/宮崎).
  const matches = (name, minPrefix) => {
    const n = norm(name);
    if (rawNorm.includes(n)) return true;
    return tokens.some((t) => t.length >= minPrefix && n.startsWith(t));
  };
  const prefs = await loadPrefs();
  for (const [pp, name, kana] of prefs) {
    if (matches(name, 2) || matches(kana, 3)) return [pp];
  }
  const cities = await loadCities();
  const found = [];
  for (const [pp, , city, cityKana] of cities) {
    /* Same ambiguity rule for city kana: a 2-char kana prefix (フク, ミヤ)
       matches many cities across prefectures, so require >= 3 chars. */
    if (matches(city, 2) || matches(cityKana, 3)) {
      if (!found.includes(pp)) found.push(pp);
      if (found.length >= 3) break;
    }
  }
  return found;
}

async function addrSearch() {
  state.lastSearch = addrSearch;
  const seq = ++state.seq;
  const raw = $("addr-query").value.trim();
  resultsEl().innerHTML = "";
  statusEl().textContent = "";
  alertEl().textContent = "";
  $("retry-btn").classList.add("hidden");
  if (!raw) return;
  /* Split mixed kanji/kana tokens at script boundaries: the haystack is a
     kanji run followed by a kana run, so 仙台市あおばく can only match as
     the two sub-tokens 仙台市 + アオバク. */
  const tokens = raw.split(/\s+/).map(norm).filter(Boolean)
    .flatMap((t) => t.match(/[ァ-ヶー]+|[^ァ-ヶー]+/g) || [t]);
  if (!tokens.length) return;
  try {
    let pps;
    const selected = $("pref-select").value;
    if (selected) {
      pps = [selected];
    } else {
      pps = await resolvePrefs(norm(raw), tokens);
      if (!pps.length) {
        statusEl().textContent = "都道府県を特定できませんでした。都道府県を選ぶか、市区町村名を含めて入力してください。";
        return;
      }
    }
    let rows = [];
    for (const pp of pps) {
      const prefRows = await loadPref(pp);
      if (seq !== state.seq) return;
      rows = rows.concat(prefRows.filter((r) => tokens.every((t) => r._h.includes(t))));
    }
    rows.sort((a, b) => a.zip.localeCompare(b.zip));
    if (rows.length) render(rows, `住所「${raw}」`, 200);
    else renderZero(`住所「${raw}」`);
  } catch (e) {
    if (seq !== state.seq) return;
    renderError();
  }
}

/* ---------- イベント ---------- */
function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function switchMode(mode) {
  state.seq++;  // invalidate any in-flight search from the previous mode
  state.mode = mode;
  for (const m of ["zip", "addr"]) {
    $("tab-" + m).classList.toggle("active", m === mode);
    $("tab-" + m).setAttribute("aria-selected", m === mode ? "true" : "false");
    $("panel-" + m).classList.toggle("hidden", m !== mode);
  }
  resultsEl().innerHTML = "";
  statusEl().textContent = "";
  alertEl().textContent = "";
  $("retry-btn").classList.add("hidden");
  state.lastSearch = null;
  if (mode === "zip" && normDigits($("zip-query").value)) zipSearch();
  if (mode === "addr" && $("addr-query").value.trim()) addrSearch();
}

async function init() {
  $("zip-query").addEventListener("input", debounce(zipSearch, 200));
  $("addr-query").addEventListener("input", debounce(addrSearch, 200));
  $("pref-select").addEventListener("change", () => { if ($("addr-query").value.trim()) addrSearch(); });
  $("tab-zip").addEventListener("click", () => switchMode("zip"));
  $("tab-addr").addEventListener("click", () => switchMode("addr"));
  $("retry-btn").addEventListener("click", () => { if (state.lastSearch) state.lastSearch(); });

  resultsEl().addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-copy]");
    if (!btn) return;
    const original = btn.textContent;
    try {
      await navigator.clipboard.writeText(btn.dataset.copy);
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = btn.dataset.copy;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    btn.textContent = "コピーしました";
    statusEl().textContent = `${btn.dataset.label} ${btn.dataset.copy} をコピーしました`;
    setTimeout(() => { btn.textContent = original; }, 2000);
  });

  // 都道府県セレクトを構築
  try {
    const prefs = await loadPrefs();
    const sel = $("pref-select");
    for (const [pp, name] of prefs) {
      const opt = document.createElement("option");
      opt.value = pp;
      opt.textContent = name;
      sel.appendChild(opt);
    }
  } catch (_) { /* セレクトなしでも自動判定は動く */ }

  // フッターのデータ情報
  fetchJSON("data/meta.json").then((m) => {
    $("data-date").textContent = m.data_label;
    $("data-generated").textContent = m.generated_label;
    $("data-records").textContent = Number(m.records).toLocaleString("ja-JP");
  }).catch(() => { $("data-date").textContent = "不明"; });

  // ?q= ディープリンク（ランチャーやブックマークから直接検索）
  const q = new URLSearchParams(location.search).get("q");
  if (q) {
    const d = normDigits(q);
    if (/^\d+$/.test(d) && (d.length === 7 || d.length === 3)) {
      $("zip-query").value = q;
      zipSearch();
    } else {
      switchMode("addr");
      $("addr-query").value = q;
      addrSearch();
    }
  }
}

document.addEventListener("DOMContentLoaded", init);
