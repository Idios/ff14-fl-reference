# フロントライン早見表 画面サイズ対応 計画（v1）

- 作成: 2026-12-08
- 状態: **実装済み（2026-12-08）。** 初回の検証は §10、その後の変更と検証は §11〜§16。
- 関連: [最初の計画（v3）](../20261027_1/plan.md)、[保守スキル](../../.agents/skills/frontline-maintenance/SKILL.md)、`frontline/assets/site.css`、`frontline/tools/build.py`、`tests/frontline/`
- 数値の扱い: キャンバス・文字サイズ・テストの値はコードからの引用 [Fact]。境界値はコードの定数から計算した派生値 [Calc]。端末の CSS 幅は公開仕様 [Fact]。実装後の実測は各節に [Observed] として書いた。
- 読み方: 各節の件数・仕様はその時点の記録。画面の最新仕様は §11〜§15・§18〜§19、§16 は保守文書の更新、§17 はその点検、テストの最新件数は §19 の 643 件。初回 §4 の「1列」などは §11 以降で更新している。

---

## 0. 決定事項（2026-12-08）

| # | 決定 | 内容 |
|---|---|---|
| D1 | スマホでの縦スクロール | **許す。** 1画面（スクロールなし）は固定キャンバスモードの条件にする |
| D2 | モードの決め方 | 端末種別ではなく **ビューポートの幅・高さ（CSS px）** で決める。UA 判定はしない |
| D3 | モード名 | `wide`（現行の 1920×912 固定キャンバス＋縮小）／`compact`（1列に組み替え＋縦スクロール）。「デスクトップ」「スマホ」とは呼ばない |
| D4 | 境界 | `wide` は **幅 ≥ 1280px かつ 高さ ≥ 608px**。それ以外は `compact` |
| D5 | 文字の下限 | `compact` は **16 CSS px 以上**（dpr は掛けない）。`wide` は現行の検査（画面上 24px）を維持 |
| D6 | ピンチズーム | 禁止しない（`user-scalable=no` を付けない） |
| D7 | 今回の作業 | 2026-12-08 に実装した（§10） |

---

## 1. 現状（コードから確認した事実）

- `frontline/assets/site.css:32-33` — `#stage` と `.panel` は 1920×912 固定。
- `frontline/tools/build.py:618-627` — `fit()` は `scale = min(innerWidth/1920, innerHeight/912)` で全体を縮小するだけ。レイアウトは変えない。
- `frontline/assets/site.css:224-226` — `body.scroll` のときだけ固定を外す（現在は出典ページのみ）。
- `frontline/tools/build.py:759` — `meta viewport` は `width=device-width`（メディアクエリは CSS px のレイアウト幅で効く）。
- `tests/frontline/test_pages.py:24-30` — 検査対象は 1920×945 / 1920×912 / 1920×1080 / 1536×801 の4つ。狭い画面は未検査。
- `tests/frontline/test_pages.py:42-90` — 文字の下限は `CSS px × scale × devicePixelRatio` で 24px 以上。
- `.agents/skills/frontline-maintenance/SKILL.md` 規約10、`frontline/README.md:3` — 「どのページもスクロールなしで1画面」を不変条件にしている（D1 に合わせて改訂する）。

### 1.1 縮小方式では足りない理由

`wide` 用キャンバスの最小文字は 24px。縮小後の実効値は `24 × min(w/1920, h/912)` CSS px。

| レイアウト幅（CSS px） | scale | 最小文字（CSS px） |
|---|---|---|
| 1920×945 | 1.000 | 24.0 |
| 1536×801 | 0.800 | 19.2 |
| 1280×720 | 0.667 | 16.0 |
| 1024×768 | 0.533 | 12.8 |
| 844×390 | 0.428 | 10.3 |
| 390×844 | 0.203 | 4.9 |

→ 390px 幅では 4.9 CSS px。**縮小では解決せず、組み替えが必要。**

---

## 2. 「スマホの解像度が低い」のではない

物理解像度は高いが、ブラウザのレイアウト幅（CSS px）は 360〜440px 程度。

| 端末 | 物理解像度 | dpr | レイアウト幅（CSS px） |
|---|---|---|---|
| iPhone SE（第3世代） | 750×1334 | 2 | 375×667 |
| iPhone 15 Pro | 1179×2556 | 3 | 393×852 |
| iPhone 15 Pro Max | 1290×2796 | 3 | 430×932 |
| Pixel 8 | 1080×2400 | 約2.625 | 411×914 |
| Galaxy S24 Ultra | 1440×3120 | 約3.5 | 約411×891 |
| iPad Pro 12.9 | 2048×2732 | 2 | 1024×1366 |

- メディアクエリは **CSS px** を見る。物理解像度と dpr はレイアウトに直接は効かない。
- 既存検査の `× devicePixelRatio` は「物理ピクセルで 24px」を見ている。スマホでは物理 14.6px（dpr3）でも CSS 4.9px で読めないため、**compact の判定は CSS px で行う**。
- 端末の比率（orientation）だけでは足りない。1280×720 と 1920×1080 は同じ比率だが、必要なモードが違う。

---

## 3. モードの決め方（幾何から導出）

### 3.1 定義

```
CANVAS_W, CANVAS_H   = 1920, 912      # 既存
DESIGN_MIN_FONT      = 24             # 既存の最小文字（wide）
COMPACT_MIN_FONT     = 16             # compact の下限（CSS px）
READABLE_SCALE       = 16 / 24 = 2/3
WIDE_MIN_W           = 1920 × 2/3 = 1280
WIDE_MIN_H           =  912 × 2/3 =  608
```

- `wide` ⇔ `min(vw/1920, vh/912) ≥ 2/3` ⇔ **`vw ≥ 1280 かつ vh ≥ 608`**
- `compact` ⇔ それ以外。

`min(a, b) ≥ t` ⇔ `a ≥ t かつ b ≥ t` なので、メディアクエリで厳密に表現できる。

### 3.2 CSS と JS で同じ条件を使う

```css
/* base は wide（現行）のまま。wide でないときだけ組み替える */
@media not all and (min-width: 1280px) and (min-height: 608px) {
  /* compact */
}
```

```js
var WIDE = matchMedia('(min-width: ' + __WIDE_MIN_W__ + 'px) and (min-height: ' + __WIDE_MIN_H__ + 'px)');
function fit() {
  if (!WIDE.matches) {            // compact: 縮小しない
    st.style.transform = '';
    st.style.left = '';
    document.documentElement.style.setProperty('--scale', 1);
    return;
  }
  /* 以下は現行の wide の処理をそのまま */
}
```

`__WIDE_MIN_W__` / `__WIDE_MIN_H__` は `build.py` の定数から埋める。CSS は静的ファイルなので数値を直接書くが、**テストで build.py の定数から計算した値と一致することを検査する**（定数の二重管理を防ぐ。AGENTS.md 規約1）。

### 3.3 判定表

| ウィンドウ（CSS px） | モード | transform |
|---|---|---|
| 1920×945 / 1920×912 / 1920×1080 | wide | あり（現行） |
| 1536×801（表示スケール125%） | wide | あり（現行） |
| 1280×720 / 1280×900 | wide | あり |
| 1279×1080 | compact | なし |
| 1920×607 | compact | なし（高さ不足） |
| 1024×768 / 844×390 / 390×844 / 360×800 | compact | なし |

> 既知の差: 1280×720 は wide の境界で、最小文字は 16 CSS px。現行の「画面上 24px」検査は dpr≥1.5 を前提にしているため、dpr1 の 1280×720 をその検査に追加しない（別の境界テストでモードだけを見る）。

---

## 4. compact のレイアウト

基本は **1列・縦スクロール**。v1 では 2列化を行わない（複雑さと検査コストを避ける。必要になったら段階2）。

| 部品 | compact での扱い |
|---|---|
| `html, body` | `height:auto; overflow-y:auto; overflow-x:hidden; overflow-x:clip; -webkit-text-size-adjust:100%` |
| `#stage` | `position:static; width:auto; height:auto; transform:none !important; left:0 !important` |
| `.panel` | `display:block; width:auto; height:auto; min-height:100vh; min-height:100svh; padding:0 max(12px, env(safe-area-inset-left)) env(safe-area-inset-bottom)` |
| `.hdr` | `flex-wrap:wrap`。タイトル → 勝利条件・撃破 → タブ・メタの順 |
| `.nav` | 横スクロール（`overflow-x:auto`）＋タップ領域 44px。パネル切替時に先頭へスクロール |
| `.main` | `display:block`。ルール固有 → 共通欄 |
| `.ranks` | 1列。図形は 96px |
| `.chart`（拠点） | 親 `.bases` を横スクロール。棒・ラベルの文字を潰さない |
| `.events.n2/n3/n4` | 1列。`.ev .nm` は折り返し可 |
| `.events.wide` | 2列のまま、説明は折り返し |
| `.band` | 横スクロールのラッパー。目盛り・印を潰さない |
| `.rules.c2` | 1列 |
| `.flow` | 1列。矢印（`::before`）の向き・位置を縦用に調整 |
| `.lbrank` | 3列（入らなければ1列） |
| `.bh`（戦意高揚の表） | 横スクロールのラッパー。ヘッダ画像は縮小 |
| `.picker` | `repeat(auto-fit, minmax(40px, 1fr))`、ボタン 44px 以上 |
| `.jobtable` / `.jobtables` | 1列。各表を横スクロール。LB 名は折り返し |
| `.srcwrap` | 横スクロール |
| `.ftr` | 折り返し。言語リンクはタップ領域 44px |
| `body.entry` | `.entry-langs` を `flex-wrap:wrap`。見出しを縮小 |
| 文字 | `--fs-min:16 / s:17 / m:18 / l:21 / xl:26 / num:36` 程度 |
| セーフエリア | `viewport-fit=cover` と `env(safe-area-inset-*)` |

**構造の追加は `div.hscroll`（横スクロール用ラッパー）1種類だけ**に限定する。テキストと `data-src` は変えない。`wide` では `.hscroll` にスタイルを当てないため描画は同一（ブロックが1段増えるだけ）。

### 4.1 CSS の詳細度の注意

既存の言語別上書き（`html:not(:lang(ja)) .nav a` など、`site.css:235-293`）は詳細度が高い。compact 側で同じプロパティを上書きするときは、既存の祖先クラス（`.navbox`, `.card`, `.panel` など）を使って詳細度を上げ、同点なら後置で勝たせる。`!important` は `#stage` の transform/left だけに限定する。

---

## 5. 変更するファイル

| ファイル | 変更 |
|---|---|
| `frontline/assets/site.css` | 末尾に compact 用メディアブロックを追加（既存宣言は変更しない）。冒頭コメント更新 |
| `frontline/tools/build.py` | `JS` の `fit()` に compact 分岐。定数 `COMPACT_MIN_FONT` / `WIDE_MIN_W` / `WIDE_MIN_H`。`meta viewport` に `initial-scale=1, viewport-fit=cover`。必要時のみ `hscroll` ラッパー |
| `tests/frontline/test_pages.py` | compact 検査・境界検査・変異テストを追加 |
| `tests/frontline/test_build.py` | CSS と JS の境界値が build.py の定数と一致することの検査 |
| `frontline/README.md` | 「1画面」を「wide は1画面／compact は1列で縦スクロール」に更新（日英） |
| `.agents/skills/frontline-maintenance/SKILL.md` | 規約10 を D1/D4/D5 に合わせて改訂 |
| `frontline/<lang>/**/index.html` | 生成物。`build.py` で再生成（手で直さない） |

影響しないもの: `frontline/data/**`（台帳・訳・出典）、`pages.py` の表示内容、`ledger.py` / `check_official.py`。

---

## 6. リグレッションテスト計画

### 6.1 変更前のベースライン

- `python -m pytest tests/frontline -q` が変更前に緑であることと件数を記録する。
- 同一マシン・同一ブラウザで、wide 4領域 × 代表ページのスクリーンショットを一時保存。実装後に再撮影し、差分 0（許容 0.1%）を確認する。フォント差異で不安定になるため CI には入れない。

### 6.2 既存スイート（そのまま通す）

- `test_fits_one_screen`（wide 4領域 × 全言語・全ページ）、変異テスト4本、リンク・言語切替・CSS ハッシュ・生成物一致。
- wide はメディアクエリの外なので computed style は変わらない。**既存検査を変更しないことが退行防止の本体。**

### 6.3 compact の新規検査

`MEASURE` は「キャンバスが viewport に収まる」前提なので流用せず、`MEASURE_COMPACT` を別に作る。

対象ビューポート:

| 目的 | viewport（CSS px） |
|---|---|
| スマホ縦 | 390×844 dpr3、360×800 dpr3 |
| スマホ横 | 844×390 dpr3 |
| タブレット縦 | 768×1024 dpr2、1024×768 dpr2 |
| 幅の境界直下 | 1279×1080 dpr1 |
| 高さの境界直下 | 1920×607 dpr1 |

対象ページ:
- 全7言語: `index.html`、`jobs/index.html`、文字量の多いルール（`triumph`、無い言語は `naadam`）
- ja/en: 全8ページ＋`sources/index.html`

検査内容:
1. **横スクロールなし**: `documentElement.scrollWidth <= innerWidth + 1`、`body` も同様。
2. **縮小していない**: `#stage` の computed transform が `none`。
3. **1列**: `.main` の `grid-template-columns` が `none`／単一。
4. **文字の下限**: 可視テキストの CSS px が **16px 以上**（dpr を掛けない）。
5. **タップ領域**: `.nav a`, `.meta a`, `.langs a`, `.pick`, `.more`, `tr[data-job]` が **44×44px 以上**。
6. **欠け・はみ出しなし**: 既存の `outside` / `cut` 検査を再利用。`.hscroll` の内部だけ例外。
7. **JS エラーなし**。
8. **機能**: タブ切替、ジョブ3つまでの選択と記憶。
9. **出典ページ**: 縦スクロール可、横スクロールなし。
10. **入口ページ**: 言語一覧が折り返し、横スクロールなし。

### 6.4 境界の検査

- 1280×900 → wide（transform あり）
- 1279×900 → compact（transform なし）
- 1920×608 → wide
- 1920×607 → compact
- CSS の `1280` / `608` と `build.py` の `WIDE_MIN_W` / `WIDE_MIN_H` が一致する（単体テスト）。

### 6.5 検査器の変異テスト

- 幅 2000px の要素を注入 → 横スクロール検査が検出する。
- 文字を 10px に変更 → 文字下限検査が検出する。
- タップ領域を 20px に変更 → タップ検査が検出する。
- `#stage` に `width:1920px` を強制 → 組み替えが効いていないことを検出する。

### 6.6 手元の実機確認

iOS Safari / Android Chrome で、URL バーの伸縮、回転（縦↔横）、セーフエリア、ピンチズーム、タブ切替、ジョブ選択。

### 6.7 完了条件

```sh
python frontline/tools/build.py
python frontline/tools/build.py --check
python frontline/tools/ledger.py validate
python -m pytest tests/frontline
```

---

## 7. 実装手順

1. compact のテスト（6.3–6.5）を先に追加し、現状のページで **失敗する**ことを確認する。
2. `build.py` に定数と `fit()` の compact 分岐を追加。
3. `site.css` に compact ブロックを追加（既存宣言は触らない）。
4. 密度の高い表・帯だけ `hscroll` ラッパーを追加（CSS だけで収まるなら追加しない）。
5. `build.py` で再生成し、`--check` を通す。
6. `README.md`・`SKILL.md` 規約10・CSS 冒頭コメントを更新。
7. 全検査と wide のスクリーンショット差分確認。

---

## 8. リスク・未決

| 項目 | 内容 |
|---|---|
| 境界の妥当性 | `16/24 = 2/3` を採る。より大きくしたい（例: 18px 下限）なら `WIDE_MIN_H/W` も変わる。決めたら build.py の定数だけ変え、テストで CSS を縛る |
| 1025–1279px の PC ウィンドウ | compact になる。wide より読みやすいが、1列で縦に長くなる。現行より改善する想定 |
| 1280×720 | wide の境界。最小 16 CSS px。現行の「画面上24px」検査の対象外にする |
| 表・帯の横スクロール | 情報を削らずに読ませるための例外。縦スクロール（D1）とは別扱い。文書ページ全体の横スクロールは禁止 |
| 既存テストの意味 | `× devicePixelRatio` は物理ピクセル基準。compact は CSS px 基準の別検査にする。既存検査は wide 専用として維持 |
| 収束の主張 | 実装後に何を確かめ、何を確かめていないかを報告する。実機は自動検査に含めない |

---

## 9. 用語

- **wide**: 1920×912 の固定キャンバスを縮小して1画面に収めるモード（現行）。
- **compact**: 縮小をやめ、1列に組み替えて縦スクロールするモード。
- **CSS px**: ブラウザのレイアウト単位。メディアクエリと `font-size` はこれ。
- **dpr**: devicePixelRatio。物理ピクセルと CSS px の比。レイアウトの判定には使わない。

---

## 10. 実装後の検証（2026-12-08）

### 実装したもの

- `frontline/tools/build.py`: 境界の定数（`DESIGN_MIN_FONT` / `COMPACT_MIN_FONT` / `WIDE_MIN_W` / `WIDE_MIN_H`）、`fit()` の compact 分岐、`matchMedia` の change 購読、タブ切替時の先頭スクロール、viewport meta、`hscroll` ラッパー（戦意高揚の表・残り時間の帯・ジョブ補正の表）。
- `frontline/assets/site.css`: 末尾の `@media not all and (min-width: 1280px) and (min-height: 608px)`。wide の宣言は変更していない。
- `tests/frontline/`: `MEASURE_COMPACT`、compact 73件（全言語の縦 31、代表ページの他領域 25、境界 6、入口 1、機能 5、変異 5）＋ wide の補足カード検査1件、境界値の一致テスト。
- `frontline/README.md`、`.agents/skills/frontline-maintenance/SKILL.md` 規約10。

### 実行した検査と結果

| 命令 | 結果 |
|---|---|
| `python frontline/tools/build.py` | 63ファイルを生成 |
| `python frontline/tools/build.py --check` | 生成物は最新 |
| `python -m pytest tests/frontline/test_build.py -q` | 66 passed |
| `python -m pytest tests/frontline/test_pages.py -q` | 497 passed（wide 4領域 × 全言語・全ページを含む） |
| `python -m pytest tests/frontline -q` | 563 passed |
| `python -m ruff check frontline/tools/build.py tests/frontline/test_pages.py` | 0 |

`tests/frontline/test_build.py:637` の PIE810 は今回の差分の外にある既存の指摘。

### 確かめていないこと

- 実機（iOS Safari / Android Chrome）での表示、URL バーの伸縮、回転、セーフエリア、ピンチズーム。自動検査は Playwright の Chromium のみ。
- wide のスクリーンショット差分（§6.1）。代わりに、既存の wide 検査（4領域 × 全言語・全ページ × ジョブ有無）がすべて通ることを確認した。
- `(pointer: coarse)` によるタップ領域の切替は入れず、compact では常に44px以上にした。

### 既知の挙動

- 幅1280px以上かつ高さ608px以上が wide、それ以外が compact。
- compact では `.nav` / `.bases` / `.band` / `.hscroll` の中だけ横スクロールできる。ページ全体は横スクロールしない。
- 1025〜1279px の PC ウィンドウは compact（1列）。

---

## 11. 2回目: スマホの優先順位と折り畳み（2026-12-08、iPhone 実機のスクリーンショットを受けて）

### 変えたこと

- ランクのタイルを compact でも **3列**にし、B/A/S の点数を横並びで比べられるようにした。
- 見出しの余白・文字（バッジ・目標・撃破）を詰め、最初の画面に「トゥームリスの点数」と「タイムライン」の頭が入りやすくした。
- compact の並びを **ルールのカード → 共通の欄（リミットゲージ → ジョブ補正 → 戦意高揚）→ 補足** にした。
- 補足の「占拠のしかた」「契約のしかた」は共通の欄の後ろに移し、見出しを押すと開く折り畳みにした（初期は閉じる）。wide は従来どおりルールの欄の末尾・常に開く。
- JS `syncRefs()` が compact のときだけ DOM を移し、wide では元に戻す。wide の CSS と DOM の並びは変えない。

### 検証

- `python -m pytest tests/frontline -q`: **563 passed**。
- wide の比較: 直前のコミット `a651ab2` と、全7言語 × `index` / `secure` / `triumph` / `jobs` / `sources` × 1920×945・1536×801 の **68組**。要素矩形は全一致。ピクセル差は同一ページの再撮影でも出る描画ノイズ（最大1〜10/255、数百px）のみ [Observed]。
- iPhone 実機は未検査（ユーザーが確認する）。

### 対象外・判断

- `triumph` の「制圧のしかた」は点数タイルと同じカード内にあるため、分離せず折り畳まない（wide の構成を変えないため）。
- `shatter` の「2Dマップでの表示」はタイムラインのカード内。分離しない。
- 折り畳みは compact に入ったとき初期は閉じる。同じモード内のリサイズでは、ユーザーが開いた状態を保持する（`matchMedia` の change のときだけ閉じ直す）。

---

## 12. 3回目: ルール切替タブを下へ（2026-12-08）

- compact では `.nav`（ルールを切り替えるタブ）を `.main` の後ろ、フッタの前へ移す。ヘッダにはタイトル・勝利条件・撃破・メタ（ジョブ補正/出典/データ）だけを残す。
- wide では `.navbox` の先頭（`.meta` の前）に戻す。CSS は compact の区切り線（`border-top`）だけを追加し、wide の見た目は変えない。
- テスト: compact で「本文の下・フッタの前・ヘッダに無い・切替が動く」、wide で「`.navbox` の中・`.meta` の前」。
- `python -m pytest tests/frontline -q`: **565 passed**。
- wide 比較: 直前の `3283ce8` と 68組（全7言語 × 主要5ページ × 2領域）。`.navbox` / `.nav` / `.meta` を含む要素矩形は全一致。ピクセル差は同一ページの再撮影でも出る描画ノイズのみ [Observed]。
- 実機 iPhone は未検査（ユーザーが確認する）。

---

## 13. 4回目: メタの行も下へ（2026-12-08）

- compact では `.nav` と `.meta`（ジョブ補正・出典・データ）を、`.main` の後ろ・フッタの前へ **nav → meta** の順で移す。空になった `.navbox` は `:empty` で隠す。
- wide では `.navbox` に nav → meta の順で戻す。
- テスト: compact で「両方がパネル直下・nav → meta → フッタ・navbox 非表示」、wide で「両方が `.navbox` 内・nav → meta」。
- `python -m pytest tests/frontline -q`: **565 passed**。
- wide 比較: 直前の `b479f23` と68組。`.navbox` / `.nav` / `.meta` を含む要素矩形は全一致。ピクセル差は再撮影ノイズのみ [Observed]。
- 実機 iPhone は未検査（ユーザーが確認する）。

---

## 14. 5回目: ヘッダの撃破と、帯の横スクロール解消（2026-12-08）

- compact のヘッダ: 撃破・被撃破を勝利条件（`.goal`）の横に置く。`.ko` は縦2段。幅が足りない言語は次の行に折り返す。ヘッダは 176px → 157px（日本語・390px 幅）。
- 帯: `min-width: 660px` と横スクロールをやめ、カード幅いっぱいに。区間の文字は折り返す。
- 印・天候の説明は、帯の上に一覧（`.mklist` / `.wxlist`）で出す。wide は従来どおり帯の上に位置で出す（`.wxt` は `display: contents`、リストは `display: none`）。
- 天候の帯は色だけにし、説明は一覧へ。帯の高さは 166px → 132px（天候）／132px → 94px（印）。黄色い印はトラックの上（z-index）に残す。
- テスト: 「撃破が勝利条件と同じ行」「帯の `scrollWidth <= clientWidth`」「目盛りの重なりなし」「区間・天候の縦の見切れなし」を追加。
- `python -m pytest tests/frontline -q`: **566 passed**。
- wide 比較: 直前の `a9e0321` と68組。`.goal` / `.ko` / `.band` を含む要素矩形は全一致。ピクセル差は再撮影ノイズのみ [Observed]。
- 実機 iPhone は未検査（ユーザーが確認する）。

---

## 15. 6回目: 全ルール・全言語の compact 見直し（2026-12-08、台湾ユーザーの報告）

- 報告: 砕氷戦（zh-hans / zh-hant）で、アイスドトームリスの「200 情報值」と「同時最多…」が重なっていた。
- 原因: compact の `.events.wide .ev` が 48px のアイコン列のまま grid で、`.big` が列幅を超えて `.ln` と重なっていた。日本語版でも同じ状態だった。
- 修正: compact では `.events.wide .ev` を縦積み（アイコン+名前 → 数値 → 説明）にした。
- 検査の拡張:
  - compact の全ページを全言語・全ルール（triumph が無い言語を除く）＋出典で検査（390×844 で56ページ）。
  - 他の compact 領域も ja の全ルール＋en/zh-hant の代表ページで検査。
  - `.ev` / `.rk` の直接の子、拠点グラフのラベル、可視のブロック文字同士の重なりを検出。区間・天候の縦の見切れも検出。
- ヘッダ: 勝利条件の説明が長い言語では KO を横に置くと説明が細く折れすぎるため、自然に収まるときだけ横、収まらないときは次行（`.goal { min-width: 50% }`）。日本語は横。
- `python -m pytest tests/frontline -q`: **620 passed**。
- wide 比較: 直前の `8c75364` と68組。要素矩形・ピクセルとも差分 0 [Observed]。
- 実機 iPhone は未検査（ユーザーが確認する）。

---

## 16. 保守文書・スクリプトの更新（2026-12-08）

- `.agents/skills/frontline-maintenance/SKILL.md`:
  - 「レイアウト（wide / compact）」の節を追加（境界の正典、compact の並び・折り畳み・タブ/メタの移動、帯の一覧、カード追加時の注意）。
  - ファイル地図に `reports/20261208_1/plan.md` を追加。`build.py` / `pages.py` / `assets/` / `tests/frontline` の説明を更新。
  - compact だけ先に見るコマンド（`pytest -k compact`）と、検証チェックリストの範囲を更新。
- `references/update-procedure.md`: 検査の範囲（wide 4領域 + compact 全言語/全ルール、重なり・見切れ）と、訳の言語数（3→6）を更新。
- `frontline/data/README.md`: 機械検査の説明を wide/compact に更新。
- `frontline/tools/build.py`: 冒頭に wide/compact の境界の正典を追記（挙動は変えない）。
- `frontline/README.md`: 開発者向けに画面サイズ対応の計画へのリンクを追加。
- 新しいスクリプトは不要と判断。`tests/frontline` が全言語・全ルールの compact 監査を含み、`review_page.py` は公開ページのレイアウトに依存しない。

---

## 17. 保守文書の整合性点検（2026-12-08）

§16 のあと、スキル・README・スクリプト・計画書を横断して、古い記述と矛盾を洗い出した。直したのは次の5点。

- `frontline/data/README.md`
  - 「ページの作り方」の言語列挙が ja・en・de・fr のままだった → 7言語（ko / zh-hans / zh-hant を含む）に修正。
  - 「等級（公式・外部・実測・計算・未確認）は台帳にだけ残し」→ `ledger.py` の等級は4つ（公式・外部・実測・未確認）で、計算は派生値。台帳の等級と生成時の「計算」を分けて書いた。
  - 「多言語（…中国語）」の見出し → 簡体字・繁体字を明記。
- `frontline/README.md`
  - 「トップページは今日のルール」→ ko / zh-hans / zh-hant は `TODAY_LANGS` に無く、今日のルールを出さない。対象言語を明記し、出さない言語を補足。
  - 「日本のプレイヤー向けに、日本語で作っています」→ 7言語化と矛盾。日本語中心・ほかは自動翻訳、に修正。
- `.agents/skills/frontline-maintenance/SKILL.md`
  - ファイル地図の「トップ＝今日のルール」→ 印と自動選択は `TODAY_LANGS` の言語だけ、と補足。
  - 規約10の「どのページもスクロールなしで1画面」が compact の縦スクロールと読める → 「wide では」を補った。
  - よく使うコマンドに `i18n.py check` / `collect` を追加。検証チェックリストにも `i18n.py check` を追加。
- `frontline/tools/build.py`: 冒頭の「トップ（今日のルールを表示）」を `TODAY_LANGS` の条件つきに修正（挙動は変えない）。

> **2026-12-08 追記**: 同じ日に、韓国語は「今日」を出すように変えた（[reports/20261208_2](../20261208_2/rotation-ko.md)）。上の点検の ko を含む記述は、この節を書いた時点の記録。

意図的に残したもの（記録・事実として正しい）:

- `reports/20261027_1/plan.md` の「スマホ非ゴール」「4表示領域」「24px」など: 2026-10-27 時点の記録。冒頭に 2026-12-08 の追記がある。
- `frontline/data/README.md` と `update-procedure.md` の「wide の4表示領域」: `tests/frontline/test_pages.py` の `VIEWPORTS` は4つで、事実として正しい。
- `site.css:240` と `test_build.py` の「英・独・仏」: 文が長い言語の説明として妥当（韓・簡・繁は別の理由で同じ調整の対象）。
- `frontline/README.md` の「PCでは右上」: wide の `.navbox` は右寄せで、事実として正しい。

検証（この節の変更後）:

- `python frontline/tools/build.py --check` → 生成物は最新。
- `python -m ruff check frontline/tools tests/frontline` → 0。
- `python -m pytest tests/frontline -q` → 620 passed。

未確認: iPhone 実機（ユーザーが確認する）。文書の検索は「言語数」「スクロール」「右上/右下」「ja・en・de・fr」などの語で1巡しただけで、意味の重複や古い日付まで網羅したとは言えない（打ち切りは1巡）。

---

## 18. 7回目: 横向きの2列（2026-12-09）

> **2026-12-10 追記:** 横向きの並びは §19 で **PC と同じ並び**に変更した。この節の「並び」と検証の一部（補足を2列の下に全幅で置く）は当時の記録。

- 依頼: スマホを横向きにしたとき、早見表もそれに追従してほしい。
- 方針: wide（1280×608以上）にはしない。844×390 を 1920×912 のキャンバスに縮小すると 24px が 10.3 CSS px になり、compact の下限 16px を割る。**compact のまま、本体を2列**にする。
- 条件: compact（幅<1280 または 高さ<608）かつ横向き（幅>高さ）かつ幅760px以上。760px は、2列それぞれを縦向きで実績のある360px以上にする値（360×2＋間隔12＋左右の余白24 = 756 を切り上げ）。下限は `build.py` の `COMPACT_LANDSCAPE_MIN_W` が正典。
- CSS: `site.css` の末尾に、幅で compact になる場合（max-width 1279px）と高さで compact になる場合（min-width 1280px・max-height 607px）の2つのメディアクエリを置く。MQ3 の `not` は条件全体に掛かるため、`not (wide) and landscape` を1つで書けないため。
- 並び: `.main` を2列グリッドにし、`.col.rule`（ルール）と `.col.common`（リミットゲージ→ジョブ補正→戦意高揚）を左右に、`.card.ref`（〜のしかた）は2列の下に全幅・折り畳みのまま。`.main.one`（ジョブ補正・出典）は表が広いので1列のまま。
- 検証:
  - 自動: compact の全言語・全ルール・トップ・ジョブ・出典を 390×844（1列）で、代表ページを 844×390・667×375（1列）・768×1024・1279×1080・1920×607・760×400 で検査。列数・左右の並び・補足の全幅・横スクロールなし・16px・タップ44px・重なりなし。閾値の 759/760 も検査。
  - `python -m pytest tests/frontline -q`: **642 passed**。
  - 目視（Chromium・844×390・dpr1・全文）: ja/secure・de/secure・zh-hant/shatter。2列で文字の重なりなし。ページ全体の横スクロールなし。全文の高さは縦向き 2497px に対し 1519〜1826px。
- 検証中に見つけた既存の不具合: フランス語の wide で、今日のルールが制圧戦の日に「Aujourd'hui」の見出し札が出ると、タイトルが縦にはみ出していた（今回の差分とは無関係。`test_fits_one_screen` は実日付を使うため、2026-12-09 に表面化）。フランス語だけ、wide のタブを2段に折り返して見出しに幅を回した（`html:lang(fr)` に限定。他の言語の wide は変えない）。
- 未確認・残る制約:
  - 実機 iPhone / Android の回転・URL バーの伸縮は未確認（ユーザーが確認する）。
  - 拠点の棒グラフ（最小760px）と戦意高揚の表（最小560px）は、2列の中では従来どおりカード内で横スクロールする。ページ全体は横スクロールしない。
  - 幅760px未満の横向き（iPhone SE の 667×375 など）は1列のまま（2列では English のランクタイルなどが窮屈になるため）。
- 文書: SKILL（レイアウト・規約10・ファイル地図・検査）、`frontline/README.md`（使い方・English）、`frontline/data/README.md`（機械検査）、`build.py` / `pages.py` の docstring を更新。

---

## 19. 8回目: 横向きは PC と同じ並びに（2026-12-10）

- 依頼: 「横向きの場合は PC と同じデザインでいい」。ただし wide にすると 844×390 では文字が約10px（24px × 43%）になり、16px の下限を大きく割る。ユーザーが **PC と同じ並び・文字は読める大きさ（16px以上）** を選択した。
- 変更（横向き = compact かつ幅760px以上）:
  - タブとメタはヘッダに残す（縦向きだけ本文の下へ移す）。
  - 補足（占拠・契約のしかた）は折り畳まず、PC と同じくルールの欄の末尾で開いたまま。
  - 共通の欄は DOM の順（リミットゲージ → 戦意高揚 → ジョブ補正）。
  - 本体は2列のまま、文字16px以上・縦スクロール。ページ全体の横スクロールは出さない。
- JS: `LAND = matchMedia('(min-width: 760px) and (orientation: landscape)')` を追加し、`pcLike() = WIDE.matches || LAND.matches` で `syncRefs` / `syncNav` を wide と同じ扱いにした。初期化時にも `sync()` を呼ぶ。`syncNav` は nav / meta がパネル直下へ移された後でも見つけられるよう、パネル全体から探す（縦→横の回転で戻せなかったため）。
- CSS: 横向きの2つのメディアクエリに、共通欄の `order: 0`（`.bhcard` / `.myjobs` は詳細度を上げて上書き）、補足の見出しの矢印・cursor の解除、navbox の右寄せと nav の折り返しを追加。
- 検証:
  - `python -m pytest tests/frontline -q -k "compact or landscape or mode_boundary"`: **146 passed**。
  - 844×390 の新規検査: 2列・タブ/メタはヘッダ・補足はルールの欄で開いたまま・共通欄は lb → bh → jobs・16px・横スクロールなし・重なりなし。
  - 縦→横→縦の回転（`set_viewport_size`）で、DOM の移動が戻る／再適用されることを検査。
  - `python -m pytest tests/frontline -q`: **643 passed**。
  - 目視（Chromium・844×390・dpr1・全文）: ja/seize・de/secure・zh-hant/shatter。PC と同じ並びで文字の重なりなし。ja/seize の全文の高さは 1286px（縦向きは 1821px）。
- 未確認: 実機 iPhone / Android の回転・URL バーの伸縮（ユーザーが確認する）。
- 残る制約: 拠点の棒グラフ（最小760px）と戦意高揚の表（最小560px）は、2列の中ではカード内で横スクロールする（ページ全体は横スクロールしない）。幅760px未満の横向きは1列のまま。
