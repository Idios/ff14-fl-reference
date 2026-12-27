"""フロントライン与ダメージシミュレータの単体・台帳・セキュリティ検査。

期待値はすべて台帳（build.Data / sim.load_sim_spec）から計算し、ゲームの定数をここに書かない。
"""

from __future__ import annotations

import copy
import json
import re

import apply_review
import build
import i18n
import ledger
import pytest
import review_page

import sim


@pytest.fixture
def sim_spec_ja(data: build.Data) -> sim.SimSpec:
    i18n.set_lang("ja")
    return sim.load_sim_spec(data, "ja")


def test_review_tooling_fixes() -> None:
    """review_page の出力先と apply_review の最長一致ルール解決を確かめる。"""
    assert review_page.REPO == ledger.ROOT
    assert review_page.DEFAULT_OUT == ledger.ROOT / "reports" / "20261225_1" / "review" / "index.html"
    assert apply_review.resolve_rule("ATNK-PLD-A01-POT") == "sim_tank"
    assert apply_review.resolve_rule("SIM-HP-PLD") == "sim_system"
    assert apply_review.resolve_rule("COM-JOB-PLD-DMG") == "common"


def test_sim_ledgers_and_spec_completeness(data: build.Data, sim_spec_ja: sim.SimSpec) -> None:
    """12台帳が読み込め、21ジョブHP・防御・15ロールアクション・9計算規則・各ジョブ攻撃が揃う。"""
    ledgers, _, errors = ledger.load_all()
    assert errors == []
    assert len(ledgers) == 12
    assert len(sim_spec_ja.jobs) == 21
    assert sim_spec_ja.calc.variance_pct == 0.0
    assert data.has("SIM-CMN-GUARD-MIT")
    assert len(sim_spec_ja.calc.src_ids) >= 11
    calc_rows = [rid for rid in data.rows if rid.startswith("SIM-CALC-")]
    assert len(calc_rows) == 12
    for aid, act in sim_spec_ja.actions.items():
        assert act.acls in ("ws", "magic", "ability", "lb"), aid
        assert act.shape in ("single", "circle", "cone", "line", "cross"), aid
        if act.scope == "aoe" and aid not in ("PLD-A08", "SAM-A05"):
            assert act.radius > 0 and act.radius_src in data.rows, (aid, act.radius, act.radius_src)
    assert "DRG-LB01" not in sim_spec_ja.actions
    assert "DRG-LB02" in sim_spec_ja.actions
    assert "VPR-A11" not in sim_spec_ja.actions
    assert "VPR-A28" in sim_spec_ja.actions
    assert "MIT-VPR-A11" in sim_spec_ja.mods
    assert "BAR-VPR-A11" in sim_spec_ja.mods
    assert sim_spec_ja.actions["SAM-A05"].shape == "line"
    assert sim_spec_ja.actions["SAM-A05"].radius == 0
    role_prefixes = {
        rid.rsplit("-", 1)[0]
        for rid in data.rows
        if rid.startswith("SIM-ROLE-")
    }
    assert len({p.removesuffix("-POT") for p in role_prefixes}) >= 15
    for code, aids in sim_spec_ja.job_actions.items():
        cats = {sim_spec_ja.actions[a].category for a in aids}
        assert "normal" in cats, f"{code} に通常アクションがない"
        assert "role" in cats, f"{code} にロール攻撃アクションがない"
        assert len(aids) >= 3


def test_fl_mod_combine_add_vs_mul(sim_spec_ja: sim.SimSpec) -> None:
    """FL補正の加算と乗算で結果が台帳の値どおりに変わる。"""
    att_code = next(c for c, j in sim_spec_ja.jobs.items() if j.dmg_mod_pct < 0)
    def_code = next(c for c, j in sim_spec_ja.jobs.items() if j.taken_mod_pct < 0)
    aid = next(a for a in sim_spec_ja.job_actions[att_code] if sim_spec_ja.actions[a].variants[0].kind == "potency")
    pot = sim_spec_ja.actions[aid].variants[0].potency
    aj = sim_spec_ja.jobs[att_code]
    dj = sim_spec_ja.jobs[def_code]
    att = sim.AttackerState(job=att_code)
    dfn = sim.DefenderState(job=def_code)

    sp_add = copy.deepcopy(sim_spec_ja)
    sp_add.calc.fl_mod_combine = "加算"
    sp_add.calc.variance_pct = 0.0
    sp_mul = copy.deepcopy(sim_spec_ja)
    sp_mul.calc.fl_mod_combine = "乗算"
    sp_mul.calc.variance_pct = 0.0

    h_add = sim.calc_hit(sp_add, aid, "base", att, dfn)
    h_mul = sim.calc_hit(sp_mul, aid, "base", att, dfn)
    want_add = int(pot * sp_add.calc.potency_per_dmg * max(0.0, 1.0 + (aj.dmg_mod_pct + dj.taken_mod_pct) / 100.0))
    want_mul = int(pot * sp_mul.calc.potency_per_dmg * (1.0 + aj.dmg_mod_pct / 100.0) * (1.0 + dj.taken_mod_pct / 100.0))
    assert h_add.mid_dmg == want_add
    assert h_mul.mid_dmg == want_mul
    assert h_add.mid_dmg != h_mul.mid_dmg


def test_sheer_will_and_buffs_multiply(sim_spec_ja: sim.SimSpec) -> None:
    """不退転・戦意高揚・バフ・軽減・デバフが台帳の倍率で計算される。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 0.0
    sp.calc.fl_mod_combine = "加算"
    sp.calc.sheer_will_combine = "乗算"
    aid = next(a for a in sp.job_actions["DRG"] if sp.actions[a].variants[0].kind == "potency")
    pot = sp.actions[aid].variants[0].potency
    aj = sp.jobs["DRG"]
    dj = sp.jobs["PLD"]
    att = sim.AttackerState(
        job="DRG",
        battle_high=5,
        sheer_will=True,
        buffs=("ROLE-BLOODBATH",),
        att_debuffs=("ROLE-DULLWEAPON",),
    )
    dfn = sim.DefenderState(
        job="PLD",
        mits=("ROLE-RAMPART",),
        target_debuffs=("ROLE-RAMPAGE",),
    )
    h = sim.calc_hit(sp, aid, "base", att, dfn)
    fl = max(0.0, 1.0 + (aj.dmg_mod_pct + dj.taken_mod_pct) / 100.0)
    bh = 1.0 + sp.calc.bh_eff_pct[5] / 100.0
    sw = sp.calc.sheer_will_mult
    bf = (
        (1.0 + sp.mods["ROLE-BLOODBATH"].value / 100.0)
        * (1.0 - sp.mods["ROLE-DULLWEAPON"].value / 100.0)
        * (1.0 + sp.mods["ROLE-RAMPAGE"].value / 100.0)
        * (1.0 - sp.mods["ROLE-RAMPART"].value / 100.0)
    )
    assert h.mid_dmg == int(pot * sp.calc.potency_per_dmg * fl * bh * sw * bf)


def test_guard_ignore_break_and_halve(sim_spec_ja: sim.SimSpec) -> None:
    """防御無視・命中前解除・命中後解除・防御半減（両解釈）・非防御時被ダメ増を確かめる。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 0.0
    guarded = sim.DefenderState(job="WHM", guard="active")
    plain = sim.DefenderState(job="WHM", guard="none")

    # 防御半減（軽減率半減 vs 被ダメ倍率2倍）
    halved = sim.DefenderState(job="WHM", guard="halved")
    aid_drg = "DRG-A01"
    sp_m1 = copy.deepcopy(sp)
    sp_m1.calc.guard_half_mode = "軽減率半減"
    sp_m2 = copy.deepcopy(sp)
    sp_m2.calc.guard_half_mode = "被ダメ倍率2倍"
    h1 = sim.calc_hit(sp_m1, aid_drg, "base", sim.AttackerState(job="DRG"), halved)
    h2 = sim.calc_hit(sp_m2, aid_drg, "base", sim.AttackerState(job="DRG"), halved)
    assert h1.breakdown["guard"] == pytest.approx(1.0 - (sp.calc.guard_mit_pct / 2.0) / 100.0)
    assert h2.breakdown["guard"] == pytest.approx(min(1.0, (1.0 - sp.calc.guard_mit_pct / 100.0) * 2.0))
    assert h1.mid_dmg != h2.mid_dmg

    # 防御無視（スマイト / イーグルアイ）
    smite_id = "ROLE-SMITE"
    h_ign = sim.calc_hit(sp, smite_id, "min", sim.AttackerState(job="DRG"), guarded)
    h_nom = sim.calc_hit(sp, smite_id, "min", sim.AttackerState(job="DRG"), plain)
    assert h_ign.mid_dmg == h_nom.mid_dmg

    # 命中前解除（break_before）が存在すれば検証
    bb = next((a for a in sp.actions.values() if a.guard_effect == "break_before"), None)
    if bb is not None:
        att_bb = sim.AttackerState(job=bb.job if bb.job in sp.jobs else "MNK")
        res_bb = sim.calc_combo(sp, [sim.ComboStep(bb.id, bb.variants[0].key)], att_bb, guarded)
        assert res_bb.steps[0].guard_used == "none"
        assert "guard_break" in res_bb.steps[0].transitions

    # 命中後解除（フルスイング）: 1段目は防御適用、2段目は解除後
    res_fs = sim.calc_combo(
        sp,
        [sim.ComboStep("ROLE-FULLSWING", "base"), sim.ComboStep("PLD-A01", "base")],
        sim.AttackerState(job="PLD"),
        guarded,
    )
    assert res_fs.steps[0].guard_used == "active"
    assert "guard_break" in res_fs.steps[0].transitions
    assert res_fs.steps[1].guard_used == "none"

    # シールドスマイト: 防御中なら次ヒットが halved、非防御なら vuln_add
    res_ss_g = sim.calc_combo(
        sp,
        [sim.ComboStep("PLD-A04", "base"), sim.ComboStep("PLD-A01", "base")],
        sim.AttackerState(job="PLD"),
        guarded,
    )
    assert "guard_halve" in res_ss_g.steps[0].transitions
    assert res_ss_g.steps[1].guard_used == "halved"

    res_ss_n = sim.calc_combo(
        sp,
        [sim.ComboStep("PLD-A04", "base"), sim.ComboStep("PLD-A01", "base")],
        sim.AttackerState(job="PLD"),
        plain,
    )
    assert "vuln_add" in res_ss_n.steps[0].transitions
    assert res_ss_n.steps[1].breakdown["buffs"] > 1.0


def test_oneshot_buff_and_special_ko_actions(sim_spec_ja: sim.SimSpec) -> None:
    """鳳凰の舞の単発消費・斬鉄剣（崩し100%）・星遁天誅（50%以下即死）を確かめる。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 0.0

    # 鳳凰の舞: 1段目に適用され2段目では消費済み
    res_mnk = sim.calc_combo(
        sp,
        [sim.ComboStep("MNK-A01", "base"), sim.ComboStep("MNK-A01", "base")],
        sim.AttackerState(job="MNK", buffs=("BUFF-MNK-A09",)),
        sim.DefenderState(job="WHM"),
    )
    assert res_mnk.steps[0].breakdown["buffs"] == pytest.approx(1.0 + sp.mods["BUFF-MNK-A09"].value / 100.0)
    assert res_mnk.steps[1].breakdown["buffs"] == pytest.approx(1.0)

    # 斬鉄剣（崩し）: 最大HP 100% 固定ダメージ（バリアなし→撃破、バリアあり→生存）
    res_sam = sim.calc_combo(
        sp,
        [sim.ComboStep("SAM-LB01", "kuzushi")],
        sim.AttackerState(job="SAM"),
        sim.DefenderState(job="PLD"),
    )
    assert res_sam.steps[0].instant_ko is False
    assert res_sam.total_mid == sp.jobs["PLD"].max_hp
    assert res_sam.verdict == "guaranteed_ko"

    res_sam_bar = sim.calc_combo(
        sp,
        [sim.ComboStep("SAM-LB01", "kuzushi")],
        sim.AttackerState(job="SAM"),
        sim.DefenderState(job="PLD", snow_blessing=True),
    )
    assert res_sam_bar.steps[0].instant_ko is False
    assert res_sam_bar.total_mid == sp.jobs["PLD"].max_hp
    assert res_sam_bar.verdict == "survives"
    assert res_sam_bar.rem_mid > 0

    # 星遁天誅: 閾値以下ならバリアに関係なく即死、超えていれば通常威力
    nin_var = sp.actions["NIN-LB01"].variants[0]
    thr_hp = sp.jobs["WHM"].max_hp * (nin_var.exec_pct / 100.0)
    h_exec = sim.calc_hit(sp, "NIN-LB01", "base", sim.AttackerState(job="NIN"), sim.DefenderState(job="WHM"), rem_hp_for_exec=thr_hp)
    h_norm = sim.calc_hit(sp, "NIN-LB01", "base", sim.AttackerState(job="NIN"), sim.DefenderState(job="WHM"), rem_hp_for_exec=thr_hp + 1)
    assert h_exec.instant_ko is True
    assert h_norm.instant_ko is False

    res_nin_exec = sim.calc_combo(
        sp,
        [sim.ComboStep("NIN-LB01", "exec")],
        sim.AttackerState(job="NIN"),
        sim.DefenderState(job="WHM", snow_blessing=True),
    )
    assert res_nin_exec.steps[0].instant_ko is True
    assert res_nin_exec.verdict == "guaranteed_ko"
    assert res_nin_exec.rem_mid == 0

    res_rpr_exec = sim.calc_combo(
        sp,
        [sim.ComboStep("RPR-A17", "exec")],
        sim.AttackerState(job="RPR"),
        sim.DefenderState(job="WHM", snow_blessing=True),
    )
    assert res_rpr_exec.steps[0].instant_ko is True
    assert res_rpr_exec.verdict == "guaranteed_ko"
    assert res_rpr_exec.rem_mid == 0


def test_barriers_maxhpup_and_verdict_tiers(sim_spec_ja: sim.SimSpec) -> None:
    """バリア合算・最大HP上昇・4段階撃破判定を確かめる。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 5.0
    res_hp = sim.calc_combo(
        sp,
        [],
        sim.AttackerState(job="DRG"),
        sim.DefenderState(
            job="WAR",
            battle_high=3,
            snow_blessing=True,
            max_hp_up=True,
            barriers=("BAR-WAR-A08", "ROLE-STONESKIN2"),
        ),
    )
    want_max = int(sp.jobs["WAR"].max_hp * (1.0 + sp.mods["HPUP-WAR-LB01"].value / 100.0))
    want_bar = (
        int(want_max * (sp.calc.snow_barrier_pct or 0.0) / 100.0)
        + int(want_max * sp.mods["BAR-WAR-A08"].value / 100.0)
        + int(sp.mods["ROLE-STONESKIN2"].value * sp.calc.barrier_potency * (1.0 + sp.calc.bh_eff_pct[3] / 100.0))
    )
    assert res_hp.max_hp == want_max
    assert res_hp.barrier_hp == want_bar
    assert res_hp.effective_hp == want_max + want_bar
    assert res_hp.verdict == "survives"

    # 確殺 / 中央値撃破 / 上限のみ撃破 / 生存 の各境界
    base_hit = sim.calc_hit(sp, "DRG-LB02", "base", sim.AttackerState(job="DRG"), sim.DefenderState(job="WHM"))
    sp_t = copy.deepcopy(sp)
    sp_t.jobs["WHM"].max_hp = base_hit.min_dmg
    assert sim.calc_combo(sp_t, [sim.ComboStep("DRG-LB02", "base")], sim.AttackerState(job="DRG"), sim.DefenderState(job="WHM")).verdict == "guaranteed_ko"
    sp_t.jobs["WHM"].max_hp = base_hit.mid_dmg
    assert sim.calc_combo(sp_t, [sim.ComboStep("DRG-LB02", "base")], sim.AttackerState(job="DRG"), sim.DefenderState(job="WHM")).verdict == "median_ko"
    sp_t.jobs["WHM"].max_hp = base_hit.max_dmg
    assert sim.calc_combo(sp_t, [sim.ComboStep("DRG-LB02", "base")], sim.AttackerState(job="DRG"), sim.DefenderState(job="WHM")).verdict == "high_roll_ko"
    sp_t.jobs["WHM"].max_hp = base_hit.max_dmg + 1
    assert sim.calc_combo(sp_t, [sim.ComboStep("DRG-LB02", "base")], sim.AttackerState(job="DRG"), sim.DefenderState(job="WHM")).verdict == "survives"


def test_load_sim_spec_rejects_unapproved_row(data: build.Data) -> None:
    """変異テスト: 必須行の採否が × や空欄になると load_sim_spec が停止する。"""
    for bad in ("", "×"):
        d_mut = copy.deepcopy(data)
        d_mut.rows["SIM-HP-PLD"].verdict = bad
        with pytest.raises(build.BuildError):
            sim.load_sim_spec(d_mut, "ja")


def test_payload_has_no_retired_values(sim_spec_ja: sim.SimSpec) -> None:
    """SIM_DATA JSON ペイロードに data/retired.md の全体旧値が含まれない。"""
    payload_text = sim.build_payload_json(sim_spec_ja)
    parsed = json.loads(payload_text)
    assert len(parsed["jobs"]) == 21
    found = ledger.find_table(ledger.DATA / "retired.md", ["行ID", "旧値", "範囲", "使わない理由", "時期"])
    assert found is not None
    for _, old, scope, _, _ in found[0]:
        if scope == "全体":
            assert old not in payload_text, f"旧値 {old!r} が SIM_DATA に残っている"


def test_url_hash_roundtrip_and_invalid_fallback(sim_spec_ja: sim.SimSpec) -> None:
    """URL ハッシュの往復復元と不正・XSS 入力の無害化を確かめる。"""
    st = sim.SimUrlState(
        att=sim.AttackerState(job="NIN", battle_high=4, sheer_will=True, buffs=("ROLE-BLOODBATH",)),
        dfn=sim.DefenderState(job="PLD", battle_high=2, guard="halved", snow_blessing=True, max_hp_up=True, mits=("ROLE-RAMPART",), barriers=("ROLE-STONESKIN2",), target_debuffs=("ROLE-RAMPAGE",)),
        steps=[sim.ComboStep("NIN-LB01", "base"), sim.ComboStep("ROLE-SMITE", "max")],
    )
    h = sim.encode_hash(st)
    got = sim.decode_hash(h, sim_spec_ja)
    assert got == st

    bad = sim.decode_hash("#a=<script>.99.alert(1)&d=INVALID.abc.hack.<img&c=NOPE~<svg", sim_spec_ja)
    assert bad.att.job == sim.DEFAULT_ATT_JOB
    assert bad.dfn.job == sim.DEFAULT_DEF_JOB
    assert bad.dfn.guard == "none"
    assert bad.steps == []
    assert not re.search(r"[<>]", sim.encode_hash(bad))


def test_all_actions_and_mods_have_existing_icons_in_sources_tsv(sim_spec_ja: sim.SimSpec) -> None:
    """全アクション・全モディファイアに assets/img/pvp/ の実在 PNG と SOURCES.tsv 登録がある。"""
    sources_path = ledger.ROOT / "assets" / "img" / "SOURCES.tsv"
    registered = {
        ln.split("\t", 1)[0]
        for ln in sources_path.read_text(encoding="utf-8").splitlines()[1:]
        if ln.strip()
    }
    assert "pvp/CMN-GUARD.png" in registered
    assert (ledger.ROOT / "assets" / "img" / "pvp" / "CMN-GUARD.png").exists()
    for aid, act in sim_spec_ja.actions.items():
        assert act.icon.startswith("pvp/"), aid
        assert act.icon in registered, f"{aid}: {act.icon} not in SOURCES.tsv"
        assert (ledger.ROOT / "assets" / "img" / act.icon).exists(), f"{aid}: {act.icon} missing"
    for mid, mod in sim_spec_ja.mods.items():
        assert mod.icon.startswith("pvp/"), mid
        assert mod.icon in registered, f"{mid}: {mod.icon} not in SOURCES.tsv"
        assert (ledger.ROOT / "assets" / "img" / mod.icon).exists(), f"{mid}: {mod.icon} missing"


def test_role_action_restrictions_and_exclusions(sim_spec_ja: sim.SimSpec) -> None:
    """ロールアクションのジョブ制限（ブラッドバス=近接のみ等）と排他グループを4経路で検査する。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 0.0

    # decode_hash で非対象ロールバフ/軽減を除去
    h_bad = "#a=MCH.0.ROLE-BLOODBATH,ROLE-BRAVE-DMG&d=WHM.0.none.ROLE-RAMPART,ROLE-BRAVE-MIT,ROLE-STONESKIN2&c="
    st = sim.decode_hash(h_bad, sp)
    assert "ROLE-BLOODBATH" not in st.att.buffs
    assert "ROLE-BRAVE-DMG" in st.att.buffs
    assert "ROLE-RAMPART" not in st.dfn.mits
    assert "ROLE-BRAVE-MIT" in st.dfn.mits
    assert "ROLE-STONESKIN2" in st.dfn.barriers

    # calc_hit / _calc_defender_hp で非対象ロールバフ/軽減を無視
    h_mch_plain = sim.calc_hit(sp, "MCH-A01", "base", sim.AttackerState(job="MCH"), sim.DefenderState(job="WHM"))
    h_mch_bb = sim.calc_hit(sp, "MCH-A01", "base", sim.AttackerState(job="MCH", buffs=("ROLE-BLOODBATH",)), sim.DefenderState(job="WHM"))
    assert h_mch_bb.mid_dmg == h_mch_plain.mid_dmg
    h_whm_ramp = sim.calc_hit(sp, "MCH-A01", "base", sim.AttackerState(job="MCH"), sim.DefenderState(job="WHM", mits=("ROLE-RAMPART",)))
    assert h_whm_ramp.mid_dmg == h_mch_plain.mid_dmg

    # 排他グループ（崩し・アクアヴェール・鼓舞・刃の舞い【終】バリア）
    h_excl = "#a=SAM.0.BUFF-SAM-A06,BUFF-SAM-A07&d=WHM.0.none.BAR-WHM-A04,BAR-WHM-A04-CLEANSE&c="
    st_ex = sim.decode_hash(h_excl, sp)
    assert st_ex.att.buffs == ("BUFF-SAM-A07",)
    assert st_ex.dfn.barriers == ("BAR-WHM-A04-CLEANSE",)
    assert "BAR-SCH-A02-RECIT" in sp.mods
    assert "BAR-DNC-A13-CLOSE" in sp.mods


def test_prior_attack_and_multihit_mechanics(data: build.Data, sim_spec_ja: sim.SimSpec) -> None:
    """全21ジョブの主要多段・事前攻撃回数・追撃・消費仕様を検証する。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 0.0

    # MCH ワイルドファイア（前方・後方・2ヒットスキル・タレット0ヒット・最大4ヒット）
    att_mch = sim.AttackerState(job="MCH")
    dfn_whm = sim.DefenderState(job="WHM")
    wf_pot = sp.actions["MCH-A05"].variants[0].potency
    r_fwd = sim.calc_combo(sp, [sim.ComboStep("MCH-A05", "auto"), sim.ComboStep("MCH-A11", "ana"), sim.ComboStep("MCH-LB01", "base")], att_mch, dfn_whm)
    r_bwd = sim.calc_combo(sp, [sim.ComboStep("MCH-A11", "ana"), sim.ComboStep("MCH-LB01", "base"), sim.ComboStep("MCH-A05", "auto")], att_mch, dfn_whm)
    assert r_fwd.steps[0].hit_count == 2
    assert r_bwd.steps[2].hit_count == 2
    assert r_fwd.steps[0].breakdown["base"] == pytest.approx(wf_pot * 2)
    r_cap = sim.calc_combo(sp, [sim.ComboStep("MCH-A02", "single"), sim.ComboStep("MCH-A04", "main"), sim.ComboStep("MCH-A06", "base"), sim.ComboStep("MCH-A05", "auto")], att_mch, dfn_whm)
    assert r_cap.steps[3].hit_count == sp.mch_wf_max_hits
    assert r_cap.steps[3].breakdown["base"] == pytest.approx(wf_pot * sp.mch_wf_max_hits)
    r_turret = sim.calc_combo(sp, [sim.ComboStep("MCH-A06", "base"), sim.ComboStep("MCH-A09", "ana_dot"), sim.ComboStep("MCH-A05", "auto")], att_mch, dfn_whm)
    assert r_turret.steps[2].hit_count == 0
    assert r_turret.steps[2].mid_dmg == 0

    # MCH ワイルドファイア: 付与時点の攻撃側バフをスナップショット（途中付与・途中消費の双方）
    sp_wf = copy.deepcopy(sp)
    sp_wf.actions["MCH-A01"].on_hit_att_buff = "ROLE-BRAVE-DMG"
    brave_mult = 1.0 + sp_wf.mods["ROLE-BRAVE-DMG"].value / 100.0
    r_wf_before = sim.calc_combo(sp_wf, [sim.ComboStep("MCH-A05", "auto"), sim.ComboStep("MCH-A01", "base"), sim.ComboStep("MCH-A08", "base")], att_mch, dfn_whm)
    assert r_wf_before.steps[0].breakdown["buffs"] == pytest.approx(1.0)
    r_wf_after = sim.calc_combo(sp_wf, [sim.ComboStep("MCH-A01", "base"), sim.ComboStep("MCH-A05", "auto"), sim.ComboStep("MCH-A08", "base")], att_mch, dfn_whm)
    assert r_wf_after.steps[1].breakdown["buffs"] == pytest.approx(brave_mult)
    r_wf_bwd_snap = sim.calc_combo(sp_wf, [sim.ComboStep("MCH-A01", "base"), sim.ComboStep("MCH-A08", "base"), sim.ComboStep("MCH-A05", "auto")], att_mch, dfn_whm)
    assert r_wf_bwd_snap.steps[2].breakdown["buffs"] == pytest.approx(1.0)

    # GNB 連続剣（段階被ダメ上昇 0/5/10/15/20%）→ フィニッシュトリガー（+25%）
    r_gnb = sim.calc_combo(sp, [sim.ComboStep("GNB-LB01", "h5"), sim.ComboStep("GNB-LB02", "base")], sim.AttackerState(job="GNB"), dfn_whm)
    assert r_gnb.steps[0].hit_count == 5
    assert "vuln_add" in r_gnb.steps[0].transitions
    assert r_gnb.steps[1].breakdown["buffs"] == pytest.approx(1.0 + sp.gnb_vuln_step * sp.gnb_vuln_max / 100.0)

    # RPR デスワラント / フェイトシール（基礎威力 + 蓄積割合）
    r_rpr = sim.calc_combo(sp, [sim.ComboStep("RPR-A07", "base"), sim.ComboStep("RPR-A16", "base"), sim.ComboStep("RPR-A14", "base")], sim.AttackerState(job="RPR"), dfn_whm)
    assert r_rpr.steps[0].mid_dmg == 0
    base_fs = sim.calc_hit(sp, "RPR-A14", "base", sim.AttackerState(job="RPR"), dfn_whm).mid_dmg
    fs_ratio = sp.actions["RPR-A14"].variants[0].compile_pct / 100.0
    assert r_rpr.steps[2].mid_dmg == base_fs + int(r_rpr.steps[1].mid_dmg * fs_ratio)
    r_rpr_auto = sim.calc_combo(sp, [sim.ComboStep("RPR-A07", "base"), sim.ComboStep("RPR-A16", "base")], sim.AttackerState(job="RPR"), dfn_whm)
    assert "dw_auto" in r_rpr_auto.steps[0].transitions
    assert r_rpr_auto.steps[0].mid_dmg > 0

    # DNC 刃の舞い（3ヒット → 喝采3）→ 刃の舞い【終】自動
    r_dnc = sim.calc_combo(sp, [sim.ComboStep("DNC-A04", "h3"), sim.ComboStep("DNC-A13", "auto")], sim.AttackerState(job="DNC"), dfn_whm)
    r_dnc_exp = sim.calc_combo(sp, [sim.ComboStep("DNC-A04", "h3"), sim.ComboStep("DNC-A13", "s3")], sim.AttackerState(job="DNC"), dfn_whm)
    assert r_dnc.steps[1].mid_dmg == r_dnc_exp.steps[1].mid_dmg

    # NIN 分身の術（5スタック）: 1アクションにつき追撃1回のみ・1スタック消費（是生滅法4ヒットでも1スタック）
    r_nin = sim.calc_combo(
        sp,
        [
            sim.ComboStep("NIN-A09", "base"),
            sim.ComboStep("NIN-A03", "base"),
            sim.ComboStep("NIN-A03", "base"),
            sim.ComboStep("NIN-A03", "base"),
            sim.ComboStep("NIN-A03", "base"),
            sim.ComboStep("NIN-A03", "base"),
        ],
        sim.AttackerState(job="NIN", buffs=("EXTRA-NIN-A07",)),
        dfn_whm,
    )
    for k in range(5):
        assert "extra_hit" in r_nin.steps[k].transitions
    assert "extra_hit" not in r_nin.steps[5].transitions
    # 是生滅法への追撃は半減1回のみ
    h_nin9_plain = sim.calc_hit(sp, "NIN-A09", "base", sim.AttackerState(job="NIN"), dfn_whm)
    ex_b = sp.mods["EXTRA-NIN-A07"]
    fl_nin = max(0.0, 1.0 + (sp.jobs["NIN"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    assert r_nin.steps[0].mid_dmg - h_nin9_plain.mid_dmg == int(ex_b.extra_pot * ex_b.extra_half_mult * sp.calc.potency_per_dmg * fl_nin)
    assert r_nin.steps[1].mid_dmg > r_nin.steps[5].mid_dmg

    # DRG ナーストレンドが紅の竜血を解除する
    r_drg = sim.calc_combo(
        sp,
        [sim.ComboStep("DRG-A06", "base"), sim.ComboStep("DRG-A12", "max"), sim.ComboStep("DRG-A01", "base")],
        sim.AttackerState(job="DRG"),
        dfn_whm,
    )
    assert "buff_rm" in r_drg.steps[1].transitions
    assert r_drg.steps[1].breakdown["buffs"] == pytest.approx(1.0 + sp.mods["BUFF-DRG-A06"].value / 100.0)
    assert r_drg.steps[2].breakdown["buffs"] == pytest.approx(1.0)

    # RDM デプラスマンは物理では消費されず次の魔法で消費。サザンクロス十字は2ヒット
    r_rdm = sim.calc_combo(
        sp,
        [sim.ComboStep("RDM-A05", "base"), sim.ComboStep("RDM-A01", "base"), sim.ComboStep("RDM-A01", "base")],
        sim.AttackerState(job="RDM", buffs=("BUFF-RDM-A06",)),
        dfn_whm,
    )
    assert r_rdm.steps[0].breakdown["buffs"] == pytest.approx(1.0)
    mono = 1.0 + sp.mods["BUFF-RDM-A05"].value / 100.0
    disp = 1.0 + sp.mods["BUFF-RDM-A06"].value / 100.0
    assert r_rdm.steps[1].breakdown["buffs"] == pytest.approx(mono * disp)
    assert r_rdm.steps[2].breakdown["buffs"] == pytest.approx(mono)
    h_sc = sim.calc_hit(sp, "RDM-LB01", "cross", sim.AttackerState(job="RDM"), dfn_whm)
    assert h_sc.hit_count == 2

    # SAM 地天は反撃専用で攻撃一覧から除外。BUFF-SAM-A06 付与時 → 斬鉄剣 auto で崩し100%自動発動（バリアなし→撃破、バリアあり→生存）
    assert "SAM-A06" not in sp.actions
    assert "BLM-A18" not in sp.actions
    assert "alt" not in [v.key for v in sp.actions["GNB-A06"].variants]
    r_sam = sim.calc_combo(sp, [sim.ComboStep("SAM-LB01", "auto")], sim.AttackerState(job="SAM", buffs=("BUFF-SAM-A06",)), sim.DefenderState(job="PLD"))
    assert r_sam.steps[0].instant_ko is False
    assert r_sam.steps[0].mid_dmg == sp.jobs["PLD"].max_hp
    assert r_sam.verdict == "guaranteed_ko"
    r_sam_b = sim.calc_combo(sp, [sim.ComboStep("SAM-LB01", "auto")], sim.AttackerState(job="SAM", buffs=("BUFF-SAM-A06",)), sim.DefenderState(job="PLD", snow_blessing=True))
    assert r_sam_b.steps[0].instant_ko is False
    assert r_sam_b.steps[0].mid_dmg == sp.jobs["PLD"].max_hp
    assert r_sam_b.verdict == "survives"

    # SCH 連環計が行動一覧にあり防御半減を発生させる
    assert "SCH-A05" in sp.job_actions["SCH"]
    r_sch = sim.calc_combo(sp, [sim.ComboStep("SCH-A05", "base"), sim.ComboStep("SCH-A01", "base")], sim.AttackerState(job="SCH"), sim.DefenderState(job="WHM", guard="active"))
    assert "guard_halve" in r_sch.steps[0].transitions
    assert r_sch.steps[1].guard_used == "halved"

    # PLD ホーリーシェルトロン爆破バリアント（満了/半分）+ 忠義の剣付与 + 戦意高揚二重反映（EX-FLKINGM-75）
    r_pld = sim.calc_combo(sp, [sim.ComboStep("PLD-A08", "full"), sim.ComboStep("PLD-A01", "base")], sim.AttackerState(job="PLD"), dfn_whm)
    burst_mult = data.num("ATNK-PLD-A08-BURST-PCT", "%") / 100.0
    assert r_pld.steps[0].breakdown["base"] == pytest.approx(sp.mods["BAR-PLD-A08"].value * burst_mult)
    assert "buff_add" in r_pld.steps[0].transitions
    assert r_pld.steps[1].breakdown["buffs"] == pytest.approx(1.0 + sp.mods["BUFF-PLD-A08"].value / 100.0)
    r_pld_bh5 = sim.calc_combo(sp, [sim.ComboStep("PLD-A08", "full")], sim.AttackerState(job="PLD", battle_high=5), dfn_whm)
    bh5_mult = 1.0 + sp.calc.bh_eff_pct[5] / 100.0
    fl_pld = max(0.0, 1.0 + (sp.jobs["PLD"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    assert r_pld_bh5.steps[0].mid_dmg == int(sp.mods["BAR-PLD-A08"].value * burst_mult * bh5_mult * fl_pld * bh5_mult)

    # BLM リース・オブ・ファイアは防御無視追撃を1回発生させる
    h_blm = sim.calc_hit(sp, "BLM-A01", "base", sim.AttackerState(job="BLM", buffs=("EXTRA-BLM-A17",)), sim.DefenderState(job="WHM", guard="active"))
    assert "extra_hit" in h_blm.transitions
    h_wf_only = sim.calc_hit(sp, "BLM-A01", "base", sim.AttackerState(job="BLM"), sim.DefenderState(job="WHM", guard="active"))
    fl_blm = max(0.0, 1.0 + (sp.jobs["BLM"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    want_extra = int(sp.mods["EXTRA-BLM-A17"].extra_pot * sp.calc.potency_per_dmg * fl_blm)
    assert h_blm.mid_dmg - h_wf_only.mid_dmg == want_extra


def test_single_and_aoe_variants(data: build.Data, sim_spec_ja: sim.SimSpec) -> None:
    """全アクションの単体/範囲ソースと、範囲種別（形状・距離）ごとの集計を確かめる。"""
    sp = copy.deepcopy(sim_spec_ja)
    for aid, act in sp.actions.items():
        assert act.scope in ("single", "aoe"), aid
        assert act.scope_src in data.rows, (aid, act.scope_src)

    # 竜騎士デフォルトコンボ（DRG-LB02:close 既定）: 内円5m・外円10mの双方を表示し、単体 ≧ 範囲
    assert sp.actions["DRG-LB02"].variants[0].key == "close"
    st_drg = sim.default_state(sp)
    r_drg = sim.calc_combo(sp, st_drg.steps, st_drg.att, st_drg.dfn)
    fl_drg = max(0.0, 1.0 + (sp.jobs["DRG"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    buff_drg = 1.0 + sp.mods["BUFF-DRG-A06"].value / 100.0
    p_geir = int(sp.actions["DRG-A06"].variants[0].potency * fl_drg)
    p_wyrm_hi = int(next(v.potency for v in sp.actions["DRG-A13"].variants if v.key == "max") * fl_drg * buff_drg)
    p_sky_lo = int(next(v.potency for v in sp.actions["DRG-LB02"].variants if v.key == "base") * fl_drg * buff_drg)
    p_sky_hi = int(next(v.potency for v in sp.actions["DRG-LB02"].variants if v.key == "close") * fl_drg * buff_drg)
    assert [av.shape for av in r_drg.aoe_variants] == ["circle", "circle", "line", "line"]
    assert [av.label for av in r_drg.aoe_variants] == [
        f"円形{sp.actions['DRG-LB02'].inner_radius}m",
        f"円形{sp.actions['DRG-LB02'].radius}m",
        f"直線{sp.actions['DRG-A06'].radius}m",
        f"直線{sp.actions['DRG-A13'].radius}m",
    ]
    assert [av.total_mid for av in r_drg.aoe_variants] == [p_sky_hi, p_sky_lo, p_geir, p_wyrm_hi]
    assert r_drg.total_mid == p_geir + p_wyrm_hi + p_sky_hi

    # DRG-LB02:base 選択時は外周のみ3種別（円形10m / 直線15m / 直線20m）
    base_steps = [sim.ComboStep("DRG-A06", "base"), sim.ComboStep("DRG-A13", "max"), sim.ComboStep("DRG-LB02", "base")]
    r_drg_base = sim.calc_combo(sp, base_steps, st_drg.att, st_drg.dfn)
    assert len(r_drg_base.aoe_variants) == 3
    assert [av.shape for av in r_drg_base.aoe_variants] == ["circle", "line", "line"]
    assert [av.label for av in r_drg_base.aoe_variants] == [
        f"円形{sp.actions['DRG-LB02'].radius}m",
        f"直線{sp.actions['DRG-A06'].radius}m",
        f"直線{sp.actions['DRG-A13'].radius}m",
    ]
    assert [av.total_mid for av in r_drg_base.aoe_variants] == [p_sky_lo, p_geir, p_wyrm_hi]
    assert r_drg_base.total_mid == p_geir + p_wyrm_hi + p_sky_lo

    # DNC 刃の舞い【終】: auto は外周のみ、auto_c は内円6m＋外円15m
    r_dnc_out = sim.calc_combo(sp, [sim.ComboStep("DNC-A13", "auto")], sim.AttackerState(job="DNC"), sim.DefenderState(job="WHM"))
    r_dnc_in = sim.calc_combo(sp, [sim.ComboStep("DNC-A13", "auto_c")], sim.AttackerState(job="DNC"), sim.DefenderState(job="WHM"))
    assert [av.label for av in r_dnc_out.aoe_variants] == [f"円形{sp.actions['DNC-A13'].radius}m"]
    assert [av.label for av in r_dnc_in.aoe_variants] == [f"円形{sp.actions['DNC-A13'].inner_radius}m", f"円形{sp.actions['DNC-A13'].radius}m"]

    # RDM サザンクロス: base は十字15mのみ、cross は十字15m＋十字交差
    r_rdm_out = sim.calc_combo(sp, [sim.ComboStep("RDM-LB01", "base")], sim.AttackerState(job="RDM"), sim.DefenderState(job="WHM"))
    r_rdm_in = sim.calc_combo(sp, [sim.ComboStep("RDM-LB01", "cross")], sim.AttackerState(job="RDM"), sim.DefenderState(job="WHM"))
    assert [av.label for av in r_rdm_out.aoe_variants] == [f"十字{sp.actions['RDM-LB01'].radius}m"]
    assert [av.label for av in r_rdm_in.aoe_variants] == [f"十字{sp.actions['RDM-LB01'].radius}m", "十字交差"]

    # SGE プシュケー: falloff は外円5mのみ、base は内円3m＋外円5m
    r_sge_out = sim.calc_combo(sp, [sim.ComboStep("SGE-A09", "falloff")], sim.AttackerState(job="SGE"), sim.DefenderState(job="WHM"))
    assert [av.label for av in r_sge_out.aoe_variants] == [f"円形{sp.actions['SGE-A09'].radius}m"]

    # 全ジョブ・全アクション・全バリアントで単体 ≧ 範囲を網羅確認
    for code, aids in sp.job_actions.items():
        att_all = sim.AttackerState(job=code, battle_high=5, sheer_will=True)
        dfn_all = sim.DefenderState(job="WHM")
        for aid in aids:
            for v in sp.actions[aid].variants:
                res_one = sim.calc_combo(sp, [sim.ComboStep(aid, v.key)], att_all, dfn_all)
                for av in res_one.aoe_variants:
                    assert av.total_mid <= res_one.total_mid, (code, aid, v.key, res_one.total_mid, av)

    # 単体 + 範囲の混合（DRG-A05 桜華繚乱は単体、DRG-A06 ゲイルスコグルは直線15m）
    r_mix = sim.calc_combo(sp, [sim.ComboStep("DRG-A05", "base"), sim.ComboStep("DRG-A06", "base")], sim.AttackerState(job="DRG"), sim.DefenderState(job="WHM"))
    assert r_mix.total_mid > r_mix.aoe_variants[0].total_mid
    assert r_mix.aoe_variants[0].shape == "line"
    assert r_mix.aoe_variants[0].total_mid == p_geir

    # BLM ハイファイラ（2体目減衰）と単体ファイジャ + リース・オブ・ファイア（円形5m）、コメット併用（円形5m / 円形10m）
    r_blm = sim.calc_combo(sp, [sim.ComboStep("BLM-A01", "base"), sim.ComboStep("BLM-A11", "base")], sim.AttackerState(job="BLM"), sim.DefenderState(job="WHM"))
    assert len(r_blm.aoe_variants) == 1
    assert r_blm.aoe_variants[0].shape == "circle"
    fl_blm = max(0.0, 1.0 + (sp.jobs["BLM"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    hi_fo = next(v.potency for v in sp.actions["BLM-A11"].variants if v.key == "falloff")
    assert r_blm.aoe_variants[0].total_mid == int(hi_fo * fl_blm)
    r_blm_w = sim.calc_combo(sp, [sim.ComboStep("BLM-A01", "base")], sim.AttackerState(job="BLM", buffs=("EXTRA-BLM-A17",)), sim.DefenderState(job="WHM"))
    assert r_blm_w.aoe_variants[0].total_mid == int(sp.mods["EXTRA-BLM-A17"].extra_pot * fl_blm)
    r_blm_c = sim.calc_combo(sp, [sim.ComboStep("ROLE-COMET", "base")], sim.AttackerState(job="BLM", buffs=("EXTRA-BLM-A17",)), sim.DefenderState(job="WHM"))
    assert [av.label for av in r_blm_c.aoe_variants] == [
        f"円形{sp.mods['EXTRA-BLM-A17'].extra_radius}m",
        f"円形{sp.actions['ROLE-COMET'].radius}m",
    ]

    # SGE フレグマIII（円形5m）+ プシュケー（円形3m/5m）: 内円3mにフレグマIIIが合算される
    r_sge = sim.calc_combo(sp, [sim.ComboStep("SGE-A02", "base"), sim.ComboStep("SGE-A09", "base")], sim.AttackerState(job="SGE"), sim.DefenderState(job="WHM"))
    assert len(r_sge.aoe_variants) == 2
    assert r_sge.aoe_variants[0].label == f"円形{sp.actions['SGE-A09'].inner_radius}m"
    assert r_sge.aoe_variants[1].label == f"円形{sp.actions['SGE-A09'].radius}m"
    fl_sge = max(0.0, 1.0 + (sp.jobs["SGE"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    p_phl = int(sp.actions["SGE-A02"].variants[0].potency * fl_sge)
    p_psy_in = int(next(v.potency for v in sp.actions["SGE-A09"].variants if v.key == "base") * fl_sge)
    p_psy_out = int(next(v.potency for v in sp.actions["SGE-A09"].variants if v.key == "falloff") * fl_sge)
    assert r_sge.aoe_variants[0].total_mid == p_phl + p_psy_in
    assert r_sge.aoe_variants[1].total_mid == p_phl + p_psy_out

    # MCH スキャッターガン（扇形、単体は2ヒット・範囲は1ヒット）
    r_mch = sim.calc_combo(sp, [sim.ComboStep("MCH-A02", "single")], sim.AttackerState(job="MCH"), sim.DefenderState(job="WHM"))
    assert r_mch.aoe_variants[0].shape == "cone"
    assert r_mch.total_mid == r_mch.aoe_variants[0].total_mid * 2

    # SCH 蠱毒法（単体）→ 展開戦術（円形15m拡散）
    r_sch_no = sim.calc_combo(sp, [sim.ComboStep("SCH-A03", "base")], sim.AttackerState(job="SCH"), sim.DefenderState(job="WHM"))
    r_sch_sp = sim.calc_combo(sp, [sim.ComboStep("SCH-A03", "base"), sim.ComboStep("SCH-A04", "base")], sim.AttackerState(job="SCH"), sim.DefenderState(job="WHM"))
    assert r_sch_no.aoe_variants[0].total_mid == 0
    assert r_sch_sp.aoe_variants[0].label == f"円形{sp.actions['SCH-A04'].radius}m"
    assert r_sch_sp.aoe_variants[0].total_mid == r_sch_sp.total_mid > 0


def test_community_rotation_verifications(sim_spec_ja: sim.SimSpec) -> None:
    """コミュニティ記事検証で判明した分類判定（WS/魔法）・端数処理・単体デバフ隔離を確かめる。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 0.0
    dfn_whm = sim.DefenderState(job="WHM")

    # MNK（EX-FLKINGM-75）: 紅蓮の神髄(+50%)と急所経穴はアビリティ/LBをスキップしWSで発動・消費
    r_mnk = sim.calc_combo(
        sp,
        [
            sim.ComboStep("MNK-A08", "proc"),
            sim.ComboStep("MNK-A09", "base"),
            sim.ComboStep("MNK-A13", "base"),
            sim.ComboStep("MNK-LB01", "base"),
            sim.ComboStep("ROLE-SMITE", "min"),
            sim.ComboStep("MNK-A12", "base"),
            sim.ComboStep("MNK-A12", "base"),
        ],
        sim.AttackerState(job="MNK"),
        dfn_whm,
    )
    mnk_buff = 1.0 + sp.mods["BUFF-MNK-A09"].value / 100.0
    assert r_mnk.steps[2].breakdown["buffs"] == pytest.approx(1.0)
    assert r_mnk.steps[3].breakdown["buffs"] == pytest.approx(1.0)
    assert r_mnk.steps[4].breakdown["buffs"] == pytest.approx(1.0)
    assert "extra_hit" not in r_mnk.steps[1].transitions
    assert "extra_hit" not in r_mnk.steps[2].transitions
    assert "extra_hit" not in r_mnk.steps[3].transitions
    assert "extra_hit" not in r_mnk.steps[4].transitions
    assert r_mnk.steps[5].breakdown["buffs"] == pytest.approx(mnk_buff)
    assert "extra_hit" in r_mnk.steps[5].transitions
    assert r_mnk.steps[6].breakdown["buffs"] == pytest.approx(1.0)
    assert "extra_hit" not in r_mnk.steps[6].transitions

    # NIN（EX-FLKINGM-75）: 分身の術はアビリティ/LBをスキップしWS（終撃等）で発動・消費
    r_nin = sim.calc_combo(
        sp,
        [
            sim.ComboStep("NIN-A05", "base"),
            sim.ComboStep("ROLE-SMITE", "min"),
            sim.ComboStep("NIN-LB01", "base"),
            sim.ComboStep("NIN-A10", "base"),
        ],
        sim.AttackerState(job="NIN", buffs=("EXTRA-NIN-A07",)),
        dfn_whm,
    )
    assert "extra_hit" not in r_nin.steps[0].transitions
    assert "extra_hit" not in r_nin.steps[1].transitions
    assert "extra_hit" not in r_nin.steps[2].transitions
    assert "extra_hit" in r_nin.steps[3].transitions

    # RDM（EX-NOTE-NIRVANNAA-BRD75 / EX-FLKINGM-75）: デプラスマンはWS/アビリティ/LBをスキップし魔法で消費
    r_rdm = sim.calc_combo(
        sp,
        [
            sim.ComboStep("RDM-A05", "base"),
            sim.ComboStep("RDM-A09", "base"),
            sim.ComboStep("RDM-A13", "base"),
            sim.ComboStep("ROLE-PHANTOMDART", "base"),
            sim.ComboStep("RDM-LB01", "base"),
            sim.ComboStep("RDM-A12", "base"),
            sim.ComboStep("RDM-A03", "base"),
        ],
        sim.AttackerState(job="RDM", buffs=("BUFF-RDM-A06",)),
        dfn_whm,
    )
    mono = 1.0 + sp.mods["BUFF-RDM-A05"].value / 100.0
    disp = 1.0 + sp.mods["BUFF-RDM-A06"].value / 100.0
    pd_vuln = 1.0 + sp.mods["ROLE-PHANTOMDART"].value / 100.0
    for idx in (0, 1, 2, 3):
        assert r_rdm.steps[idx].breakdown["buffs"] == pytest.approx(1.0 if idx == 0 else mono)
    assert r_rdm.steps[4].breakdown["buffs"] == pytest.approx(mono * pd_vuln)
    assert r_rdm.steps[5].breakdown["buffs"] == pytest.approx(mono * disp * pd_vuln)
    assert r_rdm.steps[6].breakdown["buffs"] == pytest.approx(mono * pd_vuln)

    # BLM: リース・オブ・ファイアはファントムダート（アビリティ）で発動せず、魔法（コメット等）で発動
    h_dart = sim.calc_hit(sp, "ROLE-PHANTOMDART", "base", sim.AttackerState(job="BLM", buffs=("EXTRA-BLM-A17",)), dfn_whm)
    h_comet = sim.calc_hit(sp, "ROLE-COMET", "base", sim.AttackerState(job="BLM", buffs=("EXTRA-BLM-A17",)), dfn_whm)
    assert "extra_hit" not in h_dart.transitions
    assert "extra_hit" in h_comet.transitions

    # BRD（EX-NOTE-NIRVANNAA-BRD75）: 浮動小数乗算の最後でヒット単位 floor（4ヒットは1ヒット分をfloor後に×4）
    att_brd = sim.AttackerState(job="BRD", buffs=("BUFF-BRD-A02", "ROLE-BRAVE-DMG"))
    h_c4 = sim.calc_hit(sp, "BRD-A03", "c4", att_brd, dfn_whm)
    c4_var = next(v for v in sp.actions["BRD-A03"].variants if v.key == "c4")
    fl_brd = max(0.0, 1.0 + (sp.jobs["BRD"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    brd_mult = (1.0 + sp.mods["BUFF-BRD-A02"].value / 100.0) * (1.0 + sp.mods["ROLE-BRAVE-DMG"].value / 100.0)
    want_per_hit = int(c4_var.hits[0] * sp.calc.potency_per_dmg * fl_brd * brd_mult)
    assert h_c4.mid_dmg == want_per_hit * len(c4_var.hits)
    assert h_c4.mid_dmg < int(sum(c4_var.hits) * sp.calc.potency_per_dmg * fl_brd * brd_mult)

    # 単体限定 on_hit デバフの隔離: コル・ア・コル→レゾリューションで周囲範囲にモノマキーが漏れない
    r_rdm_iso = sim.calc_combo(sp, [sim.ComboStep("RDM-A05", "base"), sim.ComboStep("RDM-A03", "base")], sim.AttackerState(job="RDM"), dfn_whm)
    h_res_plain = sim.calc_hit(sp, "RDM-A03", "base", sim.AttackerState(job="RDM"), dfn_whm)
    assert r_rdm_iso.steps[1].breakdown["buffs"] == pytest.approx(mono)
    assert r_rdm_iso.aoe_variants[0].total_mid == h_res_plain.mid_dmg

    # 範囲付与 on_hit デバフ（VPR-LB01 惨毒）は単体・範囲の双方に適用される
    r_vpr = sim.calc_combo(sp, [sim.ComboStep("VPR-LB01", "base"), sim.ComboStep("VPR-A13", "base")], sim.AttackerState(job="VPR"), dfn_whm)
    h_vpr_plain = sim.calc_hit(sp, "VPR-A13", "base", sim.AttackerState(job="VPR"), dfn_whm)
    assert r_vpr.aoe_variants[0].total_mid == r_vpr.total_mid
    assert r_vpr.steps[1].mid_dmg > h_vpr_plain.mid_dmg


def test_variable_damage_variants_and_scaling(data: build.Data, sim_spec_ja: sim.SimSpec) -> None:
    """全15種の条件可変スキル（距離・残HP・スタック・バリア・蓄積）と MCH アナライズラベルを検証。"""
    sp = sim_spec_ja
    dfn_whm = sim.DefenderState(job="WHM")

    # 1. DRG-A13 天竜点睛（距離4段階: 0m / 5m / 10m / 15m+）
    drg13 = sp.actions["DRG-A13"]
    assert [v.key for v in drg13.variants] == ["min", "d5", "d10", "max"]
    assert [v.label for v in drg13.variants] == ["0m", "5m", "10m", "15m+"]
    assert drg13.var_hint
    h0 = sim.calc_hit(sp, "DRG-A13", "min", sim.AttackerState(job="DRG"), dfn_whm)
    h5 = sim.calc_hit(sp, "DRG-A13", "d5", sim.AttackerState(job="DRG"), dfn_whm)
    h10 = sim.calc_hit(sp, "DRG-A13", "d10", sim.AttackerState(job="DRG"), dfn_whm)
    h15 = sim.calc_hit(sp, "DRG-A13", "max", sim.AttackerState(job="DRG"), dfn_whm)
    assert h0.mid_dmg < h5.mid_dmg < h10.mid_dmg < h15.mid_dmg

    # 2. 対象残りHP比例4種（自動・HP100%〜閾値以下）
    for aid, job, want_keys in (
        ("DRG-A12", "DRG", ["auto", "min", "hp75", "max"]),
        ("GNB-A09", "GNB", ["auto", "min", "hp75", "max"]),
        ("RPR-A04", "RPR", ["auto", "min", "hp75", "max"]),
        ("ROLE-SMITE", "MNK", ["auto", "min", "hp75", "hp50", "max"]),
    ):
        act = sp.actions[aid]
        assert [v.key for v in act.variants] == want_keys, aid
        assert act.variants[0].scale_mode == "target_hp_low", aid
        # HP100% では min と同値、HP50%/25% 以下では max と同値、中間では単調増加
        hi_full = sim.calc_hit(sp, aid, "auto", sim.AttackerState(job=job), dfn_whm, rem_hp_for_exec=55500, target_max_hp=55500)
        hi_min = sim.calc_hit(sp, aid, "min", sim.AttackerState(job=job), dfn_whm)
        hi_max = sim.calc_hit(sp, aid, "max", sim.AttackerState(job=job), dfn_whm)
        hi_75 = sim.calc_hit(sp, aid, "auto", sim.AttackerState(job=job), dfn_whm, rem_hp_for_exec=55500 * 0.75, target_max_hp=55500)
        hi_low = sim.calc_hit(sp, aid, "auto", sim.AttackerState(job=job), dfn_whm, rem_hp_for_exec=55500 * 0.2, target_max_hp=55500)
        assert hi_full.mid_dmg == hi_min.mid_dmg, aid
        assert hi_min.mid_dmg < hi_75.mid_dmg < hi_max.mid_dmg, aid
        assert hi_low.mid_dmg == hi_max.mid_dmg, aid

    # コンボ内で前段ダメージ後に DRG-A12:auto が自動上昇すること
    r_auto_hi = sim.calc_combo(sp, [sim.ComboStep("DRG-LB02", "close"), sim.ComboStep("DRG-A12", "auto")], sim.AttackerState(job="DRG"), dfn_whm)
    r_auto_lo = sim.calc_combo(sp, [sim.ComboStep("DRG-A12", "auto")], sim.AttackerState(job="DRG"), dfn_whm)
    assert r_auto_hi.steps[1].mid_dmg > r_auto_lo.steps[0].mid_dmg

    # 3. 自身残りHP高いほど上昇（WAR-A05/A06, DRK-LB01）
    for aid, job in (("WAR-A05", "WAR"), ("WAR-A06", "WAR"), ("DRK-LB01", "DRK")):
        act = sp.actions[aid]
        assert [v.key for v in act.variants] == ["max", "hp75", "hp50", "hp25", "min"], aid
        ds = [sim.calc_hit(sp, aid, v.key, sim.AttackerState(job=job), dfn_whm).mid_dmg for v in act.variants]
        assert ds == sorted(ds, reverse=True) and ds[0] > ds[-1], (aid, ds)

    # 4. 自身残りHP低いほど上昇（DRK-A04/A09/A10/A11）
    for aid in ("DRK-A04", "DRK-A09", "DRK-A10", "DRK-A11"):
        act = sp.actions[aid]
        assert [v.key for v in act.variants] == ["min", "hp75", "hp50", "hp25", "max"], aid
        ds = [sim.calc_hit(sp, aid, v.key, sim.AttackerState(job="DRK"), dfn_whm).mid_dmg for v in act.variants]
        assert ds == sorted(ds) and ds[0] < ds[-1], (aid, ds)

    # 5. RPR-A05 プレンティフルハーベスト（0/8〜8/8）
    rpr5 = sp.actions["RPR-A05"]
    assert [v.label for v in rpr5.variants] == [f"{k}/8" for k in range(9)]
    assert [v.potency for v in rpr5.variants] == [8000.0 + 2000.0 * k for k in range(9)]

    # 6. PLD-A08 ホーリーシェルトロン（100%/75%/50%/25%）
    pld8 = sp.actions["PLD-A08"]
    assert [v.key for v in pld8.variants] == ["full", "p75", "half", "p25"]
    assert [v.potency for v in pld8.variants] == [12000.0, 9000.0, 6000.0, 3000.0]

    # 7. MNK-A13 金剛転輪（+0〜+200%HP、蓄積分は固定加算）
    mnk13 = sp.actions["MNK-A13"]
    assert [v.key for v in mnk13.variants] == ["base", "a25", "a50", "a75", "a100", "a150", "a200"]
    mnk_hp = data.num("SIM-HP-MNK", "HP")
    h_m0 = sim.calc_hit(sp, "MNK-A13", "base", sim.AttackerState(job="MNK"), dfn_whm)
    h_m100 = sim.calc_hit(sp, "MNK-A13", "a100", sim.AttackerState(job="MNK"), dfn_whm)
    assert h_m100.mid_dmg - h_m0.mid_dmg == int(mnk_hp * 0.25)

    # 8. MCH アナライズ対象3種の空ラベル解消
    for aid in ("MCH-A03", "MCH-A10", "MCH-A11"):
        assert all(v.label for v in sp.actions[aid].variants), aid


def test_audit_lb_derived_dots_war_release_and_combo_buffs(data: build.Data, sim_spec_ja: sim.SimSpec) -> None:
    """21ジョブ総点検（反撃除外・LB派生移動・WAR解放・DoT 3秒周期・コンボ連動バフ）を検証。"""
    sp = copy.deepcopy(sim_spec_ja)
    sp.calc.variance_pct = 0.0
    dfn_whm = sim.DefenderState(job="WHM")

    # 1. 反撃専用スキルの除外（バフ/軽減モディファイアは維持）
    assert "SAM-A06" not in sp.actions and "BUFF-SAM-A06" in sp.mods and "MIT-SAM-A06" in sp.mods
    assert "BLM-A18" not in sp.actions and "MIT-BLM-A18" in sp.mods
    assert "alt" not in [v.key for v in sp.actions["GNB-A06"].variants]

    # 2. 全 LB 派生アクションは category="lb" かつ元のアクション分類を保持
    for job, tag in sim.LB_DERIVED_ACTIONS:
        aid = f"{job}-{tag}"
        assert sp.actions[aid].category == "lb", aid
        assert sp.actions[aid].acls in ("ws", "magic", "ability"), aid
    assert sp.actions["WAR-LB01"].category == "lb"
    assert sp.actions["WAR-LB01"].guard_effect == "break_after"
    assert sp.actions["WAR-LB01"].scope == "aoe"
    assert sp.actions["WAR-LB01"].shape == "cone"

    # 3. VPR / SMN の LB・ロールタブが2ページ分割され、先頭に LB 本体が来る
    for job, first_lb in (("VPR", "VPR-LB01"), ("SMN", "SMN-LB02")):
        tabs = sim._skill_tabs(sp, job)
        lr_tabs = [t for t in tabs if t[0].startswith("lr")]
        assert len(lr_tabs) == 2, (job, lr_tabs)
        assert lr_tabs[0][2][0] == first_lb
        assert all(len(t[2]) <= sim.ACTIONS_PER_TAB for t in lr_tabs)
    assert sim._skill_tabs(sp, "WAR")[-1][2][0] == "WAR-LB01"
    assert sim._skill_tabs(sp, "DRK")[-1][2][0] == "DRK-LB01"

    # 4. WAR 原初の怒号: 防御解除 + 後続の WAR-A04/A10/A11/A12 が自動で 解放(alt) 威力へ
    r_war = sim.calc_combo(
        sp,
        [sim.ComboStep("WAR-LB01", "base"), sim.ComboStep("WAR-A04", "base"), sim.ComboStep("WAR-A10", "base"), sim.ComboStep("WAR-A11", "base"), sim.ComboStep("WAR-A12", "base")],
        sim.AttackerState(job="WAR"),
        sim.DefenderState(job="WHM", guard="active"),
    )
    assert "guard_break" in r_war.steps[0].transitions
    assert "war_rel" in r_war.steps[0].transitions
    for idx, aid in enumerate(("WAR-A04", "WAR-A10", "WAR-A11", "WAR-A12"), 1):
        assert r_war.steps[idx].variant == "alt", aid
        want = sim.calc_hit(sp, aid, "alt", sim.AttackerState(job="WAR"), dfn_whm)
        assert r_war.steps[idx].mid_dmg == want.mid_dmg, aid

    # 5. 全 DoT / 設置型 / タレットの 3秒周期計算
    expected_dots = {
        ("SCH-A03", "base"): 12000.0,
        ("SCH-A03", "recit"): 18000.0,
        ("SGE-A08", "base"): 12000.0,
        ("DRK-A08", "base"): 20000.0,
        ("NIN-A17", "base"): 12000.0,
        ("SGE-LB01", "base"): 45000.0,
        ("MCH-A06", "base"): 32000.0,
        ("NIN-A14", "base"): 25000.0,
        ("MCH-A09", "base"): 20000.0,
        ("MCH-A09", "ana"): 30000.0,
        ("BLM-A19", "base"): 40000.0,
        ("SMN-A03", "base"): 18000.0,
        ("SMN-A14", "base"): 12000.0,
        ("RDM-A11", "base"): 16000.0,
        ("PCT-A22", "base"): 24000.0,
    }
    for (aid, vk), want_pot in expected_dots.items():
        var = next(v for v in sp.actions[aid].variants if v.key == vk)
        assert var.potency == pytest.approx(want_pot), (aid, vk, var.potency)
    assert sp.actions["MCH-A06"].variants[0].wf_hits == 0
    assert next(v for v in sp.actions["MCH-A09"].variants if v.key == "dot").wf_hits == 0
    assert next(v for v in sp.actions["MCH-A09"].variants if v.key == "ana_dot").wf_hits == 0

    # 6. デプラスマン(+15%)がスコーチの初段＋DoT全段にスナップショットされ、強化消費が出る
    r_rdm_dot = sim.calc_combo(
        sp,
        [sim.ComboStep("RDM-A06", "base"), sim.ComboStep("RDM-A11", "base")],
        sim.AttackerState(job="RDM"),
        dfn_whm,
    )
    assert "buff_add" in r_rdm_dot.steps[0].transitions
    assert "buff_rm" in r_rdm_dot.steps[1].transitions
    r_rdm_plain = sim.calc_hit(sp, "RDM-A11", "base", sim.AttackerState(job="RDM"), dfn_whm)
    assert r_rdm_dot.steps[1].mid_dmg > r_rdm_plain.mid_dmg
    disp = 1.0 + sp.mods["BUFF-RDM-A06"].value / 100.0
    fl_rdm = max(0.0, 1.0 + (sp.jobs["RDM"].dmg_mod_pct + sp.jobs["WHM"].taken_mod_pct) / 100.0)
    assert r_rdm_dot.steps[1].mid_dmg == int(8000 * fl_rdm * disp) + int(4000 * fl_rdm * disp) * 2

    # 7. 鳳凰の舞 -> 夢幻闘舞 で buff_add / buff_rm、攻撃スキル付与の self dmgup は構造的にすべて combo_only
    r_mnk_ph = sim.calc_combo(sp, [sim.ComboStep("MNK-A09", "base"), sim.ComboStep("MNK-A07", "base")], sim.AttackerState(job="MNK"), dfn_whm)
    assert "buff_add" in r_mnk_ph.steps[0].transitions
    assert "buff_rm" in r_mnk_ph.steps[1].transitions
    combo_granted = {a.on_hit_att_buff for a in sp.actions.values() if a.on_hit_att_buff}
    for m in sp.mods.values():
        if m.kind == "dmgup" and m.scope == "self":
            assert m.combo_only == (m.id in combo_granted), m.id
    assert {m.id for m in sp.mods.values() if m.combo_only} == {
        "BUFF-PLD-A08", "BUFF-GNB-A08", "BUFF-MNK-A09", "BUFF-DRG-A06",
        "BUFF-SAM-A07", "BUFF-VPR-LB01", "BUFF-RDM-A05", "BUFF-RDM-A06", "BUFF-PCT-A19",
    }
    for mid in ("BUFF-SAM-A06", "EXTRA-NIN-A07", "EXTRA-BLM-A17"):
        assert sp.mods[mid].combo_only is False, mid

    # 8. 新規に combo_only 化した自己バフの自動付与（ラフディバイド +10%・イマジンポンポン +20%）
    r_gnb = sim.calc_combo(sp, [sim.ComboStep("GNB-A08", "base"), sim.ComboStep("GNB-A09", "max")], sim.AttackerState(job="GNB"), dfn_whm)
    assert "buff_add" in r_gnb.steps[0].transitions
    assert r_gnb.steps[1].breakdown["buffs"] == pytest.approx(1.0 + sp.mods["BUFF-GNB-A08"].value / 100.0)
    r_pct = sim.calc_combo(sp, [sim.ComboStep("PCT-A19", "base"), sim.ComboStep("PCT-A20", "base")], sim.AttackerState(job="PCT"), dfn_whm)
    assert "buff_add" in r_pct.steps[0].transitions
    assert r_pct.steps[1].breakdown["buffs"] == pytest.approx(1.0 + sp.mods["BUFF-PCT-A19"].value / 100.0)
