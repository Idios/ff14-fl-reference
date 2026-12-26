"""値台帳から公開ページ（リポジトリ直下）を生成する。

使い方:
    python tools/build.py           # ページを生成する
    python tools/build.py --check   # 生成物が台帳と合っているかだけ確かめる（違えば終了コード 1）

生成するもの:
    index.html                  入口。ブラウザの言語（選んだ言語があればそれ）の版へ移る
    404.html                    存在しない URL 用の 404 ページ（Cloudflare Pages の SPA フォールバックによる再帰リダイレクトを防ぐ）
    about.html                  このサイトについて（権利・出典）。README.md を HTML にして出す（日本語のみ）
    sim/index.html              ダメージ計算の入口。選んだ言語かブラウザの言語の /sim/<lang>/ へ移る
    sim/<lang>/index.html       与ダメージ計算（シミュレータ）
    <lang>/index.html           トップ（今日のルール。印と自動選択は TODAY_LANGS の言語だけ。5ルール分を内包し、タブで切り替える）
    <lang>/<rule>/index.html    ルール別のページ（secure / seize / shatter / naadam / triumph）
    <lang>/jobs/index.html      ジョブ補正の一覧（自分のジョブを選ぶ）
    <lang>/unknowns/index.html  未確定の仕様と情報提供（GitHub Issues への案内）
    <lang>/sources/index.html   ページに出している値の出典の一覧
    <lang>/sim/index.html       旧 URL からの案内（sim/<lang>/ へ移る）
    lang は ja / en / de / fr / ko / zh-hans / zh-hant（訳は data/i18n/）。2026-10-29 まで日本語版があった <rule>/ などは、
    ja/ の同じページへ移る案内のページにする（公開済みの URL を切らない）

画面:
    wide（幅1280px以上かつ高さ608px以上）は 1920×912 の固定キャンバスを縮小し、compact はページ全体を1列（横向きは PC と同じ並びの2列）に組み替える（ランクのタイルは3列）。
    境界の正典は WIDE_MIN_W / WIDE_MIN_H（site.css と JS が同じ条件。tests/frontline が一致を検査する）。

守ること（frontline-maintenance スキル、リポジトリの AGENTS.md 規約1）:
- 値は値台帳（data/ledger/*.md）からだけ取る。採否が ○ の行しか使えない。× や空欄の行を参照すると止まる。
- 派生値（1分あたり・合計・残り時間・LB の秒数など）はここで計算する。ページに数を手で書かない。
- 数を出す要素には data-src（元の行 ID を空白区切り）を付ける。tests/frontline がこれで全数字の出どころを確かめる。
- 文章の値は、台帳の「表示文」（短い言い方）があればそれを、なければ値をそのまま出す。
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from urllib.parse import quote, urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n
import ledger
from i18n import F, H, L, U

FRONT = ledger.ROOT  # リポジトリ直下
ASSETS = FRONT / "assets"
RULE_ORDER = ["secure", "seize", "shatter", "naadam", "triumph"]

# サービスごとの実装状況（2026-11-17）。台湾版は公式の更新筆記が 7.3／7.25 まで（7.4 以降は無い）で、
# 7.5 で追加された演習戦（triumph）がまだ無い。確認できるまで、その言語ではページもタブも出さない。
RULES_BY_LANG = {"zh-hant": ["secure", "seize", "shatter", "naadam"]}

# 「今日」の印と自動選択を出す言語。日本版と韓国版は位相を確認済み（韓国版は 2026-12-07〜10 の申告。
# COM-ROT-ANCHOR-KO）。zh-hans は位相が未確認、zh-hant は周期自体が違う（7.5 未実装）ため出さない。
TODAY_LANGS = {"ja", "en", "de", "fr", "ko"}


def rules_for(lang: str | None = None) -> list[str]:
    """その言語で出すルール（未実装のサービスでは減る）。"""
    return RULES_BY_LANG.get(lang or i18n.lang(), RULE_ORDER)


def show_today(lang: str | None = None) -> bool:
    """その言語で「今日」の印と自動選択を出すか。"""
    return (lang or i18n.lang()) in TODAY_LANGS
CANVAS_W, CANVAS_H = 1920, 912  # 最大化したブラウザの表示領域（1920×945 前後）に合わせた固定キャンバス
# 狭い画面では縮小せず、1列に組み替えて縦スクロールする（reports/20261208_1/plan.md）。
# 固定キャンバスを保てるのは scale = min(w/1920, h/912) >= 16/24 のときだけ。変えるのはこの2つ。
DESIGN_MIN_FONT = 24  # wide の最小文字（site.css の --fs-min）
COMPACT_MIN_FONT = 16  # compact の最小文字（CSS px）
WIDE_MIN_W = CANVAS_W * COMPACT_MIN_FONT // DESIGN_MIN_FONT  # 1280
WIDE_MIN_H = CANVAS_H * COMPACT_MIN_FONT // DESIGN_MIN_FONT  # 608
# compact の横向き（スマホ横・タブレット横）で PC と同じ並びにする最小幅。
# 2列それぞれを、縦向きで実績のある最小幅 360px 以上にする（360×2＋間隔12＋左右の余白24 = 756 以上）
# これ未満は1列のまま（狭い機種の横向きでも、2列にすると文字が潰れるため）。site.css のメディアクエリと一致をテストが検査する
COMPACT_LANDSCAPE_MIN_W = 760

GRADE_ICON = {"外部": "g-ext", "実測": "g-obs", "計算": "g-calc", "未確認": "g-unk"}
GRADE_TITLE = {
    "外部": "外部資料（独立した複数の資料が一致）",
    "実測": "ゲーム内で確認",
    "計算": "台帳の値から計算",
    "未確認": "未確認（資料が少ない）",
}
GRADE_RANK = {"公式": 0, "計算": 1, "実測": 2, "外部": 3, "未確認": 4}
MINUS = "−"
# 2026-10-29 ユーザーの指示: 等級（公式・外部・実測・計算・未確認）は台帳にだけ残し、ページには印も凡例も出さない
# （情報のノイズになるため。間違いは指摘を受けたら直す）。出すときは True にする
SHOW_GRADES = False
# このサイトの公開 URL（canonical / OGP / 共有リンクで使う）
SITE_ORIGIN = "https://flref.allaganeye.cc"
# このサイトについて（権利・出典）。build.py が README.md を HTML にして about.html を生成する
ABOUT_URL = f"{SITE_ORIGIN}/about.html"
# 情報提供・不具合報告の窓口（GitHub Issues）
ISSUES_URL = "https://github.com/Idios/ff14-fl-reference/issues"
# OGP（SNS 共有のプレビュー）。画像は tools/generate_ogp.py が作る
OGP_DIR = ASSETS / "ogp"
OGP_W, OGP_H = 1200, 630
OGP_TWITTER_SITE = "@idioskobutachan"
OGP_LOCALES = {
    "ja": "ja_JP",
    "en": "en_US",
    "de": "de_DE",
    "fr": "fr_FR",
    "ko": "ko_KR",
    "zh-hans": "zh_CN",
    "zh-hant": "zh_TW",
}
# 連絡先（X）。アイコンは X Corp. のブランドツールキットのロゴ（商標）
X_URL = "https://x.com/idioskobutachan"
X_ICON = (
    '<svg class="ic" viewBox="0 0 300 271" aria-hidden="true" focusable="false">'
    '<path fill="currentColor" d="m236 0h46l-101 115 118 156h-92.6l-72.5-94.8-83 94.8h-46l107-123-113-148h94.9l65.5 86.6zm-16.1 244h25.5l-165-218h-27.4z"/>'
    "</svg>"
)
# 共有（X へのポスト、Discord 用テキストのコピー、URL のコピー）。Discord のロゴは Discord Inc. の商標
DISCORD_ICON = (
    '<svg class="ic" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">'
    '<path d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.864-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.736 19.736 0 0 0 3.677 4.37a.07.07 0 0 0-.032.027C.533 9.046-.32 13.58.099 18.057a.082.082 0 0 0 .031.057 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.462-.63.874-1.295 1.226-1.994a.076.076 0 0 0-.041-.106 13.107 13.107 0 0 1-1.872-.892.077.077 0 0 1-.008-.128 10.2 10.2 0 0 0 .372-.292.074.074 0 0 1 .077-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.01c.12.098.246.198.373.292a.077.077 0 0 1-.006.127 12.299 12.299 0 0 1-1.873.892.077.077 0 0 0-.041.107c.36.698.772 1.362 1.225 1.993a.076.076 0 0 0 .084.028 19.839 19.839 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.028zM8.02 15.33c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.956-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.956 2.418-2.157 2.418zm7.975 0c-1.183 0-2.157-1.085-2.157-2.419 0-1.333.955-2.419 2.157-2.419 1.21 0 2.176 1.096 2.157 2.42 0 1.333-.946 2.418-2.157 2.418z"/>'
    "</svg>"
)
LINK_ICON = (
    '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
    '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
    '<path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'
    "</svg>"
)


class BuildError(Exception):
    """台帳の行が使えない（ない・○でない・数でない・単位が違う）。"""


# ---------------------------------------------------------------- 台帳へのアクセス


class Data:
    """値台帳の ○ の行だけを返す窓口。使った行 ID を記録する（出典一覧と検査に使う）。"""

    def __init__(self, ledgers: list[ledger.Ledger], sources: dict[str, dict[str, str]]):
        self.rows = {r.id: r for led in ledgers for r in led.rows}
        self.sources = sources
        self.used: set[str] = set()

    def row(self, rid: str) -> ledger.Row:
        r = self.rows.get(rid)
        if r is None:
            raise BuildError(f"台帳に行がない: {rid}")
        if r.verdict != "○":
            raise BuildError(f"{rid} は採否が {r.verdict or '空欄'}。○ の行しかページに出せない")
        self.used.add(rid)
        return r

    def has(self, rid: str) -> bool:
        """行があって ○ か（任意の表示に使う。使うときは row/num を通す）。"""
        r = self.rows.get(rid)
        return r is not None and r.verdict == "○"

    def num(self, rid: str, unit: str | None = None) -> float:
        r = self.row(rid)
        if unit is not None and r.unit != unit:
            raise BuildError(f"{rid} の単位が {r.unit!r}（ページは {unit!r} の前提）。表示を見直す")
        s = r.value.replace(",", "").replace(MINUS, "-").replace("＋", "+")
        if not re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
            raise BuildError(f"{rid} の値 {r.value!r} は数でない")
        return float(s)

    def clock(self, rid: str, unit: str) -> int:
        """「19:30」（分:秒）を秒にする。"""
        r = self.row(rid)
        if r.unit != unit:
            raise BuildError(f"{rid} の単位が {r.unit!r}（ページは {unit!r} の前提）。表示を見直す")
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", r.value)
        if not m:
            raise BuildError(f"{rid} の値 {r.value!r} は 分:秒 でない")
        return int(m.group(1)) * 60 + int(m.group(2))

    def span(self, rid: str, unit: str | None = None) -> tuple[float, float]:
        """「16〜15」のような範囲を (16, 15) にする。範囲でなければ同じ値を2つ返す。"""
        r = self.row(rid)
        if unit is not None and r.unit != unit:
            raise BuildError(f"{rid} の単位が {r.unit!r}（ページは {unit!r} の前提）。表示を見直す")
        parts = [p for p in re.split(r"[〜~～]", r.value) if p.strip()]
        try:
            vals = [float(p) for p in parts]
        except ValueError as exc:
            raise BuildError(f"{rid} の値 {r.value!r} は範囲でない") from exc
        if not 1 <= len(vals) <= 2:
            raise BuildError(f"{rid} の値 {r.value!r} は範囲でない")
        if "残り" in r.unit and vals[0] < vals[-1]:
            raise BuildError(f"{rid} の値 {r.value!r} は残り時間なので、早い（大きい）ほうを先に書く")
        return vals[0], vals[-1]

    def text(self, rid: str) -> str:
        """文章の値（表示文があればそれ）。日本語以外は訳の表（data/i18n/text.md）から。"""
        r = self.row(rid)
        return i18n.text(rid, r.display or r.value)

    def grade(self, rid: str) -> str:
        return self.row(rid).grade


# ---------------------------------------------------------------- 書式


def esc(s: object) -> str:
    return html.escape(str(s), quote=True)


fmt = i18n.fmt  # 桁区切り。小数は2桁まで（言語ごとの書き方）
fmt1 = i18n.fmt1  # 小数1桁


def signed(x: float) -> str:
    if x > 0:
        return f"+{fmt(x)}"
    if x < 0:
        return f"{MINUS}{fmt(abs(x))}"
    return "0"


def mmss(sec: float) -> str:
    s = round(sec)
    return f"{s // 60}:{s % 60:02d}"


def worst(grades: Iterable[str]) -> str:
    return max(grades, key=lambda g: GRADE_RANK.get(g, 4))


def icon(grade: str) -> str:
    if grade not in GRADE_ICON:
        return ""
    t = esc(L(GRADE_TITLE[grade]))
    return f'<svg class="g" role="img" aria-label="{t}"><title>{t}</title><use href="#{GRADE_ICON[grade]}"/></svg>'


# ---------------------------------------------------------------- カード（基準の等級つき）


class Card:
    """1枚のカード。見出しに付ける基準の等級を持つ。

    基準と違う等級の値には、その等級の印を付ける（公式には印がないので、基準が公式でないカードの公式の値は無印になる。
    凡例は「見出しに印があるカードの無印の値は、その等級以上」）。
    基準は「印の数＋公式なのに無印になる値の数×2」が最小の等級（同点なら確かなほう）。未確認は基準にしない。
    base を渡すとその等級に固定する（列の見出しに印を付ける表など）。
    """

    def __init__(self, d: Data, rids: Iterable[str], base: str | None = None):
        self.d = d
        if base is not None:
            self.base = base
            return
        grades = [d.grade(r) for r in rids]
        if not grades:
            self.base = "公式"
            return

        def cost(b: str) -> tuple[int, int]:
            marks = sum(1 for g in grades if g != b and g != "公式")
            hidden = sum(1 for g in grades if g == "公式" and b != "公式")
            return marks + 2 * hidden, GRADE_RANK[b]

        # 未確認は基準にしない（⚠ は必ず値の横に付く。計画のアンチゴール「未確認の値が公式と見分けがつかない」）
        self.base = min((set(grades) | {"公式"}) - {"未確認"}, key=cost)

    def _mark(self, grade: str) -> str:
        if not SHOW_GRADES:
            return ""
        return icon(grade) if grade != self.base else ""

    def v(
        self,
        rid: str,
        *,
        unit: str,
        show: Callable[[float], str] = fmt,
        suffix: str = "",
        cls: str = "v",
    ) -> str:
        """数の値。"""
        x = self.d.num(rid, unit)
        return self.wrap(show(x) + U(suffix), [rid], self.d.grade(rid), cls)

    def raw(self, rid: str, shown: str, *, unit: str, cls: str = "v") -> str:
        """値を整形済みの文字で出す（分:秒・範囲など）。単位を照合する。"""
        r = self.d.row(rid)
        if r.unit != unit:
            raise BuildError(f"{rid} の単位が {r.unit!r}（ページは {unit!r} の前提）。表示を見直す")
        return self.wrap(shown, [rid], self.d.grade(rid), cls)

    def c(self, x: float, rids: list[str], *, show: Callable[[float], str] = fmt, suffix: str = "", cls: str = "v") -> str:
        """派生値（台帳の値から計算）。等級は材料の最悪値。材料がすべて公式なら「計算」。

        材料が1行だけなら、それは単位や書き方の換算なので v(show=...) を使う（計算の印を付けない）。
        """
        if len(rids) < 2:
            raise BuildError(f"{rids}: 1行だけの換算は v(show=...) で出す（計算の印を付けない）")
        g = worst(self.d.grade(r) for r in rids)
        return self.wrap(show(x) + U(suffix), rids, "計算" if g == "公式" else g, cls + " calc")

    def t(self, rid: str, *, cls: str = "t") -> str:
        """文章の値（表示文があればそれ）。"""
        return self.wrap(self.d.text(rid), [rid], self.d.grade(rid), cls)

    def wrap(self, shown: str, rids: list[str], grade: str, cls: str) -> str:
        return f'<span class="{cls}" data-src="{esc(" ".join(rids))}">{esc(shown)}{self._mark(grade)}</span>'

    def badge(self) -> str:
        """見出しに付ける基準の等級の印（公式なら無印）。"""
        return icon(self.base) if SHOW_GRADES else ""


def card(title: str, body: str, *, sub: str = "", cls: str = "", head_icon: str = "", badge: str = "") -> str:
    sub_html = f'<span class="sub">{sub}</span>' if sub else ""
    return (
        f'<section class="card {cls}"><h2>{head_icon}<span class="ttl">{esc(L(title))}</span>{badge}{sub_html}</h2>'
        f"{body}</section>"
    )


def chips(items: list[str], cls: str = "") -> str:
    if not items:
        return ""
    return f'<div class="chips {cls}">' + "".join(f'<span class="chip">{c}</span>' for c in items) + "</div>"


def bullets(items: list[str], cols: int = 2) -> str:
    lis = "".join(f"<li>{x}</li>" for x in items)
    return f'<ul class="rules c{cols}">{lis}</ul>'


def svg_use(sym: str, cls: str, label: str) -> str:
    return f'<svg class="{cls}" role="img" aria-label="{esc(label)}"><title>{esc(label)}</title><use href="#{sym}"/></svg>'


def rank_tiles(d: Data, symbol_rows: list[str], items: list[dict]) -> str:
    """ランク別のタイル。items: rank（B/A/S）, total（HTML）, unit, lines（HTML のリスト）。

    図形のアイコン（B＝青の三角形・A＝赤のひし形・S＝黄の五角形）は symbol_rows の行（形と色）の内容を描いたもの。
    どれかが ○ でなければ生成を止める（アイコンの裏付けがなくなるため）。
    """
    for r in symbol_rows:
        d.row(r)
    srcs = " ".join(symbol_rows)
    out = []
    for it in items:
        lines = "".join(f'<div class="ln">{x}</div>' for x in it["lines"])
        shape = svg_use("r-" + it["rank"], "shape", F("ランク{0}", it["rank"])).replace("<svg ", f'<svg data-src="{srcs}" ', 1)
        out.append(
            f'<div class="rk rk-{it["rank"]}">{shape}'
            f'<div class="tot">{it["total"]}<small>{esc(L(it["unit"]))}</small>'
            + (f'<span class="ex">{it["extra"]}</span>' if it.get("extra") else "")
            + f"</div>{lines}</div>"
        )
    return f'<div class="ranks">{"".join(out)}</div>'


def event_tiles(items: list[dict], cls: str = "") -> str:
    """イラストつきのタイル。items: svg, name, note（HTML）, big（HTML）, lines（HTML のリスト）。"""
    out = []
    for e in items:
        lines = "".join(f'<div class="ln">{x}</div>' for x in e["lines"])
        note = f'<div class="nt">{e["note"]}</div>' if e.get("note") else ""
        out.append(
            f'<div class="ev"><div class="top">{svg_use(e["svg"], "ill", L(e["name"]))}<div class="nm">{esc(L(e["name"]))}{note}</div></div>'
            f'<div class="big">{e["big"]}</div>{lines}</div>'
        )
    return f'<div class="events n{len(items)} {cls}">{"".join(out)}</div>'


def band(d: Data, *, segments: list[tuple[str, int, int]] = (), marks: list[tuple[str, int]] = (),
         weather: list[tuple[str, int, int, str, int]] = (), whole: str = "") -> str:
    """残り時間（20:00 → 0:00）の帯。segments: (ラベル, 開始の残り秒, 終了の残り秒)。marks: (ラベル, 残り秒)。

    weather: (種類, 最も早い開始の残り秒, 最も遅い終了の残り秒, ラベル, 最も遅い開始の残り秒)。
    始まりうる時間帯は薄く描く。印のラベルと天候は帯の上の段に出す（同時には使わない）。
    目盛りは5分ごと（試合時間は台帳の COM-MATCH-TIME）。
    """
    if marks and weather:
        raise BuildError("帯の上の段は、印か天候のどちらか一方にする")
    total = round(d.num("COM-MATCH-TIME", "分") * 60)

    def x(rem: float) -> float:
        return 100 * (total - rem) / total

    segs = "".join(
        f'<div class="seg" style="flex:{a - z}">{lab}</div>' for lab, a, z in segments
    ) or f'<div class="seg" style="flex:1">{whole}</div>'
    wx = []
    for k, a, z, lab, latest in weather:
        light = 100 * (a - latest) / (a - z) if a > z else 0  # 帯のうち、始まりうる時間帯の割合
        wx.append(f'<div class="wx {k}" style="left:{x(a):.2f}%;width:{x(z) - x(a):.2f}%;--start:{light:.1f}%"><span class="wxt">{lab}</span></div>')
    wx = "".join(wx)
    # 狭い画面では、天候の札も帯の上にリストで出す（色の帯は位置だけを示す）
    wx_list = ""
    if weather:
        wx_list = '<div class="wxlist">' + "".join(
            f'<div class="mki"><span class="mkdot {k}"></span><span class="mklab">{lab}</span></div>'
            for k, _a, _z, lab, _latest in weather
        ) + "</div>"
    mk = []
    for lab, rem in marks:
        p = x(rem)
        side = " l" if p < 14 else (" r" if p > 86 else "")
        mk.append(f'<div class="mk{side}" style="left:{p:.2f}%"><span>{lab}</span></div>')
    ticks = "".join(
        f'<span style="left:{x(t):.2f}%" data-src="COM-MATCH-TIME">{mmss(t)}</span>' for t in range(total, -1, -300)
    )
    # 狭い画面では、印のラベルが重なるので帯の上にリストで出す（wide は帯の上に位置で出す）
    mk_list = ""
    if marks:
        mk_list = '<div class="mklist">' + "".join(
            f'<div class="mki"><span class="mkdot"></span><span class="mklab">{lab}</span></div>' for lab, _ in marks
        ) + "</div>"
    top = " top" if (marks or weather) else ""
    # 天候の帯は上の段が広い（札が折り返す）。試験の帯は印のラベルだけなので、既定の高さのまま
    wxc = " wxband" if weather else ""
    return f'{mk_list}{wx_list}<div class="band{top}{wxc}">{wx}{"".join(mk)}<div class="track">{segs}</div><div class="ax">{ticks}</div></div>'


# ---------------------------------------------------------------- ルール共通の欄


JOB_GROUPS = [
    ("タンク", "role_tank.png", ["PLD", "WAR", "DRK", "GNB"]),
    ("ヒーラー", "role_healer.png", ["WHM", "SCH", "AST", "SGE"]),
    ("近接物理DPS", "role_melee.png", ["MNK", "DRG", "NIN", "SAM", "RPR", "VPR"]),
    ("遠隔物理DPS", "role_ranged.png", ["BRD", "MCH", "DNC"]),
    ("遠隔魔法DPS", "role_caster.png", ["BLM", "SMN", "RDM", "PCT"]),
]
MYJOB_MAX = 3  # ルールのページに出す自分のジョブの数（画面の都合。ゲームの値ではない）


def job_name(d: Data, code: str) -> str:
    """ジョブ名は補正の行の項目名（「ナイト 与ダメージ補正」）から取る。日本語以外は用語の表（公式の表記）。"""
    return L(d.row(f"COM-JOB-{code}-DMG").label.split(" ")[0])


def lb_name(d: Data, code: str) -> str:
    """LB の名前（条件の「LB: ファランクス」から）。日本語以外は用語の表（公式の表記）。"""
    return i18n.SLASH().join(L(d.row(b).condition.removeprefix("LB: ")) for b in lb_ids(code))


def lb_ids(code: str) -> list[str]:
    return ["COM-LBB-SMN-BAHAMUT", "COM-LBB-SMN-PHOENIX"] if code == "SMN" else [f"COM-LBB-{code}"]


def lb_header(d: Data) -> str:
    """LB の列の見出し。秒数は順位の倍率が1のときの値なので、その順位を台帳から探して書く。"""
    for i in (1, 2, 3):
        if d.num(f"COM-LB-RANK{i}", "倍") == 1:
            title = esc(F("基準の蓄積時間＋ジョブ補正。順位の倍率が1（{0}）のとき", L(f"{i}位")))
            rank = f'<span data-src="COM-LB-RANK{i}">{esc(L(f"{i}位"))}</span>'
            return f'<th title="{title}">{H("LB({0})", rank)}{icon("計算") if SHOW_GRADES else ""}</th>'
    raise BuildError("順位の倍率が1の順位がない。LB の秒数の前提を見直す")


def job_cells(cd: Card, code: str) -> tuple[str, str, str]:
    d = cd.d
    lbc = Card(d, [], base="計算")  # LB の列は見出しに計算の印がある

    def pct(rid: str) -> str:
        x = d.num(rid, "%")
        return cd.v(rid, unit="%", show=lambda v: "0" if v == 0 else signed(v), suffix="%", cls="v" + (" zero" if x == 0 else ""))

    adj_id = f"COM-JOB-{code}-LB"
    adj = d.num(adj_id, "秒")
    secs = list(dict.fromkeys(d.num(b, "秒") + adj for b in lb_ids(code)))  # 台帳の順。同じ秒数は1つにまとめる
    lb = lbc.c(secs[0], lb_ids(code) + [adj_id], suffix="秒") if len(secs) == 1 else i18n.SLASH().join(
        lbc.c(s, lb_ids(code) + [adj_id], suffix="秒") for s in secs
    )
    return pct(f"COM-JOB-{code}-DMG"), pct(f"COM-JOB-{code}-TAKEN"), lb


def common_column(d: Data, prefix: str) -> str:
    # リミットゲージ（順位補正）
    lb_ids_rank = [f"COM-LB-RANK{i}" for i in (1, 2, 3)]
    c1 = Card(d, lb_ids_rank)
    tiles = "".join(
        f'<div class="t"><span class="l" data-src="COM-LB-RANK{i}">{esc(L(f"{i}位"))}</span>'
        f'{c1.v(f"COM-LB-RANK{i}", unit="倍", show=lambda x: "×" + fmt(x))}</div>'
        for i in (1, 2, 3)
    )
    lb_card = card("リミットゲージ", f'<div class="lbrank">{tiles}</div>', sub=c1.t("COM-LB-RULE"),
                   head_icon=f'<img class="hi" src="{ap(prefix)}assets/img/icon_limit_break.png" alt="">', badge=c1.badge())

    # 戦意高揚
    levels = range(1, 6)
    bh_rows = [f"COM-BH-L{i}-EFF" for i in levels] + [f"COM-BH-L{i}-MIN" for i in levels] + [
        f"COM-BHG-{k}-L{i}" for k in ("KO", "AS") for i in range(6)
    ]
    c2 = Card(d, bh_rows)
    roman = ["I", "II", "III", "IV", "V"]
    head = f'<th></th><th class="none">{H("なし")}</th>' + "".join(
        # 韓国語の公式は「투쟁심 상승 1」のようにアラビア数字。ほかの言語はローマ数字
        f'<th><img src="{ap(prefix)}assets/img/bh{i}.png" alt="{esc(F("戦意高揚{0}", str(i) if i18n.lang() == "ko" else roman[i - 1]))}"></th>'
        for i in levels
    )
    eff = f'<th>{H("効果")}</th><td class="none">—</td>' + "".join(
        f'<td>{c2.v(f"COM-BH-L{i}-EFF", unit="%", show=lambda x: "+" + fmt(x), suffix="%")}</td>' for i in levels
    )
    need = f'<th>{esc(i18n.C("戦意高揚の表の行", "戦意値"))}</th><td class="none">—</td>' + "".join(
        f'<td>{c2.v(f"COM-BH-L{i}-MIN", unit="戦意値")}</td>' for i in levels
    )
    ko = f"<th>{H('撃破')}</th>" + "".join(f'<td>{c2.v(f"COM-BHG-KO-L{i}", unit="戦意値", show=lambda x: "+" + fmt(x))}</td>' for i in range(6))
    asst = f"<th>{H('アシスト')}</th>" + "".join(
        f'<td>{c2.v(f"COM-BHG-AS-L{i}", unit="戦意値", show=lambda x: "+" + fmt(x))}</td>' for i in range(6)
    )
    sep = f'<tr class="sep"><td colspan="7">{H("倒した相手の段階で、得る戦意値が決まる")}</td></tr>'
    bh_table = (
        f'<div class="hscroll"><table class="bh"><tr>{head}</tr><tr class="eff">{eff}</tr><tr>{need}</tr>{sep}<tr>{ko}</tr><tr>{asst}</tr></table></div>'
    )
    bh_card = card(
        "戦意高揚",
        bh_table,
        sub=H("戦闘不能: {0}", c2.t("COM-BH-DEATH")),
        badge=c2.badge(),
        cls="bhcard",
    )

    # 自分のジョブ（選んだジョブだけ表示。選ぶまでは選択欄を出す）
    all_codes = [c for _, _, codes in JOB_GROUPS for c in codes]
    jrows = [f"COM-JOB-{c}-{k}" for c in all_codes for k in ("DMG", "TAKEN", "LB")]
    c3 = Card(d, jrows)
    picks = "".join(
        f'<button type="button" class="pick" data-pick="{c}" title="{esc(job_name(d, c))}">'
        f'<img src="{ap(prefix)}assets/img/job_{c}.png" alt="{esc(job_name(d, c))}"></button>'
        for c in all_codes
    )
    rows_html = []
    for code in all_codes:
        dmg, taken, lb = job_cells(c3, code)
        rows_html.append(
            f'<tr data-job="{code}" hidden><td class="jn"><img src="{ap(prefix)}assets/img/job_{code}.png" alt="">{esc(job_name(d, code))}</td>'
            f"<td>{dmg}</td><td>{taken}</td><td>{lb}</td></tr>"
        )
    empty = (f'<tr class="empty"><td colspan="4">'
             f'{H("ジョブを押すと、ここに補正が出ます（{0}つまで）", f"<span data-ui={chr(34)}{MYJOB_MAX}{chr(34)}>{MYJOB_MAX}</span>")}</td></tr>')
    jobs_body = (
        f'<div class="picker">{picks}</div>'
        f'<table class="mine"><tr><th></th><th>{H("与ダメ")}</th><th>{H("被ダメ")}</th>{lb_header(d)}</tr>{empty}{"".join(rows_html)}</table>'
    )
    job_card = card(
        "ジョブ補正",
        jobs_body,
        sub=f'<a class="more" href="{prefix}jobs/">{H("一覧")}</a>',
        cls="myjobs",
        badge=c3.badge(),
    )
    return lb_card + bh_card + job_card


# ---------------------------------------------------------------- ページの組み立て


def rule_names_ja(rule: str) -> tuple[str, str]:
    """「外縁遺跡群（制圧戦）」を (外縁遺跡群, 制圧戦) にする（ledger.RULES の名前から。台帳との照合に使う）。"""
    full = ledger.RULES[rule][1]
    m = re.fullmatch(r"(.+)（(.+)）", full)
    if not m:
        raise BuildError(f"ルール名 {full!r} の形が想定と違う")
    return m.group(1), m.group(2)


def rule_names(rule: str) -> tuple[str, str]:
    """ページに出すマップ名とルール名（日本語以外は用語の表の公式の表記）。"""
    name, sub = rule_names_ja(rule)
    return L(name), L(sub)


def ap(prefix: str) -> str:
    """assets/ への道（どの言語のページも <lang>/ の下にあるので1段深い）。"""
    return prefix + "../"


FLAGS = {  # 自作の国旗（icons.svg）。英語は米国旗（ユーザーの指示）
    "ja": "flag-ja",
    "en": "flag-en",
    "de": "flag-de",
    "fr": "flag-fr",
    "ko": "flag-ko",
    "zh-hans": "flag-zh-hans",
    "zh-hant": "flag-zh-hant",
}


def flag(lg: str) -> str:
    """言語の切り替えに付ける国旗（飾り。言語は隣の文字で示す）。"""
    # 大きさは属性にも書く（スタイルシートが古いままキャッシュされていても、既定の 300×150 で巨大にならないように）
    return f'<svg class="flag" width="30" height="20" aria-hidden="true"><use href="#{FLAGS[lg]}"/></svg>'


def lang_switch(here: str, prefix: str, *, root: str | None = None) -> str:
    """言語の切り替え（同じページの各言語版へ）。選んだ言語はブラウザに記憶し、トップでの自動の切り替えより優先する。"""
    rpath = ap(prefix) if root is None else root  # ルートへの道
    rule = here.rstrip("/")
    out = []
    for lg in i18n.LANGS:
        # その言語に無いルールのページ（現在は zh-hant の演習戦）は、その言語のトップへ送る（リンク切れを作らない）
        fallback = rule in RULE_ORDER and rule not in rules_for(lg)
        href = f"{rpath}sim/{lg}/" if here == "sim/" else rpath + lg + "/" + ("" if fallback else here)
        on = " on" if lg == i18n.lang() else ""
        out.append(f'<a class="lg{on}" data-lang="{lg}" lang="{lg}" hreflang="{lg}" href="{href}" '
                   f'title="{esc(i18n.LANG_NAMES[lg])}">{flag(lg)}{esc(i18n.LANG_LABELS[lg])}</a>')
    return f'<span class="langs">{"".join(out)}</span>'


def header(d: Data, rule: str, spec: dict, prefix: str, here: str) -> str:
    name, sub = rule_names(rule)
    c = Card(d, [], base="公式")  # ヘッダには見出しの印がないので、公式でない値には必ず印を付ける
    goal_row = d.row(spec["goal"])
    unit = goal_row.unit
    if d.num(spec["ko"][0], unit) <= 0 or d.num(spec["ko"][1], unit) >= 0:
        raise BuildError(f"{spec['ko']}: 撃破は正、被撃破は負の数で書く")
    ko_gain = c.v(spec["ko"][0], unit=unit, show=signed)
    ko_loss = c.v(spec["ko"][1], unit=unit, show=signed)
    today = (f'<span class="today" data-today-badge="{rule}" hidden>{H("今日")}</span>'
             if show_today() else "")
    return (
        f'<header class="hdr"><div class="title"><img class="badge" src="{ap(prefix)}assets/img/hdr_{rule}.png" alt="">'
        + (f'<h1>{esc(name)}<small>{esc(sub)}</small></h1>{today}</div>' if i18n.lang() == "ja"
           # 日本語以外: マップ名が長いので、「今日」の印はルール名の行に置く（マップ名の幅を取らない）
           else f'<h1>{esc(name)}<small>{esc(sub)}{today}</small></h1></div>')
        + f'<div class="goal">{c.v(spec["goal"], unit=unit, cls="v gnum")}<span class="gcap">{H("{0}で勝利", esc(L(goal_row.unit)))}{c.t(spec["timeout"], cls="t to")}</span></div>'
        f'<div class="ko"><div class="k"><span class="l">{H("撃破")}</span><span class="kv">{ko_gain}<small>{esc(L(unit))}</small></span></div>'
        f'<div class="k"><span class="l">{H("被撃破")}</span><span class="kv">{ko_loss}<small>{esc(L(unit))}</small></span></div></div>'
        f"{nav(d, rule, prefix, here)}</header>"
    )


def nav(d: Data, current: str, prefix: str, here: str, *, root: str | None = None) -> str:
    rpath = ap(prefix) if root is None else root
    sim_href = f"{rpath}sim/{i18n.lang()}/"
    tabs = "".join(
        f'<a data-go="{r}" class="{"on" if r == current else ""}" href="{prefix}{r}/">{esc(rule_names(r)[1])}</a>' for r in rules_for()
    )
    patch = d.row("COM-META-PATCH").value
    if current == "sim":
        meta_links = f'<a href="{prefix}">{H("早見表")}</a>'
    elif current in ("", *RULE_ORDER):
        meta_links = f'<a href="{sim_href}">{esc(i18n.C("ヘッダ", "ダメージ計算"))}</a>'
    else:
        meta_links = f'<a href="{prefix}">{H("早見表")}</a><a href="{sim_href}">{esc(i18n.C("ヘッダ", "ダメージ計算"))}</a>'
    return (
        f'<div class="navbox"><nav class="nav">{tabs}</nav>'
        f'<div class="meta">{meta_links}'
        f'<span>{H("データ {0} 時点", f"<span data-src={chr(34)}COM-META-PATCH{chr(34)}>{esc(patch)}</span>")}</span>'
        "</div></div>"
    )


FETCHED_MARK = "__FETCHED__"  # build() の最後に、使った出典の取得日の範囲で置き換える


def fetched_range(d: Data) -> str:
    """ページで使った行の出典の取得日の範囲（例: 2026-10-27〜10-29）。"""
    sids = {s for rid in d.used for s in d.rows[rid].sources}
    days = sorted({m for sid in sids for m in re.findall(r"\d{4}-\d{2}-\d{2}", d.sources.get(sid, {}).get("取得日", ""))})
    if not days:
        return L("不明")
    return days[0] if days[0] == days[-1] else F("{0}〜{1}", days[0], days[-1][5:])


def page_title(here: str) -> str:
    """そのページの題名（<title> と共有の文面で同じものを使う）。"""
    if here == "":
        return L("フロントライン早見表（今日のルール）") if show_today() else L("フロントライン早見表")
    rule = here.rstrip("/")
    if rule in RULE_ORDER:
        name, sub = rule_names(rule)
        return F("{0}（{1}）｜フロントライン早見表", name, sub)
    fixed = {
        "sim/": "ダメージ計算｜フロントライン早見表",
        "jobs/": "ジョブ補正｜フロントライン早見表",
        "unknowns/": "未確定の仕様と情報提供｜フロントライン早見表",
        "sources/": "出典｜フロントライン早見表",
    }
    if here in fixed:
        return L(fixed[here])
    raise BuildError(f"題名が決まらないページ: {here!r}")


def share_url(here: str) -> str:
    """共有するページの正規 URL（言語とページのパスを含む）。"""
    if here == "sim/":
        return f"{SITE_ORIGIN}/sim/{i18n.lang()}/"
    return f"{SITE_ORIGIN}/{i18n.lang()}/{here}"


def og_description(here: str) -> str:
    """OGP / Twitter Card の説明文。"""
    if here == "sim/":
        return L("ジョブ補正・戦意高揚・不退転・防御・軽減・バリア・スキルコンボを組み合わせたフロントライン与ダメージ計算ツールです。")
    if here == "unknowns/":
        return L("フロントライン早見表およびダメージ計算で未確定の仕様一覧と、ゲーム内検証の情報提供窓口（GitHub Issues）です。")
    rule = here.rstrip("/")
    if rule in RULE_ORDER:
        name, sub = rule_names(rule)
        return F("{0}のルールと数値を1画面にまとめた早見表です。", F("{0}（{1}）", name, sub))
    return L("フロントラインのルールと数値を1画面にまとめた早見表です。")


def og_image_url(here: str) -> str:
    """OGP 画像の URL（言語ごと・ルールごとと sim。トップ/ジョブ/未確定仕様/出典は home）。"""
    rule = here.rstrip("/")
    scope = rule if rule in (*RULE_ORDER, "sim") else "home"
    return f"{SITE_ORIGIN}/assets/ogp/{i18n.lang()}-{scope}.png"


def ogp_tags(*, url: str, title: str, description: str, image: str, locale: str,
             alternate_locales: Iterable[str] = ()) -> str:
    """canonical と OGP / Twitter Card のメタ。値はすべて属性としてエスケープする。"""
    t, desc, u, img = esc(title), esc(description), esc(url), esc(image)
    alts = [f'<meta property="og:locale:alternate" content="{esc(loc)}">' for loc in alternate_locales]
    return "".join([
        f'<link rel="canonical" href="{u}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{esc(L("フロントライン早見表"))}">',
        f'<meta property="og:locale" content="{locale}">',
        *alts,
        f'<meta property="og:title" content="{t}">',
        f'<meta property="og:description" content="{desc}">',
        f'<meta property="og:url" content="{u}">',
        f'<meta property="og:image" content="{img}">',
        f'<meta property="og:image:width" content="{OGP_W}">',
        f'<meta property="og:image:height" content="{OGP_H}">',
        f'<meta property="og:image:alt" content="{t}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:site" content="{OGP_TWITTER_SITE}">',
        f'<meta name="twitter:title" content="{t}">',
        f'<meta name="twitter:description" content="{desc}">',
        f'<meta name="twitter:image" content="{img}">',
    ])


def footer(d: Data, here: str, prefix: str, *, root: str | None = None) -> str:
    """© SQUARE ENIX（公式の画像・情報を使う条件。著作物利用条件 3-1）、共有（X・Discord・URL）、X の連絡先、サイトについてのページへのリンク。"""
    title = page_title(here)
    url = share_url(here)
    x_intent = "https://x.com/intent/tweet?" + urlencode({"text": title, "url": url}, quote_via=quote)
    share_label = esc(L("共有"))
    copied = esc(L("コピーしました"))
    failed = esc(L("コピーできませんでした"))
    post_x = esc(L("Xでポスト"))
    copy_discord = esc(L("Discord用にコピー"))
    copy_url_label = esc(L("URLをコピー"))
    share = (
        f'<span class="share" role="group" aria-label="{share_label}"'
        f' data-copied="{copied}" data-failed="{failed}">'
        f'<a class="sbtn" href="{esc(x_intent)}" target="_blank" rel="noopener noreferrer"'
        f' aria-label="{post_x}" title="{post_x}">{X_ICON}</a>'
        f'<button type="button" class="sbtn" data-copy="discord"'
        f' aria-label="{copy_discord}" title="{copy_discord}">{DISCORD_ICON}</button>'
        f'<button type="button" class="sbtn" data-copy="url"'
        f' aria-label="{copy_url_label}" title="{copy_url_label}">{LINK_ICON}</button>'
        '<span class="share-toast" role="status" aria-live="polite"></span></span>'
    )
    return (
        '<footer class="ftr"><span>© SQUARE ENIX</span>'
        # 日本語以外: 訳は機械翻訳で、ゲームの用語だけが公式の表記（2026-10-29 ユーザーに伝えた既定）
        + lang_switch(here, prefix, root=root)
        + ("" if i18n.lang() == "ja" else f'<span class="mt">{H("自動翻訳（ゲームの用語は公式の表記）")}</span>')
        + f'<span class="right">{share}<a class="xlink" href="{X_URL}" rel="noopener"'
        f' aria-label="X (@idioskobutachan)" title="@idioskobutachan">{X_ICON}</a>'
        f'<a href="{prefix}sources/">{H("出典")}</a>{i18n.SEP()}'
        f'<a href="{prefix}unknowns/">{esc(i18n.C("フッタ", "未確定仕様"))}</a>{i18n.SEP()}'
        f'<a href="{ABOUT_URL}" rel="noopener" aria-label="{esc(L("このサイトについて（権利・出典）"))}">{H("このサイトについて")}</a>'
        f'{i18n.SEP()}{H("確認 {0}", f"<span data-src={chr(34)}sources.md{chr(34)}>{FETCHED_MARK}</span>")}</span></footer>'
    )


SVG_DEFS_PATH = ASSETS / "icons.svg"


def asset_version(name: str) -> str:
    """assets/ 下のファイルの中身の短いハッシュ。URL に付けて、更新後にブラウザが必ず新しい版を読むようにする
    （GitHub Pages は10分キャッシュする。2026-10-29、新しいページと古い CSS の組み合わせで国旗が巨大に表示された）。"""
    import hashlib

    return hashlib.sha256((ASSETS / name).read_bytes()).hexdigest()[:10]


def css_version() -> str:
    return asset_version("site.css")


def favicon_tags(base: str) -> str:
    """フロントライン早見表専用の favicon。リポジトリ共通の favicon とは独立に出し分ける。"""
    return (
        f'<link rel="icon" type="image/svg+xml" href="{base}assets/favicon.svg?v={asset_version("favicon.svg")}">'
        f'<link rel="icon" href="{base}assets/favicon.ico?v={asset_version("favicon.ico")}" sizes="32x32">'
        f'<link rel="apple-touch-icon" href="{base}assets/apple-touch-icon.png?v={asset_version("apple-touch-icon.png")}">'
    )

JS = """<script>
(function () {
  var W = __W__, H = __H__, st = document.getElementById('stage');
  // 固定キャンバスを保てる表示領域か。site.css の compact と厳密に同じ条件（境目は build.py の定数）
  var WIDE = matchMedia('(min-width: __WIDE_MIN_W__px) and (min-height: __WIDE_MIN_H__px)');
  // 横向きは PC と同じ並びにする（タブ・メタはヘッダ、補足は折り畳まない）。site.css の横向き2列と同じ下限
  var LAND = matchMedia('(min-width: __LAND_MIN_W__px) and (orientation: landscape)');
  function pcLike() { return WIDE.matches || LAND.matches; }
  function fit() {
    if (!WIDE.matches) {  // compact: 縮小しない。1列への組み替えは CSS が行う
      st.style.transform = '';
      st.style.left = '';
      document.documentElement.style.setProperty('--scale', 1);
      return;
    }
    var s = Math.min(innerWidth / W, innerHeight / H);
    st.style.transform = 'scale(' + s + ')';
    st.style.left = Math.max(0, (innerWidth - W * s) / 2) + 'px';
    document.documentElement.style.setProperty('--scale', s);
  }
  addEventListener('resize', fit);
  // compact では「〜のしかた」の補足カードを、共通の欄の後ろに移して畳む。
  // wide と横向きは PC と同じく、元の位置（ルールの欄の末尾）で常に開いたままにする。
  function syncRefs() {
    var pc = pcLike();
    document.querySelectorAll('.main').forEach(function (main) {
      var rule = main.querySelector('.col.rule'), common = main.querySelector('.col.common'),
          ref = main.querySelector('.card.ref');
      if (!rule || !common || !ref) return;
      if (pc) {
        if (ref.parentNode !== rule || ref.nextElementSibling !== null) rule.appendChild(ref);
      } else if (ref.previousElementSibling !== common) {
        common.after(ref);
      }
      var h2 = ref.querySelector('h2');
      if (!h2) return;
      if (pc) {
        ref.classList.remove('closed');
        h2.removeAttribute('role'); h2.removeAttribute('tabindex'); h2.removeAttribute('aria-expanded');
        h2.onclick = null; h2.onkeydown = null;
      } else {
        ref.classList.add('closed');
        h2.setAttribute('role', 'button');
        h2.tabIndex = 0;
        h2.setAttribute('aria-expanded', 'false');
        h2.onclick = function () {
          var closed = ref.classList.toggle('closed');
          h2.setAttribute('aria-expanded', String(!closed));
        };
        h2.onkeydown = function (e) {
          if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') { e.preventDefault(); h2.click(); }
        };
      }
    });
  }
  // compact の縦向きではルール切替のタブと「ジョブ補正・出典・データ」の行を、本文の下（フッタの前）へ移す。
  // wide と横向きは PC と同じく、元の位置（ヘッダの nav → meta）に戻す。
  function syncNav() {
    document.querySelectorAll('.panel').forEach(function (panel) {
      var navbox = panel.querySelector('.hdr .navbox');
      // 縦向きでは nav / meta を navbox の外（パネル直下）へ移すので、パネル全体から探す
      var nav = panel.querySelector('.nav');
      var meta = panel.querySelector('.meta');
      var ftr = panel.querySelector('.ftr');
      if (!nav || !meta || !navbox || !ftr) return;
      if (pcLike()) {
        if (nav.parentNode !== navbox) {
          if (meta.parentNode === navbox) navbox.insertBefore(nav, meta);
          else navbox.appendChild(nav);
        }
        if (meta.parentNode !== navbox) navbox.appendChild(meta);
      } else {
        panel.insertBefore(nav, ftr);
        panel.insertBefore(meta, ftr);
      }
    });
  }
  function sync() { fit(); syncRefs(); syncNav(); }
  [WIDE, LAND].forEach(function (m) {
    if (m.addEventListener) m.addEventListener('change', sync); else m.addListener(sync);
  });
  sync();
  var TODAY = __TODAY_ENABLED__, CYCLE = __CYCLE__, ANCHOR = __ANCHOR__, ANCHOR_RULE = __ANCHOR_RULE__;
  function todayRule() {
    if (!TODAY) return null;
    // 切替は毎日 0:00（日本版 JST・韓国版 KST。どちらも UTC+9）。閲覧者の時間帯によらず UTC+9 の日付で数える
    var day = Math.floor((Date.now() + 9 * 3600 * 1000) / 86400000);
    var a = Math.floor(Date.UTC(ANCHOR[0], ANCHOR[1] - 1, ANCHOR[2]) / 86400000);
    var n = CYCLE.length, base = CYCLE.indexOf(ANCHOR_RULE);
    return CYCLE[((base + day - a) % n + n) % n];
  }
  var panels = document.querySelectorAll('.panel[data-rule]');
  function show(rule) { panels.forEach(function (p) { p.hidden = p.dataset.rule !== rule; }); }
  var today = todayRule();
  document.querySelectorAll('[data-today-badge]').forEach(function (b) { b.hidden = today === null || b.dataset.todayBadge !== today; });
  document.querySelectorAll('.nav a').forEach(function (a) {
    if (today !== null && a.dataset.go === today) { var d = document.createElement('span'); d.className = 'dot'; d.title = __TODAY__; a.appendChild(d); }
    if (panels.length > 1) a.addEventListener('click', function (e) {
      e.preventDefault(); show(a.dataset.go);
      if (!WIDE.matches) scrollTo(0, 0);  // compact では切り替えたルールの先頭から読む
    });
  });
  if (panels.length > 1) {
    var has = today !== null && Array.prototype.some.call(panels, function (p) { return p.dataset.rule === today; });
    show(has ? today : panels[0].dataset.rule);
  }
  var KEY = 'fl-myjobs', MAX = __MAX__, mem = null;
  var KNOWN = Array.prototype.map.call(document.querySelectorAll('[data-pick]'), function (b) { return b.dataset.pick; });
  if (!KNOWN.length) KNOWN = Array.prototype.map.call(document.querySelectorAll('tr[data-job]'), function (t) { return t.dataset.job; });
  function clean(a) {
    var out = [];
    (Array.isArray(a) ? a : []).forEach(function (x) { if (KNOWN.indexOf(x) >= 0 && out.indexOf(x) < 0) out.push(x); });
    return out.slice(-MAX);
  }
  function load() {
    if (mem) return mem.slice();
    try { return clean(JSON.parse(localStorage.getItem(KEY) || '[]')); } catch (e) { mem = []; return []; }
  }
  function save(a) { try { localStorage.setItem(KEY, JSON.stringify(a)); mem = null; } catch (e) { mem = a.slice(); } }
  function toggle(code) {
    var a = load(), i = a.indexOf(code);
    if (i >= 0) a.splice(i, 1); else { a.push(code); while (a.length > MAX) a.shift(); }
    save(a); paint();
  }
  function paint() {
    var a = load();
    document.querySelectorAll('[data-pick]').forEach(function (b) { b.classList.toggle('on', a.indexOf(b.dataset.pick) >= 0); });
    document.querySelectorAll('.myjobs').forEach(function (box) {
      // 選んだ順に並べる
      var tb = box.querySelector('table.mine tbody') || box.querySelector('table.mine');
      a.forEach(function (code) { var tr = box.querySelector('tr[data-job="' + code + '"]'); if (tr) tb.appendChild(tr); });
      box.querySelectorAll('tr[data-job]').forEach(function (tr) { tr.hidden = a.indexOf(tr.dataset.job) < 0; });
      var em = box.querySelector('tr.empty'); if (em) em.hidden = a.length > 0;
    });
    document.querySelectorAll('.jobtable tr[data-job]').forEach(function (tr) { tr.classList.toggle('me', a.indexOf(tr.dataset.job) >= 0); });
  }
  document.querySelectorAll('[data-pick]').forEach(function (b) { b.addEventListener('click', function () { toggle(b.dataset.pick); }); });
  document.querySelectorAll('.jobtable tr[data-job]').forEach(function (tr) { tr.addEventListener('click', function () { toggle(tr.dataset.job); }); });
  paint();
  syncRefs();
  syncNav();
  document.querySelectorAll('[data-lang]').forEach(function (a) {
    a.addEventListener('click', function () { try { localStorage.setItem('fl-lang', a.dataset.lang); } catch (e) {} });
  });
  // フッタの共有: X はリンク、Discord 用テキストと URL はクリップボードへコピー
  document.querySelectorAll('.ftr .share').forEach(function (g) {
    var toast = g.querySelector('.share-toast'), timer = 0;
    function say(msg) {
      if (!toast) return;
      toast.textContent = msg; toast.classList.add('on');
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () { toast.classList.remove('on'); }, 2000);
    }
    function fallback(text) {
      var ta = document.createElement('textarea');
      ta.value = text; ta.setAttribute('readonly', '');
      ta.style.position = 'fixed'; ta.style.left = '-9999px'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) {}
      document.body.removeChild(ta);
      return ok;
    }
    g.querySelectorAll('[data-copy]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var text = btn.dataset.copy === 'discord' ? '**' + document.title + '**\\n' + location.href : location.href;
        function done(ok) { say(ok ? g.dataset.copied : g.dataset.failed); }
        function legacy() { done(fallback(text)); }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () { done(true); }, legacy);
        } else legacy();
      });
    });
  });
})();
</script>"""

# 入口（index.html / sim/index.html）: 言語を選んだことがなければ、ブラウザの言語の版へ移る（対応していない言語なら英語）。
# 選んだ言語（記憶）があればそれに従う。本文より先に動かす。
# HTTP(S) 上では期待する入口パス（BASE / BASE+"index.html"）にいるときだけ絶対パスへ遷移し、
# 万一別パスでフォールバック配信されても末尾へ言語コードを足し続ける再帰リダイレクトを起こさない。
LANG_REDIRECT = """<script>
(function () {
  var LANGS = __LANGS__, BASE = __BASE__, c = null;
  var isHttp = location.protocol === 'http:' || location.protocol === 'https:';
  if (isHttp) {
    var p = location.pathname;
    var bare = BASE.length > 1 ? BASE.slice(0, -1) : BASE;
    if (p !== BASE && p !== bare && p !== BASE + 'index.html') return;
  }
  try { c = localStorage.getItem('fl-lang'); } catch (e) {}
  if (LANGS.indexOf(c) < 0) {
    c = null;
    var prefs = navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || 'ja'];
    for (var i = 0; i < prefs.length && !c; i++) {
      var p = String(prefs[i]).toLowerCase();
      // 中国語は字種で簡体字と繁体字に分ける（zh-TW / zh-HK / zh-MO と Hant が繁体字）
      if (p.indexOf('zh') === 0) {
        c = (/hant|tw|hk|mo/.test(p) ? 'zh-hant' : 'zh-hans');
        if (LANGS.indexOf(c) < 0) c = null;
        continue;
      }
      var b = p.slice(0, 2);
      if (LANGS.indexOf(b) >= 0) c = b;
    }
    if (!c) c = 'en';
  }
  var dest = (isHttp ? BASE : '') + c + '/' + location.search + location.hash;
  location.replace(dest);
})();
</script>"""


def lang_row(d: Data, base: str, lang: str) -> ledger.Row:
    """言語ごとの行（COM-ROT-ORDER-KO など）があればそれ、なければ共通の行を使う。"""
    rid = f"{base}-{lang.upper()}"
    if rid in d.rows:
        return d.row(rid)  # 行があるのに ○ でなければ row() が止める（黙って共通の行に戻さない）
    return d.row(base)


def rotation(d: Data, lang: str | None = None) -> tuple[list[str], list[int], str]:
    """日替わりの周期・起点の日・起点のルールを台帳から取る。

    言語ごとの行（COM-ROT-ORDER-KO / COM-ROT-ANCHOR-KO）があればそちらを使う。
    サービスのパッチ時期が違うと位相もずれるので、基準日は言語ごとに置けるようにしてある。
    """
    lg = lang or i18n.lang()
    by_name = {rule_names_ja(r)[0]: r for r in RULE_ORDER}
    order_row = lang_row(d, "COM-ROT-ORDER", lg)
    cycle = []
    for part in re.split(r"→", order_row.value):
        p = part.strip()
        if not p or p.startswith("（"):
            continue
        name = re.sub(r"[（(].*$", "", p).strip()
        if name not in by_name:
            raise BuildError(f"{order_row.id} のルール名 {name!r} が分からない")
        cycle.append(by_name[name])
    anchor_row = lang_row(d, "COM-ROT-ANCHOR", lg)
    anchor = [int(x) for x in anchor_row.value.split("-")]
    m = re.search(r"（(.+?)が開催された日", anchor_row.label)
    if not m or m.group(1) not in by_name:
        raise BuildError(f"{anchor_row.id} の項目名から起点のルールが読めない")
    anchor_rule = by_name[m.group(1)]
    if cycle.count(anchor_rule) != 1:
        raise BuildError(f"起点のルールが周期の中に1回だけでない。{anchor_row.id} の起点を選び直す")
    return cycle, anchor, anchor_rule



def page(d: Data, title: str, panels_html: str, prefix: str, *, extra_cls: str = "", top: bool = False,
         here: str = "", root: str | None = None) -> str:
    rpath = ap(prefix) if root is None else root
    cycle, anchor, anchor_rule = rotation(d)
    js = (
        JS.replace("__W__", str(CANVAS_W)).replace("__H__", str(CANVAS_H))
        .replace("__WIDE_MIN_W__", str(WIDE_MIN_W)).replace("__WIDE_MIN_H__", str(WIDE_MIN_H))
        .replace("__LAND_MIN_W__", str(COMPACT_LANDSCAPE_MIN_W))
        .replace("__CYCLE__", json.dumps(cycle)).replace("__ANCHOR__", json.dumps(anchor))
        .replace("__ANCHOR_RULE__", json.dumps(anchor_rule)).replace("__MAX__", str(MYJOB_MAX))
        .replace("__TODAY_ENABLED__", "true" if show_today() else "false")
        .replace("__TODAY__", json.dumps(L("今日"), ensure_ascii=False))
    )
    redirect = ""  # 言語の振り分けは入口のページ（entry_page）だけ
    svg = SVG_DEFS_PATH.read_text(encoding="utf-8")
    meta = ogp_tags(
        url=share_url(here),
        title=title,
        description=og_description(here),
        image=og_image_url(here),
        locale=OGP_LOCALES[i18n.lang()],
    )
    return (
        f'<!doctype html>\n<html lang="{i18n.lang()}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f'<title>{esc(title)}</title>{meta}{redirect}{favicon_tags(rpath)}'
        f'<link rel="stylesheet" href="{rpath}assets/site.css?v={css_version()}"></head>'
        f'<body class="{extra_cls}">{svg}<div id="stage">{panels_html}</div>{js}</body></html>\n'
    )


def rule_panel(d: Data, rule: str, prefix: str, here: str) -> str:
    import pages

    spec = pages.SPECS[rule]
    left = spec["blocks"](d, prefix)
    return (
        f'<div class="panel" data-rule="{rule}">{header(d, rule, spec, prefix, here)}'
        f'<main class="main"><section class="col rule">{left}</section>'
        f'<section class="col common">{common_column(d, prefix)}</section></main>{footer(d, here, prefix)}</div>'
    )


def jobs_page(d: Data, prefix: str) -> str:
    all_codes = [c for _, _, codes in JOB_GROUPS for c in codes]
    cd = Card(d, [f"COM-JOB-{c}-{k}" for c in all_codes for k in ("DMG", "TAKEN", "LB")])
    tables = []
    for half in (JOB_GROUPS[:2] + [JOB_GROUPS[3]], [JOB_GROUPS[2], JOB_GROUPS[4]]):
        trs = []
        for role, img, codes in half:
            trs.append(f'<tr class="role"><td colspan="5"><img src="{ap(prefix)}assets/img/{img}" alt="">{esc(L(role))}</td></tr>')
            for code in codes:
                dmg, taken, lb = job_cells(cd, code)
                trs.append(
                    f'<tr data-job="{code}"><td class="jn"><img src="{ap(prefix)}assets/img/job_{code}.png" alt="">{esc(job_name(d, code))}</td>'
                    f'<td>{dmg}</td><td>{taken}</td><td>{lb}</td><td class="lbn">{esc(lb_name(d, code))}</td></tr>'
                )
        tables.append(
            f'<div class="hscroll"><table class="jobtable"><tr><th>{H("ジョブ")}</th><th>{H("与ダメ")}</th><th>{H("被ダメ")}</th>{lb_header(d)}'
            f'<th>{H("リミットブレイク")}</th></tr>{"".join(trs)}</table></div>'
        )
    body = (
        '<p class="lead">' + H("与ダメ・被ダメはフロントラインでのジョブ補正。LB は基準の蓄積時間に補正を足した秒数（順位による倍率は含まない）。"
                               "行を押すと自分のジョブとして記憶し、各ルールのページに出ます（{0}つまで）。",
                               f'<span data-ui="{MYJOB_MAX}">{MYJOB_MAX}</span>') + "</p>"
        f'<div class="jobtables">{"".join(tables)}</div>'
    )
    hdr = (
        f'<header class="hdr"><div class="title"><h1>{H("ジョブ補正")}<small>{H("フロントライン共通")}</small></h1></div>'
        f"{nav(d, 'jobs', prefix, 'jobs/')}</header>"
    )
    return f'<div class="panel jobs">{hdr}<main class="main one">{body}</main>{footer(d, "jobs/", prefix)}</div>'

def sources_page(d: Data, prefix: str) -> str:
    used = sorted({s for rid in d.used for s in d.rows[rid].sources})
    foreign = i18n.lang() != "ja"
    trs = []
    for sid in used:
        s = d.sources.get(sid, {})
        url = s.get("URL", "")
        name = esc(s.get("名称", sid))
        link = f'<a href="{esc(url)}" rel="noopener">{name}</a>' if url.startswith("https://") else name
        trs.append(
            f'<tr><td class="sid">{esc(sid)}</td><td class="kind">{esc(L(s.get("種別", "")) if s.get("種別") else "")}</td>'
            # 名称は出典の原文のまま（引用）。公開・更新の欄は日本語の注記なので、日本語のページにだけ出す
            f'<td class="cite" lang="ja">{link}</td>'
            + ("" if foreign else f'<td>{esc(s.get("公開・更新", ""))}</td>')
            # 取得日の欄の注記（取得不可など）は日本語なので、ほかの言語では日付だけ
            + f'<td>{esc(s.get("取得日", "") if not foreign else ", ".join(re.findall(r"\d{4}-\d{2}-\d{2}", s.get("取得日", ""))))}</td></tr>'
        )
    body = (
        '<p class="lead">' + H("このサイトの値の出典（ページに出している値が使うものだけ）。公式は株式会社スクウェア・エニックスの公表、"
                               "外部はファンの資料（数値の出典として引用。文章は写していない）、ゲーム内は管理者のゲーム内確認。") + "</p>"
        f'<div class="srcwrap"><table class="srcs"><tr><th>ID</th><th>{H("種別")}</th><th>{H("名称")}</th>'
        + ("" if foreign else f'<th>{H("公開・更新")}</th>')
        + f'<th>{H("取得日")}</th></tr>{"".join(trs)}</table></div>'
    )
    hdr = (
        f'<header class="hdr"><div class="title"><h1>{H("出典")}<small>{H("フロントライン早見表")}</small></h1></div>'
        f"{nav(d, 'sources', prefix, 'sources/')}</header>"
    )
    return f'<div class="panel sources">{hdr}<main class="main one">{body}</main>{footer(d, "sources/", prefix)}</div>'


def _uval(d: Data, rid: str) -> str:
    r = d.row(rid)
    if r.unit == "規則":
        txt = L(r.value)
    elif r.unit in ("パッチ", "残り時間（分:秒）"):
        txt = r.value
    elif r.unit == "分（残り時間）":
        parts = r.value.split("〜")
        txt = (F("{0}〜{1}", parts[0], parts[1]) if len(parts) == 2 else r.value) + U("分")
    elif r.unit in ("倍", "倍（通常時の速さに対して）"):
        txt = f"×{fmt(d.num(rid, r.unit))}"
    elif r.unit in ("%", "%（最大HPに対して）"):
        txt = f"{fmt(d.num(rid, r.unit))}%"
    elif r.unit == "秒":
        txt = fmt(d.num(rid, r.unit)) + U("秒")
    elif r.unit in ("戦術値", "情報値"):
        txt = signed(d.num(rid, r.unit)) + U(r.unit)
    else:
        txt = fmt(d.num(rid, r.unit))
    return f'<span class="v" data-src="{rid}">{esc(txt)}</span>'


def _unk_items(items: list[tuple[str, str]]) -> str:
    return "".join(
        f'<div class="unk-item"><h3>{head}</h3><p>{desc}</p></div>'
        for head, desc in items
    )


def unknowns_page(d: Data, prefix: str) -> str:
    """付録: 未確定の仕様一覧とゲーム内検証の情報提供窓口（GitHub Issues へ誘導）。"""
    cta = (
        '<section class="card unk-cta">'
        f'<h2>{H("情報提供のお願い")}</h2>'
        f'<p>{H("公式ガイドやパッチノートに明記されていない計算式や細かい挙動は、コミュニティでの検証知見や暫定の仮定を用いています。ゲーム内で挙動を確認できた方は、ぜひ情報をお寄せください。")}</p>'
        f'<p class="unk-policy">{H("確認方法はゲーム内の通常表示（バトルログ・フライテキスト・専用HUD・録画のタイムスタンプ）に限ります。外部ツールやクライアントからの抽出データは受け付けません。")}</p>'
        '<div class="unk-actions">'
        f'<a class="unk-btn primary" href="{ISSUES_URL}" target="_blank" rel="noopener noreferrer">{H("GitHub Issues で情報提供する")}</a>'
        f'<a class="unk-btn" href="{X_URL}" target="_blank" rel="noopener noreferrer">{H("X (@idioskobutachan) で知らせる")}</a>'
        '</div></section>'
    )

    sim_sys_items = [
        (
            H("基礎換算（乱数振れ幅は確認済み）"),
            H("現在の設定: 基礎換算 {0}・乱数幅 ±{1}。木人での乱数振れ幅なしは確認済みです。フロントライン試合内で基礎換算に隠れた係数がないかのみ確認を残しています。",
              _uval(d, "SIM-CALC-POTENCY-PER-DMG"), _uval(d, "SIM-CALC-VARIANCE-PCT")),
        ),
        (
            H("FLジョブ補正の合成則"),
            H("現在の暫定設定: {0}。攻撃側の与ダメージ補正と防御側の被ダメージ補正を加算するか乗算するかについて、外部検証資料に基づき加算を採用しています。",
              _uval(d, "SIM-CALC-FL-MOD-COMBINE")),
        ),
        (
            H("不退転と戦意高揚の合成則"),
            H("現在の暫定設定: {0}。制圧戦の拠点内バフ（不退転 {1}）と戦意高揚の倍率が乗算か加算かを確認中です。",
              _uval(d, "SIM-CALC-SHEER-WILL-COMBINE"), _uval(d, "SEC-SHEER-WILL-MULT")),
        ),
        (
            H("複数バフ・軽減・被ダメージ上昇の合成則"),
            H("現在の暫定設定: {0}。複数の強化・軽減・弱体が同時に付与された際の重ね方に例外がないかを確認中です。",
              _uval(d, "SIM-CALC-BUFF-COMBINE")),
        ),
        (
            H("防御効果半減の計算式"),
            H("現在の暫定設定: {0}。防御（{1}軽減）中にシールドスマイトや連環計が命中した後の実際の軽減率を確認中です。",
              _uval(d, "SIM-CALC-GUARD-HALF-MODE"), _uval(d, "SIM-CMN-GUARD-MIT")),
        ),
        (
            H("回復力相当バリアと戦意高揚"),
            H("現在の暫定設定: 換算 {0}・防御側戦意高揚を {1}。回復力相当バリアに戦意高揚が乗るか、他者から付与された場合は誰の戦意高揚を参照するかを確認中です。",
              _uval(d, "SIM-CALC-BARRIER-POTENCY"), _uval(d, "SIM-CALC-BARRIER-BH-APPLY")),
        ),
        (
            H("端数処理の位置"),
            H("現在の暫定設定: {0}。倍率計算ごとの段階切り捨てか最終切り捨てかを確認中です。",
              _uval(d, "SIM-CALC-ROUNDING")),
        ),
        (
            H("距離・残HP比例スキルの途中補間"),
            H("現在の暫定設定: {0}。天竜点睛（距離）やナーストレンド・スマイト・イーブンタイド等（残りHP）の最小〜最大間の変化が線形か段階式かを確認中です。",
              _uval(d, "SIM-CALC-VAR-INTERP")),
        ),
        (
            H("継続ダメージの発生間隔・設置型の初回判定"),
            H("現在の暫定設定: {0}毎。対象付与型DoTは効果時間に応じた回数、地面設置型（土遁の術・ソルトアース）は設置時＋定期判定として計算し、途中解除・離脱用に回数選択を用意しています。",
              _uval(d, "SIM-CALC-DOT-TICK-SEC")),
        ),
    ]

    sim_act_items = [
        (
            H("リーパー「デスワラント／フェイトシール」"),
            H("蓄積ダメージ加算率 {0} の部分にジョブ補正・バフが再度掛かるか、起爆時に相手の防御・軽減で減衰するかが未確定です。現在の暫定動作: 基礎威力部分にのみ各補正を適用し、蓄積期間中に与えた実ダメージの当該割合をそのまま固定加算しています（二重補正なし・起爆時の再軽減なし）。",
              _uval(d, "AMEL-RPR-A07-COMPILE-PCT")),
        ),
        (
            H("タンクロール「フルスイング」"),
            H("威力 {0} の初段ダメージ自体が防御軽減を受けた後に防御を解除するか、解除後のダメージが入るかが未確定です。現在の暫定動作: 初段には防御の軽減を適用したうえで防御を解除し、後続のアクションから防御なしとして計算しています。",
              _uval(d, "SIM-ROLE-FULLSWING-POT")),
        ),
        (
            H("ナイト「ホーリーシェルトロン」"),
            H("バリア量 {0}（爆破加算率 {1}）の時間経過による周辺ダメージに、戦意高揚によるバリア増加分が反映されるかが公式説明上は未記載です。現在の暫定動作: コミュニティでの検証報告に基づき、攻撃側の戦意高揚を {2} 設定とし、バリア増加分を反映した威力に戦意高揚の与ダメージ上昇も乗せて計算しています。",
              _uval(d, "ATNK-PLD-A08-BARRIER"), _uval(d, "ATNK-PLD-A08-BURST-PCT"), _uval(d, "SIM-CALC-SHELTRON-BH-APPLY")),
        ),
    ]

    rule_items = [
        (
            H("共通・地域別サービス"),
            H("リミットゲージの非戦闘中・戦闘不能中の蓄積有無、順位補正（{0} / {1}）の実時間への効き方、時間切れ・同点時の細則、中国語（簡体字・繁体字）サービスの日替わり基準日、繁体字版の演習戦実装時期が未確認です。現在の暫定表示: LB欄は基準秒数と順位倍率を併記し、時間切れは終了時点のスコア順・同点引き分けとして記載しています。簡体字・繁体字版では今日の自動選択を行わず、繁体字版（現行データ {2} に対し未実装）では演習戦と雪精の祝福を非表示にしています。",
              _uval(d, "COM-LB-RANK1"), _uval(d, "COM-LB-RANK3"), _uval(d, "COM-META-PATCH")),
        ),
        (
            H("外縁遺跡群（制圧戦）"),
            H("拠点占拠完了時の一時ボーナスの有無と人数による占拠時間変化、中央イベントの出現順序規則・間隔、邀撃ドローンαの出現率、落下・中立モンスター死での減点有無が未確定です。現在の暫定表示: 拠点は継続加算のみ（一時ボーナス・占拠秒数は非掲載）、中央イベントは初回時刻と戦況情報HUDの案内のみを掲載し、戦闘不能減点（{0}）は原因を区別せず記載しています。",
              _uval(d, "SEC-KO-LOSS")),
        ),
        (
            H("シールロック（争奪戦）"),
            H("起動前のマップ予告表示の有無、状態変化直後の再アクセス不可時間、残り {0} 以降のランク出現傾向が未確定です。現在の暫定表示: 起動前予告と再アクセス不可時間は非掲載とし、後半はランクBが起動せずA・Sのみが出るものとして記載しています。",
              _uval(d, "SEI-CAP-SWITCH")),
        ),
        (
            H("フィールド・オブ・グローリー（砕氷戦）"),
            H("戦意高揚の与ダメージ上昇がアイスドトームリスへのダメージにも乗るか、落下など敵が関与しない戦闘不能で情報値が減るかが未確定です。現在の暫定表示: 氷への戦意高揚の適用有無は記載せず、味方の戦闘不能減点（{0}）は原因を区別せず記載しています。",
              _uval(d, "SHA-DEATH-LOSS")),
        ),
        (
            H("オンサル・ハカイル（終節戦）"),
            H("複数人で同時に触れた際の契約キャスト時間短縮の有無、放置された有効状態の無垢の土地が時間で消滅するか、契約完了時の戦意値獲得有無が未確定です。現在の暫定表示: 契約キャスト時間は人数によらず一定（{0}）とし、有効状態の自然消滅および契約時の戦意値獲得はない前提で記載を省略しています。",
              _uval(d, "NAA-CLAIM-CAST")),
        ),
        (
            H("ウォーコー・チーテ（演習戦）"),
            H("天候「雪」が試合中に複数回発生しうるか、開始時間帯の振れ幅、オーロラ中のLB蓄積倍率と順位補正の重なり、雪精の祝福の付与判定タイミングが未確定です。現在の暫定表示: 開始しうる時間帯（雪 {0} / オーロラ {1}）を帯で示し、オーロラ中のLB蓄積（{2}）は順位補正等と重なるものとして記載、雪精の祝福（{3}）は範囲内の円が満ちた時点で付与されるものとして記載しています。",
              _uval(d, "TRI-WX-SNOW-START"), _uval(d, "TRI-WX-AURORA-START"),
              _uval(d, "TRI-AURORA-LB-RATE"), _uval(d, "TRI-SNOW-BARRIER-PCT")),
        ),
    ]

    sec1 = f'<section class="card unk-sec"><h2>{H("ダメージ計算（共通計算式）")}</h2><div class="unk-grid">{_unk_items(sim_sys_items)}</div></section>'
    sec2 = f'<section class="card unk-sec"><h2>{H("ダメージ計算（個別アクション）")}</h2><div class="unk-grid">{_unk_items(sim_act_items)}</div></section>'
    sec3 = f'<section class="card unk-sec"><h2>{H("フロントライン各ルール・地域別仕様")}</h2><div class="unk-grid">{_unk_items(rule_items)}</div></section>'
    hdr = (
        f'<header class="hdr"><div class="title"><h1>{H("未確定の仕様")}<small>{H("情報提供のお願い")}</small></h1></div>'
        f"{nav(d, 'unknowns', prefix, 'unknowns/')}</header>"
    )
    return f'<div class="panel unknowns">{hdr}<main class="main one unk-main">{cta}{sec1}{sec2}{sec3}</main>{footer(d, "unknowns/", prefix)}</div>'


def build_lang(d: Data, base: Path) -> dict[Path, str]:
    """今の言語（i18n.lang()）のページ一式。base はルートか <lang>/。"""
    d.used = set()  # 出典一覧と取得日の範囲は、その言語のページで使った行だけにする
    rules = rules_for()
    out: dict[Path, str] = {}
    out[base / "index.html"] = page(
        d, page_title(""), "".join(rule_panel(d, r, "", "") for r in rules), "", top=True, here=""
    )
    for r in rules:
        here = f"{r}/"
        out[base / r / "index.html"] = page(d, page_title(here), rule_panel(d, r, "../", here), "../", here=here)
    out[base / "jobs" / "index.html"] = page(d, page_title("jobs/"), jobs_page(d, "../"), "../", here="jobs/")
    import sim

    lg = i18n.lang()
    sim_prefix = f"../../{lg}/"
    out[FRONT / "sim" / lg / "index.html"] = page(
        d, page_title("sim/"), sim.sim_page(d, sim_prefix, root="../../"), sim_prefix, here="sim/", root="../../"
    )
    out[base / "sim" / "index.html"] = moved_page(
        f"../../sim/{lg}/",
        canonical=f"{SITE_ORIGIN}/sim/{lg}/",
        asset_prefix="../../",
        lang=lg,
        title=page_title("sim/"),
        label=page_title("sim/"),
    )
    out[base / "unknowns" / "index.html"] = page(d, page_title("unknowns/"), unknowns_page(d, "../"), "../",
                                                 extra_cls="scroll", here="unknowns/")
    # 出典一覧は最後に作る（ほかのページで使った行の出典を集めるため）
    out[base / "sources" / "index.html"] = page(d, page_title("sources/"), sources_page(d, "../"), "../",
                                                 extra_cls="scroll", here="sources/")
    rng = fetched_range(d)
    return {path: text.replace(FETCHED_MARK, esc(rng)) for path, text in out.items()}


OLD_JA_PAGES = [*RULE_ORDER, "jobs", "sources"]  # 2026-10-29 までルート直下にあった日本語のページ


def entry_page(*, base_path: str = "/", asset_prefix: str = "", title: str = "FF14 Frontline",
               here: str = "", og_title: str | None = None) -> str:
    """入口: 言語を選ぶ（スクリプトが動けば、すぐ選んだ言語かブラウザの言語の版へ移る）。"""
    i18n.set_lang("ja")
    meta = ogp_tags(
        url=f"{SITE_ORIGIN}{base_path}",
        title=og_title or (page_title("sim/") if here == "sim/" else L("フロントライン早見表")),
        description=og_description(here),
        image=og_image_url(here),
        locale=OGP_LOCALES["ja"],
        alternate_locales=[loc for lg, loc in OGP_LOCALES.items() if lg != "ja"],
    )
    svg = SVG_DEFS_PATH.read_text(encoding="utf-8")
    links = "".join(
        f'<li><a href="{lg}/" data-lang="{lg}" lang="{lg}" hreflang="{lg}">{flag(lg)}{esc(i18n.LANG_NAMES[lg])}</a></li>'
        for lg in i18n.LANGS
    )
    redirect = (
        LANG_REDIRECT
        .replace("__LANGS__", json.dumps(i18n.LANGS))
        .replace("__BASE__", json.dumps(base_path))
    )
    return (
        '<!doctype html>\n<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f'<title>{esc(title)}</title>{meta}'
        + redirect
        + favicon_tags(asset_prefix)
        + f'<link rel="stylesheet" href="{asset_prefix}assets/site.css?v={css_version()}"></head>'
        f'<body class="entry">{svg}<main><h1>{esc(title)}</h1><ul class="entry-langs">{links}</ul>'
        '<p class="ftr-entry">© SQUARE ENIX</p></main>'
        "<script>document.querySelectorAll('[data-lang]').forEach(function (a) { a.addEventListener('click', function () {"
        " try { localStorage.setItem('fl-lang', a.dataset.lang); } catch (e) {} }); });</script></body></html>\n"
    )


def not_found_page() -> str:
    """404 ページ。ルート直下に置くことで Cloudflare Pages の SPA フォールバックを無効化し、存在しない URL での再帰リダイレクトを防ぐ。"""
    return (
        '<!doctype html>\n<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        '<title>404｜FF14 Frontline</title>'
        + favicon_tags("/")
        + f'<link rel="stylesheet" href="/assets/site.css?v={css_version()}"></head>'
        '<body class="entry"><main><h1>404</h1>'
        '<p>ページが見つかりませんでした / Page not found</p>'
        '<ul class="entry-langs"><li><a href="/">フロントライン早見表</a></li><li><a href="/sim/">ダメージ計算</a></li></ul>'
        '<p class="ftr-entry">© SQUARE ENIX</p></main></body></html>\n'
    )


def moved_page(to: str, *, canonical: str | None = None, asset_prefix: str = "../",
               lang: str = "ja", title: str = "フロントライン早見表",
               label: str = "フロントライン早見表（日本語）へ") -> str:
    """旧 URL の場所に置く案内（新しい URL へ移る）。"""
    canon = canonical or to
    return (
        f'<!doctype html>\n<html lang="{esc(lang)}"><head><meta charset="utf-8">'
        f'<meta http-equiv="refresh" content="0; url={esc(to)}"><link rel="canonical" href="{esc(canon)}">'
        f'<title>{esc(title)}</title>'
        + favicon_tags(asset_prefix)
        + f"<script>location.replace({json.dumps(to)} + location.search + location.hash);</script></head>"
        f'<body><p><a href="{esc(to)}">{esc(label)}</a></p></body></html>\n'
    )


def _md_inline(md: str) -> str:
    """README.md のインライン要素を HTML に直す（コード・リンク・強勢・強調だけ）。"""
    import re as _re

    out: list[str] = []
    i = 0
    pattern = _re.compile(r"(`[^`]+`|\[[^\]]+\]\([^)]*\)|\*\*[^*]+\*\*)")
    for m in pattern.finditer(md):
        out.append(esc(md[i:m.start()]))
        tok = m.group(0)
        if tok.startswith("`"):
            out.append(f"<code>{esc(tok[1:-1])}</code>")
        elif tok.startswith("["):
            text, _, url = tok[1:-1].rpartition("](")
            url = url.rstrip(")")
            out.append(f'<a href="{esc(url)}" rel="noopener">{esc(text)}</a>')
        else:  # **strong**
            out.append(f"<strong>{esc(tok[2:-2])}</strong>")
        i = m.end()
    out.append(esc(md[i:]))
    return "".join(out)


def _md_blocks(md: str) -> str:
    """README.md をブロック単位で HTML に直す（見出し・箇条書き・段落）。"""
    lines = md.split("\n")
    out: list[str] = []
    para: list[str] = []
    ul: list[str] = []

    def flush_para() -> None:
        nonlocal para
        if para:
            out.append("<p>" + _md_inline(" ".join(para)) + "</p>")
            para = []

    def flush_ul() -> None:
        nonlocal ul
        if ul:
            out.append("<ul>" + "".join(f"<li>{_md_inline(x)}</li>" for x in ul) + "</ul>")
            ul = []

    for ln in lines:
        s = ln.strip()
        if s.startswith("### "):
            flush_para(); flush_ul(); out.append(f"<h3>{_md_inline(s[4:])}</h3>")
        elif s.startswith("## "):
            flush_para(); flush_ul(); out.append(f"<h2>{_md_inline(s[3:])}</h2>")
        elif s.startswith("# "):
            flush_para(); flush_ul(); out.append(f"<h1>{_md_inline(s[2:])}</h1>")
        elif s.startswith("- "):
            flush_para(); ul.append(s[2:])
        elif s.startswith("---") or not s:
            flush_para(); flush_ul()
        else:
            flush_ul(); para.append(s)
    flush_para(); flush_ul()
    return "\n".join(out)


def about_page() -> str:
    """このサイトについて（権利・出典）。README.md を HTML にして出す（日本語のみ。権利の説明の正典は日本語）。"""
    i18n.set_lang("ja")  # 言語のループの前に作る。about は日本語だけ
    md = (FRONT / "README.md").read_text(encoding="utf-8")
    body = _md_blocks(md)
    title = "このサイトについて（権利・出典）｜フロントライン早見表"
    meta = ogp_tags(
        url=ABOUT_URL,
        title=title,
        description=og_description(""),
        image=og_image_url(""),
        locale=OGP_LOCALES["ja"],
    )
    return (
        '<!doctype html>\n<html lang="ja" class="about"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f'<title>{esc(title)}</title>{meta}'
        + favicon_tags("")
        + f'<link rel="stylesheet" href="assets/site.css?v={css_version()}"></head>'
        f'<body class="about"><main class="about-main"><header class="about-hdr"><h1>このサイトについて<small>権利・出典</small></h1></header>'
        f'<article class="about-body">{body}</article>'
        f'<footer class="ftr"><span>© SQUARE ENIX</span><a href="index.html">フロントライン早見表へ</a></footer></main></body></html>\n'
    )


def build(d: Data) -> dict[Path, str]:
    """生成するファイルの中身を返す（書き込みはしない）。各言語は <lang>/、ダメージ計算は sim/<lang>/、入口は index.html・sim/index.html、404 は 404.html、サイトについて（権利・出典）は about.html。"""
    out: dict[Path, str] = {
        FRONT / "index.html": entry_page(base_path="/", asset_prefix="", title="FF14 Frontline", here=""),
        FRONT / "sim" / "index.html": entry_page(
            base_path="/sim/", asset_prefix="../", title="FF14 Frontline — Damage Calculator", here="sim/"
        ),
        FRONT / "404.html": not_found_page(),
        FRONT / "about.html": about_page(),
    }
    out.update({
        FRONT / name / "index.html": moved_page(f"../ja/{name}/", canonical=f"{SITE_ORIGIN}/ja/{name}/")
        for name in OLD_JA_PAGES
    })
    try:
        for lg in i18n.LANGS:
            i18n.set_lang(lg)
            out.update(build_lang(d, FRONT / lg))
    except i18n.I18nError as exc:
        raise BuildError(str(exc)) from exc
    finally:
        i18n.set_lang("ja")
    return out


def load() -> Data:
    ledgers, sources, errors = ledger.load_all()
    if errors:
        raise BuildError("台帳の検証エラー:\n" + "\n".join(errors))
    return Data(ledgers, sources)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="生成物が最新かだけを確かめる")
    args = ap.parse_args()
    try:
        files = build(load())
    except BuildError as exc:
        print(f"生成できない: {exc}", file=sys.stderr)
        return 2
    stale = []
    for path, text in files.items():
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    if args.check:
        for p in stale:
            print(f"古い: {p.relative_to(FRONT.parent)}")
        print("生成物は最新" if not stale else f"生成物が台帳と合っていない（{len(stale)} 件）。build.py を実行する")
        return 1 if stale else 0
    print(f"生成: {len(files)} ファイル")
    return 0


if __name__ == "__main__":
    sys.exit(main())
