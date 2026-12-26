# フロントライン与ダメージシミュレータ 開発・実装・テスト計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use `impact-converge` and `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. When implementation or testing reveals ripples, return to this plan's Ripple Log and update the task ledger before editing affected files.

- **作成日:** 2026-12-26（決定事項は 2026-12-25 Issue #3）
- **対象ブランチ:** `feat/damage-simulator`（`main` `f66a953` 分岐）
- **Goal:** FF14 フロントライン（パッチ 7.57 基準）の全21ジョブ対応「与ダメージ＆コンボ撃破判定シミュレータ」を、値台帳（`data/ledger/*.md`）を唯一の正典として全7言語（`/ja/sim/`〜`/zh-hant/sim/`）同時に構築・検証・公開する。
- **Architecture:** 公式 PvP ガイド・21ジョブガイドから機械抽出した値台帳（システム共通1本＋ロール別アクション5本）と既存の共通/制圧/演習台帳を `tools/sim.py` で結合し、未公表の計算規則（`SIM-CALC-*`）も台帳パラメータ化したうえで、Python 基準計算器とブラウザ JS 計算器が同一仕様で単発一覧＆順序付きコンボ状態遷移（防御貫通/解除/半減・追撃バフ・バリア・乱数幅・確殺判定）を計算する静的ページを `tools/build.py` から生成する。
- **Tech Stack:** Python 3.12（標準ライブラリのみでビルド・抽出・台帳検証）、Vanilla HTML / CSS / ES5互換 JS（フレームワーク不使用）、ImageMagick `convert`（OGP 画像生成）、`pytest` + `playwright`（単体・変異・7言語×wide/compact レイアウト＆JS/Python計算一致検査）。
- **Spec:** GitHub Issue #3（`フロントライン与ダメージシミュレータの実装計画`）、[`reports/20261027_1/plan.md`](../20261027_1/plan.md)、[`reports/20261208_1/plan.md`](../20261208_1/plan.md)、[`.agents/skills/frontline-maintenance/SKILL.md`](../../.agents/skills/frontline-maintenance/SKILL.md)

## Global Constraints

1. **定数・派生値のベタ書き禁止（`AGENTS.md` 規約1）:** スキル威力・最大HP・バフ倍率・バリア量・計算式パラメータ（乱数幅・合成則・端数処理）は Python / HTML / JS / テストに直書きせず、すべて `data/ledger/*.md` から生成・参照する。
2. **既存台帳との重複禁止:** ジョブ補正（`COM-JOB-*-DMG`/`TAKEN`）、戦意高揚（`COM-BH-L1..5-EFF`）、制圧戦 `不退転`（`SEC-SHEER-WILL-MULT`）、演習戦 `雪精の祝福`（`TRI-SNOW-BARRIER-PCT`）は既存台帳の行 ID をそのまま参照する。
3. **等級・出典・`○`判定ゲート（`AGENTS.md` 規約2・`SKILL.md` 規約2〜4, 11, 14）:** 等級は `公式` / `外部` / `実測` / `未確認` の4種のみ（台帳のみに保持し画面非表示）。`build.Data` は `採否 == "○"` の行しか返さず、非公式行は `data/judgments.md` のユーザー判定記録と一致しなければ `ledger.py validate` で停止させる。
4. **不正な情報源の排除（`SKILL.md` 規約5〜6）:** ACT・Dalamud・クライアントデータ抽出（XIVAPI CSV 等）は出典にも裏付けにも一切使わない。公式値は `curl` 等で取得した生 HTML から機械抽出し `data/official/OF-*.md` に短い抜粋（© SQUARE ENIX）を保存する。第三者資料は URL・日付・系統・要約のみを `data/sources.md` に記録する。
5. **旧値不在検査と撤回伝播（`AGENTS.md` 規約3）:** 値の訂正・撤回時は `data/retired.md` に登録し、公開 HTML だけでなくシミュレータ埋め込み JSON ペイロード内にも旧値が残らないことを自動検査する。
6. **収束の非主張（`AGENTS.md` 規約4）:** 未公表の計算仕様（加算/乗算・乱数幅・端数処理・バリアへの高揚適用）は推測で確定扱いせず、何が公式確定で何が実測待ち・未確認かを台帳と報告に明示する。
7. **画面サイズ・文字下限（`SKILL.md` 規約10）:** `wide`（`≥1280×608`、`1920×912` 固定キャンバス縮小）は画面実寸 `24px` 以上で原則1画面（スクロールなし）に挑戦し、`compact`（それ未満）は `16 CSS px` 以上・タップ領域 `44×44px` 以上・ページ全体の横スクロール不可（縦向き1列、横向き幅 `≥760px` は2列）を守る。
8. **全7言語同時公開とサービス差分（`SKILL.md` 規約16〜17）:** `ja` / `en` / `de` / `fr` / `ko` / `zh-hans` / `zh-hant` を同時公開し、スキル・バフ名は各言語公式ガイドから機械収集する。台湾版（`zh-hant`）は 7.5 未実装のため演習戦固有の `雪精の祝福` を出さない。
9. **公開リポジトリ・Cloudflare Pages 配信境界:** リポジトリ直下がそのまま Cloudflare Pages で公開配信されるため、一時調査メモ・捨てモック・確認用ページ（`reports/20261225_1/prelim-survey.*`, `mock/`, `review/index.html`）は `.gitignore` で除外しコミットしない。
10. **実行環境:** ビルド・検証ツール（`tools/*.py`）は Python 3.12 標準ライブラリのみを維持し、外部パッケージ依存を追加しない（開発・検査のみ `pyproject.toml` の `pytest` / `playwright` を `.venv` 等で使用）。

## Review Focus

1. **FLジョブ補正とバフ・軽減・防御の合成順序／端数処理の不一致:** Python 基準計算（`tools/sim.py`）とブラウザ JS 計算で丸め位置や加算/乗算順序が1箇所でもずれると表示値が食い違う → `test_sim_js_matches_python_reference`（Task 10・Task 11）で全ロール代表スキル・複合バフ・防御状態の網羅ケースを Playwright 上で突き合わせる。
2. **コンボ順序に依存する状態遷移（防御解除・防御半減・被ダメ上昇デバフ付与）:** `フルスイング` 等の防御解除やナイト `シールドスマイト` の防御半減、対象デバフ付与スキルをコンボの何番目に置いたかで後続スキルのダメージだけが変わる必要がある（先行スキルに遡及適用してはならない） → `test_guard_ignore_break_and_halve_in_combo`（Task 7）・`test_sim_js_matches_python_reference`（Task 11）で順序入替時の前後ステップ値を検証する。
3. **固定割合・条件即死スキル（侍 `斬鉄剣`、忍者 `星遁天誅` 等）の誤計算:** 通常の威力×倍率式に流すと戦意高揚やジョブ補正が誤って乗る／防御貫通条件を取り違える → `action_kind`（`potency` / `fixed_hp_pct` / `exec_below_pct`）を台帳の単位・条件から分離し、`test_special_execution_actions`（Task 7）で境界HP%・バリア有無・防御状態を固定検査する。
4. **7言語ヘッダ `.meta` 追加による既存ページの1画面あふれ（特に仏語・独語）:** 全ページの `.meta` にシミュレータ導線リンクを1つ足すと、`html:lang(fr) .navbox`（`max-width: 480px`）等でタイトルや今日バッジと衝突しやすい → 短い文脈別訳 `i18n.C("ヘッダ", "ダメージ計算")` を設計し、`test_fits_one_screen`（Task 9・Task 11）で既存全ページ×7言語×4表示領域の退行ゼロを検証する。
5. **台湾版（`zh-hant`）のサービス差分と `data-src` 整合検査の衝突:** `zh-hant` で `雪精の祝福`（`TRI-SNOW-BARRIER-PCT`）を非表示にした際、既存の `test_foreign_pages_keep_every_source` が `ja/sim/index.html` との単純一致を仮定していると偽陽性で落ちる（逆に無条件除外すると他の出典漏れを見逃す） → `test_zh_hant_sim_omits_triumph_snow_blessing` と `test_foreign_pages_keep_every_source` のルール連動分岐（Task 9・Task 11）で厳密に縛る。

## Ripple Log (波及・追加修正ログ)

| Date | Origin | Discovered Ripple | Ledger Update / Action | Status |
| --- | --- | --- | --- | --- |
| 2026-12-26 | Pre-flight | `tools/review_page.py:22` の `REPO = ledger.ROOT.parent` が旧サブディレクトリ構成のままで、リポジトリ外へ書き出す不具合 | Task 1 で `REPO = ledger.ROOT` に修正し `--out reports/20261225_1/review/index.html` を単体テスト化 | `open` |
| 2026-12-26 | Pre-flight | `tools/apply_review.py:36,54` が `rid.split("-", 1)[0] + "-"` の単一トークン接頭辞前提 | 新規台帳接頭辞を単一トークン（`SIM-`, `ATNK-`, `AHLR-`, `AMEL-`, `ARNG-`, `ACST-`）に統一し、Task 1 で最長接頭辞一致 `resolve_rule()` へ堅牢化 | `open` |
| 2026-12-26 | Pre-flight | `.gitignore` が `reports/20261027_1/` のみ除外している | Task 1 で `reports/20261225_1/prelim-survey.*`, `reports/20261225_1/mock/`, `reports/20261225_1/review/index.html` を追記し Cloudflare Pages への非公開ファイル流出を防止 | `open` |
| 2026-12-26 | Pre-flight | `tests/frontline/test_build.py:645` (`cn_expected_source`) が `data/i18n/terms.md` の全キーに中国版公式 URL を照合しており、新規キー追加時に `KeyError` になる | Task 8 でキー命名規約（`act-<JOB>-*`, `buff-<JOB>-*`, `roleact-*`, `cmnact-*`, `term-不退転`, `term-雪精の祝福`）の URL 規則と変異テストを追加 | `open` |
| 2026-12-26 | Pre-flight | `tests/frontline/test_build.py:458,529` の `common` ページ集合および `test_foreign_pages_keep_every_source` が `sim/index.html` と `zh-hant` 差分に未対応 | Task 9・Task 11 で `common` 集合へ `sim/index.html` を追加し、`zh-hant/sim/index.html` は `TRI-SNOW-BARRIER-PCT` のみ差分許容する厳密照合へ更新 | `open` |
| 2026-12-26 | Pre-flight | `tests/frontline/test_pages.py:154,163,327` (`MEASURE_COMPACT` / `assert_compact`) の `sideBySide` が `.col.rule`/`.col.common` 前提、`taps` が既存セレクタ限定 | Task 11 でシミュレータ列クラス（3列 wide / 2列 compact横 / 1列 compact縦）とシミュレータ操作ボタンの `44×44px` 検査を追加 | `open` |
| 2026-12-26 | Pre-flight | `tests/frontline/test_build.py:738` (`test_footer_share_links`) が静的 HTML の X 共有リンクが `canonical` URL と一致することを検査している | 静的 HTML は正規 URL を維持し、URLハッシュ変更時のみクライアント JS が `.ftr .share a.sbtn` の `href` を動的同期する二段構成にする（Task 10） | `open` |
| 2026-12-26 | Pre-flight | `tools/generate_ogp.py:22` (`SCOPES`) と `tests/frontline/test_build.py:733` が `sim` スコープに未対応 | Task 10 で `SCOPES` に `"sim"` を追加し `assets/ogp/<lang>-sim.png`（7枚）生成と存在・寸法検査を連動 | `open` |

---

## 0. Issue #3 決定事項と段階分割（P1〜P6 / PR戦略）

### 決定事項（2026-12-25 Issue #3）

| # | 項目 | 決定内容 |
| --- | --- | --- |
| A1 | 配置・PCレイアウト | このサイトの1ページ（`/<lang>/sim/index.html`）として追加。まず PC（`1920×912`）1画面・スクロールなしに挑戦（折り畳み・ポップオーバー・カード内タブを活用）。無理ならスクロールを許容する |
| A2 | スキル選択・ダメージ表示 | 全攻撃スキルの一覧計算＋複数選択したコンボ合計ダメージ（相手の最大HP・バリアに対する割合・撃破判定つき） |
| A3 | 対応バフ・デバフ | 自分/相手ジョブ固有のバフ・軽減・デバフ ＋ 共通（防御）・PvPロールアクション・ルール固有（不退転・雪精の祝福） ＋ 味方他ジョブの主要シナジー（詩人LB・占星・学者・踊り子等） |
| A4 | 未公表の計算仕様 | 早見表と同じく値台帳＋確認リスト（ウルヴズジェイル木人・デュエル・FLでの実測手順）を作り、外部調査＋ゲーム内確認・`○`判定を経て確定させる |
| A5 | 多言語対応 | 最初から全7言語（`ja` / `en` / `de` / `fr` / `ko` / `zh-hans` / `zh-hant`）同時に公開する |

### 段階分割とユーザー関与ゲート

独立に検証可能な単位で段階を分け、**未判定・未検証の値が公開ページに出ない順序**で進める。

| 段階 | 対象タスク | 内容 | 既存サイトへの影響 | ユーザー関与ゲート |
| --- | --- | --- | --- | --- |
| **P1** | Tasks 1–4 | ツール前処理、公式 PvP ガイド・21ジョブガイドの機械抽出・台帳化（6本）、`data/official/` 抜粋保存、`check_official.py` 照合、計算式外部調査と `data/ingame-checks.md` 追加 | なし（`build.py` 未接続） | なし |
| **P2** | Task 5 | ゲーム内実測（`IG-SIM-01`〜`04`・`IG-SEC-11`）と確認用ページでの `○`/`×` 判定取り込み、`data/judgments.md` 記録 | なし | **ゲート①: 実測結果と `○`/`×` 判定** |
| **P3** | Task 6 | `reports/20261225_1/mock/` で `1920×912` 3カラム＋ポップオーバー UI 試作、最多スキル職×独/仏×wide 4領域で `MEASURE` 検証 | なし（gitignored） | **ゲート②: 1画面レイアウト案①〜③の確定** |
| **P4** | Task 8 | 7言語公式ジョブガイドからのスキル・バフ名機械収集、`data/i18n/terms.md`・`ui.md`・`text.md` 整備、`i18n.py check` 通過 | なし | なし |
| **P5** | Tasks 7, 9, 10 | `tools/sim.py` Python基準計算器（Task 7 は P4 と並行可）、`build.py` / `site.css` 組み込み、JS 対話・`fl-myjobs`・URLハッシュ共有、OGP 7枚生成 | `/<lang>/sim/` 追加、既存ページ `.meta` 更新 | 動作確認 |
| **P6** | Tasks 11, 12 | Playwright 全検査（Python/JS 計算一致・変異テスト・7言語 wide/compact・操作検査）、`README.md`・`data/README.md`・`SKILL.md` 更新 | 最終成果物確定 | 最終確認（コミット・デプロイ指示） |

---

## 1. ファイル構成と責務マップ

| 区分 | 操作 | パス | 責務 |
| --- | --- | --- | --- |
| 台帳・出典 | Create | `data/ledger/sim_system.md` | 21ジョブ最大HP、PvP基本仕様、共通 `防御`、大規模PvPロールアクション15種、ダメージ計算規則 `SIM-CALC-*`（接頭辞 `SIM-`） |
| 台帳・出典 | Create | `data/ledger/sim_tank.md` | PLD / WAR / DRK / GNB の攻撃スキル・LB・バフ/軽減/バリア/デバフ・対防御効果（`ATNK-`） |
| 台帳・出典 | Create | `data/ledger/sim_healer.md` | WHM / SCH / AST / SGE の攻撃スキル・LB・バフ/軽減/バリア/デバフ・味方シナジー（`AHLR-`） |
| 台帳・出典 | Create | `data/ledger/sim_melee.md` | MNK / DRG / NIN / SAM / RPR / VPR の攻撃スキル・LB・条件即死・バフ/デバフ（`AMEL-`） |
| 台帳・出典 | Create | `data/ledger/sim_ranged.md` | BRD / MCH / DNC の攻撃スキル・LB・味方シナジー・対防御効果（`ARNG-`） |
| 台帳・出典 | Create | `data/ledger/sim_caster.md` | BLM / SMN / RDM / PCT の攻撃スキル・LB・味方シナジー・バフ/デバフ（`ACST-`） |
| 台帳・出典 | Create/Modify | `data/official/OF-GUIDE-PVP-SYS.md`, `data/official/OF-JOB-<JOB>.md` | 公式抜粋（200字以内/行目安、© SQUARE ENIX）。`check_official.py` の機械照合元 |
| 台帳・出典 | Modify | `data/sources.md`, `data/ingame-checks.md`, `data/judgments.md`, `data/retired.md` | 出典ID・系統、実測手順（`IG-SIM-01`〜`04`・`IG-SEC-11`）、判定記録、訂正発生時の旧値登録 |
| 多言語 | Modify | `data/i18n/terms.md`, `data/i18n/ui.md`, `data/i18n/text.md` | 全スキル/バフ/ロールアクション公式名、画面UI雛形、条件文訳 |
| ツール | Modify | `tools/ledger.py` | `RULES` に `sim_system` と5ロール台帳（計6本）を追加 |
| ツール | Modify | `tools/review_page.py`, `tools/apply_review.py` | `REPO = ledger.ROOT` 修正、最長接頭辞一致による台帳解決 `resolve_rule()` |
| ツール | Create | `tools/extract_sim_official.py` | 公式 PvP ガイド・7言語公式ジョブガイドの生 HTML / JS からの機械抽出 CLI（保守時再利用可） |
| ツール | Create | `tools/sim.py` | 台帳→シミュレータ構造体変換、Python 基準ダメージ＆コンボ状態遷移計算器、URLハッシュ直列化、パネルHTML/埋め込みJSON/ES5互換JS生成 |
| ツール | Modify | `tools/build.py` | ヘッダ `.meta` 導線、`page_title` / `og_description` / `og_image_url` / `build_lang` への `sim/` 組み込み |
| ツール | Modify | `tools/generate_ogp.py` | `SCOPES` に `"sim"` 追加、`assets/ogp/<lang>-sim.png`（7枚）生成 |
| スタイル | Modify | `assets/site.css` | `.panel.sim` の wide 3カラム・絶対配置ポップオーバー・カード内タブ・compact 縦1列/横2列スタイル |
| 検査 | Create | `tests/frontline/test_sim.py` | 抽出パーサ、台帳スキーマ、計算エンジン単体・状態遷移・特殊スキル、URLハッシュ、未承認行・旧値ペイロード変異テスト |
| 検査 | Modify | `tests/frontline/test_build.py` | `sim/index.html` 存在、`zh-hant` 差分整合、`cn_expected_source` 拡張、OGP `sim` 画像検査 |
| 検査 | Modify | `tests/frontline/test_pages.py` | Python/JS 計算一致、wide 4領域×7言語×ポップオーバー/タブ、compact 全環境・横向き2列・44px タップ、`fl-myjobs`/ハッシュ復元 |
| 生成物・文書 | Generated | `<lang>/sim/index.html`, `<lang>/**/index.html`, `assets/ogp/<lang>-sim.png` | `build.py` / `generate_ogp.py` による生成物（手編集しない） |
| 文書・設定 | Modify | `.gitignore`, `README.md`, `data/README.md`, `.agents/skills/frontline-maintenance/SKILL.md` | 除外設定、公開説明（`about.html` 反映）、保守手順・ファイル地図更新 |

---

## 2. データ設計詳細（値台帳スキーマと行 ID 規約）

既存12列 `LEDGER_COLS`（`ID | 区分 | 項目 | 値 | 単位 | 条件・配り方 | 等級 | 出典 | 最終変更 | 現行確認 | 採否 | コメント`）をそのまま維持する。`BANNED_IN_VALUE`（`<br>`, `{`, `}`, `&#123;`, `&#125;`）と `ID_RE = ^[A-Z0-9]+(-[A-Z0-9]+)+$` を厳守する。

### 2.1 台帳分割と接頭辞

| 台帳キー | ファイル | 接頭辞 | 収録ジョブ / 対象 |
| --- | --- | --- | --- |
| `sim_system` | `data/ledger/sim_system.md` | `SIM-` | 21ジョブ最大HP、PvP基本仕様、共通 `防御`、ロールアクション15種、計算規則9行 |
| `sim_tank` | `data/ledger/sim_tank.md` | `ATNK-` | `PLD`, `WAR`, `DRK`, `GNB` |
| `sim_healer` | `data/ledger/sim_healer.md` | `AHLR-` | `WHM`, `SCH`, `AST`, `SGE` |
| `sim_melee` | `data/ledger/sim_melee.md` | `AMEL-` | `MNK`, `DRG`, `NIN`, `SAM`, `RPR`, `VPR` |
| `sim_ranged` | `data/ledger/sim_ranged.md` | `ARNG-` | `BRD`, `MCH`, `DNC` |
| `sim_caster` | `data/ledger/sim_caster.md` | `ACST-` | `BLM`, `SMN`, `RDM`, `PCT` |

### 2.2 行 ID 体系（1行1値）

- **最大HP:** `SIM-HP-<JOB>`（単位: `HP`、等級: `公式`、出典: `OF-GUIDE-PVP-SYS`）
- **PvP基本仕様:** `SIM-SYS-NOCRIT`, `SIM-SYS-NODH`, `SIM-SYS-NOBLOCK`, `SIM-SYS-NOPARRY`, `SIM-SYS-NOAUTO`（単位: `テキスト`、等級: `公式`）
- **共通アクション:** `SIM-CMN-GUARD-MIT`（`防御` の軽減率、値: `99`、単位: `%`、等級: `公式`）
- **ロールアクション（15種）:** `SIM-ROLE-<SLUG>-POT` / `-DMGUP` / `-MIT` / `-VULN` / `-DMGDOWN` / `-BARRIER` / `-GUARD`（条件変動の端点は `-POT-MIN` / `-POT-MAX` に分割。等級: `公式`）
- **計算規則パラメータ（P1 登録時は採否を空欄 `""` にし、P2 判定後に採用）:**

| 行 ID | 項目 | 単位 | 値候補（P2確定） | 関連確認 ID |
| --- | --- | --- | --- | --- |
| `SIM-CALC-POTENCY-PER-DMG` | 威力1あたりの基礎ダメージ | `ダメージ/威力` | 数値（例: `1`） | `IG-SIM-01` |
| `SIM-CALC-VARIANCE-PCT` | ダメージ乱数振れ幅（±%） | `%` | 数値（例: `5` または `0`） | `IG-SIM-01` |
| `SIM-CALC-FL-MOD-COMBINE` | 攻撃与ダメ補正×防御被ダメ補正の合成則 | `規則` | `乗算` / `加算` | `IG-SIM-02` |
| `SIM-CALC-BUFF-COMBINE` | バフ・デバフ・軽減同士の合成則 | `規則` | `乗算` 等 | `IG-SIM-03` |
| `SIM-CALC-GUARD-HALF-MODE` | 防御効果半減（`シールドスマイト`）の解釈 | `規則` | `軽減率半減` / `被ダメ倍率2倍` | `IG-SIM-03` |
| `SIM-CALC-ROUNDING` | 端数処理の位置と方法 | `規則` | `最終切り捨て` / `段階切り捨て` | `IG-SIM-03` |
| `SIM-CALC-BARRIER-POTENCY` | 回復力1あたりのバリア量 | `HP/回復力` | 数値（例: `1`） | `IG-SIM-04` |
| `SIM-CALC-BARRIER-BH-APPLY` | 回復力相当バリアへの戦意高揚適用有無 | `規則` | `適用する` / `適用しない` | `IG-SIM-04` |
| `SIM-CALC-SHEER-WILL-COMBINE` | 不退転と戦意高揚の合成則 | `規則` | `乗算` / `加算` | `IG-SEC-11` |

- **ジョブ別攻撃スキル・LB・バフ・デバフ・バリア（`<PFX>` はロール台帳接頭辞）:**
  - 単一威力: `<PFX>-<JOB>-<ACT>-POT`（単位: `威力`）
  - 条件変動（距離・残HP比例・スタック・中心/外周・直前強化）: `<PFX>-<JOB>-<ACT>-POT-MIN` / `-POT-MAX`（または段階別 `-S1`, `-S2`...）。公式に途中式が明記されている場合のみ線形補間トグル（残HP%等）を設け、端点・段階しか記載がないものは勝手に補間せず端点・段階のみを選択させる。
  - 固定割合・即死系: `<PFX>-<JOB>-<ACT>-EXEC`（例: 侍 `斬鉄剣` 単位 `%（最大HPダメージ）`、忍者 `星遁天誅` 単位 `%（発動上限HP）`）
  - 対「防御」特殊効果: `<PFX>-<JOB>-<ACT>-GUARD`（値: `防御無視` / `防御解除` / `防御効果半減`、単位: `対防御`）
  - バフ/シナジー/デバフ/軽減/バリア: `-DMGUP`（単位 `%`）、`-POTADD`（単位 `威力`）、`-VULN`（単位 `%`）、`-DMGDOWN`（単位 `%`）、`-MIT`（単位 `%`）、`-BARRIER`（単位 `回復力` または `%（最大HPに対して）`）

- **`tools/sim.py` の宣言カタログ方針:** `tools/pages.py` と同じく、`tools/sim.py` には**行 ID と構造関係（所属ジョブ、条件トグル、コンボ副作用、言語差分）だけ**を宣言し、数値定数は一切書かず `build.Data.num(rid, unit)` / `row(rid)` 経由でのみ読む。

---

## 3. ダメージ計算・コンボ状態遷移モデル詳細

Python（`tools/sim.py`）とブラウザ埋め込み JS が以下の同一契約を実装する。

### 3.1 入力状態データ構造

- `AttackerState`: `job: str`, `battle_high: int` (`0..5`), `sheer_will: bool`, `self_buffs: tuple[str, ...]`, `role_buff: str | None`, `ally_buffs: tuple[str, ...]`, `att_debuffs: tuple[str, ...]`
- `DefenderState`: `job: str`, `battle_high: int` (`0..5`), `guard: Literal["none", "active", "halved"]`, `snow_blessing: bool` (`zh-hant` では強制 `False`), `self_mits: tuple[str, ...]`, `role_mit: str | None`, `self_barriers: tuple[str, ...]`, `target_debuffs: tuple[str, ...]`
- `ComboStep`: `action_id: str`, `variant: str`, `target_hp_pct: float | None = None`

### 3.2 実効HP（最大HP＋バリア）算出

- `max_hp = int(d.num(f"SIM-HP-{dfn.job}", "HP"))`
- `%` バリア（`TRI-SNOW-BARRIER-PCT`・最大HP割合系）: `floor(max_hp * pct / 100)`（`雪精の祝福` は `zh-hant` 除外）
- `回復力` 相当バリア（`ストンラスキン` 等）: `potency * calc_rules.barrier_potency * (bh_mult if calc_rules.barrier_bh_apply else 1.0)` を切り捨て
- `effective_hp = max_hp + total_barrier`

### 3.3 単発ステップ計算 `calc_hit`

1. **`potency`（通常威力スキル）:**
   - 基礎値: `(potency + potency_add) * calc_rules.potency_per_dmg`
   - FLジョブ補正: `乗算` → `(1 + att_fl_dmg) * (1 + def_fl_taken)` / `加算` → `max(0.0, 1 + att_fl_dmg + def_fl_taken)`
   - 戦意高揚＆不退転: `SIM-CALC-SHEER-WILL-COMBINE` に従って合成
   - バフ・デバフ・軽減: `SIM-CALC-BUFF-COMBINE` に従って自己バフ・味方シナジー・攻撃側与ダメ低下・防御側被ダメ上昇・防御側軽減を合成
   - 防御係数: スキルに `防御無視` があれば `1.0`、なければ `guard == "active"` で `1 - guard_mit`、`guard == "halved"` で `SIM-CALC-GUARD-HALF-MODE`（`軽減率半減`: `1 - guard_mit / 2` / `被ダメ倍率2倍`: `min(1.0, (1 - guard_mit) * 2)`）
   - 端数処理: `SIM-CALC-ROUNDING` に従って `mid_dmg` を算出し、`SIM-CALC-VARIANCE-PCT`（`v`）から `min_dmg = floor(mid_dmg * (1 - v/100))`、`max_dmg = floor(mid_dmg * (1 + v/100))` を計算（`v == 0` なら `min == mid == max`）。P2 で端数位置が `段階切り捨て` に確定した場合は各乗算直後に `floor` する。
   - 寄与した全行 ID を重複排除・決定論的順序で `src_ids` に返す。
2. **`fixed_hp_pct`（侍 `斬鉄剣` 等の最大HP割合ダメージ）:**
   - 条件（例: `崩し` 状態）が成立しているとき、与ダメ/被ダメ補正を掛けず `floor(max_hp * pct / 100)` を返す（対防御の扱いは公式抜粋に従う）。
3. **`exec_below_pct`（忍者 `星遁天誅` 等の残HP閾値即死）:**
   - 先行コンボ後の残HP割合が閾値未満なら `instant_ko = True`（バリア残量と即死判定の関係は公式文言・P2実測に従う）。閾値以上なら不発（通常威力部分のみ、または 0）として判定を返す。

### 3.4 順序付きコンボ状態遷移 `calc_combo`

ステップ `1..N` を順番に評価し、先行ステップへの遡及変更を禁止する。

1. `action.effect_timing == "before_hit"` の副作用（ダメージ判定前に防御解除等）があれば、そのステップの `calc_hit` 前に `cur_def` / `cur_att` を更新する。
2. `calc_hit` を実行し、`rem_barrier` → `rem_hp` の順に `(min, mid, max)` をそれぞれ減算する（上限超過分はオーバーキル量として記録）。
3. `action.effect_timing == "after_hit"` の副作用（命中後に防御解除・防御半減・被ダメ上昇付与・次スキル強化付与）があれば、`calc_hit` 後に `cur_def` / `cur_att` を更新して**後続ステップのみ**に適用し、UI 表示用の `applied_transitions` ログに残す。
4. 最終撃破判定（4段階）:
   - `guaranteed_ko`: 乱数下限でも残HP `<= 0`（または即死成立）
   - `median_ko`: 中央値で残HP `<= 0`
   - `high_roll_ko`: 乱数上限のみ残HP `<= 0`
   - `survives`: 乱数上限でも生存（残りHP・残りバリアを表示）
   - `VARIANCE_PCT == 0` の場合は UI で単一値＋2段階判定（`撃破` / `生存`）に自動簡約する。

---

## 4. ゲーム内確認計画（P2 で確定させる項目と手順）

外部ツール（ACT・Dalamud 等）は使用せず、ウルヴズジェイル係船場と FL のバトルログ／フライテキスト／録画だけで確認する。`data/ingame-checks.md` の既存8列形式（`CHECK_COLS`）で登録する。

| ID | 確認すること | 手順 | 手間 | 関係する行 |
| --- | --- | --- | --- | --- |
| `IG-SIM-01` | 基礎換算（威力1＝1ダメージか）と乱数振れ幅（±%） | ウルヴズジェイル係船場の木人に、バフなし・単発威力固定スキルを20〜30回当ててバトルログの最小〜最大値を記録 | 数分 | `SIM-CALC-POTENCY-PER-DMG; SIM-CALC-VARIANCE-PCT` |
| `IG-SIM-02` | FLジョブ補正同士（攻撃与ダメ補正×防御被ダメ補正）の合成則（乗算か加算か） | FL試合中のバトルログから、与ダメマイナス補正ジョブ（暗黒 `-15%` や占星 `-15%`）が被ダメ軽減ジョブ（ガンブレ/モンク/侍 `-55%`）に高揚なし・バフなしで当てたダメージを複数組記録し、乗算帯と加算帯のどちらに入るか判定 | 1〜2試合 | `SIM-CALC-FL-MOD-COMBINE` |
| `IG-SIM-03` | 複数バフ・軽減・ナイト `シールドスマイト`（防御効果半減）の重なり方と端数処理 | ウルヴズジェイル係船場のデュエルで、①与ダメバフ2種重ね、②軽減2種重ね、③`防御` 中の相手に `シールドスマイト` を当てた直後の追撃ダメージ（`99%` 半減が `49.5%` 軽減か `50%` 軽減か）を記録 | 数分〜15分 | `SIM-CALC-BUFF-COMBINE; SIM-CALC-GUARD-HALF-MODE; SIM-CALC-ROUNDING` |
| `IG-SIM-04` | 回復力N相当バリアへの防御側戦意高揚（自身からの回復効果上昇）の適用有無 | FL試合中に戦意高揚 I〜V で自己バリア（`ストンラスキン` 12000 等）を張り、被ダメで割れる境界やHPバー幅を高揚なし時と比較 | 1〜2試合 | `SIM-CALC-BARRIER-POTENCY; SIM-CALC-BARRIER-BH-APPLY` |
| `IG-SEC-11`（既存拡充） | 制圧戦 `不退転` 倍率（`1.5`倍）と戦意高揚との合成則 | 拠点内（不退転あり）と外で、戦意高揚あり状態の同一スキルダメージを比較 | 多数試合 | `SEC-SHEER-WILL-MULT; SIM-CALC-SHEER-WILL-COMBINE` |

---

## 5. 画面・UI・状態共有設計

### 5.1 配置・ナビゲーション・ヘッダ保護

- 生成 URL: `/<lang>/sim/index.html`（全7言語。`OLD_JA_PAGES` には追加しない）。
- `build.nav()` の `.meta` 先頭（`ジョブ補正` の左）に `<a href="{prefix}sim/" class="{"on" if current == "sim" else ""}">{esc(i18n.C("ヘッダ", "ダメージ計算"))}</a>` を追加する。
- 仏語（`html:lang(fr) .navbox { max-width: 480px; }`）や独語など文が長い言語で既存5ルールページのヘッダが1画面からあふれない短いラベルを `ui.md` の文脈付きキー `ヘッダ: ダメージ計算` として選定し、`test_fits_one_screen` で退行ゼロを検査する。

### 5.2 wide（`≥1280×608`、`1920×912` 固定キャンバス・画面上 `24px` 以上）

3カラム構成 `.main.sim-main`（基準案: `grid-template-columns: 500px minmax(0, 1fr) 520px; gap: 20px`）とし、常時表示は選択中ジョブの固有項目のみに絞り、ジョブ切替・他ジョブシナジー・被デバフ・計算内訳は `#stage` 内の絶対配置ポップオーバー（`position: absolute`、`Esc` / 外側クリックで閉じる）で開閉する。

- **左カラム `.col.sim-cfg`:**
  - 自分カード: ジョブ選択ボタン（＋FL与ダメ補正）、戦意高揚（`なし` / `I..V`）、自ジョブ固有バフチップ、攻撃側ロールバフ/`不退転` チップ、`[+ 味方シナジー (N) ▾]` ポップオーバー起動ボタン
  - `[⇄ 攻守入替]` ボタン
  - 相手カード: ジョブ選択ボタン（＋最大HP・FL被ダメ補正）、`防御` トグル、相手固有軽減・バリア・ロール軽減・`雪精の祝福`（`zh-hant` 除外）チップ、`[+ 被デバフ (N) ▾]` ポップオーバー起動ボタン、相手高揚切替（`SIM-CALC-BARRIER-BH-APPLY == "適用する"` 時）
- **中央カラム `.col.sim-skills`:**
  - カード内タブ `[通常]` / `[LB・ロール]` で行数を抑え、選択ジョブの全攻撃スキル・LB・攻撃系ロールアクションを表示。
  - 各行: スキル名・基礎威力・条件切替トグル（最小/最大・強化ON/OFF・対象残HP%）・計算後ダメージ・対実効HP割合・`[+]` コンボ追加ボタン。
- **右カラム `.col.sim-combo`:**
  - 合計ダメージ（乱数幅があれば `中央値 (最小〜最大)`）、対 `最大HP + バリア` 割合＆プログレスバー、撃破判定バッジ（4段階または2段階）＋残HP/バリア表示。
  - 順序付きコンボリスト（ステップ番号 `data-ui`・条件名・状態遷移バッジ・上下入替・削除 `×`・`[クリア]`）。
  - `[計算式・倍率の内訳 ▾]` ポップオーバー起動ボタン。

**P3 段階的フォールバック基準:**
- **案①（第一候補）:** ポップオーバー＋カード内タブで完全1画面（縦横スクロール 0）。
- **案②（フォールバック1）:** 独語・仏語の最多スキル職で中央カードのみ行高が溢れる場合、キャンバスは `1920×912` 固定のまま中央スキルリスト領域のみ縦スクロールを許容。
- **案③（フォールバック2）:** `24px` 下限と一覧性が両立しない場合のみ、ユーザー確認のうえ `body.scroll` を適用。

### 5.3 compact（幅 `<1280` または高さ `<608`）

- **縦向き（1列）:** `自分設定 → 相手設定 → コンボ結果・撃破判定 → スキル一覧`（`.nav` と `.meta` は既存の `syncNav()` でフッタ直前へ移動）。
- **横向き幅 `≥760px`（2列）:** 左列に `自分設定 ＋ 相手設定 ＋ コンボ結果`、右列に `スキル一覧`（`pcLike()` により `.nav` と `.meta` はヘッダに残す）。
- 文字下限 `16 CSS px` 以上、全ボタン・チップ・トグルのタップ領域 `44×44px` 以上、ページ全体の横スクロール 0。

### 5.4 `localStorage`・URLハッシュ共有

- URL ハッシュが空の初回表示時は `localStorage.getItem('fl-myjobs')` の先頭ジョブを攻撃側の初期ジョブに反映（未設定時は既定ジョブ）。
- URL ハッシュ形式（案）: `#a=<JOB>.<BH>.<FLAGS>&d=<JOB>.<BH>.<GUARD>.<FLAGS>&c=<ACT>~<VAR>+...`（英数字と予約外記号のみ。不正・未知トークンは無視して既定値にフォールバック）。
- 状態変更時に `history.replaceState` でハッシュを更新し、`.ftr .share a.sbtn`（Xポスト）の `url` クエリを現在の `location.href` に動的同期する（Discord・URLコピーは既存の `location.href` 参照でそのまま動く）。

---

## 6. 全7言語同時対応（公式用語の機械抽出と翻訳検査）

`tools/extract_sim_official.py` で各言語の公式サイトから機械抽出し、手書き転記を避ける。

| 言語 | 出典 | 備考 |
| --- | --- | --- |
| `ja` / `en` / `de` / `fr` | `{jp,na,de,fr}.finalfantasyxiv.com/jobguide/<job_slug>/` | 同一 DOM 構造から 1対1 抽出 |
| `ko` | `guide.ff14.co.kr/job/<job_slug>/<id>?type=P` | 7.55 対応済み |
| `zh-hans` | `actff1.web.sdo.com/project/20190917jobguid/dateconfig/<job_slug>.js` | 7.55 対応済み静的 JS |
| `zh-hant` | `www.ffxiv.com.tw/web/intro/guide/battle/<job_slug>/` | 7.2 対応。7.3〜7.55 未掲載語は `出典` に `zh-hant: 未確認（自動翻訳）` と明記し、`reports/20261225_1/zh-hant-unconfirmed.md` と `README.md` に列挙。`雪精の祝福` は非表示 |

`data/i18n/terms.md` キー命名と `tests/frontline/test_build.py` の `cn_expected_source(key)` 規則:
- `act-<JOB>-<SLUG>` / `buff-<JOB>-<SLUG>` → `CN_JOB_URL.format(JOB_SLUG[job])`
- `roleact-<SLUG>` / `cmnact-<SLUG>` → 中国版公式の掲載先 URL（Task 8 で実データ確認した URL に固定）
- `term-不退転` → `CN_EVENT_URL.format("4_1")`、`term-雪精の祝福` → `CN_EVENT_URL.format("4_5")`

---

## 7. タスク別実装・TDD計画（Tasks 1〜12）

### Task 1: 台帳・確認ツールの前処理と6台帳枠組みの登録（P1）

**Files:**
- Modify: `tools/ledger.py`, `tools/review_page.py`, `tools/apply_review.py`, `.gitignore`
- Create: `data/ledger/sim_system.md`, `data/ledger/sim_tank.md`, `data/ledger/sim_healer.md`, `data/ledger/sim_melee.md`, `data/ledger/sim_ranged.md`, `data/ledger/sim_caster.md`（12列ヘッダ＋空行のみの有効スケルトン）
- Test: `tests/frontline/test_sim.py`

**Interfaces:**
- Consumes: `ledger.RULES`, `ledger.LEDGER_COLS`, `ledger.ROOT`
- Produces: `ledger.RULES` に6台帳（`sim_system`: `SIM-`, `sim_tank`: `ATNK-`, `sim_healer`: `AHLR-`, `sim_melee`: `AMEL-`, `sim_ranged`: `ARNG-`, `sim_caster`: `ACST-`）を追加、`review_page.DEFAULT_OUT` が `ledger.ROOT / "reports" / ...` を指すこと、`apply_review.resolve_rule(rid: str) -> str`（最長接頭辞一致）

- [ ] **Step 1: Write the failing tests in `tests/frontline/test_sim.py`**

```python
import apply_review
import ledger
import review_page


def test_review_page_default_out_inside_repo() -> None:
    assert ledger.ROOT in review_page.DEFAULT_OUT.resolve().parents


def test_apply_review_resolves_all_sim_prefixes() -> None:
    for prefix, rule in (
        ("SIM-HP-PLD", "sim_system"),
        ("ATNK-PLD-ROYAL-POT", "sim_tank"),
        ("AHLR-WHM-GLARE-POT", "sim_healer"),
        ("AMEL-DRG-HEAVENS-POT", "sim_melee"),
        ("ARNG-MCH-MARKSMAN-POT", "sim_ranged"),
        ("ACST-BLM-FIRE-POT", "sim_caster"),
    ):
        assert apply_review.resolve_rule(prefix) == rule


def test_all_twelve_ledgers_load_cleanly() -> None:
    ledgers, _, errors = ledger.load_all()
    assert errors == []
    assert len(ledgers) == 12
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_sim.py -v`
Expected: FAIL（`review_page.DEFAULT_OUT` がリポジトリ外、`apply_review.resolve_rule` 未定義、台帳数が 6）

- [ ] **Step 3: Implement minimal changes in `tools/ledger.py`, `tools/review_page.py`, `tools/apply_review.py`, `.gitignore`, and 6 skeleton ledger files**

`apply_review.resolve_rule(rid)` は `ledger.RULES` の接頭辞を長さ降順で走査して一致するルールキーを返す。`.gitignore` に `reports/20261225_1/prelim-survey.*`、`reports/20261225_1/mock/`、`reports/20261225_1/review/index.html` を追加する。

- [ ] **Step 4: Run tests and ledger validation**

Run: `pytest tests/frontline/test_sim.py -v && python3 tools/ledger.py validate`
Expected: 3 passed、`台帳 12 本`・エラー 0

- [ ] **Step 5: Commit**

```bash
git add tools/ledger.py tools/review_page.py tools/apply_review.py .gitignore data/ledger/sim_*.md tests/frontline/test_sim.py
git commit -m "chore(sim): register simulator ledgers and fix review tools (Refs #3)"
```

---

### Task 2: 公式PvPガイド・ジョブガイド機械抽出器の実装と `sim_system.md` 構築（P1）

**Files:**
- Create: `tools/extract_sim_official.py`, `data/official/OF-GUIDE-PVP-SYS.md`
- Modify: `data/sources.md`, `data/ledger/sim_system.md`, `data/official/OF-JOB-*.md`
- Test: `tests/frontline/test_sim.py`

**Interfaces:**
- Consumes: `build.JOB_GROUPS`, `ledger.LEDGER_COLS`, `ledger.EVIDENCE_COLS`
- Produces: `extract_pvp_system(html_text: str) -> list[dict[str, str]]`, `extract_role_actions(html_text: str) -> list[dict[str, str]]`（21ジョブ最大HP `SIM-HP-<JOB>`、PvP基本仕様 `SIM-SYS-*`、共通 `防御` `SIM-CMN-GUARD-MIT`、大規模PvPロールアクション15種 `SIM-ROLE-*`）

- [ ] **Step 1: Write failing parser and ledger completeness tests**

```python
import build
import extract_sim_official as ext
import ledger


def test_extract_pvp_system_parses_21_job_hp_from_fixture() -> None:
    sample = "<table><tr><th>ジョブ</th><th>最大HP</th></tr><tr><td>ナイト</td><td>60,000</td></tr></table>"
    rows = ext.extract_pvp_system(sample)
    assert any(r["ID"] == "SIM-HP-PLD" and r["値"] == "60000" for r in rows)


def test_sim_system_has_21_jobs_guard_and_15_role_actions() -> None:
    led = ledger.load_ledger("sim_system", [])
    ids = {r.id for r in led.rows}
    all_jobs = [c for _, _, codes in build.JOB_GROUPS for c in codes]
    assert {f"SIM-HP-{j}" for j in all_jobs} <= ids
    assert "SIM-CMN-GUARD-MIT" in ids
    role_prefixes = {i.split("-")[2] for i in ids if i.startswith("SIM-ROLE-")}
    assert len(role_prefixes) == 15
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_sim.py -k "pvp_system or sim_system" -v`
Expected: FAIL（`extract_sim_official` が未作成）

- [ ] **Step 3: Implement `tools/extract_sim_official.py`, fetch raw official HTML into temp cache (Python `-I -X utf8`), populate `sim_system.md`, `data/sources.md`, and `data/official/OF-GUIDE-PVP-SYS.md` / `OF-JOB-*.md`**

公式原文の抜粋は 200字以内目安で `## 根拠` と `data/official/` の両方に保存し、等級は `公式`・採否は原文照合済みで `○` にする。

- [ ] **Step 4: Run tests, ledger validation, and official quote verification**

Run: `pytest tests/frontline/test_sim.py -v && python3 tools/ledger.py validate && python3 -I tools/check_official.py --rule sim_system`
Expected: PASS、エラー 0、`不一致 0`

- [ ] **Step 5: Commit**

```bash
git add tools/extract_sim_official.py data/ledger/sim_system.md data/sources.md data/official/ tests/frontline/test_sim.py
git commit -m "feat(sim): extract PvP system, job HP, guard, and 15 role actions (Refs #3)"
```

---

### Task 3: 全21ジョブ攻撃スキル・LB・バフ・デバフ・バリアの機械抽出とロール別5台帳構築（P1）

**Files:**
- Modify: `tools/extract_sim_official.py`, `data/ledger/sim_tank.md`, `data/ledger/sim_healer.md`, `data/ledger/sim_melee.md`, `data/ledger/sim_ranged.md`, `data/ledger/sim_caster.md`, `data/official/OF-JOB-*.md`
- Test: `tests/frontline/test_sim.py`

**Interfaces:**
- Consumes: `build.JOB_GROUPS`, `data/sources.md` の `OF-JOB-*` URL
- Produces: `extract_job_pvp_actions(job_code: str, html_text: str) -> list[dict[str, str]]`（攻撃威力、最小/最大端点、固定割合・即死条件、自己バフ/軽減/バリア、対象デバフ、味方シナジー、対防御効果）

- [ ] **Step 1: Write failing extraction & coverage tests**

```python
import build
import extract_sim_official as ext
import ledger


def test_extract_job_pvp_actions_splits_range_and_guard_ignore() -> None:
    sample = "<tr class='pvp'><td>テスト技</td><td>威力：6,000～18,000 防御無視</td></tr>"
    rows = ext.extract_job_pvp_actions("PLD", sample)
    by_id = {r["ID"]: r for r in rows}
    assert any(k.endswith("-POT-MIN") and v["値"] == "6000" for k, v in by_id.items())
    assert any(k.endswith("-POT-MAX") and v["値"] == "18000" for k, v in by_id.items())
    assert any(k.endswith("-GUARD") and v["値"] == "防御無視" for k, v in by_id.items())


def test_every_job_has_offensive_actions_in_role_ledger() -> None:
    role_map = {"タンク": "sim_tank", "ヒーラー": "sim_healer", "近接物理DPS": "sim_melee",
                "遠隔物理DPS": "sim_ranged", "遠隔魔法DPS": "sim_caster"}
    for role, _, codes in build.JOB_GROUPS:
        led = ledger.load_ledger(role_map[role], [])
        for j in codes:
            hits = [r for r in led.rows if r.id.split("-")[1] == j]
            assert any(r.id.endswith(("-POT", "-POT-MIN", "-EXEC")) for r in hits), j
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_sim.py -k "job_pvp_actions or offensive_actions" -v`
Expected: FAIL（`extract_job_pvp_actions` 未定義、ロール台帳が空）

- [ ] **Step 3: Implement `extract_job_pvp_actions` and extract all 21 jobs into the 5 role ledgers and `data/official/OF-JOB-*.md`**

抽出ツールは生 HTML のみから解析し、Web要約や外部ツール/CSV を一切使わない。条件変動スキルは途中式を補間せず公式記載の端点・段階を別行に記録する。

- [ ] **Step 4: Run validation and official quote verification across all 5 role ledgers**

Run: `pytest tests/frontline/test_sim.py -v && python3 tools/ledger.py validate && for r in sim_tank sim_healer sim_melee sim_ranged sim_caster; do python3 -I tools/check_official.py --rule "$r" || exit 1; done`
Expected: PASS、エラー 0、全5台帳で `不一致 0`

- [ ] **Step 5: Commit**

```bash
git add tools/extract_sim_official.py data/ledger/sim_tank.md data/ledger/sim_healer.md data/ledger/sim_melee.md data/ledger/sim_ranged.md data/ledger/sim_caster.md data/official/ tests/frontline/test_sim.py
git commit -m "feat(sim): extract all 21 jobs PvP actions, buffs, and guard effects (Refs #3)"
```

---

### Task 4: ダメージ計算規則行（`SIM-CALC-*`）の外部調査・未判定登録と `ingame-checks.md` 実測手順作成（P1）

**Files:**
- Modify: `data/ledger/sim_system.md`, `data/sources.md`, `data/ingame-checks.md`
- Test: `tests/frontline/test_sim.py`

**Interfaces:**
- Consumes: §2.2 の9行 ID、§4 の確認項目 ID（`IG-SIM-01`〜`04`, `IG-SEC-11`）
- Produces: `sim_system.md` の `SIM-CALC-*` 9行（採否はすべて空欄 `""`、等級は独立系統数に応じ `外部` または `未確認`）、確認用ページ `reports/20261225_1/review/index.html`（gitignored）

- [ ] **Step 1: Write failing check test**

```python
import ledger

CALC_IDS = {
    "SIM-CALC-POTENCY-PER-DMG", "SIM-CALC-VARIANCE-PCT", "SIM-CALC-FL-MOD-COMBINE",
    "SIM-CALC-BUFF-COMBINE", "SIM-CALC-GUARD-HALF-MODE", "SIM-CALC-ROUNDING",
    "SIM-CALC-BARRIER-POTENCY", "SIM-CALC-BARRIER-BH-APPLY", "SIM-CALC-SHEER-WILL-COMBINE",
}


def test_sim_calc_rows_exist_and_link_to_ingame_checks() -> None:
    led = ledger.load_ledger("sim_system", [])
    by_id = {r.id: r for r in led.rows}
    assert CALC_IDS <= set(by_id)
    checks_text = ledger.CHECKS_MD.read_text(encoding="utf-8")
    for ig in ("IG-SIM-01", "IG-SIM-02", "IG-SIM-03", "IG-SIM-04", "IG-SEC-11"):
        assert f"| {ig} |" in checks_text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_sim.py::test_sim_calc_rows_exist_and_link_to_ingame_checks -v`
Expected: FAIL（`SIM-CALC-*` と `IG-SIM-01..04` が未登録）

- [ ] **Step 3: Survey independent non-tool external sources, register URL/date/lineage in `data/sources.md`, add 9 `SIM-CALC-*` rows (verdict `""`) and `IG-SIM-01..04` procedures (plus update `IG-SEC-11` wording if needed)**

ACT / Dalamud / XIVAPI 由来資料は除外する。外部出典の本文は保存せず URL・日付・要約のみ記載する。

- [ ] **Step 4: Run tests, validation, and generate review page**

Run: `pytest tests/frontline/test_sim.py -v && python3 tools/ledger.py validate && python3 tools/review_page.py --out reports/20261225_1/review/index.html`
Expected: PASS、エラー 0、`reports/20261225_1/review/index.html` 生成（`git status` に `review/index.html` が出ないこと）

- [ ] **Step 5: Commit**

```bash
git add data/ledger/sim_system.md data/sources.md data/ingame-checks.md tests/frontline/test_sim.py
git commit -m "docs(sim): add unverified calc rules and in-game check procedures (Refs #3)"
```

---

### Task 5: ゲーム内実測結果と `○/×` 判定の取り込み（P2 — ユーザー関与ゲート①）

**Files:**
- Modify: `data/ingame-checks.md`, `data/ledger/sim_system.md`, `data/ledger/secure.md`, `data/sources.md`, `data/judgments.md`, `data/retired.md`（値訂正時）

**Interfaces:**
- Consumes: ユーザーが書き出した `frontline-review-YYYY-MM-DD.json` および `IG-SIM-01`〜`04`・`IG-SEC-11` 実測結果
- Produces: 判定記録済み・`実測` 格上げ済みの `SIM-CALC-*` 行（採否 `○`）

- [ ] **Step 1: 確認用ページと実測リストをユーザーへ提示し、結果を受け取る**
- [ ] **Step 2: 値訂正がある場合は旧値を `data/retired.md` に登録し、該当行の `採否` を空欄に戻して再判定後に `python3 tools/apply_review.py <json> --dry-run` を実行する**
- [ ] **Step 3: 問題なければ本適用 `python3 tools/apply_review.py <json>` を実行し、実測済み行を `実測` / `7.57 ✔ゲーム内` に更新する**
- [ ] **Step 4: Run `python3 tools/ledger.py validate`**

Expected: エラー 0、`SIM-CALC-*` 採用行がすべて `○` かつ `data/judgments.md` に一致記録あり

- [ ] **Step 5: Commit**

```bash
git add data/ingame-checks.md data/ledger/sim_system.md data/ledger/secure.md data/sources.md data/judgments.md data/retired.md
git commit -m "data(sim): apply in-game verification and user judgments (Refs #3)"
```

---

### Task 6: `1920×912` 1画面3カラム＋ポップオーバー UI モック検証（P3 — ユーザー関与ゲート②）

**Files:**
- Create (gitignored): `reports/20261225_1/mock/sim_mock.html`（および一時生成スクリプト）
- Modify: `reports/20261225_1/plan.md`（決定したレイアウト案①〜③と実測ログを追記）

- [ ] **Step 1: 実台帳の最多スキル数ジョブ×独語/仏語/日本語テキストを用いた3カラム＋絶対配置ポップオーバー＋`[通常]/[LB・ロール]` タブのモックを作成する**
- [ ] **Step 2: Playwright `MEASURE` を wide 4領域（`1920×945`, `1920×912`, `1920×1080`, `1536×801` dpr1.25）と compact `390×844` / `844×390` で実行し、スクリーンショットと数値を取得する**
- [ ] **Step 3: 案①（完全1画面）・案②（中央カード内部のみ縦スクロール）・案③（`body.scroll`）の検証結果をユーザーへ画面付きで提示し、採用レイアウトを確定する**
- [ ] **Step 4: 採用レイアウトの決定を本計画書（Ripple Log / §5.2）に記録しコミットする**

```bash
git add reports/20261225_1/plan.md
git commit -m "docs(sim): record 1-screen UI mock decision (Refs #3)"
```

---

### Task 7: `tools/sim.py` データカタログと Python 基準計算エンジンの実装（P5 先行可）

**Files:**
- Create: `tools/sim.py`
- Test: `tests/frontline/test_sim.py`

**Interfaces:**
- Consumes: `build.Data`, `build.JOB_GROUPS`, `data/ledger/*.md`（`SIM-*`, `ATNK-*`〜`ACST-*`, `COM-JOB-*`, `COM-BH-*`, `SEC-SHEER-WILL-MULT`, `TRI-SNOW-BARRIER-PCT`）
- Produces:
  - `load_sim_spec(d: build.Data, lang: str) -> SimSpec`（全数値を `d.num`/`d.row` 経由で取得し `d.used` に記録。`zh-hant` では `TRI-SNOW-BARRIER-PCT` を除外）
  - `calc_hit(spec: SimSpec, action_id: str, variant: str, att: AttackerState, dfn: DefenderState) -> HitResult`
  - `calc_combo(spec: SimSpec, steps: list[ComboStep], att: AttackerState, dfn: DefenderState) -> ComboResult`
  - `encode_hash(state: SimUrlState) -> str` / `decode_hash(raw: str, spec: SimSpec) -> SimUrlState`

- [ ] **Step 1: Write failing unit & mutation tests in `tests/frontline/test_sim.py`**

```python
import copy
import build
import sim
import pytest
from conftest import retired_rows


def test_calc_hit_respects_fl_mod_combine_rule(data: build.Data) -> None:
    spec_mul = sim.load_sim_spec(data, "ja")
    spec_mul.calc.fl_mod_combine = "乗算"
    spec_add = copy.deepcopy(spec_mul)
    spec_add.calc.fl_mod_combine = "加算"
    att = sim.AttackerState(job="DRK", battle_high=0)
    dfn = sim.DefenderState(job="GNB", battle_high=0)
    r_mul = sim.calc_hit(spec_mul, spec_mul.sample_action("DRK"), "base", att, dfn)
    r_add = sim.calc_hit(spec_add, spec_add.sample_action("DRK"), "base", att, dfn)
    assert r_mul.mid_dmg > r_add.mid_dmg  # 0.85*0.45=0.3825 vs 1-0.15-0.55=0.30


def test_guard_ignore_break_and_halve_in_combo(data: build.Data) -> None:
    spec = sim.load_sim_spec(data, "ja")
    att = sim.AttackerState(job="WAR", battle_high=0)
    dfn = sim.DefenderState(job="WHM", battle_high=0, guard="active")
    # 防御解除→後続: 2撃目から防御解除が反映され、1撃目に遡及しない
    c1 = sim.calc_combo(spec, [sim.ComboStep("full_swing", "base"), sim.ComboStep("war_basic", "base")], att, dfn)
    c2 = sim.calc_combo(spec, [sim.ComboStep("war_basic", "base"), sim.ComboStep("full_swing", "base")], att, dfn)
    assert c1.steps[1].mid_dmg > c2.steps[0].mid_dmg


def test_special_execution_actions(data: build.Data) -> None:
    spec = sim.load_sim_spec(data, "ja")
    # 侍・斬鉄剣（崩し条件）、忍者・星遁天誅（閾値未満で即死、以上で不発）の境界を確認
    zante = sim.calc_hit(spec, "sam_zantetsuken", "kuzushi", sim.AttackerState("SAM"), sim.DefenderState("PLD"))
    assert zante.mid_dmg == spec.jobs["PLD"].max_hp
    assert "COM-JOB-PLD-TAKEN" not in zante.src_ids


def test_barrier_and_four_tier_ko_verdict(data: build.Data) -> None:
    spec = sim.load_sim_spec(data, "ja")
    res = sim.calc_combo(spec, [sim.ComboStep("mch_marksman", "base")], sim.AttackerState("MCH", 5), sim.DefenderState("WHM", snow_blessing=True))
    assert res.effective_hp == spec.jobs["WHM"].max_hp + (spec.jobs["WHM"].max_hp * spec.snow_barrier_pct // 100)
    assert res.verdict in {"guaranteed_ko", "median_ko", "high_roll_ko", "survives"}


@pytest.mark.parametrize("rid", ["SIM-HP-PLD", "SIM-CMN-GUARD-MIT", "SIM-CALC-FL-MOD-COMBINE"])
def test_sim_refuses_unapproved_rows(data: build.Data, rid: str) -> None:
    d = build.Data([], data.sources)
    d.rows = copy.deepcopy(data.rows)
    d.rows[rid].verdict = ""
    with pytest.raises(build.BuildError, match=rid):
        sim.load_sim_spec(d, "ja")


def test_sim_payload_has_no_retired_values(data: build.Data) -> None:
    payload_json = sim.build_payload_json(sim.load_sim_spec(data, "ja"))
    for e in retired_rows():
        if e["範囲"] == "全体":
            assert e["旧値"] not in payload_json


def test_url_hash_roundtrip_and_invalid_fallback(data: build.Data) -> None:
    spec = sim.load_sim_spec(data, "ja")
    st = sim.SimUrlState(att=sim.AttackerState("DRG", 3, sheer_will=True), dfn=sim.DefenderState("WHM", guard="active"), steps=[])
    assert sim.decode_hash(sim.encode_hash(st), spec) == st
    fallback = sim.decode_hash("#a=<script>&d=INVALID&c=!!!", spec)
    assert fallback.att.job in spec.jobs and fallback.dfn.job in spec.jobs
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_sim.py -k "calc_hit or guard_ignore or execution or barrier or refuses_unapproved or payload or url_hash" -v`
Expected: FAIL（`tools/sim.py` 未作成）

- [ ] **Step 3: Implement `tools/sim.py` data catalog, reference calculation engine, payload serializer, and hash codec**

数値定数はすべて `d.num(rid, unit)` / `d.row(rid)` 経由で読み、アクション ID と条件分岐のトグル定義のみをコードに持つ。

- [ ] **Step 4: Run tests to verify all pass**

Run: `pytest tests/frontline/test_sim.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tools/sim.py tests/frontline/test_sim.py
git commit -m "feat(sim): add ledger-driven damage and combo reference engine (Refs #3)"
```

---

### Task 8: 7言語公式用語の機械収集と UI・条件文の翻訳整備（P4）

**Files:**
- Modify: `tools/extract_sim_official.py`, `data/i18n/terms.md`, `data/i18n/ui.md`, `data/i18n/text.md`, `tests/frontline/test_build.py`
- Create: `reports/20261225_1/zh-hant-unconfirmed.md`（台湾公式未掲載語がある場合のみ）

**Interfaces:**
- Consumes: Task 2・Task 3 のアクション/バフ集合、§6 の7言語公式ガイド URL
- Produces: `data/i18n/terms.md` の全 `act-<JOB>-*`, `buff-<JOB>-*`, `roleact-*`, `cmnact-*`, `term-不退転`, `term-雪精の祝福` 行、更新された `tests/frontline/test_build.py` の `cn_expected_source(key)`

- [ ] **Step 1: Extend `cn_expected_source` expectations with a failing test in `tests/frontline/test_build.py`**

```python
def test_cn_expected_source_handles_sim_keys() -> None:
    assert cn_expected_source("act-PLD-ROYAL-AUTHORITY") == CN_JOB_URL.format("paladin")
    assert cn_expected_source("buff-BRD-FINAL-FANTASIA") == CN_JOB_URL.format("bard")
    assert cn_expected_source("term-不退転") == CN_EVENT_URL.format("4_1")
    assert cn_expected_source("term-雪精の祝福") == CN_EVENT_URL.format("4_5")
    assert _source_mismatches([("act-PLD-ROYAL-AUTHORITY", "zh-hans: " + CN_JOB_URL.format("warrior"))]) == ["act-PLD-ROYAL-AUTHORITY"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_build.py::test_cn_expected_source_handles_sim_keys -v`
Expected: FAIL（`KeyError`）

- [ ] **Step 3: Implement 7-language official term extraction in `tools/extract_sim_official.py`, update `terms.md`, update `cn_expected_source`, and record any `zh-hant` unconfirmed terms in `reports/20261225_1/zh-hant-unconfirmed.md`**

台湾公式（7.2）未掲載の 7.3〜7.55 用語は `出典` に `zh-hant: 未確認（自動翻訳）` と残す（手書きで公式扱いにしない）。

- [ ] **Step 4: Run `pytest tests/frontline/test_build.py -k "zh_hans_terms or source_check or cn_expected"`**

Expected: PASS（全キーが正しい中国版公式 URL を指す）

- [ ] **Step 5: Commit**

```bash
git add tools/extract_sim_official.py data/i18n/terms.md tests/frontline/test_build.py reports/20261225_1/
git commit -m "feat(i18n): collect 7-language official PvP action and buff terms (Refs #3)"
```

---

### Task 9: `tools/build.py`・`assets/site.css` への `/<lang>/sim/` 組み込みとヘッダ導線追加（P5）

**Files:**
- Modify: `tools/sim.py`, `tools/build.py`, `assets/site.css`, `data/i18n/ui.md`, `data/i18n/text.md`, `tests/frontline/test_build.py`

**Interfaces:**
- Consumes: `sim.load_sim_spec`, `sim.build_payload_json`, `build.nav`, `build.footer`, `i18n.C`
- Produces: `sim.sim_page(d: build.Data, prefix: str) -> str`、`build.build_lang()` での `base / "sim" / "index.html"` 生成（`sources/index.html` より先に呼び出典を集計）、`build.nav()` の `i18n.C("ヘッダ", "ダメージ計算")` リンク

- [ ] **Step 1: Write failing build tests in `tests/frontline/test_build.py`**

`test_every_language_has_every_page` の `common` に `"sim/index.html"` を追加し、以下を新規追加:

```python
def test_zh_hant_sim_omits_triumph_snow_blessing(site: dict[Path, str]) -> None:
    hant = site[FRONT / "zh-hant" / "sim" / "index.html"]
    ja = site[FRONT / "ja" / "sim" / "index.html"]
    assert "TRI-SNOW-BARRIER-PCT" in ja
    assert "TRI-SNOW-BARRIER-PCT" not in hant


def test_sim_sources_appear_in_sources_page(site: dict[Path, str]) -> None:
    src = site[FRONT / "ja" / "sources" / "index.html"]
    assert "OF-GUIDE-PVP-SYS" in src
```

また `test_foreign_pages_keep_every_source` で `rel == "sim/index.html"` かつ `lg == "zh-hant"` の場合のみ `TRI-SNOW-BARRIER-PCT` を差し引いた厳密一致へ更新する。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_build.py -k "every_language_has_every_page or zh_hant_sim or sim_sources" -v`
Expected: FAIL（`sim/index.html` 未生成）

- [ ] **Step 3: Implement `sim.sim_page()`, wire `tools/build.py` (`nav`, `page_title`, `og_description`, `og_image_url`, `build_lang`), add `.panel.sim` styles (wide 3-col / Task 6 decided fallback / compact 1-col & landscape 2-col) in `assets/site.css`, run `python3 tools/i18n.py collect` and fill 6-language UI/text translations**

初期表示の数値はすべて `data-src` または `data-ui` を持つ要素に出力し、`test_every_number_has_a_source` と `test_foreign_pages_have_no_japanese` を満たす。

- [ ] **Step 4: Build site and run non-browser checks**

Run: `python3 tools/build.py && python3 tools/i18n.py check && pytest tests/frontline/test_build.py -k "not ogp" -q`
Expected: `訳の表: エラーなし`、`test_build.py`（OGP 画像未生成分以外）PASS

- [ ] **Step 5: Commit**

```bash
git add tools/sim.py tools/build.py assets/site.css data/i18n/ tests/frontline/test_build.py ja en de fr ko zh-hans zh-hant about.html
git commit -m "feat(sim): generate 7-language /sim/ pages and header link (Refs #3)"
```

---

### Task 10: クライアントJS対話機能・`fl-myjobs` 連携・URLハッシュ共有・OGP画像生成（P5）

**Files:**
- Modify: `tools/sim.py`, `tools/generate_ogp.py`, `tests/frontline/test_build.py`
- Generated: `assets/ogp/<lang>-sim.png`（7ファイル）、`<lang>/sim/index.html`（7ファイル）

**Interfaces:**
- Consumes: `sim.SIM_DATA` JSON、`localStorage['fl-myjobs']`、`generate_ogp.ACCENTS`
- Produces: ES5互換クライアント JS（`tools/sim.py` 内の計算関数＋ポップオーバー＋カード内タブ＋コンボ編集＋ハッシュ `replaceState`＋`.ftr .share a.sbtn` URL動的同期）、`generate_ogp.SCOPES` の `"sim"` スコープ

- [ ] **Step 1: Update `test_ogp_meta_and_images` in `tests/frontline/test_build.py` to expect `sim` OGP images**

`["home", *build.RULE_ORDER, "sim"]` が7言語分 `assets/ogp/<lang>-sim.png` に存在し、`1200×630` PNG であることを検査する。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/frontline/test_build.py::test_ogp_meta_and_images -v`
Expected: FAIL（`<lang>-sim.png` 不足）

- [ ] **Step 3: Implement full client JS in `tools/sim.py`, add `"sim"` to `SCOPES` / `ACCENTS` and a `scope == "sim"` title/subtitle branch in `render()` of `tools/generate_ogp.py`, and regenerate OGP images + pages**

Run: `python3 tools/generate_ogp.py && python3 tools/build.py`

- [ ] **Step 4: Run verification**

Run: `python3 tools/build.py --check && pytest tests/frontline/test_build.py -q`
Expected: `生成物は最新`、全件 PASS

- [ ] **Step 5: Commit**

```bash
git add tools/sim.py tools/generate_ogp.py assets/ogp/ ja en de fr ko zh-hans zh-hant tests/frontline/test_build.py
git commit -m "feat(sim): add interactive combo JS, URL hash sharing, and OGP images (Refs #3)"
```

---

### Task 11: Playwright ブラウザ自動検査（Python/JS計算一致・wide 4領域・compact 全環境・操作検査）（P6）

**Files:**
- Modify: `tests/frontline/test_pages.py`

**Interfaces:**
- Consumes: `sim.calc_combo`, `sim.load_sim_spec`, `open_page`, `MEASURE`, `MEASURE_COMPACT`
- Produces: `"sim/index.html"` を `PAGE_NAMES`・`COMPACT_REPRESENTATIVE` に追加、`.panel.sim` 用 `sideBySide` / `taps` 対応、以下の4検査群:
  1. `test_sim_js_matches_python_reference`
  2. `test_sim_popovers_and_tabs_fit_stage`
  3. `test_sim_myjobs_and_url_hash_restore`
  4. `test_sim_compact_tap_targets_and_mutation`

- [ ] **Step 1: Add the simulator browser tests and update `MEASURE_COMPACT` in `tests/frontline/test_pages.py`**

`test_sim_js_matches_python_reference` では全5ロール代表ジョブ、高揚 I/V、不退転、雪精の祝福、防御無視/解除/半減コンボ（順序入替含む）、固定割合/即死スキルについて、ブラウザ表示の `(min, mid, max)`・実効HP・撃破判定が `sim.calc_combo()` と完全一致することを検証する。

- [ ] **Step 2: Run Playwright suite to surface any layout/overflow/JS issues**

Run: `pytest tests/frontline/test_pages.py -v`
Expected: 既存全ページ×7言語×4領域を含め PASS。もし独語/仏語ヘッダやポップオーバー、compact のタップ領域で失敗が出たら記録して最小 CSS 修正を行う。

- [ ] **Step 3: Fix any CSS / JS issues found in Step 2, regenerate via `python3 tools/build.py`, and re-run `pytest tests/frontline/test_pages.py -q`**

Expected: 全件 PASS（`test_fits_one_screen`, `test_compact_*`, `test_sim_*` の退行ゼロ）

- [ ] **Step 4: Commit**

```bash
git add tests/frontline/test_pages.py assets/site.css tools/sim.py ja en de fr ko zh-hans zh-hant
git commit -m "test(sim): add Playwright parity, layout, popover, hash, and compact checks (Refs #3)"
```

---

### Task 12: 保守文書更新と最終統合検証（P6）

**Files:**
- Modify: `README.md`（日英両セクション）, `data/README.md`, `.agents/skills/frontline-maintenance/SKILL.md`
- Generated: `about.html`（`build.py` 再実行で反映）

**Interfaces:**
- Consumes: 実装済みの全台帳・ツール・検査結果
- Produces: 更新済み保守文書（パッチ 8.0 以降でもスキル威力・HP・用語を再抽出できる手順を含む）

- [ ] **Step 1: Update `README.md`, `data/README.md`, and `.agents/skills/frontline-maintenance/SKILL.md`**

ファイル地図へ新規6台帳・`tools/sim.py`・`tools/extract_sim_official.py`・`reports/20261225_1/plan.md` を追加。繁体字で `未確認（自動翻訳）` となった用語がある場合は `README.md`（日英）に明記する。

- [ ] **Step 2: Rebuild and run the full verification suite**

Run:
```bash
python3 tools/build.py && python3 tools/build.py --check && python3 tools/ledger.py validate && python3 -I tools/check_official.py && python3 tools/i18n.py check && pytest tests/frontline -q && ruff check tools tests/frontline && pyright
```
Expected: すべて終了コード 0（`不一致 0`、`エラーなし`、`生成物は最新`）

- [ ] **Step 3: 検証報告に「確かめたこと」と「確かめていないこと（iOS/Android 実機、ネイティブ話者校閲等）」を明記する**
- [ ] **Step 4: Commit**

```bash
git add README.md data/README.md .agents/skills/frontline-maintenance/SKILL.md about.html
git commit -m "docs(sim): update README and maintenance skill for damage simulator (Refs #3)"
```

---

## 8. テスト体系マトリクスと完了条件

| 検査層 | 実行コマンド | 合格条件 / 検出対象 |
| --- | --- | --- |
| 台帳検証 | `python3 tools/ledger.py validate` | 全12本エラー 0、非公式 `○` 行が `judgments.md` と完全一致、表示文の古さ・数足し込み 0 |
| 公式原文照合 | `python3 -I tools/check_official.py` | `sim_system`＋ロール5本＋既存6本すべて `不一致 0` |
| 多言語整合 | `python3 tools/i18n.py check` | 全7言語で欠落・古い訳・差し込み不一致・数足し込み 0 |
| 単体・変異 | `pytest tests/frontline/test_sim.py -q` | 合成則・コンボ順序遷移・特殊即死・未承認行拒否・埋め込みJSON旧値不在・ハッシュ復元 |
| ビルド整合 | `pytest tests/frontline/test_build.py -q` | 全7言語ページ集合、`zh-hant` 差分、全数字 `data-src`/`data-ui`、`cn_expected_source`、OGP `1200×630` PNG、共有リンク |
| ブラウザ検査 | `pytest tests/frontline/test_pages.py -q` | Python/JS 計算完全一致、wide 4領域×7言語（24px・スクロール0/決定案）、ポップオーバー/タブ開閉、compact 全環境（16px・44px・横スクロール0・横向き2列）、`fl-myjobs`/ハッシュ復元 |
| 生成物一致・静的解析 | `python3 tools/build.py --check && ruff check tools tests/frontline && pyright` | 生成物最新、lint/型チェックエラー 0 |

---

## 9. 自己点検（Self-Review 記録）と確認事項

### 自己点検結果（`writing-plans` 6項目）

1. **Spec coverage:** Issue #3 の決定事項 A1〜A5（URL/1画面チャレンジ、一覧＋コンボ合計/割合/撃破判定、固有/共通/ロール/ルール/シナジーバフ、台帳＋実測手順＋`○`判定、全7言語同時＋`zh-hant` 差分）および §6（P1〜P6）はすべて Tasks 1〜12 に対応付けた。
2. **Step scan:** 各タスクは具体的なテスト名・アサーション・インターフェース・実行コマンド・期待結果を記載しており、実装時に迷う「TBD」や曖昧な丸投げ記述を残していない。
3. **Type consistency:** 台帳接頭辞（`SIM-`, `ATNK-`, `AHLR-`, `AMEL-`, `ARNG-`, `ACST-`）、`SIM-CALC-*` 9行 ID、`IG-SIM-01`〜`04`、`tools/sim.py` の関数シグネチャ（`load_sim_spec`, `calc_hit`, `calc_combo`, `encode_hash`, `decode_hash`, `sim_page`）は全タスク間で一致。
4. **Review Focus:** 5大失敗モード（Python/JS計算乖離、コンボ順序遷移、固定割合/即死スキル、独仏ヘッダあふれ、`zh-hant` `data-src` 検査衝突）すべてに対応するテスト名と所有タスクを紐付けた。
5. **Impact & mechanical guards:** `Ripple Log` の8項目（`review_page.py` パス不具合、`apply_review.py` 接頭辞、`.gitignore`、`cn_expected_source`、`test_foreign_pages_keep_every_source`、`MEASURE_COMPACT`、`test_footer_share_links`、`generate_ogp.py`）すべてを該当タスクへ反映済み。
6. **Proportion:** 計画書内に実装本体の長大なコードを写さず、シグネチャ・テストアサーション・データ契約・手順に絞った。

### 実行環境に関する事前メモ（2026-12-26 確認）

- 現作業環境の `PATH` 上には `python3`（Python 3.12.3）と `convert`（ImageMagick）があり、`uv` および `pytest` は未インストール状態だった。P1 実装・テスト実行前に `uv` または `.venv`（`pyproject.toml` / `uv.lock` の `pytest`, `playwright`）を用意する必要がある。

### 着手前に確認したい2点

1. **台帳分割:** `sim_system.md`（`SIM-`）＋ロール別5本（`ATNK-` / `AHLR-` / `AMEL-` / `ARNG-` / `ACST-`）の計6本に分割する構成でよいか（単一の `sim_actions.md` にまとめる案と比較し、保守時・差分レビュー時・ロール別照合時の見通しを優先した）。
2. **着手範囲:** P1（Tasks 1〜4: ツール修正・公式データ機械抽出・6台帳化・`SIM-CALC-*` 登録・`ingame-checks.md` 追記・確認用ページ生成）までを先行実装し、確認用ページと実測リスト（`IG-SIM-01`〜`04`）を提示する進め方でよいか。
