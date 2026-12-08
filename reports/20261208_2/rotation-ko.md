# 韓国版フロントラインの日替わり（2026-12-08 の見直し）

- きっかけ: 韓国版プレイヤーから、2026-12-07＝ウォーコー・チーテ、12-08＝シールロック、12-09＝外縁遺跡群という情報がユーザーに届いた（ユーザー経由の伝聞）。
- 決定: 韓国版の起点を **2026-12-09（外縁遺跡群）** として台帳に足し（`COM-ROT-ANCHOR-KO`）、韓国語ページの「今日」の印と自動選択を出す（`TODAY_LANGS` に `ko`）。
- 関連: [保守スキル](../../.agents/skills/frontline-maintenance/SKILL.md)、`frontline/data/ledger/common.md`、`frontline/tools/build.py`、[導出スクリプト](check_rotation.py)。

> **2026-12-10 追記**: 12/10＝オンサル・ハカイル と韓国版プレイヤーから申告があり、ユーザーが「信用する」と判断した。起点（12/9）は変わらず、確かめた範囲が 12/7〜10 の4日に伸びた。12/11 以降は引き続き推定。下の「2026-12-10 の追記」を見る。以下の本文は 2026-12-08 時点の記録。

## 尺度規約（比較の前に宣言する）

| 軸 | 規約 |
|---|---|
| 日付 | 切り替えは 0:00。日本版は JST、韓国版は KST。どちらも UTC+9 なので日付の境目は同じ |
| 周期 | 7.5 の公式の8日周期（`COM-ROT-ORDER`）を共通に使う |
| 観測窓 | 2026-12-07〜09（韓国版プレイヤーの申告、ユーザー経由） |
| 資料の系統 | 韓国版プレイヤー1名（伝聞）。独立した2系統ではない |
| 「今日」の計算 | 閲覧時点の UTC+9 の日付と起点の差を、周期の長さで割った余り |

## 前提（宣言しておく仮定）

- [Assumption] 申告の「今日」は **2026-12-08（JST/KST）**。この日付が1日でもずれていれば、起点（2026-12-09）もずれる。
- [Assumption] 韓国版の切り替えは 0:00 KST。ゲーム内では確かめていない（KST は UTC+9 なので、日本版と同じ時刻になる）。

## 導出（台帳から計算）

`python reports/20261208_2/check_rotation.py` の出力（2026-12-08 時点。当時は 12/07〜09 まで）:

```text
ja: 起点 2026-04-29 = secure / 周期 8日 seize→shatter→naadam→triumph→seize→secure→naadam→triumph
  2026-12-07: triumph
  2026-12-08: seize
  2026-12-09: secure
ko: 起点 2026-12-09 = secure / 周期 8日 seize→shatter→naadam→triumph→seize→secure→naadam→triumph
  2026-12-07: triumph
  2026-12-08: seize
  2026-12-09: secure
起点の差: 224日（周期 8日で割った余り 0）
```

- [Fact] 申告の3日は、8日周期の中で「ウォーコー・チーテ→シールロック→外縁遺跡群」になる位置に一致する。ウォーコー・チーテは周期に2回あるが、その次がシールロックで、さらに次が外縁遺跡群になるのは1か所だけなので、この3日で位置が決まる。
- [Observed] 日本版の起点から数えた 2026-12-07〜09 も同じ3日になる（起点の差は8日の倍数）。少なくともこの窓では、日本版と韓国版の位相は同じ。
- [Estimate] 8日周期の全体（4日目以降）も日本版と同じ。韓国版で確かめたのは3日分だけで、韓国版の公式ノートは見ていない。
- [Hypothesis] 韓国版の 7.5 適用が日本版と別の日でも、位相が結果的に一致した（適用日の差が8日の倍数、または周期の切り替え方が同じ）。どちらかは未確認。

## 変えたもの

| 場所 | 変更 |
|---|---|
| `frontline/data/ledger/common.md` | `COM-ROT-ANCHOR-KO`（値 2026-12-09、等級 未確認、出典 `IG-ROT-KO`）を追加。`COM-ROT-ANCHOR` の項目名と条件に「日本版」と明記。根拠の表に1行追加 |
| `frontline/data/sources.md` | `IG-ROT-KO`（韓国版プレイヤーの申告、1系統の伝聞）を追加 |
| `frontline/data/ingame-checks.md` | `IG-ROT-KO`（3日で位置、16日以上で周期の全体を見る手順）を追加 |
| `frontline/data/judgments.md` | `COM-ROT-ANCHOR-KO` の ○（判定日 2026-12-08）を追加（[record_judgment.py](record_judgment.py) で記録） |
| `frontline/tools/build.py` | `rotation(d, lang)` が `COM-ROT-ORDER-<LANG>` / `COM-ROT-ANCHOR-<LANG>` を優先。`TODAY_LANGS` に `ko` |
| `tests/frontline/` | 韓国版の「今日」（2026-12-07〜09）、韓国版の起点、未確認の言語から `ko` を外す検査 |
| `frontline/README.md`、保守スキル | 韓国語の「今日」を出すこと、言語別の起点の扱いを反映 |
| `frontline/ko/**` ほか生成物 | `build.py` で作り直し |

## 確かめていないこと

- 韓国版の8日周期の全体（4日目以降）。共通の `COM-ROT-ORDER` を使っているだけ。
- 韓国版のパッチ番号と、7.5 の周期変更が韓国版でいつ適用されたか。
- 韓国版の切り替え時刻（0:00 KST と仮定）。
- 申告の「今日」が 2026-12-08 であること（前提）。ずれていれば起点を直す。
- 7.58（2026-11-10 公開予定）以降の日本版の値とローテーション。今回は韓国版の行だけを足し、日本版の行の「現行確認」は 7.57 のまま（確かめていない番号は上げない）。
- 韓国版のローテーションについて、公式（韓国版のパッチノート）の原文照合はしていない。

## 検証

- `python frontline/tools/ledger.py validate` → エラー 0（台帳 6 本・371 行・出典 179 件・未判定 0 行）
- `python frontline/tools/i18n.py check` → エラーなし
- `python frontline/tools/build.py --check` → 生成物は最新
- `python -m pytest tests/frontline` → 626 passed（ブラウザの検査を含む）
- `python -m ruff check`（変更した Python） → All checks passed

2ラウンド目の査読はしていない（今回の変更は台帳1行と言語別の行の選択だけで、独立した査読者を置いていない）。

## 2026-12-10 の追記（4日目）

- [Observed] 韓国版プレイヤーの申告（ユーザー経由、2026-12-10）: 2026-12-10 はオンサル・ハカイル。ユーザーが「信用する」と判断した（2026-12-10）。
- [Observed] 台帳の起点（12/9＝外縁遺跡群）から数えると 12/10 はオンサル・ハカイルで、申告と一致する。確かめた範囲は 12/7〜10 の4日になった（12/9→12/10 の遷移も公式の8日周期と一致）。
- 起点・周期の順序は変えない。12/11 以降は日本版の公式の順序からの推定のまま（等級は未確認。1系統の伝聞）。
- 更新: 台帳のコメント・出典（`IG-ROT-KO`）、ゲーム内確認リスト、公開 README（4日分）、テスト（12/10 の検査を追加）。
- 検証: `check_rotation.py` の出力（下）、`pytest tests/frontline` → 全件通過（手元の作業ツリーで 642 件。未コミットの横向き2列の検査を含む）、`build.py --check` → 生成物は最新。

```text
ja: 起点 2026-04-29 = secure / 周期 8日 seize→shatter→naadam→triumph→seize→secure→naadam→triumph
  2026-12-07: triumph
  2026-12-08: seize
  2026-12-09: secure
  2026-12-10: naadam
ko: 起点 2026-12-09 = secure / 周期 8日 seize→shatter→naadam→triumph→seize→secure→naadam→triumph
  2026-12-07: triumph
  2026-12-08: seize
  2026-12-09: secure
  2026-12-10: naadam
起点の差: 224日（周期 8日で割った余り 0）
```
