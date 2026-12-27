"""フロントライン与ダメージシミュレータ（データ整形・基準計算・HTML/JS 生成）。

守ること（AGENTS.md 規約1〜3、frontline-maintenance スキル）:
- ゲームの数値（最大HP・ジョブ補正・戦意高揚・不退転・雪精の祝福・威力・倍率・軽減・バリア・計算規則）は
  すべて値台帳（data/ledger/*.md）から build.Data 経由で読む。ここにゲームの数値を書かない。
- Python の基準計算（calc_hit / calc_combo）と埋め込み JS の計算は同一仕様・同一端数処理とする。
- 初期表示 HTML の数値はすべて data-src か data-ui を持つ要素に出す。
- 台湾版（zh-hant）は 7.5 未実装のため演習戦固有の「雪精の祝福」（TRI-SNOW-BARRIER-PCT）を出さない。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal

import build
import i18n
from i18n import F, H, L

DEFAULT_ATT_JOB = "DRG"
DEFAULT_DEF_JOB = "WHM"
ACTIONS_PER_TAB = 7  # wide 1920×912・24px 下限で1画面に収める1タブあたりの最大行数（画面の都合）
COMBO_PER_PAGE = 5  # wide の右カラムに収めるコンボ表示の1ページ件数（画面の都合）

ROLE_LEDGER_MAP: dict[str, tuple[str, str, str]] = {
    "タンク": ("sim_tank", "ATNK", "PLD"),
    "ヒーラー": ("sim_healer", "AHLR", "WHM"),
    "近接物理DPS": ("sim_melee", "AMEL", "MNK"),
    "遠隔物理DPS": ("sim_ranged", "ARNG", "BRD"),
    "遠隔魔法DPS": ("sim_caster", "ACST", "BLM"),
}

ROLE_OFFENSIVE_ACTIONS: dict[str, list[tuple[str, str, str]]] = {
    "タンク": [
        ("RAMPAGE", "ランページ", "PLD"),
        ("FULLSWING", "フルスイング", "PLD"),
    ],
    "ヒーラー": [
        ("DIABROSIS", "ディアブロシス", "WHM"),
    ],
    "近接物理DPS": [
        ("SMITE", "スマイト", "MNK"),
    ],
    "遠隔物理DPS": [
        ("EAGLEEYE", "イーグルアイ", "BRD"),
    ],
    "遠隔魔法DPS": [
        ("COMET", "コメット", "BLM"),
        ("PHANTOMDART", "ファントムダート", "BLM"),
    ],
}

# 味方から他ジョブへ付与できる主要与ダメバフ（アクションタグ → 自職専用でなく味方シナジー扱い）
ALLY_DMGUP_ACTIONS: set[tuple[str, str]] = {
    ("SCH", "A06"),  # 疾風怒濤の計 (+10%)
    ("AST", "LB01"),  # 星河一天 (+30%)
    ("BRD", "A02"),  # エイペックスアロー (+5%)
    ("BRD", "LB01"),  # 英雄のファンタジア (+10%)
    ("DNC", "A11"),  # 剣の舞い (+10%)
    ("DNC", "A12"),  # 暁の舞い (+10%)
    ("RDM", "A04"),  # エンボルデン (+8%)
    ("PCT", "A25"),  # スタープリズム (+10%)
}

# 味方から付与できる軽減
ALLY_MIT_ACTIONS: set[tuple[str, str]] = {
    ("PLD", "LB01"),  # ファランクス (-33%)
    ("GNB", "A10"),  # ハート・オブ・コランダム (-10%)
    ("WHM", "A06"),  # セラフストライク / プロテス (-10%)
    ("SCH", "A02"),  # 鼓舞激励の策 (-10%)
    ("AST", "A08"),  # クラウンレディ (-10%)
    ("BRD", "A06"),  # 時神のピーアン (-25%)
    ("DNC", "A05"),  # 扇の舞い (-20%)
    ("SMN", "A06"),  # 守りの光 (-25%)
    ("RDM", "A04"),  # エンボルデン (-8%)
    ("PCT", "LB01"),  # ウォール・オブ・ファット (-25%)
}

# 味方から付与できるバリア
ALLY_BARRIER_ACTIONS: set[tuple[str, str]] = {
    ("DRK", "A07"),  # ブラックナイト
    ("WHM", "A04"),  # アクアヴェール
    ("SCH", "A02"),  # 鼓舞激励の策
    ("SCH", "A09"),  # アクセッション
    ("SCH", "A10"),  # セラフィックヴェール
    ("AST", "A02"),  # アスペクト・ベネフィク
    ("SGE", "A03"),  # プネウマ
    ("SGE", "A08"),  # エウクラシア・ドシスIII
    ("MNK", "A11"),  # 抜重歩法
    ("MCH", "A06"),  # オートタレット・ビショップ
    ("MCH", "A13"),  # エーテルモーター
    ("DNC", "A13"),  # 刃の舞い【終】
    ("SMN", "A06"),  # 守りの光
    ("PCT", "A24"),  # テンペラグラッサ
}

ActionClass = Literal["ws", "magic", "ability", "lb"]
RangeShape = Literal["single", "circle", "cone", "line", "cross"]

# 単発消費型の自己バフ（ID -> 対象アクション分類）
ONE_SHOT_SELF_BUFFS: dict[str, ActionClass] = {
    "BUFF-MNK-A09": "ws",  # 鳳凰の舞（紅蓮の神髄 +50%・次WS1回）
    "BUFF-RDM-A06": "magic",  # デプラスマン（次魔法1回 +15%）
}

# 単体命中対象に付与する自己→対象限定バフ（コンボ中の途中付与で周囲の範囲対象へ漏らさない）
TARGET_SCOPED_SINGLE_ATT_BUFFS: set[str] = {
    "BUFF-RDM-A05",  # コル・ア・コル（モノマキー +15%）
    "BUFF-SAM-A07",  # 峰打ち（崩し［弱］ +15%）
}

# 排他グループ（同時に付与されない同系バフ/デバフ/バリア）
EXCL_GROUPS: dict[str, str] = {
    "BUFF-SAM-A06": "sam_kuzushi",  # 崩し +25%
    "BUFF-SAM-A07": "sam_kuzushi",  # 崩し［弱］ +15%
    "BUFF-DNC-A11": "dnc_saber",  # 剣の舞い +10%
    "BUFF-DNC-A12": "dnc_saber",  # 暁の舞い +10%
    "VULN-GNB-LB01": "gnb_shrapnel",  # 連続剣 +5%
    "VULN-GNB-LB01-MAX": "gnb_shrapnel",  # 連続剣 最大 +25%
    "BAR-WHM-A04": "whm_aquaveil",  # アクアヴェール
    "BAR-WHM-A04-CLEANSE": "whm_aquaveil",  # アクアヴェール（解除2倍）
    "BAR-SCH-A02": "sch_adloquium",  # 鼓舞激励の策
    "BAR-SCH-A02-RECIT": "sch_adloquium",  # 鼓舞激励の策（秘策2倍）
    "BAR-DNC-A13": "dnc_ovation_bar",  # 刃の舞い【終】
    "BAR-DNC-A13-CLOSE": "dnc_ovation_bar",  # 刃の舞い【終】（至近2倍）
}

# 攻撃一覧には載せず、バフ/追撃のみとして扱うアクション
BUFF_ONLY_ACTIONS: set[tuple[str, str]] = {
    ("NIN", "A07"),  # 分身の術（EXTRA-NIN-A07 + BAR-NIN-A07）
    ("BLM", "A17"),  # リース・オブ・ファイア（EXTRA-BLM-A17）
    ("SAM", "A06"),  # 必殺剣・地天（反撃専用: BUFF-SAM-A06 + MIT-SAM-A06 のみ保持）
    ("BLM", "A18"),  # リース・オブ・アイス（反撃専用: MIT-BLM-A18 のみ保持）
}

# LB 発動後に派生する攻撃アクション（LB・ロールタブへ分類、元のアクション分類 acls は保持）
LB_DERIVED_ACTIONS: set[tuple[str, str]] = {
    ("PLD", "A14"), ("PLD", "A15"), ("PLD", "A16"),  # ファランクス派生
    ("WAR", "A09"), ("WAR", "A13"),                  # 原初の怒号（原初の解放）派生
    ("DRK", "A13"),                                  # イーブンタイド派生
    ("SCH", "A08"),                                  # セラフィズム派生
    ("AST", "A12"),                                  # 星河一天派生
    ("RPR", "A11"), ("RPR", "A12"), ("RPR", "A13"), ("RPR", "A16"), ("RPR", "A17"),  # レムール・テネブレー派生
    ("VPR", "A13"), ("VPR", "A14"), ("VPR", "A15"), ("VPR", "A16"), ("VPR", "A18"),  # 大空喰らう蛇（祖霊降ろし）派生
    ("VPR", "A24"), ("VPR", "A25"), ("VPR", "A26"), ("VPR", "A27"),                  # 祖霊の蛇
    ("BRD", "A09"),                                  # 英雄のファンタジア派生
    ("BLM", "A12"), ("BLM", "A16"), ("BLM", "A19"), ("BLM", "A20"),  # ソウルレゾナンス／エレメントスター派生
    ("SMN", "A08"), ("SMN", "A09"), ("SMN", "A11"), ("SMN", "A12"), ("SMN", "A13"), ("SMN", "A14"),  # サモン・バハムート／フェニックス派生
    ("PCT", "A25"),                                  # ウォール・オブ・ファット派生
}

# 戦士の原初の解放で威力が上がるアクション
WAR_RELEASE_ACTIONS: tuple[str, ...] = ("WAR-A04", "WAR-A10", "WAR-A11", "WAR-A12")

# ロールアクション対象制限（所有者ロール・適用範囲）
ROLE_MOD_SCOPES: dict[str, tuple[str, Literal["role", "role_ally"]]] = {
    "ROLE-BLOODBATH": ("近接物理DPS", "role"),
    "ROLE-RAMPART": ("タンク", "role"),
    "ROLE-BRAVE-DMG": ("遠隔物理DPS", "role_ally"),
    "ROLE-BRAVE-MIT": ("遠隔物理DPS", "role_ally"),
    "ROLE-STONESKIN2": ("ヒーラー", "role_ally"),
}

GuardState = Literal["none", "active", "halved"]
GuardEffect = Literal["none", "ignore", "break_before", "break_after", "halve"]
AttackType = Literal["", "physical", "magic"]
TargetScope = Literal["single", "aoe"]
ActionKind = Literal["potency", "fixed_hp_pct", "exec_below_pct", "wildfire", "compile", "none"]
ModKind = Literal["dmgup", "dmgdown", "mit", "vuln", "maxhpup", "barrier_pot", "barrier_pct", "barrier_flat", "extra"]
ModScope = Literal["self", "ally", "role", "role_ally", "debuff"]
Verdict = Literal["guaranteed_ko", "median_ko", "high_roll_ko", "survives"]


@dataclass
class CalcRules:
    potency_per_dmg: float
    variance_pct: float
    fl_mod_combine: str
    buff_combine: str
    guard_half_mode: str
    rounding: str
    barrier_potency: float
    barrier_bh_apply: bool
    sheltron_bh_apply: bool
    sheer_will_combine: str
    guard_mit_pct: float
    sheer_will_mult: float
    snow_barrier_pct: float | None  # zh-hant では None
    bh_eff_pct: list[float]  # index 0..5 (0=0.0)
    src_ids: dict[str, str]
    dot_tick_sec: float = 3.0


@dataclass
class JobSpec:
    code: str
    role: str
    prefix: str
    name: str
    max_hp: int
    dmg_mod_pct: float
    taken_mod_pct: float
    src_hp: str
    src_dmg: str
    src_taken: str


@dataclass
class ModSpec:
    id: str
    name: str
    kind: ModKind
    value: float
    src_id: str
    owner_job: str | None = None
    owner_role: str | None = None
    scope: ModScope = "self"
    one_shot: bool = False
    one_shot_cls: ActionClass | Literal[""] = ""
    combo_only: bool = False
    excl_group: str | None = None
    icon: str = ""
    extra_pot: float = 0.0
    extra_stacks: int = 0
    extra_half_actions: tuple[str, ...] = ()
    extra_half_mult: float = 1.0
    extra_guard_ignore: bool = False
    extra_atype: AttackType = ""
    extra_acls: ActionClass | Literal[""] = ""
    extra_aoe: bool = False
    extra_shape: RangeShape = "single"
    extra_radius: int = 0
    extra_shape_srcs: tuple[str, ...] = ()


@dataclass
class VariantSpec:
    key: str
    label: str
    kind: ActionKind
    potency: float
    hits: list[float] = field(default_factory=list)
    exec_pct: float = 0.0
    src_ids: list[str] = field(default_factory=list)
    on_hit_def_vuln_override: str | None = None
    wf_hits: int = 1
    fixed_count: int = 0
    prog_vuln_step: float = 0.0
    prog_vuln_max: int = 0
    acclaim: int = -1
    compile_pct: float = 0.0
    is_close: bool = False
    close_mult: float = 1.0
    sets_pressure_point: bool = False
    auto_kuzushi: bool = False
    kuzushi_pct: float = 0.0
    scale_mode: str = ""
    scale_min_pot: float = 0.0
    scale_max_pot: float = 0.0
    scale_thr: float = 50.0
    flat_bonus: float = 0.0
    dot_pot: float = 0.0
    dot_ticks: int = 0
    snapshot_oneshot: bool = False


@dataclass
class ActionSpec:
    id: str
    job: str  # ジョブコード or "ROLE-<role>"
    name: str
    category: Literal["normal", "lb", "role"]
    guard_effect: GuardEffect
    variants: list[VariantSpec]
    src_ids: list[str]
    atype: AttackType = ""
    acls: ActionClass = "ability"
    icon: str = ""
    on_hit_att_buff: str | None = None
    on_hit_def_vuln: str | None = None
    removes_att_buff: str | None = None
    scope: TargetScope = "single"
    scope_src: str = ""
    shape: RangeShape = "single"
    radius: int = 0
    radius_src: str = ""
    inner_radius: int = 0
    inner_radius_src: str = ""
    var_hint: str = ""


@dataclass
class SimSpec:
    lang: str
    snow_enabled: bool
    calc: CalcRules
    jobs: dict[str, JobSpec]
    job_order: list[str]
    actions: dict[str, ActionSpec]
    job_actions: dict[str, list[str]]
    mods: dict[str, ModSpec]
    role_actions: dict[str, list[str]]
    mnk_pp_pot: float = 0.0
    mnk_pp_src: str = ""
    gnb_vuln_step: float = 0.0
    gnb_vuln_max: int = 0
    gnb_vuln_src: str = ""
    mch_wf_max_hits: int = 4
    dnc_max_acclaim: int = 4


@dataclass
class AttackerState:
    job: str
    battle_high: int = 0
    sheer_will: bool = False
    buffs: tuple[str, ...] = ()
    att_debuffs: tuple[str, ...] = ()


@dataclass
class DefenderState:
    job: str
    battle_high: int = 0
    guard: GuardState = "none"
    snow_blessing: bool = False
    mits: tuple[str, ...] = ()
    barriers: tuple[str, ...] = ()
    target_debuffs: tuple[str, ...] = ()
    max_hp_up: bool = False


@dataclass
class ComboStep:
    action_id: str
    variant: str = "base"


@dataclass
class SimUrlState:
    att: AttackerState
    dfn: DefenderState
    steps: list[ComboStep]


@dataclass
class HitResult:
    action_id: str
    variant: str
    kind: ActionKind
    min_dmg: int
    mid_dmg: int
    max_dmg: int
    instant_ko: bool
    guard_used: GuardState
    transitions: list[str]
    src_ids: list[str]
    breakdown: dict[str, float]
    hit_count: int = 1


@dataclass
class AoeVariantResult:
    shape: str
    label: str
    total_mid: int
    pct_of_eff: float
    verdict: Verdict
    label_srcs: list[str]
    src_ids: list[str]


@dataclass
class ComboResult:
    max_hp: int
    barrier_hp: int
    effective_hp: int
    total_min: int
    total_mid: int
    total_max: int
    pct_of_max: float
    pct_of_eff: float
    rem_min: int
    rem_mid: int
    rem_max: int
    verdict: Verdict
    instant_ko: bool
    steps: list[HitResult]
    src_ids: list[str]
    aoe_variants: list[AoeVariantResult] = field(default_factory=list)


def _job_label_ja(d: build.Data, code: str) -> str:
    return d.row(f"COM-JOB-{code}-DMG").label.split(" ")[0]


def _action_ja_name(r_label: str, fallback: str) -> str:
    return r_label.rsplit(" ", 1)[0] if " " in r_label else (fallback or r_label)


def _add_unique(lst: list[str], item: str) -> None:
    if item not in lst:
        lst.append(item)


def mod_eligible(m: ModSpec, job: JobSpec) -> bool:
    if m.scope == "self":
        return m.owner_job == job.code
    if m.scope == "role":
        return m.owner_role == job.role
    return True


def _apply_excl(spec: SimSpec, items: list[str], new_id: str) -> list[str]:
    m = spec.mods.get(new_id)
    grp = m.excl_group if m else None
    if grp:
        items = [x for x in items if not (spec.mods.get(x) and spec.mods[x].excl_group == grp)]
    if new_id not in items:
        items.append(new_id)
    return items


def _atype_from_val(val: str) -> AttackType:
    if val == "物理":
        return "physical"
    if val == "魔法":
        return "magic"
    return ""


def _acls_from_row(d: build.Data, rid: str, category: str, atype: AttackType) -> ActionClass:
    if d.has(rid):
        val = d.row(rid).value
        if val == "ウェポンスキル":
            return "ws"
        if val == "魔法":
            return "magic"
        if val == "アビリティ":
            return "ability"
        if val == "リミットブレイク":
            return "lb"
    if category == "lb":
        return "lb"
    if atype == "magic":
        return "magic"
    if atype == "physical":
        return "ws"
    return "ability"


def _shape_from_val(val: str) -> RangeShape:
    if val == "単体":
        return "single"
    if val == "扇形":
        return "cone"
    if val == "直線":
        return "line"
    if val == "十字":
        return "cross"
    return "circle"


def _load_calc_rules(d: build.Data, snow_enabled: bool) -> CalcRules:
    bh_eff = [0.0] + [d.num(f"COM-BH-L{i}-EFF", "%") for i in range(1, 6)]
    fl_combine = d.row("SIM-CALC-FL-MOD-COMBINE").value
    buff_combine = d.row("SIM-CALC-BUFF-COMBINE").value
    guard_half_mode = d.row("SIM-CALC-GUARD-HALF-MODE").value
    rounding = d.row("SIM-CALC-ROUNDING").value
    barrier_bh_val = d.row("SIM-CALC-BARRIER-BH-APPLY").value
    sheltron_bh_val = d.row("SIM-CALC-SHELTRON-BH-APPLY").value
    sheer_combine = d.row("SIM-CALC-SHEER-WILL-COMBINE").value

    snow_pct: float | None = None
    src_ids = {
        "potency_per_dmg": "SIM-CALC-POTENCY-PER-DMG",
        "variance_pct": "SIM-CALC-VARIANCE-PCT",
        "fl_mod_combine": "SIM-CALC-FL-MOD-COMBINE",
        "buff_combine": "SIM-CALC-BUFF-COMBINE",
        "guard_half_mode": "SIM-CALC-GUARD-HALF-MODE",
        "rounding": "SIM-CALC-ROUNDING",
        "barrier_potency": "SIM-CALC-BARRIER-POTENCY",
        "barrier_bh_apply": "SIM-CALC-BARRIER-BH-APPLY",
        "sheltron_bh_apply": "SIM-CALC-SHELTRON-BH-APPLY",
        "sheer_will_combine": "SIM-CALC-SHEER-WILL-COMBINE",
        "guard_mit_pct": "SIM-CMN-GUARD-MIT",
        "sheer_will_mult": "SEC-SHEER-WILL-MULT",
        "dot_tick_sec": "SIM-CALC-DOT-TICK-SEC",
    }
    if snow_enabled:
        snow_pct = d.num("TRI-SNOW-BARRIER-PCT", "%（最大HPに対して）")
        src_ids["snow_barrier_pct"] = "TRI-SNOW-BARRIER-PCT"

    return CalcRules(
        potency_per_dmg=d.num("SIM-CALC-POTENCY-PER-DMG", "ダメージ/威力"),
        variance_pct=d.num("SIM-CALC-VARIANCE-PCT", "%"),
        fl_mod_combine=fl_combine,
        buff_combine=buff_combine,
        guard_half_mode=guard_half_mode,
        rounding=rounding,
        barrier_potency=d.num("SIM-CALC-BARRIER-POTENCY", "HP/回復力"),
        barrier_bh_apply=(barrier_bh_val == "適用する"),
        sheltron_bh_apply=(sheltron_bh_val == "適用する"),
        sheer_will_combine=sheer_combine,
        guard_mit_pct=d.num("SIM-CMN-GUARD-MIT", "%"),
        sheer_will_mult=d.num("SEC-SHEER-WILL-MULT", "倍"),
        snow_barrier_pct=snow_pct,
        bh_eff_pct=bh_eff,
        src_ids=src_ids,
        dot_tick_sec=d.num("SIM-CALC-DOT-TICK-SEC", "秒"),
    )


def _guard_effect_from_val(val: str) -> GuardEffect:
    if val == "防御無視":
        return "ignore"
    if val == "防御解除（命中前）":
        return "break_before"
    if val == "防御解除":
        return "break_after"
    if val == "防御効果半減":
        return "halve"
    return "none"


def load_sim_spec(d: build.Data, lang: str | None = None) -> SimSpec:
    """台帳の ○ の行だけから SimSpec を組み立てる（使用した行は d.used に記録される）。"""
    lg = lang or i18n.lang()
    snow_enabled = "triumph" in build.rules_for(lg)
    calc = _load_calc_rules(d, snow_enabled)

    jobs: dict[str, JobSpec] = {}
    job_order: list[str] = []
    for role_ja, _, codes in build.JOB_GROUPS:
        _, pfx, _ = ROLE_LEDGER_MAP[role_ja]
        for code in codes:
            job_order.append(code)
            jobs[code] = JobSpec(
                code=code,
                role=role_ja,
                prefix=pfx,
                name=L(_job_label_ja(d, code)),
                max_hp=round(d.num(f"SIM-HP-{code}", "HP")),
                dmg_mod_pct=d.num(f"COM-JOB-{code}-DMG", "%"),
                taken_mod_pct=d.num(f"COM-JOB-{code}-TAKEN", "%"),
                src_hp=f"SIM-HP-{code}",
                src_dmg=f"COM-JOB-{code}-DMG",
                src_taken=f"COM-JOB-{code}-TAKEN",
            )

    mods: dict[str, ModSpec] = {}
    actions: dict[str, ActionSpec] = {}
    job_actions: dict[str, list[str]] = {c: [] for c in job_order}
    role_actions: dict[str, list[str]] = {}

    # 1) ロールアクションのバフ/軽減/バリア/デバフを登録
    def add_role_mod(mid: str, rid: str, unit: str, kind: ModKind, scope: ModScope, icon_slug: str) -> None:
        r = d.row(rid)
        ja = _action_ja_name(r.label, mid)
        owner_role, eff_scope = ROLE_MOD_SCOPES.get(mid, (None, scope))  # type: ignore[assignment]
        mods[mid] = ModSpec(
            id=mid,
            name=L(ja),
            kind=kind,
            value=d.num(rid, unit),
            src_id=rid,
            owner_role=owner_role,
            scope=eff_scope,
            icon=f"pvp/ROLE-{icon_slug}.png",
        )

    add_role_mod("ROLE-BLOODBATH", "SIM-ROLE-BLOODBATH-DMGUP", "%", "dmgup", "role", "BLOODBATH")
    add_role_mod("ROLE-BRAVE-DMG", "SIM-ROLE-BRAVE-DMGUP", "%", "dmgup", "role_ally", "BRAVE")
    add_role_mod("ROLE-BRAVE-MIT", "SIM-ROLE-BRAVE-MIT", "%", "mit", "role_ally", "BRAVE")
    add_role_mod("ROLE-RAMPART", "SIM-ROLE-RAMPART-MIT", "%", "mit", "role", "RAMPART")
    add_role_mod("ROLE-STONESKIN2", "SIM-ROLE-STONESKIN2-BARRIER", "回復力", "barrier_pot", "role_ally", "STONESKIN2")
    add_role_mod("ROLE-RAMPAGE", "SIM-ROLE-RAMPAGE-VULN", "%", "vuln", "debuff", "RAMPAGE")
    add_role_mod("ROLE-PHANTOMDART", "SIM-ROLE-PHANTOMDART-VULN", "%", "vuln", "debuff", "PHANTOMDART")
    add_role_mod("ROLE-DULLWEAPON", "SIM-ROLE-DULLWEAPON-DMGDOWN", "%", "dmgdown", "debuff", "DULLWEAPON")

    # 2) ロールアクションの攻撃スキル
    for role_ja, rlist in ROLE_OFFENSIVE_ACTIONS.items():
        role_actions[role_ja] = []
        for rslug, ja_name, _rep in rlist:
            aid = f"ROLE-{rslug}"
            rid_prefix = f"SIM-ROLE-{rslug}"
            guard_eff: GuardEffect = "none"
            srcs: list[str] = []
            if d.has(f"{rid_prefix}-GUARD"):
                g_row = d.row(f"{rid_prefix}-GUARD")
                guard_eff = _guard_effect_from_val(g_row.value)
                srcs.append(g_row.id)
            atype: AttackType = ""
            if d.has(f"{rid_prefix}-ATYPE"):
                atype = _atype_from_val(d.row(f"{rid_prefix}-ATYPE").value)
                srcs.append(f"{rid_prefix}-ATYPE")
            variants: list[VariantSpec] = []
            var_hint = ""
            if d.has(f"{rid_prefix}-POT-MIN") and d.has(f"{rid_prefix}-POT-MAX"):
                pmin = d.num(f"{rid_prefix}-POT-MIN", "威力")
                pmax = d.num(f"{rid_prefix}-POT-MAX", "威力")
                if rslug == "SMITE" and d.has(f"{rid_prefix}-THR"):
                    thr = d.num(f"{rid_prefix}-THR", "%")
                    interp_id = "SIM-CALC-VAR-INTERP"
                    d.row(interp_id)
                    thr_id = f"{rid_prefix}-THR"
                    b_srcs = [f"{rid_prefix}-POT-MIN", f"{rid_prefix}-POT-MAX", thr_id, interp_id, *srcs]
                    span = 100.0 - thr
                    variants.append(VariantSpec("auto", L("自動"), "potency", pmin, src_ids=list(b_srcs), scale_mode="target_hp_low", scale_min_pot=pmin, scale_max_pot=pmax, scale_thr=thr))
                    variants.append(VariantSpec("min", F("HP{0}%", 100), "potency", pmin, src_ids=[f"{rid_prefix}-POT-MIN", *srcs]))
                    for hp_p in (75, 50):
                        if hp_p > thr:
                            t = (100.0 - hp_p) / span
                            variants.append(VariantSpec(f"hp{hp_p}", F("HP{0}%", hp_p), "potency", pmin + (pmax - pmin) * t, src_ids=list(b_srcs)))
                    variants.append(VariantSpec("max", F("HP{0}%↓", int(thr)), "potency", pmax, src_ids=[f"{rid_prefix}-POT-MAX", thr_id, *srcs]))
                    srcs.extend([f"{rid_prefix}-POT-MIN", f"{rid_prefix}-POT-MAX", thr_id, interp_id])
                    var_hint = F("対象の残りHPが低いほど上昇（{0}%以下で最大）", int(thr))
                else:
                    variants.append(VariantSpec("min", L("最小"), "potency", pmin, src_ids=[f"{rid_prefix}-POT-MIN", *srcs]))
                    variants.append(VariantSpec("max", L("最大"), "potency", pmax, src_ids=[f"{rid_prefix}-POT-MAX", *srcs]))
                    srcs.extend([f"{rid_prefix}-POT-MIN", f"{rid_prefix}-POT-MAX"])
            else:
                p = d.num(f"{rid_prefix}-POT", "威力")
                variants.append(VariantSpec("base", "", "potency", p, src_ids=[f"{rid_prefix}-POT", *srcs]))
                srcs.append(f"{rid_prefix}-POT")
            on_vuln = f"ROLE-{rslug}" if rslug in ("RAMPAGE", "PHANTOMDART") else None
            acls = _acls_from_row(d, f"{rid_prefix}-CLASS", "role", atype)
            sc_src = f"{rid_prefix}-SCOPE" if d.has(f"{rid_prefix}-SCOPE") else ""
            shape = _shape_from_val(d.row(sc_src).value) if sc_src else "single"
            rad_src = f"{rid_prefix}-RADIUS" if d.has(f"{rid_prefix}-RADIUS") else ""
            radius = round(d.num(rad_src, "m")) if rad_src else 0
            sc_val: TargetScope = "single" if shape == "single" else "aoe"
            actions[aid] = ActionSpec(
                id=aid,
                job=f"ROLE-{role_ja}",
                name=L(ja_name),
                category="role",
                guard_effect=guard_eff,
                variants=variants,
                src_ids=srcs,
                atype=atype,
                acls=acls,
                icon=f"pvp/ROLE-{rslug}.png",
                on_hit_def_vuln=on_vuln,
                scope=sc_val,
                scope_src=sc_src,
                shape=shape,
                radius=radius,
                radius_src=rad_src,
                var_hint=var_hint,
            )
            role_actions[role_ja].append(aid)

    # 台帳由来グローバル特殊パラメータ
    mnk_pp_pot = d.num("AMEL-MNK-A08-POT2", "威力") if d.has("AMEL-MNK-A08-POT2") else 0.0
    mnk_pp_src = "AMEL-MNK-A08-POT2" if d.has("AMEL-MNK-A08-POT2") else ""
    gnb_vuln_step = d.num("ATNK-GNB-LB01-VULN", "%") if d.has("ATNK-GNB-LB01-VULN") else 0.0
    gnb_vuln_max = round(d.num("ATNK-GNB-LB01-MAX-STACKS", "スタック")) if d.has("ATNK-GNB-LB01-MAX-STACKS") else 0
    gnb_vuln_src = "ATNK-GNB-LB01-VULN" if d.has("ATNK-GNB-LB01-VULN") else ""
    mch_wf_max_hits = round(d.num("ARNG-MCH-A05-MAX-HITS", "回")) if d.has("ARNG-MCH-A05-MAX-HITS") else 4
    dnc_max_acclaim = round(d.num("ARNG-DNC-A04-MAX-STACKS", "スタック")) if d.has("ARNG-DNC-A04-MAX-STACKS") else 4

    # 3) 全21ジョブのアクション・バフ・軽減・バリア・デバフを台帳から走査
    for code in job_order:
        jspec = jobs[code]
        pfx_job = f"{jspec.prefix}-{code}-"
        tags_order: list[str] = []
        by_tag: dict[str, list[str]] = {}
        for rid in d.rows:
            if not rid.startswith(pfx_job):
                continue
            rest = rid.removeprefix(pfx_job)
            tag = rest.split("-", 1)[0]
            if tag not in by_tag:
                by_tag[tag] = []
                tags_order.append(tag)
            by_tag[tag].append(rid)

        for tag in tags_order:
            rids = set(by_tag[tag])
            base_id = f"{pfx_job}{tag}"
            icon_path = f"pvp/{code}-{tag}.png"
            sample_row = d.row(by_tag[tag][0])
            ja_name = _action_ja_name(sample_row.label, code)
            for cand in (f"{base_id}-POT", f"{base_id}-POT-MIN", f"{base_id}-S0-POT", f"{base_id}-BARRIER", f"{base_id}-DMGUP", f"{base_id}-MIT"):
                if cand in rids:
                    ja_name = d.row(cand).label.split(" ")[0]
                    break
            loc_name = L(ja_name)

            # モディファイア登録
            att_buff_id: str | None = None
            def_vuln_id: str | None = None
            if f"{base_id}-DMGUP" in rids:
                mid = f"BUFF-{code}-{tag}"
                scope: ModScope = "ally" if (code, tag) in ALLY_DMGUP_ACTIONS else "self"
                os_cls: ActionClass | Literal[""] = ONE_SHOT_SELF_BUFFS.get(mid, "")
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="dmgup",
                    value=d.num(f"{base_id}-DMGUP", "%"),
                    src_id=f"{base_id}-DMGUP",
                    owner_job=code,
                    scope=scope,
                    one_shot=bool(os_cls),
                    one_shot_cls=os_cls,
                    excl_group=EXCL_GROUPS.get(mid),
                    icon=icon_path,
                )
                att_buff_id = mid
            if f"{base_id}-VULNSELF" in rids:
                mid = f"VSELF-{code}-{tag}"
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="vuln",
                    value=d.num(f"{base_id}-VULNSELF", "%"),
                    src_id=f"{base_id}-VULNSELF",
                    owner_job=code,
                    scope="self",
                    icon=icon_path,
                )
            if f"{base_id}-VULN" in rids:
                mid = f"VULN-{code}-{tag}"
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="vuln",
                    value=d.num(f"{base_id}-VULN", "%"),
                    src_id=f"{base_id}-VULN",
                    owner_job=code,
                    scope="debuff",
                    excl_group=EXCL_GROUPS.get(mid),
                    icon=icon_path,
                )
                if not (code == "MCH" and tag == "A11") and not (code == "GNB" and tag == "LB01"):
                    def_vuln_id = mid
                if code == "GNB" and tag == "LB01" and gnb_vuln_max > 1:
                    mid_max = f"{mid}-MAX"
                    mods[mid_max] = ModSpec(
                        id=mid_max,
                        name=f"{loc_name} ({L('最大')})",
                        kind="vuln",
                        value=gnb_vuln_step * gnb_vuln_max,
                        src_id=f"{base_id}-MAX-STACKS",
                        owner_job=code,
                        scope="debuff",
                        excl_group=EXCL_GROUPS.get(mid_max),
                        icon=icon_path,
                    )
            if f"{base_id}-DMGDOWN" in rids:
                mid = f"DD-{code}-{tag}"
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="dmgdown",
                    value=d.num(f"{base_id}-DMGDOWN", "%"),
                    src_id=f"{base_id}-DMGDOWN",
                    owner_job=code,
                    scope="debuff",
                    icon=icon_path,
                )
            if f"{base_id}-MIT" in rids:
                mid = f"MIT-{code}-{tag}"
                scope = "ally" if (code, tag) in ALLY_MIT_ACTIONS else "self"
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="mit",
                    value=d.num(f"{base_id}-MIT", "%"),
                    src_id=f"{base_id}-MIT",
                    owner_job=code,
                    scope=scope,
                    icon=icon_path,
                )
            if f"{base_id}-MAXHPUP" in rids:
                mid = f"HPUP-{code}-{tag}"
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="maxhpup",
                    value=d.num(f"{base_id}-MAXHPUP", "%"),
                    src_id=f"{base_id}-MAXHPUP",
                    owner_job=code,
                    scope="self",
                    icon=icon_path,
                )
            if f"{base_id}-BARRIER" in rids:
                mid = f"BAR-{code}-{tag}"
                scope = "ally" if (code, tag) in ALLY_BARRIER_ACTIONS else "self"
                bar_val = d.num(f"{base_id}-BARRIER", "回復力")
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="barrier_pot",
                    value=bar_val,
                    src_id=f"{base_id}-BARRIER",
                    owner_job=code,
                    scope=scope,
                    excl_group=EXCL_GROUPS.get(mid),
                    icon=icon_path,
                )
                if code == "WHM" and tag == "A04" and f"{base_id}-CLEANSE-MULT" in rids:
                    cm = d.num(f"{base_id}-CLEANSE-MULT", "倍")
                    mc = f"{mid}-CLEANSE"
                    mods[mc] = ModSpec(
                        id=mc,
                        name=f"{loc_name} ({L('解除')})",
                        kind="barrier_pot",
                        value=bar_val * cm,
                        src_id=f"{base_id}-CLEANSE-MULT",
                        owner_job=code,
                        scope=scope,
                        excl_group=EXCL_GROUPS.get(mc),
                        icon=icon_path,
                    )
                elif code == "SCH" and tag == "A02" and f"{base_id}-RECIT-MULT" in rids:
                    rm = d.num(f"{base_id}-RECIT-MULT", "倍")
                    mr = f"{mid}-RECIT"
                    mods[mr] = ModSpec(
                        id=mr,
                        name=f"{loc_name} ({L('強化')})",
                        kind="barrier_pot",
                        value=bar_val * rm,
                        src_id=f"{base_id}-RECIT-MULT",
                        owner_job=code,
                        scope=scope,
                        excl_group=EXCL_GROUPS.get(mr),
                        icon=icon_path,
                    )
                elif code == "DNC" and tag == "A13" and f"{base_id}-CLOSE-MULT" in rids:
                    cm = d.num(f"{base_id}-CLOSE-MULT", "倍")
                    mc = f"{mid}-CLOSE"
                    mods[mc] = ModSpec(
                        id=mc,
                        name=f"{loc_name} ({L('至近')})",
                        kind="barrier_pot",
                        value=bar_val * cm,
                        src_id=f"{base_id}-CLOSE-MULT",
                        owner_job=code,
                        scope=scope,
                        excl_group=EXCL_GROUPS.get(mc),
                        icon=icon_path,
                    )
            elif f"{base_id}-BARRIER-PCT" in rids:
                mid = f"BAR-{code}-{tag}"
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="barrier_pct",
                    value=d.num(f"{base_id}-BARRIER-PCT", "%（最大HPに対して）"),
                    src_id=f"{base_id}-BARRIER-PCT",
                    owner_job=code,
                    scope="self",
                    icon=icon_path,
                )
            elif f"{base_id}-BARRIER-FLAT" in rids:
                mid = f"BAR-{code}-{tag}"
                scope = "ally" if (code, tag) in ALLY_BARRIER_ACTIONS else "self"
                mods[mid] = ModSpec(
                    id=mid,
                    name=loc_name,
                    kind="barrier_flat",
                    value=d.num(f"{base_id}-BARRIER-FLAT", "HP"),
                    src_id=f"{base_id}-BARRIER-FLAT",
                    owner_job=code,
                    scope=scope,
                    icon=icon_path,
                )

            # 追撃バフ登録（忍者「分身の術」、黒魔「リース・オブ・ファイア」）
            if code == "NIN" and tag == "A07" and f"{base_id}-POT" in rids:
                ep = d.num(f"{base_id}-POT", "威力")
                es = round(d.num(f"{base_id}-STACKS", "スタック")) if f"{base_id}-STACKS" in rids else 0
                hm = d.num(f"{base_id}-HALF-MULT", "倍") if f"{base_id}-HALF-MULT" in rids else 1.0
                mods["EXTRA-NIN-A07"] = ModSpec(
                    id="EXTRA-NIN-A07",
                    name=loc_name,
                    kind="extra",
                    value=ep,
                    src_id=f"{base_id}-POT",
                    owner_job=code,
                    scope="self",
                    icon=icon_path,
                    extra_pot=ep,
                    extra_stacks=es,
                    extra_half_actions=("NIN-A04", "NIN-A09"),
                    extra_half_mult=hm,
                    extra_atype="physical",
                    extra_acls="ws",
                )
            elif code == "BLM" and tag == "A17" and f"{base_id}-POT" in rids:
                ep = d.num(f"{base_id}-POT", "威力")
                w_sc_src = f"{base_id}-SCOPE" if f"{base_id}-SCOPE" in rids else ""
                w_shape = _shape_from_val(d.row(w_sc_src).value) if w_sc_src else "single"
                w_rad_src = f"{base_id}-RADIUS" if f"{base_id}-RADIUS" in rids else ""
                w_rad = round(d.num(w_rad_src, "m")) if w_rad_src else 0
                mods["EXTRA-BLM-A17"] = ModSpec(
                    id="EXTRA-BLM-A17",
                    name=loc_name,
                    kind="extra",
                    value=ep,
                    src_id=f"{base_id}-POT",
                    owner_job=code,
                    scope="self",
                    icon=icon_path,
                    extra_pot=ep,
                    extra_stacks=0,
                    extra_guard_ignore=True,
                    extra_atype="magic",
                    extra_acls="magic",
                    extra_aoe=(w_shape != "single"),
                    extra_shape=w_shape,
                    extra_radius=w_rad,
                    extra_shape_srcs=tuple(s for s in (w_sc_src, w_rad_src) if s),
                )

            # バフ・追撃専用アクションは攻撃一覧に載せない
            if (code, tag) in BUFF_ONLY_ACTIONS:
                continue

            # 攻撃アクション登録（特殊非ダメージ: SCH-A04 展開戦術、SCH-A05 連環計、PLD-A08 ホーリーシェルトロン爆破、WAR-LB01 原初の怒号）
            is_sch_deploy = code == "SCH" and tag == "A04"
            is_sch_stratagem = code == "SCH" and tag == "A05"
            is_pld_sheltron = code == "PLD" and tag == "A08" and f"{base_id}-BURST-PCT" in rids
            is_war_lb = code == "WAR" and tag == "LB01"
            has_pot = any(k in rids for k in (f"{base_id}-POT", f"{base_id}-POT-MIN", f"{base_id}-S0-POT"))
            if not (has_pot or is_sch_deploy or is_sch_stratagem or is_pld_sheltron or is_war_lb):
                continue

            guard_eff: GuardEffect = "none"
            act_srcs: list[str] = []
            if f"{base_id}-GUARD" in rids:
                g_row = d.row(f"{base_id}-GUARD")
                guard_eff = _guard_effect_from_val(g_row.value)
                act_srcs.append(g_row.id)
            atype: AttackType = ""
            if f"{base_id}-ATYPE" in rids:
                atype = _atype_from_val(d.row(f"{base_id}-ATYPE").value)
                act_srcs.append(f"{base_id}-ATYPE")

            variants: list[VariantSpec] = []
            var_hint = ""
            if is_sch_deploy:
                variants.append(VariantSpec("base", "", "none", 0.0, src_ids=[f"{base_id}-SCOPE", *act_srcs], wf_hits=0))
            elif is_sch_stratagem:
                variants.append(VariantSpec("base", "", "none", 0.0, src_ids=[f"{base_id}-VULN", *act_srcs], wf_hits=0))
                act_srcs.append(f"{base_id}-VULN")
            elif is_war_lb:
                variants.append(VariantSpec("base", "", "none", 0.0, src_ids=[f"{base_id}-SCOPE", f"{base_id}-RADIUS", *act_srcs], wf_hits=0))
            elif is_pld_sheltron:
                bar_v = d.num(f"{base_id}-BARRIER", "回復力")
                bpct = d.num(f"{base_id}-BURST-PCT", "%")
                full_pot = bar_v * bpct / 100.0
                b_srcs = [f"{base_id}-BARRIER", f"{base_id}-BURST-PCT", *act_srcs]
                variants.append(VariantSpec("full", "100%", "potency", full_pot, src_ids=list(b_srcs)))
                variants.append(VariantSpec("p75", "75%", "potency", full_pot * 0.75, src_ids=list(b_srcs)))
                variants.append(VariantSpec("half", "50%", "potency", full_pot * 0.5, src_ids=list(b_srcs)))
                variants.append(VariantSpec("p25", "25%", "potency", full_pot * 0.25, src_ids=list(b_srcs)))
                act_srcs.extend([f"{base_id}-BARRIER", f"{base_id}-BURST-PCT"])
                var_hint = F("残りバリア割合（最大量の{0}%を威力化）", int(bpct))
            elif code == "DNC" and tag == "A13" and f"{base_id}-S0-POT" in rids:
                cmult = d.num(f"{base_id}-CLOSE-MULT", "倍")
                st_pots = [d.num(f"{base_id}-S{st}-POT", "威力") for st in range(dnc_max_acclaim + 1)]
                st_srcs = [f"{base_id}-S{st}-POT" for st in range(dnc_max_acclaim + 1)]
                variants.append(VariantSpec("auto", L("自動"), "potency", st_pots[dnc_max_acclaim], src_ids=[*st_srcs, *act_srcs], acclaim=-2, is_close=False, close_mult=cmult))
                variants.append(VariantSpec("auto_c", f"{L('自動')}·{L('至近')}", "potency", st_pots[dnc_max_acclaim] * cmult, src_ids=[*st_srcs, f"{base_id}-CLOSE-MULT", *act_srcs], acclaim=-2, is_close=True, close_mult=cmult))
                for st in range(dnc_max_acclaim + 1):
                    rid_st = f"{base_id}-S{st}-POT"
                    p_st = st_pots[st]
                    variants.append(VariantSpec(f"s{st}", F("喝采{0}", str(st)), "potency", p_st, src_ids=[rid_st, *act_srcs], acclaim=st))
                    variants.append(VariantSpec(f"s{st}c", f"{L('至近')}·{st}", "potency", p_st * cmult, src_ids=[rid_st, f"{base_id}-CLOSE-MULT", *act_srcs], acclaim=st, is_close=True, close_mult=cmult))
                    act_srcs.append(rid_st)
                act_srcs.append(f"{base_id}-CLOSE-MULT")
            elif code == "DNC" and tag == "A04":
                p0 = d.num(f"{base_id}-POT", "威力")
                act_srcs.append(f"{base_id}-POT")
                if f"{base_id}-MAX-STACKS" in rids:
                    act_srcs.append(f"{base_id}-MAX-STACKS")
                for n in range(1, dnc_max_acclaim + 1):
                    variants.append(VariantSpec(f"h{n}", f"{n}×", "potency", p0 * n, hits=[p0] * n, src_ids=[f"{base_id}-POT", *act_srcs], acclaim=n))
            elif code == "GNB" and tag == "LB01":
                p0 = d.num(f"{base_id}-POT", "威力")
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-VULN", f"{base_id}-MAX-STACKS"])
                for n in range(1, gnb_vuln_max + 1):
                    variants.append(
                        VariantSpec(
                            f"h{n}",
                            f"{n}×",
                            "potency",
                            p0 * n,
                            hits=[p0] * n,
                            src_ids=[f"{base_id}-POT", f"{base_id}-VULN", f"{base_id}-MAX-STACKS", *act_srcs],
                            prog_vuln_step=gnb_vuln_step,
                            prog_vuln_max=gnb_vuln_max,
                        )
                    )
            elif code == "BRD" and tag == "A03":
                p1 = d.num(f"{base_id}-POT", "威力")
                act_srcs.append(f"{base_id}-POT")
                variants.append(VariantSpec("c1", "1×", "potency", p1, hits=[p1], src_ids=[f"{base_id}-POT", *act_srcs]))
                for ch in (2, 3, 4):
                    rh, rp = f"{base_id}-C{ch}-HITS", f"{base_id}-C{ch}-POT"
                    if rh in rids and rp in rids:
                        hc = round(d.num(rh, "回"))
                        hp = d.num(rp, "威力")
                        variants.append(VariantSpec(f"c{ch}", f"{hc}×", "potency", hp * hc, hits=[hp] * hc, src_ids=[rh, rp, *act_srcs]))
                        act_srcs.extend([rh, rp])
            elif code == "MCH" and tag == "A02":
                p0 = d.num(f"{base_id}-POT", "威力")
                sh = round(d.num(f"{base_id}-SINGLE-HITS", "回")) if f"{base_id}-SINGLE-HITS" in rids else 2
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-SINGLE-HITS"])
                variants.append(VariantSpec("single", L("単体"), "potency", p0 * sh, hits=[p0] * sh, src_ids=[f"{base_id}-POT", f"{base_id}-SINGLE-HITS", *act_srcs], wf_hits=sh))
                variants.append(VariantSpec("multi", L("複数"), "potency", p0, hits=[p0], src_ids=[f"{base_id}-POT", *act_srcs], wf_hits=1))
            elif code == "MCH" and tag == "A04":
                p0 = d.num(f"{base_id}-POT", "威力")
                h2m = d.num(f"{base_id}-HIT2-MULT", "倍") if f"{base_id}-HIT2-MULT" in rids else 0.5
                h2 = p0 * h2m
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-MAIN-HITS", f"{base_id}-HIT2-MULT"])
                variants.append(VariantSpec("main", L("主対象"), "potency", p0 + h2, hits=[p0, h2], src_ids=[f"{base_id}-POT", f"{base_id}-MAIN-HITS", f"{base_id}-HIT2-MULT", *act_srcs], wf_hits=2))
                variants.append(VariantSpec("aoe", L("周囲"), "potency", p0, hits=[p0], src_ids=[f"{base_id}-POT", *act_srcs], wf_hits=1))
            elif code == "MCH" and tag == "A05":
                p0 = d.num(f"{base_id}-POT", "威力")
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-MAX-HITS"])
                variants.append(VariantSpec("auto", L("自動"), "wildfire", p0, src_ids=[f"{base_id}-POT", f"{base_id}-MAX-HITS", *act_srcs], wf_hits=0, fixed_count=0))
                for n in range(1, mch_wf_max_hits + 1):
                    variants.append(VariantSpec(f"h{n}", f"{n}×", "wildfire", p0 * n, src_ids=[f"{base_id}-POT", f"{base_id}-MAX-HITS", *act_srcs], wf_hits=0, fixed_count=n))
            elif code == "RPR" and tag in ("A07", "A14"):
                p0 = d.num(f"{base_id}-POT", "威力")
                cpct = d.num(f"{base_id}-COMPILE-PCT", "%")
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-COMPILE-PCT"])
                variants.append(VariantSpec("base", "", "compile", p0, src_ids=[f"{base_id}-POT", f"{base_id}-COMPILE-PCT", *act_srcs], wf_hits=0, compile_pct=cpct))
            elif code == "NIN" and tag == "A09":
                p0 = d.num(f"{base_id}-POT", "威力")
                hc = round(d.num(f"{base_id}-HITS", "回")) if f"{base_id}-HITS" in rids else 4
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-HITS"])
                variants.append(VariantSpec("base", f"{hc}×", "potency", p0 * hc, hits=[p0] * hc, src_ids=[f"{base_id}-POT", f"{base_id}-HITS", *act_srcs]))
            elif code == "MNK" and tag == "LB01":
                p0 = d.num(f"{base_id}-POT", "威力")
                ap0 = d.num(f"{base_id}-ADD-POT", "威力")
                ah = round(d.num(f"{base_id}-ADD-HITS", "回"))
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-ADD-POT", f"{base_id}-ADD-HITS"])
                variants.append(VariantSpec("base", L("追撃込"), "potency", p0 + ap0 * ah, hits=[p0, *([ap0] * ah)], src_ids=[f"{base_id}-POT", f"{base_id}-ADD-POT", f"{base_id}-ADD-HITS", *act_srcs]))
                variants.append(VariantSpec("single", L("初段"), "potency", p0, hits=[p0], src_ids=[f"{base_id}-POT", *act_srcs]))
            elif code == "MNK" and tag == "A08":
                p0 = d.num(f"{base_id}-POT", "威力")
                p2 = d.num(f"{base_id}-POT2", "威力")
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-POT2"])
                variants.append(VariantSpec("base", L("通常"), "potency", p0, src_ids=[f"{base_id}-POT", *act_srcs]))
                variants.append(VariantSpec("proc", L("経穴付与"), "potency", p0, src_ids=[f"{base_id}-POT", f"{base_id}-POT2", *act_srcs], sets_pressure_point=True))
                variants.append(VariantSpec("with_proc", L("追撃込"), "potency", p0 + p2, hits=[p0, p2], src_ids=[f"{base_id}-POT", f"{base_id}-POT2", *act_srcs]))
            elif code == "RDM" and tag == "LB01":
                p0 = d.num(f"{base_id}-POT", "威力")
                cm = round(d.num(f"{base_id}-CROSS-MULT", "倍")) if f"{base_id}-CROSS-MULT" in rids else 2
                act_srcs.extend([f"{base_id}-POT", f"{base_id}-CROSS-MULT"])
                variants.append(VariantSpec("base", L("通常"), "potency", p0, src_ids=[f"{base_id}-POT", *act_srcs]))
                variants.append(VariantSpec("cross", L("十字"), "potency", p0 * cm, hits=[p0] * cm, src_ids=[f"{base_id}-POT", f"{base_id}-CROSS-MULT", *act_srcs]))
            elif f"{base_id}-POT-MIN" in rids and f"{base_id}-POT-MAX" in rids:
                pmin = d.num(f"{base_id}-POT-MIN", "威力")
                pmax = d.num(f"{base_id}-POT-MAX", "威力")
                min_id, max_id = f"{base_id}-POT-MIN", f"{base_id}-POT-MAX"
                interp_id = "SIM-CALC-VAR-INTERP"
                if (code, tag) == ("DRG", "A13") and f"{base_id}-MAX-DIST" in rids:
                    d.row(interp_id)
                    dist_id = f"{base_id}-MAX-DIST"
                    max_d = int(d.num(dist_id, "m"))
                    b_srcs = [min_id, max_id, dist_id, interp_id, *act_srcs]
                    variants.append(VariantSpec("min", F("{0}m", 0), "potency", pmin, src_ids=[min_id, *act_srcs]))
                    for dist_v in (5, 10):
                        if dist_v < max_d:
                            variants.append(VariantSpec(f"d{dist_v}", F("{0}m", dist_v), "potency", pmin + (pmax - pmin) * dist_v / max_d, src_ids=list(b_srcs)))
                    variants.append(VariantSpec("max", F("{0}m+", max_d), "potency", pmax, src_ids=[max_id, dist_id, *act_srcs]))
                    act_srcs.extend([min_id, max_id, dist_id, interp_id])
                    var_hint = F("対象との距離で威力が変化（{0}mで最大）", max_d)
                elif (code, tag) in (("DRG", "A12"), ("GNB", "A09"), ("RPR", "A04")) and f"{base_id}-THR" in rids:
                    d.row(interp_id)
                    thr_id = f"{base_id}-THR"
                    thr = d.num(thr_id, "%")
                    span = 100.0 - thr
                    b_srcs = [min_id, max_id, thr_id, interp_id, *act_srcs]
                    variants.append(VariantSpec("auto", L("自動"), "potency", pmin, src_ids=list(b_srcs), scale_mode="target_hp_low", scale_min_pot=pmin, scale_max_pot=pmax, scale_thr=thr))
                    variants.append(VariantSpec("min", F("HP{0}%", 100), "potency", pmin, src_ids=[min_id, *act_srcs]))
                    for hp_p in (75, 50):
                        if hp_p > thr:
                            t = (100.0 - hp_p) / span
                            variants.append(VariantSpec(f"hp{hp_p}", F("HP{0}%", hp_p), "potency", pmin + (pmax - pmin) * t, src_ids=list(b_srcs)))
                    variants.append(VariantSpec("max", F("HP{0}%↓", int(thr)), "potency", pmax, src_ids=[max_id, thr_id, *act_srcs]))
                    act_srcs.extend([min_id, max_id, thr_id, interp_id])
                    var_hint = F("対象の残りHPが低いほど上昇（{0}%以下で最大）", int(thr))
                elif (code, tag) in (("WAR", "A05"), ("WAR", "A06"), ("DRK", "LB01")):
                    d.row(interp_id)
                    b_srcs = [min_id, max_id, interp_id, *act_srcs]
                    variants.append(VariantSpec("max", F("HP{0}%", 100), "potency", pmax, src_ids=[max_id, *act_srcs]))
                    for hp_p in (75, 50, 25):
                        variants.append(VariantSpec(f"hp{hp_p}", F("HP{0}%", hp_p), "potency", pmin + (pmax - pmin) * (hp_p / 100.0), src_ids=list(b_srcs)))
                    variants.append(VariantSpec("min", L("HP1"), "potency", pmin, src_ids=[min_id, *act_srcs]))
                    act_srcs.extend([min_id, max_id, interp_id])
                    var_hint = L("自身の残りHPが高いほど上昇")
                elif (code, tag) in (("DRK", "A04"), ("DRK", "A09"), ("DRK", "A10"), ("DRK", "A11")):
                    d.row(interp_id)
                    b_srcs = [min_id, max_id, interp_id, *act_srcs]
                    variants.append(VariantSpec("min", F("HP{0}%", 100), "potency", pmin, src_ids=[min_id, *act_srcs]))
                    for hp_p in (75, 50, 25):
                        variants.append(VariantSpec(f"hp{hp_p}", F("HP{0}%", hp_p), "potency", pmin + (pmax - pmin) * ((100.0 - hp_p) / 100.0), src_ids=list(b_srcs)))
                    variants.append(VariantSpec("max", L("HP1"), "potency", pmax, src_ids=[max_id, *act_srcs]))
                    act_srcs.extend([min_id, max_id, interp_id])
                    var_hint = L("自身の残りHPが低いほど上昇")
                elif (code, tag) == ("RPR", "A05") and f"{base_id}-MAX-STACKS" in rids:
                    st_id = f"{base_id}-MAX-STACKS"
                    max_st = int(d.num(st_id, "スタック"))
                    b_srcs = [min_id, max_id, st_id, *act_srcs]
                    for k in range(max_st + 1):
                        vkey = "min" if k == 0 else ("max" if k == max_st else f"s{k}")
                        variants.append(VariantSpec(vkey, f"{k}/{max_st}", "potency", pmin + (pmax - pmin) * k / max_st, src_ids=list(b_srcs)))
                    act_srcs.extend([min_id, max_id, st_id])
                    var_hint = F("死の供物スタック数（0〜{0}）", max_st)
                else:
                    variants.append(VariantSpec("min", L("最小"), "potency", pmin, src_ids=[min_id, *act_srcs]))
                    variants.append(VariantSpec("max", L("最大"), "potency", pmax, src_ids=[max_id, *act_srcs]))
                    act_srcs.extend([min_id, max_id])
            elif (code, tag) == ("MNK", "A13") and f"{base_id}-COMPILE-PCT" in rids:
                rid_p = f"{base_id}-POT"
                cid = f"{base_id}-COMPILE-PCT"
                hp_id = "SIM-HP-MNK"
                p0 = d.num(rid_p, "威力")
                cpct = d.num(cid, "%")
                mnk_hp = d.num(hp_id, "HP")
                b_srcs = [rid_p, cid, hp_id, *act_srcs]
                for pct in (0, 25, 50, 75, 100, 150, 200):
                    vkey = "base" if pct == 0 else f"a{pct}"
                    lbl = "+0" if pct == 0 else F("+{0}%HP", pct)
                    fb = mnk_hp * (pct / 100.0) * (cpct / 100.0)
                    variants.append(VariantSpec(vkey, lbl, "potency", p0, src_ids=[rid_p, *act_srcs] if pct == 0 else list(b_srcs), flat_bonus=fb))
                act_srcs.extend([rid_p, cid, hp_id])
                var_hint = L("金剛の神髄中の被弾蓄積（自身の最大HP比）")
            else:
                rid_p = f"{base_id}-POT"
                p0 = d.num(rid_p, "威力")
                v_srcs = [rid_p, *act_srcs]
                act_srcs.append(rid_p)
                wf_h = 0 if (code == "MCH" and tag in ("A06", "A13")) or (code == "SCH" and tag == "A03") or (code == "SGE" and tag == "A08") else 1
                has_pot2 = f"{base_id}-POT2" in rids and not (code == "GNB" and tag == "A06")
                tick_id = calc.src_ids["dot_tick_sec"]
                tick_s = calc.dot_tick_sec

                if code == "SCH" and tag == "A03" and f"{base_id}-DUR" in rids and f"{base_id}-RECIT-MULT" in rids:
                    dur_id = f"{base_id}-DUR"
                    dur = d.num(dur_id, "秒")
                    rm = d.num(f"{base_id}-RECIT-MULT", "倍")
                    max_t = max(1, int(dur // tick_s))
                    b_srcs = [rid_p, dur_id, tick_id, *act_srcs]
                    r_srcs = [rid_p, f"{base_id}-RECIT-MULT", dur_id, tick_id, *act_srcs]
                    variants.append(VariantSpec("base", f"{L('通常')}·{max_t}×", "potency", p0 * max_t, hits=[p0] * max_t, src_ids=list(b_srcs), wf_hits=0))
                    variants.append(VariantSpec("recit", f"{L('強化')}·{max_t}×", "potency", p0 * rm * max_t, hits=[p0 * rm] * max_t, src_ids=list(r_srcs), wf_hits=0))
                    for k in range(max_t - 1, 0, -1):
                        variants.append(VariantSpec(f"t{k}", f"{k}×", "potency", p0 * k, hits=[p0] * k, src_ids=list(b_srcs), wf_hits=0))
                        variants.append(VariantSpec(f"r{k}", f"{L('強化')}·{k}×", "potency", p0 * rm * k, hits=[p0 * rm] * k, src_ids=list(r_srcs), wf_hits=0))
                    act_srcs.extend([dur_id, tick_id, f"{base_id}-RECIT-MULT"])
                    var_hint = F("継続ダメージ（{0}秒毎・効果時間{1}秒で最大{2}回）", int(tick_s), int(dur), max_t)
                elif (code, tag) in (("SGE", "A08"), ("DRK", "A08"), ("NIN", "A17"), ("SGE", "LB01"), ("MCH", "A06")) and f"{base_id}-DUR" in rids:
                    dur_id = f"{base_id}-DUR"
                    dur = d.num(dur_id, "秒")
                    is_ground = (code, tag) in (("DRK", "A08"), ("NIN", "A17"), ("MCH", "A06"))
                    max_t = int(dur // tick_s) + (1 if is_ground else 0)
                    max_t = max(1, max_t)
                    d_srcs = [rid_p, dur_id, tick_id, *act_srcs]
                    variants.append(VariantSpec("base", f"{max_t}×", "potency", p0 * max_t, hits=[p0] * max_t, src_ids=list(d_srcs), wf_hits=0))
                    for k in range(max_t - 1, 0, -1):
                        variants.append(VariantSpec(f"t{k}", f"{k}×", "potency", p0 * k, hits=[p0] * k, src_ids=list(d_srcs), wf_hits=0))
                    act_srcs.extend([dur_id, tick_id])
                    var_hint = F("継続ダメージ（{0}秒毎・効果時間{1}秒で最大{2}回）", int(tick_s), int(dur), max_t)
                elif f"{base_id}-DOT-POT" in rids and f"{base_id}-DOT-DUR" in rids:
                    pd = d.num(f"{base_id}-DOT-POT", "威力")
                    dur_id = f"{base_id}-DOT-DUR"
                    dur = d.num(dur_id, "秒")
                    max_t = max(1, int(dur // tick_s))
                    d_srcs = [rid_p, f"{base_id}-DOT-POT", dur_id, tick_id, *act_srcs]
                    dot_only_srcs = [f"{base_id}-DOT-POT", dur_id, tick_id, *act_srcs]
                    if code == "MCH" and tag == "A09" and d.has("ARNG-MCH-A07-BIO-MULT"):
                        mm = d.num("ARNG-MCH-A07-BIO-MULT", "倍")
                        ana_srcs = [*d_srcs, "ARNG-MCH-A07-BIO-MULT"]
                        variants.append(VariantSpec("base", L("継続込"), "potency", p0 + pd * max_t, hits=[p0, *([pd] * max_t)], src_ids=list(d_srcs), wf_hits=1, dot_pot=pd, dot_ticks=max_t, snapshot_oneshot=True))
                        variants.append(VariantSpec("ana", f"{L('強化')}·{L('継続込')}", "potency", (p0 + pd * max_t) * mm, hits=[p0 * mm, *([pd * mm] * max_t)], src_ids=list(ana_srcs), wf_hits=1, dot_pot=pd * mm, dot_ticks=max_t, snapshot_oneshot=True))
                        variants.append(VariantSpec("direct", L("初段"), "potency", p0, hits=[p0], src_ids=list(v_srcs), wf_hits=1))
                        variants.append(VariantSpec("ana_direct", f"{L('強化')}·{L('初段')}", "potency", p0 * mm, hits=[p0 * mm], src_ids=[rid_p, "ARNG-MCH-A07-BIO-MULT", *act_srcs], wf_hits=1))
                        variants.append(VariantSpec("dot", L("継続"), "potency", pd * max_t, hits=[pd] * max_t, src_ids=list(dot_only_srcs), wf_hits=0))
                        variants.append(VariantSpec("ana_dot", L("強化継続"), "potency", pd * mm * max_t, hits=[pd * mm] * max_t, src_ids=[*dot_only_srcs, "ARNG-MCH-A07-BIO-MULT"], wf_hits=0))
                        act_srcs.append("ARNG-MCH-A07-BIO-MULT")
                    else:
                        variants.append(VariantSpec("base", L("継続込"), "potency", p0 + pd * max_t, hits=[p0, *([pd] * max_t)], src_ids=list(d_srcs), wf_hits=1, dot_pot=pd, dot_ticks=max_t, snapshot_oneshot=True))
                        for k in range(max_t - 1, 0, -1):
                            variants.append(VariantSpec(f"d{k}", f"+{k}×", "potency", p0 + pd * k, hits=[p0, *([pd] * k)], src_ids=list(d_srcs), wf_hits=1, dot_pot=pd, dot_ticks=k, snapshot_oneshot=True))
                        variants.append(VariantSpec("direct", L("初段"), "potency", p0, hits=[p0], src_ids=list(v_srcs), wf_hits=1))
                        variants.append(VariantSpec("dot", L("継続"), "potency", pd * max_t, hits=[pd] * max_t, src_ids=list(dot_only_srcs), wf_hits=0))
                    act_srcs.extend([f"{base_id}-DOT-POT", dur_id, tick_id])
                    var_hint = F("継続ダメージ（{0}秒毎・効果時間{1}秒で最大{2}回）", int(tick_s), int(dur), max_t)
                else:
                    if f"{base_id}-EXEC" in rids:
                        er = d.row(f"{base_id}-EXEC")
                        ev = d.num(f"{base_id}-EXEC", er.unit)
                        if er.unit == "%（最大HPダメージ）":
                            variants.append(VariantSpec("auto", L("自動"), "potency", p0, src_ids=[er.id, *v_srcs], auto_kuzushi=True, kuzushi_pct=ev))
                            variants.append(VariantSpec("base", L("通常"), "potency", p0, src_ids=list(v_srcs)))
                            variants.append(VariantSpec("kuzushi", L("崩し"), "fixed_hp_pct", 0.0, exec_pct=ev, src_ids=[er.id, *act_srcs]))
                            act_srcs.append(er.id)
                        elif er.unit == "%（発動上限HP）":
                            v_srcs.append(er.id)
                            act_srcs.append(er.id)
                            variants.append(VariantSpec("base", L("通常"), "exec_below_pct", p0, exec_pct=ev, src_ids=list(v_srcs)))
                            variants.append(VariantSpec("exec", L("即死圏内"), "exec_below_pct", p0, exec_pct=ev, src_ids=list(v_srcs)))
                        else:
                            variants.append(VariantSpec("base", "", "potency", p0, src_ids=v_srcs, wf_hits=wf_h))
                    else:
                        lbl0 = L("通常") if (
                            has_pot2
                            or any(k in rids for k in (f"{base_id}-FALLOFF-POT", f"{base_id}-CLOSE-MULT", f"{base_id}-BLOOD-MULT", f"{base_id}-LOWHP-POT"))
                            or (code == "MCH" and tag in ("A03", "A10", "A11"))
                        ) else ""
                        variants.append(VariantSpec("base", lbl0, "potency", p0, src_ids=v_srcs, wf_hits=wf_h))

                    # 条件時威力（-POT2、GNB-A06 ネビュラ反撃は除外）
                    if has_pot2:
                        p2 = d.num(f"{base_id}-POT2", "威力")
                        variants.append(VariantSpec("alt", L("解放"), "potency", p2, src_ids=[f"{base_id}-POT2", *act_srcs]))
                        act_srcs.append(f"{base_id}-POT2")
                    # 範囲減衰威力（-FALLOFF-POT）
                    if f"{base_id}-FALLOFF-POT" in rids:
                        pf = d.num(f"{base_id}-FALLOFF-POT", "威力")
                        variants.append(VariantSpec("falloff", L("減衰"), "potency", pf, src_ids=[f"{base_id}-FALLOFF-POT", *act_srcs]))
                        act_srcs.append(f"{base_id}-FALLOFF-POT")
                    # 至近距離倍率（DRG-LB02）: 相手ジョブ至近（5m以内・2倍）を既定にする
                    if code == "DRG" and tag == "LB02" and f"{base_id}-CLOSE-MULT" in rids:
                        cm = d.num(f"{base_id}-CLOSE-MULT", "倍")
                        variants.insert(0, VariantSpec("close", L("至近"), "potency", p0 * cm, src_ids=[rid_p, f"{base_id}-CLOSE-MULT", *act_srcs]))
                        act_srcs.append(f"{base_id}-CLOSE-MULT")
                    # 蛇血倍率（VPR-A28）
                    if code == "VPR" and tag == "A28" and f"{base_id}-BLOOD-MULT" in rids:
                        bm = d.num(f"{base_id}-BLOOD-MULT", "倍")
                        variants.append(VariantSpec("blood", L("蛇血"), "potency", p0 * bm, src_ids=[rid_p, f"{base_id}-BLOOD-MULT", *act_srcs]))
                        act_srcs.append(f"{base_id}-BLOOD-MULT")
                    # 低HP威力（BLM-A05）
                    if code == "BLM" and tag == "A05" and f"{base_id}-LOWHP-POT" in rids:
                        pl = d.num(f"{base_id}-LOWHP-POT", "威力")
                        variants.append(VariantSpec("lowhp", L("低HP"), "potency", pl, src_ids=[f"{base_id}-LOWHP-POT", *act_srcs]))
                        act_srcs.append(f"{base_id}-LOWHP-POT")

                    # 機工士「アナライズ」強化バリアント
                    if code == "MCH" and tag == "A03" and d.has("ARNG-MCH-A07-DRILL-MULT"):
                        mm = d.num("ARNG-MCH-A07-DRILL-MULT", "倍")
                        variants.append(VariantSpec("ana", L("強化"), "potency", p0 * mm, src_ids=[rid_p, "ARNG-MCH-A07-DRILL-MULT", *act_srcs], wf_hits=1))
                        act_srcs.append("ARNG-MCH-A07-DRILL-MULT")
                    elif code == "MCH" and tag == "A10" and d.has("ARNG-MCH-A07-ANCHOR-MULT"):
                        mm = d.num("ARNG-MCH-A07-ANCHOR-MULT", "倍")
                        variants.append(VariantSpec("ana", L("強化"), "potency", p0 * mm, src_ids=[rid_p, "ARNG-MCH-A07-ANCHOR-MULT", *act_srcs], wf_hits=1))
                        act_srcs.append("ARNG-MCH-A07-ANCHOR-MULT")
                    elif code == "MCH" and tag == "A11" and f"{base_id}-VULN" in rids:
                        variants.append(
                            VariantSpec(
                                "ana",
                                L("強化"),
                                "potency",
                                p0,
                                src_ids=[rid_p, f"{base_id}-VULN", *act_srcs],
                                on_hit_def_vuln_override=f"VULN-{code}-{tag}",
                                wf_hits=1,
                            )
                        )

            aid = f"{code}-{tag}"
            category: Literal["normal", "lb", "role"] = "lb" if (tag.startswith("LB") or (code, tag) in LB_DERIVED_ACTIONS) else "normal"
            rem_buff = "BUFF-DRG-A06" if (code, tag) == ("DRG", "A12") else None
            acls = _acls_from_row(d, f"{base_id}-CLASS", category, atype)
            sc_src = f"{base_id}-SCOPE" if f"{base_id}-SCOPE" in rids else ""
            shape = _shape_from_val(d.row(sc_src).value) if sc_src else "single"
            rad_src = f"{base_id}-RADIUS" if f"{base_id}-RADIUS" in rids else ""
            radius = round(d.num(rad_src, "m")) if rad_src else 0
            in_rad_src = f"{base_id}-INNER-RADIUS" if f"{base_id}-INNER-RADIUS" in rids else ""
            inner_radius = round(d.num(in_rad_src, "m")) if in_rad_src else 0
            sc_val: TargetScope = "single" if shape == "single" else "aoe"
            actions[aid] = ActionSpec(
                id=aid,
                job=code,
                name=loc_name,
                category=category,
                guard_effect=guard_eff,
                variants=variants,
                src_ids=list(dict.fromkeys(act_srcs)),
                atype=atype,
                acls=acls,
                icon=icon_path,
                on_hit_att_buff=att_buff_id,
                on_hit_def_vuln=def_vuln_id,
                removes_att_buff=rem_buff,
                scope=sc_val,
                scope_src=sc_src,
                shape=shape,
                radius=radius,
                radius_src=rad_src,
                inner_radius=inner_radius,
                inner_radius_src=in_rad_src,
                var_hint=var_hint,
            )
            job_actions[code].append(aid)

        # ロール攻撃アクションを末尾に連結
        for raid in role_actions[jspec.role]:
            job_actions[code].append(raid)

    # 攻撃スキルから自動付与される自ジョブ限定バフ（scope == "self"）は手動モーダルに出さずコンボ経由で有効化
    combo_granted_buffs = {a.on_hit_att_buff for a in actions.values() if a.on_hit_att_buff}
    for mid, m in mods.items():
        if m.kind == "dmgup" and m.scope == "self" and mid in combo_granted_buffs:
            m.combo_only = True

    return SimSpec(
        lang=lg,
        snow_enabled=snow_enabled,
        calc=calc,
        jobs=jobs,
        job_order=job_order,
        actions=actions,
        job_actions=job_actions,
        mods=mods,
        role_actions=role_actions,
        mnk_pp_pot=mnk_pp_pot,
        mnk_pp_src=mnk_pp_src,
        gnb_vuln_step=gnb_vuln_step,
        gnb_vuln_max=gnb_vuln_max,
        gnb_vuln_src=gnb_vuln_src,
        mch_wf_max_hits=mch_wf_max_hits,
        dnc_max_acclaim=dnc_max_acclaim,
    )


def _calc_defender_hp(spec: SimSpec, dfn: DefenderState) -> tuple[int, int, list[str]]:
    j = spec.jobs[dfn.job]
    srcs = [j.src_hp]
    max_hp = j.max_hp
    if dfn.max_hp_up and "HPUP-WAR-LB01" in spec.mods and mod_eligible(spec.mods["HPUP-WAR-LB01"], j):
        m = spec.mods["HPUP-WAR-LB01"]
        max_hp = math.floor(max_hp * (1.0 + m.value / 100.0))
        _add_unique(srcs, m.src_id)

    barrier_hp = 0
    if dfn.snow_blessing and spec.snow_enabled and spec.calc.snow_barrier_pct is not None:
        barrier_hp += math.floor(max_hp * spec.calc.snow_barrier_pct / 100.0)
        _add_unique(srcs, spec.calc.src_ids["snow_barrier_pct"])

    def_bh_mult = 1.0 + spec.calc.bh_eff_pct[max(0, min(5, dfn.battle_high))] / 100.0
    for bid in dict.fromkeys(dfn.barriers):
        m = spec.mods.get(bid)
        if m is None or not mod_eligible(m, j):
            continue
        _add_unique(srcs, m.src_id)
        if m.kind == "barrier_pot":
            mult = def_bh_mult if spec.calc.barrier_bh_apply else 1.0
            if spec.calc.barrier_bh_apply and dfn.battle_high > 0:
                _add_unique(srcs, f"COM-BH-L{dfn.battle_high}-EFF")
                _add_unique(srcs, spec.calc.src_ids["barrier_bh_apply"])
            _add_unique(srcs, spec.calc.src_ids["barrier_potency"])
            barrier_hp += math.floor(m.value * spec.calc.barrier_potency * mult)
        elif m.kind == "barrier_pct":
            barrier_hp += math.floor(max_hp * m.value / 100.0)
        elif m.kind == "barrier_flat":
            barrier_hp += math.floor(m.value)

    return max_hp, barrier_hp, srcs


def _apply_step_round(val: float, spec: SimSpec) -> float:
    return float(math.floor(val)) if spec.calc.rounding == "段階切り捨て" else val


def _calc_potency_hit(
    spec: SimSpec,
    pot: float,
    aj: JobSpec,
    dj: JobSpec,
    att: AttackerState,
    dfn: DefenderState,
    guard_used: GuardState,
    guard_ignore: bool,
    srcs: list[str],
    *,
    allow_oneshots: bool = True,
    override_vuln_pct: float | None = None,
    skip_gnb_vuln: bool = False,
) -> tuple[int, int, int, float, float, float, float]:
    base = pot * spec.calc.potency_per_dmg
    _add_unique(srcs, spec.calc.src_ids["potency_per_dmg"])
    cur = base

    _add_unique(srcs, aj.src_dmg)
    _add_unique(srcs, dj.src_taken)
    _add_unique(srcs, spec.calc.src_ids["fl_mod_combine"])
    if spec.calc.fl_mod_combine == "加算":
        fl_mod = max(0.0, 1.0 + (aj.dmg_mod_pct + dj.taken_mod_pct) / 100.0)
    else:
        fl_mod = (1.0 + aj.dmg_mod_pct / 100.0) * (1.0 + dj.taken_mod_pct / 100.0)
    cur = _apply_step_round(cur * fl_mod, spec)

    bh_pct = spec.calc.bh_eff_pct[max(0, min(5, att.battle_high))]
    if att.battle_high > 0:
        _add_unique(srcs, f"COM-BH-L{att.battle_high}-EFF")
    sw_bonus = spec.calc.sheer_will_mult - 1.0 if att.sheer_will else 0.0
    if att.sheer_will:
        _add_unique(srcs, spec.calc.src_ids["sheer_will_mult"])
        _add_unique(srcs, spec.calc.src_ids["sheer_will_combine"])
    if spec.calc.sheer_will_combine == "加算":
        bh_sw = 1.0 + bh_pct / 100.0 + sw_bonus
    else:
        bh_sw = (1.0 + bh_pct / 100.0) * (1.0 + sw_bonus)
    cur = _apply_step_round(cur * bh_sw, spec)

    buffs_mult = 1.0
    _add_unique(srcs, spec.calc.src_ids["buff_combine"])
    for mid in dict.fromkeys(att.buffs):
        m = spec.mods.get(mid)
        if not m or m.kind != "dmgup" or not mod_eligible(m, aj):
            continue
        if m.one_shot and not allow_oneshots:
            continue
        f = 1.0 + m.value / 100.0
        buffs_mult *= f
        cur = _apply_step_round(cur * f, spec)
        _add_unique(srcs, m.src_id)
    for mid in dict.fromkeys(att.att_debuffs):
        m = spec.mods.get(mid)
        if m and m.kind == "dmgdown":
            f = max(0.0, 1.0 - m.value / 100.0)
            buffs_mult *= f
            cur = _apply_step_round(cur * f, spec)
            _add_unique(srcs, m.src_id)
    for mid in dict.fromkeys(dfn.target_debuffs):
        m = spec.mods.get(mid)
        if not m or m.kind != "vuln" or not mod_eligible(m, dj):
            continue
        if skip_gnb_vuln and m.excl_group == "gnb_shrapnel":
            continue
        f = 1.0 + m.value / 100.0
        buffs_mult *= f
        cur = _apply_step_round(cur * f, spec)
        _add_unique(srcs, m.src_id)
    if override_vuln_pct is not None and override_vuln_pct > 0:
        f = 1.0 + override_vuln_pct / 100.0
        buffs_mult *= f
        cur = _apply_step_round(cur * f, spec)
        if spec.gnb_vuln_src:
            _add_unique(srcs, spec.gnb_vuln_src)
    for mid in dict.fromkeys(dfn.mits):
        m = spec.mods.get(mid)
        if m and m.kind == "mit" and mod_eligible(m, dj):
            f = max(0.0, 1.0 - m.value / 100.0)
            buffs_mult *= f
            cur = _apply_step_round(cur * f, spec)
            _add_unique(srcs, m.src_id)

    guard_mult = 1.0
    if not guard_ignore:
        if guard_used == "active":
            guard_mult = max(0.0, 1.0 - spec.calc.guard_mit_pct / 100.0)
            _add_unique(srcs, spec.calc.src_ids["guard_mit_pct"])
        elif guard_used == "halved":
            _add_unique(srcs, spec.calc.src_ids["guard_mit_pct"])
            _add_unique(srcs, spec.calc.src_ids["guard_half_mode"])
            if spec.calc.guard_half_mode == "被ダメ倍率2倍":
                guard_mult = min(1.0, (1.0 - spec.calc.guard_mit_pct / 100.0) * 2.0)
            else:
                guard_mult = max(0.0, 1.0 - (spec.calc.guard_mit_pct / 2.0) / 100.0)
    cur = cur * guard_mult

    mid_d = math.floor(cur)
    v = spec.calc.variance_pct
    if v > 0:
        _add_unique(srcs, spec.calc.src_ids["variance_pct"])
        min_d = math.floor(cur * (1.0 - v / 100.0))
        max_d = math.floor(cur * (1.0 + v / 100.0))
    else:
        min_d = mid_d
        max_d = mid_d
    return min_d, mid_d, max_d, fl_mod, bh_sw, buffs_mult, guard_mult


def _filter_oneshots(spec: SimSpec, att: AttackerState, acls: ActionClass) -> AttackerState:
    kept = []
    for mid in att.buffs:
        m = spec.mods.get(mid)
        if m and m.one_shot and m.one_shot_cls and m.one_shot_cls != acls:
            continue
        kept.append(mid)
    return AttackerState(att.job, att.battle_high, att.sheer_will, tuple(kept), att.att_debuffs)


def _shrapnel_from_debuffs(spec: SimSpec, debuffs: tuple[str, ...]) -> int:
    if "VULN-GNB-LB01-MAX" in debuffs:
        return spec.gnb_vuln_max
    if "VULN-GNB-LB01" in debuffs:
        return 1
    return 0


def _resolve_target_hp_pot(v: VariantSpec, rem_hp: float | None, max_hp: int) -> float:
    if v.scale_mode != "target_hp_low":
        return v.potency
    if rem_hp is None or max_hp <= 0:
        return v.scale_min_pot
    hp_pct = max(0.0, min(100.0, rem_hp * 100.0 / max_hp))
    if hp_pct <= v.scale_thr:
        return v.scale_max_pot
    span = 100.0 - v.scale_thr
    if span <= 0:
        return v.scale_max_pot
    t = (100.0 - hp_pct) / span
    return v.scale_min_pot + (v.scale_max_pot - v.scale_min_pot) * t


def _resolve_dnc_ovation_pot(spec: SimSpec, act: ActionSpec, v: VariantSpec, acclaim: int) -> float:
    if v.acclaim != -2:
        return v.potency
    st = acclaim if 0 <= acclaim <= spec.dnc_max_acclaim else spec.dnc_max_acclaim
    sv = next((x for x in act.variants if x.key == f"s{st}"), None)
    base_p = sv.potency if sv else v.potency
    return base_p * (v.close_mult if v.is_close else 1.0)


def calc_hit(
    spec: SimSpec,
    action_id: str,
    variant: str,
    att: AttackerState,
    dfn: DefenderState,
    *,
    rem_hp_for_exec: float | None = None,
    target_max_hp: int | None = None,
    wf_count: int | None = None,
    acclaim_stacks: int = -1,
    shrapnel_stacks: int | None = None,
    bunshin_stacks: int | None = None,
    pressure_point: bool = False,
    compile_dmg: tuple[int, int, int] = (0, 0, 0),
    skip_gnb_vuln: bool = False,
    force_kuzushi: bool = False,
    aoe_mode: bool = False,
) -> HitResult:
    """単発ダメージ計算（状態遷移の副作用は呼び出し元の calc_combo が後続へ適用する）。"""
    act = spec.actions[action_id]
    var = next((v for v in act.variants if v.key == variant), act.variants[0])
    srcs: list[str] = list(var.src_ids)
    aj = spec.jobs[att.job]
    dj = spec.jobs[dfn.job]
    max_hp = target_max_hp if target_max_hp is not None else dj.max_hp

    guard_used: GuardState = dfn.guard
    transitions: list[str] = []
    if act.guard_effect == "break_before" and guard_used != "none":
        guard_used = "none"
        transitions.append("guard_break")

    # 特殊①: 非ダメージアクション（連環計）
    if var.kind == "none":
        return HitResult(action_id, var.key, var.kind, 0, 0, 0, False, guard_used, transitions, srcs, {"base": 0.0, "fl_mod": 1.0, "bh_sw": 1.0, "buffs": 1.0, "guard": 1.0}, hit_count=0)

    # 特殊②: 最大HP割合固定ダメージ（侍「斬鉄剣」崩し時。バリアがあれば生存）
    if var.kind == "fixed_hp_pct" or (var.auto_kuzushi and force_kuzushi):
        pct = var.kuzushi_pct if var.auto_kuzushi else var.exec_pct
        dmg = math.floor(max_hp * pct / 100.0)
        _add_unique(srcs, dj.src_hp)
        return HitResult(action_id, "kuzushi" if var.auto_kuzushi else var.key, "fixed_hp_pct", dmg, dmg, dmg, False, guard_used, transitions, srcs, {"base": float(dmg), "fl_mod": 1.0, "bh_sw": 1.0, "buffs": 1.0, "guard": 1.0}, hit_count=1)

    # 特殊③: HP閾値未満で即死（忍者「星遁天誅」・リーパー「ペルフェクティオ」。バリア貫通）
    if var.kind == "exec_below_pct":
        thr_exact = max_hp * (var.exec_pct / 100.0)
        triggered = var.key == "exec" or (rem_hp_for_exec is not None and rem_hp_for_exec <= thr_exact + 1e-9)
        if triggered:
            thr_hp = math.floor(thr_exact)
            if var.key == "exec":
                kill_dmg = max(0, min(math.ceil(rem_hp_for_exec), thr_hp) if rem_hp_for_exec is not None else thr_hp)
            else:
                assert rem_hp_for_exec is not None
                kill_dmg = max(0, math.ceil(rem_hp_for_exec))
            _add_unique(srcs, dj.src_hp)
            return HitResult(action_id, var.key, var.kind, kill_dmg, kill_dmg, kill_dmg, True, guard_used, [*transitions, "exec"], srcs, {"base": float(kill_dmg), "fl_mod": 1.0, "bh_sw": 1.0, "buffs": 1.0, "guard": 1.0}, hit_count=1)

    eff_att = _filter_oneshots(spec, att, act.acls)
    guard_ignore = act.guard_effect == "ignore"
    cur_shrap = _shrapnel_from_debuffs(spec, dfn.target_debuffs) if shrapnel_stacks is None else shrapnel_stacks
    override_v = cur_shrap * spec.gnb_vuln_step if skip_gnb_vuln and cur_shrap > 0 else None

    # 特殊④: ワイルドファイア（命中回数依存）
    if var.kind == "wildfire":
        cnt = var.fixed_count if var.fixed_count > 0 else (1 if wf_count is None else max(0, min(spec.mch_wf_max_hits, wf_count)))
        if cnt == 0:
            return HitResult(action_id, var.key, var.kind, 0, 0, 0, False, guard_used, transitions, srcs, {"base": 0.0, "fl_mod": 1.0, "bh_sw": 1.0, "buffs": 1.0, "guard": 1.0}, hit_count=0)
        per_p = var.potency / var.fixed_count if var.fixed_count > 0 else var.potency
        mn, md, mx, fl_m, bh_sw, bf_m, gd_m = _calc_potency_hit(
            spec, per_p * cnt, aj, dj, eff_att, dfn, guard_used, guard_ignore, srcs,
            override_vuln_pct=override_v, skip_gnb_vuln=skip_gnb_vuln,
        )
        return HitResult(action_id, var.key, var.kind, mn, md, mx, False, guard_used, transitions, srcs, {"base": per_p * cnt * spec.calc.potency_per_dmg, "fl_mod": fl_m, "bh_sw": bh_sw, "buffs": bf_m, "guard": gd_m}, hit_count=cnt)

    # 特殊⑤: デスワラント / フェイトシール（基礎威力 + 蓄積ダメージの50%）
    if var.kind == "compile":
        mn, md, mx, fl_m, bh_sw, bf_m, gd_m = _calc_potency_hit(
            spec, var.potency, aj, dj, eff_att, dfn, guard_used, guard_ignore, srcs,
            override_vuln_pct=override_v, skip_gnb_vuln=skip_gnb_vuln,
        )
        add_mn = math.floor(compile_dmg[0] * var.compile_pct / 100.0)
        add_md = math.floor(compile_dmg[1] * var.compile_pct / 100.0)
        add_mx = math.floor(compile_dmg[2] * var.compile_pct / 100.0)
        return HitResult(
            action_id, var.key, var.kind,
            mn + add_mn, md + add_md, mx + add_mx,
            False, guard_used, transitions, srcs,
            {"base": var.potency * spec.calc.potency_per_dmg + compile_dmg[1] * var.compile_pct / 100.0, "fl_mod": fl_m, "bh_sw": bh_sw, "buffs": bf_m, "guard": gd_m},
            hit_count=1,
        )

    # 通常威力（単段 / 多段）
    if var.acclaim == -2:
        pots = [_resolve_dnc_ovation_pot(spec, act, var, acclaim_stacks)]
    elif var.scale_mode == "target_hp_low":
        pots = [_resolve_target_hp_pot(var, rem_hp_for_exec, max_hp)]
    elif var.hits:
        pots = list(var.hits)
    else:
        pots = [var.potency]

    if action_id == "PLD-A08" and spec.calc.sheltron_bh_apply:
        bh_pct = spec.calc.bh_eff_pct[max(0, min(5, att.battle_high))]
        pots = [p * (1.0 + bh_pct / 100.0) for p in pots]
        if att.battle_high > 0:
            _add_unique(srcs, f"COM-BH-L{att.battle_high}-EFF")
            _add_unique(srcs, spec.calc.src_ids["sheltron_bh_apply"])

    tot_mn = tot_md = tot_mx = 0
    fl_m = bh_sw = bf_m = gd_m = 1.0
    extra_bunshin = spec.mods.get("EXTRA-NIN-A07")
    has_bunshin = bool(extra_bunshin and "EXTRA-NIN-A07" in eff_att.buffs and mod_eligible(extra_bunshin, aj) and act.acls == "ws")
    b_left = (extra_bunshin.extra_stacks if extra_bunshin else 0) if bunshin_stacks is None else bunshin_stacks
    extra_wreath = spec.mods.get("EXTRA-BLM-A17")
    has_wreath = bool(extra_wreath and "EXTRA-BLM-A17" in eff_att.buffs and mod_eligible(extra_wreath, aj) and act.acls == "magic")

    for hi, p in enumerate(pots):
        if var.prog_vuln_step > 0:
            st_eff = min(var.prog_vuln_max, cur_shrap + hi)
            mn, md, mx, fl_m, bh_sw, bf_m, gd_m = _calc_potency_hit(
                spec, p, aj, dj, eff_att, dfn, guard_used, guard_ignore, srcs,
                allow_oneshots=(hi == 0 or var.snapshot_oneshot),
                override_vuln_pct=st_eff * var.prog_vuln_step,
                skip_gnb_vuln=True,
            )
        else:
            mn, md, mx, fl_m, bh_sw, bf_m, gd_m = _calc_potency_hit(
                spec, p, aj, dj, eff_att, dfn, guard_used, guard_ignore, srcs,
                allow_oneshots=(hi == 0 or var.snapshot_oneshot),
                override_vuln_pct=override_v,
                skip_gnb_vuln=skip_gnb_vuln,
            )
        tot_mn += mn
        tot_md += md
        tot_mx += mx

    if var.flat_bonus > 0:
        fb = math.floor(var.flat_bonus)
        tot_mn += fb
        tot_md += fb
        tot_mx += fb

    # 分身の術追撃（物理WS・単体のみ・1アクション1回・風魔手裏剣/是生滅法は半減）
    if not aoe_mode and has_bunshin and extra_bunshin and b_left > 0:
        mult = extra_bunshin.extra_half_mult if action_id in extra_bunshin.extra_half_actions else 1.0
        emn, emd, emx, *_ = _calc_potency_hit(
            spec, extra_bunshin.extra_pot * mult, aj, dj, eff_att, dfn, guard_used, extra_bunshin.extra_guard_ignore, srcs,
            allow_oneshots=False, override_vuln_pct=override_v, skip_gnb_vuln=skip_gnb_vuln,
        )
        tot_mn += emn
        tot_md += emd
        tot_mx += emx
        b_left -= 1
        _add_unique(srcs, extra_bunshin.src_id)
        if "extra_hit" not in transitions:
            transitions.append("extra_hit")

    # リース・オブ・ファイア追撃（攻撃魔法実行時に1回・周囲5m範囲・防御無視。aoe_mode では _calc_aoe_variants が円形5mバケットへ個別加算）
    if not aoe_mode and has_wreath and extra_wreath:
        emn, emd, emx, *_ = _calc_potency_hit(
            spec, extra_wreath.extra_pot, aj, dj, eff_att, dfn, guard_used, True, srcs,
            allow_oneshots=False, override_vuln_pct=override_v, skip_gnb_vuln=skip_gnb_vuln,
        )
        tot_mn += emn
        tot_md += emd
        tot_mx += emx
        _add_unique(srcs, extra_wreath.src_id)
        if "extra_hit" not in transitions:
            transitions.append("extra_hit")

    # モンク「急所経穴」追撃（次のウェポンスキルで1回発動・単体）
    if not aoe_mode and pressure_point and spec.mnk_pp_pot > 0 and act.acls == "ws":
        emn, emd, emx, *_ = _calc_potency_hit(
            spec, spec.mnk_pp_pot, aj, dj, eff_att, dfn, guard_used, False, srcs,
            allow_oneshots=False, override_vuln_pct=override_v, skip_gnb_vuln=skip_gnb_vuln,
        )
        tot_mn += emn
        tot_md += emd
        tot_mx += emx
        _add_unique(srcs, spec.mnk_pp_src)
        if "extra_hit" not in transitions:
            transitions.append("extra_hit")

    return HitResult(
        action_id=action_id,
        variant=var.key,
        kind=var.kind,
        min_dmg=tot_mn,
        mid_dmg=tot_md,
        max_dmg=tot_mx,
        instant_ko=False,
        guard_used=guard_used,
        transitions=transitions,
        src_ids=srcs,
        breakdown={"base": sum(pots) * spec.calc.potency_per_dmg + var.flat_bonus, "fl_mod": fl_m, "bh_sw": bh_sw, "buffs": bf_m, "guard": gd_m},
        hit_count=len(pots),
    )


def _step_wf_hits(spec: SimSpec, step: ComboStep) -> int:
    act = spec.actions.get(step.action_id)
    if not act:
        return 0
    v = next((x for x in act.variants if x.key == step.variant), act.variants[0])
    return v.wf_hits


def _step_aoe_wf_hits(spec: SimSpec, step: ComboStep) -> int:
    # 範囲（2体以上）時、スキャッターガンは1ヒットのみ（他は主対象命中数）
    if step.action_id == "MCH-A02":
        return 1
    return _step_wf_hits(spec, step)


def _auto_wf_window(spec: SimSpec, steps: list[ComboStep], idx: int, *, aoe: bool = False) -> tuple[int, int, int]:
    # 前方優先（ワイルドファイア → 攻撃...）、後続0ヒットなら後方走査（攻撃... → ワイルドファイア）
    # 戻り値: (カウント, 付与時点の攻撃側スナップショット添字, 起爆ステップ添字)
    hit_fn = _step_aoe_wf_hits if aoe else _step_wf_hits
    fwd = 0
    end_j = idx
    for j in range(idx + 1, len(steps)):
        if steps[j].action_id == "MCH-A05":
            break
        h = hit_fn(spec, steps[j])
        if h > 0:
            fwd += h
            end_j = j
            if fwd >= spec.mch_wf_max_hits:
                break
    if fwd > 0:
        return min(spec.mch_wf_max_hits, fwd), idx, end_j
    bwd = 0
    start_j = idx
    for j in range(idx - 1, -1, -1):
        if steps[j].action_id == "MCH-A05":
            break
        h = hit_fn(spec, steps[j])
        if h > 0:
            bwd += h
            start_j = j
            if bwd >= spec.mch_wf_max_hits:
                break
    if bwd > 0:
        return min(spec.mch_wf_max_hits, bwd), start_j, idx
    return 0, idx, idx


def _aoe_step_variant(act: ActionSpec, vkey: str) -> str:
    """単体コンボの選択バリアントから、周囲（2体目以降）に適用するバリアントキーを返す。"""
    if act.id == "MCH-A02":
        return "multi"
    if act.id == "MCH-A04":
        return "aoe"
    if act.id in ("SAM-A04", "SAM-A12"):
        return "falloff"
    if any(v.key == "falloff" for v in act.variants) and vkey != "dot":
        return "falloff"
    return vkey


def _bucket_label(shape: str, radius: int, sub: str) -> str:
    if shape == "circle":
        return L("円形") if radius <= 0 else F("円形{0}m", build.fmt(radius))
    if shape == "cone":
        return F("扇形{0}m", build.fmt(radius))
    if shape == "line":
        return L("直線") if radius <= 0 else F("直線{0}m", build.fmt(radius))
    if shape == "cross":
        return L("十字交差") if sub == "center" else F("十字{0}m", build.fmt(radius))
    return ""


def _shape_badge(a: ActionSpec) -> tuple[str, list[str]]:
    if a.shape == "single":
        return L("単体"), ([a.scope_src] if a.scope_src else [])
    if a.inner_radius > 0 and a.radius > 0 and a.id in ("DRG-LB02", "DNC-A13", "VPR-A28", "SGE-A09"):
        srcs = [s for s in (a.scope_src, a.inner_radius_src, a.radius_src) if s]
        return F("円形{0}m/{1}m", build.fmt(a.inner_radius), build.fmt(a.radius)), srcs
    srcs = [s for s in (a.scope_src, a.radius_src) if s]
    if a.shape == "circle":
        return (L("円形") if a.radius <= 0 else F("円形{0}m", build.fmt(a.radius))), srcs
    if a.shape == "cone" and a.radius > 0:
        return F("扇形{0}m", build.fmt(a.radius)), srcs
    if a.shape == "line":
        return (L("直線") if a.radius <= 0 else F("直線{0}m", build.fmt(a.radius))), srcs
    if a.shape == "cross" and a.radius > 0:
        return F("十字{0}m", build.fmt(a.radius)), srcs
    return L("円形"), srcs


def _aoe_svg(shape: str) -> str:
    if shape in ("single", "circle", "cone", "line", "cross"):
        return f'<svg class="aoe-ico" viewBox="0 0 16 16" aria-hidden="true"><use href="#aoe-{shape}"/></svg>'
    return ""


def _calc_aoe_variants(
    spec: SimSpec,
    valid_steps: list[ComboStep],
    att: AttackerState,
    dfn: DefenderState,
    max_hp: int,
    barrier_hp: int,
) -> list[AoeVariantResult]:
    """コンボ内の範囲ダメージを公式の範囲種別（形状・距離）ごとに整理して集計する。"""
    if not valid_steps:
        return []
    effective_hp = max_hp + barrier_hp
    aj = spec.jobs[att.job]
    dj = spec.jobs[dfn.job]
    has_sch_spread = any(s.action_id == "SCH-A04" for s in valid_steps)

    has_cross_split = any(s.action_id == "RDM-LB01" and s.variant == "cross" for s in valid_steps)
    # 同心円2ゾーン分割（外円に含まれる他の同心円スキルは内円にも合算する）
    circle_splits: dict[int, tuple[int, list[str]]] = {}
    for stp in valid_steps:
        a = spec.actions[stp.action_id]
        if a.inner_radius <= 0 or a.radius <= 0:
            continue
        is_split = (
            (a.id == "DRG-LB02" and stp.variant == "close")
            or (a.id == "DNC-A13" and stp.variant.endswith("c"))
            or (a.id == "VPR-A28" and stp.variant == "blood")
            or (a.id == "SGE-A09" and stp.variant == "base")
        )
        if is_split and a.radius not in circle_splits:
            circle_splits[a.radius] = (a.inner_radius, [s for s in (a.scope_src, a.inner_radius_src) if s])

    buckets: dict[tuple[str, int, str], dict[str, Any]] = {}

    def add_bucket(
        shape: str,
        radius: int,
        sub: str,
        lsrcs: list[str],
        hit: HitResult,
        *,
        propagate_inner: bool = True,
    ) -> None:
        key = (shape, radius, sub)
        b = buckets.get(key)
        if b is None:
            b = {"min": 0, "mid": 0, "max": 0, "ko": False, "lsrcs": [], "srcs": [dj.src_hp]}
            buckets[key] = b
        b["min"] += hit.min_dmg
        b["mid"] += hit.mid_dmg
        b["max"] += hit.max_dmg
        if hit.instant_ko:
            b["ko"] = True
        for s in lsrcs:
            _add_unique(b["lsrcs"], s)
            _add_unique(b["srcs"], s)
        for s in hit.src_ids:
            _add_unique(b["srcs"], s)
        if propagate_inner and shape == "circle" and sub == "" and radius in circle_splits:
            in_r, in_lsrcs = circle_splits[radius]
            add_bucket("circle", in_r, "", in_lsrcs, hit, propagate_inner=False)

    cur_att = AttackerState(
        job=att.job,
        battle_high=att.battle_high,
        sheer_will=att.sheer_will,
        buffs=tuple(b for b in att.buffs if b in spec.mods and mod_eligible(spec.mods[b], aj)),
        att_debuffs=tuple(att.att_debuffs),
    )
    aoe_def = DefenderState(
        job=dfn.job,
        battle_high=dfn.battle_high,
        guard=dfn.guard,
        snow_blessing=dfn.snow_blessing and spec.snow_enabled,
        mits=tuple(m for m in dfn.mits if m in spec.mods and mod_eligible(spec.mods[m], dj)),
        barriers=tuple(b for b in dfn.barriers if b in spec.mods and mod_eligible(spec.mods[b], dj)),
        target_debuffs=tuple(v for v in dfn.target_debuffs if v in spec.mods and mod_eligible(spec.mods[v], dj)),
        max_hp_up=dfn.max_hp_up,
    )
    shrapnel = _shrapnel_from_debuffs(spec, aoe_def.target_debuffs)
    aoe_def.target_debuffs = tuple(v for v in aoe_def.target_debuffs if spec.mods[v].excl_group != "gnb_shrapnel")
    bunshin_left = spec.mods["EXTRA-NIN-A07"].extra_stacks if ("EXTRA-NIN-A07" in cur_att.buffs and "EXTRA-NIN-A07" in spec.mods) else 0
    acclaim = -1
    pressure_point = False
    war_release = False
    aoe_tot_mid = 0
    att_snaps: list[AttackerState] = []
    wf_deferred_by_end: dict[int, list[tuple[str, int, AttackerState]]] = {}
    extra_wreath = spec.mods.get("EXTRA-BLM-A17")
    sch_deploy = spec.actions.get("SCH-A04")
    wf_act = spec.actions.get("MCH-A05")

    for i, step in enumerate(valid_steps):
        att_snaps.append(AttackerState(cur_att.job, cur_att.battle_high, cur_att.sheer_will, cur_att.buffs, cur_att.att_debuffs))
        act = spec.actions[step.action_id]
        eff_step_var = "alt" if (step.action_id in WAR_RELEASE_ACTIONS and war_release and step.variant == "base") else step.variant
        var_obj = next((v for v in act.variants if v.key == eff_step_var), act.variants[0])
        is_aoe_step = (act.scope == "aoe") or (act.id == "SCH-A03" and has_sch_spread)

        if step.action_id == "WAR-LB01":
            if aoe_def.guard != "none":
                aoe_def.guard = "none"
            war_release = True
        elif is_aoe_step and var_obj.kind == "wildfire" and var_obj.fixed_count == 0:
            wf_cnt, wf_att_idx, wf_def_idx = _auto_wf_window(spec, valid_steps, i, aoe=True)
            wf_att = att_snaps[wf_att_idx]
            if wf_def_idx > i:
                wf_deferred_by_end.setdefault(wf_def_idx, []).append((step.variant, wf_cnt, wf_att))
                continue
            if wf_cnt > 0:
                wh = calc_hit(
                    spec, step.action_id, step.variant, wf_att, aoe_def,
                    target_max_hp=max_hp, wf_count=wf_cnt,
                    shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True,
                )
                lsrcs = [s for s in (act.scope_src, act.radius_src) if s]
                add_bucket(act.shape, act.radius, "", lsrcs, wh, propagate_inner=True)
                aoe_tot_mid += wh.mid_dmg
        elif is_aoe_step and var_obj.kind != "none":
            rem_hp_mid = max(0.0, float(max_hp - max(0, aoe_tot_mid - barrier_hp)))
            force_kuz = var_obj.auto_kuzushi and ("BUFF-SAM-A06" in cur_att.buffs)
            outer_lsrcs = [s for s in (act.scope_src, act.radius_src) if s]
            inner_lsrcs = [s for s in (act.scope_src, act.inner_radius_src) if s]

            last_hit: HitResult | None = None
            if act.id == "DRG-LB02":
                hb = calc_hit(spec, act.id, "base", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                if step.variant == "close":
                    hc = calc_hit(spec, act.id, "close", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                    add_bucket("circle", act.inner_radius, "", inner_lsrcs, hc, propagate_inner=False)
                    add_bucket("circle", act.radius, "", outer_lsrcs, hb, propagate_inner=False)
                else:
                    add_bucket("circle", act.radius, "", outer_lsrcs, hb, propagate_inner=True)
                last_hit = hb
            elif act.id == "DNC-A13":
                bk = "auto" if step.variant.startswith("auto") else step.variant.rstrip("c")
                hb = calc_hit(spec, act.id, bk, cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, acclaim_stacks=acclaim, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                if step.variant.endswith("c"):
                    ck = "auto_c" if bk == "auto" else f"{bk}c"
                    hc = calc_hit(spec, act.id, ck, cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, acclaim_stacks=acclaim, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                    add_bucket("circle", act.inner_radius, "", inner_lsrcs, hc, propagate_inner=False)
                    add_bucket("circle", act.radius, "", outer_lsrcs, hb, propagate_inner=False)
                else:
                    add_bucket("circle", act.radius, "", outer_lsrcs, hb, propagate_inner=True)
                last_hit = hb
            elif act.id == "VPR-A28":
                if step.variant == "blood":
                    hi = calc_hit(spec, act.id, "blood", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                    ho = calc_hit(spec, act.id, "base", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                    add_bucket("circle", act.inner_radius, "", inner_lsrcs, hi, propagate_inner=False)
                    add_bucket("circle", act.radius, "", outer_lsrcs, ho, propagate_inner=False)
                    last_hit = ho
                else:
                    hi = calc_hit(spec, act.id, "base", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                    add_bucket("circle", act.inner_radius, "", inner_lsrcs, hi, propagate_inner=True)
                    last_hit = hi
            elif act.id == "SGE-A09" and step.variant != "dot":
                ho = calc_hit(spec, act.id, "falloff", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                if step.variant == "base":
                    hi = calc_hit(spec, act.id, "base", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                    add_bucket("circle", act.inner_radius, "", inner_lsrcs, hi, propagate_inner=False)
                    add_bucket("circle", act.radius, "", outer_lsrcs, ho, propagate_inner=False)
                else:
                    add_bucket("circle", act.radius, "", outer_lsrcs, ho, propagate_inner=True)
                last_hit = ho
            elif act.id == "RDM-LB01":
                ho = calc_hit(spec, act.id, "base", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                add_bucket("cross", act.radius, "", outer_lsrcs, ho, propagate_inner=False)
                if step.variant == "cross":
                    hc = calc_hit(spec, act.id, "cross", cur_att, aoe_def, rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True)
                    add_bucket("cross", act.radius, "center", ([act.scope_src] if act.scope_src else []), hc, propagate_inner=False)
                elif has_cross_split:
                    add_bucket("cross", act.radius, "center", ([act.scope_src] if act.scope_src else []), ho, propagate_inner=False)
                last_hit = ho
            else:
                eff_vkey = _aoe_step_variant(act, eff_step_var)
                hit = calc_hit(
                    spec, step.action_id, eff_vkey, cur_att, aoe_def,
                    rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp,
                    acclaim_stacks=acclaim, shrapnel_stacks=shrapnel,
                    bunshin_stacks=bunshin_left, pressure_point=False,
                    skip_gnb_vuln=True, force_kuzushi=force_kuz, aoe_mode=True,
                )
                if act.id == "SCH-A03" and has_sch_spread and sch_deploy is not None:
                    dsrcs = [s for s in (sch_deploy.scope_src, sch_deploy.radius_src) if s]
                    add_bucket(sch_deploy.shape, sch_deploy.radius, "", dsrcs, hit, propagate_inner=True)
                else:
                    add_bucket(act.shape, act.radius, "", outer_lsrcs, hit, propagate_inner=True)
                last_hit = hit

            if last_hit is not None:
                aoe_tot_mid += last_hit.mid_dmg
                if var_obj.prog_vuln_step > 0:
                    shrapnel = min(var_obj.prog_vuln_max, shrapnel + last_hit.hit_count)
            if act.guard_effect in ("break_before", "break_after") and aoe_def.guard != "none":
                aoe_def.guard = "none"
            elif act.guard_effect == "halve":
                if aoe_def.guard == "active":
                    aoe_def.guard = "halved"
                elif aoe_def.guard == "none" and act.on_hit_def_vuln and act.on_hit_def_vuln not in aoe_def.target_debuffs:
                    aoe_def.target_debuffs = tuple(_apply_excl(spec, list(aoe_def.target_debuffs), act.on_hit_def_vuln))
            else:
                eff_vk = _aoe_step_variant(act, eff_step_var)
                eff_vo = next((v for v in act.variants if v.key == eff_vk), var_obj)
                vuln_to_add = eff_vo.on_hit_def_vuln_override or act.on_hit_def_vuln
                if vuln_to_add and vuln_to_add not in aoe_def.target_debuffs:
                    aoe_def.target_debuffs = tuple(_apply_excl(spec, list(aoe_def.target_debuffs), vuln_to_add))

        # 攻撃魔法実行時の「リース・オブ・ファイア」追撃（周囲5mバケットへ個別加算）
        if (
            var_obj.kind == "potency"
            and act.acls == "magic"
            and extra_wreath
            and extra_wreath.extra_aoe
            and "EXTRA-BLM-A17" in cur_att.buffs
            and mod_eligible(extra_wreath, aj)
        ):
            eff_att = _filter_oneshots(spec, cur_att, act.acls)
            w_srcs: list[str] = [extra_wreath.src_id]
            emn, emd, emx, *_ = _calc_potency_hit(
                spec, extra_wreath.extra_pot, aj, dj, eff_att, aoe_def, aoe_def.guard, True, w_srcs,
                allow_oneshots=False,
                override_vuln_pct=(shrapnel * spec.gnb_vuln_step if shrapnel > 0 else None),
                skip_gnb_vuln=True,
            )
            w_hit = HitResult("BLM-A17", "extra", "potency", emn, emd, emx, False, aoe_def.guard, ["extra_hit"], w_srcs, {"base": extra_wreath.extra_pot * spec.calc.potency_per_dmg, "fl_mod": 1.0, "bh_sw": 1.0, "buffs": 1.0, "guard": 1.0}, hit_count=1)
            add_bucket(extra_wreath.extra_shape, extra_wreath.extra_radius, "", list(extra_wreath.extra_shape_srcs), w_hit, propagate_inner=True)

        # 攻撃側バフ・スタック遷移（単体限定の自己→対象デバフは周囲の範囲対象へ漏らさない）
        if var_obj.kind == "potency":
            if "EXTRA-NIN-A07" in cur_att.buffs and act.acls == "ws" and bunshin_left > 0:
                bunshin_left = max(0, bunshin_left - 1)
            if pressure_point and act.acls == "ws":
                pressure_point = False
            cur_att.buffs = tuple(
                b for b in cur_att.buffs
                if not (spec.mods.get(b) and spec.mods[b].one_shot and spec.mods[b].one_shot_cls == act.acls)
            )
        if var_obj.sets_pressure_point:
            pressure_point = True
        if var_obj.acclaim >= 0 and step.action_id == "DNC-A04":
            acclaim = var_obj.acclaim
        elif step.action_id == "DNC-A13":
            acclaim = -1
        if act.removes_att_buff and act.removes_att_buff in cur_att.buffs:
            cur_att.buffs = tuple(b for b in cur_att.buffs if b != act.removes_att_buff)
        if (
            act.on_hit_att_buff
            and act.on_hit_att_buff not in TARGET_SCOPED_SINGLE_ATT_BUFFS
            and not (act.on_hit_att_buff == "BUFF-SAM-A07" and "BUFF-SAM-A06" in cur_att.buffs)
            and act.on_hit_att_buff not in cur_att.buffs
        ):
            cur_att.buffs = tuple(_apply_excl(spec, list(cur_att.buffs), act.on_hit_att_buff))

        for wf_var, wf_c, wf_att in wf_deferred_by_end.pop(i, ()):
            if wf_c <= 0 or wf_act is None:
                continue
            wf_hit = calc_hit(
                spec, "MCH-A05", wf_var, wf_att, aoe_def,
                target_max_hp=max_hp, wf_count=wf_c,
                shrapnel_stacks=shrapnel, skip_gnb_vuln=True, aoe_mode=True,
            )
            wsrcs = [s for s in (wf_act.scope_src, wf_act.radius_src) if s]
            add_bucket(wf_act.shape, wf_act.radius, "", wsrcs, wf_hit, propagate_inner=True)
            aoe_tot_mid += wf_hit.mid_dmg

    if not buckets:
        return [AoeVariantResult("none", "", 0, 0.0, "survives", [], [dj.src_hp])]

    shape_order = {"circle": 1, "cone": 2, "line": 3, "cross": 4}
    out: list[AoeVariantResult] = []
    for (shape, radius, sub) in sorted(buckets, key=lambda k: (shape_order.get(k[0], 9), k[1], 1 if k[2] == "center" else 0)):
        b = buckets[(shape, radius, sub)]
        t_min, t_mid, t_max = b["min"], b["mid"], b["max"]
        if b["ko"] or t_min >= effective_hp:
            vd: Verdict = "guaranteed_ko"
        elif t_mid >= effective_hp:
            vd = "median_ko"
        elif t_max >= effective_hp:
            vd = "high_roll_ko"
        else:
            vd = "survives"
        pct = (t_mid * 100.0 / effective_hp) if effective_hp > 0 else 0.0
        out.append(AoeVariantResult(shape, _bucket_label(shape, radius, sub), t_mid, pct, vd, b["lsrcs"], b["srcs"]))
    return out


def calc_combo(spec: SimSpec, steps: list[ComboStep], att: AttackerState, dfn: DefenderState) -> ComboResult:
    """順序付きコンボ状態遷移（後続ステップのみへ副作用を伝播）。"""
    max_hp, barrier_hp, srcs = _calc_defender_hp(spec, dfn)
    effective_hp = max_hp + barrier_hp
    aj = spec.jobs[att.job]
    dj = spec.jobs[dfn.job]

    cur_att = AttackerState(
        job=att.job,
        battle_high=att.battle_high,
        sheer_will=att.sheer_will,
        buffs=tuple(b for b in att.buffs if b in spec.mods and mod_eligible(spec.mods[b], aj)),
        att_debuffs=tuple(att.att_debuffs),
    )
    cur_def = DefenderState(
        job=dfn.job,
        battle_high=dfn.battle_high,
        guard=dfn.guard,
        snow_blessing=dfn.snow_blessing and spec.snow_enabled,
        mits=tuple(m for m in dfn.mits if m in spec.mods and mod_eligible(spec.mods[m], dj)),
        barriers=tuple(b for b in dfn.barriers if b in spec.mods and mod_eligible(spec.mods[b], dj)),
        target_debuffs=tuple(v for v in dfn.target_debuffs if v in spec.mods and mod_eligible(spec.mods[v], dj)),
        max_hp_up=dfn.max_hp_up,
    )

    shrapnel = _shrapnel_from_debuffs(spec, cur_def.target_debuffs)
    cur_def.target_debuffs = tuple(v for v in cur_def.target_debuffs if spec.mods[v].excl_group != "gnb_shrapnel")
    bunshin_left = spec.mods["EXTRA-NIN-A07"].extra_stacks if ("EXTRA-NIN-A07" in cur_att.buffs and "EXTRA-NIN-A07" in spec.mods) else 0
    acclaim = -1
    pressure_point = False
    war_release = False
    dw_active = False
    dw_acc = [0, 0, 0]
    total_min = total_mid = total_max = 0
    instant_ko = False
    hit_results: list[HitResult] = []
    valid_steps = [s for s in steps if s.action_id in spec.actions]

    # デスワラント単独（後続にフェイトシールなし）の場合に後方集計できるよう事前確認
    has_fate_after = [any(valid_steps[j].action_id == "RPR-A14" for j in range(i + 1, len(valid_steps))) for i in range(len(valid_steps))]
    dw_deferred_idx: dict[int, int] = {}
    att_snaps: list[AttackerState] = []
    wf_deferred_by_end: dict[int, list[tuple[int, str, int, AttackerState]]] = {}

    for i, step in enumerate(valid_steps):
        att_snaps.append(AttackerState(cur_att.job, cur_att.battle_high, cur_att.sheer_will, cur_att.buffs, cur_att.att_debuffs))
        act = spec.actions[step.action_id]
        eff_step_var = "alt" if (step.action_id in WAR_RELEASE_ACTIONS and war_release and step.variant == "base") else step.variant
        var_obj = next((v for v in act.variants if v.key == eff_step_var), act.variants[0])
        rem_hp_mid = max(0.0, float(max_hp - max(0, total_mid - barrier_hp)))

        wf_cnt: int | None = None
        wf_att_override: AttackerState | None = None
        if var_obj.kind == "wildfire" and var_obj.fixed_count == 0:
            wf_cnt, wf_att_idx, wf_def_idx = _auto_wf_window(spec, valid_steps, i)
            wf_att_override = att_snaps[wf_att_idx]
            if wf_def_idx > i:
                placeholder = HitResult(step.action_id, var_obj.key, "wildfire", 0, 0, 0, False, cur_def.guard, [], list(var_obj.src_ids), {"base": 0.0, "fl_mod": 1.0, "bh_sw": 1.0, "buffs": 1.0, "guard": 1.0}, hit_count=wf_cnt)
                wf_deferred_by_end.setdefault(wf_def_idx, []).append((len(hit_results), step.variant, wf_cnt, wf_att_override))
                hit_results.append(placeholder)
                continue
        force_kuz = var_obj.auto_kuzushi and ("BUFF-SAM-A06" in cur_att.buffs)

        if step.action_id == "RPR-A07":
            # デスワラント: 開始印（フェイトシールが後続にあればそこで起爆、なければコンボ末尾で集計してここへ反映）
            hit = HitResult(step.action_id, var_obj.key, "compile", 0, 0, 0, False, cur_def.guard, ["dw_start"], list(var_obj.src_ids), {"base": 0.0, "fl_mod": 1.0, "bh_sw": 1.0, "buffs": 1.0, "guard": 1.0}, hit_count=0)
            dw_active = True
            dw_acc = [0, 0, 0]
            if not has_fate_after[i]:
                dw_deferred_idx[i] = len(hit_results)
            for s in hit.src_ids:
                _add_unique(srcs, s)
            hit_results.append(hit)
            continue

        if step.action_id == "RPR-A14":
            comp = (dw_acc[0], dw_acc[1], dw_acc[2]) if dw_active else (total_min, total_mid, total_max)
            hit = calc_hit(
                spec, step.action_id, step.variant, cur_att, cur_def,
                rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp,
                shrapnel_stacks=shrapnel, skip_gnb_vuln=True, compile_dmg=comp,
            )
            dw_active = False
            dw_acc = [0, 0, 0]
        else:
            hit = calc_hit(
                spec, step.action_id, eff_step_var, wf_att_override or cur_att, cur_def,
                rem_hp_for_exec=rem_hp_mid, target_max_hp=max_hp,
                wf_count=wf_cnt, acclaim_stacks=acclaim,
                shrapnel_stacks=shrapnel, bunshin_stacks=bunshin_left,
                pressure_point=pressure_point, skip_gnb_vuln=True, force_kuzushi=force_kuz,
            )

        for s in hit.src_ids:
            _add_unique(srcs, s)

        if step.action_id == "WAR-LB01":
            war_release = True
            hit.transitions.append("war_rel")

        # 消費・スタック遷移
        if var_obj.kind == "potency":
            # 分身消費（ウェポンスキルのみ・1アクション1スタック）
            if "EXTRA-NIN-A07" in cur_att.buffs and act.acls == "ws" and bunshin_left > 0:
                bunshin_left = max(0, bunshin_left - 1)
            # 急所経穴消費（ウェポンスキルのみ）
            if pressure_point and act.acls == "ws":
                pressure_point = False
            # 単発消費型バフ（鳳凰の舞=ウェポンスキル / デプラスマン=魔法）
            kept = []
            consumed_os = False
            for b in cur_att.buffs:
                bm = spec.mods.get(b)
                if bm and bm.one_shot and bm.one_shot_cls == act.acls:
                    consumed_os = True
                    continue
                kept.append(b)
            cur_att.buffs = tuple(kept)
            if consumed_os:
                hit.transitions.append("buff_rm")

        if var_obj.sets_pressure_point:
            pressure_point = True
        if var_obj.acclaim >= 0 and step.action_id == "DNC-A04":
            acclaim = var_obj.acclaim
        elif step.action_id == "DNC-A13":
            acclaim = -1

        if act.removes_att_buff and act.removes_att_buff in cur_att.buffs:
            cur_att.buffs = tuple(b for b in cur_att.buffs if b != act.removes_att_buff)
            hit.transitions.append("buff_rm")

        if var_obj.prog_vuln_step > 0:
            nxt = min(var_obj.prog_vuln_max, shrapnel + hit.hit_count)
            if nxt > shrapnel:
                hit.transitions.append("vuln_add")
            shrapnel = nxt

        if act.guard_effect == "break_before" and cur_def.guard != "none":
            cur_def.guard = "none"

        if act.guard_effect == "break_after" and cur_def.guard != "none":
            cur_def.guard = "none"
            hit.transitions.append("guard_break")
        elif act.guard_effect == "halve":
            if cur_def.guard == "active":
                cur_def.guard = "halved"
                hit.transitions.append("guard_halve")
            elif cur_def.guard == "none" and act.on_hit_def_vuln and act.on_hit_def_vuln not in cur_def.target_debuffs:
                cur_def.target_debuffs = tuple(_apply_excl(spec, list(cur_def.target_debuffs), act.on_hit_def_vuln))
                hit.transitions.append("vuln_add")
        else:
            vuln_to_add = var_obj.on_hit_def_vuln_override or act.on_hit_def_vuln
            if vuln_to_add and vuln_to_add not in cur_def.target_debuffs:
                cur_def.target_debuffs = tuple(_apply_excl(spec, list(cur_def.target_debuffs), vuln_to_add))
                hit.transitions.append("vuln_add")

        if (
            act.on_hit_att_buff
            # 峰打ち（崩し［弱］）は既に崩し付与中なら上書きしない
            and not (act.on_hit_att_buff == "BUFF-SAM-A07" and "BUFF-SAM-A06" in cur_att.buffs)
            and act.on_hit_att_buff not in cur_att.buffs
        ):
            cur_att.buffs = tuple(_apply_excl(spec, list(cur_att.buffs), act.on_hit_att_buff))
            hit.transitions.append("buff_add")

        if dw_active and var_obj.kind != "compile":
            dw_acc[0] += hit.min_dmg
            dw_acc[1] += hit.mid_dmg
            dw_acc[2] += hit.max_dmg

        total_min += hit.min_dmg
        total_mid += hit.mid_dmg
        total_max += hit.max_dmg
        if hit.instant_ko:
            instant_ko = True
        hit_results.append(hit)

        for pos, wf_var, wf_c, wf_att in wf_deferred_by_end.pop(i, ()):
            wf_hit = calc_hit(
                spec, "MCH-A05", wf_var, wf_att, cur_def,
                target_max_hp=max_hp, wf_count=wf_c,
                shrapnel_stacks=shrapnel, skip_gnb_vuln=True,
            )
            hit_results[pos] = wf_hit
            for s in wf_hit.src_ids:
                _add_unique(srcs, s)
            if dw_active:
                dw_acc[0] += wf_hit.min_dmg
                dw_acc[1] += wf_hit.mid_dmg
                dw_acc[2] += wf_hit.max_dmg
            total_min += wf_hit.min_dmg
            total_mid += wf_hit.mid_dmg
            total_max += wf_hit.max_dmg

    # フェイトシール無しでデスワラントが残った場合、末尾で蓄積分を反映
    if dw_active and dw_deferred_idx:
        last_dw_pos = list(dw_deferred_idx.values())[-1]
        dw_step = hit_results[last_dw_pos]
        dw_hit = calc_hit(
            spec, "RPR-A07", dw_step.variant, cur_att, cur_def,
            target_max_hp=max_hp, shrapnel_stacks=shrapnel, skip_gnb_vuln=True,
            compile_dmg=(dw_acc[0], dw_acc[1], dw_acc[2]),
        )
        dw_hit.transitions = ["dw_auto"]
        hit_results[last_dw_pos] = dw_hit
        total_min += dw_hit.min_dmg
        total_mid += dw_hit.mid_dmg
        total_max += dw_hit.max_dmg
        for s in dw_hit.src_ids:
            _add_unique(srcs, s)

    rem_min = min(0, effective_hp - total_max) if instant_ko else effective_hp - total_max
    rem_mid = min(0, effective_hp - total_mid) if instant_ko else effective_hp - total_mid
    rem_max = min(0, effective_hp - total_min) if instant_ko else effective_hp - total_min

    if instant_ko or total_min >= effective_hp:
        verdict: Verdict = "guaranteed_ko"
    elif total_mid >= effective_hp:
        verdict = "median_ko"
    elif total_max >= effective_hp:
        verdict = "high_roll_ko"
    else:
        verdict = "survives"

    aoe_variants = _calc_aoe_variants(spec, valid_steps, att, dfn, max_hp, barrier_hp)
    for av in aoe_variants:
        for s in av.src_ids:
            _add_unique(srcs, s)

    return ComboResult(
        max_hp=max_hp,
        barrier_hp=barrier_hp,
        effective_hp=effective_hp,
        total_min=total_min,
        total_mid=total_mid,
        total_max=total_max,
        pct_of_max=(total_mid * 100.0 / max_hp) if max_hp > 0 else 0.0,
        pct_of_eff=(total_mid * 100.0 / effective_hp) if effective_hp > 0 else 0.0,
        rem_min=rem_min,
        rem_mid=rem_mid,
        rem_max=rem_max,
        verdict=verdict,
        instant_ko=instant_ko,
        steps=hit_results,
        src_ids=srcs,
        aoe_variants=aoe_variants,
    )


def default_state(spec: SimSpec) -> SimUrlState:
    att = AttackerState(job=DEFAULT_ATT_JOB, battle_high=0, sheer_will=False)
    dfn = DefenderState(job=DEFAULT_DEF_JOB, battle_high=0, guard="none", snow_blessing=False)
    steps: list[ComboStep] = []
    for aid, var in (("DRG-A06", "base"), ("DRG-A13", "max"), ("DRG-LB02", "close")):
        if aid in spec.actions:
            steps.append(ComboStep(aid, var))
    return SimUrlState(att=att, dfn=dfn, steps=steps)


# ---------------------------------------------------------------- URLハッシュ直列化

_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_~-]+$")


def encode_hash(st: SimUrlState) -> str:
    a_flags = []
    if st.att.sheer_will:
        a_flags.append("SW")
    a_flags.extend(st.att.buffs)
    a_flags.extend(st.att.att_debuffs)

    d_flags = []
    if st.dfn.snow_blessing:
        d_flags.append("SN")
    if st.dfn.max_hp_up:
        d_flags.append("HU")
    d_flags.extend(st.dfn.mits)
    d_flags.extend(st.dfn.barriers)
    d_flags.extend(st.dfn.target_debuffs)

    parts = [
        f"a={st.att.job}.{st.att.battle_high}.{','.join(a_flags)}",
        f"d={st.dfn.job}.{st.dfn.battle_high}.{st.dfn.guard}.{','.join(d_flags)}",
        f"c={','.join(f'{s.action_id}~{s.variant}' for s in st.steps)}",
    ]
    return "#" + "&".join(parts)


def decode_hash(raw: str, spec: SimSpec) -> SimUrlState:
    base = default_state(spec)
    h = raw.lstrip("#").strip()
    if not h:
        return base
    kv: dict[str, str] = {}
    for pair in h.split("&"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            kv[k] = v

    att = AttackerState(job=base.att.job)
    dfn = DefenderState(job=base.dfn.job)
    steps: list[ComboStep] = []

    if "a" in kv:
        segs = kv["a"].split(".", 2)
        if segs and segs[0] in spec.jobs:
            att.job = segs[0]
        if len(segs) >= 2 and segs[1].isdigit():
            att.battle_high = max(0, min(5, int(segs[1])))
        aj = spec.jobs[att.job]
        if len(segs) >= 3 and segs[2]:
            buffs: list[str] = []
            debuffs: list[str] = []
            for tok in segs[2].split(","):
                if not _SAFE_TOKEN.match(tok):
                    continue
                if tok == "SW":
                    att.sheer_will = True
                elif tok in spec.mods:
                    m = spec.mods[tok]
                    if m.kind == "dmgdown":
                        if tok not in debuffs:
                            debuffs.append(tok)
                    elif m.kind in ("dmgup", "extra") and mod_eligible(m, aj):
                        buffs = _apply_excl(spec, buffs, tok)
            att.buffs = tuple(buffs)
            att.att_debuffs = tuple(debuffs)

    if "d" in kv:
        segs = kv["d"].split(".", 3)
        if segs and segs[0] in spec.jobs:
            dfn.job = segs[0]
        if len(segs) >= 2 and segs[1].isdigit():
            dfn.battle_high = max(0, min(5, int(segs[1])))
        if len(segs) >= 3 and segs[2] in ("none", "active", "halved"):
            dfn.guard = segs[2]  # type: ignore[assignment]
        dj = spec.jobs[dfn.job]
        if len(segs) >= 4 and segs[3]:
            mits: list[str] = []
            bars: list[str] = []
            vulns: list[str] = []
            for tok in segs[3].split(","):
                if not _SAFE_TOKEN.match(tok):
                    continue
                if tok == "SN" and spec.snow_enabled:
                    dfn.snow_blessing = True
                elif tok == "HU":
                    dfn.max_hp_up = True
                elif tok in spec.mods:
                    m = spec.mods[tok]
                    if not mod_eligible(m, dj):
                        continue
                    if m.kind == "mit":
                        mits = _apply_excl(spec, mits, tok)
                    elif m.kind.startswith("barrier_"):
                        bars = _apply_excl(spec, bars, tok)
                    elif m.kind == "vuln":
                        vulns = _apply_excl(spec, vulns, tok)
            dfn.mits = tuple(mits)
            dfn.barriers = tuple(bars)
            dfn.target_debuffs = tuple(vulns)

    if "c" in kv:
        if kv["c"]:
            for tok in kv["c"].split(","):
                if "~" not in tok:
                    continue
                aid, var = tok.split("~", 1)
                if aid in spec.actions and _SAFE_TOKEN.match(var):
                    valid_vars = {v.key for v in spec.actions[aid].variants}
                    steps.append(ComboStep(aid, var if var in valid_vars else spec.actions[aid].variants[0].key))
    else:
        steps = base.steps if att.job == base.att.job else []

    return SimUrlState(att=att, dfn=dfn, steps=steps)


# ---------------------------------------------------------------- JSON ペイロード & 画面生成


def build_payload_dict(spec: SimSpec) -> dict[str, Any]:
    return {
        "lang": spec.lang,
        "snowEnabled": spec.snow_enabled,
        "actionsPerTab": ACTIONS_PER_TAB,
        "comboPerPage": COMBO_PER_PAGE,
        "roles": [r[0] for r in build.JOB_GROUPS],
        "roleLabels": {r[0]: L(r[0]) for r in build.JOB_GROUPS},
        "roleIcons": {r[0]: r[1] for r in build.JOB_GROUPS},
        "calc": {
            "potencyPerDmg": spec.calc.potency_per_dmg,
            "variancePct": spec.calc.variance_pct,
            "flModCombine": spec.calc.fl_mod_combine,
            "buffCombine": spec.calc.buff_combine,
            "guardHalfMode": spec.calc.guard_half_mode,
            "rounding": spec.calc.rounding,
            "barrierPotency": spec.calc.barrier_potency,
            "barrierBhApply": spec.calc.barrier_bh_apply,
            "sheltronBhApply": spec.calc.sheltron_bh_apply,
            "sheerWillCombine": spec.calc.sheer_will_combine,
            "guardMitPct": spec.calc.guard_mit_pct,
            "sheerWillMult": spec.calc.sheer_will_mult,
            "snowBarrierPct": spec.calc.snow_barrier_pct,
            "bhEffPct": spec.calc.bh_eff_pct,
            "mnkPpPot": spec.mnk_pp_pot,
            "gnbVulnStep": spec.gnb_vuln_step,
            "gnbVulnMax": spec.gnb_vuln_max,
            "mchWfMaxHits": spec.mch_wf_max_hits,
            "dncMaxAcclaim": spec.dnc_max_acclaim,
        },
        "jobs": {
            c: {
                "code": j.code,
                "role": j.role,
                "name": j.name,
                "maxHp": j.max_hp,
                "dmgMod": j.dmg_mod_pct,
                "takenMod": j.taken_mod_pct,
                "actions": spec.job_actions[c],
            }
            for c, j in spec.jobs.items()
        },
        "jobOrder": spec.job_order,
        "actions": {
            aid: {
                "id": a.id,
                "job": a.job,
                "name": a.name,
                "cat": a.category,
                "guard": a.guard_effect,
                "atype": a.atype,
                "acls": a.acls,
                "icon": a.icon,
                "attBuff": a.on_hit_att_buff,
                "defVuln": a.on_hit_def_vuln,
                "rmBuff": a.removes_att_buff,
                "scope": a.scope,
                "scopeSrc": a.scope_src,
                "shape": a.shape,
                "radius": a.radius,
                "innerRadius": a.inner_radius,
                "varHint": a.var_hint,
                "variants": [
                    {
                        "key": v.key,
                        "label": v.label,
                        "kind": v.kind,
                        "pot": v.potency,
                        "hits": v.hits,
                        "execPct": v.exec_pct,
                        "vulnOverride": v.on_hit_def_vuln_override,
                        "wfHits": v.wf_hits,
                        "fixedCount": v.fixed_count,
                        "progStep": v.prog_vuln_step,
                        "progMax": v.prog_vuln_max,
                        "acclaim": v.acclaim,
                        "compilePct": v.compile_pct,
                        "isClose": v.is_close,
                        "closeMult": v.close_mult,
                        "setsPp": v.sets_pressure_point,
                        "autoKuzushi": v.auto_kuzushi,
                        "kuzushiPct": v.kuzushi_pct,
                        "scaleMode": v.scale_mode,
                        "scaleMin": v.scale_min_pot,
                        "scaleMax": v.scale_max_pot,
                        "scaleThr": v.scale_thr,
                        "flatBonus": v.flat_bonus,
                        "dotPot": v.dot_pot,
                        "dotTicks": v.dot_ticks,
                        "snapOs": v.snapshot_oneshot,
                    }
                    for v in a.variants
                ],
            }
            for aid, a in spec.actions.items()
        },
        "mods": {
            mid: {
                "id": m.id,
                "name": m.name,
                "kind": m.kind,
                "val": m.value,
                "owner": m.owner_job,
                "ownerRole": m.owner_role,
                "scope": m.scope,
                "oneShot": m.one_shot,
                "oneShotCls": m.one_shot_cls,
                "comboOnly": m.combo_only,
                "excl": m.excl_group,
                "icon": m.icon,
                "extraPot": m.extra_pot,
                "extraStacks": m.extra_stacks,
                "extraHalf": list(m.extra_half_actions),
                "extraHalfMult": m.extra_half_mult,
                "extraGuardIgnore": m.extra_guard_ignore,
                "extraAtype": m.extra_atype,
                "extraAcls": m.extra_acls,
                "extraAoe": m.extra_aoe,
                "extraShape": m.extra_shape,
                "extraRadius": m.extra_radius,
            }
            for mid, m in spec.mods.items()
        },
        "defaultState": {
            "att": {"job": DEFAULT_ATT_JOB, "bh": 0, "sw": False, "buffs": [], "debuffs": []},
            "dfn": {"job": DEFAULT_DEF_JOB, "bh": 0, "guard": "none", "snow": False, "hpUp": False, "mits": [], "bars": [], "vulns": []},
            "steps": [{"id": s.action_id, "v": s.variant} for s in default_state(spec).steps],
        },
        "i18n": {
            "lang": spec.lang,
            "none": L("なし"),
            "maxHp": L("最大HP"),
            "barrier": L("バリア"),
            "effectiveHp": L("実効HP"),
            "dmgDealt": L("与ダメ"),
            "dmgTaken": L("被ダメ"),
            "potency": L("威力"),
            "guard": L("防御"),
            "guardHalved": L("防御(半減)"),
            "guardIgnore": L("防御無視"),
            "guardBreak": L("防御解除"),
            "guardHalve": L("防御半減"),
            "buffAdd": L("強化付与"),
            "buffRm": L("強化消費"),
            "vulnAdd": L("被ダメ増"),
            "extraHit": L("追撃"),
            "dwStart": L("蓄積開始"),
            "dwAuto": L("自動起爆"),
            "debuffOnly": L("弱体"),
            "instantKo": L("即死"),
            "execPct": L("最大HP割合"),
            "sheerWill": L("不退転"),
            "snowBlessing": L("雪精の祝福"),
            "tabNormal": L("通常"),
            "tabLbRole": L("LB・ロール"),
            "verdictGuaranteed": L("確殺"),
            "verdictMedian": L("中央値撃破"),
            "verdictHighRoll": L("上限のみ撃破"),
            "verdictSurvives": L("生存"),
            "verdictKo": L("撃破"),
            "remaining": L("残"),
            "overkill": L("超過"),
            "emptyCombo": L("スキルを押すとコンボに追加されます"),
            "bh": L("高揚"),
            "clear": L("クリア"),
            "close": L("閉じる"),
            "swap": L("入替"),
            "pickJob": L("ジョブ選択"),
            "attMods": L("バフ・シナジー・弱体"),
            "defMods": L("軽減・バリア・被弱体"),
            "breakdown": L("計算式・倍率の内訳"),
            "add": L("追加"),
            "selfBuffs": L("自ジョブ固有"),
            "allyBuffs": L("味方シナジー"),
            "roleMods": L("ロールアクション"),
            "debuffs": L("弱体"),
            "barriers": L("バリア"),
            "mitigations": L("軽減"),
            "targetDebuffs": L("被デバフ"),
            "flMod": L("FL補正"),
            "bhSw": L("高揚・不退転"),
            "buffTotal": L("バフ・軽減"),
            "guardFactor": L("防御係数"),
            "modeAdd": L("加算"),
            "modeMul": L("乗算"),
            "modeHalveMit": L("軽減率半減"),
            "modeDoubleDmg": L("被ダメ倍率2倍"),
            "modeFinalFloor": L("最終切り捨て"),
            "modeStepFloor": L("段階切り捨て"),
            "provisional": L("未公表の計算規則は暫定値です（確認リストで実測後に更新予定）"),
            "noSteps": L("コンボがありません"),
            "title": L("ダメージ計算｜フロントライン早見表"),
            "hpUp": L("最大HP上昇"),
            "variance": L("乱数幅"),
            "potPerDmg": L("威力換算"),
            "single": L("単体"),
            "aoe": L("範囲"),
            "circle": L("円形"),
            "circleM": L("円形{0}m"),
            "circleDualM": L("円形{0}m/{1}m"),
            "coneM": L("扇形{0}m"),
            "line": L("直線"),
            "lineM": L("直線{0}m"),
            "crossM": L("十字{0}m"),
            "crossCenter": L("十字交差"),
            "min": L("最小"),
            "max": L("最大"),
            "base": L("通常"),
            "falloff": L("減衰"),
            "closeRange": L("至近"),
            "blood": L("蛇血"),
            "cross": L("十字"),
            "kuzushi": L("崩し"),
            "execRange": L("即死圏内"),
            "main": L("主対象"),
            "aoeSurround": L("周囲"),
            "multi": L("複数"),
            "beta": L("ベータ版"),
            "pickVar": L("条件を選択"),
            "release": L("解放"),
            "nextWsBuff": L("次WS+{0}%"),
            "nextMagicBuff": L("次魔法+{0}%"),
            "selfSide": L("自分"),
            "defSide": L("相手"),
            "comboTotal": L("コンボ合計"),
            "simName": L("ダメージ計算"),
            "shareCard": L("共有カード"),
            "share": L("共有"),
            "copyImg": L("画像をコピー"),
            "savePng": L("PNGを保存"),
            "postX": L("Xでポスト"),
            "imgCopied": L("画像をコピーしました"),
            "pngSaved": L("PNGを保存しました"),
            "copyFailed": L("コピーできませんでした"),
            "cardHint": L("コピーした画像を X や Discord にそのまま貼り付けられます"),
        },
    }


def build_payload_json(spec: SimSpec) -> str:
    return json.dumps(build_payload_dict(spec), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _verdict_label(v: Verdict, has_var: bool) -> str:
    if not has_var:
        return L("撃破") if v != "survives" else L("生存")
    return {
        "guaranteed_ko": L("確殺"),
        "median_ko": L("中央値撃破"),
        "high_roll_ko": L("上限のみ撃破"),
        "survives": L("生存"),
    }[v]


def _render_bh_btns(spec: SimSpec, prefix: str, selected: int, ap: str) -> str:
    roman = ["", "I", "II", "III", "IV", "V"]
    out = []
    for i in range(6):
        on = " on" if i == selected else ""
        pressed = "true" if i == selected else "false"
        if i == 0:
            out.append(
                f'<button type="button" class="s-chip bh{on}" data-{prefix}-bh="0" aria-pressed="{pressed}">'
                f'{build.esc(L("無"))}</button>'
            )
        else:
            # 韓国語の公式は「투쟁심 상승 1」のようにアラビア数字。ほかの言語はローマ数字
            name = F("戦意高揚{0}", str(i) if i18n.lang() == "ko" else roman[i])
            eff = build.fmt(spec.calc.bh_eff_pct[i])
            tip = f"{name} (+{eff}%)"
            out.append(
                f'<button type="button" class="s-chip bh{on}" data-{prefix}-bh="{i}" '
                f'data-src="COM-BH-L{i}-EFF" title="{build.esc(tip)}" aria-pressed="{pressed}">'
                f'<img class="bh-ico" src="{ap}assets/img/bh{i}.png" alt="{build.esc(name)}"></button>'
            )
    return "".join(out)


def _skill_tabs(spec: SimSpec, job_code: str) -> list[tuple[str, str, list[str]]]:
    aids = spec.job_actions[job_code]
    normals = [a for a in aids if spec.actions[a].category == "normal"]
    lb_base = [a for a in aids if spec.actions[a].category == "lb" and "-LB" in a]
    lb_derived = [a for a in aids if spec.actions[a].category == "lb" and "-LB" not in a]
    roles = [a for a in aids if spec.actions[a].category == "role"]
    lb_roles = [*lb_base, *lb_derived, *roles]
    tabs: list[tuple[str, str, list[str]]] = []
    if len(normals) <= ACTIONS_PER_TAB:
        tabs.append(("n0", L("通常"), normals))
    else:
        for i in range(0, len(normals), ACTIONS_PER_TAB):
            idx = i // ACTIONS_PER_TAB + 1
            tabs.append((f"n{idx - 1}", f"{L('通常')}{build.esc(' ')}<span data-ui=\"{idx}\">{idx}</span>", normals[i : i + ACTIONS_PER_TAB]))
    if len(lb_roles) <= ACTIONS_PER_TAB:
        tabs.append(("lr", L("LB・ロール"), lb_roles))
    else:
        for i in range(0, len(lb_roles), ACTIONS_PER_TAB):
            idx = i // ACTIONS_PER_TAB + 1
            tid = "lr" if idx == 1 else f"lr{idx - 1}"
            tabs.append((tid, f"{L('LB・ロール')}{build.esc(' ')}<span data-ui=\"{idx}\">{idx}</span>", lb_roles[i : i + ACTIONS_PER_TAB]))
    return tabs


def _fmt_pot_meta(v: VariantSpec, act: ActionSpec) -> str:
    if v.kind == "none":
        return H("解放") if act.id == "WAR-LB01" else H("弱体")
    if v.kind == "fixed_hp_pct":
        return f"{H('最大HP割合')} <span data-src=\"{build.esc(' '.join(v.src_ids))}\">{build.fmt(v.exec_pct)}%</span>"
    src_a = build.esc(" ".join(v.src_ids))
    if v.dot_ticks > 0 and v.dot_pot > 0 and v.hits:
        return f"{H('威力')} <span data-src=\"{src_a}\">{build.fmt(round(v.hits[0]))}+{build.fmt(round(v.dot_pot))}×{v.dot_ticks}</span>"
    if len(v.hits) > 1 and all(abs(x - v.hits[0]) < 1e-9 for x in v.hits):
        return f"{H('威力')} <span data-src=\"{src_a}\">{build.fmt(round(v.hits[0]))}×{len(v.hits)}</span>"
    bonus = f" +{build.fmt(round(v.flat_bonus))}" if v.flat_bonus > 0 else ""
    return f"{H('威力')} <span data-src=\"{src_a}\">{build.fmt(round(v.potency))}{bonus}</span>"


def _trans_label(t: str) -> str:
    return {
        "guard_break": L("防御解除"),
        "guard_halve": L("防御半減"),
        "buff_add": L("強化付与"),
        "buff_rm": L("強化消費"),
        "vuln_add": L("被ダメ増"),
        "extra_hit": L("追撃"),
        "dw_start": L("蓄積開始"),
        "dw_auto": L("自動起爆"),
        "exec": L("即死"),
        "war_rel": L("解放"),
    }.get(t, t)


def _alt_variant_for_row(act: ActionSpec, cur_var: VariantSpec) -> VariantSpec | None:
    by_key = {v.key: v for v in act.variants}
    target_key: str | None = None
    if act.id == "MCH-A02":
        target_key = "multi" if cur_var.key == "single" else "single"
    elif act.id == "MCH-A04":
        target_key = "aoe" if cur_var.key == "main" else "main"
    elif cur_var.key in ("dot", "ana_dot"):
        target_key = None
    elif "falloff" in by_key:
        target_key = "falloff" if cur_var.key == "base" else ("base" if cur_var.key == "falloff" else None)
    elif act.id == "DRG-LB02":
        target_key = "close" if cur_var.key == "base" else "base"
    elif act.id == "DNC-A13":
        if cur_var.key.startswith("auto"):
            target_key = "auto" if cur_var.key == "auto_c" else "auto_c"
        else:
            target_key = cur_var.key[:-1] if cur_var.key.endswith("c") else f"{cur_var.key}c"
    elif act.id == "VPR-A28":
        target_key = "blood" if cur_var.key == "base" else "base"
    elif act.id == "RDM-LB01":
        target_key = "cross" if cur_var.key == "base" else "base"
    elif act.id == "PLD-A08":
        target_key = "half" if cur_var.key == "full" else "full"
    elif act.id == "MNK-A13":
        target_key = "a100" if cur_var.key == "base" else "base"
    elif "alt" in by_key:
        target_key = "alt" if cur_var.key == "base" else "base"
    elif "ana" in by_key:
        target_key = "ana" if cur_var.key == "base" else ("base" if cur_var.key == "ana" else None)
    elif "recit" in by_key:
        target_key = "recit" if cur_var.key == "base" else ("base" if cur_var.key == "recit" else None)
    elif "lowhp" in by_key:
        target_key = "lowhp" if cur_var.key == "base" else "base"
    elif "direct" in by_key:
        target_key = "direct" if cur_var.key == "base" else "base"
    elif "t1" in by_key:
        target_key = "t1" if cur_var.key != "t1" else "base"
    elif "min" in by_key and "max" in by_key:
        target_key = "min" if cur_var.key == "max" else "max"
    return by_key.get(target_key) if target_key else None


def _render_aoe_block(aoe_variants: list[AoeVariantResult], has_var: bool) -> str:
    if not aoe_variants:
        return ""
    if len(aoe_variants) == 1:
        av = aoe_variants[0]
        src_a = build.esc(" ".join(av.src_ids))
        lbl_src = f' data-src="{build.esc(" ".join(av.label_srcs))}"' if av.label_srcs else ""
        lbl = f'<span class="cb-aoe-lbl"{lbl_src}>{_aoe_svg(av.shape)}{build.esc(av.label)}</span>' if av.label else ""
        badge = f'<span class="cb-verdict mini {av.verdict}">{build.esc(_verdict_label(av.verdict, has_var))}</span>' if av.total_mid > 0 else ""
        return (
            f'<div class="cb-aoe-one"><span class="cb-scope-tag aoe">{H("範囲")}</span>{lbl}'
            f'<strong data-src="{src_a}">{build.fmt(av.total_mid)}</strong>{badge}</div>'
        )
    rows = "".join(
        f'<div class="cb-aoe-row">'
        f'<span class="cb-aoe-lbl"{f" data-src={chr(34)}{build.esc(chr(32).join(av.label_srcs))}{chr(34)}" if av.label_srcs else ""}>'
        f'{_aoe_svg(av.shape)}{build.esc(av.label)}</span>'
        f'<span class="cb-aoe-val"><strong data-src="{build.esc(" ".join(av.src_ids))}">{build.fmt(av.total_mid)}</strong></span></div>'
        for av in aoe_variants
    )
    return f'<div class="cb-aoe-hd"><span class="cb-scope-tag aoe">{H("範囲")}</span></div><div class="cb-aoe-list">{rows}</div>'


def sim_page(d: build.Data, prefix: str, *, root: str | None = None) -> str:
    """ダメージ計算ページのパネル HTML（初期状態は Python 基準計算で描画し data-src / data-ui を全数値へ付与）。"""
    spec = load_sim_spec(d, i18n.lang())
    st = default_state(spec)
    res = calc_combo(spec, st.steps, st.att, st.dfn)
    aj = spec.jobs[st.att.job]
    dj = spec.jobs[st.dfn.job]
    has_var = spec.calc.variance_pct > 0
    ap = build.ap(prefix) if root is None else root

    hdr = (
        f'<header class="hdr">'
        f'<div class="title"><h1>{H("ダメージ計算")}<small>{H("フロントライン")}</small></h1></div>'
        f'<a class="sim-warn" href="{prefix}unknowns/">{H("ベータ版")}</a>'
        f'{build.nav(d, "sim", prefix, "sim/", root=ap)}</header>'
    )

    att_dmg_str = build.signed(aj.dmg_mod_pct) + "%"
    def_tkn_str = build.signed(dj.taken_mod_pct) + "%"
    snow_btn = (
        f'<button type="button" class="s-chip" data-toggle="snow" aria-pressed="false">'
        f'<svg class="m-ico" viewBox="0 0 64 64" aria-hidden="true"><use href="#i-snow"/></svg>'
        f'{build.esc(L("雪精の祝福"))} <span data-src="TRI-SNOW-BARRIER-PCT">{build.fmt(spec.calc.snow_barrier_pct or 0)}%</span></button>'
        if spec.snow_enabled
        else ""
    )

    cfg_col = (
        '<section class="col sim-cfg">'
        '<div class="card sim-card sim-att">'
        f'<h2><span class="ttl">{H("自分")}</span>'
        f'<button type="button" class="sim-job-btn" data-open-pop="job-att">'
        f'<img id="sim-att-img" src="{ap}assets/img/job_{aj.code}.png" alt="">'
        f'<span id="sim-att-name">{build.esc(aj.name)}</span>'
        f'<span class="jmod" id="sim-att-mod" data-src="{aj.src_dmg}">{att_dmg_str}</span></button></h2>'
        f'<div class="sim-row"><span class="slbl">{H("高揚")}</span><div class="sim-bhs">{_render_bh_btns(spec, "att", st.att.battle_high, ap)}</div></div>'
        '<div class="sim-row sim-chips">'
        f'<button type="button" class="s-chip" data-toggle="sw" aria-pressed="false">'
        f'<svg class="m-ico" viewBox="0 0 64 64" aria-hidden="true"><use href="#i-sheer-will"/></svg>'
        f'{build.esc(L("不退転"))} <span data-src="SEC-SHEER-WILL-MULT">×{build.fmt(spec.calc.sheer_will_mult)}</span></button>'
        f'<button type="button" class="s-pop-btn" data-open-pop="mods-att">{H("バフ・シナジー")} (<span id="sim-att-cnt" data-ui="0">0</span>)</button>'
        f'<button type="button" class="s-chip del" data-action="clear-att" title="{build.esc(L("自分の高揚・バフ・弱体をクリア"))}" disabled>{H("クリア")}</button>'
        '</div>'
        '<div class="sim-active" id="sim-att-active"></div>'
        '</div>'
        f'<div class="sim-swap-wrap"><button type="button" class="sim-swap" data-action="swap" title="{build.esc(L("攻守を入れ替える"))}">⇄ {H("入替")}</button></div>'
        '<div class="card sim-card sim-def">'
        f'<h2><span class="ttl">{H("相手")}</span>'
        f'<button type="button" class="sim-job-btn" data-open-pop="job-def">'
        f'<img id="sim-def-img" src="{ap}assets/img/job_{dj.code}.png" alt="">'
        f'<span id="sim-def-name">{build.esc(dj.name)}</span>'
        f'<span class="jmod" id="sim-def-mod" data-src="{dj.src_taken}">{def_tkn_str}</span></button></h2>'
        f'<div class="sim-row sim-hp-line"><span>{H("最大HP")} <strong id="sim-def-hp" data-src="{dj.src_hp}">{build.fmt(res.max_hp)}</strong></span>'
        f'<span>{H("バリア")} <strong id="sim-def-bar" data-ui="0">{build.fmt(res.barrier_hp)}</strong></span></div>'
        f'<div class="sim-row"><span class="slbl">{H("高揚")}</span><div class="sim-bhs">{_render_bh_btns(spec, "def", st.dfn.battle_high, ap)}</div></div>'
        '<div class="sim-row sim-chips">'
        f'<button type="button" class="s-chip" data-toggle="guard" aria-pressed="false">'
        f'<img class="m-ico" src="{ap}assets/img/pvp/CMN-GUARD.png" alt="">'
        f'{build.esc(L("防御"))} <span data-src="SIM-CMN-GUARD-MIT">{build.fmt(spec.calc.guard_mit_pct)}%</span></button>'
        f"{snow_btn}"
        f'<button type="button" class="s-pop-btn" data-open-pop="mods-def">{H("軽減・盾・弱体")} (<span id="sim-def-cnt" data-ui="0">0</span>)</button>'
        f'<button type="button" class="s-chip del" data-action="clear-def" title="{build.esc(L("相手の高揚・防御・軽減・弱体をクリア"))}" disabled>{H("クリア")}</button>'
        '</div>'
        '<div class="sim-active" id="sim-def-active"></div>'
        '</div>'
        '</section>'
    )

    tabs = _skill_tabs(spec, st.att.job)
    tabs_html = "".join(
        f'<button type="button" class="s-tab{" on" if i == 0 else ""}" data-tab="{tid}">{tlbl}</button>'
        for i, (tid, tlbl, _) in enumerate(tabs)
    )
    rows_html: list[str] = []
    for aid in tabs[0][2]:
        a = spec.actions[aid]
        v = a.variants[0]
        h = calc_hit(spec, aid, v.key, st.att, st.dfn, rem_hp_for_exec=res.max_hp, target_max_hp=res.max_hp)
        pct = h.mid_dmg * 100.0 / res.effective_hp if res.effective_hp else 0.0
        srcs_attr = build.esc(" ".join(h.src_ids))
        v_multi = " multi" if len(a.variants) >= 3 else ""
        vbtn = (
            f'<button type="button" class="s-var{v_multi}" data-cycle-var="{aid}" data-src="{build.esc(" ".join(v.src_ids))}">{build.esc(v.label)}</button>'
            if len(a.variants) > 1
            else ""
        )
        sc_txt, sc_srcs = _shape_badge(a)
        sc_src_attr = f' data-src="{build.esc(" ".join(sc_srcs))}"' if sc_srcs else ""
        sc_badge = f'<span class="sk-scope {a.scope}"{sc_src_attr}>{_aoe_svg(a.shape)}{build.esc(sc_txt)}</span>'
        os_mod = spec.mods.get(a.on_hit_att_buff) if a.on_hit_att_buff else None
        os_hint = ""
        if os_mod and os_mod.one_shot:
            os_tmpl = "次WS+{0}%" if os_mod.one_shot_cls == "ws" else "次魔法+{0}%"
            os_hint = f' · <span data-src="{os_mod.src_id}">{build.esc(F(os_tmpl, build.fmt(os_mod.value)))}</span>'
        elif os_mod and os_mod.combo_only:
            os_hint = f' · <span data-src="{os_mod.src_id}">{build.esc(L("与ダメ"))}+{build.fmt(os_mod.value)}%</span>'
        meta_txt = (
            sc_badge
            + _fmt_pot_meta(v, a)
            + (f" · {H('防御無視')}" if a.guard_effect == "ignore" else "")
            + (f" · {H('防御解除')}" if a.id == "WAR-LB01" else "")
            + os_hint
            + vbtn
        )
        alt_v = _alt_variant_for_row(a, v)
        if alt_v is not None:
            alt_h = calc_hit(spec, aid, alt_v.key, st.att, st.dfn, rem_hp_for_exec=res.max_hp, target_max_hp=res.max_hp)
            alt_srcs = build.esc(" ".join(alt_h.src_ids))
            alt_part = f'{build.esc(alt_v.label)} {build.fmt(alt_h.mid_dmg)} · '
            sub_srcs = f"{srcs_attr} {alt_srcs}"
        else:
            alt_part = ""
            sub_srcs = srcs_attr
        dmg_sub = (
            f'<small data-src="{sub_srcs}">{build.fmt(h.min_dmg)}–{build.fmt(h.max_dmg)} · {alt_part}{build.fmt1(pct)}%</small>'
            if has_var
            else f'<small data-src="{sub_srcs}">{alt_part}{build.fmt1(pct)}%</small>'
        )
        rows_html.append(
            f'<div class="sk-row" data-aid="{aid}">'
            f'<img class="sk-ico" src="{ap}assets/img/{a.icon}" alt="">'
            f'<div class="sk-info"><span class="sk-nm">{build.esc(a.name)}</span>'
            f'<span class="sk-meta">{meta_txt}</span></div>'
            f'<div class="sk-dmg"><strong data-src="{srcs_attr}">{build.fmt(h.mid_dmg)}</strong>{dmg_sub}</div>'
            f'<button type="button" class="sk-add" data-add="{aid}" aria-label="{build.esc(L("追加"))}">+</button></div>'
        )

    skills_col = (
        '<section class="col sim-skills"><div class="card sim-card">'
        f'<div class="sk-head"><h2><span class="ttl">{H("攻撃スキル")}</span></h2><div class="sk-tabs" id="sim-tabs">{tabs_html}</div></div>'
        f'<div class="sk-list" id="sim-sk-list">{"".join(rows_html)}</div>'
        '</div></section>'
    )

    tot_srcs = build.esc(" ".join(res.src_ids))
    v_cls = res.verdict
    v_lbl = _verdict_label(res.verdict, has_var)
    rng_html = (
        f'<div class="cb-rng" id="sim-cb-rng" data-src="{tot_srcs}">{build.fmt(res.total_min)}–{build.fmt(res.total_max)}</div>'
        if has_var
        else '<div class="cb-rng" id="sim-cb-rng" hidden></div>'
    )
    bar_w = 100.0 if res.instant_ko else min(100.0, res.pct_of_eff)
    c_items: list[str] = []
    for idx, (st_step, h) in enumerate(zip(st.steps, res.steps, strict=True), 1):
        a = spec.actions[st_step.action_id]
        v_obj = next((x for x in a.variants if x.key == h.variant), a.variants[0])
        if len(a.variants) > 1 and v_obj.label:
            cb_multi = " multi" if len(a.variants) >= 3 else ""
            vtag = f' <button type="button" class="cb-v{cb_multi}" data-step-var="{idx - 1}" data-src="{build.esc(" ".join(v_obj.src_ids))}">{build.esc(v_obj.label)}</button>'
        elif v_obj.label:
            vtag = f' <span class="cb-v" data-src="{build.esc(" ".join(v_obj.src_ids))}">{build.esc(v_obj.label)}</span>'
        else:
            vtag = ""
        tt_html = "".join(f'<span class="cb-t">{build.esc(_trans_label(x))}</span>' for x in h.transitions)
        c_items.append(
            f'<li class="cb-step">'
            f'<span class="cb-no" data-ui="{idx}">{idx}</span>'
            f'<span class="cb-nm"><img class="cb-ico" src="{ap}assets/img/{a.icon}" alt=""><span class="cb-act">{build.esc(a.name)}</span>{vtag}{tt_html}</span>'
            f'<span class="cb-dmg" data-src="{build.esc(" ".join(h.src_ids))}">{build.fmt(h.mid_dmg)}</span>'
            f'<button type="button" class="cb-btn" data-mv="{idx - 1}:-1" aria-label="↑">↑</button>'
            f'<button type="button" class="cb-btn" data-mv="{idx - 1}:1" aria-label="↓">↓</button>'
            f'<button type="button" class="cb-btn del" data-del="{idx - 1}" aria-label="×">×</button></li>'
        )

    combo_col = (
        '<section class="col sim-combo"><div class="card sim-card">'
        f'<div class="cb-head"><h2><span class="ttl">{H("コンボ合計")}</span></h2>'
        f'<div class="cb-acts"><button type="button" class="s-chip acc" data-open-pop="share-card">{H("画像共有")}</button>'
        f'<button type="button" class="s-chip del" data-action="clear">{H("クリア")}</button></div></div>'
        '<div class="cb-hero">'
        f'<span class="cb-scope-tag">{H("単体")}</span>'
        f'<div class="cb-tot" id="sim-cb-tot" data-src="{tot_srcs}">{build.fmt(res.total_mid)}</div>'
        f'<span class="cb-verdict {v_cls}" id="sim-cb-verdict">{build.esc(v_lbl)}</span>'
        '</div>'
        f'{rng_html}'
        '<div class="cb-subline">'
        f'<div class="cb-ratio" id="sim-cb-ratio">{H("実効HP")} <span data-src="{tot_srcs}">{build.fmt(res.effective_hp)}</span></div>'
        + (
            f'<div class="cb-rem" id="sim-cb-rem">{H("残")} <span data-src="{tot_srcs}">{build.fmt(res.rem_mid)}</span></div>'
            if res.rem_mid >= 0
            else f'<div class="cb-rem" id="sim-cb-rem">{H("超過")} <span data-src="{tot_srcs}">{build.fmt(-res.rem_mid)}</span></div>'
        )
        + '</div>'
        f'<div class="cb-bar"><i id="sim-cb-fill" style="width:{bar_w:.1f}%"></i></div>'
        f'<div class="cb-aoe" id="sim-cb-aoe">{_render_aoe_block(res.aoe_variants, has_var)}</div>'
        + f'<ul class="cb-list" id="sim-cb-list">{"".join(c_items)}</ul>'
        '<div class="cb-pager" id="sim-cb-pager" hidden></div>'
        f'<div class="cb-foot"><button type="button" class="s-pop-btn" data-open-pop="breakdown">{H("計算式・倍率の内訳")}</button></div>'
        '</div></section>'
    )

    pop_html = (
        '<div class="sim-pop-bg" id="sim-pop-bg" hidden>'
        '<div class="sim-pop" id="sim-pop" role="dialog" aria-modal="true">'
        '<div class="sim-pop-hdr"><h3 id="sim-pop-title"></h3>'
        f'<button type="button" class="sim-pop-close" data-close-pop aria-label="{build.esc(L("閉じる"))}">×</button></div>'
        '<div class="sim-pop-body" id="sim-pop-body"></div>'
        '</div></div>'
    )

    payload = build_payload_json(spec)
    sim_js = SIM_JS.replace("__SIM_DATA__", payload).replace("__ASSET_PREFIX__", json.dumps(ap))

    return (
        f'<div class="panel sim">{hdr}'
        f'<main class="main sim-main">{cfg_col}{skills_col}{combo_col}</main>'
        f'{pop_html}{build.footer(d, "sim/", prefix, root=ap)}{sim_js}</div>'
    )


SIM_JS = r"""<script>
(function () {
  var DATA = __SIM_DATA__;
  var AP = __ASSET_PREFIX__;
  var C = DATA.calc;
  var T = DATA.i18n;
  var st = cloneState(DATA.defaultState);
  var activeTab = 'n0';
  var comboPage = 0;
  var varSel = {};
  var popMode = null;
  var imgCache = {};
  var cardRenderSeq = 0;

  function cloneState(s) {
    return {
      att: { job: s.att.job, bh: s.att.bh, sw: !!s.att.sw, buffs: s.att.buffs.slice(), debuffs: s.att.debuffs.slice() },
      dfn: { job: s.dfn.job, bh: s.dfn.bh, guard: s.dfn.guard, snow: !!s.dfn.snow, hpUp: !!s.dfn.hpUp, mits: s.dfn.mits.slice(), bars: s.dfn.bars.slice(), vulns: s.dfn.vulns.slice() },
      steps: s.steps.map(function (x) { return { id: x.id, v: x.v }; })
    };
  }

  function esc(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function fmt(x) {
    var neg = x < 0;
    var a = Math.abs(x);
    var isInt = Math.abs(a - Math.round(a)) < 1e-9;
    var s = isInt ? String(Math.round(a)) : a.toFixed(2).replace(/\.?0+$/, '');
    var parts = s.split('.');
    var ip = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, DATA.lang === 'de' ? '.' : (DATA.lang === 'fr' ? '\u202f' : ','));
    var dec = parts.length > 1 ? ((DATA.lang === 'de' || DATA.lang === 'fr') ? ',' : '.') + parts[1] : '';
    return (neg ? '−' : '') + ip + dec;
  }

  function fmt1(x) {
    var s = x.toFixed(1).replace(/\.0$/, '');
    var parts = s.split('.');
    var ip = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, DATA.lang === 'de' ? '.' : (DATA.lang === 'fr' ? '\u202f' : ','));
    var dec = parts.length > 1 ? ((DATA.lang === 'de' || DATA.lang === 'fr') ? ',' : '.') + parts[1] : '';
    return ip + dec;
  }

  function signedPct(x) {
    if (x > 0) return '+' + fmt(x) + '%';
    if (x < 0) return '−' + fmt(Math.abs(x)) + '%';
    return '0%';
  }

  function uniq(arr) {
    var out = [];
    for (var i = 0; i < arr.length; i++) if (out.indexOf(arr[i]) < 0) out.push(arr[i]);
    return out;
  }

  function modEligible(m, j) {
    if (!m) return false;
    if (m.scope === 'self') return m.owner === j.code;
    if (m.scope === 'role') return m.ownerRole === j.role;
    return true;
  }

  function applyExcl(arr, newId) {
    var m = DATA.mods[newId];
    var grp = m ? m.excl : null;
    var out = grp ? arr.filter(function (x) { return !(DATA.mods[x] && DATA.mods[x].excl === grp); }) : arr.slice();
    if (out.indexOf(newId) < 0) out.push(newId);
    return out;
  }

  function stepRound(v) {
    return C.rounding === '段階切り捨て' ? Math.floor(v) : v;
  }

  function calcDefHp(dfn) {
    var j = DATA.jobs[dfn.job];
    var maxHp = j.maxHp;
    if (dfn.hpUp && DATA.mods['HPUP-WAR-LB01'] && modEligible(DATA.mods['HPUP-WAR-LB01'], j)) {
      maxHp = Math.floor(maxHp * (1 + DATA.mods['HPUP-WAR-LB01'].val / 100));
    }
    var bar = 0;
    if (dfn.snow && DATA.snowEnabled && C.snowBarrierPct !== null) {
      bar += Math.floor(maxHp * C.snowBarrierPct / 100);
    }
    var bhMult = 1 + (C.bhEffPct[Math.max(0, Math.min(5, dfn.bh))] || 0) / 100;
    var bs = uniq(dfn.bars);
    for (var i = 0; i < bs.length; i++) {
      var m = DATA.mods[bs[i]];
      if (!m || !modEligible(m, j)) continue;
      if (m.kind === 'barrier_pot') {
        bar += Math.floor(m.val * C.barrierPotency * (C.barrierBhApply ? bhMult : 1));
      } else if (m.kind === 'barrier_pct') {
        bar += Math.floor(maxHp * m.val / 100);
      } else if (m.kind === 'barrier_flat') {
        bar += Math.floor(m.val);
      }
    }
    return { maxHp: maxHp, bar: bar, eff: maxHp + bar };
  }

  function getVar(act, vKey) {
    for (var i = 0; i < act.variants.length; i++) if (act.variants[i].key === vKey) return act.variants[i];
    return act.variants[0];
  }

  function calcPotHit(pot, aj, dj, att, dfn, guardUsed, guardIgnore, allowOneshot, overrideVulnPct, skipGnbVuln) {
    var base = pot * C.potencyPerDmg;
    var cur = base;
    var fl = C.flModCombine === '加算'
      ? Math.max(0, 1 + (aj.dmgMod + dj.takenMod) / 100)
      : (1 + aj.dmgMod / 100) * (1 + dj.takenMod / 100);
    cur = stepRound(cur * fl);

    var bhPct = C.bhEffPct[Math.max(0, Math.min(5, att.bh))] || 0;
    var swBonus = att.sw ? (C.sheerWillMult - 1) : 0;
    var bhSw = C.sheerWillCombine === '加算'
      ? (1 + bhPct / 100 + swBonus)
      : (1 + bhPct / 100) * (1 + swBonus);
    cur = stepRound(cur * bhSw);

    var bf = 1, i, m, f;
    var bfs = uniq(att.buffs);
    for (i = 0; i < bfs.length; i++) {
      m = DATA.mods[bfs[i]];
      if (!m || m.kind !== 'dmgup' || !modEligible(m, aj)) continue;
      if (m.oneShot && !allowOneshot) continue;
      f = 1 + m.val / 100; bf *= f; cur = stepRound(cur * f);
    }
    var dds = uniq(att.debuffs);
    for (i = 0; i < dds.length; i++) {
      m = DATA.mods[dds[i]];
      if (m && m.kind === 'dmgdown') { f = Math.max(0, 1 - m.val / 100); bf *= f; cur = stepRound(cur * f); }
    }
    var vls = uniq(dfn.vulns);
    for (i = 0; i < vls.length; i++) {
      m = DATA.mods[vls[i]];
      if (!m || m.kind !== 'vuln' || !modEligible(m, dj)) continue;
      if (skipGnbVuln && m.excl === 'gnb_shrapnel') continue;
      f = 1 + m.val / 100; bf *= f; cur = stepRound(cur * f);
    }
    if (overrideVulnPct !== null && overrideVulnPct > 0) {
      f = 1 + overrideVulnPct / 100; bf *= f; cur = stepRound(cur * f);
    }
    var mts = uniq(dfn.mits);
    for (i = 0; i < mts.length; i++) {
      m = DATA.mods[mts[i]];
      if (m && m.kind === 'mit' && modEligible(m, dj)) { f = Math.max(0, 1 - m.val / 100); bf *= f; cur = stepRound(cur * f); }
    }

    var gd = 1;
    if (!guardIgnore) {
      if (guardUsed === 'active') gd = Math.max(0, 1 - C.guardMitPct / 100);
      else if (guardUsed === 'halved') {
        gd = C.guardHalfMode === '被ダメ倍率2倍'
          ? Math.min(1, (1 - C.guardMitPct / 100) * 2)
          : Math.max(0, 1 - (C.guardMitPct / 2) / 100);
      }
    }
    cur = cur * gd;
    var mid = Math.floor(cur);
    var mn = C.variancePct > 0 ? Math.floor(cur * (1 - C.variancePct / 100)) : mid;
    var mx = C.variancePct > 0 ? Math.floor(cur * (1 + C.variancePct / 100)) : mid;
    return { mn: mn, mid: mid, mx: mx, fl: fl, bhSw: bhSw, bf: bf, gd: gd };
  }

  function filterOneshots(att, acls) {
    return {
      job: att.job, bh: att.bh, sw: att.sw, debuffs: att.debuffs,
      buffs: att.buffs.filter(function (bid) {
        var m = DATA.mods[bid];
        return !(m && m.oneShot && m.oneShotCls && m.oneShotCls !== acls);
      })
    };
  }

  function shrapnelFromVulns(vulns) {
    if (vulns.indexOf('VULN-GNB-LB01-MAX') >= 0) return C.gnbVulnMax;
    if (vulns.indexOf('VULN-GNB-LB01') >= 0) return 1;
    return 0;
  }

  function resolveTargetHpPot(v, remHp, maxHp) {
    if (v.scaleMode !== 'target_hp_low') return v.pot;
    if (remHp === undefined || remHp === null || maxHp <= 0) return v.scaleMin;
    var hpPct = Math.max(0, Math.min(100, remHp * 100 / maxHp));
    if (hpPct <= v.scaleThr) return v.scaleMax;
    var span = 100 - v.scaleThr;
    if (span <= 0) return v.scaleMax;
    var t = (100 - hpPct) / span;
    return v.scaleMin + (v.scaleMax - v.scaleMin) * t;
  }

  function resolveDncOvationPot(act, v, acclaim) {
    if (v.acclaim !== -2) return v.pot;
    var stIdx = (acclaim >= 0 && acclaim <= C.dncMaxAcclaim) ? acclaim : C.dncMaxAcclaim;
    var sv = getVar(act, 's' + stIdx);
    return (sv ? sv.pot : v.pot) * (v.isClose ? v.closeMult : 1);
  }

  function calcHit(aid, vKey, att, dfn, opts) {
    opts = opts || {};
    var act = DATA.actions[aid];
    var v = getVar(act, vKey);
    var aj = DATA.jobs[att.job];
    var dj = DATA.jobs[dfn.job];
    var maxHp = opts.targetMaxHp !== undefined ? opts.targetMaxHp : dj.maxHp;
    var guardUsed = dfn.guard;
    var trans = [];
    if (act.guard === 'break_before' && guardUsed !== 'none') {
      guardUsed = 'none';
      trans.push('guard_break');
    }
    if (v.kind === 'none') {
      return { id: aid, v: v.key, kind: v.kind, min: 0, mid: 0, max: 0, ko: false, trans: trans, bd: { base: 0, fl: 1, bhSw: 1, bf: 1, gd: 1 }, hc: 0 };
    }
    if (v.kind === 'fixed_hp_pct' || (v.autoKuzushi && opts.forceKuzushi)) {
      var pct = v.autoKuzushi ? v.kuzushiPct : v.execPct;
      var fd = Math.floor(maxHp * pct / 100);
      return { id: aid, v: v.autoKuzushi ? 'kuzushi' : v.key, kind: 'fixed_hp_pct', min: fd, mid: fd, max: fd, ko: false, trans: trans, bd: { base: fd, fl: 1, bhSw: 1, bf: 1, gd: 1 }, hc: 1 };
    }
    if (v.kind === 'exec_below_pct') {
      var thrExact = maxHp * (v.execPct / 100);
      var trig = v.key === 'exec' || (opts.remHp !== undefined && opts.remHp <= thrExact + 1e-9);
      if (trig) {
        var thrHp = Math.floor(thrExact);
        var kd = v.key === 'exec'
          ? Math.max(0, opts.remHp !== undefined ? Math.min(Math.ceil(opts.remHp), thrHp) : thrHp)
          : Math.max(0, Math.ceil(opts.remHp));
        trans.push('exec');
        return { id: aid, v: v.key, kind: v.kind, min: kd, mid: kd, max: kd, ko: true, trans: trans, bd: { base: kd, fl: 1, bhSw: 1, bf: 1, gd: 1 }, hc: 1 };
      }
    }
    var effAtt = filterOneshots(att, act.acls);
    var guardIgnore = act.guard === 'ignore';
    var skipGnb = !!opts.skipGnbVuln;
    var curShrap = opts.shrapnel !== undefined ? opts.shrapnel : shrapnelFromVulns(dfn.vulns);
    var overrideV = (skipGnb && curShrap > 0) ? curShrap * C.gnbVulnStep : null;

    if (v.kind === 'wildfire') {
      var cnt = v.fixedCount > 0 ? v.fixedCount : (opts.wfCount === undefined || opts.wfCount === null ? 1 : Math.max(0, Math.min(C.mchWfMaxHits, opts.wfCount)));
      if (cnt === 0) return { id: aid, v: v.key, kind: v.kind, min: 0, mid: 0, max: 0, ko: false, trans: trans, bd: { base: 0, fl: 1, bhSw: 1, bf: 1, gd: 1 }, hc: 0 };
      var perP = v.fixedCount > 0 ? v.pot / v.fixedCount : v.pot;
      var wr = calcPotHit(perP * cnt, aj, dj, effAtt, dfn, guardUsed, guardIgnore, true, overrideV, skipGnb);
      return { id: aid, v: v.key, kind: v.kind, min: wr.mn, mid: wr.mid, max: wr.mx, ko: false, trans: trans, bd: { base: perP * cnt * C.potencyPerDmg, fl: wr.fl, bhSw: wr.bhSw, bf: wr.bf, gd: wr.gd }, hc: cnt };
    }
    if (v.kind === 'compile') {
      var comp = opts.compileDmg || [0, 0, 0];
      var cr = calcPotHit(v.pot, aj, dj, effAtt, dfn, guardUsed, guardIgnore, true, overrideV, skipGnb);
      var a0 = Math.floor(comp[0] * v.compilePct / 100);
      var a1 = Math.floor(comp[1] * v.compilePct / 100);
      var a2 = Math.floor(comp[2] * v.compilePct / 100);
      return { id: aid, v: v.key, kind: v.kind, min: cr.mn + a0, mid: cr.mid + a1, max: cr.mx + a2, ko: false, trans: trans, bd: { base: v.pot * C.potencyPerDmg + comp[1] * v.compilePct / 100, fl: cr.fl, bhSw: cr.bhSw, bf: cr.bf, gd: cr.gd }, hc: 1 };
    }

    var pots = v.acclaim === -2
      ? [resolveDncOvationPot(act, v, opts.acclaim !== undefined ? opts.acclaim : -1)]
      : (v.scaleMode === 'target_hp_low'
          ? [resolveTargetHpPot(v, opts.remHp, maxHp)]
          : (v.hits && v.hits.length ? v.hits.slice() : [v.pot]));
    if (aid === 'PLD-A08' && C.sheltronBhApply) {
      var sBh = C.bhEffPct[Math.max(0, Math.min(5, att.bh))] || 0;
      pots = pots.map(function (p) { return p * (1 + sBh / 100); });
    }
    var tMn = 0, tMd = 0, tMx = 0, flM = 1, bhSw = 1, bfM = 1, gdM = 1;
    var exB = DATA.mods['EXTRA-NIN-A07'];
    var hasB = !!(exB && effAtt.buffs.indexOf('EXTRA-NIN-A07') >= 0 && modEligible(exB, aj) && act.acls === 'ws');
    var bLeft = opts.bunshin !== undefined ? opts.bunshin : (exB ? exB.extraStacks : 0);
    var exW = DATA.mods['EXTRA-BLM-A17'];
    var hasW = !!(exW && effAtt.buffs.indexOf('EXTRA-BLM-A17') >= 0 && modEligible(exW, aj) && act.acls === 'magic');
    var potSum = 0;

    for (var hi = 0; hi < pots.length; hi++) {
      potSum += pots[hi];
      var r;
      if (v.progStep > 0) {
        var stEff = Math.min(v.progMax, curShrap + hi);
        r = calcPotHit(pots[hi], aj, dj, effAtt, dfn, guardUsed, guardIgnore, hi === 0 || v.snapOs, stEff * v.progStep, true);
      } else {
        r = calcPotHit(pots[hi], aj, dj, effAtt, dfn, guardUsed, guardIgnore, hi === 0 || v.snapOs, overrideV, skipGnb);
      }
      tMn += r.mn; tMd += r.mid; tMx += r.mx;
      flM = r.fl; bhSw = r.bhSw; bfM = r.bf; gdM = r.gd;
    }
    var fbAdd = v.flatBonus > 0 ? Math.floor(v.flatBonus) : 0;
    if (fbAdd > 0) { tMn += fbAdd; tMd += fbAdd; tMx += fbAdd; }
    if (!opts.aoeMode && hasB && exB && bLeft > 0) {
      var hm = exB.extraHalf.indexOf(aid) >= 0 ? exB.extraHalfMult : 1;
      var br = calcPotHit(exB.extraPot * hm, aj, dj, effAtt, dfn, guardUsed, exB.extraGuardIgnore, false, overrideV, skipGnb);
      tMn += br.mn; tMd += br.mid; tMx += br.mx;
      bLeft -= 1;
      if (trans.indexOf('extra_hit') < 0) trans.push('extra_hit');
    }
    if (!opts.aoeMode && hasW && exW) {
      var wfr = calcPotHit(exW.extraPot, aj, dj, effAtt, dfn, guardUsed, true, false, overrideV, skipGnb);
      tMn += wfr.mn; tMd += wfr.mid; tMx += wfr.mx;
      if (trans.indexOf('extra_hit') < 0) trans.push('extra_hit');
    }
    if (!opts.aoeMode && opts.pp && C.mnkPpPot > 0 && act.acls === 'ws') {
      var ppr = calcPotHit(C.mnkPpPot, aj, dj, effAtt, dfn, guardUsed, false, false, overrideV, skipGnb);
      tMn += ppr.mn; tMd += ppr.mid; tMx += ppr.mx;
      if (trans.indexOf('extra_hit') < 0) trans.push('extra_hit');
    }
    return { id: aid, v: v.key, kind: v.kind, min: tMn, mid: tMd, max: tMx, ko: false, trans: trans, bd: { base: potSum * C.potencyPerDmg + (v.flatBonus || 0), fl: flM, bhSw: bhSw, bf: bfM, gd: gdM }, hc: pots.length };
  }

  function stepWfHits(sp) {
    var act = DATA.actions[sp.id];
    if (!act) return 0;
    return getVar(act, sp.v).wfHits;
  }

  function stepAoeWfHits(sp) {
    if (sp.id === 'MCH-A02') return 1;
    return stepWfHits(sp);
  }

  function autoWfWindow(steps, idx, aoe) {
    var hitFn = aoe ? stepAoeWfHits : stepWfHits;
    var fwd = 0, endJ = idx, j, h;
    for (j = idx + 1; j < steps.length; j++) {
      if (steps[j].id === 'MCH-A05') break;
      h = hitFn(steps[j]);
      if (h > 0) {
        fwd += h;
        endJ = j;
        if (fwd >= C.mchWfMaxHits) break;
      }
    }
    if (fwd > 0) return { count: Math.min(C.mchWfMaxHits, fwd), attIdx: idx, defIdx: endJ };
    var bwd = 0, startJ = idx;
    for (j = idx - 1; j >= 0; j--) {
      if (steps[j].id === 'MCH-A05') break;
      h = hitFn(steps[j]);
      if (h > 0) {
        bwd += h;
        startJ = j;
        if (bwd >= C.mchWfMaxHits) break;
      }
    }
    if (bwd > 0) return { count: Math.min(C.mchWfMaxHits, bwd), attIdx: startJ, defIdx: idx };
    return { count: 0, attIdx: idx, defIdx: idx };
  }

  var TARGET_SCOPED_SINGLE_BUFFS = { 'BUFF-RDM-A05': 1, 'BUFF-SAM-A07': 1 };
  var WAR_RELEASE_ACTIONS = { 'WAR-A04': 1, 'WAR-A10': 1, 'WAR-A11': 1, 'WAR-A12': 1 };

  function aoeStepVariant(act, vKey) {
    if (act.id === 'MCH-A02') return 'multi';
    if (act.id === 'MCH-A04') return 'aoe';
    if (act.id === 'SAM-A04' || act.id === 'SAM-A12') return 'falloff';
    if (act.variants.some(function (x) { return x.key === 'falloff'; }) && vKey !== 'dot') return 'falloff';
    return vKey;
  }

  function bucketLabel(shape, radius, sub) {
    if (shape === 'circle') return radius <= 0 ? T.circle : T.circleM.replace('{0}', fmt(radius));
    if (shape === 'cone') return T.coneM.replace('{0}', fmt(radius));
    if (shape === 'line') return radius <= 0 ? T.line : T.lineM.replace('{0}', fmt(radius));
    if (shape === 'cross') return sub === 'center' ? T.crossCenter : T.crossM.replace('{0}', fmt(radius));
    return '';
  }

  function shapeBadgeText(a) {
    if (a.shape === 'single') return T.single;
    if (a.innerRadius > 0 && a.radius > 0 &&
        ['DRG-LB02', 'DNC-A13', 'VPR-A28', 'SGE-A09'].indexOf(a.id) >= 0) {
      return T.circleDualM.replace('{0}', fmt(a.innerRadius)).replace('{1}', fmt(a.radius));
    }
    if (a.shape === 'circle') return a.radius <= 0 ? T.circle : T.circleM.replace('{0}', fmt(a.radius));
    if (a.shape === 'cone' && a.radius > 0) return T.coneM.replace('{0}', fmt(a.radius));
    if (a.shape === 'line') return a.radius <= 0 ? T.line : T.lineM.replace('{0}', fmt(a.radius));
    if (a.shape === 'cross' && a.radius > 0) return T.crossM.replace('{0}', fmt(a.radius));
    return T.circle;
  }

  function aoeSvg(shape) {
    if (['single', 'circle', 'cone', 'line', 'cross'].indexOf(shape) >= 0) {
      return '<svg class="aoe-ico" viewBox="0 0 16 16" aria-hidden="true"><use href="#aoe-' + shape + '"/></svg>';
    }
    return '';
  }

  function calcAoeVariants(valid, att, dfn, hp) {
    if (!valid.length) return [];
    var aj = DATA.jobs[att.job], dj = DATA.jobs[dfn.job];
    var hasSchSpread = valid.some(function (s) { return s.id === 'SCH-A04'; });
    var hasCrossSplit = valid.some(function (s) { return s.id === 'RDM-LB01' && s.v === 'cross'; });
    var circleSplits = {};
    valid.forEach(function (stp) {
      var a = DATA.actions[stp.id];
      if (!a || a.innerRadius <= 0 || a.radius <= 0) return;
      var isSplit = ((a.id === 'DRG-LB02' && stp.v === 'close') ||
        (a.id === 'DNC-A13' && /c$/.test(stp.v)) ||
        (a.id === 'VPR-A28' && stp.v === 'blood') ||
        (a.id === 'SGE-A09' && stp.v === 'base'));
      if (isSplit && circleSplits[a.radius] === undefined) circleSplits[a.radius] = a.innerRadius;
    });

    var buckets = {};
    function addBucket(shape, radius, sub, hit, propagateInner) {
      var k = shape + '|' + radius + '|' + sub;
      if (!buckets[k]) buckets[k] = { shape: shape, radius: radius, sub: sub, min: 0, mid: 0, max: 0, ko: false };
      buckets[k].min += hit.min; buckets[k].mid += hit.mid; buckets[k].max += hit.max;
      if (hit.ko) buckets[k].ko = true;
      if (propagateInner && shape === 'circle' && sub === '' && circleSplits[radius] !== undefined) {
        addBucket('circle', circleSplits[radius], '', hit, false);
      }
    }

    var ca = {
      job: att.job, bh: att.bh, sw: att.sw,
      buffs: att.buffs.filter(function (b) { return modEligible(DATA.mods[b], aj); }),
      debuffs: att.debuffs.slice()
    };
    var ad = {
      job: dfn.job, bh: dfn.bh, guard: dfn.guard, snow: dfn.snow && DATA.snowEnabled, hpUp: dfn.hpUp,
      mits: dfn.mits.filter(function (m) { return modEligible(DATA.mods[m], dj); }),
      bars: dfn.bars.filter(function (b) { return modEligible(DATA.mods[b], dj); }),
      vulns: dfn.vulns.filter(function (v) { return modEligible(DATA.mods[v], dj); })
    };
    var shrapnel = shrapnelFromVulns(ad.vulns);
    ad.vulns = ad.vulns.filter(function (v) { return DATA.mods[v].excl !== 'gnb_shrapnel'; });
    var bunshinLeft = (ca.buffs.indexOf('EXTRA-NIN-A07') >= 0 && DATA.mods['EXTRA-NIN-A07']) ? DATA.mods['EXTRA-NIN-A07'].extraStacks : 0;
    var acclaim = -1, pp = false, warRelease = false, aoeTotMid = 0;
    var attSnaps = [], wfDeferred = {};
    var exW = DATA.mods['EXTRA-BLM-A17'];
    var schDeploy = DATA.actions['SCH-A04'];
    var wfAct = DATA.actions['MCH-A05'];

    for (var i = 0; i < valid.length; i++) {
      attSnaps.push({ job: ca.job, bh: ca.bh, sw: ca.sw, buffs: ca.buffs.slice(), debuffs: ca.debuffs.slice() });
      var sp = valid[i];
      var act = DATA.actions[sp.id];
      var effV = (WAR_RELEASE_ACTIONS[sp.id] && warRelease && sp.v === 'base') ? 'alt' : sp.v;
      var vo = getVar(act, effV);
      var isAoe = (act.scope === 'aoe') || (act.id === 'SCH-A03' && hasSchSpread);

      if (sp.id === 'WAR-LB01') {
        if (ad.guard !== 'none') ad.guard = 'none';
        warRelease = true;
      } else if (isAoe && vo.kind === 'wildfire' && vo.fixedCount === 0) {
        var ww = autoWfWindow(valid, i, true);
        var wfAtt = attSnaps[ww.attIdx];
        if (ww.defIdx > i) {
          if (!wfDeferred[ww.defIdx]) wfDeferred[ww.defIdx] = [];
          wfDeferred[ww.defIdx].push({ v: sp.v, count: ww.count, att: wfAtt });
          continue;
        }
        if (ww.count > 0) {
          var wh0 = calcHit(sp.id, sp.v, wfAtt, ad, { targetMaxHp: hp.maxHp, wfCount: ww.count, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
          addBucket(act.shape, act.radius, '', wh0, true);
          aoeTotMid += wh0.mid;
        }
      } else if (isAoe && vo.kind !== 'none') {
        var remHp = Math.max(0, hp.maxHp - Math.max(0, aoeTotMid - hp.bar));
        var forceKuz = vo.autoKuzushi && ca.buffs.indexOf('BUFF-SAM-A06') >= 0;
        var lastH = null;
        if (act.id === 'DRG-LB02') {
          var hbD = calcHit(act.id, 'base', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
          if (sp.v === 'close') {
            var hcD = calcHit(act.id, 'close', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            addBucket('circle', act.innerRadius, '', hcD, false);
            addBucket('circle', act.radius, '', hbD, false);
          } else {
            addBucket('circle', act.radius, '', hbD, true);
          }
          lastH = hbD;
        } else if (act.id === 'DNC-A13') {
          var bk = sp.v.indexOf('auto') === 0 ? 'auto' : sp.v.replace(/c$/, '');
          var hbN = calcHit(act.id, bk, ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, acclaim: acclaim, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
          if (/c$/.test(sp.v)) {
            var ck = bk === 'auto' ? 'auto_c' : bk + 'c';
            var hcN = calcHit(act.id, ck, ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, acclaim: acclaim, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            addBucket('circle', act.innerRadius, '', hcN, false);
            addBucket('circle', act.radius, '', hbN, false);
          } else {
            addBucket('circle', act.radius, '', hbN, true);
          }
          lastH = hbN;
        } else if (act.id === 'VPR-A28') {
          if (sp.v === 'blood') {
            var hiV = calcHit(act.id, 'blood', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            var hoV = calcHit(act.id, 'base', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            addBucket('circle', act.innerRadius, '', hiV, false);
            addBucket('circle', act.radius, '', hoV, false);
            lastH = hoV;
          } else {
            var hV = calcHit(act.id, 'base', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            addBucket('circle', act.innerRadius, '', hV, true);
            lastH = hV;
          }
        } else if (act.id === 'SGE-A09' && sp.v !== 'dot') {
          var hoS = calcHit(act.id, 'falloff', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
          if (sp.v === 'base') {
            var hiS = calcHit(act.id, 'base', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            addBucket('circle', act.innerRadius, '', hiS, false);
            addBucket('circle', act.radius, '', hoS, false);
          } else {
            addBucket('circle', act.radius, '', hoS, true);
          }
          lastH = hoS;
        } else if (act.id === 'RDM-LB01') {
          var hoR = calcHit(act.id, 'base', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
          addBucket('cross', act.radius, '', hoR, false);
          if (sp.v === 'cross') {
            var hcR = calcHit(act.id, 'cross', ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            addBucket('cross', act.radius, 'center', hcR, false);
          } else if (hasCrossSplit) {
            addBucket('cross', act.radius, 'center', hoR, false);
          }
          lastH = hoR;
        } else {
          var effK = aoeStepVariant(act, effV);
          var h = calcHit(sp.id, effK, ca, ad, { remHp: remHp, targetMaxHp: hp.maxHp, acclaim: acclaim, shrapnel: shrapnel, bunshin: bunshinLeft, pp: false, skipGnbVuln: true, forceKuzushi: forceKuz, aoeMode: true });
          if (act.id === 'SCH-A03' && hasSchSpread && schDeploy) addBucket(schDeploy.shape, schDeploy.radius, '', h, true);
          else addBucket(act.shape, act.radius, '', h, true);
          lastH = h;
        }
        if (lastH) {
          aoeTotMid += lastH.mid;
          if (vo.progStep > 0) shrapnel = Math.min(vo.progMax, shrapnel + lastH.hc);
        }
        if ((act.guard === 'break_before' || act.guard === 'break_after') && ad.guard !== 'none') ad.guard = 'none';
        else if (act.guard === 'halve') {
          if (ad.guard === 'active') ad.guard = 'halved';
          else if (ad.guard === 'none' && act.defVuln && ad.vulns.indexOf(act.defVuln) < 0) ad.vulns = applyExcl(ad.vulns, act.defVuln);
        } else {
          var effVO = getVar(act, aoeStepVariant(act, effV));
          var va = effVO.vulnOverride || act.defVuln;
          if (va && ad.vulns.indexOf(va) < 0) ad.vulns = applyExcl(ad.vulns, va);
        }
      }

      if (vo.kind === 'potency' && act.acls === 'magic' && exW && exW.extraAoe && ca.buffs.indexOf('EXTRA-BLM-A17') >= 0 && modEligible(exW, aj)) {
        var effAtt = filterOneshots(ca, act.acls);
        var wr = calcPotHit(exW.extraPot, aj, dj, effAtt, ad, ad.guard, true, false, shrapnel > 0 ? shrapnel * C.gnbVulnStep : null, true);
        addBucket(exW.extraShape, exW.extraRadius, '', { min: wr.mn, mid: wr.mid, max: wr.mx, ko: false }, true);
      }

      if (vo.kind === 'potency') {
        if (ca.buffs.indexOf('EXTRA-NIN-A07') >= 0 && act.acls === 'ws' && bunshinLeft > 0) bunshinLeft = Math.max(0, bunshinLeft - 1);
        if (pp && act.acls === 'ws') pp = false;
        ca.buffs = ca.buffs.filter(function (bid) {
          var bm = DATA.mods[bid];
          return !(bm && bm.oneShot && bm.oneShotCls === act.acls);
        });
      }
      if (vo.setsPp) pp = true;
      if (vo.acclaim >= 0 && sp.id === 'DNC-A04') acclaim = vo.acclaim;
      else if (sp.id === 'DNC-A13') acclaim = -1;
      if (act.rmBuff && ca.buffs.indexOf(act.rmBuff) >= 0) ca.buffs = ca.buffs.filter(function (b) { return b !== act.rmBuff; });
      if (act.attBuff && !TARGET_SCOPED_SINGLE_BUFFS[act.attBuff] &&
          !(act.attBuff === 'BUFF-SAM-A07' && ca.buffs.indexOf('BUFF-SAM-A06') >= 0) &&
          ca.buffs.indexOf(act.attBuff) < 0) {
        ca.buffs = applyExcl(ca.buffs, act.attBuff);
      }

      if (wfDeferred[i]) {
        for (var wi = 0; wi < wfDeferred[i].length; wi++) {
          var wd = wfDeferred[i][wi];
          if (wd.count > 0 && wfAct) {
            var wh = calcHit('MCH-A05', wd.v, wd.att, ad, { targetMaxHp: hp.maxHp, wfCount: wd.count, shrapnel: shrapnel, skipGnbVuln: true, aoeMode: true });
            addBucket(wfAct.shape, wfAct.radius, '', wh, true);
            aoeTotMid += wh.mid;
          }
        }
        delete wfDeferred[i];
      }
    }

    var keys = Object.keys(buckets);
    if (!keys.length) return [{ shape: 'none', label: '', mid: 0, pct: 0, verdict: 'survives' }];
    var ord = { circle: 1, cone: 2, line: 3, cross: 4 };
    keys.sort(function (a, b) {
      var ba = buckets[a], bb = buckets[b];
      if ((ord[ba.shape] || 9) !== (ord[bb.shape] || 9)) return (ord[ba.shape] || 9) - (ord[bb.shape] || 9);
      if (ba.radius !== bb.radius) return ba.radius - bb.radius;
      return (ba.sub === 'center' ? 1 : 0) - (bb.sub === 'center' ? 1 : 0);
    });
    return keys.map(function (k) {
      var b = buckets[k];
      var vd = (b.ko || b.min >= hp.eff) ? 'guaranteed_ko' : (b.mid >= hp.eff ? 'median_ko' : (b.max >= hp.eff ? 'high_roll_ko' : 'survives'));
      return { shape: b.shape, label: bucketLabel(b.shape, b.radius, b.sub), mid: b.mid, pct: hp.eff > 0 ? b.mid * 100 / hp.eff : 0, verdict: vd };
    });
  }

  function calcCombo(state) {
    var hp = calcDefHp(state.dfn);
    var aj = DATA.jobs[state.att.job], dj = DATA.jobs[state.dfn.job];
    var ca = {
      job: state.att.job, bh: state.att.bh, sw: state.att.sw,
      buffs: state.att.buffs.filter(function (b) { return modEligible(DATA.mods[b], aj); }),
      debuffs: state.att.debuffs.slice()
    };
    var cd = {
      job: state.dfn.job, bh: state.dfn.bh, guard: state.dfn.guard, snow: state.dfn.snow && DATA.snowEnabled, hpUp: state.dfn.hpUp,
      mits: state.dfn.mits.filter(function (m) { return modEligible(DATA.mods[m], dj); }),
      bars: state.dfn.bars.filter(function (b) { return modEligible(DATA.mods[b], dj); }),
      vulns: state.dfn.vulns.filter(function (v) { return modEligible(DATA.mods[v], dj); })
    };
    var shrapnel = shrapnelFromVulns(cd.vulns);
    cd.vulns = cd.vulns.filter(function (v) { return DATA.mods[v].excl !== 'gnb_shrapnel'; });
    var bunshinLeft = (ca.buffs.indexOf('EXTRA-NIN-A07') >= 0 && DATA.mods['EXTRA-NIN-A07']) ? DATA.mods['EXTRA-NIN-A07'].extraStacks : 0;
    var acclaim = -1, pp = false, warRelease = false, dwActive = false, dwAcc = [0, 0, 0];
    var tMin = 0, tMid = 0, tMax = 0, ko = false, hits = [];
    var valid = state.steps.filter(function (s) { return !!DATA.actions[s.id]; });
    var hasFateAfter = valid.map(function (_, i) {
      for (var j = i + 1; j < valid.length; j++) if (valid[j].id === 'RPR-A14') return true;
      return false;
    });
    var dwDeferred = [];
    var attSnaps = [];
    var wfDeferred = {};

    for (var i = 0; i < valid.length; i++) {
      attSnaps.push({ job: ca.job, bh: ca.bh, sw: ca.sw, buffs: ca.buffs.slice(), debuffs: ca.debuffs.slice() });
      var sp = valid[i];
      var act = DATA.actions[sp.id];
      var effStepV = (WAR_RELEASE_ACTIONS[sp.id] && warRelease && sp.v === 'base') ? 'alt' : sp.v;
      var vo = getVar(act, effStepV);
      var remHp = Math.max(0, hp.maxHp - Math.max(0, tMid - hp.bar));
      var wfCnt = null, wfAttOverride = null;
      if (vo.kind === 'wildfire' && vo.fixedCount === 0) {
        var ww = autoWfWindow(valid, i, false);
        wfCnt = ww.count;
        wfAttOverride = attSnaps[ww.attIdx];
        if (ww.defIdx > i) {
          var ph = { id: sp.id, v: vo.key, kind: 'wildfire', min: 0, mid: 0, max: 0, ko: false, trans: [], bd: { base: 0, fl: 1, bhSw: 1, bf: 1, gd: 1 }, hc: wfCnt };
          if (!wfDeferred[ww.defIdx]) wfDeferred[ww.defIdx] = [];
          wfDeferred[ww.defIdx].push({ pos: hits.length, v: sp.v, count: wfCnt, att: wfAttOverride });
          hits.push(ph);
          continue;
        }
      }
      var forceKuz = vo.autoKuzushi && ca.buffs.indexOf('BUFF-SAM-A06') >= 0;

      if (sp.id === 'RPR-A07') {
        var dh = { id: sp.id, v: vo.key, kind: 'compile', min: 0, mid: 0, max: 0, ko: false, trans: ['dw_start'], bd: { base: 0, fl: 1, bhSw: 1, bf: 1, gd: 1 }, hc: 0 };
        dwActive = true; dwAcc = [0, 0, 0];
        if (!hasFateAfter[i]) dwDeferred.push(hits.length);
        hits.push(dh);
        continue;
      }

      var h;
      if (sp.id === 'RPR-A14') {
        var comp = dwActive ? [dwAcc[0], dwAcc[1], dwAcc[2]] : [tMin, tMid, tMax];
        h = calcHit(sp.id, sp.v, ca, cd, { remHp: remHp, targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, compileDmg: comp });
        dwActive = false; dwAcc = [0, 0, 0];
      } else {
        h = calcHit(sp.id, effStepV, wfAttOverride || ca, cd, { remHp: remHp, targetMaxHp: hp.maxHp, wfCount: wfCnt, acclaim: acclaim, shrapnel: shrapnel, bunshin: bunshinLeft, pp: pp, skipGnbVuln: true, forceKuzushi: forceKuz });
      }

      if (sp.id === 'WAR-LB01') {
        warRelease = true;
        h.trans.push('war_rel');
      }

      if (vo.kind === 'potency') {
        if (ca.buffs.indexOf('EXTRA-NIN-A07') >= 0 && act.acls === 'ws' && bunshinLeft > 0) bunshinLeft = Math.max(0, bunshinLeft - 1);
        if (pp && act.acls === 'ws') pp = false;
        var consumedOs = false;
        ca.buffs = ca.buffs.filter(function (bid) {
          var bm = DATA.mods[bid];
          if (bm && bm.oneShot && bm.oneShotCls === act.acls) { consumedOs = true; return false; }
          return true;
        });
        if (consumedOs) h.trans.push('buff_rm');
      }
      if (vo.setsPp) pp = true;
      if (vo.acclaim >= 0 && sp.id === 'DNC-A04') acclaim = vo.acclaim;
      else if (sp.id === 'DNC-A13') acclaim = -1;

      if (act.rmBuff && ca.buffs.indexOf(act.rmBuff) >= 0) {
        ca.buffs = ca.buffs.filter(function (b) { return b !== act.rmBuff; });
        h.trans.push('buff_rm');
      }
      if (vo.progStep > 0) {
        var nxt = Math.min(vo.progMax, shrapnel + h.hc);
        if (nxt > shrapnel) h.trans.push('vuln_add');
        shrapnel = nxt;
      }
      if (act.guard === 'break_before' && cd.guard !== 'none') cd.guard = 'none';
      if (act.guard === 'break_after' && cd.guard !== 'none') { cd.guard = 'none'; h.trans.push('guard_break'); }
      else if (act.guard === 'halve') {
        if (cd.guard === 'active') { cd.guard = 'halved'; h.trans.push('guard_halve'); }
        else if (cd.guard === 'none' && act.defVuln && cd.vulns.indexOf(act.defVuln) < 0) { cd.vulns = applyExcl(cd.vulns, act.defVuln); h.trans.push('vuln_add'); }
      } else {
        var va = getVar(act, h.v).vulnOverride || act.defVuln;
        if (va && cd.vulns.indexOf(va) < 0) { cd.vulns = applyExcl(cd.vulns, va); h.trans.push('vuln_add'); }
      }
      if (act.attBuff) {
        if (!(act.attBuff === 'BUFF-SAM-A07' && ca.buffs.indexOf('BUFF-SAM-A06') >= 0)) {
          if (ca.buffs.indexOf(act.attBuff) < 0) { ca.buffs = applyExcl(ca.buffs, act.attBuff); h.trans.push('buff_add'); }
        }
      }
      if (dwActive && vo.kind !== 'compile') {
        dwAcc[0] += h.min; dwAcc[1] += h.mid; dwAcc[2] += h.max;
      }
      tMin += h.min; tMid += h.mid; tMax += h.max;
      if (h.ko) ko = true;
      hits.push(h);

      if (wfDeferred[i]) {
        for (var wi = 0; wi < wfDeferred[i].length; wi++) {
          var wd = wfDeferred[i][wi];
          var wh = calcHit('MCH-A05', wd.v, wd.att, cd, { targetMaxHp: hp.maxHp, wfCount: wd.count, shrapnel: shrapnel, skipGnbVuln: true });
          hits[wd.pos] = wh;
          if (dwActive) { dwAcc[0] += wh.min; dwAcc[1] += wh.mid; dwAcc[2] += wh.max; }
          tMin += wh.min; tMid += wh.mid; tMax += wh.max;
        }
        delete wfDeferred[i];
      }
    }

    if (dwActive && dwDeferred.length) {
      var pos = dwDeferred[dwDeferred.length - 1];
      var dwHit = calcHit('RPR-A07', hits[pos].v, ca, cd, { targetMaxHp: hp.maxHp, shrapnel: shrapnel, skipGnbVuln: true, compileDmg: [dwAcc[0], dwAcc[1], dwAcc[2]] });
      dwHit.trans = ['dw_auto'];
      hits[pos] = dwHit;
      tMin += dwHit.min; tMid += dwHit.mid; tMax += dwHit.max;
    }

    var remMid = ko ? Math.min(0, hp.eff - tMid) : hp.eff - tMid;
    var verdict = (ko || tMin >= hp.eff) ? 'guaranteed_ko' : (tMid >= hp.eff ? 'median_ko' : (tMax >= hp.eff ? 'high_roll_ko' : 'survives'));
    var aoeVariants = calcAoeVariants(valid, state.att, state.dfn, hp);
    return {
      maxHp: hp.maxHp, bar: hp.bar, eff: hp.eff,
      tMin: tMin, tMid: tMid, tMax: tMax,
      pctEff: hp.eff > 0 ? tMid * 100 / hp.eff : 0,
      remMid: remMid,
      verdict: verdict, ko: ko, hits: hits,
      aoeVariants: aoeVariants
    };
  }

  function encodeHash(s) {
    var af = []; if (s.att.sw) af.push('SW'); af = af.concat(s.att.buffs, s.att.debuffs);
    var df = []; if (s.dfn.snow) df.push('SN'); if (s.dfn.hpUp) df.push('HU'); df = df.concat(s.dfn.mits, s.dfn.bars, s.dfn.vulns);
    var cs = s.steps.map(function (x) { return x.id + '~' + x.v; });
    return '#a=' + s.att.job + '.' + s.att.bh + '.' + af.join(',') +
           '&d=' + s.dfn.job + '.' + s.dfn.bh + '.' + s.dfn.guard + '.' + df.join(',') +
           '&c=' + cs.join(',');
  }

  function safeTok(t) { return /^[A-Za-z0-9_~-]+$/.test(t); }

  function decodeHash(raw) {
    var h = String(raw || '').replace(/^#/, '').trim();
    if (!h) return null;
    var kv = {};
    h.split('&').forEach(function (p) { var i = p.indexOf('='); if (i > 0) kv[p.slice(0, i)] = p.slice(i + 1); });
    var out = cloneState(DATA.defaultState);
    out.att.buffs = []; out.att.debuffs = []; out.att.sw = false; out.att.bh = 0;
    out.dfn.mits = []; out.dfn.bars = []; out.dfn.vulns = []; out.dfn.snow = false; out.dfn.hpUp = false; out.dfn.guard = 'none'; out.dfn.bh = 0;
    out.steps = [];
    if (kv.a) {
      var as = kv.a.split('.');
      if (DATA.jobs[as[0]]) out.att.job = as[0];
      if (as[1] && /^\d+$/.test(as[1])) out.att.bh = Math.max(0, Math.min(5, parseInt(as[1], 10)));
      var aj = DATA.jobs[out.att.job];
      if (as[2]) as[2].split(',').forEach(function (t) {
        if (!safeTok(t)) return;
        if (t === 'SW') out.att.sw = true;
        else if (DATA.mods[t]) {
          var m = DATA.mods[t];
          if (m.kind === 'dmgdown') { if (out.att.debuffs.indexOf(t) < 0) out.att.debuffs.push(t); }
          else if ((m.kind === 'dmgup' || m.kind === 'extra') && !m.comboOnly && modEligible(m, aj)) out.att.buffs = applyExcl(out.att.buffs, t);
        }
      });
    }
    if (kv.d) {
      var ds = kv.d.split('.');
      if (DATA.jobs[ds[0]]) out.dfn.job = ds[0];
      if (ds[1] && /^\d+$/.test(ds[1])) out.dfn.bh = Math.max(0, Math.min(5, parseInt(ds[1], 10)));
      if (ds[2] === 'none' || ds[2] === 'active' || ds[2] === 'halved') out.dfn.guard = ds[2];
      var dj = DATA.jobs[out.dfn.job];
      if (ds[3]) ds[3].split(',').forEach(function (t) {
        if (!safeTok(t)) return;
        if (t === 'SN' && DATA.snowEnabled) out.dfn.snow = true;
        else if (t === 'HU') out.dfn.hpUp = true;
        else if (DATA.mods[t]) {
          var m = DATA.mods[t];
          if (!modEligible(m, dj)) return;
          if (m.kind === 'mit') out.dfn.mits = applyExcl(out.dfn.mits, t);
          else if (m.kind.indexOf('barrier_') === 0) out.dfn.bars = applyExcl(out.dfn.bars, t);
          else if (m.kind === 'vuln') out.dfn.vulns = applyExcl(out.dfn.vulns, t);
        }
      });
    }
    if (kv.c) {
      kv.c.split(',').forEach(function (t) {
        var idx = t.indexOf('~');
        if (idx < 0) return;
        var aid = t.slice(0, idx), vk = t.slice(idx + 1);
        if (DATA.actions[aid] && safeTok(vk)) out.steps.push({ id: aid, v: getVar(DATA.actions[aid], vk).key });
      });
    }
    return out;
  }

  function syncUrlAndShare() {
    var hash = encodeHash(st);
    try { history.replaceState(null, '', location.pathname + location.search + hash); } catch (e) {}
    var href = location.href;
    document.querySelectorAll('.ftr .share a.sbtn').forEach(function (a) {
      a.href = 'https://x.com/intent/tweet?text=' + encodeURIComponent(T.title) + '&url=' + encodeURIComponent(href);
    });
  }

  function getTabs(job) {
    var aids = DATA.jobs[job].actions;
    var normals = [], lbBase = [], lbDer = [], roles = [];
    for (var i = 0; i < aids.length; i++) {
      var a = DATA.actions[aids[i]];
      if (a.cat === 'normal') normals.push(a.id);
      else if (a.cat === 'lb' && a.id.indexOf('-LB') >= 0) lbBase.push(a.id);
      else if (a.cat === 'lb') lbDer.push(a.id);
      else roles.push(a.id);
    }
    var lr = lbBase.concat(lbDer, roles);
    var tabs = [];
    if (normals.length <= DATA.actionsPerTab) tabs.push({ id: 'n0', label: T.tabNormal, ids: normals });
    else {
      for (var k = 0; k < normals.length; k += DATA.actionsPerTab) {
        var n = Math.floor(k / DATA.actionsPerTab) + 1;
        tabs.push({ id: 'n' + (n - 1), label: T.tabNormal + ' ' + n, ids: normals.slice(k, k + DATA.actionsPerTab) });
      }
    }
    if (lr.length <= DATA.actionsPerTab) tabs.push({ id: 'lr', label: T.tabLbRole, ids: lr });
    else {
      for (var m = 0; m < lr.length; m += DATA.actionsPerTab) {
        var j = Math.floor(m / DATA.actionsPerTab) + 1;
        tabs.push({ id: j === 1 ? 'lr' : 'lr' + (j - 1), label: T.tabLbRole + ' ' + j, ids: lr.slice(m, m + DATA.actionsPerTab) });
      }
    }
    return tabs;
  }

  function verdictText(v) {
    if (C.variancePct <= 0) return v === 'survives' ? T.verdictSurvives : T.verdictKo;
    if (v === 'guaranteed_ko') return T.verdictGuaranteed;
    if (v === 'median_ko') return T.verdictMedian;
    if (v === 'high_roll_ko') return T.verdictHighRoll;
    return T.verdictSurvives;
  }

  function transLabel(t) {
    if (t === 'guard_break') return T.guardBreak;
    if (t === 'guard_halve') return T.guardHalve;
    if (t === 'buff_add') return T.buffAdd;
    if (t === 'buff_rm') return T.buffRm;
    if (t === 'vuln_add') return T.vulnAdd;
    if (t === 'extra_hit') return T.extraHit;
    if (t === 'dw_start') return T.dwStart;
    if (t === 'dw_auto') return T.dwAuto;
    if (t === 'exec') return T.instantKo;
    if (t === 'war_rel') return T.release;
    return t;
  }

  function icoImg(path, cls) {
    return path ? '<img class="' + cls + '" src="' + AP + 'assets/img/' + esc(path) + '" alt="">' : '';
  }

  function renderActivePills(ids, side) {
    var h = '';
    for (var i = 0; i < ids.length; i++) {
      var m = DATA.mods[ids[i]];
      if (!m) continue;
      h += '<button type="button" class="s-pill" data-rm-mod="' + side + ':' + esc(m.id) + '">' + icoImg(m.icon, 'm-ico') + esc(m.name) + ' ×</button>';
    }
    return h;
  }

  function altVariantForRow(act, curVar) {
    var byKey = {};
    act.variants.forEach(function (v) { byKey[v.key] = v; });
    var tk = null;
    if (act.id === 'MCH-A02') tk = curVar.key === 'single' ? 'multi' : 'single';
    else if (act.id === 'MCH-A04') tk = curVar.key === 'main' ? 'aoe' : 'main';
    else if (curVar.key === 'dot' || curVar.key === 'ana_dot') tk = null;
    else if (byKey.falloff) tk = curVar.key === 'base' ? 'falloff' : (curVar.key === 'falloff' ? 'base' : null);
    else if (act.id === 'DRG-LB02') tk = curVar.key === 'base' ? 'close' : 'base';
    else if (act.id === 'DNC-A13') {
      if (curVar.key.indexOf('auto') === 0) tk = curVar.key === 'auto_c' ? 'auto' : 'auto_c';
      else tk = /c$/.test(curVar.key) ? curVar.key.slice(0, -1) : curVar.key + 'c';
    } else if (act.id === 'VPR-A28') tk = curVar.key === 'base' ? 'blood' : 'base';
    else if (act.id === 'RDM-LB01') tk = curVar.key === 'base' ? 'cross' : 'base';
    else if (act.id === 'PLD-A08') tk = curVar.key === 'full' ? 'half' : 'full';
    else if (act.id === 'MNK-A13') tk = curVar.key === 'base' ? 'a100' : 'base';
    else if (byKey.alt) tk = curVar.key === 'base' ? 'alt' : 'base';
    else if (byKey.ana) tk = curVar.key === 'base' ? 'ana' : (curVar.key === 'ana' ? 'base' : null);
    else if (byKey.recit) tk = curVar.key === 'base' ? 'recit' : (curVar.key === 'recit' ? 'base' : null);
    else if (byKey.lowhp) tk = curVar.key === 'base' ? 'lowhp' : 'base';
    else if (byKey.direct) tk = curVar.key === 'base' ? 'direct' : 'base';
    else if (byKey.t1) tk = curVar.key !== 't1' ? 't1' : 'base';
    else if (byKey.min && byKey.max) tk = curVar.key === 'max' ? 'min' : 'max';
    return tk && byKey[tk] ? byKey[tk] : null;
  }

  function renderAoeBlock(list) {
    if (!list || !list.length) return '';
    if (list.length === 1) {
      var av = list[0];
      var lbl = av.label ? '<span class="cb-aoe-lbl">' + aoeSvg(av.shape) + esc(av.label) + '</span>' : '';
      var badge = av.mid > 0 ? '<span class="cb-verdict mini ' + av.verdict + '">' + esc(verdictText(av.verdict)) + '</span>' : '';
      return '<div class="cb-aoe-one"><span class="cb-scope-tag aoe">' + esc(T.aoe) + '</span>' + lbl +
        '<strong>' + fmt(av.mid) + '</strong>' + badge + '</div>';
    }
    var rows = list.map(function (av) {
      return '<div class="cb-aoe-row"><span class="cb-aoe-lbl">' + aoeSvg(av.shape) + esc(av.label) + '</span>' +
        '<span class="cb-aoe-val"><strong>' + fmt(av.mid) + '</strong></span></div>';
    }).join('');
    return '<div class="cb-aoe-hd"><span class="cb-scope-tag aoe">' + esc(T.aoe) + '</span></div><div class="cb-aoe-list">' + rows + '</div>';
  }

  function potMetaText(v, act) {
    if (v.kind === 'none') return act && act.id === 'WAR-LB01' ? T.release : T.debuffOnly;
    if (v.kind === 'fixed_hp_pct') return T.execPct + ' ' + fmt(v.execPct) + '%';
    if (v.dotTicks > 0 && v.dotPot > 0 && v.hits && v.hits.length) {
      return T.potency + ' ' + fmt(Math.round(v.hits[0])) + '+' + fmt(Math.round(v.dotPot)) + '×' + v.dotTicks;
    }
    if (v.hits && v.hits.length > 1) {
      var same = v.hits.every(function (x) { return Math.abs(x - v.hits[0]) < 1e-9; });
      if (same) return T.potency + ' ' + fmt(Math.round(v.hits[0])) + '×' + v.hits.length;
    }
    var bonus = v.flatBonus > 0 ? ' +' + fmt(Math.round(v.flatBonus)) : '';
    return T.potency + ' ' + fmt(Math.round(v.pot)) + bonus;
  }

  function render() {
    var aj = DATA.jobs[st.att.job], dj = DATA.jobs[st.dfn.job];
    var res = calcCombo(st);
    var $ = function (id) { return document.getElementById(id); };

    $('sim-att-img').src = AP + 'assets/img/job_' + aj.code + '.png';
    $('sim-att-name').textContent = aj.name;
    $('sim-att-mod').textContent = signedPct(aj.dmgMod);
    $('sim-def-img').src = AP + 'assets/img/job_' + dj.code + '.png';
    $('sim-def-name').textContent = dj.name;
    $('sim-def-mod').textContent = signedPct(dj.takenMod);
    $('sim-def-hp').textContent = fmt(res.maxHp);
    $('sim-def-bar').textContent = fmt(res.bar);

    document.querySelectorAll('[data-att-bh]').forEach(function (b) {
      var on = parseInt(b.dataset.attBh, 10) === st.att.bh;
      b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on));
    });
    document.querySelectorAll('[data-def-bh]').forEach(function (b) {
      var on = parseInt(b.dataset.defBh, 10) === st.dfn.bh;
      b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on));
    });
    var swBtn = document.querySelector('[data-toggle="sw"]');
    if (swBtn) { swBtn.classList.toggle('on', st.att.sw); swBtn.setAttribute('aria-pressed', String(st.att.sw)); }
    var gdBtn = document.querySelector('[data-toggle="guard"]');
    if (gdBtn) {
      gdBtn.classList.toggle('on', st.dfn.guard !== 'none');
      gdBtn.setAttribute('aria-pressed', String(st.dfn.guard !== 'none'));
      var gdTxt = gdBtn.querySelector('img') ? gdBtn.querySelector('img').nextSibling : gdBtn.firstChild;
      if (gdTxt) gdTxt.textContent = (st.dfn.guard === 'halved' ? T.guardHalved : T.guard) + ' ';
    }
    var snBtn = document.querySelector('[data-toggle="snow"]');
    if (snBtn) { snBtn.classList.toggle('on', st.dfn.snow); snBtn.setAttribute('aria-pressed', String(st.dfn.snow)); }

    $('sim-att-cnt').textContent = String(st.att.buffs.length + st.att.debuffs.length);
    $('sim-def-cnt').textContent = String(st.dfn.mits.length + st.dfn.bars.length + st.dfn.vulns.length + (st.dfn.hpUp ? 1 : 0));
    $('sim-att-active').innerHTML = renderActivePills(st.att.buffs.concat(st.att.debuffs), 'att');
    var hm = DATA.mods['HPUP-WAR-LB01'];
    $('sim-def-active').innerHTML = renderActivePills(st.dfn.mits.concat(st.dfn.bars, st.dfn.vulns), 'def') +
      (st.dfn.hpUp && hm ? '<button type="button" class="s-pill" data-rm-mod="def:HPUP">' + icoImg(hm.icon, 'm-ico') + esc(hm.name) + ' ×</button>' : '');
    var caBtn = document.querySelector('[data-action="clear-att"]');
    if (caBtn) caBtn.disabled = st.att.bh === 0 && !st.att.sw && !st.att.buffs.length && !st.att.debuffs.length;
    var cdBtn = document.querySelector('[data-action="clear-def"]');
    if (cdBtn) cdBtn.disabled = st.dfn.bh === 0 && st.dfn.guard === 'none' && !st.dfn.snow && !st.dfn.hpUp && !st.dfn.mits.length && !st.dfn.bars.length && !st.dfn.vulns.length;

    var tabs = getTabs(st.att.job);
    var tabObj = tabs[0];
    for (var ti = 0; ti < tabs.length; ti++) if (tabs[ti].id === activeTab) tabObj = tabs[ti];
    activeTab = tabObj.id;
    $('sim-tabs').innerHTML = tabs.map(function (t) {
      return '<button type="button" class="s-tab' + (t.id === activeTab ? ' on' : '') + '" data-tab="' + esc(t.id) + '">' + esc(t.label) + '</button>';
    }).join('');
    $('sim-sk-list').innerHTML = tabObj.ids.map(function (aid) {
      var a = DATA.actions[aid];
      var vk = varSel[aid] || a.variants[0].key;
      var v = getVar(a, vk);
      var h = calcHit(aid, v.key, st.att, st.dfn, { remHp: res.maxHp, targetMaxHp: res.maxHp });
      var pct = res.eff > 0 ? h.mid * 100 / res.eff : 0;
      var scBadge = '<span class="sk-scope ' + a.scope + '">' + aoeSvg(a.shape) + esc(shapeBadgeText(a)) + '</span>';
      var meta = potMetaText(v, a);
      if (a.guard === 'ignore') meta += ' · ' + T.guardIgnore;
      if (a.id === 'WAR-LB01') meta += ' · ' + T.guardBreak;
      if (a.attBuff && DATA.mods[a.attBuff]) {
        var om = DATA.mods[a.attBuff];
        if (om.oneShot) {
          var ot = om.oneShotCls === 'ws' ? T.nextWsBuff : T.nextMagicBuff;
          meta += ' · ' + ot.replace('{0}', fmt(om.val));
        } else if (om.comboOnly) {
          meta += ' · ' + T.dmgDealt + '+' + fmt(om.val) + '%';
        }
      }
      var vbtn = a.variants.length > 1 ? '<button type="button" class="s-var' + (a.variants.length >= 3 ? ' multi' : '') + '" data-cycle-var="' + esc(aid) + '">' + esc(v.label) + '</button>' : '';
      var altV = altVariantForRow(a, v);
      var altPart = '';
      if (altV) {
        var ah = calcHit(aid, altV.key, st.att, st.dfn, { remHp: res.maxHp, targetMaxHp: res.maxHp });
        altPart = esc(altV.label) + ' ' + fmt(ah.mid) + ' · ';
      }
      var dmgSub = C.variancePct > 0
        ? '<small>' + fmt(h.min) + '–' + fmt(h.max) + ' · ' + altPart + fmt1(pct) + '%</small>'
        : '<small>' + altPart + fmt1(pct) + '%</small>';
      return '<div class="sk-row" data-aid="' + esc(aid) + '">' +
        icoImg(a.icon, 'sk-ico') +
        '<div class="sk-info"><span class="sk-nm">' + esc(a.name) + '</span>' +
        '<span class="sk-meta">' + scBadge + esc(meta) + vbtn + '</span></div>' +
        '<div class="sk-dmg"><strong>' + fmt(h.mid) + '</strong>' + dmgSub + '</div>' +
        '<button type="button" class="sk-add" data-add="' + esc(aid) + '" aria-label="' + esc(T.add) + '">+</button></div>';
    }).join('');

    $('sim-cb-tot').textContent = fmt(res.tMid);
    var vEl = $('sim-cb-verdict');
    vEl.textContent = verdictText(res.verdict);
    vEl.className = 'cb-verdict ' + res.verdict;
    var rEl = $('sim-cb-rng');
    if (C.variancePct > 0) { rEl.hidden = false; rEl.textContent = fmt(res.tMin) + '–' + fmt(res.tMax); }
    else rEl.hidden = true;
    $('sim-cb-ratio').innerHTML = esc(T.effectiveHp) + ' <span>' + fmt(res.eff) + '</span>';
    $('sim-cb-fill').style.width = (res.ko ? 100 : Math.min(100, res.pctEff)).toFixed(1) + '%';
    $('sim-cb-rem').innerHTML = res.remMid >= 0 ? (esc(T.remaining) + ' <span>' + fmt(res.remMid) + '</span>') : (esc(T.overkill) + ' <span>' + fmt(-res.remMid) + '</span>');
    $('sim-cb-aoe').innerHTML = renderAoeBlock(res.aoeVariants);

    var per = DATA.comboPerPage;
    var maxPage = Math.max(0, Math.ceil(res.hits.length / per) - 1);
    if (comboPage > maxPage) comboPage = maxPage;
    var start = comboPage * per;
    var slice = res.hits.slice(start, start + per);
    $('sim-cb-list').innerHTML = slice.length ? slice.map(function (h, k) {
      var idx = start + k;
      var a = DATA.actions[h.id];
      var vo = getVar(a, h.v);
      var lbl = vo.label;
      if (vo.kind === 'wildfire' && vo.fixedCount === 0 && h.hc > 0) lbl = h.hc + '×';
      var vt = '';
      if (a.variants.length > 1 && lbl) {
        vt = ' <button type="button" class="cb-v' + (a.variants.length >= 3 ? ' multi' : '') + '" data-step-var="' + idx + '">' + esc(lbl) + '</button>';
      } else if (lbl) {
        vt = ' <span class="cb-v">' + esc(lbl) + '</span>';
      }
      var tt = h.trans.map(function (x) { return '<span class="cb-t">' + esc(transLabel(x)) + '</span>'; }).join('');
      return '<li class="cb-step">' +
        '<span class="cb-no">' + (idx + 1) + '</span>' +
        '<span class="cb-nm">' + icoImg(a.icon, 'cb-ico') + '<span class="cb-act">' + esc(a.name) + '</span>' + vt + tt + '</span>' +
        '<span class="cb-dmg">' + fmt(h.mid) + '</span>' +
        '<button type="button" class="cb-btn" data-mv="' + idx + ':-1" aria-label="↑">↑</button>' +
        '<button type="button" class="cb-btn" data-mv="' + idx + ':1" aria-label="↓">↓</button>' +
        '<button type="button" class="cb-btn del" data-del="' + idx + '" aria-label="×">×</button></li>';
    }).join('') : '<li class="cb-empty">' + esc(T.emptyCombo) + '</li>';

    var pager = $('sim-cb-pager');
    if (maxPage > 0) {
      pager.hidden = false;
      var ph = '';
      for (var p = 0; p <= maxPage; p++) {
        ph += '<button type="button" class="s-tab' + (p === comboPage ? ' on' : '') + '" data-cpage="' + p + '">' + (p * per + 1) + '–' + Math.min(res.hits.length, (p + 1) * per) + '</button>';
      }
      pager.innerHTML = ph;
    } else { pager.hidden = true; pager.innerHTML = ''; }

    if (popMode) renderPop();
    syncUrlAndShare();
  }

  function renderPop() {
    var title = document.getElementById('sim-pop-title');
    var body = document.getElementById('sim-pop-body');
    var h = '';
    if (popMode === 'job-att' || popMode === 'job-def') {
      var side = popMode === 'job-att' ? 'att' : 'def';
      var curJ = side === 'att' ? st.att.job : st.dfn.job;
      title.textContent = T.pickJob;
      DATA.roles.forEach(function (role) {
        h += '<div class="sp-grp"><h4>' + esc(DATA.roleLabels[role]) + '</h4><div class="sp-jobs">';
        DATA.jobOrder.forEach(function (c) {
          var j = DATA.jobs[c];
          if (j.role !== role) return;
          var modStr = side === 'att' ? signedPct(j.dmgMod) : signedPct(j.takenMod);
          h += '<button type="button" class="sp-job' + (c === curJ ? ' on' : '') + '" data-pick-job="' + side + ':' + c + '">' +
               '<img src="' + AP + 'assets/img/job_' + c + '.png" alt="">' +
               '<span>' + esc(j.name) + '</span><small>' + esc(modStr) + '</small></button>';
        });
        h += '</div></div>';
      });
    } else if (popMode === 'mods-att') {
      title.textContent = T.attMods;
      var aj = DATA.jobs[st.att.job];
      var selfB = [], roleB = [], allyB = [], debB = [];
      Object.keys(DATA.mods).forEach(function (id) {
        var m = DATA.mods[id];
        if (m.comboOnly) return;
        if (m.kind === 'dmgup' || m.kind === 'extra') {
          if (m.scope === 'self' && m.owner === aj.code) selfB.push(m);
          else if ((m.scope === 'role' || m.scope === 'role_ally') && m.ownerRole === aj.role) roleB.push(m);
          else if (m.scope === 'ally' || (m.scope === 'role_ally' && m.ownerRole !== aj.role)) allyB.push(m);
        } else if (m.kind === 'dmgdown') debB.push(m);
      });
      function grpMod(lbl, list, arr, key) {
        if (!list.length) return '';
        return '<div class="sp-grp"><h4>' + esc(lbl) + '</h4><div class="sp-chips">' + list.map(function (m) {
          var on = arr.indexOf(m.id) >= 0;
          var tag = m.kind === 'extra'
            ? (T.potency + ' ' + fmt(m.extraPot) + (m.extraStacks > 0 ? '×' + m.extraStacks : ''))
            : ((m.kind === 'dmgdown' ? '−' : '+') + fmt(m.val) + '%');
          return '<button type="button" class="s-chip' + (on ? ' on' : '') + '" data-mod="att:' + key + ':' + esc(m.id) + '">' + icoImg(m.icon, 'm-ico') + esc(m.name) + ' ' + esc(tag) + '</button>';
        }).join('') + '</div></div>';
      }
      h = grpMod(T.selfBuffs, selfB, st.att.buffs, 'buffs') +
          grpMod(T.roleMods, roleB, st.att.buffs, 'buffs') +
          grpMod(T.allyBuffs, allyB, st.att.buffs, 'buffs') +
          grpMod(T.debuffs, debB, st.att.debuffs, 'debuffs');
    } else if (popMode === 'mods-def') {
      title.textContent = T.defMods;
      var dj = DATA.jobs[st.dfn.job];
      var mits = [], bars = [], vuls = [], hpups = [];
      Object.keys(DATA.mods).forEach(function (id) {
        var m = DATA.mods[id];
        if (m.kind === 'mit' && modEligible(m, dj)) mits.push(m);
        else if (m.kind.indexOf('barrier_') === 0 && modEligible(m, dj)) bars.push(m);
        else if (m.kind === 'vuln' && modEligible(m, dj)) vuls.push(m);
        else if (m.kind === 'maxhpup' && m.owner === dj.code) hpups.push(m);
      });
      function grpD(lbl, list, arr, key, u) {
        if (!list.length) return '';
        return '<div class="sp-grp"><h4>' + esc(lbl) + '</h4><div class="sp-chips">' + list.map(function (m) {
          var on = arr.indexOf(m.id) >= 0;
          return '<button type="button" class="s-chip' + (on ? ' on' : '') + '" data-mod="def:' + key + ':' + esc(m.id) + '">' + icoImg(m.icon, 'm-ico') + esc(m.name) + ' ' + esc(u(m)) + '</button>';
        }).join('') + '</div></div>';
      }
      h = grpD(T.mitigations, mits, st.dfn.mits, 'mits', function (m) { return '−' + fmt(m.val) + '%'; }) +
          grpD(T.barriers, bars, st.dfn.bars, 'bars', function (m) { return m.kind === 'barrier_pct' ? fmt(m.val) + '%' : fmt(m.val); }) +
          grpD(T.targetDebuffs, vuls, st.dfn.vulns, 'vulns', function (m) { return '+' + fmt(m.val) + '%'; });
      if (hpups.length) {
        h += '<div class="sp-grp"><h4>' + esc(T.hpUp) + '</h4><div class="sp-chips">' + hpups.map(function (m) {
          return '<button type="button" class="s-chip' + (st.dfn.hpUp ? ' on' : '') + '" data-toggle="hpUp">' + icoImg(m.icon, 'm-ico') + esc(m.name) + ' +' + fmt(m.val) + '%</button>';
        }).join('') + '</div></div>';
      }
    } else if (popMode === 'breakdown') {
      title.textContent = T.breakdown;
      var res = calcCombo(st);
      var flRule = C.flModCombine === '加算' ? T.modeAdd : T.modeMul;
      var swRule = C.sheerWillCombine === '加算' ? T.modeAdd : T.modeMul;
      var ghRule = C.guardHalfMode === '被ダメ倍率2倍' ? T.modeDoubleDmg : T.modeHalveMit;
      var rdRule = C.rounding === '段階切り捨て' ? T.modeStepFloor : T.modeFinalFloor;
      h = '<div class="sp-bd">' +
          '<p>' + esc(T.potPerDmg) + ': ×' + fmt(C.potencyPerDmg) + ' · ' + esc(T.variance) + ': ±' + fmt(C.variancePct) + '%</p>' +
          '<p>' + esc(T.flMod) + ': ' + esc(flRule) + ' · ' + esc(T.bhSw) + ': ' + esc(swRule) + '</p>' +
          '<p>' + esc(T.guardHalved) + ': ' + esc(ghRule) + ' · ' + esc(rdRule) + '</p>' +
          '<p class="sp-warn">' + esc(T.provisional) + '</p>';
      if (!res.hits.length) h += '<p>' + esc(T.noSteps) + '</p>';
      else {
        h += '<table class="sp-tbl"><tr><th>#</th><th></th><th>' + esc(T.flMod) + '</th><th>' + esc(T.bhSw) + '</th><th>' + esc(T.buffTotal) + '</th><th>' + esc(T.guardFactor) + '</th><th></th></tr>';
        res.hits.forEach(function (x, idx) {
          h += '<tr><td>' + (idx + 1) + '</td><td>' + esc(DATA.actions[x.id].name) + '</td>' +
               '<td>×' + x.bd.fl.toFixed(3) + '</td><td>×' + x.bd.bhSw.toFixed(3) + '</td>' +
               '<td>×' + x.bd.bf.toFixed(3) + '</td><td>×' + x.bd.gd.toFixed(3) + '</td><td><strong>' + fmt(x.mid) + '</strong></td></tr>';
        });
        h += '</table>';
      }
      h += '</div>';
    } else if (popMode.indexOf('var-skill:') === 0 || popMode.indexOf('var-step:') === 0) {
      var isStep = popMode.indexOf('var-step:') === 0;
      var targetIdx = isStep ? parseInt(popMode.slice(9), 10) : -1;
      var targetAid = isStep ? (st.steps[targetIdx] ? st.steps[targetIdx].id : '') : popMode.slice(10);
      var va = DATA.actions[targetAid];
      if (!va) { closePop(); return; }
      var curKey = isStep ? st.steps[targetIdx].v : (varSel[targetAid] || va.variants[0].key);
      var hpInfo = calcDefHp(st.dfn);
      title.textContent = va.name;
      h = '<p class="sp-hint">' + esc(va.varHint || T.pickVar) + '</p><div class="sp-vars">';
      va.variants.forEach(function (vv) {
        var pv = 0;
        if (isStep) {
          var tmpSt = cloneState(st);
          tmpSt.steps[targetIdx].v = vv.key;
          var tmpRes = calcCombo(tmpSt);
          pv = tmpRes.hits[targetIdx] ? tmpRes.hits[targetIdx].mid : 0;
        } else {
          var vh = calcHit(targetAid, vv.key, st.att, st.dfn, { remHp: hpInfo.maxHp, targetMaxHp: hpInfo.maxHp });
          pv = vh.mid;
        }
        var on = vv.key === curKey ? ' on' : '';
        var pvVal = isStep ? ('step:' + targetIdx + ':' + vv.key) : ('skill:' + targetAid + ':' + vv.key);
        h += '<button type="button" class="sp-var' + on + '" data-pick-var="' + esc(pvVal) + '">' +
             '<span class="sp-var-lbl">' + esc(vv.label) + '</span>' +
             '<strong>' + fmt(pv) + '</strong></button>';
      });
      h += '</div>';
    } else if (popMode === 'share-card') {
      var cres = calcCombo(st);
      title.textContent = T.shareCard;
      var xHref = 'https://x.com/intent/tweet?text=' + encodeURIComponent(cardShareText(cres)) + '&url=' + encodeURIComponent(location.href);
      h = '<div class="sp-card">' +
          '<canvas id="sim-card-cv" class="sp-card-cv" width="1200" height="675"></canvas>' +
          '<div class="sp-card-acts">' +
          '<button type="button" class="s-pop-btn acc" data-card-action="copy">' + esc(T.copyImg) + '</button>' +
          '<button type="button" class="s-pop-btn" data-card-action="download">' + esc(T.savePng) + '</button>' +
          (canWebSharePng() ? '<button type="button" class="s-pop-btn" data-card-action="webshare">' + esc(T.share) + '</button>' : '') +
          '<a class="s-pop-btn" href="' + esc(xHref) + '" target="_blank" rel="noopener noreferrer">' + esc(T.postX) + '</a>' +
          '</div>' +
          '<p class="sp-card-msg" id="sim-card-msg" role="status" aria-live="polite">' + esc(T.cardHint) + '</p>' +
          '</div>';
      body.innerHTML = h;
      drawShareCard(document.getElementById('sim-card-cv'));
      return;
    }
    body.innerHTML = h;
  }

  var CARD_FONT = 'system-ui, -apple-system, "Segoe UI", "Yu Gothic UI", "Meiryo UI", "Hiragino Sans", sans-serif';

  function loadCardImg(relPath) {
    if (!relPath) return Promise.resolve(null);
    if (imgCache[relPath]) return imgCache[relPath];
    imgCache[relPath] = new Promise(function (resolve) {
      var img = new Image();
      img.onload = function () { resolve(img); };
      img.onerror = function () { resolve(null); };
      img.src = AP + 'assets/img/' + relPath;
    });
    return imgCache[relPath];
  }

  function canWebSharePng() {
    try {
      if (!navigator.share || !navigator.canShare || typeof File !== 'function') return false;
      return navigator.canShare({ files: [new File([new Uint8Array([137, 80, 78, 71])], 't.png', { type: 'image/png' })] });
    } catch (e) {
      return false;
    }
  }

  function canvasToPngBlob(cv) {
    return new Promise(function (resolve) {
      if (!cv || !cv.toBlob) { resolve(null); return; }
      try {
        cv.toBlob(function (b) { resolve(b || null); }, 'image/png');
      } catch (e) {
        resolve(null);
      }
    });
  }

  function cardFileName() {
    return 'flref-combo-' + st.att.job + '-' + st.dfn.job + '.png';
  }

  function cardShareText(res) {
    return DATA.jobs[st.att.job].name + ' → ' + DATA.jobs[st.dfn.job].name + ' ' +
      fmt(res.tMid) + ' (' + verdictText(res.verdict) + ')｜' + T.title;
  }

  function setCardMsg(msg) {
    var el = document.getElementById('sim-card-msg');
    if (el) el.textContent = msg;
  }

  function rrect(ctx, x, y, w, h, r) {
    var rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  function truncText(ctx, text, maxW) {
    var s = String(text || '');
    if (maxW <= 0) return '';
    if (ctx.measureText(s).width <= maxW) return s;
    var ell = '…';
    var lo = 0, hi = s.length;
    while (lo < hi) {
      var mid = Math.ceil((lo + hi) / 2);
      if (ctx.measureText(s.slice(0, mid) + ell).width <= maxW) lo = mid;
      else hi = mid - 1;
    }
    return lo > 0 ? s.slice(0, lo) + ell : '';
  }

  function drawAoeShape(ctx, shape, cx, cy, sz, color) {
    if (!shape || shape === 'none') return;
    ctx.save();
    ctx.translate(cx - sz / 2, cy - sz / 2);
    var k = sz / 16;
    ctx.scale(k, k);
    ctx.fillStyle = color;
    ctx.strokeStyle = color;
    ctx.lineJoin = 'round';
    if (shape === 'single') {
      ctx.beginPath(); ctx.arc(8, 8, 3.2, 0, Math.PI * 2); ctx.fill();
    } else if (shape === 'circle') {
      ctx.beginPath(); ctx.arc(8, 8, 5.8, 0, Math.PI * 2);
      ctx.globalAlpha = 0.28; ctx.fill();
      ctx.globalAlpha = 1; ctx.lineWidth = 1.8; ctx.stroke();
    } else if (shape === 'cone') {
      ctx.beginPath(); ctx.moveTo(8, 13.8); ctx.lineTo(2, 4.6);
      ctx.arc(8, 13.8, 10.98, Math.atan2(4.6 - 13.8, 2 - 8), Math.atan2(4.6 - 13.8, 14 - 8));
      ctx.closePath();
      ctx.globalAlpha = 0.28; ctx.fill();
      ctx.globalAlpha = 1; ctx.lineWidth = 1.6; ctx.stroke();
    } else if (shape === 'line') {
      rrect(ctx, 5.3, 1.8, 5.4, 12.4, 1.3);
      ctx.globalAlpha = 0.28; ctx.fill();
      ctx.globalAlpha = 1; ctx.lineWidth = 1.6; ctx.stroke();
    } else if (shape === 'cross') {
      ctx.beginPath();
      ctx.moveTo(5.8, 1.8); ctx.lineTo(10.2, 1.8); ctx.lineTo(10.2, 5.8); ctx.lineTo(14.2, 5.8);
      ctx.lineTo(14.2, 10.2); ctx.lineTo(10.2, 10.2); ctx.lineTo(10.2, 14.2); ctx.lineTo(5.8, 14.2);
      ctx.lineTo(5.8, 10.2); ctx.lineTo(1.8, 10.2); ctx.lineTo(1.8, 5.8); ctx.lineTo(5.8, 5.8);
      ctx.closePath();
      ctx.globalAlpha = 0.28; ctx.fill();
      ctx.globalAlpha = 1; ctx.lineWidth = 1.4; ctx.stroke();
    }
    ctx.restore();
  }

  function drawPill(ctx, x, y, h, text, opts) {
    opts = opts || {};
    var fs = opts.fontSize || 14;
    var font = (opts.weight || 600) + ' ' + fs + 'px ' + CARD_FONT;
    var px = opts.px !== undefined ? opts.px : 9;
    var icoSz = opts.img ? (opts.icoSz || 18) : 0;
    var dotSz = (!opts.img && opts.dot) ? 8 : 0;
    var gap = (icoSz || dotSz) ? 5 : 0;
    ctx.font = font;
    var maxTxtW = opts.maxW ? Math.max(0, opts.maxW - px * 2 - icoSz - dotSz - gap) : 9999;
    var label = truncText(ctx, text, maxTxtW);
    var tw = ctx.measureText(label).width;
    var w = px * 2 + icoSz + dotSz + gap + tw;
    rrect(ctx, x, y, w, h, opts.radius !== undefined ? opts.radius : h / 2);
    ctx.fillStyle = opts.bg || '#2e2e2b';
    ctx.fill();
    if (opts.border) {
      ctx.strokeStyle = opts.border;
      ctx.lineWidth = 1;
      ctx.stroke();
    }
    var cx = x + px;
    if (opts.img) {
      ctx.save();
      rrect(ctx, cx, y + (h - icoSz) / 2, icoSz, icoSz, 3);
      ctx.clip();
      ctx.drawImage(opts.img, cx, y + (h - icoSz) / 2, icoSz, icoSz);
      ctx.restore();
      cx += icoSz + gap;
    } else if (opts.dot) {
      ctx.fillStyle = opts.dot;
      ctx.beginPath();
      ctx.arc(cx + dotSz / 2, y + h / 2, dotSz / 2, 0, Math.PI * 2);
      ctx.fill();
      cx += dotSz + gap;
    }
    ctx.fillStyle = opts.fg || '#f0efec';
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    ctx.fillText(label, cx, y + h / 2 + 0.5);
    return w;
  }

  function drawRoundedIcon(ctx, img, x, y, sz, r) {
    if (!img) {
      rrect(ctx, x, y, sz, sz, r);
      ctx.fillStyle = '#2e2e2b';
      ctx.fill();
      return;
    }
    ctx.save();
    rrect(ctx, x, y, sz, sz, r);
    ctx.clip();
    ctx.drawImage(img, x, y, sz, sz);
    ctx.restore();
  }

  function drawCustomModIcon(ctx, kind, x, y, sz) {
    ctx.save();
    if (kind === 'sw') {
      ctx.translate(x, y);
      var ks = sz / 64;
      ctx.scale(ks, ks);
      rrect(ctx, 4, 4, 56, 56, 12);
      ctx.fillStyle = '#2a1d10';
      ctx.fill();
      ctx.strokeStyle = '#f59e0b';
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(32, 10);
      ctx.lineTo(50, 18);
      ctx.lineTo(50, 33);
      ctx.bezierCurveTo(50, 44, 42, 51, 32, 55);
      ctx.bezierCurveTo(22, 51, 14, 44, 14, 33);
      ctx.lineTo(14, 18);
      ctx.closePath();
      ctx.fillStyle = '#92400e';
      ctx.fill();
      ctx.strokeStyle = '#fbbf24';
      ctx.lineWidth = 2.5;
      ctx.lineJoin = 'round';
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(32, 17);
      ctx.bezierCurveTo(36, 24, 41, 27, 40, 35);
      ctx.bezierCurveTo(39, 41, 35, 45, 32, 47);
      ctx.bezierCurveTo(29, 45, 25, 41, 24, 35);
      ctx.bezierCurveTo(23, 29, 28, 24, 32, 17);
      ctx.closePath();
      ctx.fillStyle = '#fef3c7';
      ctx.fill();
    } else if (kind === 'snow') {
      rrect(ctx, x, y, sz, sz, 5);
      ctx.fillStyle = '#122824';
      ctx.fill();
      ctx.strokeStyle = '#199e70';
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.translate(x + sz * 0.06, y + sz * 0.06);
      var kn = (sz * 0.88) / 64;
      ctx.scale(kn, kn);
      ctx.fillStyle = '#eef6ff';
      ctx.strokeStyle = '#b8d4f0';
      ctx.lineWidth = 1.4;
      ctx.beginPath(); ctx.ellipse(24, 11, 4, 9, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.ellipse(40, 11, 4, 9, 0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#f7fbff';
      ctx.beginPath(); ctx.arc(32, 25, 11, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#eaf3ff';
      ctx.beginPath(); ctx.arc(32, 47, 15, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#2a3340';
      ctx.beginPath(); ctx.arc(28, 24, 1.8, 0, Math.PI * 2); ctx.fill();
      ctx.beginPath(); ctx.arc(36, 24, 1.8, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = '#2a3340';
      ctx.lineWidth = 1.4;
      ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(30, 29); ctx.quadraticCurveTo(32, 30.5, 34, 29); ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(32, 41); ctx.lineTo(36, 47); ctx.lineTo(32, 53); ctx.lineTo(28, 47);
      ctx.closePath();
      ctx.fillStyle = '#3987e5';
      ctx.fill();
      ctx.strokeStyle = '#cde2fb';
      ctx.lineWidth = 1;
      ctx.stroke();
    }
    ctx.restore();
  }

  function verdictColors(v) {
    if (v === 'guaranteed_ko') return { bg: '#e34948', fg: '#ffffff' };
    if (v === 'median_ko') return { bg: '#fab219', fg: '#111111' };
    if (v === 'high_roll_ko') return { bg: '#f2c230', fg: '#111111' };
    return { bg: '#2e2e2b', fg: '#f0efec' };
  }

  function drawShareCard(cv) {
    if (!cv) return;
    delete cv.dataset.cardReady;
    var seq = ++cardRenderSeq;
    var res = calcCombo(st);
    var aj = DATA.jobs[st.att.job], dj = DATA.jobs[st.dfn.job];

    var paths = {};
    paths['job_' + aj.code + '.png'] = 1;
    paths['job_' + dj.code + '.png'] = 1;
    if (st.att.bh > 0) paths['bh' + st.att.bh + '.png'] = 1;
    if (st.dfn.bh > 0) paths['bh' + st.dfn.bh + '.png'] = 1;
    if (st.dfn.guard !== 'none') paths['pvp/CMN-GUARD.png'] = 1;
    var attModIds = st.att.buffs.concat(st.att.debuffs);
    attModIds.forEach(function (id) { if (DATA.mods[id] && DATA.mods[id].icon) paths[DATA.mods[id].icon] = 1; });
    var defModIds = st.dfn.mits.concat(st.dfn.bars, st.dfn.vulns);
    defModIds.forEach(function (id) { if (DATA.mods[id] && DATA.mods[id].icon) paths[DATA.mods[id].icon] = 1; });
    if (st.dfn.hpUp && DATA.mods['HPUP-WAR-LB01'] && DATA.mods['HPUP-WAR-LB01'].icon) paths[DATA.mods['HPUP-WAR-LB01'].icon] = 1;
    var stepShow = res.hits.length > 12 ? 11 : res.hits.length;
    for (var pi = 0; pi < stepShow; pi++) {
      var sa = DATA.actions[res.hits[pi].id];
      if (sa && sa.icon) paths[sa.icon] = 1;
    }

    var keys = Object.keys(paths);
    Promise.all(keys.map(function (k) { return loadCardImg(k); })).then(function (loaded) {
      if (seq !== cardRenderSeq || !cv.isConnected) return;
      var imgs = {};
      for (var ii = 0; ii < keys.length; ii++) imgs[keys[ii]] = loaded[ii];

      var W = 1200, H = 675;
      var ctx = cv.getContext('2d');
      ctx.clearRect(0, 0, W, H);

      // Background
      var bgGrad = ctx.createLinearGradient(0, 0, W, H);
      bgGrad.addColorStop(0, '#0d1117');
      bgGrad.addColorStop(1, '#131b2b');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, W, H);

      var glow = ctx.createRadialGradient(W - 140, 40, 20, W - 140, 40, 560);
      glow.addColorStop(0, res.ko ? 'rgba(227, 73, 72, 0.20)' : 'rgba(57, 135, 229, 0.20)');
      glow.addColorStop(1, 'rgba(0, 0, 0, 0)');
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, W, H);

      // Outer frame
      rrect(ctx, 24, 24, 1152, 627, 20);
      ctx.fillStyle = '#16181d';
      ctx.fill();
      ctx.strokeStyle = '#2d333f';
      ctx.lineWidth = 2;
      ctx.stroke();

      // Top accent bar
      rrect(ctx, 44, 24, 1112, 4, 2);
      ctx.fillStyle = res.ko ? '#e34948' : '#3987e5';
      ctx.fill();

      // Helper for matchup boxes
      function drawMatchupBox(bx, by, bw, bh, accent, sideLbl, jobObj, modStr, modColor, bhLv, icons) {
        rrect(ctx, bx, by, bw, bh, 14);
        ctx.fillStyle = '#1f2228';
        ctx.fill();
        ctx.strokeStyle = '#2d333f';
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.save();
        rrect(ctx, bx, by, bw, bh, 14);
        ctx.clip();
        ctx.fillStyle = accent;
        ctx.fillRect(bx, by, 5, bh);
        ctx.restore();

        drawRoundedIcon(ctx, imgs['job_' + jobObj.code + '.png'], bx + 18, by + 19, 52, 10);

        var hasIcons = icons.length > 0;
        var headerY = hasIcons ? (by + 27) : (by + bh / 2);
        var tx = bx + 84;
        var rightPad = 16;
        if (bhLv > 0 && imgs['bh' + bhLv + '.png']) {
          ctx.drawImage(imgs['bh' + bhLv + '.png'], bx + bw - rightPad - 24, headerY - 16, 24, 32);
          rightPad += 34;
        }
        var maxHdrX = bx + bw - rightPad;

        ctx.textBaseline = 'middle';
        ctx.textAlign = 'left';
        ctx.font = '600 15px ' + CARD_FONT;
        var sideW = ctx.measureText(sideLbl).width;
        ctx.fillStyle = '#a3a19a';
        ctx.fillText(sideLbl, tx, headerY);
        var nx = tx + sideW + 10;

        ctx.font = '700 18px ' + CARD_FONT;
        var modW = ctx.measureText(modStr).width;
        var maxNameW = Math.max(40, maxHdrX - nx - modW - 12);
        ctx.font = '700 24px ' + CARD_FONT;
        var jname = truncText(ctx, jobObj.name, maxNameW);
        ctx.fillStyle = '#f0efec';
        ctx.fillText(jname, nx, headerY);
        var jw = ctx.measureText(jname).width;

        ctx.font = '700 18px ' + CARD_FONT;
        ctx.fillStyle = modColor;
        ctx.fillText(modStr, nx + jw + 10, headerY + 1);

        if (hasIcons) {
          var iy = by + 50;
          var ix = tx;
          var isz = 28;
          var igap = 6;
          var limitX = bx + bw - 14;
          for (var i = 0; i < icons.length; i++) {
            var item = icons[i];
            var remainCount = icons.length - i;
            var remW = limitX - ix;
            var reserveMore = remainCount > 1 ? 42 : 0;
            if (isz > remW - reserveMore && i > 0) {
              drawPill(ctx, ix, iy, isz, '+' + remainCount, {
                fontSize: 13, px: 8, radius: 6,
                bg: '#2e2e2b', fg: '#cfcec4', border: '#3f4552'
              });
              break;
            }
            if (item.custom) {
              drawCustomModIcon(ctx, item.custom, ix, iy, isz);
            } else {
              drawRoundedIcon(ctx, item.img, ix, iy, isz, 5);
              if (item.border) {
                rrect(ctx, ix, iy, isz, isz, 5);
                ctx.strokeStyle = item.border;
                ctx.lineWidth = 1.5;
                ctx.stroke();
              }
            }
            if (item.tag) {
              var bSz = 14;
              var bxT = ix + isz - bSz + 1;
              var byT = iy + isz - bSz + 1;
              rrect(ctx, bxT, byT, bSz, bSz, 4);
              ctx.fillStyle = '#16181d';
              ctx.fill();
              ctx.strokeStyle = '#fab219';
              ctx.lineWidth = 1;
              ctx.stroke();
              ctx.font = '700 10px ' + CARD_FONT;
              ctx.fillStyle = '#fab219';
              ctx.textAlign = 'center';
              ctx.textBaseline = 'middle';
              ctx.fillText(item.tag, bxT + bSz / 2, byT + bSz / 2 + 0.5);
            }
            ix += isz + igap;
          }
        }
      }

      var attIcons = [];
      if (st.att.sw) attIcons.push({ custom: 'sw' });
      st.att.buffs.forEach(function (id) {
        var m = DATA.mods[id];
        if (m) attIcons.push({ img: imgs[m.icon], border: 'rgba(57, 135, 229, 0.8)' });
      });
      st.att.debuffs.forEach(function (id) {
        var m = DATA.mods[id];
        if (m) attIcons.push({ img: imgs[m.icon], border: '#e34948' });
      });
      drawMatchupBox(44, 44, 532, 90, '#3987e5', T.selfSide, aj, signedPct(aj.dmgMod), aj.dmgMod === 0 ? '#a3a19a' : '#60a5fa', st.att.bh, attIcons);

      ctx.font = '700 28px ' + CARD_FONT;
      ctx.fillStyle = '#64748b';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('→', 600, 89);

      var defIcons = [];
      if (st.dfn.guard !== 'none') defIcons.push({
        img: imgs['pvp/CMN-GUARD.png'],
        border: st.dfn.guard === 'halved' ? '#fab219' : 'rgba(57, 135, 229, 0.8)',
        tag: st.dfn.guard === 'halved' ? '½' : ''
      });
      if (st.dfn.snow && DATA.snowEnabled) defIcons.push({ custom: 'snow' });
      if (st.dfn.hpUp && DATA.mods['HPUP-WAR-LB01']) {
        var hm = DATA.mods['HPUP-WAR-LB01'];
        defIcons.push({ img: imgs[hm.icon], border: '#199e70' });
      }
      st.dfn.mits.concat(st.dfn.bars).forEach(function (id) {
        var m = DATA.mods[id];
        if (m) defIcons.push({ img: imgs[m.icon], border: 'rgba(57, 135, 229, 0.8)' });
      });
      st.dfn.vulns.forEach(function (id) {
        var m = DATA.mods[id];
        if (m) defIcons.push({ img: imgs[m.icon], border: '#e34948' });
      });
      drawMatchupBox(624, 44, 532, 90, '#e34948', T.defSide, dj, signedPct(dj.takenMod), dj.takenMod === 0 ? '#a3a19a' : '#f87171', st.dfn.bh, defIcons);

      // Left Summary Panel
      rrect(ctx, 44, 150, 456, 438, 14);
      ctx.fillStyle = '#1f2228';
      ctx.fill();
      ctx.strokeStyle = '#2d333f';
      ctx.lineWidth = 1;
      ctx.stroke();

      var lx = 66, lw = 412;
      drawPill(ctx, lx, 172, 30, T.single, { fontSize: 15, weight: 700, px: 12, bg: '#2e2e2b', fg: '#cfcec4' });
      var vCol = verdictColors(res.verdict);
      var vLbl = verdictText(res.verdict);
      ctx.font = '700 16px ' + CARD_FONT;
      var vEstW = Math.min(lw - 100, ctx.measureText(vLbl).width + 26);
      drawPill(ctx, lx + lw - vEstW, 171, 32, vLbl, { fontSize: 16, weight: 700, px: 13, bg: vCol.bg, fg: vCol.fg, maxW: lw - 100 });

      var totStr = fmt(res.tMid);
      var totFs = 60;
      ctx.font = '800 ' + totFs + 'px ' + CARD_FONT;
      while (totFs > 42 && ctx.measureText(totStr).width > lw) {
        totFs -= 4;
        ctx.font = '800 ' + totFs + 'px ' + CARD_FONT;
      }
      ctx.fillStyle = '#f0efec';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(totStr, lx, 246);

      var curY = 286;
      if (C.variancePct > 0) {
        ctx.font = '500 18px ' + CARD_FONT;
        ctx.fillStyle = '#cfcec4';
        ctx.fillText(fmt(res.tMin) + '–' + fmt(res.tMax), lx, curY);
        curY += 28;
      } else {
        curY = 298;
      }

      // Effective HP & remaining/overkill
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'left';
      ctx.font = '500 16px ' + CARD_FONT;
      ctx.fillStyle = '#a3a19a';
      var eLbl = T.effectiveHp + ' ';
      ctx.fillText(eLbl, lx, curY);
      ctx.font = '700 17px ' + CARD_FONT;
      ctx.fillStyle = '#f0efec';
      ctx.fillText(fmt(res.eff), lx + ctx.measureText(eLbl).width, curY);

      ctx.textAlign = 'right';
      if (res.remMid >= 0) {
        ctx.font = '500 16px ' + CARD_FONT;
        ctx.fillStyle = '#a3a19a';
        var rVal = fmt(res.remMid);
        ctx.font = '700 17px ' + CARD_FONT;
        var rValW = ctx.measureText(rVal).width;
        ctx.fillStyle = '#cfcec4';
        ctx.fillText(rVal, lx + lw, curY);
        ctx.font = '500 16px ' + CARD_FONT;
        ctx.fillStyle = '#a3a19a';
        ctx.fillText(T.remaining + ' ', lx + lw - rValW, curY);
      } else {
        var oVal = fmt(-res.remMid);
        ctx.font = '700 17px ' + CARD_FONT;
        var oValW = ctx.measureText(oVal).width;
        ctx.fillStyle = '#f87171';
        ctx.fillText(oVal, lx + lw, curY);
        ctx.font = '500 16px ' + CARD_FONT;
        ctx.fillText(T.overkill + ' ', lx + lw - oValW, curY);
      }
      curY += 22;

      if (res.bar > 0) {
        ctx.textAlign = 'left';
        ctx.font = '400 14px ' + CARD_FONT;
        ctx.fillStyle = '#a3a19a';
        ctx.fillText(truncText(ctx, T.maxHp + ' ' + fmt(res.maxHp) + ' + ' + T.barrier + ' ' + fmt(res.bar), lw), lx, curY);
        curY += 20;
      }

      // HP Bar
      var barY = curY + 2;
      var barH = 14;
      var barW = lw - 68;
      rrect(ctx, lx, barY, barW, barH, 7);
      ctx.fillStyle = '#2e2e2b';
      ctx.fill();
      var fillRatio = res.ko ? 1 : Math.max(0, Math.min(1, res.pctEff / 100));
      if (fillRatio > 0) {
        ctx.save();
        rrect(ctx, lx, barY, barW, barH, 7);
        ctx.clip();
        ctx.fillStyle = '#e34948';
        ctx.fillRect(lx, barY, Math.max(barH, barW * fillRatio), barH);
        ctx.restore();
      }
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.font = '700 16px ' + CARD_FONT;
      ctx.fillStyle = res.ko ? '#f87171' : '#cfcec4';
      ctx.fillText(fmt1(res.pctEff) + '%', lx + lw, barY + barH / 2 + 0.5);

      // AoE Breakdown
      if (res.aoeVariants && res.aoeVariants.length > 0) {
        var ay = barY + 34;
        ctx.strokeStyle = '#2d333f';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(lx, ay);
        ctx.lineTo(lx + lw, ay);
        ctx.stroke();
        ay += 14;

        drawPill(ctx, lx, ay, 26, T.aoe, { fontSize: 14, weight: 700, px: 10, bg: 'rgba(57, 135, 229, 0.22)', border: 'rgba(57, 135, 229, 0.5)', fg: '#f0efec' });
        ay += 34;

        var aList = res.aoeVariants;
        var aShow = aList.length > 4 ? 3 : aList.length;
        for (var ai = 0; ai < aShow; ai++) {
          var av = aList[ai];
          var rowMid = ay + 15;
          var hasMini = aList.length === 1 && av.mid > 0;
          var miniW = 0;
          if (hasMini) {
            var mCol = verdictColors(av.verdict);
            var mLbl = verdictText(av.verdict);
            ctx.font = '700 13px ' + CARD_FONT;
            miniW = ctx.measureText(mLbl).width + 20;
            drawPill(ctx, lx + lw - miniW, rowMid - 12, 24, mLbl, { fontSize: 13, weight: 700, px: 10, bg: mCol.bg, fg: mCol.fg });
            miniW += 8;
          }
          ctx.textAlign = 'right';
          ctx.textBaseline = 'middle';
          ctx.font = '700 18px ' + CARD_FONT;
          ctx.fillStyle = '#f0efec';
          var aVal = fmt(av.mid);
          var aValW = ctx.measureText(aVal).width;
          ctx.fillText(aVal, lx + lw - miniW, rowMid);

          var ax = lx;
          if (av.shape && av.shape !== 'none') {
            drawAoeShape(ctx, av.shape, ax + 9, rowMid, 16, '#93c5fd');
            ax += 24;
          }
          ctx.textAlign = 'left';
          ctx.font = '500 16px ' + CARD_FONT;
          ctx.fillStyle = '#cfcec4';
          ctx.fillText(truncText(ctx, av.label || '', Math.max(20, lx + lw - miniW - aValW - 12 - ax)), ax, rowMid);
          ay += 33;
        }
        if (aList.length > 4) {
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          ctx.font = '500 15px ' + CARD_FONT;
          ctx.fillStyle = '#a3a19a';
          ctx.fillText('+' + (aList.length - 3), lx + 4, ay + 12);
        }
      }

      // Right Combo Steps Panel
      rrect(ctx, 518, 150, 638, 438, 14);
      ctx.fillStyle = '#1f2228';
      ctx.fill();
      ctx.strokeStyle = '#2d333f';
      ctx.lineWidth = 1;
      ctx.stroke();

      var rx = 538, rw = 598;
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'left';
      ctx.font = '700 20px ' + CARD_FONT;
      ctx.fillStyle = '#f0efec';
      ctx.fillText(T.comboTotal, rx, 180);
      ctx.textAlign = 'right';
      ctx.font = '600 16px ' + CARD_FONT;
      ctx.fillStyle = '#a3a19a';
      ctx.fillText(res.hits.length ? ('1–' + res.hits.length) : '0', rx + rw, 180);

      if (!res.hits.length) {
        ctx.textAlign = 'center';
        ctx.font = '500 18px ' + CARD_FONT;
        ctx.fillStyle = '#a3a19a';
        ctx.fillText(T.noSteps, rx + rw / 2, 385);
      } else {
        var isTwoCol = res.hits.length >= 7;
        var colW = isTwoCol ? 294 : rw;
        var colGap = isTwoCol ? 10 : 0;
        var rowH = 55;
        var rowGap = 6;
        var startY = 208;
        var drawCount = res.hits.length > 12 ? 11 : res.hits.length;

        for (var hi = 0; hi < drawCount; hi++) {
          var hObj = res.hits[hi];
          var act = DATA.actions[hObj.id];
          var vo = getVar(act, hObj.v);
          var vtag = vo.label || '';
          if (vo.kind === 'wildfire' && vo.fixedCount === 0 && hObj.hc > 0) vtag = hObj.hc + '×';
          var colIdx = isTwoCol ? (hi >= 6 ? 1 : 0) : 0;
          var rowIdx = isTwoCol ? (hi % 6) : hi;
          var sx = rx + colIdx * (colW + colGap);
          var sy = startY + rowIdx * (rowH + rowGap);
          var sMidY = sy + rowH / 2;

          rrect(ctx, sx, sy, colW, rowH, 10);
          ctx.fillStyle = '#262a31';
          ctx.fill();
          ctx.strokeStyle = '#333842';
          ctx.lineWidth = 1;
          ctx.stroke();

          var icoSz = isTwoCol ? 30 : 36;
          var noW = isTwoCol ? 26 : 28;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.font = '600 ' + (isTwoCol ? 14 : 16) + 'px ' + CARD_FONT;
          ctx.fillStyle = '#a3a19a';
          ctx.fillText(String(hi + 1), sx + (isTwoCol ? 15 : 18), sMidY);

          var ix = sx + (isTwoCol ? 3 : 4) + noW;
          drawRoundedIcon(ctx, imgs[act.icon], ix, sMidY - icoSz / 2, icoSz, 6);

          var dStr = fmt(hObj.mid);
          ctx.textAlign = 'right';
          ctx.font = '700 ' + (isTwoCol ? 17 : 20) + 'px ' + CARD_FONT;
          ctx.fillStyle = '#f0efec';
          var dW = ctx.measureText(dStr).width;
          ctx.fillText(dStr, sx + colW - (isTwoCol ? 10 : 14), sMidY);

          var nxStart = ix + icoSz + (isTwoCol ? 8 : 10);
          var nxEnd = sx + colW - (isTwoCol ? 10 : 14) - dW - 8;
          var availW = Math.max(0, nxEnd - nxStart);

          var badges = [];
          if (vtag) badges.push({ label: vtag, bg: '#343944', fg: '#cfcec4' });
          if (!isTwoCol && hObj.trans && hObj.trans.length) {
            hObj.trans.forEach(function (tr) {
              badges.push({ label: transLabel(tr), bg: 'rgba(250, 178, 25, 0.16)', fg: '#fab219' });
            });
          }

          var nameFs = isTwoCol ? 15 : 18;
          ctx.font = '700 ' + nameFs + 'px ' + CARD_FONT;
          var fullNameW = ctx.measureText(act.name).width;
          var bList = [];
          var bTotal = 0;
          var minNameKeep = isTwoCol ? 68 : 110;
          for (var bi = 0; bi < badges.length; bi++) {
            var bd = badges[bi];
            ctx.font = '600 ' + (isTwoCol ? 11 : 13) + 'px ' + CARD_FONT;
            var bwEst = ctx.measureText(bd.label).width + (isTwoCol ? 10 : 14) + 5;
            var keepForName = Math.min(fullNameW, minNameKeep);
            if (keepForName + bTotal + bwEst <= availW) {
              bList.push(bd);
              bTotal += bwEst;
            } else if (bi === 0 && !isTwoCol && vtag && minNameKeep + bwEst - 30 <= availW) {
              bList.push(bd);
              bTotal += bwEst;
            } else {
              break;
            }
          }

          ctx.font = '700 ' + nameFs + 'px ' + CARD_FONT;
          var nameStr = truncText(ctx, act.name, Math.max(20, availW - bTotal));
          ctx.textAlign = 'left';
          ctx.fillStyle = '#f0efec';
          ctx.fillText(nameStr, nxStart, sMidY);
          var bxCur = nxStart + ctx.measureText(nameStr).width + 6;
          for (var bj = 0; bj < bList.length; bj++) {
            var bItem = bList[bj];
            var bH = isTwoCol ? 20 : 22;
            var bW = drawPill(ctx, bxCur, sMidY - bH / 2, bH, bItem.label, {
              fontSize: isTwoCol ? 11 : 13, weight: 600, px: isTwoCol ? 5 : 7, radius: 6,
              bg: bItem.bg, fg: bItem.fg
            });
            bxCur += bW + 5;
          }
        }

        if (res.hits.length > 12) {
          var ox = rx + colW + colGap;
          var oy = startY + 5 * (rowH + rowGap);
          var oMidY = oy + rowH / 2;
          var remDmg = 0;
          for (var ri = 11; ri < res.hits.length; ri++) remDmg += res.hits[ri].mid;
          rrect(ctx, ox, oy, colW, rowH, 10);
          ctx.fillStyle = '#23262d';
          ctx.fill();
          ctx.strokeStyle = '#333842';
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.textAlign = 'left';
          ctx.textBaseline = 'middle';
          ctx.font = '700 17px ' + CARD_FONT;
          ctx.fillStyle = '#cfcec4';
          ctx.fillText('+' + (res.hits.length - 11), ox + 16, oMidY);
          ctx.textAlign = 'right';
          ctx.fillStyle = '#f0efec';
          ctx.fillText(fmt(remDmg), ox + colW - 10, oMidY);
        }
      }

      // Footer (no patch version, no provisional/beta note)
      ctx.strokeStyle = '#2d333f';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(44, 598);
      ctx.lineTo(1156, 598);
      ctx.stroke();

      ctx.fillStyle = '#3987e5';
      ctx.beginPath();
      ctx.arc(50, 622, 5, 0, Math.PI * 2);
      ctx.fill();

      ctx.textBaseline = 'middle';
      ctx.textAlign = 'left';
      ctx.font = '700 18px ' + CARD_FONT;
      ctx.fillStyle = '#e2e8f0';
      var domStr = 'flref.allaganeye.cc';
      ctx.fillText(domStr, 64, 622);
      var domW = ctx.measureText(domStr).width;
      ctx.font = '500 17px ' + CARD_FONT;
      ctx.fillStyle = '#94a3b8';
      ctx.fillText(' · ' + T.simName, 64 + domW, 622);

      ctx.textAlign = 'right';
      ctx.font = '500 16px ' + CARD_FONT;
      ctx.fillStyle = '#94a3b8';
      ctx.fillText('© SQUARE ENIX', 1156, 622);

      cv.dataset.cardReady = '1';
    });
  }

  function openPop(mode) {
    popMode = mode;
    document.getElementById('sim-pop-bg').hidden = false;
    renderPop();
  }
  function closePop() {
    popMode = null;
    document.getElementById('sim-pop-bg').hidden = true;
  }

  document.querySelector('.panel.sim').addEventListener('click', function (e) {
    var t = e.target;
    var btn = t.closest('button');
    if (t.id === 'sim-pop-bg') { closePop(); return; }
    if (!btn) return;
    if (btn.dataset.closePop !== undefined) { closePop(); return; }
    if (btn.dataset.openPop) { openPop(btn.dataset.openPop); return; }
    if (btn.dataset.cardAction) {
      var cv = document.getElementById('sim-card-cv');
      var ca = btn.dataset.cardAction;
      if (ca === 'copy') {
        try {
          if (typeof ClipboardItem === 'function' && navigator.clipboard && navigator.clipboard.write) {
            var item = new ClipboardItem({ 'image/png': canvasToPngBlob(cv).then(function (b) { if (!b) throw new Error('no-blob'); return b; }) });
            navigator.clipboard.write([item]).then(
              function () { setCardMsg(T.imgCopied); },
              function () { setCardMsg(T.copyFailed); }
            );
          } else {
            setCardMsg(T.copyFailed);
          }
        } catch (err) {
          setCardMsg(T.copyFailed);
        }
      } else if (ca === 'download') {
        canvasToPngBlob(cv).then(function (blob) {
          if (!blob) { setCardMsg(T.copyFailed); return; }
          var url = URL.createObjectURL(blob);
          var dl = document.createElement('a');
          dl.href = url;
          dl.download = cardFileName();
          document.body.appendChild(dl);
          dl.click();
          dl.remove();
          setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
          setCardMsg(T.pngSaved);
        });
      } else if (ca === 'webshare') {
        canvasToPngBlob(cv).then(function (blob) {
          if (!blob) { setCardMsg(T.copyFailed); return; }
          var file = new File([blob], cardFileName(), { type: 'image/png' });
          navigator.share({ files: [file], title: T.title, text: cardShareText(calcCombo(st)), url: location.href }).catch(function (err) {
            if (!err || err.name !== 'AbortError') setCardMsg(T.copyFailed);
          });
        });
      }
      return;
    }
    if (btn.dataset.attBh !== undefined) { st.att.bh = parseInt(btn.dataset.attBh, 10); render(); return; }
    if (btn.dataset.defBh !== undefined) { st.dfn.bh = parseInt(btn.dataset.defBh, 10); render(); return; }
    if (btn.dataset.toggle) {
      var tg = btn.dataset.toggle;
      if (tg === 'sw') st.att.sw = !st.att.sw;
      else if (tg === 'guard') st.dfn.guard = st.dfn.guard === 'none' ? 'active' : 'none';
      else if (tg === 'snow' && DATA.snowEnabled) st.dfn.snow = !st.dfn.snow;
      else if (tg === 'hpUp') st.dfn.hpUp = !st.dfn.hpUp;
      render(); return;
    }
    if (btn.dataset.action === 'swap') {
      var tmpJ = st.att.job; st.att.job = st.dfn.job; st.dfn.job = tmpJ;
      var tmpB = st.att.bh; st.att.bh = st.dfn.bh; st.dfn.bh = tmpB;
      st.att.buffs = []; st.dfn.mits = []; st.dfn.bars = []; st.dfn.hpUp = false; st.steps = [];
      activeTab = 'n0'; comboPage = 0; render(); return;
    }
    if (btn.dataset.action === 'clear-att') {
      st.att.bh = 0; st.att.sw = false; st.att.buffs = []; st.att.debuffs = [];
      render(); return;
    }
    if (btn.dataset.action === 'clear-def') {
      st.dfn.bh = 0; st.dfn.guard = 'none'; st.dfn.snow = false; st.dfn.hpUp = false;
      st.dfn.mits = []; st.dfn.bars = []; st.dfn.vulns = [];
      render(); return;
    }
    if (btn.dataset.action === 'clear') { st.steps = []; comboPage = 0; render(); return; }
    if (btn.dataset.tab) { activeTab = btn.dataset.tab; render(); return; }
    if (btn.dataset.cpage !== undefined) { comboPage = parseInt(btn.dataset.cpage, 10); render(); return; }
    if (btn.dataset.cycleVar) {
      var aid = btn.dataset.cycleVar, a = DATA.actions[aid];
      if (a.variants.length >= 3) { openPop('var-skill:' + aid); return; }
      var curK = varSel[aid] || a.variants[0].key, idx = 0;
      for (var i = 0; i < a.variants.length; i++) if (a.variants[i].key === curK) idx = i;
      varSel[aid] = a.variants[(idx + 1) % a.variants.length].key;
      render(); return;
    }
    if (btn.dataset.stepVar !== undefined) {
      var sidx = parseInt(btn.dataset.stepVar, 10);
      var stp = st.steps[sidx];
      if (!stp) return;
      var sa = DATA.actions[stp.id];
      if (sa.variants.length >= 3) { openPop('var-step:' + sidx); return; }
      var si = 0;
      for (var j = 0; j < sa.variants.length; j++) if (sa.variants[j].key === stp.v) si = j;
      stp.v = sa.variants[(si + 1) % sa.variants.length].key;
      render(); return;
    }
    if (btn.dataset.pickVar) {
      var pvp = btn.dataset.pickVar.split(':');
      if (pvp[0] === 'step') {
        var psi = parseInt(pvp[1], 10);
        if (st.steps[psi]) st.steps[psi].v = pvp[2];
      } else if (pvp[0] === 'skill') {
        varSel[pvp[1]] = pvp[2];
      }
      closePop(); render(); return;
    }
    if (btn.dataset.add) {
      var ad = btn.dataset.add, ao = DATA.actions[ad];
      st.steps.push({ id: ad, v: varSel[ad] || ao.variants[0].key });
      comboPage = Math.max(0, Math.ceil(st.steps.length / DATA.comboPerPage) - 1);
      render(); return;
    }
    if (btn.dataset.del !== undefined) {
      st.steps.splice(parseInt(btn.dataset.del, 10), 1);
      render(); return;
    }
    if (btn.dataset.mv) {
      var mp = btn.dataset.mv.split(':'), from = parseInt(mp[0], 10), to = from + parseInt(mp[1], 10);
      if (to >= 0 && to < st.steps.length) {
        var swp = st.steps[from]; st.steps[from] = st.steps[to]; st.steps[to] = swp;
        render();
      }
      return;
    }
    if (btn.dataset.pickJob) {
      var pj = btn.dataset.pickJob.split(':');
      var nj = DATA.jobs[pj[1]];
      if (pj[0] === 'att') {
        st.att.job = pj[1];
        st.att.buffs = st.att.buffs.filter(function (id) { return modEligible(DATA.mods[id], nj); });
        st.steps = []; activeTab = 'n0'; comboPage = 0;
      } else {
        st.dfn.job = pj[1];
        st.dfn.mits = st.dfn.mits.filter(function (id) { return modEligible(DATA.mods[id], nj); });
        st.dfn.bars = st.dfn.bars.filter(function (id) { return modEligible(DATA.mods[id], nj); });
        st.dfn.vulns = st.dfn.vulns.filter(function (id) { return modEligible(DATA.mods[id], nj); });
        st.dfn.hpUp = false;
      }
      closePop(); render(); return;
    }
    if (btn.dataset.mod) {
      var md = btn.dataset.mod.split(':'), side = md[0], key = md[1], mid = md[2];
      var arr = side === 'att' ? st.att[key] : st.dfn[key];
      var pos = arr.indexOf(mid);
      if (pos >= 0) arr.splice(pos, 1);
      else {
        var next = applyExcl(arr, mid);
        if (side === 'att') st.att[key] = next; else st.dfn[key] = next;
      }
      render(); return;
    }
    if (btn.dataset.rmMod) {
      var rm = btn.dataset.rmMod.split(':'), rside = rm[0], rmid = rm[1];
      if (rside === 'att') {
        st.att.buffs = st.att.buffs.filter(function (x) { return x !== rmid; });
        st.att.debuffs = st.att.debuffs.filter(function (x) { return x !== rmid; });
      } else {
        if (rmid === 'HPUP') st.dfn.hpUp = false;
        st.dfn.mits = st.dfn.mits.filter(function (x) { return x !== rmid; });
        st.dfn.bars = st.dfn.bars.filter(function (x) { return x !== rmid; });
        st.dfn.vulns = st.dfn.vulns.filter(function (x) { return x !== rmid; });
      }
      render(); return;
    }
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && popMode) closePop();
  });

  window.addEventListener('hashchange', function () {
    var next = decodeHash(location.hash);
    if (next) {
      st = next;
      activeTab = 'n0';
      comboPage = 0;
      render();
    }
  });

  var restored = decodeHash(location.hash);
  if (restored) {
    st = restored;
  } else {
    try {
      var mj = JSON.parse(localStorage.getItem('fl-myjobs') || '[]');
      if (Array.isArray(mj) && mj.length && DATA.jobs[mj[0]] && mj[0] !== st.att.job) {
        st.att.job = mj[0];
        st.steps = [];
      }
    } catch (e) {}
  }
  render();
})();
</script>"""
