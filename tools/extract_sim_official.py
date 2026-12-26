"""公式 PvP ガイド・7言語公式ジョブガイドからシミュレータ用データと用語を機械抽出する。

- 取得元は公式サイトの生 HTML / 静的 JS のみ（ACT・Dalamud・クライアント抽出データは使わない）。
- キャッシュは reports/20261225_1/cache/official/（.gitignore 済み）。
- 値台帳（data/ledger/sim_*.md）、公式抜粋（data/official/）、出典台帳（data/sources.md）、
  ゲーム内確認リスト（data/ingame-checks.md）、判定記録（data/judgments.md）、
  7言語用語表（data/i18n/terms.md）を更新する。

使い方:
    python3 -I -X utf8 tools/extract_sim_official.py
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger

CACHE_DIR = ledger.ROOT / "reports" / "20261225_1" / "cache" / "official"
REPORT_PATH = ledger.ROOT / "reports" / "20261225_1" / "cache" / "sim_terms_report.json"
UA = "Mozilla/5.0 (frontline-cheatsheet maintenance; non-commercial)"
TODAY = "2026-12-26"
PATCH = "7.57"

# (job_code, slug, ko_id, role_ledger, role_label, prefix)
JOBS: list[tuple[str, str, int, str, str, str]] = [
    ("PLD", "paladin", 1, "sim_tank", "タンク", "ATNK"),
    ("WAR", "warrior", 2, "sim_tank", "タンク", "ATNK"),
    ("DRK", "darkknight", 3, "sim_tank", "タンク", "ATNK"),
    ("GNB", "gunbreaker", 4, "sim_tank", "タンク", "ATNK"),
    ("WHM", "whitemage", 5, "sim_healer", "ヒーラー", "AHLR"),
    ("SCH", "scholar", 6, "sim_healer", "ヒーラー", "AHLR"),
    ("AST", "astrologian", 7, "sim_healer", "ヒーラー", "AHLR"),
    ("SGE", "sage", 19, "sim_healer", "ヒーラー", "AHLR"),
    ("MNK", "monk", 8, "sim_melee", "近接物理DPS", "AMEL"),
    ("DRG", "dragoon", 9, "sim_melee", "近接物理DPS", "AMEL"),
    ("NIN", "ninja", 10, "sim_melee", "近接物理DPS", "AMEL"),
    ("SAM", "samurai", 11, "sim_melee", "近接物理DPS", "AMEL"),
    ("RPR", "reaper", 20, "sim_melee", "近接物理DPS", "AMEL"),
    ("VPR", "viper", 32, "sim_melee", "近接物理DPS", "AMEL"),
    ("BRD", "bard", 12, "sim_ranged", "遠隔物理DPS", "ARNG"),
    ("MCH", "machinist", 13, "sim_ranged", "遠隔物理DPS", "ARNG"),
    ("DNC", "dancer", 14, "sim_ranged", "遠隔物理DPS", "ARNG"),
    ("BLM", "blackmage", 15, "sim_caster", "遠隔魔法DPS", "ACST"),
    ("SMN", "summoner", 16, "sim_caster", "遠隔魔法DPS", "ACST"),
    ("RDM", "redmage", 17, "sim_caster", "遠隔魔法DPS", "ACST"),
    ("PCT", "pictomancer", 33, "sim_caster", "遠隔魔法DPS", "ACST"),
]

JOB_BY_NAME_JA = {
    "ナイト": "PLD",
    "戦士": "WAR",
    "暗黒騎士": "DRK",
    "ガンブレイカー": "GNB",
    "白魔道士": "WHM",
    "学者": "SCH",
    "占星術師": "AST",
    "賢者": "SGE",
    "モンク": "MNK",
    "竜騎士": "DRG",
    "忍者": "NIN",
    "侍": "SAM",
    "リーパー": "RPR",
    "ヴァイパー": "VPR",
    "吟遊詩人": "BRD",
    "機工士": "MCH",
    "踊り子": "DNC",
    "黒魔道士": "BLM",
    "召喚士": "SMN",
    "赤魔道士": "RDM",
    "ピクトマンサー": "PCT",
}
JOB_NAME_JA = {v: k for k, v in JOB_BY_NAME_JA.items()}

ROLE_REP = [
    ("tank", "タンク", "PLD", "paladin"),
    ("healer", "ヒーラー", "WHM", "whitemage"),
    ("melee", "近接物理DPS", "MNK", "monk"),
    ("ranged", "遠隔物理DPS", "BRD", "bard"),
    ("caster", "遠隔魔法DPS", "BLM", "blackmage"),
]

# ロールアクション ID 接頭辞（15種）
ROLE_SLUGS: dict[str, tuple[str, str]] = {
    "ランページ": ("RAMPAGE", "PLD"),
    "ランパート": ("RAMPART", "PLD"),
    "フルスイング": ("FULLSWING", "PLD"),
    "ヒール": ("HEAL", "WHM"),
    "ストンラスキン": ("STONESKIN2", "WHM"),
    "ディアブロシス": ("DIABROSIS", "WHM"),
    "ブラッドバス": ("BLOODBATH", "MNK"),
    "スウィフト": ("SWIFT", "MNK"),
    "スマイト": ("SMITE", "MNK"),
    "スピードスター": ("SPEEDSTAR", "BRD"),
    "ブレイブ": ("BRAVE", "BRD"),
    "イーグルアイ": ("EAGLEEYE", "BRD"),
    "コメット": ("COMET", "BLM"),
    "ファントムダート": ("PHANTOMDART", "BLM"),
    "ダルウェポン": ("DULLWEAPON", "BLM"),
}

# 自身はダメージを与えず、後続の変化先アクション（別行で存在）の威力を説明文中に引用している準備アクション
NON_ATTACK_SETUP_ACTIONS: set[tuple[str, str]] = {
    ("DRG", "LB01"),  # スカイハイ（攻撃本体は DRG-LB02 スカイシャッター）
    ("VPR", "A11"),   # 蛇鱗術（攻撃本体は VPR-A28 蛇鱗撃。MIT/BARRIER のみ抽出）
    ("MNK", "A10"),   # 金剛の極意（攻撃本体は MNK-A13 金剛転輪）
}

PVP_SYS_URL = "https://jp.finalfantasyxiv.com/lodestone/playguide/pvpguide/system/"
CN_JOB_UI = "https://actff1.web.sdo.com/project/20190917jobguid/index.html#/continfo/{}/pvp"


def _fetch(url: str) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    base = url.split("#", 1)[0]
    key = hashlib.sha256(base.encode()).hexdigest()[:16]
    path = CACHE_DIR / f"{key}.html"
    if not path.exists() or path.stat().st_size < 100:
        req = urllib.request.Request(base, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as res:
            path.write_bytes(res.read())
        time.sleep(0.3)
    return path.read_text(encoding="utf-8", errors="replace")


def _clean_text(fragment: str) -> str:
    s = re.sub(r"(?is)<(script|style|rt|rp)\b.*?</\1>", "", fragment)
    s = re.sub(r"(?i)<br\s*/?>", " / ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _clean_name(fragment: str) -> str:
    s = re.sub(r"(?is)<(rt|rp)\b.*?</\1>", "", fragment)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _to_ascii_num(s: str) -> str:
    return (
        s.translate(str.maketrans("０１２３４５６７８９，．％～〜－", "0123456789,.%~~-"))
        .replace(",", "")
        .strip()
    )


def _quote_for(snippet: str) -> str:
    """check_official.py で照合できる抜粋文字列を作る（長すぎる場合は先頭・数を含む断片だけ）。"""
    t = re.sub(r"\s+", " ", snippet.replace("|", " ").replace("｜", " ")).strip()
    t = t.replace("※このアクションはホットバーに登録することはできない。", "").strip()
    return t[:180].rstrip(" /") if len(t) > 180 else t


def _row_dict(
    rid: str,
    group: str,
    label: str,
    value: str,
    unit: str,
    cond: str,
    grade: str,
    src: str,
    last_changed: str,
    cur: str,
    verdict: str,
    comment: str,
    quote: str,
    notes: str = "",
) -> dict[str, str]:
    return {
        "ID": rid,
        "区分": group,
        "項目": label,
        "値": value,
        "単位": unit,
        "条件・配り方": cond,
        "等級": grade,
        "出典": src,
        "最終変更": last_changed,
        "現行確認": cur,
        "採否": verdict,
        "コメント": comment,
        "quote": quote,
        "notes": notes,
    }


def _short_act_tag(dom_id: str) -> str:
    if dom_id.startswith("pvp_action__"):
        return f"A{int(dom_id.removeprefix('pvp_action__')):02d}"
    if dom_id.startswith("pvplimitbreakaction_"):
        return f"LB{int(dom_id.removeprefix('pvplimitbreakaction_')):02d}"
    if dom_id.startswith("pvproleaction_"):
        return f"R{int(dom_id.removeprefix('pvproleaction_')):02d}"
    return dom_id.upper()


def _parse_lodestone_actions(raw_html: str) -> list[tuple[str, str, str]]:
    """Lodestone / 台湾版公式ジョブガイド HTML から (dom_id, name, content_text) を返す。"""
    out: list[tuple[str, str, str]] = []
    pat = re.compile(
        r'<tr[^>]*id="((?:pvp_action__|pvplimitbreakaction_|pvpcommmononlyaction_|pvproleaction_)\d+)"[^>]*>(.*?)</tr>',
        re.DOTALL,
    )
    for m in pat.finditer(raw_html):
        dom_id, body = m.group(1), m.group(2)
        nm = re.search(r'<td[^>]*class="[^"]*skill[^"]*"[^>]*>(.*?)</td>', body, re.DOTALL)
        ct = re.search(r'<td[^>]*class="[^"]*content[^"]*"[^>]*>(.*?)</td>', body, re.DOTALL)
        name_html = ""
        if nm:
            strong = re.search(r"<strong[^>]*>(.*?)</strong>", nm.group(1), re.DOTALL)
            name_html = strong.group(1) if strong else nm.group(1)
        out.append((dom_id, _clean_name(name_html), _clean_text(ct.group(1)) if ct else ""))
    return out


def _parse_lodestone_icons(raw_html: str) -> dict[str, tuple[str, str]]:
    """Lodestone HTML から dom_id -> (action_name, icon_url) を返す。"""
    out: dict[str, tuple[str, str]] = {}
    pat = re.compile(
        r'<tr[^>]*id="((?:pvp_action__|pvplimitbreakaction_|pvpcommmononlyaction_|pvproleaction_)\d+)"[^>]*>(.*?)</tr>',
        re.DOTALL,
    )
    for m in pat.finditer(raw_html):
        dom_id, body = m.group(1), m.group(2)
        nm = re.search(r'<td[^>]*class="[^"]*skill[^"]*"[^>]*>(.*?)</td>', body, re.DOTALL)
        if not nm:
            continue
        td_html = nm.group(1)
        img = re.search(r'<img[^>]+src="(https://lds-img\.finalfantasyxiv\.com/d/[A-Za-z0-9_.-]+\.png)"', td_html)
        if not img:
            continue
        strong = re.search(r"<strong[^>]*>(.*?)</strong>", td_html, re.DOTALL)
        name_html = strong.group(1) if strong else td_html
        out[dom_id] = (_clean_name(name_html), img.group(1))
    return out


PVP_IMG_DIR = ledger.ROOT / "assets" / "img" / "pvp"
SOURCES_TSV = ledger.ROOT / "assets" / "img" / "SOURCES.tsv"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def download_pvp_icons(targets: list[tuple[str, str]]) -> int:
    """公式 PvP アイコン PNG を assets/img/pvp/ に保存し、SOURCES.tsv を冪等更新する。"""
    PVP_IMG_DIR.mkdir(parents=True, exist_ok=True)
    header = "file\tsource_url\tsha256_16\tlast_modified"
    kept_lines: list[str] = []
    existing_pvp: dict[str, list[str]] = {}
    if SOURCES_TSV.exists():
        lines = SOURCES_TSV.read_text(encoding="utf-8").splitlines()
        for ln in lines[1:]:
            if not ln.strip():
                continue
            cols = ln.split("\t")
            while len(cols) < 4:
                cols.append("")
            if cols[0].startswith("pvp/"):
                existing_pvp[cols[0]] = cols
            else:
                kept_lines.append("\t".join(cols))

    dedup: dict[str, str] = {}
    for fname, url in targets:
        dedup[fname] = url

    def _download_one(item: tuple[str, str]) -> list[str]:
        fname, url = item
        rel = f"pvp/{fname}"
        dest = PVP_IMG_DIR / fname
        prev = existing_pvp.get(rel)
        if dest.exists() and prev and prev[1] == url:
            data = dest.read_bytes()
            if data.startswith(PNG_MAGIC):
                sha16 = hashlib.sha256(data).hexdigest()[:16]
                return [rel, url, sha16, prev[3]]
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as res:
            data = res.read()
            lm = res.headers.get("Last-Modified", "")
        if not data.startswith(PNG_MAGIC):
            raise RuntimeError(f"Non-PNG response for {rel}: {url}")
        dest.write_bytes(data)
        sha16 = hashlib.sha256(data).hexdigest()[:16]
        return [rel, url, sha16, lm]

    with ThreadPoolExecutor(max_workers=8) as ex:
        pvp_rows = list(ex.map(_download_one, sorted(dedup.items())))

    out_lines = [header, *kept_lines, *("\t".join(r) for r in pvp_rows)]
    SOURCES_TSV.write_text("\n".join(out_lines) + "\n", encoding="utf-8", newline="\n")
    return len(pvp_rows)


def extract_pvp_system(html_text: str) -> list[dict[str, str]]:
    """PvPガイド（システム）HTML から 21 ジョブ最大HP と不発生仕様を抽出する。"""
    rows: list[dict[str, str]] = []
    seen_jobs: set[str] = set()
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html_text, re.DOTALL):
        cells = [_clean_text(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.DOTALL)]
        for i in range(len(cells) - 1):
            jname = cells[i].strip()
            hp_raw = _to_ascii_num(cells[i + 1])
            if jname in JOB_BY_NAME_JA and re.fullmatch(r"\d{4,6}", hp_raw):
                jcode = JOB_BY_NAME_JA[jname]
                if jcode in seen_jobs:
                    continue
                seen_jobs.add(jcode)
                rows.append(
                    _row_dict(
                        f"SIM-HP-{jcode}",
                        "ジョブ別最大HP",
                        f"{jname} 最大HP",
                        hp_raw,
                        "HP",
                        "PvP専用パラメータ",
                        "公式",
                        "OF-GUIDE-PVP-SYS",
                        "記録なし",
                        f"{PATCH} ✔公式",
                        "○",
                        "",
                        f"{jname} {cells[i + 1].strip()}",
                    )
                )
    if "オートアタック" in html_text and "クリティカルヒット" in html_text:
        rows.append(
            _row_dict(
                "SIM-SYS-NO-RNG-CRIT",
                "PvP基本仕様",
                "不発生の戦闘判定",
                "オートアタック・ブロック・受け流し・クリティカルヒット・ダイレクトヒットは発生しない",
                "テキスト",
                "PvP中",
                "公式",
                "OF-GUIDE-PVP-SYS",
                "記録なし",
                f"{PATCH} ✔公式",
                "○",
                "",
                "PvP中は以下の判定が発生しません。 オートアタック 盾によるブロック 受け流し クリティカルヒット ダイレクトヒット",
            )
        )
    return rows


def _extract_scope_clause(content: str) -> tuple[str, str]:
    """公式ツールチップ本文から対象範囲（範囲/単体）と原文抜粋断片を返す。"""
    aoe_pat = (
        r"(対象とその周囲(?:\d+[mｍ]以内)?の敵に(?:範囲)?(?:物理|魔法|遠隔物理)?(?:攻撃|ダメージ)"
        r"|自身の周囲(?:\d+[mｍ]以内)?の敵に(?:継続的に)?(?:範囲)?(?:物理|魔法)?(?:攻撃|ダメージ)"
        r"|周囲(?:\d+[mｍ]以内)?の敵に(?:継続的に)?(?:範囲)?(?:物理|魔法)?(?:攻撃|ダメージ)"
        r"|前方直線範囲(?:物理|魔法)攻撃"
        r"|移動経路上にいる対象に物理攻撃"
        r"|前方扇範囲(?:物理|魔法)攻撃"
        r"|前後直線範囲に対して範囲魔法攻撃"
        r"|十字範囲内にいる"
        r"|指定した地面の周囲に魔法攻撃"
        r"|効果範囲内にいる敵に魔法攻撃"
        r"|範囲内にいる敵に対して魔法攻撃"
        r"|範囲内に入った敵に継続ダメージ"
        r"|範囲内に入ったパーティメンバーには「メソテース」を、敵には「リュペー」"
        r"|対象の周囲の敵に拡散する)"
    )
    m = re.search(aoe_pat, content)
    if m:
        return "範囲", m.group(0)
    sg_pat = (
        r"(対象に(?:急接近して|ジャンプで近づきつつ)?(?:\d+回連続)?(?:遠隔)?(?:物理|魔法)攻撃"
        r"|自身が攻撃を受けた場合に反撃ダメージを与える"
        r"|対象に継続ダメージ"
        r"|対象の[HＨ][PＰ]が\d+[％%]以下の場合"
        r"|対象に「[^」]+」(?:と「[^」]+」)?を付与"
        r"|敵に付与した「デスワラント」"
        r"|対象の被ダメージを\d+[％%]増加"
        r"|攻撃魔法実行時に)"
    )
    m2 = re.search(sg_pat, content)
    return "単体", (m2.group(0) if m2 else "")


# 公式 PvP ジョブガイド distant_range の範囲アイコン（2枚目 img ファイル名 → 形状）
RANGE_ICON_SHAPES: dict[str, str] = {
    "bp6MGINkQrmc56o57kb0tsoeJk.png": "単体",
    "fxM1grTWkjBM28iusm62Gpsp0A.png": "円形",
    "a5c_l_0ZpkmqQvwvFezHgNBi8c.png": "扇形",
    "_08SnQEaLvSIdYVBCfq51qmc68.png": "直線",
    "qm_15mCgyakbPIAOZ_kAclfNGQ.png": "十字",
}


def _parse_lodestone_action_meta(raw_html: str) -> dict[str, tuple[str, str, str]]:
    """Lodestone HTML から dom_id -> (classification_ja, range_icon2, radius_num) を返す。"""
    out: dict[str, tuple[str, str, str]] = {}
    pat = re.compile(
        r'<tr[^>]*id="((?:pvp_action__|pvplimitbreakaction_|pvpcommmononlyaction_|pvproleaction_)\d+)"[^>]*>(.*?)</tr>',
        re.DOTALL,
    )
    for m in pat.finditer(raw_html):
        dom_id, body = m.group(1), m.group(2)
        cls_m = re.search(r'<td[^>]*class="[^"]*classification[^"]*"[^>]*>(.*?)</td>', body, re.DOTALL)
        cls_ja = _clean_text(cls_m.group(1)).replace(" / ", "").replace(" ", "") if cls_m else ""
        if not cls_ja and dom_id.startswith("pvplimitbreakaction_"):
            cls_ja = "リミットブレイク"
        dr_m = re.search(r'<td[^>]*class="[^"]*distant_range[^"]*"[^>]*>(.*?)</td>', body, re.DOTALL)
        dr_html = dr_m.group(1) if dr_m else ""
        imgs = [Path(u.split("?", 1)[0]).name for u in re.findall(r'<img[^>]+src="([^"]+)"', dr_html)]
        ico2 = imgs[1] if len(imgs) >= 2 else ""
        segs = [x.strip() for x in re.sub(r"<[^>]+>", "|", dr_html).split("|") if x.strip()]
        rad_raw = _to_ascii_num(segs[1]) if len(segs) >= 2 else ""
        rm = re.match(r"^(\d+)m$", rad_raw)
        rad_num = rm.group(1) if rm else ""
        out[dom_id] = (cls_ja, ico2, rad_num)
    return out


def _resolve_shape_and_radii(
    job_code: str,
    tag: str,
    name: str,
    content: str,
    ico2: str,
    rad_num: str,
) -> tuple[str, str, str, str, str, str]:
    """(shape_ja, scope_quote, radius_val, radius_quote, inner_val, inner_quote) を返す。"""
    sc_coarse, sc_q = _extract_scope_clause(content)
    if job_code == "PLD" and tag == "A08":
        return ("円形", "自身の周囲の敵に魔法ダメージ", "", "", "", "")
    if job_code == "DRK" and tag == "A08":
        return ("円形", "範囲内に入った敵に継続ダメージ", "5", f"{name} … 半径5mの「ソルトアース」を生成する", "", "")
    if job_code == "DRK" and tag == "A12":
        return ("円形", "ソルトアースの効果範囲内にいる敵に魔法攻撃", "5", f"{name} … 半径5mの「ソルトアース」を生成する", "", "")
    if job_code == "DRG" and tag == "LB02":
        return ("円形", "周囲の敵に範囲物理攻撃", "10", "スカイシャッター … 10m", "5", f"{name} … 5m以内の場合は、威力が2倍になる")
    if job_code == "VPR" and tag == "A28":
        return ("円形", "範囲物理攻撃", "15", f"{name} … 効果範囲が15mに延長され", "6", f"{name} … 6m以内の敵への威力が1.5倍になる")
    if job_code == "SAM" and tag == "A05":
        return ("直線", "移動経路上にいる対象に物理攻撃", "", "", "", "")
    if job_code == "DNC" and tag == "A13":
        return ("円形", "自身の周囲の敵に範囲物理攻撃", "15", f"{name} … 15m", "6", f"{name} … 6m以内の場合は、威力とバリア量が2倍になる")
    if job_code == "SGE" and tag == "A09":
        return ("円形", "対象とその周囲の敵に範囲魔法攻撃", "5", f"{name} … 5m", "3", f"{name} … 距離が3m以上離れると8000に減少する")
    if job_code == "MCH" and tag == "A05":
        return ("円形", "対象とその周囲5m以内の敵にダメージ", "5", f"{name} … 対象とその周囲5m以内の敵にダメージ", "", "")
    if job_code == "BLM" and tag == "A17":
        return ("円形", "対象とその周囲5m以内の敵に対して追加ダメージ", "5", f"{name} … 対象とその周囲5m以内の敵に対して追加ダメージ", "", "")
    if job_code == "NIN" and tag == "A07":
        return ("単体", "分身が出現して追撃を行う", "", "", "", "")
    if sc_coarse == "範囲":
        sh = RANGE_ICON_SHAPES.get(ico2, "円形")
        if sh == "単体":
            sh = "円形"
        rv = rad_num if (rad_num and rad_num != "0") else ""
        rq = f"{name} … {rv}m" if rv else ""
        return (sh, sc_q, rv, rq, "", "")
    return ("単体", sc_q, "", "", "", "")


def extract_role_actions(html_text: str, *, rep_job: str, role_label: str) -> list[dict[str, str]]:
    """代表ジョブ HTML の pvproleaction_* 行から大規模PvPロールアクションを抽出する。"""
    src_id = f"OF-JOB-{rep_job}"
    meta_map = _parse_lodestone_action_meta(html_text)
    rows: list[dict[str, str]] = []
    for dom_id, name, content in _parse_lodestone_actions(html_text):
        if not dom_id.startswith("pvproleaction_"):
            continue
        slug_info = ROLE_SLUGS.get(name)
        if slug_info is None:
            continue
        slug, _ = slug_info
        grp = f"ロールアクション（{role_label}）"
        norm_ct = _to_ascii_num(content)
        cls_ja, ico2, rad_num = meta_map.get(dom_id, ("", "", ""))

        # 威力（単発 / 範囲）
        pm_rng = re.search(r"威力[：:](\d+)~(\d+)", norm_ct)
        pm_one = re.search(r"威力[：:](\d+)", norm_ct)
        if pm_rng:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-POT-MIN", grp, f"{name} 最小威力", pm_rng.group(1), "威力", "対象HP等による下限", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力：{pm_rng.group(1)}～{pm_rng.group(2)}")))
            rows.append(_row_dict(f"SIM-ROLE-{slug}-POT-MAX", grp, f"{name} 最大威力", pm_rng.group(2), "威力", "対象HP25%以下等で最大", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力：{pm_rng.group(1)}～{pm_rng.group(2)}")))
        elif pm_one:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-POT", grp, f"{name} 威力", pm_one.group(1), "威力", "ロールアクション攻撃", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力：{pm_one.group(1)}")))

        # 対象HP閾値（スマイト 25%以下）
        thr = re.search(r"残りHPが低いほど威力が上昇し、(\d+)%以下だと最大", norm_ct.replace("ＨＰ", "HP"))
        if thr:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-THR", grp, f"{name} 最大威力閾値", thr.group(1), "%", "対象の残りHP割合", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{thr.group(1)}％以下だと最大になる")))

        # 与ダメ上昇
        m = re.search(r"与ダメージを(\d+)%上昇", norm_ct)
        if m:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-DMGUP", grp, f"{name} 与ダメージ上昇", m.group(1), "%", "付与された対象", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"与ダメージを{m.group(1)}％上昇")))

        # 被ダメ軽減
        m = re.search(r"被ダメージを(\d+)%軽減", norm_ct)
        if m:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-MIT", grp, f"{name} 被ダメージ軽減", m.group(1), "%", "付与された対象", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"被ダメージを{m.group(1)}％軽減")))

        # 被ダメ上昇デバフ
        m = re.search(r"受けるダメージを(\d+)%(?:上昇|増加)", norm_ct)
        if m:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-VULN", grp, f"{name} 被ダメージ上昇", m.group(1), "%", "命中対象へ付与", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"対象が受けるダメージを{m.group(1)}％")))

        # 与ダメ減少デバフ
        m = re.search(r"与ダメージと回復効果を(\d+)%減少", norm_ct)
        if m:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-DMGDOWN", grp, f"{name} 与ダメージ減少", m.group(1), "%", "対象と周囲の敵", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"与ダメージと回復効果を{m.group(1)}％減少")))

        # バリア量
        m = re.search(r"バリア量[：:]回復力(\d+)相当", norm_ct)
        if m:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-BARRIER", grp, f"{name} バリア量", m.group(1), "回復力", "自身と周囲のパーティメンバー", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"バリア量：回復力{m.group(1)}相当")))

        # 回復力（ヒール）
        if slug == "HEAL":
            m = re.search(r"回復力[：:](\d+)", norm_ct)
            if m:
                rows.append(_row_dict(f"SIM-ROLE-{slug}-HEAL", grp, f"{name} 回復力", m.group(1), "回復力", "自身対象時は半減", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"回復力：{m.group(1)}")))

        # 対防御効果
        if "防御の効果を無視" in content:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-GUARD", grp, f"{name} 対防御効果", "防御無視", "対防御", "対象の防御を無視", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for("防御の効果を無視してダメージを与える")))
        elif "その効果を解除する" in content and "防御" in content:
            rows.append(_row_dict(f"SIM-ROLE-{slug}-GUARD", grp, f"{name} 対防御効果", "防御解除", "対防御", "防御中の対象に実行で解除", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for("「防御」効果中の対象に実行すると、その効果を解除する")))

        # 攻撃種別（物理 / 魔法）と対象範囲（単体 / 範囲）
        if pm_rng or pm_one:
            if "物理攻撃" in content or "物理ダメージ" in content:
                kw = "物理攻撃" if "物理攻撃" in content else "物理ダメージ"
                rows.append(_row_dict(f"SIM-ROLE-{slug}-ATYPE", grp, f"{name} 攻撃種別", "物理", "種別", "攻撃属性", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {kw}")))
            elif "魔法攻撃" in content or "魔法ダメージ" in content:
                kw = "魔法攻撃" if "魔法攻撃" in content else "魔法ダメージ"
                rows.append(_row_dict(f"SIM-ROLE-{slug}-ATYPE", grp, f"{name} 攻撃種別", "魔法", "種別", "攻撃属性", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {kw}")))
            if cls_ja:
                rows.append(_row_dict(f"SIM-ROLE-{slug}-CLASS", grp, f"{name} アクション分類", cls_ja, "分類", "公式ジョブガイド分類", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {cls_ja}")))
            shape_ja, sc_q, rad_val, rad_q, _, _ = _resolve_shape_and_radii("ROLE", slug, name, content, ico2, rad_num)
            rows.append(_row_dict(f"SIM-ROLE-{slug}-SCOPE", grp, f"{name} 対象範囲", shape_ja, "対象範囲", "単体または範囲形状", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {sc_q}") if sc_q else ""))
            if rad_val:
                rows.append(_row_dict(f"SIM-ROLE-{slug}-RADIUS", grp, f"{name} 効果範囲", rad_val, "m", "効果範囲（半径・長さ）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(rad_q)))

        # 移動/速度系のみのロールアクションでも存在行を1行残して15種数え上げを可能にする
        if not any(r["ID"].startswith(f"SIM-ROLE-{slug}-") for r in rows):
            rows.append(_row_dict(f"SIM-ROLE-{slug}-INFO", grp, f"{name} 効果", "非ダメージ系ロールアクション", "テキスト", "移動速度・短縮等", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(name)))
    return rows


def extract_job_pvp_actions(job_code: str, html_text: str, *, prefix: str = "ATNK") -> list[dict[str, str]]:
    """ジョブ HTML から PvP アクション・LB の威力・バフ・軽減・バリア・デバフ・対防御を抽出する。"""
    src_id = f"OF-JOB-{job_code}"
    jname = JOB_NAME_JA.get(job_code, job_code)
    rows: list[dict[str, str]] = []
    # フィクスチャ（簡易テスト HTML）対応: id 属性がなければ pvp クラスの tr を拾う
    parsed = _parse_lodestone_actions(html_text)
    if not parsed:
        for idx, body in enumerate(re.findall(r"<tr[^>]*class=[\"'][^\"']*pvp[^\"']*[\"'][^>]*>(.*?)</tr>", html_text, re.DOTALL), 1):
            tds = [_clean_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", body, re.DOTALL)]
            if len(tds) >= 2:
                parsed.append((f"pvp_action__{idx:02d}", tds[0], tds[1]))

    meta_map = _parse_lodestone_action_meta(html_text)
    for dom_id, name, content in parsed:
        if not dom_id.startswith(("pvp_action__", "pvplimitbreakaction_")):
            continue
        tag = _short_act_tag(dom_id)
        is_lb = dom_id.startswith("pvplimitbreakaction_")
        grp = f"{jname}（LB）" if is_lb else jname
        base = f"{prefix}-{job_code}-{tag}"
        norm_ct = _to_ascii_num(content).replace("ＨＰ", "HP")
        raw_norm = content.replace("ＨＰ", "HP")
        cls_ja, ico2, rad_num = meta_map.get(dom_id, ("リミットブレイク" if is_lb else "", "", ""))

        # 1) 威力（最小〜最大 / 単発 / 2段目 / DoT）
        if (job_code, tag) not in NON_ATTACK_SETUP_ACTIONS:
            pot_matches = list(re.finditer(r"威力[：:](\d+)(?:~(\d+))?", norm_ct))
            if pot_matches:
                m0 = pot_matches[0]
                if m0.group(2):
                    rows.append(_row_dict(f"{base}-POT-MIN", grp, f"{name} 最小威力", m0.group(1), "威力", "条件変動の下限", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力：{m0.group(1)}～{m0.group(2)}")))
                    rows.append(_row_dict(f"{base}-POT-MAX", grp, f"{name} 最大威力", m0.group(2), "威力", "条件変動の上限", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力：{m0.group(1)}～{m0.group(2)}")))
                else:
                    rows.append(_row_dict(f"{base}-POT", grp, f"{name} 威力", m0.group(1), "威力", "LB" if is_lb else "攻撃アクション", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力：{m0.group(1)}")))
                if len(pot_matches) >= 2:
                    m1 = pot_matches[1]
                    # 2つ目の威力が継続ダメージか減衰/追加ダメージかを文脈でラベル分け
                    ctx_before = norm_ct[max(0, m1.start() - 35):m1.start()]
                    if "継続ダメージ" in ctx_before:
                        lbl2 = f"{name} 継続ダメージ威力（1回）"
                        suf = "DOT-POT"
                    elif "2体目以降" in ctx_before or "対象以外" in ctx_before:
                        lbl2 = f"{name} 減衰威力"
                        suf = "POT2"
                    else:
                        lbl2 = f"{name} 追加・条件時威力"
                        suf = "POT2"
                    rows.append(_row_dict(f"{base}-{suf}", grp, lbl2, m1.group(1), "威力", ctx_before.strip(" /")[:40] or "追加威力", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力：{m1.group(1)}")))

        # 特殊: 踊り子「刃の舞い【終】」スタック0〜4
        if job_code == "DNC" and name == "刃の舞い【終】":
            for sm in re.finditer(r"スタック数が(\d+)のとき[：:]威力および回復力(\d+)相当", norm_ct):
                st, val = sm.group(1), sm.group(2)
                rows.append(_row_dict(f"{base}-S{st}-POT", grp, f"{name} 喝采{st}威力", val, "威力", f"喝采スタック{st}（6m以内は2倍）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"スタック数が{st}のとき：威力および回復力{val}相当")))
            if "6m以内の場合は、威力とバリア量が2倍" in norm_ct:
                rows.append(_row_dict(f"{base}-CLOSE-MULT", grp, f"{name} 至近距離倍率", "2", "倍", "対象との距離6m以内", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for("対象との距離が6m以内の場合は、威力とバリア量が2倍になる")))

        # 特殊: 機工士「アナライズ」倍率
        if job_code == "MCH" and name == "アナライズ":
            for key, jp_kw, mult_lbl in (
                ("DRILL-MULT", "ドリル", "ドリル威力倍率"),
                ("BIO-MULT", "バイオブラスト", "バイオブラスト威力倍率"),
                ("ANCHOR-MULT", "エアアンカー", "エアアンカー威力倍率"),
            ):
                mm = re.search(rf"{jp_kw}[^/]*?(\d+(?:\.\d+)?)倍", norm_ct)
                if mm:
                    rows.append(_row_dict(f"{base}-{key}", grp, f"{name} {mult_lbl}", mm.group(1), "倍", "アナライズ中", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{jp_kw}：{mm.group(0).split('：', 1)[-1]}")))

        # 特殊: 侍「斬鉄剣」最大HP100%ダメージ（「を防ぐバリア」は除外）
        m_maxhp_dmg = re.search(r"最大HPの(\d+)%分のダメージ(?!を防ぐバリア)", norm_ct)
        if m_maxhp_dmg:
            rows.append(_row_dict(f"{base}-EXEC", grp, f"{name} 条件時最大HPダメージ", m_maxhp_dmg.group(1), "%（最大HPダメージ）", "対象に崩し付与中", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"最大ＨＰの{m_maxhp_dmg.group(1)}％分のダメージになる")))

        # 特殊: 忍者「星遁天誅」・リーパー「ペルフェクティオ」即死閾値
        m_exec = re.search(r"対象のHPが(\d+)%以下の場合、戦闘不能状態", norm_ct)
        if m_exec:
            rows.append(_row_dict(f"{base}-EXEC", grp, f"{name} 即死発動HP上限", m_exec.group(1), "%（発動上限HP）", "条件成立で戦闘不能", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"対象のＨＰが{m_exec.group(1)}％以下の場合、戦闘不能状態にさせる")))

        # 特殊: 戦士LB「原初の怒号」最大HP+25%
        m_hpup = re.search(r"自身の最大HPを(\d+)%上昇", norm_ct)
        if m_hpup:
            rows.append(_row_dict(f"{base}-MAXHPUP", grp, f"{name} 最大HP上昇", m_hpup.group(1), "%", "スリル・オブ・バトル", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"自身の最大ＨＰを{m_hpup.group(1)}％上昇させる")))

        # 2) 対防御効果
        if "防御を解除したうえでダメージを与える" in raw_norm:
            rows.append(_row_dict(f"{base}-GUARD", grp, f"{name} 対防御効果", "防御解除（命中前）", "対防御", "命中前に防御を解除してダメージ", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for("防御を解除したうえでダメージを与える")))
        elif "防御の効果を無視" in raw_norm:
            rows.append(_row_dict(f"{base}-GUARD", grp, f"{name} 対防御効果", "防御無視", "対防御", "対象の防御効果を無視", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for("防御の効果を無視")))
        elif "の被ダメージ軽減効果を半減させる" in raw_norm:
            rows.append(_row_dict(f"{base}-GUARD", grp, f"{name} 対防御効果", "防御効果半減", "対防御", "防御中の対象に実行で半減（被ダメ上昇の代替）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for("「防御」の被ダメージ軽減効果を半減させる")))

        # 3) 与ダメージ上昇バフ（自己・パーティ）
        dmg_up_hits = list(re.finditer(r"([^/。]*(?:与ダメージ|与えるダメージ)[^/。]*?(\d+)%[^/。]*?上昇[^/。]*)", norm_ct))
        if dmg_up_hits:
            # 最初の有効なもの（重複除外）
            dm = dmg_up_hits[0]
            ctx = dm.group(1)
            q_src = f"与ダメージを{dm.group(2)}％" if "与ダメージを" in ctx else f"{dm.group(2)}％上昇"
            if "パーティメンバー" in ctx:
                cond = "自身と周囲パーティメンバー"
            elif "次の1回" in ctx or "次に実行する1回" in ctx:
                cond = "次の1回のウェポンスキル"
            else:
                cond = "自身"
            rows.append(_row_dict(f"{base}-DMGUP", grp, f"{name} 与ダメージ上昇", dm.group(2), "%", cond, "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(q_src)))

        # 4) 対象被ダメージ上昇デバフ（自己デメリット「代わりに被ダメージが15%上昇」と区別！）
        vuln_self = re.search(r"代わりに被ダメージが(\d+)%上昇", norm_ct)
        if vuln_self:
            rows.append(_row_dict(f"{base}-VULNSELF", grp, f"{name} 自身被ダメージ上昇", vuln_self.group(1), "%", "デメリット（自己）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"代わりに被ダメージが{vuln_self.group(1)}％上昇")))
        else:
            m_vuln = re.search(r"(対象が受けるダメージ|対象の被ダメージ)を(\d+)%(?:上昇|増加)", norm_ct)
            if m_vuln:
                rows.append(_row_dict(f"{base}-VULN", grp, f"{name} 被ダメージ上昇", m_vuln.group(2), "%", "対象デバフ", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{m_vuln.group(1)}を{m_vuln.group(2)}％")))

        # 5) 攻撃側与ダメージ減少デバフ
        m_dd = re.search(r"(?:対象|敵)の与ダメージ[^/。]*?(\d+)%減少", norm_ct)
        if m_dd:
            rows.append(_row_dict(f"{base}-DMGDOWN", grp, f"{name} 与ダメージ減少", m_dd.group(1), "%", "対象デバフ", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{m_dd.group(1)}％減少")))

        # 6) 被ダメージ軽減
        m_mit = re.search(r"(?:被ダメージ|受けるダメージ)を(\d+)%軽減", norm_ct)
        if m_mit:
            rows.append(_row_dict(f"{base}-MIT", grp, f"{name} 被ダメージ軽減", m_mit.group(1), "%", "自身または対象バフ", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{m_mit.group(1)}％軽減")))

        # 7) バリア量（回復力相当 / 最大HP割合 / 固定量）
        m_bar_pot = re.search(r"バリア量[：:]回復力(\d+)相当", norm_ct)
        m_bar_pct = re.search(r"最大HPの(\d+)%分のダメージを防ぐバリア", norm_ct)
        m_bar_fix = re.search(r"バリア量[：:](\d+)(?!.*相当)", norm_ct)
        if m_bar_pot:
            rows.append(_row_dict(f"{base}-BARRIER", grp, f"{name} バリア量", m_bar_pot.group(1), "回復力", "回復力相当バリア", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"バリア量：回復力{m_bar_pot.group(1)}相当")))
        elif m_bar_pct:
            rows.append(_row_dict(f"{base}-BARRIER-PCT", grp, f"{name} バリア量", m_bar_pct.group(1), "%（最大HPに対して）", "最大HP割合バリア", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"最大ＨＰの{m_bar_pct.group(1)}％分のダメージを防ぐバリア")))
        elif m_bar_fix and "回復力" not in m_bar_fix.group(0):
            rows.append(_row_dict(f"{base}-BARRIER-FLAT", grp, f"{name} バリア量", m_bar_fix.group(1), "HP", "固定量バリア", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"バリア量：{m_bar_fix.group(1)}")))

        # 8) 機工士「魔弾の射手」など LB ツールチップにない特殊表記に備え、抜粋保存を確認
        if job_code == "PLD" and name == "ホーリーシェルトロン":
            m_b = re.search(r"威力[：:]残りバリア量の(\d+)%分", norm_ct)
            if m_b:
                rows.append(_row_dict(f"{base}-BURST-PCT", grp, f"{name} 消滅時威力倍率", m_b.group(1), "%", "残りバリア量に対して", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"威力：残りバリア量の{m_b.group(1)}％分")))

        # 9) v2 詳細仕様（多段・蓄積・条件倍率・減衰・特殊バフ・スタック上限）
        if job_code == "GNB" and tag == "LB01":
            m = re.search(r"最大スタック数[：:](\d+)", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-MAX-STACKS", grp, f"{name} 最大スタック数", m.group(1), "スタック", "被ダメージ上昇デバフ上限", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 最大スタック数：{m.group(1)}")))
        elif job_code == "WHM" and tag == "A04":
            m = re.search(r"状態異常の解除に成功すると、バリア量が(\d+)倍", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-CLEANSE-MULT", grp, f"{name} 解除時バリア倍率", m.group(1), "倍", "状態異常解除成功時", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 状態異常の解除に成功すると、バリア量が{m.group(1)}倍になる")))
        elif job_code == "SCH" and tag == "A02":
            m = re.search(r"バリア量が(\d+)倍", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-RECIT-MULT", grp, f"{name} 秘策時バリア倍率", m.group(1), "倍", "自身に秘策付与中", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … バリア量が{m.group(1)}倍になる")))
        elif job_code == "SCH" and tag == "A03":
            m = re.search(r"威力が(\d+(?:\.\d+)?)倍", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-RECIT-MULT", grp, f"{name} 秘策時威力倍率", m.group(1), "倍", "自身に秘策付与中", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力が{m.group(1)}倍になる")))
        elif job_code == "MNK" and tag == "A13":
            m = re.search(r"ダメージ量[：:]威力(\d+)[＋+]蓄積されたダメージの(\d+)%分", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-POT", grp, f"{name} 威力", m.group(1), "威力", "攻撃アクション", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … ダメージ量：威力{m.group(1)}＋蓄積されたダメージの{m.group(2)}％分")))
                rows.append(_row_dict(f"{base}-COMPILE-PCT", grp, f"{name} 蓄積ダメージ加算率", m.group(2), "%", "金剛の神髄中に受けたダメージ（蓄積上限なし）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 蓄積されたダメージの{m.group(2)}％分"), notes="蓄積上限なし（2026-12-26 ユーザー確認）。"))
        elif job_code == "MNK" and tag == "LB01":
            m = re.search(r"追加ダメージ量[：:](\d+)[×x](\d+)", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-ADD-POT", grp, f"{name} 追加ダメージ威力", m.group(1), "威力", "メテオドライヴ追撃1回あたり", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … メテオドライヴによる追加ダメージ量：{m.group(1)}×{m.group(2)}")))
                rows.append(_row_dict(f"{base}-ADD-HITS", grp, f"{name} 追加ダメージ回数", m.group(2), "回", "メテオドライヴ追撃回数", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … メテオドライヴによる追加ダメージ量：{m.group(1)}×{m.group(2)}")))
        elif job_code == "DRG" and tag == "A09":
            m = re.search(r"対象から自身へのダメージを(\d+)%減少", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-MIT", grp, f"{name} 被ダメージ軽減", m.group(1), "%", "対象から自身へのダメージ", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 対象から自身へのダメージを{m.group(1)}％減少")))
        elif job_code == "DRG" and tag == "LB02":
            m = re.search(r"5[mｍ]以内の場合は、威力が(\d+)倍", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-CLOSE-MULT", grp, f"{name} 至近距離倍率", m.group(1), "倍", "対象との距離5m以内", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力が{m.group(1)}倍になる")))
        elif job_code == "NIN" and tag == "A07":
            ms = re.search(r"(\d+)スタックの「分身の術」", norm_ct)
            if ms:
                rows.append(_row_dict(f"{base}-STACKS", grp, f"{name} スタック数", ms.group(1), "スタック", "追撃回数上限", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {ms.group(1)}スタックの「分身の術」を付与する")))
            if "威力が半減する" in norm_ct:
                rows.append(_row_dict(f"{base}-HALF-MULT", grp, f"{name} 半減対象倍率", "0.5", "倍", "風魔手裏剣・是生滅法への追撃", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 風魔手裏剣、是生滅法は威力が半減する")))
        elif job_code == "NIN" and tag == "A09":
            m = re.search(r"(\d+)回連続物理攻撃", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-HITS", grp, f"{name} ヒット数", m.group(1), "回", "連続物理攻撃", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 対象に{m.group(1)}回連続物理攻撃")))
        elif job_code == "RPR" and tag in ("A07", "A14"):
            m = re.search(r"蓄積されたダメージの(\d+)%分", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-COMPILE-PCT", grp, f"{name} 蓄積ダメージ加算率", m.group(1), "%", "デスワラント中に与えたダメージ", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 蓄積されたダメージの{m.group(1)}％分")))
        elif job_code == "VPR" and tag == "A28":
            m = re.search(r"威力が(\d+(?:\.\d+)?)倍", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-BLOOD-MULT", grp, f"{name} 蛇血時至近倍率", m.group(1), "倍", "蛇血中6m以内の敵", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 6m以内の敵への威力が{m.group(1)}倍になる")))
        elif job_code == "BRD" and tag == "A03":
            for cm in re.finditer(r"(\d+)チャージ消費時[：:]ヒット数が(\d+)に増加し、1ヒットあたりの威力が(\d+)になる", norm_ct):
                ch, hc, hp = cm.group(1), cm.group(2), cm.group(3)
                rows.append(_row_dict(f"{base}-C{ch}-HITS", grp, f"{name} {ch}チャージ時ヒット数", hc, "回", f"{ch}チャージ消費時", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {ch}チャージ消費時：ヒット数が{hc}に増加し、1ヒットあたりの威力が{hp}になる")))
                rows.append(_row_dict(f"{base}-C{ch}-POT", grp, f"{name} {ch}チャージ時威力", hp, "威力", f"{ch}チャージ消費時（1ヒットあたり）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {ch}チャージ消費時：ヒット数が{hc}に増加し、1ヒットあたりの威力が{hp}になる")))
        elif job_code == "MCH" and tag == "A02":
            m = re.search(r"対象が1体の場合は(\d+)回命中", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-SINGLE-HITS", grp, f"{name} 単体時ヒット数", m.group(1), "回", "対象が1体のとき", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 対象が1体の場合は{m.group(1)}回命中する")))
        elif job_code == "MCH" and tag == "A04":
            m = re.search(r"メインターゲットには(\d+)回命中", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-MAIN-HITS", grp, f"{name} 主対象ヒット数", m.group(1), "回", "メインターゲット", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … メインターゲットには{m.group(1)}回命中する")))
            if "2回目は威力が半減する" in norm_ct:
                rows.append(_row_dict(f"{base}-HIT2-MULT", grp, f"{name} 2回目威力倍率", "0.5", "倍", "メインターゲット2回目命中", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 2回目は威力が半減する")))
        elif job_code == "MCH" and tag == "A05":
            m = re.search(r"攻撃アクションを(\d+)回命中させると", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-MAX-HITS", grp, f"{name} 最大命中回数", m.group(1), "回", "即座に発動する上限回数", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 攻撃アクションを{m.group(1)}回命中させると、即座に効果が発動する")))
        elif job_code == "DNC" and tag == "A04":
            m = re.search(r"最大スタック数[：:](\d+)", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-MAX-STACKS", grp, f"{name} 最大スタック数", m.group(1), "スタック", "喝采スタック上限", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 最大スタック数：{m.group(1)}")))
        elif job_code == "DNC" and tag == "A13":
            m = re.search(r"スタック数が4のとき[：:]威力および回復力(\d+)相当", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-BARRIER", grp, f"{name} バリア量", m.group(1), "回復力", "喝采スタック4（6m以内は2倍）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … スタック数が4のとき：威力および回復力{m.group(1)}相当")))
        elif job_code == "BLM" and tag == "A05":
            m = re.search(r"威力が(\d+)に低下", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-LOWHP-POT", grp, f"{name} 低HP時威力", m.group(1), "威力", "自身のHP50%以下", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 威力が{m.group(1)}に低下")))
        elif job_code == "RDM" and tag == "A06":
            m = re.search(r"魔法のダメージと回復効果を(\d+)%上昇", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-DMGUP", grp, f"{name} 与ダメージ上昇", m.group(1), "%", "次の1回の魔法", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 次に実行する魔法のダメージと回復効果を{m.group(1)}％上昇")))
        elif job_code == "RDM" and tag == "LB01":
            m = re.search(r"直線が重なる地点にいる対象には(\d+)回分", norm_ct)
            if m:
                rows.append(_row_dict(f"{base}-CROSS-MULT", grp, f"{name} 交差地点倍率", m.group(1), "倍", "十字の重なる地点", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … 直線が重なる地点にいる対象には{m.group(1)}回分の効果を与える")))

        # 10) 範囲減衰威力（-FALLOFF-POT）
        if (job_code, tag) not in NON_ATTACK_SETUP_ACTIONS:
            m_fo = (
                re.search(r"2体目以降の対象への威力は(\d+)に減少", norm_ct)
                or re.search(r"対象が2体以上の場合は、威力が(\d+)に減少", norm_ct)
                or re.search(r"距離が3m以上離れると(\d+)に減少", norm_ct)
            )
            if m_fo:
                fo_q = m_fo.group(0)
                rows.append(_row_dict(f"{base}-FALLOFF-POT", grp, f"{name} 範囲減衰威力", m_fo.group(1), "威力", "2体目以降・距離減衰", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {fo_q}")))

        # 11) 攻撃種別（物理 / 魔法）— 攻撃行があるアクションのみ（MNK-A10 の重複説明文は除外）
        has_attack_here = (
            any(r["ID"].startswith(f"{base}-") and r["ID"].endswith(("-POT", "-POT-MIN", "-S0-POT")) for r in rows)
            or (job_code == "PLD" and tag == "A08")
        )
        if has_attack_here and not (job_code == "MNK" and tag == "A10") and not (job_code == "SAM" and tag == "A06"):
            # デスワラント / フェイトシール / ワイルドファイア / 蠱毒法 / エウクラシア・ドシスIII / リース・オブ・ファイアは無属性（ツールチップに物理/魔法の明記なし）
            if "物理攻撃" in raw_norm or "物理ダメージ" in raw_norm:
                kw = "物理攻撃" if "物理攻撃" in raw_norm else "物理ダメージ"
                rows.append(_row_dict(f"{base}-ATYPE", grp, f"{name} 攻撃種別", "物理", "種別", "攻撃属性", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {kw}")))
            elif "魔法攻撃" in raw_norm or "魔法ダメージ" in raw_norm:
                kw = "魔法攻撃" if "魔法攻撃" in raw_norm else "魔法ダメージ"
                rows.append(_row_dict(f"{base}-ATYPE", grp, f"{name} 攻撃種別", "魔法", "種別", "攻撃属性", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {kw}")))

        # 12) 対象範囲（単体 / 範囲）
        emit_scope = (
            has_attack_here
            or (job_code == "SCH" and tag in ("A04", "A05"))
            or (job_code == "BLM" and tag == "A17")
            or (job_code == "NIN" and tag == "A07")
        )
        if emit_scope:
            if cls_ja:
                cls_q = f"{name} … リミットゲージ" if cls_ja == "リミットブレイク" else f"{name} … {cls_ja}"
                rows.append(_row_dict(f"{base}-CLASS", grp, f"{name} アクション分類", cls_ja, "分類", "公式ジョブガイド分類", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(cls_q)))
            shape_ja, sc_q, rad_val, rad_q, in_val, in_q = _resolve_shape_and_radii(job_code, tag, name, content, ico2, rad_num)
            rows.append(_row_dict(f"{base}-SCOPE", grp, f"{name} 対象範囲", shape_ja, "対象範囲", "単体または範囲形状", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(f"{name} … {sc_q}") if sc_q else ""))
            if rad_val:
                rows.append(_row_dict(f"{base}-RADIUS", grp, f"{name} 効果範囲", rad_val, "m", "効果範囲（半径・長さ）", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(rad_q)))
            if in_val:
                rows.append(_row_dict(f"{base}-INNER-RADIUS", grp, f"{name} 至近・減衰境界範囲", in_val, "m", "威力変化の距離境界", "公式", src_id, "記録なし", f"{PATCH} ✔公式", "○", "", _quote_for(in_q)))
    return rows


def _write_ledger_md(path: Path, title: str, rows: list[dict[str, str]]) -> None:
    lines = [
        f"# 値台帳: {title}",
        "",
        "- このファイルは**正典データ**。ページはこの表から生成する（派生値は生成時に計算し、ここには書かない）。",
        "- **採否**: ○＝採用、×＝不採用。公式で原文照合済みの行は既定で ○。未確認・外部の暫定採用行は `data/judgments.md` と `reports/20261225_1/assumptions.md` に記録。",
        f"- 作成: {TODAY}（`tools/extract_sim_official.py` による機械抽出。出典は [出典台帳](../sources.md)）",
        "",
        "## 値",
        "",
        "| " + " | ".join(ledger.LEDGER_COLS) + " |",
        "|" + "---|" * len(ledger.LEDGER_COLS),
    ]
    for r in rows:
        cells = [r[c] for c in ledger.LEDGER_COLS]
        lines.append(ledger.join_row(cells))
    lines += [
        "",
        "## 根拠",
        "",
        "公式の行は原文の抜粋（© SQUARE ENIX）。第三者の資料は要約のみ。",
        "",
        "| " + " | ".join(ledger.EVIDENCE_COLS) + " |",
        "|" + "---|" * len(ledger.EVIDENCE_COLS),
    ]
    for r in rows:
        lines.append(ledger.join_row([r["ID"], r["quote"], r["notes"]]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _calc_rule_rows() -> list[dict[str, str]]:
    return [
        _row_dict(
            "SIM-CALC-POTENCY-PER-DMG",
            "ダメージ計算規則",
            "威力1あたりの基礎ダメージ",
            "1",
            "ダメージ/威力",
            "PvPではステータス補正なし",
            "外部",
            "EX-CGW-PVP; EX-SEFORUM-529825; EX-NOTE-NIRVANNAA",
            "記録なし",
            "7.4〜7.5期 △外部3系統",
            "○",
            "暫定採用（IG-SIM-01で木人確認予定）",
            "",
            "外部3系統が「威力1＝1ダメージ」で一致。木人実測（IG-SIM-01）で確定予定。",
        ),
        _row_dict(
            "SIM-CALC-VARIANCE-PCT",
            "ダメージ計算規則",
            "ダメージ乱数振れ幅（±%）",
            "0",
            "%",
            "ウルヴズジェイル係船場の木人で乱数振れ幅なし（±0%）を確認",
            "実測",
            "IG-SIM-01",
            "記録なし",
            f"{PATCH} ✔実測",
            "○",
            "2026-12-26 ユーザーが木人で±0%を確認",
            "",
            "ウルヴズジェイル係船場の木人でダメージの乱数振れ幅が±0%（固定値）であることをユーザーが確認（2026-12-26、パッチ7.57）。",
        ),
        _row_dict(
            "SIM-CALC-FL-MOD-COMBINE",
            "ダメージ計算規則",
            "FLジョブ補正の合成則（攻撃与ダメ補正×防御被ダメ補正）",
            "加算",
            "規則",
            "1 + 攻撃側与ダメ補正 + 防御側被ダメ補正",
            "外部",
            "EX-SEFORUM-529825; EX-NOTE-NIRVANNAA",
            "記録なし",
            "7.45〜7.5期 △外部2系統",
            "○",
            "暫定採用（IG-SIM-02で実測予定）",
            "",
            "公式フォーラム英語板の不具合報告（動画3件つき）と日本語note記事が加算で一致。IG-SIM-02で現行7.57でも加算か再確認予定。",
        ),
        _row_dict(
            "SIM-CALC-BUFF-COMBINE",
            "ダメージ計算規則",
            "バフ・デバフ・軽減同士の合成則",
            "乗算",
            "規則",
            "独立バフ・軽減を乗算",
            "外部",
            "EX-SEFORUM-529825; EX-NOTE-NIRVANNAA; EX-NOTE-TIRASIURA-756",
            "記録なし",
            "7.45〜7.56期 △外部3系統",
            "○",
            "暫定採用（IG-SIM-03で実測予定）",
            "",
            "外部3系統が独立バフ・軽減は乗算で一致。IG-SIM-03で確認予定。",
        ),
        _row_dict(
            "SIM-CALC-GUARD-HALF-MODE",
            "ダメージ計算規則",
            "防御効果半減（シールドスマイト・連環計）の解釈",
            "軽減率半減",
            "規則",
            "防御99%の半減を49.5%軽減（被ダメ×0.505）として計算",
            "未確認",
            "OF-JOB-PLD; OF-JOB-SCH",
            "記録なし",
            "？未確認（暫定値）",
            "○",
            "暫定採用（IG-SIM-03でデュエル確認予定）",
            "",
            "公式文は「被ダメージ軽減効果を半減させる」。49.5%軽減（×0.505）か50%軽減（×0.50）かをIG-SIM-03で確定予定。",
        ),
        _row_dict(
            "SIM-CALC-ROUNDING",
            "ダメージ計算規則",
            "端数処理の位置と方法",
            "最終切り捨て",
            "規則",
            "倍率乗算の最後に切り捨て",
            "未確認",
            "EX-NOTE-NIRVANNAA; EX-NOTE-NIRVANNAA-BRD75",
            "記録なし",
            "？未確認（暫定値）",
            "○",
            "暫定採用（IG-SIM-03で実測予定）",
            "",
            "木人検証（4500×1.05×1.25=5906.25→5906）と多段スキルの各ヒット切り捨てが一致。IG-SIM-03で実測予定。",
        ),
        _row_dict(
            "SIM-CALC-BARRIER-POTENCY",
            "ダメージ計算規則",
            "回復力1あたりのバリア量",
            "1",
            "HP/回復力",
            "回復力相当バリアの基準換算",
            "外部",
            "EX-CGW-PVP; EX-NOTE-NIRVANNAA",
            "記録なし",
            "7.4〜7.5期 △外部2系統",
            "○",
            "暫定採用（IG-SIM-04で確認予定）",
            "",
            "回復力1＝1HPとして暫定計算。IG-SIM-04で確認予定。",
        ),
        _row_dict(
            "SIM-CALC-BARRIER-BH-APPLY",
            "ダメージ計算規則",
            "回復力相当バリアへの防御側戦意高揚の適用",
            "適用する",
            "規則",
            "戦意高揚の自身からの回復効果上昇を自己バリア量に反映",
            "未確認",
            "OF-GUIDE-SECURE",
            "記録なし",
            "？未確認（暫定値）",
            "○",
            "暫定採用（IG-SIM-04で確認予定）",
            "",
            "最大HP割合バリア（雪精の祝福等）には非適用とし、回復力相当の自己バリアのみ適用する暫定設定。IG-SIM-04で確認予定。",
        ),
        _row_dict(
            "SIM-CALC-SHEER-WILL-COMBINE",
            "ダメージ計算規則",
            "不退転と戦意高揚の合成則",
            "乗算",
            "規則",
            "SEC-SHEER-WILL-MULT と戦意高揚を乗算",
            "未確認",
            "EX-MAKKO-72; EX-NOTE-NIRVANNAA",
            "7.2",
            "？未確認（暫定値）",
            "○",
            "暫定採用（IG-SEC-11で実測予定）",
            "",
            "不退転（1.5倍）と戦意高揚（+10%〜+50%）を乗算として暫定計算。IG-SEC-11で確認予定。",
        ),
        _row_dict(
            "SIM-CALC-SHELTRON-BH-APPLY",
            "ダメージ計算規則",
            "ホーリーシェルトロン消滅時威力への攻撃側戦意高揚バリア増加分の適用",
            "適用する",
            "規則",
            "戦意高揚によるバリア増加分を残りバリア量150%威力に反映した上で与ダメ上昇も乗せる",
            "未確認",
            "OF-JOB-PLD; EX-FLKINGM-75",
            "記録なし",
            "7.5期 △外部1系統（暫定値）",
            "○",
            "暫定採用（IG-SIM-05で確認予定）",
            "",
            "コミュニティ検証（EX-FLKINGM-75）で戦意高揚によるバリア増加と与ダメ上昇の双方が乗ると報告されているため暫定採用。IG-SIM-05で確認予定。",
        ),
    ]


def _update_sources_and_checks() -> None:
    new_sources = [
        ["OF-GUIDE-PVP-SYS", "公式ガイド", "プレイガイド PvPガイド（システム）", PVP_SYS_URL, "日付表記なし", "7.57時点の掲載", TODAY, "公式", "本文抜粋を保存", "対象外"],
        ["EX-SEFORUM-529825", "公式フォーラム", "公式フォーラム英語PvP板「Frontline damage dealt modifiers are being calculated improperly」（DankLollington、動画3件つき実測検証）", "https://forum.square-enix.com/ffxiv/threads/529825", "2026-07-22〜07-23", "7.5", TODAY, "LIN-SEFORUM-529825", "出典のみ", "対象外"],
        ["EX-NOTE-NIRVANNAA", "攻略サイト", "note「【FL】ダメージ計算の仕様とか」（n）", "https://note.com/nirvannaa/n/n247a7670284c", "2026-04-08", "7.45", TODAY, "LIN-NOTE-NIRVANNAA", "出典のみ", "対象外"],
        ["EX-NOTE-NIRVANNAA-BRD75", "攻略サイト", "note「【FL】定規で殴るブレイブ詩人【7.5】」（n、木人端数検証および7ジョブ対タンクバースト計算表）", "https://note.com/nirvannaa/n/nfaed25a65720", "2026-06-01公開／2026-06-06更新", "7.5", TODAY, "LIN-NOTE-NIRVANNAA", "出典のみ", "対象外"],
        ["EX-FLKINGM-75", "攻略サイト", "note「パッチ7.5 21ジョブ別バースト解説【FF14 フロントライン】」（M / fl_king_m）", "https://note.com/fl_king_m/n/n6c6052dad1c9", "2026-06-03", "7.5", TODAY, "LIN-FLKINGM", "出典のみ", "対象外"],
        ["EX-NOTE-TIRASIURA-756", "攻略サイト", "note「FF14 7.56 フロントライン ジョブについて語る」（ノートさん）", "https://note.com/tirasiura/n/n70797ac7b661", "2026-09-29", "7.56", TODAY, "LIN-NOTE-TIRASIURA", "出典のみ", "対象外"],
        ["EX-CGW-PVP", "wiki", "FFXIV Online Wiki（consolegameswiki）「PvP」", "https://ffxiv.consolegameswiki.com/wiki/PvP", "随時更新", "7.x", TODAY, "LIN-CGW-PVP", "出典のみ", "対象外"],
        ["IG-SIM-01", "ゲーム内", "ユーザーのゲーム内確認: ウルヴズジェイル係船場の木人でのダメージ乱数振れ幅（±0%）確認（2026-12-26）", "（ゲーム内）", TODAY, PATCH, TODAY, "ユーザー（ゲーム内）", "出典のみ", ""],
    ]
    found_src = ledger.find_table(ledger.SOURCES_MD, ledger.SOURCE_COLS)
    existing_src = {c[0] for c in found_src[0]} if found_src else set()
    to_add_src = [r for r in new_sources if r[0] not in existing_src]
    if to_add_src:
        ledger.append_rows(ledger.SOURCES_MD, ledger.SOURCE_COLS, to_add_src)

    new_checks = [
        ["IG-SIM-01", "基礎換算（威力1＝1ダメージか）とダメージ乱数振れ幅（±5%か固定0%か）", "ウルヴズジェイル係船場の木人に、バフなし・単発威力固定スキルを20〜30回当ててバトルログの最小〜最大値を記録する（外部ツールは使わない）。", "数分", "SIM-CALC-POTENCY-PER-DMG; SIM-CALC-VARIANCE-PCT", "", "", ""],
        ["IG-SIM-02", "FLジョブ補正同士（攻撃与ダメ補正×防御被ダメ補正）の合成則（加算か乗算か）", "FL試合中のバトルログで、与ダメマイナス補正ジョブ（暗黒-15%・占星-15%等）が被ダメ軽減ジョブ（ガンブレ・モンク・侍-55%等）に高揚なし・バフなしで当てたダメージを複数組記録し、加算値と乗算値のどちらに入るか見る。", "1〜2試合", "SIM-CALC-FL-MOD-COMBINE", "", "", ""],
        ["IG-SIM-03", "複数バフ・軽減・防御効果半減（シールドスマイト・連環計）の重なり方と端数処理", "ウルヴズジェイル係船場のデュエルで、①与ダメバフ2種重ね、②軽減2種重ね、③防御中の相手にシールドスマイトを当てた直後の追撃ダメージ（49.5%軽減か50%軽減か）をバトルログで記録する。", "数分〜15分", "SIM-CALC-BUFF-COMBINE; SIM-CALC-GUARD-HALF-MODE; SIM-CALC-ROUNDING", "", "", ""],
        ["IG-SIM-04", "回復力N相当のバリア（ストンラスキン等）に防御側自身の戦意高揚が乗るか", "FL試合中に戦意高揚I〜Vの状態で自己バリア（ストンラスキン12000等）を張り、受けたダメージでバリアが割れる境界やHPバー幅を高揚なし時と比べる。", "1〜2試合", "SIM-CALC-BARRIER-POTENCY; SIM-CALC-BARRIER-BH-APPLY", "", "", ""],
        ["IG-SIM-05", "個別アクションの未確定挙動（デスワラント／フェイトシールの蓄積分への補正・防御適用、フルスイング初段への防御適用、ホーリーシェルトロン時間経過爆破への戦意高揚反映）", "ウルヴズジェイル係船場のデュエルまたはFL試合中のバトルログで、該当スキル使用時のダメージを記録する（外部ツールは使わない）。", "数分〜15分", "AMEL-RPR-A07-COMPILE-PCT; AMEL-RPR-A14-COMPILE-PCT; SIM-ROLE-FULLSWING-GUARD; ATNK-PLD-A08-BURST-PCT; SIM-CALC-SHELTRON-BH-APPLY", "", "", ""],
    ]
    found_chk = ledger.find_table(ledger.CHECKS_MD, ledger.CHECK_COLS)
    existing_chk = {c[0] for c in found_chk[0]} if found_chk else set()
    to_add_chk = [r for r in new_checks if r[0] not in existing_chk]
    if to_add_chk:
        ledger.append_rows(ledger.CHECKS_MD, ledger.CHECK_COLS, to_add_chk)


def _strip_js_comments(js: str) -> str:
    # 文字列リテラル内の // や /* は保持し、外側のコメントのみ除去
    def repl(m: re.Match[str]) -> str:
        s = m.group(0)
        return "" if s.startswith(("//", "/*")) else s

    return re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*.*?\*/', repl, js, flags=re.DOTALL)


def _parse_ko_pvp(raw_html: str) -> dict[str, list[str]]:
    """韓国公式ガイド ?type=P から section 別スキル名リストを抽出する。"""
    p = raw_html.find("잡(Job) 기술")
    if p < 0:
        return {"act": [], "lb": [], "cmn": [], "role": []}
    sub = raw_html[p:]
    sec_lb = sub.find("리미트 브레이크")
    sec_cmn = sub.find("PvP 공통 기술")
    sec_role = sub.find("PvP 역할 기술")
    sec_end = sub.find("다른 ", max(sec_role, 0))

    def titles(chunk: str) -> list[str]:
        return [_clean_name(x) for x in re.findall(r'<span class="job_skill_title">(.*?)</span>', chunk, re.DOTALL)]

    act = titles(sub[:sec_lb]) if sec_lb >= 0 else []
    lb = titles(sub[sec_lb:sec_cmn]) if sec_lb >= 0 and sec_cmn >= 0 else []
    cmn = titles(sub[sec_cmn:sec_role]) if sec_cmn >= 0 and sec_role >= 0 else []
    role = titles(sub[sec_role:sec_end if sec_end > sec_role else len(sub)]) if sec_role >= 0 else []
    return {"act": act, "lb": lb, "cmn": cmn, "role": role}


def _parse_cn_pvp(raw_js: str) -> dict[str, list[tuple[str, str]]]:
    """中国版 dateconfig/<job>.js から section 別 (name, icon_basename) リストを抽出する。"""
    cleaned = _strip_js_comments(raw_js)
    m_pvp = re.search(r"['\"]?pvp['\"]?\s*:", cleaned)
    if not m_pvp:
        return {"act": [], "lb": [], "cmn": [], "role": []}
    sub = cleaned[m_pvp.start():]

    def section(title: str) -> list[tuple[str, str]]:
        m = re.search(rf"['\"]?subTitle['\"]?\s*:\s*['\"]{re.escape(title)}['\"]", sub)
        if not m:
            return []
        nxt = re.search(r"['\"]?subTitle['\"]?\s*:", sub[m.end():])
        chunk = sub[m.start():m.end() + nxt.start() if nxt else len(sub)]
        names = re.findall(r'(?<![A-Za-z])["\']?name["\']?\s*:\s*["\']([^"\']+)["\']', chunk)
        icons = re.findall(r'(?<![A-Za-z])["\']?nicon["\']?\s*:\s*["\']([^"\']+)["\']', chunk)
        out: list[tuple[str, str]] = []
        for i, n in enumerate(names):
            ico = Path(icons[i]).name if i < len(icons) else ""
            out.append((n.strip(), ico))
        return out

    return {
        "act": section("专用技能"),
        "lb": section("极限技"),
        "cmn": section("共通技能"),
        "role": section("对战职能技能"),
    }


def _write_official_excerpt(path: Path, title: str, sid: str, url: str, kind: str, lines: list[str]) -> None:
    content = [
        f"# {title}",
        "",
        f"- 出典ID: {sid}",
        f"- URL: {url}",
        f"- 種別: {kind}",
        f"- 取得日: {TODAY}",
        "- © SQUARE ENIX（公式サイトの文の抜粋。非商用のファンサイトの保守のために保存）",
        "",
        "## 抜粋",
        "",
        *lines,
    ]
    path.write_text("\n".join(content) + "\n", encoding="utf-8", newline="\n")


def _append_job_official_excerpt(job_code: str, job_rows: list[dict[str, str]], role_rows: list[dict[str, str]]) -> None:
    path = ledger.DATA / "official" / f"OF-JOB-{job_code}.md"
    marker = "## PvPアクション抜粋（シミュレータ用）"
    base = path.read_text(encoding="utf-8")
    if marker in base:
        base = base.split(marker, 1)[0].rstrip() + "\n"
    entries = [f"- （{r['ID']}）「{r['quote']}」" for r in [*job_rows, *role_rows] if r["quote"]]
    if not entries:
        return
    path.write_text(base + "\n" + marker + "\n\n" + "\n".join(entries) + "\n", encoding="utf-8", newline="\n")


def _collect_7lang_terms() -> tuple[list[list[str]], dict[str, list[str]]]:
    """全7言語の公式ジョブガイドからアクション・ロールアクション・共通・ルールバフ用語を収集する。"""
    import i18n

    term_rows: list[list[str]] = []
    report: dict[str, list[str]] = {"tw_unconfirmed": [], "ko_mismatch": [], "cn_mismatch": [], "tw_mismatch": []}

    # 既存 terms.md の日本語→既存行をチェックし、重複追加を避ける（キー・日本語どちらでも重複しないように）
    found_terms = ledger.find_table(i18n.TERMS_MD, i18n.TERM_COLS)
    existing_keys = {c[0] for c in found_terms[0]} if found_terms else set()
    existing_ja = {c[1] for c in found_terms[0]} if found_terms else set()
    seen_keys = set(existing_keys)
    seen_ja = set(existing_ja)

    def add_term(key: str, ja: str, vals: dict[str, str], src: str) -> None:
        if not ja or key in seen_keys or ja in seen_ja:
            return
        seen_keys.add(key)
        seen_ja.add(ja)
        term_rows.append([key, ja, vals["en"], vals["de"], vals["fr"], vals["ko"], vals["zh-hans"], vals["zh-hant"], src])

    # ルール固有バフ: 不退転 / 雪精の祝福
    add_term(
        "term-不退転",
        "不退転",
        {
            "en": "Sheer Will",
            "de": "Fest entschlossen",
            "fr": "Détermination",
            "ko": "불퇴전",
            "zh-hans": "坚定不移",
            "zh-hant": "堅定不移",
        },
        (
            "en: https://na.finalfantasyxiv.com/lodestone/playguide/contentsguide/frontline/1/; "
            "de: https://de.finalfantasyxiv.com/lodestone/playguide/contentsguide/frontline/1/; "
            "fr: https://fr.finalfantasyxiv.com/lodestone/playguide/contentsguide/frontline/1/; "
            "ko: https://guide.ff14.co.kr/pvp/sub04_1; "
            "zh-hans: https://actff1.web.sdo.com/project/160810event/page4_1.html; "
            "zh-hant: https://www.ffxiv.com.tw/web/intro/guide/pvpguide/pvp_page04_1.html"
        ),
    )
    add_term(
        "term-雪精の祝福",
        "雪精の祝福",
        {
            "en": "Blessed Blast",
            "de": "Frostiger Segen",
            "fr": "Bénédiction des neiges",
            "ko": "눈의 정령의 축복",
            "zh-hans": "雪精的祝福",
            "zh-hant": "雪精的祝福",
        },
        (
            "en: https://na.finalfantasyxiv.com/lodestone/playguide/contentsguide/frontline/6/; "
            "de: https://de.finalfantasyxiv.com/lodestone/playguide/contentsguide/frontline/6/; "
            "fr: https://fr.finalfantasyxiv.com/lodestone/playguide/contentsguide/frontline/6/; "
            "ko: https://guide.ff14.co.kr/pvp/sub04_5; "
            "zh-hans: https://actff1.web.sdo.com/project/160810event/page4_5.html; "
            "zh-hant: 未確認（自動翻訳）"
        ),
    )

    for code, slug, kid, _, _, _ in JOBS:
        jp_acts = _parse_lodestone_actions(_fetch(f"https://jp.finalfantasyxiv.com/jobguide/{slug}/"))
        en_acts = _parse_lodestone_actions(_fetch(f"https://na.finalfantasyxiv.com/jobguide/{slug}/"))
        de_acts = _parse_lodestone_actions(_fetch(f"https://de.finalfantasyxiv.com/jobguide/{slug}/"))
        fr_acts = _parse_lodestone_actions(_fetch(f"https://fr.finalfantasyxiv.com/jobguide/{slug}/"))
        tw_raw = _fetch(f"https://www.ffxiv.com.tw/web/intro/guide/battle/{slug}/")
        tw_acts = _parse_lodestone_actions(tw_raw)
        ko_sec = _parse_ko_pvp(_fetch(f"https://guide.ff14.co.kr/job/{slug}/{kid}?type=P"))
        cn_sec = _parse_cn_pvp(_fetch(f"https://actff1.web.sdo.com/project/20190917jobguid/dateconfig/{slug}.js"))

        en_map = {d: n for d, n, _ in en_acts}
        de_map = {d: n for d, n, _ in de_acts}
        fr_map = {d: n for d, n, _ in fr_acts}
        tw_map = {d: n for d, n, _ in tw_acts}

        # MNK 台湾版は 7.2 の鬥氣彈（08）が残っているため 1 つずらす
        tw_mnk_shift = code == "MNK" and len([x for x in tw_acts if x[0].startswith("pvp_action__")]) == 14
        # KO SCH の 중복 행 제거
        ko_act_list = list(dict.fromkeys(ko_sec["act"])) if code == "SCH" and len(ko_sec["act"]) == 11 else ko_sec["act"]
        # CN: 余剰行があるジョブは pvpactionNN.png の番号で引くか、なければ末尾一致を避けつつ先頭からの対応を使う
        cn_act_by_num: dict[int, str] = {}
        for cname, cico in cn_sec["act"]:
            mm = re.search(r"pvpaction(\d+)\.png", cico)
            if mm:
                cn_act_by_num[int(mm.group(1))] = cname

        # 日本語セクション別リスト
        jp_only = [(d, n) for d, n, _ in jp_acts if d.startswith("pvp_action__")]
        jp_lb = [(d, n) for d, n, _ in jp_acts if d.startswith("pvplimitbreakaction_")]
        jp_cmn = [(d, n) for d, n, _ in jp_acts if d.startswith("pvpcommmononlyaction_")]
        jp_role = [(d, n) for d, n, _ in jp_acts if d.startswith("pvproleaction_")]

        if len(ko_act_list) != len(jp_only):
            report["ko_mismatch"].append(f"{code}: ko={len(ko_act_list)} jp={len(jp_only)}")
        if len(cn_sec["act"]) != len(jp_only):
            report["cn_mismatch"].append(f"{code}: cn={len(cn_sec['act'])} jp={len(jp_only)}")
        tw_only_cnt = len([x for x in tw_acts if x[0].startswith("pvp_action__")])
        if tw_only_cnt != len(jp_only) and not tw_mnk_shift:
            report["tw_mismatch"].append(f"{code}: tw={tw_only_cnt} jp={len(jp_only)}")

        def src_line(tw_ok: bool, _slug: str = slug, _kid: int = kid) -> str:
            return "; ".join([
                f"en: https://na.finalfantasyxiv.com/jobguide/{_slug}/",
                f"de: https://de.finalfantasyxiv.com/jobguide/{_slug}/",
                f"fr: https://fr.finalfantasyxiv.com/jobguide/{_slug}/",
                f"ko: https://guide.ff14.co.kr/job/{_slug}/{_kid}?type=P",
                f"zh-hans: {CN_JOB_UI.format(_slug)}",
                f"zh-hant: https://www.ffxiv.com.tw/web/intro/guide/battle/{_slug}/" if tw_ok else "zh-hant: 未確認（自動翻訳）",
            ])

        for idx, (dom_id, ja_name) in enumerate(jp_only):
            tag = _short_act_tag(dom_id)
            num = int(dom_id.removeprefix("pvp_action__"))
            en_v = en_map.get(dom_id, ja_name)
            de_v = de_map.get(dom_id, en_v)
            fr_v = fr_map.get(dom_id, en_v)
            ko_v = ko_act_list[idx] if idx < len(ko_act_list) else en_v
            if len(cn_sec["act"]) == len(jp_only):
                cn_v = cn_sec["act"][idx][0]
            else:
                cn_v = cn_act_by_num.get(num, cn_sec["act"][idx][0] if idx < len(cn_sec["act"]) else ja_name)
            if tw_mnk_shift:
                tw_dom = f"pvp_action__{num + (1 if num >= 8 else 0):02d}"
            else:
                tw_dom = dom_id
            tw_v = tw_map.get(tw_dom, "")
            tw_ok = bool(tw_v)
            if not tw_ok:
                tw_v = cn_v
                report["tw_unconfirmed"].append(f"{code}-{tag} ({ja_name})")
            add_term(f"act-{code}-{tag}", ja_name, {"en": en_v, "de": de_v, "fr": fr_v, "ko": ko_v, "zh-hans": cn_v, "zh-hant": tw_v}, src_line(tw_ok))

        for idx, (dom_id, ja_name) in enumerate(jp_lb):
            tag = _short_act_tag(dom_id)
            en_v = en_map.get(dom_id, ja_name)
            de_v = de_map.get(dom_id, en_v)
            fr_v = fr_map.get(dom_id, en_v)
            ko_v = ko_sec["lb"][idx] if idx < len(ko_sec["lb"]) else en_v
            cn_v = cn_sec["lb"][idx][0] if idx < len(cn_sec["lb"]) else ja_name
            tw_v = tw_map.get(dom_id, "")
            tw_ok = bool(tw_v)
            if not tw_ok:
                tw_v = cn_v
                report["tw_unconfirmed"].append(f"{code}-{tag} ({ja_name})")
            add_term(f"act-{code}-{tag}", ja_name, {"en": en_v, "de": de_v, "fr": fr_v, "ko": ko_v, "zh-hans": cn_v, "zh-hant": tw_v}, src_line(tw_ok))

        # 共通アクション（防御）は PLD から1回だけ登録
        if code == "PLD":
            for idx, (dom_id, ja_name) in enumerate(jp_cmn):
                if ja_name != "防御":
                    continue
                tag = "GUARD"
                tw_v = tw_map.get(dom_id, "") or ("防禦" if "防禦" in tw_raw else "")
                cn_v = cn_sec["cmn"][idx][0] if idx < len(cn_sec["cmn"]) else ja_name
                ko_v = ko_sec["cmn"][idx] if idx < len(ko_sec["cmn"]) else "방어"
                add_term(
                    f"cmnact-PLD-{tag}",
                    ja_name,
                    {
                        "en": en_map.get(dom_id, "Guard"),
                        "de": de_map.get(dom_id, "Wachen"),
                        "fr": fr_map.get(dom_id, "Garde"),
                        "ko": ko_v,
                        "zh-hans": cn_v,
                        "zh-hant": tw_v or cn_v,
                    },
                    src_line(bool(tw_v)),
                )

        # ロールアクション（各ロール代表ジョブから1回だけ登録）
        if code in {r[2] for r in ROLE_REP}:
            for idx, (dom_id, ja_name) in enumerate(jp_role):
                slug_info = ROLE_SLUGS.get(ja_name)
                if not slug_info:
                    continue
                rslug, _ = slug_info
                cn_v = cn_sec["role"][idx][0] if idx < len(cn_sec["role"]) else ja_name
                ko_v = ko_sec["role"][idx] if idx < len(ko_sec["role"]) else ja_name
                tw_v = tw_map.get(dom_id, "")
                tw_ok = bool(tw_v)
                if not tw_ok:
                    tw_v = cn_v
                    report["tw_unconfirmed"].append(f"ROLE-{rslug} ({ja_name})")
                add_term(
                    f"roleact-{code}-{rslug}",
                    ja_name,
                    {
                        "en": en_map.get(dom_id, ja_name),
                        "de": de_map.get(dom_id, ja_name),
                        "fr": fr_map.get(dom_id, ja_name),
                        "ko": ko_v,
                        "zh-hans": cn_v,
                        "zh-hant": tw_v,
                    },
                    src_line(tw_ok),
                )

    return term_rows, report


def _update_terms_md(new_rows: list[list[str]]) -> int:
    import i18n

    if not new_rows:
        return 0
    i18n.write_rows(i18n.TERMS_MD, i18n.TERM_COLS, new_rows)
    i18n.reload()
    return len(new_rows)


def main() -> int:
    # 先に全ページを並列キャッシュ（2回目以降はキャッシュ読み取りのみ）
    urls = [PVP_SYS_URL]
    for _, slug, kid, _, _, _ in JOBS:
        for host in ("jp", "na", "de", "fr"):
            urls.append(f"https://{host}.finalfantasyxiv.com/jobguide/{slug}/")
        urls.append(f"https://guide.ff14.co.kr/job/{slug}/{kid}?type=P")
        urls.append(f"https://actff1.web.sdo.com/project/20190917jobguid/dateconfig/{slug}.js")
        urls.append(f"https://www.ffxiv.com.tw/web/intro/guide/battle/{slug}/")
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(_fetch, urls))

    # 1) sim_system.md
    sys_html = _fetch(PVP_SYS_URL)
    sys_rows = extract_pvp_system(sys_html)

    # 共通「防御」
    pld_html = _fetch("https://jp.finalfantasyxiv.com/jobguide/paladin/")
    for dom_id, nm, ct in _parse_lodestone_actions(pld_html):
        if dom_id.startswith("pvpcommmononlyaction_") and nm == "防御":
            m = re.search(r"受けるダメージを(\d+)%軽減", _to_ascii_num(ct))
            if m:
                sys_rows.append(
                    _row_dict(
                        "SIM-CMN-GUARD-MIT",
                        "共通アクション",
                        "防御 被ダメージ軽減",
                        m.group(1),
                        "%",
                        "共通アクション「防御」効果中",
                        "公式",
                        "OF-JOB-PLD",
                        "記録なし",
                        f"{PATCH} ✔公式",
                        "○",
                        "",
                        _quote_for("防御 … 自身が受けるダメージを99％軽減させる"),
                    )
                )

    role_rows_by_job: dict[str, list[dict[str, str]]] = {}
    for _, role_label, rep_job, rep_slug in ROLE_REP:
        rhtml = _fetch(f"https://jp.finalfantasyxiv.com/jobguide/{rep_slug}/")
        rrows = extract_role_actions(rhtml, rep_job=rep_job, role_label=role_label)
        role_rows_by_job[rep_job] = rrows
        sys_rows.extend(rrows)

    calc_rows = _calc_rule_rows()
    sys_rows.extend(calc_rows)
    _write_ledger_md(ledger.LEDGER_DIR / "sim_system.md", "ダメージ計算（共通・システム）", sys_rows)

    # OF-GUIDE-PVP-SYS.md
    pvp_sys_excerpts = [f"- （{r['ID']}）「{r['quote']}」" for r in sys_rows if r["出典"] == "OF-GUIDE-PVP-SYS" and r["quote"]]
    _write_official_excerpt(
        ledger.DATA / "official" / "OF-GUIDE-PVP-SYS.md",
        "プレイガイド PvPガイド（システム）",
        "OF-GUIDE-PVP-SYS",
        PVP_SYS_URL,
        "公式ガイド",
        pvp_sys_excerpts,
    )

    # 2) ロール別 5 台帳 + OF-JOB-*.md 抜粋追記
    by_ledger: dict[str, list[dict[str, str]]] = {
        "sim_tank": [],
        "sim_healer": [],
        "sim_melee": [],
        "sim_ranged": [],
        "sim_caster": [],
    }
    ledger_titles = {
        "sim_tank": "ダメージ計算（タンク）",
        "sim_healer": "ダメージ計算（ヒーラー）",
        "sim_melee": "ダメージ計算（近接物理DPS）",
        "sim_ranged": "ダメージ計算（遠隔物理DPS）",
        "sim_caster": "ダメージ計算（遠隔魔法DPS）",
    }
    for code, slug, _, lkey, _, pfx in JOBS:
        jhtml = _fetch(f"https://jp.finalfantasyxiv.com/jobguide/{slug}/")
        jrows = extract_job_pvp_actions(code, jhtml, prefix=pfx)
        by_ledger[lkey].extend(jrows)
        extra_role = list(role_rows_by_job.get(code, []))
        if code == "PLD":
            extra_role.extend([r for r in sys_rows if r["ID"] == "SIM-CMN-GUARD-MIT"])
        _append_job_official_excerpt(code, jrows, extra_role)

    for lkey, rows in by_ledger.items():
        _write_ledger_md(ledger.LEDGER_DIR / f"{lkey}.md", ledger_titles[lkey], rows)

    # 3) 出典・確認リスト・暫定判定記録
    _update_sources_and_checks()
    for r in calc_rows:
        ledger.record_judgment(
            r["ID"],
            "○",
            r["値"],
            TODAY,
            "ユーザー指示による暫定採用（2026-12-26 試作公開・実測後に再判定）",
        )

    # 4) 公式 PvP アイコン PNG をダウンロードし assets/img/SOURCES.tsv を更新
    icon_targets: list[tuple[str, str]] = []
    for code, slug, _, _, _, _ in JOBS:
        jhtml = _fetch(f"https://jp.finalfantasyxiv.com/jobguide/{slug}/")
        icons = _parse_lodestone_icons(jhtml)
        for dom_id, (act_name, url) in icons.items():
            if dom_id.startswith(("pvp_action__", "pvplimitbreakaction_")):
                icon_targets.append((f"{code}-{_short_act_tag(dom_id)}.png", url))
            elif code == "PLD" and dom_id == "pvpcommmononlyaction_04":
                icon_targets.append(("CMN-GUARD.png", url))
            elif dom_id.startswith("pvproleaction_") and act_name in ROLE_SLUGS:
                rslug, _ = ROLE_SLUGS[act_name]
                icon_targets.append((f"ROLE-{rslug}.png", url))
    icons_saved = download_pvp_icons(icon_targets)

    # 5) 7言語公式用語表
    term_rows, report = _collect_7lang_terms()
    added_terms = _update_terms_md(term_rows)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"sim_system={len(sys_rows)}, "
        + ", ".join(f"{k}={len(v)}" for k, v in by_ledger.items())
        + f", icons={icons_saved}, terms_added={added_terms}"
    )
    print("report:", json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
