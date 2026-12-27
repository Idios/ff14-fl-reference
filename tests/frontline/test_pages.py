"""公開ページをブラウザで開いて確かめる（Playwright。ブラウザがなければ飛ばす）。

- wide の想定表示領域ではスクロールが出ず、文字が欄の外にはみ出さない（計画のアンチゴール「スクロールしないと見えない」）。compact は縦スクロール可で、横スクロールと文字の重なりがないこと。横向き（幅760px以上）は本体が2列になること。
- 文字の下限: wide は画面上の実寸で 24px 以上（モックの倍）。compact は CSS px で 16px 以上。
- モードの境界: 幅1280px以上かつ高さ608px以上なら wide、それ以外は compact。
- 今日のルール: ユーザーがゲーム内で確かめた日（2026-10-27 オンサル・ハカイル、10-28 ウォーコー・チーテ）と、
  0:00 JST の切り替わり。
- 自分のジョブの選択（3つまで）と記憶、リンク切れがないこと。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import build
import i18n
import pytest
from conftest import FRONT

sync_api = pytest.importorskip("playwright.sync_api")

MIN_PX = 24.0  # 画面上の実寸（CSS px × 表示倍率 × デバイスの倍率）
VIEWPORTS = [
    (1920, 945, 1.0),  # 1920×1080・表示スケール100%・最大化（ブックマークバーなし）
    (1920, 912, 1.0),  # 同・ブックマークバーあり
    (1920, 1080, 1.0),  # 全画面（F11）
    (1536, 801, 1.25),  # 表示スケール125%・最大化
]
PAGE_NAMES = ["index.html", "secure/index.html", "seize/index.html", "shatter/index.html", "naadam/index.html",
              "triumph/index.html", "jobs/index.html"]
# 全言語で同じ検査をする。ただし、そのサービスに無いルール（現在は zh-hant の演習戦）のページは開かない
PAGES = [
    f"{lg}/{p}"
    for lg in i18n.LANGS
    for p in PAGE_NAMES
    if not (p.startswith("triumph/") and "triumph" not in build.rules_for(lg))
] + [f"sim/{lg}/index.html" for lg in i18n.LANGS]

# compact（幅1280px以上かつ高さ608px以上でないとき）の表示領域。
# 390 / 360 / 844 は物理解像度ではなく CSS のレイアウト幅（スマホの dpr は 2.6〜3.5）。
COMPACT_VIEWPORTS = [
    (390, 844, 3.0),  # iPhone 縦
    (360, 800, 3.0),  # Android 縦
    (844, 390, 3.0),  # iPhone 横（2列）
    (667, 375, 2.0),  # 狭い iPhone 横（2列の下限未満なので1列）
    (768, 1024, 2.0),  # タブレット縦
    (1279, 1080, 1.0),  # 幅の境界直下（横向きなので2列）
    (1920, 607, 1.0),  # 高さの境界直下（横向きなので2列）
]
COMPACT_MIN_PX = 16.0  # CSS px（devicePixelRatio は掛けない）

# 縦スクロールする文書ページ（サイトについて・出典）。wide / compact の縦横すべてで
# ホイールで末尾まで読めること（about.html は wide で html が overflow:hidden のままだとスクロールできない）。
SCROLL_DOC_PAGES = ["about.html", "ja/sources/index.html", "ja/unknowns/index.html"]
SCROLL_DOC_VIEWPORTS = [
    VIEWPORTS[0], VIEWPORTS[3],
    COMPACT_VIEWPORTS[0], COMPACT_VIEWPORTS[2], COMPACT_VIEWPORTS[3], COMPACT_VIEWPORTS[6],
]


def compact_pages() -> list[str]:
    """compact を検査するページ。全言語の全ルール・トップ・ジョブ・シミュレータ・未確定仕様・出典。"""
    out = []
    for lg in i18n.LANGS:
        out += [f"{lg}/{p}" for p in PAGE_NAMES if not (p.startswith("triumph/") and "triumph" not in build.rules_for(lg))]
        out.append(f"sim/{lg}/index.html")
        out.append(f"{lg}/unknowns/index.html")
        out.append(f"{lg}/sources/index.html")
    return sorted(set(out))


COMPACT_PAGES = compact_pages()
COMPACT_REPRESENTATIVE = [
    "ja/index.html", "ja/secure/index.html", "ja/seize/index.html", "ja/shatter/index.html",
    "ja/naadam/index.html", "ja/triumph/index.html", "ja/jobs/index.html", "sim/ja/index.html",
    "en/index.html", "en/triumph/index.html", "sim/en/index.html", "zh-hant/shatter/index.html",
    "sim/zh-hant/index.html", "ja/unknowns/index.html", "en/unknowns/index.html", "ja/sources/index.html",
]
JST = timezone(timedelta(hours=9))

MEASURE = """() => {
  const st = document.getElementById('stage');
  // 実際にかかっている倍率（CSS で打ち消されることがあるので、インラインの指定ではなく計算後の行列から読む）
  const tf = getComputedStyle(st).transform;
  const mm = tf && tf !== 'none' ? tf.match(/matrix\\(([^,]+)/) : null;
  const s = mm ? parseFloat(mm[1]) : 1;
  const shown = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !el.closest('[hidden]') && getComputedStyle(el).visibility !== 'hidden'; };
  const texts = [...document.querySelectorAll('#stage *')].filter(e => !e.closest('svg') && shown(e) &&
      [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()));
  const small = texts.map(e => ({px: parseFloat(getComputedStyle(e).fontSize) * s * devicePixelRatio, t: e.textContent.trim().slice(0, 30)}))
                     .filter(x => x.px < __MIN__ - 0.5);
  const out = [];
  for (const e of texts) {
    const r = e.getBoundingClientRect();
    const box = e.closest('.ev, .rk, .card, .hdr, .ftr, .panel').getBoundingClientRect();
    if (r.left < box.left - 1 || r.right > box.right + 1 || r.top < box.top - 1 || r.bottom > box.bottom + 1)
      out.push(e.textContent.trim().slice(0, 30));
  }
  const panel = [...document.querySelectorAll('.panel')].find(p => !p.hidden);
  const main = panel.querySelector('main').getBoundingClientRect();
  const spill = [...panel.querySelectorAll('main .card, main table')].filter(shown)
                  .filter(c => c.getBoundingClientRect().bottom > main.bottom + 1).map(c => (c.querySelector('h2') || c).textContent.trim().slice(0, 20));
  // スクロールは html と body の両方を見る（body が overflow:auto だと、はみ出しは body の中で起きる）
  const over = el => [el.scrollWidth > el.clientWidth + 1, el.scrollHeight > el.clientHeight + 1];
  const de = document.documentElement, bd = document.body;
  const scroll = [de.scrollWidth > innerWidth || over(bd)[0], de.scrollHeight > innerHeight || over(bd)[1]];
  // 見出しの欄（タイトル・勝利条件・撃破・タブ）どうしが重ならず、欄の中で文字があふれない
  // （2026-10-29、撃破に単位を足したとき、文字は見出しの中に収まったまま隣の欄と重なり、上の検査を素通りした）
  const hdr = panel.querySelector('.hdr');
  const kids = hdr ? [...hdr.children].filter(shown) : [];
  const clash = [];
  if (hdr && hdr.scrollWidth > hdr.clientWidth + 1) clash.push('あふれ: hdr');
  kids.forEach((k, i) => {
    if (k.scrollWidth > k.clientWidth + 1) clash.push('あふれ: ' + k.className);
    const a = k.getBoundingClientRect();
    kids.slice(i + 1).forEach(o => {
      const b = o.getBoundingClientRect();
      if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)
        clash.push(k.className + ' と ' + o.className);
    });
  });
  // キャンバスが表示領域からはみ出していないか（縮小が効いていないと、ここで分かる）
  const r = st.getBoundingClientRect();
  const offscreen = r.right > innerWidth + 1 || r.bottom > innerHeight + 1;
  // 「…」で切れている文字（見出しの説明など。overflow:hidden の欄で、中身が欄より広い）
  const cut = [...panel.querySelectorAll('.sub, .wx, .seg, .chip, .st')].filter(shown)
                .filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent.trim().slice(0, 30));
  return {scroll, offscreen, small: small.slice(0, 5), outside: out.slice(0, 5), spill, clash, cut};
}""".replace("__MIN__", str(MIN_PX))


# compact の検査。wide の MEASURE と違い、縦のスクロールは許し、横のスクロールとはみ出しだけを見る。
# 文字は CSS px で判定する（devicePixelRatio を掛けない。スマホの物理ピクセルは大きくても、
# レイアウト幅は 360〜440 CSS px しかないため）。
MEASURE_COMPACT = """() => {
 const stage = document.getElementById('stage');
 const tf = getComputedStyle(stage).transform;
 const scaled = !!tf && tf !== 'none';
 const shown = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !el.closest('[hidden]') && getComputedStyle(el).visibility !== 'hidden'; };
 const panel = [...document.querySelectorAll('.panel')].find(p => !p.hidden);
 const texts = [...panel.querySelectorAll('*')].filter(e => !e.closest('svg') && shown(e) &&
     [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()));
 const small = texts.map(e => ({px: parseFloat(getComputedStyle(e).fontSize), t: e.textContent.trim().slice(0, 30)}))
                    .filter(x => x.px < __MIN__ - 0.5);
 // 文字が囲みの外へ。横スクロールを許した中の要素は、縦だけを見る
 const out = [];
 for (const e of texts) {
   const r = e.getBoundingClientRect();
   const box = e.closest('.ev, .rk, .card, .hdr, .ftr, .panel').getBoundingClientRect();
   const sx = !!e.closest('.hscroll, .bases, .srcwrap, .nav');  // 横スクロールを許した中
   if ((!sx && (r.left < box.left - 1 || r.right > box.right + 1)) || r.top < box.top - 1 || r.bottom > box.bottom + 1)
     out.push(e.textContent.trim().slice(0, 30));
 }
 // 横スクロール（文書全体）
 const de = document.documentElement, bd = document.body;
 const scrollX = de.scrollWidth > innerWidth + 1 || bd.scrollWidth > bd.clientWidth + 1;
 // 囲みから横にはみ出している要素（中でスクロールさせる .hscroll などは除く）
 const boxes = [panel, ...panel.querySelectorAll('.hdr, .ftr, .card, .rk, .ev, .wxfx .fx, .flow .st')].filter(shown);
 const spillX = boxes.filter(e => getComputedStyle(e).overflowX === 'visible')
                     .filter(e => e.scrollWidth > e.clientWidth + 1)
                     .map(e => (e.className || e.tagName).toString().slice(0, 30));
 // タップ領域（44px 以上）
 const taps = [...document.querySelectorAll('.nav a, .meta a, .langs a, .pick, .more, tr[data-job], .share a, .share button, .panel.sim button')].filter(shown)
                .map(e => { const r = e.getBoundingClientRect(); return {w: r.width, h: r.height, t: (e.textContent || e.dataset.pick || e.tagName).trim().slice(0, 20)}; })
                .filter(x => x.w < 43.5 || x.h < 43.5);
 // 本体の列数（compact の横向きだけ2列）
 const main = panel.querySelector('main');
 const ms = getComputedStyle(main);
 const cols = ms.display === 'grid' && ms.gridTemplateColumns !== 'none' ? ms.gridTemplateColumns.split(' ').filter(Boolean).length : 1;
 const mainOne = main.classList.contains('one');
 let sideBySide = false;
 const ruleCol = panel.querySelector('.col.rule'), commonCol = panel.querySelector('.col.common');
 if (ruleCol && commonCol) {
   const a = ruleCol.getBoundingClientRect(), b = commonCol.getBoundingClientRect();
   sideBySide = b.left >= a.right - 1 && Math.abs(b.top - a.top) <= 1;
 }
 const simCfg = panel.querySelector('.col.sim-cfg'), simSk = panel.querySelector('.col.sim-skills');
 if (simCfg && simSk) {
   const a = simCfg.getBoundingClientRect(), b = simSk.getBoundingClientRect();
   sideBySide = b.left >= a.right - 1;
 }
 const ranksCols = [...panel.querySelectorAll('.ranks')].map(r => getComputedStyle(r).gridTemplateColumns.split(' ').length);
 // 残り時間の帯は横スクロールを出さず、目盛りの文字も重ならない
 const bands = [...panel.querySelectorAll('.band')].map(b => {
   const ax = [...b.querySelectorAll('.ax span')].map(e => e.getBoundingClientRect());
   let overlap = false;
   for (let i = 1; i < ax.length; i++) if (ax[i].left < ax[i - 1].right - 1) overlap = true;
   return {sw: b.scrollWidth, cw: b.clientWidth, overlap};
 });
 // 「…」で切れている文字
 const cut = [...panel.querySelectorAll('.sub, .wx, .seg, .chip, .st')].filter(shown)
               .filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent.trim().slice(0, 30));
 // 縦に見切れている文字（区間・天候の札）
 const clipped = [...panel.querySelectorAll('.seg, .wx')].filter(shown)
               .filter(e => e.scrollHeight > e.clientHeight + 1).map(e => e.textContent.trim().slice(0, 30));
 // タイルの中で、数値と説明などが重なっていないか
 const overlaps = [];
 for (const g of panel.querySelectorAll('.ev, .rk')) {
   const kids = [...g.children].filter(shown).map(e => [e, e.getBoundingClientRect()]);
   for (let i = 0; i < kids.length; i++) for (let j = i + 1; j < kids.length; j++) {
     const a = kids[i][1], b = kids[j][1];
     if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)
       overlaps.push((g.className || g.tagName) + ': ' + (kids[i][0].className || kids[i][0].tagName) + ' / ' + (kids[j][0].className || kids[j][0].tagName));
   }
 }
 // 拠点グラフのラベルが隣と重なっていないか
 for (const ch of panel.querySelectorAll('.chart')) {
   const labs = [...ch.querySelectorAll('.bc .lab')].map(e => e.getBoundingClientRect());
   for (let i = 1; i < labs.length; i++) if (labs[i].left < labs[i - 1].right - 1) overlaps.push('chart: label ' + i);
 }
 // 可視の文字どうしが重なっていないか（インラインの断片は除き、親子も除く）
 const textOverlaps = [];
 const blockTexts = texts.filter(e => { const d = getComputedStyle(e).display; return d !== 'inline' && d !== 'contents'; })
                       .filter(e => !e.closest('.hscroll, .bases, .srcwrap, .nav'));  // 横スクロールで外に出る部分は別に見る
 const tres = blockTexts.map(e => [e, e.getBoundingClientRect()]);
 for (let i = 0; i < tres.length; i++) for (let j = i + 1; j < tres.length; j++) {
   const a = tres[i][0], b = tres[j][0], ra = tres[i][1], rb = tres[j][1];
   if (a.contains(b) || b.contains(a)) continue;
   if (ra.left < rb.right - 2 && rb.left < ra.right - 2 && ra.top < rb.bottom - 2 && rb.top < ra.bottom - 2)
     textOverlaps.push(a.textContent.trim().slice(0, 15) + ' / ' + b.textContent.trim().slice(0, 15));
 }
 return {scaled, small: small.slice(0, 5), outside: out.slice(0, 5), scrollX,
         spillX: spillX.slice(0, 5), taps: taps.slice(0, 5), cols, mainOne, sideBySide, ranksCols, bands,
         cut: cut.slice(0, 5), clipped: clipped.slice(0, 5), overlaps: overlaps.slice(0, 5),
         textOverlaps: textOverlaps.slice(0, 5), w: innerWidth, h: innerHeight};
}""".replace("__MIN__", str(COMPACT_MIN_PX))


PW_DEVICES: dict[str, dict] = {}


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        PW_DEVICES.clear()
        PW_DEVICES.update(p.devices)
        b = None
        for channel in ("chrome", "msedge", None):
            try:
                b = p.chromium.launch(channel=channel) if channel else p.chromium.launch()
            except Exception:  # noqa: BLE001 入っていないブラウザは次を試す
                b = None
            if b is not None:
                break
        if b is None:
            pytest.skip("Chromium 系のブラウザがない")
        yield b
        b.close()


def open_page(browser, rel: str, w: int, h: int, dpr: float, *, jobs: list[str] | None = None, now_ms: int | None = None,
              langs: list[str] | None = None):
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=dpr)
    # ブラウザの言語（指定がなければ日本語。トップでの自動の切り替えが、ほかの検査を邪魔しないように）
    ctx.add_init_script(f"Object.defineProperty(navigator, 'languages', {{get: function () {{ return {json.dumps(langs or ['ja-JP'])}; }}}});")
    if jobs is not None:
        ctx.add_init_script(f"localStorage.setItem('fl-myjobs', {json.dumps(json.dumps(jobs))});")
    if now_ms is not None:
        ctx.add_init_script(f"Date.now = function () {{ return {now_ms}; }};")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto((FRONT / rel).resolve().as_uri())
    page.wait_for_timeout(250)
    return ctx, page, errors


@pytest.mark.parametrize("rel", PAGES)
@pytest.mark.parametrize(("w", "h", "dpr"), VIEWPORTS)
@pytest.mark.parametrize("jobs", [[], ["NIN", "WHM", "SMN"]], ids=["no-jobs", "3-jobs"])
def test_fits_one_screen(browser, rel: str, w: int, h: int, dpr: float, jobs: list[str]) -> None:
    ctx, page, errors = open_page(browser, rel, w, h, dpr, jobs=jobs)
    try:
        r = page.evaluate(MEASURE)
        assert r["scroll"] == [False, False], "スクロールが出る"
        assert not r["offscreen"], "キャンバスが表示領域からはみ出す（縮小が効いていない）"
        assert r["spill"] == [], f"欄が下にはみ出す: {r['spill']}"
        assert r["outside"] == [], f"文字が欄の外にはみ出す: {r['outside']}"
        assert r["clash"] == [], f"見出しの欄が重なる・あふれる: {r['clash']}"
        assert r["cut"] == [], f"文字が切れている（…）: {r['cut']}"
        assert r["small"] == [], f"文字が小さすぎる（{MIN_PX}px 未満）: {r['small']}"
        assert errors == []
    finally:
        ctx.close()


SCROLL_DOC = """() => {
  const de = document.documentElement, bd = document.body;
  let bottom = Math.max(de.scrollHeight, bd.scrollHeight);
  for (const e of document.querySelectorAll('body *')) {
    if (e.closest('[hidden]')) continue;
    const r = e.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) bottom = Math.max(bottom, r.bottom + scrollY);
  }
  return {y: scrollY, bodyY: bd.scrollTop, bottom, sw: de.scrollWidth};
}"""


@pytest.mark.parametrize("rel", SCROLL_DOC_PAGES)
@pytest.mark.parametrize(("w", "h", "dpr"), SCROLL_DOC_VIEWPORTS)
def test_document_page_scrolls(browser, rel: str, w: int, h: int, dpr: float) -> None:
    """サイトについて・出典は、どの向き・モードでも縦スクロールして末尾まで読める。"""
    ctx, page, errors = open_page(browser, rel, w, h, dpr)
    try:
        before = page.evaluate(SCROLL_DOC)
        assert before["bottom"] > h + 1, "検査の前提: 画面より長い文書"
        page.mouse.move(w / 2, h / 2)
        page.mouse.wheel(0, 20000)
        page.wait_for_timeout(150)
        after = page.evaluate(SCROLL_DOC)
        scrolled = max(after["y"], after["bodyY"])
        assert scrolled > 0, "ホイールでスクロールできない"
        assert scrolled + h >= before["bottom"] - 2, "末尾までスクロールできない"
        if rel == "about.html":
            assert after["sw"] <= w + 1, "横スクロールが出る"
        assert errors == []
    finally:
        ctx.close()


def test_header_checker_detects_clash(browser) -> None:
    """変異テスト: 見出しのタイトルを長くして隣の欄に重ねると、検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/shatter/index.html", 1920, 945, 1.0)
    try:
        assert page.evaluate(MEASURE)["clash"] == []
        page.evaluate("document.querySelector('.panel .hdr .title h1').textContent = 'フィールド・オブ・グローリー（とても長い名前）'")
        assert page.evaluate(MEASURE)["clash"]
    finally:
        ctx.close()


def test_fit_checker_detects_overflow(browser) -> None:
    """変異テスト: 欄に行を足して画面からあふれさせると、検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/triumph/index.html", 1920, 945, 1.0, jobs=["NIN", "WHM", "SMN"])
    try:
        page.evaluate("""() => { const ul = document.querySelector('.panel .rules');
            for (let i = 0; i < 6; i++) { const li = document.createElement('li'); li.textContent = 'あふれさせるための行'; ul.appendChild(li); } }""")
        r = page.evaluate(MEASURE)
        assert r["spill"] or r["outside"] or any(r["scroll"])
    finally:
        ctx.close()


def test_scroll_checker_detects_unscaled_page(browser) -> None:
    """変異テスト: 縮小を止めて（body に scroll を付けて）125% で開くと、スクロールとはみ出しを検査が見つける。

    2026-10-29 まで、ジョブ補正のページはこの状態で、html だけを見る検査を素通りしていた。
    """
    ctx, page, _ = open_page(browser, "ja/jobs/index.html", 1536, 801, 1.25)
    try:
        page.evaluate("document.body.classList.add('scroll')")
        r = page.evaluate(MEASURE)
        assert any(r["scroll"]) and r["offscreen"]
    finally:
        ctx.close()


def test_font_checker_detects_small_text(browser) -> None:
    """変異テスト: 文字を下限より小さくすると、検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/secure/index.html", 1920, 945, 1.0)
    try:
        page.evaluate("document.querySelector('.card h2 .ttl').style.fontSize = '12px'")
        assert page.evaluate(MEASURE)["small"]
    finally:
        ctx.close()


# ---------------------------------------------------------------- compact（狭い画面・スマホ）


def assert_compact(page, errors: list[str]) -> None:
    """compact の不変条件。本体は1列（横向きの広い画面は2列、ランクのタイルは常に3列）・横スクロールなし・文字16 CSS px以上・タップ44px以上・重なりなし。"""
    r = page.evaluate(MEASURE_COMPACT)
    assert not r["scaled"], "compact なのに縮小されている"
    assert r["scrollX"] is False, "横スクロールが出る"
    assert r["spillX"] == [], f"横にはみ出す欄がある: {r['spillX']}"
    assert r["outside"] == [], f"文字が欄の外にはみ出す: {r['outside']}"
    assert r["small"] == [], f"文字が小さい（{COMPACT_MIN_PX} CSS px 未満）: {r['small']}"
    assert r["taps"] == [], f"タップ領域が小さい（44px 未満）: {r['taps']}"
    landscape2 = not r["mainOne"] and r["w"] >= build.COMPACT_LANDSCAPE_MIN_W and r["w"] > r["h"]
    assert r["cols"] == (2 if landscape2 else 1), f"本体の列数が違う（{r['w']}×{r['h']}）: {r['cols']}"
    if landscape2:
        assert r["sideBySide"], f"横向きの2列が左右に並んでいない（{r['w']}×{r['h']}）"
    assert all(c == 3 for c in r["ranksCols"]), f"ランクのタイルが3列でない: {r['ranksCols']}"
    assert all(b["sw"] <= b["cw"] + 1 and not b["overlap"] for b in r["bands"]), f"帯の横はみ出し・目盛りの重なり: {r['bands']}"
    assert r["cut"] == [], f"文字が切れている: {r['cut']}"
    assert r["clipped"] == [], f"文字が縦に見切れている: {r['clipped']}"
    assert r["overlaps"] == [], f"タイル・グラフの要素が重なっている: {r['overlaps']}"
    assert r["textOverlaps"] == [], f"文字どうしが重なっている: {r['textOverlaps']}"
    assert errors == []


@pytest.mark.parametrize("rel", COMPACT_PAGES)
def test_compact_portrait(browser, rel: str) -> None:
    """スマホ縦（390×844・dpr3）で、全言語の全ルール・トップ・ジョブ・出典が組み替わって読める。"""
    ctx, page, errors = open_page(browser, rel, *COMPACT_VIEWPORTS[0])
    try:
        assert_compact(page, errors)
    finally:
        ctx.close()


@pytest.mark.parametrize("rel", COMPACT_REPRESENTATIVE)
@pytest.mark.parametrize(("w", "h", "dpr"), COMPACT_VIEWPORTS[1:])
def test_compact_other_viewports(browser, rel: str, w: int, h: int, dpr: float) -> None:
    """スマホ横・タブレット・境界直下でも、横スクロールなしで読める。"""
    ctx, page, errors = open_page(browser, rel, w, h, dpr)
    try:
        assert_compact(page, errors)
    finally:
        ctx.close()


@pytest.mark.parametrize("w", [build.COMPACT_LANDSCAPE_MIN_W - 1, build.COMPACT_LANDSCAPE_MIN_W])
def test_compact_landscape_two_column_threshold(browser, w: int) -> None:
    """横向きの2列は幅の下限で切り替わる（下は1列、ちょうどで2列）。"""
    ctx, page, errors = open_page(browser, "ja/secure/index.html", w, 400, 1.0)
    try:
        assert_compact(page, errors)
    finally:
        ctx.close()


def test_compact_landscape_uses_pc_arrangement(browser) -> None:
    """スマホ横（844×390・dpr3）は PC と同じ並び。2列・タブ/メタはヘッダ・補足は折り畳まずルールの欄・共通欄は DOM の順。"""
    ctx, page, errors = open_page(browser, "ja/seize/index.html", 844, 390, 3.0)
    try:
        s = page.evaluate("""() => {
            const panel = document.querySelector('.panel:not([hidden])');
            const q = s => panel.querySelector(s);
            const rule = q('.col.rule'), common = q('.col.common');
            const nav = q('.nav'), meta = q('.meta'), navbox = q('.hdr .navbox');
            const ref = q('.card.ref'), refH2 = ref.querySelector('h2');
            const cards = [...common.children].filter(c => c.classList.contains('card'));
            const kind = c => c.classList.contains('bhcard') ? 'bh' : c.classList.contains('myjobs') ? 'jobs' : 'lb';
            const tops = cards.map(c => c.getBoundingClientRect().top);
            return {
              sideBySide: common.getBoundingClientRect().left >= rule.getBoundingClientRect().right - 1,
              navInHeader: nav.parentElement === navbox, metaInHeader: meta.parentElement === navbox,
              refInRule: ref.parentElement === rule, refOpen: !ref.classList.contains('closed'),
              refRole: refH2.getAttribute('role'),
              arrow: getComputedStyle(refH2, '::after').content,
              order: cards.map(kind), domOrder: tops.every((t, i) => i === 0 || t >= tops[i - 1] - 1),
            };
        }""")
        assert s["sideBySide"] and s["domOrder"], s
        assert s["navInHeader"] and s["metaInHeader"], s
        assert s["refInRule"] and s["refOpen"] and s["refRole"] is None, s
        assert "▾" not in s["arrow"] and "▸" not in s["arrow"], s
        assert s["order"] == ["lb", "bh", "jobs"], s
        assert_compact(page, errors)
    finally:
        ctx.close()


def test_compact_rotation_switches_arrangement(browser) -> None:
    """縦→横→縦で、タブ・補足の位置がスマホ縦の並びと PC と同じ並びに切り替わる。"""
    ctx, page, errors = open_page(browser, "ja/seize/index.html", 390, 844, 3.0)
    try:
        state = """() => {
            const panel = document.querySelector('.panel:not([hidden])');
            const rule = panel.querySelector('.col.rule'), common = panel.querySelector('.col.common');
            const ref = panel.querySelector('.card.ref'), nav = panel.querySelector('.nav');
            return {refInRule: ref.parentElement === rule, refAfterCommon: ref.previousElementSibling === common,
                    closed: ref.classList.contains('closed'),
                    navInHeader: nav.parentElement === panel.querySelector('.hdr .navbox'),
                    navInPanel: nav.parentElement === panel};
        }"""
        s = page.evaluate(state)
        assert s["refAfterCommon"] and s["closed"], s
        assert s["navInPanel"], s
        page.set_viewport_size({"width": 844, "height": 390})
        page.wait_for_timeout(250)
        s = page.evaluate(state)
        assert s["refInRule"] and not s["closed"], s
        assert s["navInHeader"], s
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(250)
        s = page.evaluate(state)
        assert s["refAfterCommon"] and s["closed"], s
        assert s["navInPanel"], s
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize(
    ("w", "h", "compact"),
    [
        (1280, 900, False),  # 幅の境界（ちょうど wide）
        (1279, 900, True),
        (1920, 608, False),  # 高さの境界（ちょうど wide）
        (1920, 607, True),
        (1536, 801, False),  # 既存の検査対象は wide のまま
        (1024, 768, True),
    ],
)
def test_mode_boundary(browser, w: int, h: int, compact: bool) -> None:
    """幅と高さの両方で wide / compact が切り替わる（比率だけでは決めない）。"""
    ctx, page, errors = open_page(browser, "ja/secure/index.html", w, h, 1.0)
    try:
        scaled = page.evaluate("() => { const t = getComputedStyle(document.getElementById('stage')).transform; return !!t && t !== 'none'; }")
        assert scaled == (not compact), f"{w}×{h} のモードが違う"
        if compact:
            assert not page.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1")
        assert errors == []
    finally:
        ctx.close()


def test_compact_tabs_switch(browser) -> None:
    """compact でもタブでルールを切り替えられる。"""
    ctx, page, errors = open_page(browser, "ja/index.html", *COMPACT_VIEWPORTS[0])
    try:
        before = page.evaluate("[...document.querySelectorAll('.panel')].find(p => !p.hidden).dataset.rule")
        target = "seize" if before != "seize" else "secure"
        page.click(f".panel:not([hidden]) .nav a[data-go='{target}']")
        page.wait_for_timeout(100)
        after = page.evaluate("[...document.querySelectorAll('.panel')].find(p => !p.hidden).dataset.rule")
        assert after == target
        assert errors == []
    finally:
        ctx.close()


def test_compact_job_picker(browser) -> None:
    """compact でもジョブを選べる（行のタップ領域は44px以上）。"""
    ctx, page, errors = open_page(browser, "ja/secure/index.html", *COMPACT_VIEWPORTS[0])
    try:
        page.click(".panel:not([hidden]) .pick[data-pick='NIN']")
        r = page.evaluate("""() => {
            const tr = document.querySelector('.panel:not([hidden]) tr[data-job="NIN"]');
            return {shown: !!tr && !tr.hidden, h: tr ? tr.getBoundingClientRect().height : 0};
        }""")
        assert r["shown"] and r["h"] >= 44, r
        assert errors == []
    finally:
        ctx.close()


REF_STATE = """() => {
  const main = document.querySelector('.panel:not([hidden]) .main');
  const ref = main.querySelector('.card.ref');
  if (!ref) return null;
  const h2 = ref.querySelector('h2');
  const body = ref.querySelector('.rules');
  const common = main.querySelector('.col.common');
  return {
    last: main.lastElementChild === ref,
    inRule: !!ref.closest('.col.rule'),
    afterCommon: ref.previousElementSibling === common,
    ruleLast: !!ref.closest('.col.rule') && ref.closest('.col.rule').lastElementChild === ref,
    closed: ref.classList.contains('closed'),
    bodyHidden: !body || getComputedStyle(body).display === 'none' || body.getBoundingClientRect().height === 0,
    expanded: h2.getAttribute('aria-expanded'),
    role: h2.getAttribute('role'),
  };
}"""


@pytest.mark.parametrize("rel", ["ja/seize/index.html", "ja/naadam/index.html"])
def test_compact_reference_is_last_and_collapsed(browser, rel: str) -> None:
    """補足の「〜のしかた」は共通の欄の後ろに移り、最初は閉じている。押すと開く。"""
    ctx, page, errors = open_page(browser, rel, *COMPACT_VIEWPORTS[0])
    try:
        s = page.evaluate(REF_STATE)
        assert s is not None
        assert s["last"] and s["afterCommon"] and not s["inRule"], s
        assert s["closed"] and s["bodyHidden"], s
        assert s["expanded"] == "false" and s["role"] == "button", s
        page.click(".panel:not([hidden]) .card.ref h2")
        s2 = page.evaluate(REF_STATE)
        assert not s2["closed"] and not s2["bodyHidden"], s2
        assert s2["expanded"] == "true", s2
        assert errors == []
    finally:
        ctx.close()


def test_compact_common_order(browser) -> None:
    """共通の欄は、リミットゲージ → ジョブ補正 → 戦意高揚の順に見える。"""
    ctx, page, errors = open_page(browser, "ja/secure/index.html", *COMPACT_VIEWPORTS[0])
    try:
        tops = page.evaluate("""() => {
            const c = document.querySelector('.panel:not([hidden]) .col.common');
            const cards = [...c.querySelectorAll(':scope > .card')];
            const find = cls => cards.find(e => e.classList.contains(cls));
            return {lb: cards[0].getBoundingClientRect().top,
                    jobs: find('myjobs').getBoundingClientRect().top,
                    bh: find('bhcard').getBoundingClientRect().top};
        }""")
        assert tops["lb"] < tops["jobs"] < tops["bh"], tops
        assert errors == []
    finally:
        ctx.close()


def test_compact_goal_and_ko_same_row(browser) -> None:
    """撃破・被撃破は、勝利条件（情報値など）の表示の横に並ぶ。"""
    ctx, page, errors = open_page(browser, "ja/seize/index.html", *COMPACT_VIEWPORTS[0])
    try:
        s = page.evaluate("""() => {
            const q = s => document.querySelector('.panel:not([hidden]) ' + s);
            const g = q('.goal').getBoundingClientRect();
            const k = q('.ko').getBoundingClientRect();
            return {sameRow: k.top < g.bottom - 1 && k.bottom > g.top + 1,
                    rightOfGoal: k.left >= g.right - 1};
        }""")
        assert s["sameRow"] and s["rightOfGoal"], s
        assert errors == []
    finally:
        ctx.close()


def test_compact_nav_moves_below_content(browser) -> None:
    """タブと「ジョブ補正・出典・データ」の行は本文の下（フッタの前）に移る。切替は動く。"""
    ctx, page, errors = open_page(browser, "ja/index.html", *COMPACT_VIEWPORTS[0])
    try:
        s = page.evaluate("""() => {
            const panel = document.querySelector('.panel:not([hidden])');
            const nav = panel.querySelector('.nav');
            const meta = panel.querySelector('.meta');
            const ftr = panel.querySelector('.ftr');
            const navbox = panel.querySelector('.hdr .navbox');
            const main = panel.querySelector('.main');
            return {navInPanel: nav.parentElement === panel,
                    metaInPanel: meta.parentElement === panel,
                    navBeforeMeta: nav.nextElementSibling === meta,
                    metaBeforeFooter: meta.nextElementSibling === ftr,
                    navboxEmpty: navbox.children.length === 0 && getComputedStyle(navbox).display === 'none',
                    belowMain: nav.getBoundingClientRect().top >= main.getBoundingClientRect().bottom};
        }""")
        assert all(s.values()), s
        before = page.evaluate("[...document.querySelectorAll('.panel')].find(p => !p.hidden).dataset.rule")
        target = "seize" if before != "seize" else "secure"
        page.click(f".panel:not([hidden]) .nav a[data-go='{target}']")
        page.wait_for_timeout(100)
        assert page.evaluate("[...document.querySelectorAll('.panel')].find(p => !p.hidden).dataset.rule") == target
        assert errors == []
    finally:
        ctx.close()


def test_wide_nav_stays_in_header(browser) -> None:
    """wide ではタブとメタの行は従来どおりヘッダ（nav → meta の順）にある。"""
    ctx, page, errors = open_page(browser, "ja/seize/index.html", 1920, 945, 1.0)
    try:
        s = page.evaluate("""() => {
            const nav = document.querySelector('.panel:not([hidden]) .nav');
            const navbox = nav.parentElement;
            const meta = navbox.querySelector('.meta');
            return {inNavbox: nav.parentElement === navbox && meta.parentElement === navbox,
                    navBeforeMeta: nav.nextElementSibling === meta};
        }""")
        assert s["inNavbox"] and s["navBeforeMeta"], s
        assert errors == []
    finally:
        ctx.close()


def test_wide_reference_unchanged(browser) -> None:
    """wide では補足カードはルールの欄の末尾にあり、閉じていない（従来どおり）。"""
    ctx, page, errors = open_page(browser, "ja/seize/index.html", 1920, 945, 1.0)
    try:
        s = page.evaluate(REF_STATE)
        assert s["inRule"] and s["ruleLast"], s
        assert not s["closed"] and not s["bodyHidden"], s
        assert s["expanded"] is None and s["role"] is None, s
        assert errors == []
    finally:
        ctx.close()


def test_compact_ref_checker_detects_wrong_placement(browser) -> None:
    """変異テスト: 補足カードをルールの欄へ戻すと、位置の検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/seize/index.html", *COMPACT_VIEWPORTS[0])
    try:
        assert page.evaluate(REF_STATE)["last"]
        page.evaluate("""() => {
            const main = document.querySelector('.panel:not([hidden]) .main');
            main.querySelector('.col.rule').appendChild(main.querySelector('.card.ref'));
        }""")
        s = page.evaluate(REF_STATE)
        assert not s["last"] and s["inRule"]
    finally:
        ctx.close()


def test_compact_entry_page(browser) -> None:
    """スクリプトが動かない入口ページも、スマホ幅で折り返して横スクロールしない。"""
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3.0, java_script_enabled=False)
    page = ctx.new_page()
    try:
        page.goto((FRONT / "index.html").resolve().as_uri())
        r = page.evaluate("""() => {
            const links = [...document.querySelectorAll('.entry-langs a')];
            return {x: document.documentElement.scrollWidth > innerWidth + 1, n: links.length,
                    rows: new Set(links.map(a => Math.round(a.getBoundingClientRect().top))).size};
        }""")
        assert not r["x"], "入口ページに横スクロールが出る"
        assert r["n"] == 7 and r["rows"] >= 2, r  # 7言語が複数行に折り返す
    finally:
        ctx.close()


def test_compact_checker_detects_horizontal_overflow(browser) -> None:
    """変異テスト: 幅の広い要素を入れると、横スクロールの検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/secure/index.html", *COMPACT_VIEWPORTS[0])
    try:
        assert not page.evaluate(MEASURE_COMPACT)["scrollX"]
        page.evaluate("""() => {
            const d = document.createElement('div');
            d.style.cssText = 'width:2000px;height:1px';
            document.querySelector('.panel:not([hidden])').appendChild(d);
        }""")
        r = page.evaluate(MEASURE_COMPACT)
        assert r["scrollX"] or r["spillX"]
    finally:
        ctx.close()


def test_compact_checker_detects_small_text(browser) -> None:
    """変異テスト: 文字を16 CSS px より小さくすると、検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/secure/index.html", *COMPACT_VIEWPORTS[0])
    try:
        page.evaluate("document.querySelector('.card h2 .ttl').style.fontSize = '10px'")
        assert page.evaluate(MEASURE_COMPACT)["small"]
    finally:
        ctx.close()


def test_compact_checker_detects_small_tap_target(browser) -> None:
    """変異テスト: タップ領域を小さくすると、検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/secure/index.html", *COMPACT_VIEWPORTS[0])
    try:
        page.evaluate("document.querySelectorAll('.nav a').forEach(a => { a.style.minHeight = '20px'; a.style.padding = '0'; })")
        assert page.evaluate(MEASURE_COMPACT)["taps"]
    finally:
        ctx.close()


def test_compact_checker_detects_scaled_canvas(browser) -> None:
    """変異テスト: compact で縮小を戻すと、検査が見つける。"""
    ctx, page, _ = open_page(browser, "ja/secure/index.html", *COMPACT_VIEWPORTS[0])
    try:
        page.evaluate("document.getElementById('stage').style.setProperty('transform', 'scale(.2)', 'important')")
        assert page.evaluate(MEASURE_COMPACT)["scaled"]
    finally:
        ctx.close()


def jst_ms(y: int, mo: int, d: int, hh: int = 12, mm: int = 0, ss: int = 0) -> int:
    return int(datetime(y, mo, d, hh, mm, ss, tzinfo=JST).timestamp() * 1000)


@pytest.mark.parametrize(
    ("lang", "when", "rule"),
    [
        # 日本版: ユーザーがゲーム内で確かめた日（frontline/data/ingame-checks.md の IG-ROT-TODAY）
        ("ja", jst_ms(2026, 10, 27), "naadam"),
        ("ja", jst_ms(2026, 10, 28), "triumph"),
        # 切り替わりは 0:00 JST
        ("ja", jst_ms(2026, 10, 27, 23, 59, 59), "naadam"),
        ("ja", jst_ms(2026, 10, 28, 0, 0, 0), "triumph"),
        # 韓国版: 韓国版プレイヤーの申告（IG-ROT-KO。韓国も UTC+9 なので日付の境目は同じ）
        ("ko", jst_ms(2026, 12, 7), "triumph"),
        ("ko", jst_ms(2026, 12, 8), "seize"),
        ("ko", jst_ms(2026, 12, 9), "secure"),
        ("ko", jst_ms(2026, 12, 10), "naadam"),
    ],
)
def test_today_rule(browser, lang: str, when: int, rule: str) -> None:
    ctx, page, errors = open_page(browser, f"{lang}/index.html", 1920, 945, 1.0, now_ms=when)
    try:
        visible = page.evaluate("[...document.querySelectorAll('.panel[data-rule]')].filter(p => !p.hidden).map(p => p.dataset.rule)")
        badge = page.evaluate("[...document.querySelectorAll('[data-today-badge]')].filter(b => !b.hidden).map(b => b.dataset.todayBadge)")
        assert visible == [rule]
        assert set(badge) == {rule}
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("lang", ["en", "de", "fr", "ko"])
def test_today_badge_for_confirmed_languages(browser, lang: str) -> None:
    """ローテーションを確認済みの言語では、これまで通り「今日」の印と自動選択を出す。"""
    ctx, page, errors = open_page(browser, f"{lang}/index.html", 1920, 945, 1.0, now_ms=jst_ms(2026, 10, 28))
    try:
        visible = page.evaluate("[...document.querySelectorAll('.panel[data-rule]')].filter(p => !p.hidden).map(p => p.dataset.rule)")
        badge = page.evaluate("[...document.querySelectorAll('[data-today-badge]')].filter(b => !b.hidden).map(b => b.dataset.todayBadge)")
        assert visible == ["triumph"]
        assert badge == ["triumph"]
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("lang", ["zh-hans", "zh-hant"])
def test_no_today_badge_for_unconfirmed_languages(browser, lang: str) -> None:
    """ローテーションが未確認の言語では「今日」の印を出さず、自動選択もせず先頭のルールを出す。"""
    ctx, page, errors = open_page(browser, f"{lang}/index.html", 1920, 945, 1.0, now_ms=jst_ms(2026, 10, 28))
    try:
        visible = page.evaluate("[...document.querySelectorAll('.panel[data-rule]')].filter(p => !p.hidden).map(p => p.dataset.rule)")
        badge = page.evaluate("[...document.querySelectorAll('[data-today-badge]')].filter(b => !b.hidden).map(b => b.dataset.todayBadge)")
        dot = page.evaluate("[...document.querySelectorAll('.nav .dot')].length")
        assert visible == [build.rules_for(lang)[0]]
        assert badge == []
        assert dot == 0
        assert errors == []
    finally:
        ctx.close()


def test_zh_hant_hides_unimplemented_triumph(browser) -> None:
    """台湾版にまだ無い演習戦は、パネルもタブも出さない（7.5 未実装）。"""
    ctx, page, errors = open_page(browser, "zh-hant/index.html", 1920, 945, 1.0)
    try:
        assert page.evaluate("[...document.querySelectorAll('.panel[data-rule]')].map(p => p.dataset.rule)") == ["secure", "seize", "shatter", "naadam"]
        assert page.evaluate("[...document.querySelectorAll('.panel:not([hidden]) .nav a')].map(a => a.dataset.go)") == ["secure", "seize", "shatter", "naadam"]
        assert page.evaluate("[...document.querySelectorAll('a[href$=\"triumph/\"]')].length") == 0
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("lang", ["ja", "ko"])
def test_anchor_day_is_secure(browser, data, lang: str) -> None:
    """台帳の起点の日（言語ごとの COM-ROT-ANCHOR*）は、項目名に書かれたルールになる。"""
    _, anchor, anchor_rule = build.rotation(data, lang)
    ctx, page, _ = open_page(browser, f"{lang}/index.html", 1920, 945, 1.0, now_ms=jst_ms(*anchor))
    try:
        visible = page.evaluate("[...document.querySelectorAll('.panel[data-rule]')].filter(p => !p.hidden).map(p => p.dataset.rule)")
        assert visible == [anchor_rule]
    finally:
        ctx.close()


def test_tabs_switch_panels(browser) -> None:
    ctx, page, errors = open_page(browser, "ja/index.html", 1920, 945, 1.0, now_ms=jst_ms(2026, 10, 28))
    try:
        page.click(".panel:not([hidden]) .nav a[data-go='seize']")
        visible = page.evaluate("[...document.querySelectorAll('.panel[data-rule]')].filter(p => !p.hidden).map(p => p.dataset.rule)")
        assert visible == ["seize"]
        assert page.url.endswith("index.html")  # 移動せずに切り替わる
        assert errors == []
    finally:
        ctx.close()


# ジョブ補正の欄（2026-10-29 ユーザーの指示で、選ぶ欄と表をいつも両方出す。押したらすぐ下の表に出る）
SHOWN_JOBS = "[...document.querySelectorAll('.myjobs tr[data-job]')].filter(r => !r.hidden).map(r => r.dataset.job)"
EMPTY_SHOWN = "!document.querySelector('.myjobs tr.empty').hidden"
PICKER_SHOWN = "document.querySelector('.myjobs .picker').getBoundingClientRect().height > 0"


def test_job_picker_keeps_three(browser) -> None:
    # 新しいコンテキストは記憶が空（初期化スクリプトで空にすると、再読み込みのたびに消えてしまう）
    ctx, page, errors = open_page(browser, "ja/secure/index.html", 1920, 945, 1.0)
    try:
        assert page.evaluate(PICKER_SHOWN) and page.evaluate(EMPTY_SHOWN)
        assert page.evaluate(SHOWN_JOBS) == []
        page.click(".myjobs [data-pick='PLD']")
        assert page.evaluate(SHOWN_JOBS) == ["PLD"]  # 押したらすぐ出る（ボタンを押し直さない）
        assert not page.evaluate(EMPTY_SHOWN)
        for code in ["WHM", "NIN", "BRD"]:
            page.click(f".myjobs [data-pick='{code}']")
        stored = json.loads(page.evaluate("localStorage.getItem('fl-myjobs')"))
        assert stored == ["WHM", "NIN", "BRD"]  # 4つ目を選ぶと、最初の1つが外れる
        assert page.evaluate(SHOWN_JOBS) == stored  # 選んだ順
        page.click(".myjobs [data-pick='NIN']")  # もう一度押すと外れる
        assert page.evaluate(SHOWN_JOBS) == ["WHM", "BRD"]
        page.reload()
        page.wait_for_timeout(200)
        assert page.evaluate(SHOWN_JOBS) == ["WHM", "BRD"]
        assert page.evaluate(PICKER_SHOWN) and not page.evaluate(EMPTY_SHOWN)
        assert errors == []
    finally:
        ctx.close()


def test_job_picker_without_storage(browser) -> None:
    """ブラウザに記憶できない（Cookie をすべてブロックした状態など）ときも、そのページの中では選べる。"""
    ctx = browser.new_context(viewport={"width": 1920, "height": 945})
    ctx.add_init_script(
        "Object.defineProperty(window, 'localStorage', {get: function () { throw new DOMException('blocked', 'SecurityError'); }});"
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto((FRONT / "ja/secure/index.html").resolve().as_uri())
        page.wait_for_timeout(200)
        for code in ["NIN", "WHM"]:
            page.click(f".myjobs [data-pick='{code}']")
        assert page.evaluate(SHOWN_JOBS) == ["NIN", "WHM"]
        assert errors == []
    finally:
        ctx.close()


def test_broken_storage_shows_guide(browser) -> None:
    """記憶が壊れている（知らないジョブの記号だけ）ときは、案内の行を出す（見出しだけの表にしない）。"""
    ctx, page, errors = open_page(browser, "ja/secure/index.html", 1920, 945, 1.0, jobs=["XXX", "1"])
    try:
        assert page.evaluate(SHOWN_JOBS) == []
        assert page.evaluate(PICKER_SHOWN) and page.evaluate(EMPTY_SHOWN)
        assert errors == []
    finally:
        ctx.close()


def test_relative_links_exist() -> None:
    missing = []
    for path in FRONT.rglob("index.html"):
        parts = path.relative_to(FRONT).parts
        if "data" in parts or "reports" in parts or any(p.startswith(".") for p in parts):
            continue  # 台帳・非公開レポート・隠しディレクトリ（生成物ではない）は見ない
        html_text = re.sub(r"<script\b.*?</script>", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
        # ?v= などを外して比べる。絶対 URL（https: など）は対象外
        for ref in re.findall(r'(?<![\w-])(?:href|src)="(?!\w+:)([^"#:?]+)', html_text):
            target = (path.parent / ref).resolve()
            if ref.endswith("/"):
                target = target / "index.html"
            if not target.exists():
                missing.append(f"{path.relative_to(FRONT).as_posix()}: {ref}")
    assert missing == []



# ---------------------------------------------------------------- 言語の切り替え


@pytest.mark.parametrize(
    ("langs", "stored", "want"),
    [
        (["de-DE", "en-US"], None, "de/index.html"),  # ブラウザの言語
        (["fr-CA"], None, "fr/index.html"),
        (["es-ES", "it"], None, "en/index.html"),  # 対応していない言語は英語
        (["ja-JP"], None, "ja/index.html"),  # 日本語
        (["ko-KR"], None, "ko/index.html"),  # 韓国語
        (["zh-CN"], None, "zh-hans/index.html"),  # 中国語（簡体字）
        (["zh-Hans-CN", "en"], None, "zh-hans/index.html"),
        (["zh-TW"], None, "zh-hant/index.html"),  # 中国語（繁体字）
        (["zh-HK"], None, "zh-hant/index.html"),
        (["zh-Hant"], None, "zh-hant/index.html"),
        (["en-US"], "ja", "ja/index.html"),  # 選んだ言語（記憶）が優先
        (["ja-JP"], "fr", "fr/index.html"),
        (["ja-JP"], "zh-hant", "zh-hant/index.html"),
    ],
)
def test_top_follows_browser_language(browser, langs, stored, want) -> None:
    ctx = browser.new_context(viewport={"width": 1920, "height": 945})
    ctx.add_init_script(f"Object.defineProperty(navigator, 'languages', {{get: function () {{ return {json.dumps(langs)}; }}}});")
    if stored:
        ctx.add_init_script(f"localStorage.setItem('fl-lang', {json.dumps(stored)});")
    page = ctx.new_page()
    try:
        page.goto((FRONT / "index.html").resolve().as_uri())
        page.wait_for_timeout(300)
        # ファイルで開くと、言語の版のフォルダ（de/ など）の URL になる（サーバーでは de/index.html が返る）
        assert page.url.endswith(want) or page.url.endswith(want.removesuffix("index.html")), page.url
        page.goto(page.url.rstrip("/") + "/index.html" if page.url.endswith("/") else page.url)
        assert page.evaluate("document.documentElement.lang") == want.split("/")[0]
    finally:
        ctx.close()


def test_language_switch_remembers_choice(browser) -> None:
    """切り替えで選んだ言語を記憶し、日本語のトップを開き直しても、その言語の版に移る。同じページの別の言語に移る。"""
    ctx, page, errors = open_page(browser, "ja/secure/index.html", 1920, 945, 1.0)
    try:
        page.click(".panel .langs a[data-lang='de']")
        page.wait_for_timeout(300)
        assert page.url.endswith("/de/secure/"), page.url
        assert page.evaluate("localStorage.getItem('fl-lang')") == "de"
        page.goto((FRONT / "index.html").resolve().as_uri())
        page.wait_for_timeout(300)
        assert page.url.endswith("de/index.html") or page.url.endswith("/de/"), page.url
        assert errors == []
    finally:
        ctx.close()


def test_moved_page_goes_to_ja(browser) -> None:
    """前の日本語のページの場所（公開済みの URL）は、ja/ の同じページへ移る。"""
    ctx, page, _ = open_page(browser, "secure/index.html", 1920, 945, 1.0)
    try:
        assert page.url.rstrip("/").endswith("ja/secure") or page.url.endswith("ja/secure/index.html"), page.url
    finally:
        ctx.close()


def test_flags_in_language_switch(browser) -> None:
    """言語の切り替えに国旗が出る（すべての言語のぶん描かれている）。"""
    ctx, page, _ = open_page(browser, "ja/secure/index.html", 1920, 945, 1.0)
    try:
        sizes = page.evaluate("[...document.querySelectorAll('.panel:not([hidden]) .langs .flag')].map(f => f.getBoundingClientRect().width)")
        assert len(sizes) == 7 and all(w > 10 for w in sizes)
    finally:
        ctx.close()


def test_flags_stay_small_without_css(browser) -> None:
    """スタイルシートが古い（読めない）ままでも国旗は小さい（2026-10-29、公開直後に古い CSS のキャッシュで国旗が巨大になった）。"""
    ctx, page, _ = open_page(browser, "ja/seize/index.html", 1920, 945, 1.0)
    try:
        page.evaluate("document.querySelectorAll('link[rel=stylesheet]').forEach(l => l.remove())")
        widths = page.evaluate("[...document.querySelectorAll('.langs .flag')].map(f => f.getBoundingClientRect().width)")
        assert widths and max(widths) <= 31, widths
    finally:
        ctx.close()


def test_stylesheet_url_changes_with_css(site) -> None:
    """CSS の URL には中身のハッシュが付く（CSS を変えると URL が変わり、ブラウザのキャッシュを使わない）。"""
    import build

    for path, text in site.items():
        if "site.css" in text:  # 前の日本語の URL の案内ページは CSS を読まない
            assert f"site.css?v={build.css_version()}" in text, path


# ---------------------------------------------------------------- 与ダメージシミュレータ


def test_sim_js_matches_python_reference(browser, data) -> None:
    """ブラウザ内 JS 計算の結果が Python の基準計算（sim.calc_combo）と完全一致する。"""
    import sim

    i18n.set_lang("ja")
    spec = sim.load_sim_spec(data, "ja")
    cases = [
        sim.default_state(spec),
        sim.SimUrlState(
            att=sim.AttackerState(job="MNK", battle_high=3, sheer_will=True),
            dfn=sim.DefenderState(job="PLD", battle_high=1, guard="active", snow_blessing=True),
            steps=[sim.ComboStep("MNK-A09", "base"), sim.ComboStep("MNK-A01", "base"), sim.ComboStep("MNK-A01", "base"), sim.ComboStep("ROLE-SMITE", "max")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="PLD", battle_high=0),
            dfn=sim.DefenderState(job="WHM", guard="active"),
            steps=[sim.ComboStep("PLD-A04", "base"), sim.ComboStep("ROLE-FULLSWING", "base"), sim.ComboStep("PLD-A01", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="SAM", battle_high=0),
            dfn=sim.DefenderState(job="WAR", max_hp_up=True, barriers=("BAR-WAR-A08",)),
            steps=[sim.ComboStep("SAM-LB01", "kuzushi")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="SAM", battle_high=0),
            dfn=sim.DefenderState(job="PLD", snow_blessing=True),
            steps=[sim.ComboStep("SAM-LB01", "kuzushi")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="NIN", battle_high=0),
            dfn=sim.DefenderState(job="WHM", snow_blessing=True),
            steps=[sim.ComboStep("NIN-LB01", "exec")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="MCH", battle_high=2, buffs=("ROLE-BRAVE-DMG",)),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("MCH-A11", "ana"), sim.ComboStep("MCH-LB01", "base"), sim.ComboStep("MCH-A05", "auto")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="MCH", battle_high=0),
            dfn=sim.DefenderState(job="PLD", guard="none"),
            steps=[sim.ComboStep("MCH-A05", "auto"), sim.ComboStep("MCH-A02", "single"), sim.ComboStep("MCH-A04", "main")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="GNB", battle_high=1),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("GNB-LB01", "h5"), sim.ComboStep("GNB-LB02", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="RPR", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("RPR-A07", "base"), sim.ComboStep("RPR-A16", "base"), sim.ComboStep("RPR-A14", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="DNC", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("DNC-A04", "h3"), sim.ComboStep("DNC-A13", "auto_c")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="NIN", battle_high=0, buffs=("EXTRA-NIN-A07",)),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("NIN-A09", "base"), sim.ComboStep("NIN-A03", "base"), sim.ComboStep("NIN-A03", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="RDM", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("RDM-A06", "base"), sim.ComboStep("RDM-A05", "base"), sim.ComboStep("RDM-A01", "base"), sim.ComboStep("RDM-LB01", "cross")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="DRG", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("DRG-A06", "base"), sim.ComboStep("DRG-A12", "max"), sim.ComboStep("DRG-A01", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="PLD", battle_high=5),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("PLD-A08", "full"), sim.ComboStep("PLD-A01", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="MNK", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("MNK-A09", "base"), sim.ComboStep("MNK-A13", "base"), sim.ComboStep("MNK-A12", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="RDM", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("RDM-A06", "base"), sim.ComboStep("RDM-A05", "base"), sim.ComboStep("RDM-A09", "base"), sim.ComboStep("RDM-A12", "base"), sim.ComboStep("RDM-LB01", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="SGE", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("SGE-A02", "base"), sim.ComboStep("SGE-A09", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="BLM", battle_high=0, buffs=("EXTRA-BLM-A17",)),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("ROLE-COMET", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="SAM", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("SAM-A05", "base"), sim.ComboStep("SAM-A04", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="DRG", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("DRG-A06", "base"), sim.ComboStep("DRG-A13", "max"), sim.ComboStep("DRG-LB02", "close")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="DNC", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("DNC-A04", "h3"), sim.ComboStep("DNC-A13", "auto")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="SGE", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("SGE-A02", "base"), sim.ComboStep("SGE-A09", "falloff")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="DRG", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("DRG-A06", "base"), sim.ComboStep("DRG-A13", "d5"), sim.ComboStep("DRG-A13", "d10")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="WAR", battle_high=0),
            dfn=sim.DefenderState(job="WHM", guard="active"),
            steps=[sim.ComboStep("WAR-LB01", "base"), sim.ComboStep("WAR-A04", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="SCH", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("SCH-A03", "base"), sim.ComboStep("SCH-A04", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="NIN", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("NIN-A17", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="VPR", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("VPR-LB01", "base"), sim.ComboStep("VPR-A13", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="MNK", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("MNK-A09", "base"), sim.ComboStep("MNK-A07", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="RDM", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("RDM-A06", "base"), sim.ComboStep("RDM-A11", "base")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="DRG", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("DRG-LB02", "close"), sim.ComboStep("DRG-A12", "auto")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="MNK", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("MNK-LB01", "base"), sim.ComboStep("ROLE-SMITE", "auto")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="RPR", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("RPR-A05", "s4")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="DRK", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("DRK-LB01", "hp50"), sim.ComboStep("DRK-A11", "hp25")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="PLD", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("PLD-A08", "p75")],
        ),
        sim.SimUrlState(
            att=sim.AttackerState(job="MNK", battle_high=0),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep("MNK-A13", "a50")],
        ),
    ]
    ctx = browser.new_context(viewport={"width": 1920, "height": 912})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        base_uri = (FRONT / "sim/ja/index.html").resolve().as_uri()
        for st in cases:
            want = sim.calc_combo(spec, st.steps, st.att, st.dfn)
            page.goto(base_uri + sim.encode_hash(st))
            page.wait_for_timeout(150)
            got = page.evaluate("""() => ({
                tot: document.getElementById('sim-cb-tot').textContent,
                rng: document.getElementById('sim-cb-rng').textContent,
                hp: document.getElementById('sim-def-hp').textContent,
                bar: document.getElementById('sim-def-bar').textContent,
                rem: document.getElementById('sim-cb-rem').textContent,
                verdictCls: document.getElementById('sim-cb-verdict').className,
                aoeNums: [...document.querySelectorAll('#sim-cb-aoe strong')].map(el => el.textContent),
                aoeLbls: [...document.querySelectorAll('#sim-cb-aoe .cb-aoe-lbl')].map(el => el.textContent),
                ratioTxt: document.getElementById('sim-cb-ratio').textContent,
                aoeTxt: document.getElementById('sim-cb-aoe').textContent,
            })""")
            assert got["tot"] == build.fmt(want.total_mid), st
            assert got["hp"] == build.fmt(want.max_hp), st
            assert got["bar"] == build.fmt(want.barrier_hp), st
            assert got["aoeNums"] == [build.fmt(av.total_mid) for av in want.aoe_variants], (st, got)
            assert got["aoeLbls"] == [av.label for av in want.aoe_variants if av.label], (st, got)
            assert all(av.total_mid <= want.total_mid for av in want.aoe_variants), (st, want)
            assert "(" not in got["ratioTxt"], (st, got["ratioTxt"])
            assert "%)" not in got["aoeTxt"], (st, got["aoeTxt"])
            if spec.calc.variance_pct > 0:
                assert got["rng"] == f"{build.fmt(want.total_min)}–{build.fmt(want.total_max)}", st
            assert want.verdict in got["verdictCls"], (st, got)
            rem_num = build.fmt(want.rem_mid if want.rem_mid >= 0 else -want.rem_mid)
            assert rem_num in got["rem"], (st, got)
        assert errors == []
    finally:
        ctx.close()


def test_sim_popovers_and_tabs_fit_stage(browser) -> None:
    """wide 1920×912 でポップオーバー・タブ・6段コンボのページ送りが1画面に収まり Esc で閉じる。"""
    ctx, page, errors = open_page(browser, "sim/ja/index.html", 1920, 912, 1.0)
    try:
        for mode in ("job-att", "mods-att", "mods-def", "breakdown"):
            page.click(f".panel.sim [data-open-pop='{mode}']")
            page.wait_for_timeout(80)
            chk = page.evaluate("""() => {
                const st = document.getElementById('stage').getBoundingClientRect();
                const pop = document.getElementById('sim-pop').getBoundingClientRect();
                const bg = document.getElementById('sim-pop-bg');
                return {hidden: bg.hidden, inside: pop.left >= st.left - 1 && pop.right <= st.right + 1 && pop.top >= st.top - 1 && pop.bottom <= st.bottom + 1};
            }""")
            assert not chk["hidden"] and chk["inside"], (mode, chk)
            page.keyboard.press("Escape")
            assert page.evaluate("document.getElementById('sim-pop-bg').hidden")
        # DRG: ブラッドバスはロールアクション欄、ブレイブは味方シナジー欄、全アイコン読込成功
        page.click(".panel.sim [data-open-pop='mods-att']")
        page.wait_for_timeout(80)
        drg_chk = page.evaluate("""() => {
            const grps = {};
            document.querySelectorAll('#sim-pop-body .sp-grp').forEach(g => {
                const h = g.querySelector('h4').textContent;
                grps[h] = [...g.querySelectorAll('.s-chip')].map(c => c.dataset.mod);
            });
            const imgs = [...document.querySelectorAll('#sim-pop-body .s-chip img.m-ico')];
            return {
                grps: grps,
                imgCount: imgs.length,
                allLoaded: imgs.every(i => i.complete && i.naturalWidth > 0),
            };
        }""")
        all_drg_mods = [x for xs in drg_chk["grps"].values() for x in xs]
        assert "att:buffs:BUFF-DRG-A06" not in all_drg_mods, drg_chk
        assert "att:buffs:ROLE-BLOODBATH" in drg_chk["grps"]["ロールアクション"], drg_chk
        assert "att:buffs:ROLE-BRAVE-DMG" in drg_chk["grps"]["味方シナジー"], drg_chk
        assert drg_chk["imgCount"] > 0 and drg_chk["allLoaded"], drg_chk
        page.keyboard.press("Escape")

        # 戦意高揚アイコン（攻撃側5 + 防御側5）の読込・alt・クリック選択と復帰
        bh_imgs = page.evaluate("""() => {
            const imgs = [...document.querySelectorAll('.panel.sim .s-chip.bh img.bh-ico')];
            return { n: imgs.length, ok: imgs.every(i => i.complete && i.naturalWidth > 0 && i.alt.length > 0) };
        }""")
        assert bh_imgs == {"n": 10, "ok": True}, bh_imgs
        tot_bh0 = page.locator("#sim-cb-tot").text_content()
        page.locator(".panel.sim [data-att-bh='5'] img.bh-ico").click()
        assert page.locator(".panel.sim [data-att-bh='5']").get_attribute("aria-pressed") == "true"
        assert page.locator("#sim-cb-tot").text_content() != tot_bh0
        page.locator(".panel.sim [data-att-bh='0']").click()
        assert page.locator("#sim-cb-tot").text_content() == tot_bh0

        # 自分・相手それぞれのクリアボタン（初期 disabled → 設定後 enabled → クリアでジョブ・コンボ維持のまま初期化）
        ca_btn = page.locator(".panel.sim [data-action='clear-att']")
        cd_btn = page.locator(".panel.sim [data-action='clear-def']")
        assert ca_btn.is_disabled() and cd_btn.is_disabled()
        att_job_before = page.locator("#sim-att-name").text_content()
        def_job_before = page.locator("#sim-def-name").text_content()
        steps_before = page.locator(".cb-step").count()
        page.locator(".panel.sim [data-att-bh='5']").click()
        page.locator(".panel.sim [data-toggle='sw']").click()
        page.click(".panel.sim [data-open-pop='mods-att']")
        page.click("#sim-pop-body [data-mod='att:buffs:ROLE-BLOODBATH']")
        page.keyboard.press("Escape")
        assert ca_btn.is_enabled()
        assert page.locator("#sim-cb-tot").text_content() != tot_bh0
        ca_btn.click()
        assert ca_btn.is_disabled()
        assert page.locator(".panel.sim [data-att-bh='0']").get_attribute("aria-pressed") == "true"
        assert page.locator(".panel.sim [data-toggle='sw']").get_attribute("aria-pressed") == "false"
        assert page.locator("#sim-att-cnt").text_content() == "0"
        assert page.locator("#sim-att-active").inner_html() == ""
        assert page.locator("#sim-att-name").text_content() == att_job_before
        assert page.locator(".cb-step").count() == steps_before
        assert page.locator("#sim-cb-tot").text_content() == tot_bh0

        page.locator(".panel.sim [data-def-bh='3']").click()
        page.locator(".panel.sim [data-toggle='guard']").click()
        page.locator(".panel.sim [data-toggle='snow']").click()
        page.click(".panel.sim [data-open-pop='mods-def']")
        page.locator("#sim-pop-body .s-chip").first.click()
        page.keyboard.press("Escape")
        assert cd_btn.is_enabled()
        cd_btn.click()
        assert cd_btn.is_disabled()
        assert page.locator(".panel.sim [data-def-bh='0']").get_attribute("aria-pressed") == "true"
        assert page.locator(".panel.sim [data-toggle='guard']").get_attribute("aria-pressed") == "false"
        assert page.locator(".panel.sim [data-toggle='snow']").get_attribute("aria-pressed") == "false"
        assert page.locator("#sim-def-cnt").text_content() == "0"
        assert page.locator("#sim-def-active").inner_html() == ""
        assert page.locator("#sim-def-name").text_content() == def_job_before
        assert page.locator(".cb-step").count() == steps_before

        # MCH へ変更: ブラッドバス非表示、ブレイブがロールアクション欄
        page.click(".panel.sim [data-open-pop='job-att']")
        page.click("#sim-pop-body [data-pick-job='att:MCH']")
        page.click(".panel.sim [data-open-pop='mods-att']")
        page.wait_for_timeout(80)
        mch_chk = page.evaluate("""() => {
            const grps = {};
            document.querySelectorAll('#sim-pop-body .sp-grp').forEach(g => {
                const h = g.querySelector('h4').textContent;
                grps[h] = [...g.querySelectorAll('.s-chip')].map(c => c.dataset.mod);
            });
            return grps;
        }""")
        all_mch_mods = [x for xs in mch_chk.values() for x in xs]
        assert "att:buffs:ROLE-BLOODBATH" not in all_mch_mods, mch_chk
        assert "att:buffs:ROLE-BRAVE-DMG" in mch_chk["ロールアクション"], mch_chk
        page.keyboard.press("Escape")

        # スキル一覧のアイコンもすべて読み込まれている
        sk_imgs = page.evaluate("""() => {
            const imgs = [...document.querySelectorAll('.panel.sim .sk-ico, .panel.sim .cb-ico')];
            return { n: imgs.length, ok: imgs.every(i => i.complete && i.naturalWidth > 0) };
        }""")
        assert sk_imgs["n"] > 0 and sk_imgs["ok"], sk_imgs

        # スキルタブ切替と 6 段以上のコンボページング
        page.click(".panel.sim .s-tab[data-tab='lr']")
        for _ in range(6):
            page.locator(".panel.sim .sk-add").first.click()
        pager_shown = page.evaluate("""() => {
            const p = document.getElementById('sim-cb-pager');
            return {hidden: p.hidden, display: getComputedStyle(p).display, count: p.children.length};
        }""")
        assert not pager_shown["hidden"] and pager_shown["display"] != "none" and pager_shown["count"] >= 2, pager_shown
        r = page.evaluate(MEASURE)
        assert r["scroll"] == [False, False], r
        assert r["spill"] == [], r
        page.click(".panel.sim [data-action='clear']")
        pager_cleared = page.evaluate("""() => {
            const p = document.getElementById('sim-cb-pager');
            return {hidden: p.hidden, display: getComputedStyle(p).display, count: p.children.length};
        }""")
        assert pager_cleared == {"hidden": True, "display": "none", "count": 0}, pager_cleared

        # 攻撃スキル付与の self dmgup はモーダル非表示、非攻撃スキル由来（SAM/NIN/BLM）は表示
        for jb, banned, required in (
            ("GNB", "att:buffs:BUFF-GNB-A08", None),
            ("PCT", "att:buffs:BUFF-PCT-A19", None),
            ("PLD", "att:buffs:BUFF-PLD-A08", None),
            ("SAM", None, "att:buffs:BUFF-SAM-A06"),
            ("NIN", None, "att:buffs:EXTRA-NIN-A07"),
            ("BLM", None, "att:buffs:EXTRA-BLM-A17"),
        ):
            page.click(".panel.sim [data-open-pop='job-att']")
            page.click(f"#sim-pop-body [data-pick-job='att:{jb}']")
            page.click(".panel.sim [data-open-pop='mods-att']")
            page.wait_for_timeout(40)
            jb_mods = page.evaluate("[...document.querySelectorAll('#sim-pop-body .s-chip')].map(c => c.dataset.mod)")
            if banned:
                assert banned not in jb_mods, (jb, jb_mods)
            if required:
                assert required in jb_mods, (jb, jb_mods)
            page.keyboard.press("Escape")

        # 旧 URL ハッシュにコンボ専用バフが混入していても att.buffs では無視する
        page.goto((FRONT / "sim/ja/index.html").resolve().as_uri() + "#a=DRG.0.BUFF-DRG-A06")
        page.wait_for_timeout(100)
        assert page.locator("#sim-att-cnt").text_content() == "0"

        # VPR: 大空喰らう蛇が mods-att に無く、LB・ロールタブが2ページ分割され1画面に収まる
        page.click(".panel.sim [data-open-pop='job-att']")
        page.click("#sim-pop-body [data-pick-job='att:VPR']")
        page.click(".panel.sim [data-open-pop='mods-att']")
        page.wait_for_timeout(80)
        vpr_mods = page.evaluate("[...document.querySelectorAll('#sim-pop-body .s-chip')].map(c => c.dataset.mod)")
        assert "att:buffs:BUFF-VPR-LB01" not in vpr_mods, vpr_mods
        page.keyboard.press("Escape")
        assert page.locator(".panel.sim .s-tab[data-tab='lr']").count() == 1
        assert page.locator(".panel.sim .s-tab[data-tab='lr1']").count() == 1
        page.click(".panel.sim .s-tab[data-tab='lr']")
        rv = page.evaluate(MEASURE)
        assert rv["scroll"] == [False, False] and rv["spill"] == [], rv

        # SMN: LB・ロールタブが2ページ分割され1画面に収まる
        page.click(".panel.sim [data-open-pop='job-att']")
        page.click("#sim-pop-body [data-pick-job='att:SMN']")
        assert page.locator(".panel.sim .s-tab[data-tab='lr1']").count() == 1
        page.click(".panel.sim .s-tab[data-tab='lr1']")
        rs = page.evaluate(MEASURE)
        assert rs["scroll"] == [False, False] and rs["spill"] == [], rs

        # MNK: 鳳凰の舞が mods-att に無く、鳳凰の舞 → 夢幻闘舞 で 強化消費 が付く
        page.click(".panel.sim [data-open-pop='job-att']")
        page.click("#sim-pop-body [data-pick-job='att:MNK']")
        page.click(".panel.sim [data-open-pop='mods-att']")
        page.wait_for_timeout(80)
        mnk_mods = page.evaluate("[...document.querySelectorAll('#sim-pop-body .s-chip')].map(c => c.dataset.mod)")
        assert "att:buffs:BUFF-MNK-A09" not in mnk_mods, mnk_mods
        page.keyboard.press("Escape")
        page.click(".panel.sim .s-tab[data-tab='n1']")
        page.locator(".sk-row[data-aid='MNK-A09'] .sk-add").click()
        page.click(".panel.sim .s-tab[data-tab='n0']")
        page.locator(".sk-row[data-aid='MNK-A07'] .sk-add").click()
        assert "強化消費" in page.locator(".cb-step").nth(1).text_content()

        # SAM: 必殺剣・地天がスキル一覧に無く、mods-att には残っている
        page.click(".panel.sim [data-open-pop='job-att']")
        page.click("#sim-pop-body [data-pick-job='att:SAM']")
        assert page.locator(".sk-row[data-aid='SAM-A06']").count() == 0
        page.click(".panel.sim [data-open-pop='mods-att']")
        page.wait_for_timeout(80)
        sam_mods = page.evaluate("[...document.querySelectorAll('#sim-pop-body .s-chip')].map(c => c.dataset.mod)")
        assert "att:buffs:BUFF-SAM-A06" in sam_mods, sam_mods
        page.keyboard.press("Escape")
        assert errors == []
    finally:
        ctx.close()


def test_sim_variable_damage_picker_interactions(browser) -> None:
    """コンボ欄・スキル一覧の条件選択（3択以上はポップオーバー＋ライブプレビュー、2択は1クリックトグル）を検証。"""
    ctx, page, errors = open_page(browser, "sim/ja/index.html", 1920, 912, 1.0)
    try:
        # 1. デフォルトコンボ2段目（天竜点睛 4段階）をクリック → ポップオーバーに4択＆プレビュー表示 → 5m 選択
        tot_before = page.locator("#sim-cb-tot").text_content()
        page.locator(".cb-step .cb-v[data-step-var='1']").click()
        page.wait_for_timeout(80)
        pop_opts = page.evaluate("""() => ({
            hidden: document.getElementById('sim-pop-bg').hidden,
            labels: [...document.querySelectorAll('#sim-pop-body .sp-var-lbl')].map(el => el.textContent),
            dmgs: [...document.querySelectorAll('#sim-pop-body .sp-var strong')].map(el => el.textContent),
        })""")
        assert not pop_opts["hidden"]
        assert pop_opts["labels"] == ["0m", "5m", "10m", "15m+"], pop_opts
        assert len(set(pop_opts["dmgs"])) == 4, pop_opts
        page.click("#sim-pop-body .sp-var[data-pick-var='step:1:d5']")
        page.wait_for_timeout(80)
        assert page.evaluate("document.getElementById('sim-pop-bg').hidden")
        assert page.locator(".cb-step .cb-v[data-step-var='1']").text_content() == "5m"
        assert page.locator("#sim-cb-tot").text_content() != tot_before
        assert "DRG-A13~d5" in page.url

        # 2. デフォルトコンボ3段目（スカイシャッター 2択）は1クリックで 至近 ↔ 通常 をトグル
        assert page.locator(".cb-step .cb-v[data-step-var='2']").text_content() == "至近"
        page.locator(".cb-step .cb-v[data-step-var='2']").click()
        assert page.evaluate("document.getElementById('sim-pop-bg').hidden")
        assert page.locator(".cb-step .cb-v[data-step-var='2']").text_content() == "通常"
        assert "DRG-LB02~base" in page.url

        # 3. スキル一覧の3択以上（ナーストレンド / 天竜点睛）の条件ボタン → ポップオーバー → 追加に反映
        page.click(".panel.sim .s-tab[data-tab='n1']")
        page.locator(".sk-row[data-aid='DRG-A13'] .s-var").click()
        page.wait_for_timeout(80)
        assert not page.evaluate("document.getElementById('sim-pop-bg').hidden")
        page.click("#sim-pop-body .sp-var[data-pick-var='skill:DRG-A13:d10']")
        page.wait_for_timeout(80)
        assert page.locator(".sk-row[data-aid='DRG-A13'] .s-var").text_content() == "10m"
        page.locator(".sk-row[data-aid='DRG-A13'] .sk-add").click()
        assert "DRG-A13~d10" in page.url
        assert errors == []
    finally:
        ctx.close()


def test_sim_myjobs_and_url_hash_restore(browser, data) -> None:
    """fl-myjobs の先頭ジョブを初期攻撃側に反映し、URL ハッシュ指定時はハッシュが優先され共有リンクへ反映される。"""
    import sim

    i18n.set_lang("ja")
    spec = sim.load_sim_spec(data, "ja")
    ctx, page, errors = open_page(browser, "sim/ja/index.html", 1920, 912, 1.0, jobs=["BLM", "WHM"])
    try:
        assert page.evaluate("document.getElementById('sim-att-name').textContent") == spec.jobs["BLM"].name
        target = sim.SimUrlState(
            att=sim.AttackerState(job="NIN", battle_high=2, sheer_will=True),
            dfn=sim.DefenderState(job="PLD", guard="active"),
            steps=[sim.ComboStep("NIN-LB01", "base")],
        )
        h = sim.encode_hash(target)
        page.goto((FRONT / "sim/ja/index.html").resolve().as_uri() + h)
        page.wait_for_timeout(150)
        assert page.evaluate("document.getElementById('sim-att-name').textContent") == spec.jobs["NIN"].name
        assert page.evaluate("document.getElementById('sim-def-name').textContent") == spec.jobs["PLD"].name
        share_href = page.evaluate("document.querySelector('.ftr .share a.sbtn').href")
        from urllib.parse import unquote

        assert h in unquote(share_href)
        assert errors == []
    finally:
        ctx.close()


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_unknowns_and_footer_fit_all_languages(browser, lang: str) -> None:
    """全7言語でフッタが1行に収まり、unknowns/ が wide で横スクロールなし・文字24px以上・CTA 表示を満たす。"""
    for rel in (f"sim/{lang}/index.html", f"{lang}/unknowns/index.html"):
        ctx, page, errors = open_page(browser, rel, 1920, 912, 1.0)
        try:
            r = page.evaluate(MEASURE)
            ftr = page.evaluate("""() => {
                const f = document.querySelector('.panel:not([hidden]) .ftr');
                return {sw: f.scrollWidth, cw: f.clientWidth, overflow: f.scrollWidth > f.clientWidth + 1};
            }""")
            assert not ftr["overflow"], (rel, ftr)
            assert r["small"] == [], (rel, r["small"])
            assert r["clash"] == [], (rel, r["clash"])
            assert r["outside"] == [], (rel, r["outside"])
            if rel.endswith("unknowns/index.html"):
                assert not r["scroll"][0], (rel, r["scroll"])
                assert page.locator(f"a.unk-btn[href='{build.ISSUES_URL}']").is_visible(), rel
            assert errors == []
        finally:
            ctx.close()


@pytest.mark.parametrize("rel", ["sim/ja/index.html", "sim/fr/index.html"])
def test_sim_compact_popups_fit_and_close(browser, rel: str) -> None:
    """スマホ縦（360×800・タッチ）で全5ポップアップが画面内に収まり、× ボタンをタップして閉じられる。"""
    ctx = browser.new_context(
        viewport={"width": 360, "height": 800},
        device_scale_factor=3.0,
        is_mobile=True,
        has_touch=True,
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto((FRONT / rel).resolve().as_uri())
        page.wait_for_timeout(200)
        order = page.evaluate("""() => {
            const cfg = document.querySelector('.col.sim-cfg').getBoundingClientRect();
            const skills = document.querySelector('.col.sim-skills').getBoundingClientRect();
            const combo = document.querySelector('.col.sim-combo').getBoundingClientRect();
            return {cfgBottom: cfg.bottom, skillsTop: skills.top, skillsBottom: skills.bottom, comboTop: combo.top};
        }""")
        assert order["cfgBottom"] <= order["skillsTop"] + 1, (rel, order)
        assert order["skillsBottom"] <= order["comboTop"] + 1, (rel, order)
        if page.locator(".cb-step").count() == 0:
            page.locator(".sk-add").first.tap()
        for mode in ("job-att", "mods-att", "job-def", "mods-def", "breakdown", "share-card"):
            page.locator(f".panel.sim [data-open-pop='{mode}']").tap()
            info = page.evaluate("""() => {
                const bg = document.getElementById('sim-pop-bg');
                const pop = bg.querySelector('.sim-pop').getBoundingClientRect();
                const cls = bg.querySelector('.sim-pop-close').getBoundingClientRect();
                return {
                    hidden: bg.hidden,
                    innerW: innerWidth,
                    innerH: innerHeight,
                    pop: {left: pop.left, right: pop.right, top: pop.top, bottom: pop.bottom},
                    cls: {right: cls.right, width: cls.width, height: cls.height},
                };
            }""")
            assert not info["hidden"], (rel, mode)
            assert info["pop"]["left"] >= 0, (rel, mode, info)
            assert info["pop"]["right"] <= info["innerW"] + 1, (rel, mode, info)
            assert info["pop"]["top"] >= 0, (rel, mode, info)
            assert info["pop"]["bottom"] <= info["innerH"] + 1, (rel, mode, info)
            assert info["cls"]["right"] <= info["innerW"] + 1, (rel, mode, info)
            assert info["cls"]["width"] >= 43.5, (rel, mode, info)
            assert info["cls"]["height"] >= 43.5, (rel, mode, info)
            page.locator("#sim-pop-bg .sim-pop-close").tap()
            assert page.evaluate("document.getElementById('sim-pop-bg').hidden"), (rel, mode)
        assert errors == []
    finally:
        ctx.close()


MOBILE_DEVICE_PRESETS = [
    ("iPhone SE", False),
    ("Galaxy S8", False),
    ("iPhone 14", False),
    ("Pixel 7", False),
    ("iPhone 14 landscape", False),  # 750×340（UIバー差し引き後で 760px 未満なので1列）
    ("Pixel 7 landscape", True),     # 863×360（760px 以上の横向きなので2列）
]
MOBILE_TEST_JOBS = ("DRG", "DNC", "RDM", "MCH", "VPR", "PLD")
MOBILE_ERR_KEYS = ("scaled", "small", "outside", "scrollX", "spillX", "taps", "cut", "clipped", "overlaps", "textOverlaps")
CHECK_SK_DMG_GAP = """() => {
  const bad = [];
  for (const box of document.querySelectorAll('#sim-sk-list .sk-dmg')) {
    const st = box.querySelector('strong');
    const sm = box.querySelector('small');
    if (!st || !sm) continue;
    const sr = st.getBoundingClientRect();
    const mr = sm.getBoundingClientRect();
    const sameLineGap = mr.left >= sr.right + 3;
    const wrapped = mr.top >= sr.bottom - 2;
    if (!sameLineGap && !wrapped) {
      bad.push({st: st.textContent, sm: sm.textContent, srRight: sr.right, mrLeft: mr.left, srBottom: sr.bottom, mrTop: mr.top});
    }
  }
  return bad.slice(0, 5);
}"""


def test_sim_mobile_device_presets(browser, data) -> None:
    """Playwright のモバイル端末プリセットで、全7言語・主要6ジョブ・全タブに崩れや密着がない。"""
    import sim

    i18n.set_lang("ja")
    spec = sim.load_sim_spec(data, "ja")
    job_hashes: dict[str, str] = {}
    for jb in MOBILE_TEST_JOBS:
        acts = [a.id for a in spec.actions.values() if a.job == jb][:4]
        st = sim.SimUrlState(
            att=sim.AttackerState(job=jb, battle_high=5, sheer_will=True),
            dfn=sim.DefenderState(job="WHM"),
            steps=[sim.ComboStep(aid, spec.actions[aid].variants[0].key) for aid in acts],
        )
        job_hashes[jb] = sim.encode_hash(st)

    for dev_name, expect_side in MOBILE_DEVICE_PRESETS:
        ctx = browser.new_context(**PW_DEVICES[dev_name])
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e, _e=errors: _e.append(str(e)))
        try:
            for lg in i18n.LANGS:
                base_uri = (FRONT / f"sim/{lg}/index.html").resolve().as_uri()
                for jb in MOBILE_TEST_JOBS:
                    page.goto(base_uri + job_hashes[jb])
                    page.wait_for_timeout(15)
                    ntabs = page.locator("#sim-tabs .s-tab").count()
                    for ti in range(ntabs):
                        if ti > 0:
                            page.locator("#sim-tabs .s-tab").nth(ti).tap()
                        m = page.evaluate(MEASURE_COMPACT)
                        bad = {k: m[k] for k in MOBILE_ERR_KEYS if m[k]}
                        assert not bad, (dev_name, lg, jb, ti, bad)
                        assert m["sideBySide"] is expect_side, (dev_name, lg, jb, ti, m["sideBySide"])
                        if not expect_side:
                            order = page.evaluate("""() => {
                                const cfg = document.querySelector('.col.sim-cfg').getBoundingClientRect();
                                const skills = document.querySelector('.col.sim-skills').getBoundingClientRect();
                                const combo = document.querySelector('.col.sim-combo').getBoundingClientRect();
                                return {cfgBottom: cfg.bottom, skillsTop: skills.top, skillsBottom: skills.bottom, comboTop: combo.top};
                            }""")
                            assert order["cfgBottom"] <= order["skillsTop"] + 1, (dev_name, lg, jb, ti, order)
                            assert order["skillsBottom"] <= order["comboTop"] + 1, (dev_name, lg, jb, ti, order)
                        gap_bad = page.evaluate(CHECK_SK_DMG_GAP)
                        assert not gap_bad, (dev_name, lg, jb, ti, gap_bad)
            assert errors == [], (dev_name, errors)
        finally:
            ctx.close()


def test_sim_url_redirects_and_no_recursive_loop(browser) -> None:
    """HTTP 配信で /sim/・/<lang>/sim/・/・404.html が正しく遷移し、再帰リダイレクトを起こさない。"""
    import functools
    import http.server
    import threading

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

    handler = functools.partial(QuietHandler, directory=str(FRONT))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, locale="ja-JP")
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        # 1. /sim/ -> /sim/ja/（ハッシュ保持・再帰なし）
        page.goto(f"{base}/sim/#a=NIN")
        page.wait_for_url(re.compile(rf"^{re.escape(base)}/sim/ja/"), timeout=5000)
        page.wait_for_timeout(150)
        assert page.url.startswith(f"{base}/sim/ja/#") and "a=NIN" in page.url, page.url

        # 2. 旧 URL /ja/sim/ -> /sim/ja/（ハッシュ保持）
        page.goto(f"{base}/ja/sim/#a=PLD")
        page.wait_for_url(re.compile(rf"^{re.escape(base)}/sim/ja/"), timeout=5000)
        page.wait_for_timeout(150)
        assert page.url.startswith(f"{base}/sim/ja/#") and "a=PLD" in page.url, page.url

        # 3. 言語切替リンク（sim/ja/ -> sim/en/）
        page.click('.ftr .langs a[data-lang="en"]')
        page.wait_for_url(re.compile(rf"^{re.escape(base)}/sim/en/"), timeout=5000)
        assert page.url.startswith(f"{base}/sim/en/"), page.url

        # 4. 記憶された言語 en で /sim/ -> /sim/en/
        page.goto(f"{base}/sim/")
        page.wait_for_url(re.compile(rf"^{re.escape(base)}/sim/en/"), timeout=5000)
        assert page.url.startswith(f"{base}/sim/en/"), page.url

        # 5. 早見表リンク（sim/en/ -> /en/）と早見表からの往復（/en/ -> /sim/en/）
        page.click('.meta a[href="../../en/"]')
        page.wait_for_url(f"{base}/en/", timeout=5000)
        page.click('.panel:not([hidden]) .meta a[href="../sim/en/"]')
        page.wait_for_url(re.compile(rf"^{re.escape(base)}/sim/en/"), timeout=5000)
        assert page.url.startswith(f"{base}/sim/en/"), page.url

        # 6. 404.html は自動リダイレクトせず表示される
        page.goto(f"{base}/404.html")
        page.wait_for_timeout(150)
        assert page.url == f"{base}/404.html"
        assert page.locator('a[href="/"]').is_visible()
        assert page.locator('a[href="/sim/"]').is_visible()

        # 7. 万一 SPA フォールバックで別パスに index.html の中身が返っても再帰リダイレクトしない
        def _spa_fallback(route) -> None:
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=(FRONT / "index.html").read_text("utf-8"))

        page.route(f"{base}/nonexistent-spa-test/**", _spa_fallback)
        page.goto(f"{base}/nonexistent-spa-test/")
        page.wait_for_timeout(200)
        assert page.url == f"{base}/nonexistent-spa-test/"
        assert errors == []
    finally:
        ctx.close()
        srv.shutdown()
        srv.server_close()


def test_sim_share_card(browser, data) -> None:
    """HTTP 配信で共有カード（1200×675 PNG）の描画・保存・コピー・X リンク・0/10/14 手を検証する。"""
    import base64
    import functools
    import http.server
    import threading
    from pathlib import Path
    from urllib.parse import unquote

    import sim

    i18n.set_lang("ja")
    spec = sim.load_sim_spec(data, "ja")

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

    handler = functools.partial(QuietHandler, directory=str(FRONT))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    ctx = browser.new_context(viewport={"width": 1920, "height": 912}, accept_downloads=True)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(f"{base}/sim/ja/")
        page.wait_for_timeout(150)

        def open_and_check_png() -> bytes:
            page.locator(".panel.sim [data-open-pop='share-card']").click()
            page.wait_for_selector("#sim-card-cv[data-card-ready='1']", timeout=5000)
            info = page.evaluate("""() => {
                const cv = document.getElementById('sim-card-cv');
                return {w: cv.width, h: cv.height, url: cv.toDataURL('image/png')};
            }""")
            assert (info["w"], info["h"]) == (1200, 675), info
            raw = base64.b64decode(info["url"].split(",", 1)[1])
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            assert len(raw) > 30_000, len(raw)
            return raw

        # 1. デフォルト 3 手
        open_and_check_png()
        x_href = unquote(page.evaluate("document.querySelector('.sp-card-acts a.s-pop-btn').href"))
        assert spec.jobs["DRG"].name in x_href and spec.jobs["WHM"].name in x_href, x_href
        assert "#a=DRG" in x_href, x_href

        # PNG 保存
        with page.expect_download() as dl_info:
            page.locator("[data-card-action='download']").click()
        dl = dl_info.value
        assert dl.suggested_filename == "flref-combo-DRG-WHM.png", dl.suggested_filename
        dl_bytes = Path(dl.path()).read_bytes()
        assert dl_bytes[:8] == b"\x89PNG\r\n\x1a\n" and len(dl_bytes) > 30_000
        assert page.locator("#sim-card-msg").text_content() == "PNGを保存しました"

        # 画像コピー（ClipboardItem と navigator.clipboard.write をスタブして PNG Blob を検証）
        page.evaluate("""() => {
            window.__copiedCard = null;
            window.ClipboardItem = function (items) { this.items = items; };
            Object.defineProperty(navigator, 'clipboard', {
                configurable: true,
                value: {
                    write: async (list) => {
                        const blob = await list[0].items['image/png'];
                        window.__copiedCard = {type: blob.type, size: blob.size};
                    }
                }
            });
        }""")
        page.locator("[data-card-action='copy']").click()
        page.wait_for_function("() => document.getElementById('sim-card-msg').textContent === '画像をコピーしました'", timeout=5000)
        copied = page.evaluate("window.__copiedCard")
        assert copied["type"] == "image/png" and copied["size"] > 30_000, copied
        page.locator("#sim-pop-bg .sim-pop-close").click()

        # 2. 0 手（クリア後）
        page.locator("[data-action='clear']").click()
        open_and_check_png()
        page.locator("#sim-pop-bg .sim-pop-close").click()

        # 3. 10 手（バフ・軽減・バリア・高揚・不退転・雪精の祝福あり）
        drg_acts = [a.id for a in spec.actions.values() if a.job == "DRG"]
        steps10 = [sim.ComboStep(aid, spec.actions[aid].variants[0].key) for aid in drg_acts[:10]]
        st10 = sim.SimUrlState(
            att=sim.AttackerState(
                job="DRG",
                battle_high=5,
                sheer_will=True,
                buffs=("BUFF-BRD-LB01", "ROLE-BLOODBATH", "BUFF-AST-LB01", "BUFF-SCH-A06"),
            ),
            dfn=sim.DefenderState(
                job="WHM",
                battle_high=2,
                guard="active",
                snow_blessing=True,
                barriers=("ROLE-STONESKIN2",),
                target_debuffs=("ROLE-PHANTOMDART",),
            ),
            steps=steps10,
        )
        page.goto(f"{base}/sim/ja/" + sim.encode_hash(st10))
        page.wait_for_timeout(150)
        open_and_check_png()
        page.locator("#sim-pop-bg .sim-pop-close").click()

        # 4. 14 手（+3 オーバーフロー表示）
        steps14 = (steps10 + steps10[:4])[:14]
        st14 = sim.SimUrlState(att=st10.att, dfn=st10.dfn, steps=steps14)
        page.goto(f"{base}/sim/ja/" + sim.encode_hash(st14))
        page.wait_for_timeout(150)
        open_and_check_png()
        page.locator("#sim-pop-bg .sim-pop-close").click()

        # 5. 英語版
        page.goto(f"{base}/sim/en/")
        page.wait_for_timeout(150)
        open_and_check_png()
        assert errors == []
    finally:
        ctx.close()
        srv.shutdown()
        srv.server_close()
