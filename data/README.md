# 値台帳の見方と確認のしかた

早見表のページに載せる値は、すべてこのフォルダの表（値台帳）から生成する。ページに数値を手で書くことはない。

## ファイル

| ファイル | 中身 |
|---|---|
| [ledger/common.md](ledger/common.md) | ルール共通（順位別LB補正・戦意高揚・戦意値の獲得量・ジョブ補正・LB基準時間・ローテーション） |
| [ledger/secure.md](ledger/secure.md) | 外縁遺跡群（制圧戦） |
| [ledger/seize.md](ledger/seize.md) | シールロック（争奪戦） |
| [ledger/shatter.md](ledger/shatter.md) | フィールド・オブ・グローリー（砕氷戦） |
| [ledger/naadam.md](ledger/naadam.md) | オンサル・ハカイル（終節戦） |
| [ledger/triumph.md](ledger/triumph.md) | ウォーコー・チーテ（演習戦） |
| [ledger/sim_system.md](ledger/sim_system.md) | 与ダメージ計算の共通・システム（21ジョブ最大HP・防御・15ロールアクション・暫定計算規則9件） |
| [ledger/sim_tank.md](ledger/sim_tank.md) | 与ダメージ計算（タンク4ジョブのPvPアクション・LB） |
| [ledger/sim_healer.md](ledger/sim_healer.md) | 与ダメージ計算（ヒーラー4ジョブのPvPアクション・LB） |
| [ledger/sim_melee.md](ledger/sim_melee.md) | 与ダメージ計算（近接物理DPS6ジョブのPvPアクション・LB） |
| [ledger/sim_ranged.md](ledger/sim_ranged.md) | 与ダメージ計算（遠隔物理DPS3ジョブのPvPアクション・LB） |
| [ledger/sim_caster.md](ledger/sim_caster.md) | 与ダメージ計算（遠隔魔法DPS4ジョブのPvPアクション・LB） |
| [sources.md](sources.md) | 出典台帳（値台帳の「出典」列の ID をここで引く） |
| [ingame-checks.md](ingame-checks.md) | ゲーム内でしか確かめられない値の確認手順 |
| [official/](official/) | 公式（スクウェア・エニックス）の原文抜粋。© SQUARE ENIX |
| [retired.md](retired.md) | 旧値の登録簿（訂正・撤回・パッチで使わなくなった値と理由）。公開ページに残っていないことを検査する |
| [judgments.md](judgments.md) | 判定の記録（あなたが ○／× を付けたときの値）。取り込みのツールが書く。手で書き換えない |

## 確認のしかた（○×とコメント）

### おすすめ: 確認用ページで付ける

表が大きくてエディタでは付けにくいので、ブラウザで1行ずつ付けられるページを用意した。

1. `python tools/review_page.py` を実行する（台帳から `reports/20261225_1/review/index.html` を作る）。
2. そのファイルをブラウザで開く。ルールで絞り込み、「未判定だけ」を表示し、行ごとに **○ / ×** を押す。値を直したいときはコメント欄に書く。根拠と出典は各行の「根拠と出典」を開くと見られる。判定はブラウザに自動で保存される（途中でやめてよい）。
3. 終わったら「判定を書き出す」を押す。`frontline-review-日付.json` がダウンロードされる。
4. `python tools/apply_review.py <そのファイル>` で台帳に取り込む（Claude にファイルを渡してもよい）。判定したあとで値が変わった行は取り込まず、警告を出す。

### 表を直接書き換える場合

各台帳の「## 値」の表で、**採否**列と**コメント**列だけを書き換える。

- 採用するなら `○`、採用しないなら `×` を書く。
- 値を直したいときは、コメント列に書く（例: `× 正しくは -8`、`○ ただし表示は「約5秒」に`）。値の列は直接書き換えなくてよい（出典を確かめてから反映する）。
- 公式の行は、原文との照合が済んだものを既定で `○` にしてある。違和感があれば `×` に変えてコメントを書く。
- 判断がつかない行は空欄のままでよい。空欄と × の行はページに出さない（生成器が止まるので、出しようがない）。
- 公式でない行（外部・実測・未確認）は、○ を付けたときの値を判定の記録（judgments.md）に残す。あとで値だけが書き換わると、記録と合わなくなって検査で止まる（あなたが見ていない値は公開されない）。値を直したら採否を空欄に戻し、確認用ページで判定し直す。

## 表の列の意味

| 列 | 意味 |
|---|---|
| 等級 | **公式**（公式ガイド・パッチノート・ジョブガイド・HotFix 告知の値）／**外部**（公式ではないが、現行期の独立した2系統以上の資料が一致）／**実測**（あなたがゲーム内で確認した値）／**未確認**（1系統だけ・食い違い・古い資料のみ・見つからない） |
| 最終変更 | その値が最後に公式で変わったパッチ（記録がなければ「記録なし」） |
| 現行確認 | 現在のパッチ（7.57）で有効かどうかの確認状況。✔＝確認済み、△＝外部の現行期の資料だけ、？＝未確認 |
| 出典 | 出典台帳の ID。OF- は公式、EX- は外部、IG- はゲーム内確認 |

「## 根拠」の表に、公式の原文抜粋と備考（検証役の訂正・食い違いの説明・ゲーム内確認の手順）がある。

## 表示文（ページでの短い言い方）

文字を大きくしたページに長い文は入らないので、一部の行には「## 表示文」の表で短い言い方を決めてある（確認用ページでは「ページでの表示」として出る）。

- 表示文は値を言い換えただけで、事実を足さない。値にない数は書けない（検査で止まる）。
- 値を書き換えると、表示文の「元の値」と合わなくなり、検査で止まる。表示文を見直してから `python tools/ledger.py set-display <ID> <表示文>` で書き直す（元の値は今の値になる）。

## ゲーム内確認

[ingame-checks.md](ingame-checks.md) の「結果」「確認日」「パッチ」の列に書き込むと、該当する行を「実測」に格上げする。外部ツール（ACT・Dalamud など）は使わず、録画とゲーム内の表示（スコアHUD・バトルログ・チャットのタイムスタンプ）で確かめる。

## ページの作り方

- `python tools/build.py` … 台帳から公開ページを作る。各言語（ja・en・de・fr・ko・zh-hans・zh-hant）の `<言語>/` の下に、トップ（今日のルール。zh-hans・zh-hant は印と自動選択なし）・`<ルール>/`・`jobs/`・`unknowns/`・`sources/`、与ダメージ計算は `sim/<言語>/`（入口 `sim/index.html`、旧 `<言語>/sim/` からは転送）。`index.html` は言語を振り分ける入口、`404.html` は存在しない URL 用、`<ルール>/` などは前の日本語のページの場所の案内（`ja/` へ移る）。採否が ○ の行しか使わない。
- `python tools/build.py --check` … 生成物が台帳と合っているかだけを確かめる。
- ページの中身（どの行をどこに出すか）は `tools/pages.py`（ルール別）と `tools/sim.py`（与ダメージ計算）、見た目は `assets/site.css`。
- フッタの共有（X へのポスト、Discord 用テキストのコピー、URL のコピー）と canonical・OGP / Twitter Card のメタは `build.py` が作る。OGP 画像（`assets/ogp/`、1200×630、言語×ページ種別）は `python tools/generate_ogp.py` で作る（ImageMagick の `convert` と Noto Sans CJK / DejaVu Sans が必要）。
- 等級（公式・外部・実測・未確認）は台帳にだけ残し、ページには印も凡例も出さない（2026-10-29 の指示。情報のノイズになるため。間違いは指摘を受けたら直す。派生値の「計算」は生成時に付く）。出すときは `build.py` の `SHOW_GRADES` を True にする。

- ページの下の「このサイトについて」は [../README.md](../README.md)（公開向けの説明・権利・出典・間違いの知らせ方）を [about.html](https://flref.allaganeye.cc/about.html) として表示する（`build.py` が README を HTML にして `about.html` を生成する）。「© SQUARE ENIX」はスクウェア・エニックスの著作物利用条件 3-1 で各ページに1か所必要なので、ページの下に残す。

## デプロイ（Cloudflare Pages）

公開先は Cloudflare Pages のプロジェクト `flref`（`https://flref.allaganeye.cc/`）。GitHub と Git 連携していない（Git Provider: No）ので、`main` にマージしても自動ではデプロイされない。マージ後、`main` を最新にしてから手元でデプロイする。

1. `git switch main && git pull --ff-only`
2. `python tools/build.py && python tools/build.py --check`
3. `npx --yes wrangler@4 pages deploy . --project-name flref --branch main`
   - リポジトリ直下をそのまま配信する（`dist/` などはない）。
   - Cloudflare のログイン状態は `npx --yes wrangler@4 whoami` で確認できる。
4. `npx --yes wrangler@4 pages deployment list --project-name flref` で最新のデプロイの Source が今のコミットになっていることを確かめ、`https://flref.allaganeye.cc/ja/` を開いて反映を確認する。

wrangler のローカルキャッシュ `.wrangler/` はコミットしない。

## 多言語（英語・ドイツ語・フランス語・韓国語・中国語〈簡体字・繁体字〉）

ページは日本語（`ja/`）・英語（`en/`）・ドイツ語（`de/`）・フランス語（`fr/`）・韓国語（`ko/`）・簡体字（`zh-hans/`）・繁体字（`zh-hant/`）で作る。訳は [i18n/](i18n/) の表に置く。

| ファイル | 中身 |
|---|---|
| [i18n/terms.md](i18n/terms.md) | ゲームの用語（マップ名・ルール名・ジョブ名・LB 名・オブジェクト名など）。各言語の公式サイトの表記をそのまま写す（出典の URL つき） |
| [i18n/ui.md](i18n/ui.md) | 画面の言い回し。キーは日本語の雛形（{0} などに値が入る）。∅ は「その言語では何も出さない」 |
| [i18n/text.md](i18n/text.md) | 台帳の文章の値（表示文）の訳。行 ID で引き、訳したときの日本語（元の文）を持つ |

- 日本語の表示文や言い回しを変えると、訳が古くなって生成が止まる。`python tools/i18n.py collect` で足りない行を表に足し、訳を書いてから、`text.md` の「元の文」を今の日本語に書き換える。
- 訳には元の日本語にない数を書けない。{0} などの差し込みは元と同じものを使う（`python tools/i18n.py check`）。
- 日本語以外の文は自動翻訳（ページの下に明記）。ゲームの用語だけは各言語の公式の表記。
- 入口（`index.html`）は、言語を選んだことがなければブラウザの言語の版に移る（対応していない言語は英語）。各ページの下の JA / EN / DE / FR / KO / 简 / 繁 で選ぶと記憶する。

## 機械検査

- `python tools/ledger.py validate` … 列・ID・等級・出典の参照・原文抜粋の有無・表示文の古さ・判定の記録との一致（公式でない ○ の行）・値に使えない文字（改行・波括弧）を検査する。
- `python -I tools/check_official.py` … 公式の行の原文抜粋が、公式ページに今も載っているかを照合する。
- `python -m pytest tests/frontline` … ページの数字がすべて ○ の行に辿れるか、× の行と旧値がページにないか、wide の4表示領域でスクロールなし・画面上24px以上か、compact（スマホ）で全言語・全ルールの横スクロールなし・文字16px以上・タップ44px以上・文字の重なりがないか、横向き（幅760px以上）で PC と同じ並びの2列になるか、今日のルールが合っているかなど（ブラウザを使う検査は Chrome か Edge が要る）。

保守の手順（パッチ後の更新）は `.agents/skills/frontline-maintenance/` にある。
