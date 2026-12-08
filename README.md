# 郵便番号検索

郵便番号と住所をブラウザだけで相互検索できる静的サイトです。
GitHub Pages で公開しています： https://toyfer.github.io/postal-search/

「行政データツール・スイート」の1つで、全銀コード検索・住所正規化と
デザインを共通化しています（共通テーマの正典は
[zengin-search](https://github.com/toyfer/zengin-search) の
`theme/suite.css` と `DESIGN.md`。本リポジトリの `suite.css` は
その vendor コピーです。先頭の `VENDORED COPY` ヘッダーが目印）。

## 機能

- **郵便番号から検索**：7桁（ハイフンあり・なし）で住所を表示。
  3桁だけ入力すると、その番号帯の住所一覧を表示
- **住所から検索**：市区町村・町域名の部分一致（漢字・カナ・ひらがな、
  スペース区切りで絞り込み）。都道府県は住所から自動判定も可能
- 郵便番号／住所のワンクリックコピー（ボタン内フィードバック）
- `?q=100-0001` のようなディープリンクで直接検索可能

## データ

- 出典：日本郵便「郵便番号データダウンロード」の
  **住所の郵便番号（1レコード1行、UTF-8形式）**（KEN_ALL）。
  日本郵便は郵便番号データに著作権を主張しておらず、出典明記のうえ
  利用できる公開データです。
- データはこのリポジトリに同梱（vendor）しており、検索時に外部APIは
  呼びません。収録 124,531 件（2026年11月30日時点のデータ）。

### データ読み込み設計

初回表示を速くするため、検索方式ごとに分割した JSON を遅延ロードします。

| ファイル | 読み込みタイミング |
|---|---|
| `data/prefs.json`（都道府県一覧・数KB） | ページ表示時 |
| `data/zip/<上3桁>.json` | 郵便番号検索時（番号帯ごと） |
| `data/cities.json`（市区町村一覧・約200KB） | 住所検索で都道府県を自動判定するとき |
| `data/pref/<都道府県コード>.json` | 住所検索時（対象の都道府県だけ） |
| `data/meta.json` | フッターのデータ時点表示 |

## データの自動更新

GitHub Actions（`.github/workflows/update-data.yml`）が **毎月5日 12:42
（JST）** に日本郵便の最新データを取り込み、差分がある場合のみ
`data: auto-update from Japan Post KEN_ALL (YYYY-MM-DD)` というコミットを
push します（GitHub Pages は自動で再デプロイされます）。
Actions 画面から手動実行（workflow_dispatch）もできます。

手元で手動更新する場合も同じスクリプトを使います：

```sh
python3 scripts/update-data.py   # 取得→同梱JSON再生成
git add data/ && git commit -m "data: update" && git push
```

`scripts/update-data.py` は標準ライブラリのみで動作します。
ダウンロード元 URL は日本郵便サイトの再編で変わることがあるため、
現行 URL と旧 URL の2つをフォールバック付きで保持しています
（`URLS` 定数）。

## 技術構成

ビルド不要の静的 HTML/CSS/JavaScript のみ（CDN・外部フォントなし）。
長期間メンテナンスなしでも動き続けることを優先しています。

本サイトは非公式ツールです。正式な郵便番号は日本郵便でご確認ください。
