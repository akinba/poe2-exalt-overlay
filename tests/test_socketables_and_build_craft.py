"""Comprehensive tests & guarded UI previews for v1.55.0: Build DNA, dual-mode Craft, Omen gate & Socketables Simulator."""

from __future__ import annotations

import base64
import subprocess
import sys
import zlib
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from poe2_exalt_overlay.build_profile import (
    BUILD_PRESETS,
    BuildProfile,
    aggregate_equipped_profile,
    import_pob2_code,
    infer_build_dna_from_equipped,
)
from poe2_exalt_overlay.config import AppConfig
from poe2_exalt_overlay.craft_advisor import CraftAdvisor
from poe2_exalt_overlay.economy_client import CORE_EXCHANGE_CATEGORIES
from poe2_exalt_overlay.i18n import set_language
from poe2_exalt_overlay.item_parser import parse_item_text
from poe2_exalt_overlay.models import CurrencyRates, EconomyQuote, ModOrigin
from poe2_exalt_overlay.samples import SAMPLE_RARE_BOW
from poe2_exalt_overlay.socketables import (
    build_socketable_quote_map,
    load_socketables_db,
    match_socketable_for_item,
    rank_socketables_for_item,
    reset_socketables_cache,
    simulate_socket_loadout,
)
from poe2_exalt_overlay.stat_matcher import StatMatcher
from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
from poe2_exalt_overlay.ui.tabs.build_tab import BuildTabWidget
from poe2_exalt_overlay.ui.theme import DARK_QSS

ARTIFACT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/ca523889-718d-48fe-929e-f06a9b1f1e25"
)

SAMPLE_RUNE_BITE = """Item Class: Two Hand Swords
Rarity: Rare
Rune Bite
Montante
--------
Quality: +20% (augmented)
Physical Damage: 185-256 (augmented)
Elemental Damage: 50-101 (augmented)
Critical Hit Chance: 5.00%
Attacks per Second: 1.15 (augmented)
--------
Requirements:
Level: 54
Str: 86
Dex: 86
--------
Sockets: S S
--------
Item Level: 57
--------
120% increased Physical Damage
Adds 50 to 101 Fire Damage
8% increased Spirit Reservation Efficiency of Skills
+18% to Fire Resistance
"""

SAMPLE_RARE_ARMOUR_LOW_Q = """Item Class: Body Armours
Rarity: Rare
Iron Shell
Champion Cuirass
--------
Quality: +0%
Armour: 600 (augmented)
--------
Requirements:
Level: 62
Str: 112
--------
Sockets: S S
--------
Item Level: 68
--------
100% increased Armour
+82 to maximum Life
+34% to Fire Resistance
"""


def _app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setStyleSheet(DARK_QSS)
    return app


def _mock_rates() -> CurrencyRates:
    return CurrencyRates(league="Conquerors of Wraeclast", exalted_per_divine=342.2, exalted_per_chaos=15.0)


def _q(name: str, category: str, ex: float, *, div: float | None = None, ch: float = 0.0, ch7: float | None = None) -> EconomyQuote:
    return EconomyQuote(
        name=name,
        base_type=name,
        category=category,
        exalted_value=ex,
        divine_value=(ex / 342.2) if div is None else div,
        chaos_value=ch or (ex / 15.0),
        change_7d=ch7,
    )


def _mock_quotes() -> list[EconomyQuote]:
    return [
        _q("Exalted Orb", "Currency", 1.0),
        _q("Divine Orb", "Currency", 342.2, div=1.0),
        _q("Artificer's Orb", "Currency", 1.5),
        _q("Blacksmith's Whetstone", "Currency", 0.3),
        _q("Armourer's Scrap", "Currency", 0.3),
        _q("Iron Rune", "Runes", 1.0, ch7=-4.2),
        _q("Greater Iron Rune", "Runes", 8.0, ch7=6.5),
        _q("Perfect Iron Rune", "Runes", 95.0, ch7=12.4),
        _q("Greater Storm Rune", "Runes", 9.0, ch7=3.1),
        _q("Greater Desert Rune", "Runes", 7.5, ch7=-1.0),
        _q("Greater Glacial Rune", "Runes", 7.0, ch7=2.2),
        _q("Soul Core of Quipolatl", "SoulCores", 24.0, ch7=9.0),
        _q("Soul Core of Ticaba", "SoulCores", 42.0, ch7=-2.5),
        _q("Soul Core of Citaqualotl", "SoulCores", 58.0, ch7=15.0),
        _q("Idol of Sirrius", "Idols", 64.0, ch7=18.2),
        _q("Rabbit Idol", "Idols", 32.0, ch7=5.4),
        _q("Amanamu's Gaze", "Abyss", 190.0, div=0.555, ch7=22.0),
        _q("Breath of Aldur", "Runes", 2.3, ch7=-5.0),
        _q("Ire of Aldur", "Runes", 1.5, ch7=1.2),
        _q("Saqawal's Rune of the Sky", "Runes", 23.2, ch7=11.4),
        _q("Farrul's Rune of the Hunt", "Runes", 140.0, ch7=8.8),
        _q("Preserved Jawbone", "Abyss", 6.0),
        _q("Omen of the Liege", "Ritual", 14.0),
        _q("Omen of the Sovereign", "Ritual", 16.0),
        _q("Omen of the Blackblooded", "Ritual", 15.0),
        _q("Omen of Sinistral Necromancy", "Ritual", 90.0),
    ]


def test_pure_python_modules_have_no_qt_dependency() -> None:
    code = (
        "import sys; "
        "import poe2_exalt_overlay.socketables; "
        "import poe2_exalt_overlay.build_profile; "
        "assert not any(m.startswith('PySide6') for m in sys.modules)"
    )
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_idols_in_core_exchange_categories() -> None:
    assert "Idols" in CORE_EXCHANGE_CATEGORIES


def test_socketables_db_integrity_and_permission_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_socketables_cache()
    db = load_socketables_db()
    assert len(db) == 319

    families = {v.family for v in db.values()}
    assert families == {"Rune", "SoulCore", "Idol", "AbyssalEye"}
    assert "Greater Iron Rune" in db
    assert "Soul Core of Ticaba" in db
    assert "Idol of Sirrius" in db
    assert "Amanamu's Gaze" in db
    assert "Breath of Aldur" in db
    assert "Farrul's Rune of the Hunt" in db

    ticaba_eff = next(iter(db["Soul Core of Ticaba"].slots.values()))
    assert ticaba_eff.limit == 1
    amanamu_eff = next(iter(db["Amanamu's Gaze"].slots.values()))
    assert amanamu_eff.limit_id == "AncientAugment"
    aldur_eff = next(iter(db["Breath of Aldur"].slots.values()))
    assert aldur_eff.socket_bound is True
    farrul_eff = next(iter(db["Farrul's Rune of the Hunt"].slots.values()))
    assert len(farrul_eff.bonded) >= 1

    # PermissionError from hot-data resolver must fall back cleanly to bundled socketables.json
    import poe2_exalt_overlay.socketables as sock_mod

    def _boom(_fn: str) -> Path:
        raise PermissionError("hot-data denied")

    monkeypatch.setattr(sock_mod, "resolve_data_file", _boom)
    reset_socketables_cache()
    fallback_db = load_socketables_db()
    assert len(fallback_db) == 319

    # StatMatcher.reload_data_catalogs must invoke reset_socketables_cache
    called = {"count": 0}
    import poe2_exalt_overlay.stat_matcher as sm_mod

    orig_reset = sm_mod.reset_socketables_cache
    monkeypatch.setattr(sm_mod, "reset_socketables_cache", lambda: (called.__setitem__("count", called["count"] + 1), orig_reset()))
    matcher = StatMatcher()
    matcher.reload_data_catalogs()
    assert called["count"] >= 1


def test_rune_bite_exact_dps_math_and_warnings() -> None:
    item = parse_item_text(SAMPLE_RUNE_BITE)
    assert item.weapon is not None
    assert item.weapon.total_dps == pytest.approx(340.4, abs=0.2)
    assert item.weapon.aps == pytest.approx(1.15, abs=0.01)

    db = load_socketables_db()
    qmap = build_socketable_quote_map(_mock_quotes())
    rates = _mock_rates()

    g_iron = db["Greater Iron Rune"]
    _, g_iron_eff = match_socketable_for_item(item, g_iron)  # type: ignore[misc]
    sim_2x = simulate_socket_loadout(
        item,
        [(g_iron, g_iron_eff), (g_iron, g_iron_eff)],
        quotes_by_name=qmap,
        rates=rates,
    )
    assert sim_2x.weapon_before is not None and sim_2x.weapon_after is not None
    assert sim_2x.weapon_before["dps"] == pytest.approx(340.4, abs=0.2)
    assert sim_2x.weapon_after["dps"] == pytest.approx(381.9, abs=0.3)
    assert sim_2x.total_cost_ex == pytest.approx(16.0, abs=0.01)

    quip = db["Soul Core of Quipolatl"]
    _, quip_eff = match_socketable_for_item(item, quip)  # type: ignore[misc]
    sim_mix = simulate_socket_loadout(
        item,
        [(g_iron, g_iron_eff), (quip, quip_eff)],
        quotes_by_name=qmap,
        rates=rates,
    )
    assert sim_mix.weapon_after is not None
    assert sim_mix.weapon_after["aps"] == pytest.approx(1.21, abs=0.01)

    # Armour Q20 + Limit 1 + AncientAugment + Socket-bound + Req Lv + Corrupted warnings
    armour = parse_item_text(SAMPLE_RARE_ARMOUR_LOW_Q)
    _, ar_iron_eff = match_socketable_for_item(armour, g_iron)  # type: ignore[misc]
    sim_ar_q20 = simulate_socket_loadout(armour, [(g_iron, ar_iron_eff)], assume_q20=True)
    assert sim_ar_q20.armour_after is not None and sim_ar_q20.armour_before is not None
    assert sim_ar_q20.armour_after["ar"] > sim_ar_q20.armour_before["ar"]

    ticaba = db["Soul Core of Ticaba"]
    tic_match = match_socketable_for_item(item, ticaba)
    assert tic_match is not None
    sim_dup = simulate_socket_loadout(item, [(ticaba, tic_match[1]), (ticaba, tic_match[1])])
    assert any("Limit 1" in w for w in sim_dup.warnings)

    aldur = db["Breath of Aldur"]
    aldur_match = match_socketable_for_item(armour, aldur) or match_socketable_for_item(item, aldur)
    if aldur_match is not None:
        target = armour if match_socketable_for_item(armour, aldur) else item
        sim_bound = simulate_socket_loadout(target, [(aldur, aldur_match[1])])
        assert any("Socket-bound" in w for w in sim_bound.warnings)

    amanamu = db["Amanamu's Gaze"]
    am_match = match_socketable_for_item(armour, amanamu)
    if am_match is not None:
        # Repeat ancient check + Req Lv 60 > char_level 50
        sim_anc = simulate_socket_loadout(armour, [(amanamu, am_match[1]), (amanamu, am_match[1])], char_level=50)
        assert any("Ancient Augment" in w for w in sim_anc.warnings)
        assert any("Lv 60" in w for w in sim_anc.warnings)

    corrupted = parse_item_text(SAMPLE_RUNE_BITE + "\nCorrupted\n")
    sim_corr = simulate_socket_loadout(corrupted, [(g_iron, g_iron_eff)])
    assert any("Corrupted" in w for w in sim_corr.warnings)


def test_build_dna_roundtrip_inference_and_mismatch() -> None:
    # Backwards compatible from_dict without DNA keys
    legacy = BuildProfile.from_dict({"name": "Old", "preset_key": "deadeye_lightning", "fire_res": 50})
    assert legacy.damage_types == []
    assert legacy.res_deficits()["fire"] == 25

    prof = BuildProfile(
        name="Bleed Titan",
        preset_key="titan_slam",
        damage_types=["phys"],
        playstyle_tags=["hit", "bleed"],
        defence_layers=["life", "armour"],
        fire_res=45,
        target_fire_res=75,
        spirit_total=60,
        spirit_reserved=100,
    )
    rt = BuildProfile.from_dict(prof.to_dict())
    assert rt.damage_types == ["phys"]
    assert rt.playstyle_tags == ["hit", "bleed"]
    assert rt.defence_layers == ["life", "armour"]
    assert rt.res_deficits() == {"fire": 30, "cold": 75, "lightning": 75}
    assert rt.spirit_deficit() == 40
    assert rt.resolved_craft_goal("martial_weapon") == "bleed"

    # Equipped gear inference
    item = parse_item_text(SAMPLE_RUNE_BITE)
    dmg, tags, defs = infer_build_dna_from_equipped({"Silah (Ana El)": item})
    assert "phys" in dmg and "hit" in tags
    agg = aggregate_equipped_profile({"Silah (Ana El)": item}, base=BuildProfile())
    assert agg.has_dna()

    # PoB2 XML Shaman + DNA inference
    xml = (
        '<PathOfBuilding2>'
        '<Build level="82" className="Druid" ascendClassName="Shaman" name="Shaman Test">'
        '<PlayerStat stat="FireResist" value="75"/>'
        '<PlayerStat stat="ColdResist" value="75"/>'
        '<PlayerStat stat="LightningResist" value="75"/>'
        '<PlayerStat stat="EnergyShield" value="2500"/>'
        '<PlayerStat stat="Life" value="1800"/>'
        '</Build>'
        '<Skills><Skill><Gem nameSpec="Spark" skillId="Spark"/></Skill></Skills>'
        '</PathOfBuilding2>'
    )
    encoded = base64.urlsafe_b64encode(zlib.compress(xml.encode("utf-8"))).decode("ascii")
    pob_prof, err = import_pob2_code(encoded)
    assert err is None and pob_prof is not None
    assert pob_prof.is_shaman_bonded() is True
    assert "lightning" in pob_prof.damage_types
    assert "es" in pob_prof.defence_layers

    # Mismatch detection (Pure ES build vs pure Armour body)
    es_build = BuildProfile(damage_types=["lightning"], playstyle_tags=["spell"], defence_layers=["es"])
    armour = parse_item_text(SAMPLE_RARE_ARMOUR_LOW_Q)
    assert es_build.detect_item_mismatch(armour) is not None
    assert es_build.detect_item_mismatch(item) is not None


def test_omen_ilvl_65_gate_and_faction_mapping() -> None:
    advisor = CraftAdvisor()
    quotes = _mock_quotes()
    rates = _mock_rates()

    # Rune Bite is iLvl 57 (< 65): faction omen must NOT be recommended, note must appear on bone step
    low_item = parse_item_text(SAMPLE_RUNE_BITE)
    plan_low = advisor.build_craft_plan(low_item, quotes=quotes, rates=rates, goal="phys_dps")
    low_names = {r.currency_name for r in plan_low.recommendations}
    assert "Omen of the Liege" not in low_names
    assert "Omen of the Sovereign" not in low_names
    assert "Omen of the Blackblooded" not in low_names
    bone_rec = next(r for r in plan_low.recommendations if r.currency_name == "Preserved Jawbone")
    assert "65" in bone_rec.why

    # SAMPLE_RARE_BOW is iLvl 81 (>= 65)
    bow = parse_item_text(SAMPLE_RARE_BOW)
    plan_phys = advisor.build_craft_plan(bow, quotes=quotes, rates=rates, goal="phys_dps")
    liege = next(r for r in plan_phys.recommendations if r.currency_name == "Omen of the Liege")
    assert "Well of Souls" in liege.warning and "65" in liege.warning

    plan_cold = advisor.build_craft_plan(bow, quotes=quotes, rates=rates, goal="cold")
    assert any(r.currency_name == "Omen of the Blackblooded" for r in plan_cold.recommendations)

    plan_bleed = advisor.build_craft_plan(bow, quotes=quotes, rates=rates, goal="bleed")
    assert any(r.currency_name == "Omen of the Sovereign" for r in plan_bleed.recommendations)

    plan_ltng = advisor.build_craft_plan(bow, quotes=quotes, rates=rates, goal="lightning")
    assert any(r.currency_name == "Omen of the Sovereign" for r in plan_ltng.recommendations)


def test_saqawal_extra_dmg_and_aldur_transform_refinements() -> None:
    reset_socketables_cache()
    db = load_socketables_db()
    quotes = _mock_quotes()
    qmap = build_socketable_quote_map(quotes)
    rates = _mock_rates()

    sky = db["Saqawal's Rune of the Sky"]
    ire = db["Ire of Aldur"]
    assert {"ele", "fire", "cold", "lightning"}.issubset(sky.slots["weapon"].tags)
    assert {"ele", "lightning", "transform"}.issubset(ire.slots["weapon"].tags)

    # 1) Weapon: Saqawal's Rune of the Sky -> 5% x 3 = +15% eff DPS (340.4 * 1.15 ≈ 391.5)
    sword = parse_item_text(SAMPLE_RUNE_BITE)
    _, sky_wpn_eff = match_socketable_for_item(sword, sky)  # type: ignore[misc]
    sim_sky = simulate_socket_loadout(sword, [(sky, sky_wpn_eff)], quotes_by_name=qmap, rates=rates)
    assert sim_sky.delta_pct == pytest.approx(15.0, abs=0.2)
    assert sim_sky.weapon_after is not None
    assert sim_sky.weapon_after["eff_dps"] == pytest.approx(391.5, abs=0.5)

    # 2) Rare Wand: Saqawal's Rune of the Sky -> 7% x 3 = +21% Extra Dmg & meta
    wand = parse_item_text("""Item Class: Wands
Rarity: Rare
Storm Spindle
Attuned Wand
--------
Requirements:
Level: 60
Int: 98
--------
Sockets: S
--------
Item Level: 72
--------
+40% increased Spell Damage
+2 to Level of all Lightning Spell Skills
""")
    wand_opts = rank_socketables_for_item(
        wand,
        quotes=quotes,
        rates=rates,
        item_goal="caster",
        effective_sockets=1,
    )
    sky_wand = next(o for o in wand_opts if o.item.name == "Saqawal's Rune of the Sky")
    assert sky_wand.is_meta is True
    assert sky_wand.delta_pct == pytest.approx(21.0, abs=0.2)
    assert "+21% Extra Dmg" in sky_wand.delta_summary

    # 3) Ire of Aldur on Rare Fire-modded sword with Lightning Build DNA
    ltng_prof = BuildProfile(
        name="Lightning Test",
        preset_key="deadeye_lightning",
        damage_types=["lightning"],
        playstyle_tags=["hit", "crit", "shock"],
        defence_layers=["life", "evasion"],
    )
    sword_opts = rank_socketables_for_item(
        sword,
        quotes=quotes,
        rates=rates,
        build_profile=ltng_prof,
        direction_mode="build",
        effective_sockets=2,
    )
    sky_sw = next(o for o in sword_opts if o.item.name == "Saqawal's Rune of the Sky")
    assert sky_sw.is_meta is True
    assert sky_sw.delta_pct == pytest.approx(15.0, abs=0.2)

    ire_sw = next(o for o in sword_opts if o.item.name == "Ire of Aldur")
    assert ire_sw.delta_summary == "Fire → Lightning"
    assert "Fire → Lightning" in ire_sw.fixes_build_gap
    assert any("Kalıcı" in w for w in ire_sw.warnings)

    _, ire_wpn_eff = match_socketable_for_item(sword, ire)  # type: ignore[misc]
    sim_ire = simulate_socket_loadout(sword, [(ire, ire_wpn_eff)], quotes_by_name=qmap, rates=rates)
    assert any("değiştirilemez" in w for w in sim_ire.warnings)

    # 4) Unique sword: Aldur transform gets Rare-only warning & lower score
    uniq_sword = parse_item_text(SAMPLE_RUNE_BITE.replace("Rarity: Rare", "Rarity: Unique"))
    uniq_opts = rank_socketables_for_item(
        uniq_sword,
        quotes=quotes,
        rates=rates,
        build_profile=ltng_prof,
        direction_mode="build",
        effective_sockets=2,
    )
    ire_uniq = next(o for o in uniq_opts if o.item.name == "Ire of Aldur")
    assert any("Rare" in w for w in ire_uniq.warnings)
    assert ire_uniq.score < ire_sw.score

    sim_uniq = simulate_socket_loadout(uniq_sword, [(ire, ire_wpn_eff)], quotes_by_name=qmap, rates=rates)
    assert any("Rare" in w for w in sim_uniq.warnings)


def test_ui_build_dna_craft_dual_mode_socketables_and_previews() -> None:
    app = _app()
    set_language("tr")

    # 1) BuildTabWidget DNA card
    build_tab = BuildTabWidget()
    build_tab.resize(1100, 760)
    prof = BuildProfile(
        name="My Lightning Deadeye",
        preset_key="deadeye_lightning",
        char_class="Deadeye",
        level=86,
        fire_res=58,
        cold_res=75,
        lightning_res=75,
        chaos_res=15,
        spirit_total=120,
        spirit_reserved=100,
        damage_types=list(BUILD_PRESETS["deadeye_lightning"].damage_types),
        playstyle_tags=list(BUILD_PRESETS["deadeye_lightning"].playstyle_tags),
        defence_layers=list(BUILD_PRESETS["deadeye_lightning"].defence_layers),
    )
    build_tab.set_profile(prof, emit_signal=False)
    assert build_tab._dna_dmg_btns["lightning"].isChecked() is True
    assert build_tab._dna_tag_btns["crit"].isChecked() is True
    build_tab.show()
    app.processEvents()
    p_build = ARTIFACT_DIR / "build_tab_dna_preview.png"
    if p_build.parent.is_dir():
        build_tab.grab().save(str(p_build))
    build_tab.close()

    # 2) DashboardWindow Craft Tab dual-mode + mismatch banner + SocketablesPanel
    cfg = AppConfig()
    dash = DashboardWindow(cfg)
    dash.resize(1240, 760)
    dash.set_craft_build_profile(prof)
    dash.open_craft_tab()

    item = parse_item_text(SAMPLE_RUNE_BITE)
    advisor = CraftAdvisor()
    plan_build = advisor.build_craft_plan(
        item,
        league="Conquerors of Wraeclast",
        quotes=_mock_quotes(),
        rates=_mock_rates(),
        build_profile=prof,
        direction_mode="build",
    )
    dash.set_craft_plan(plan_build)
    assert dash.current_craft_direction_mode() == "build"
    assert len(plan_build.socketable_options) > 10
    assert dash.craft_sub_sockets_btn.text().endswith(f"({len(plan_build.socketable_options)})")

    dash.show()
    app.processEvents()
    p_plan = ARTIFACT_DIR / "craft_build_dna_plan_preview.png"
    if p_plan.parent.is_dir():
        dash.grab().save(str(p_plan))

    # Switch to Sockets & Simulator sub-tab, test filtering & equipping
    dash._set_craft_subtab(1)
    assert dash.craft_right_stack.currentIndex() == 1
    sp = dash.socketables_panel
    sp._on_family_clicked("SoulCore")
    assert all(o.item.family == "SoulCore" for o in sp._visible_options)
    sp._on_family_clicked("all")
    sp.table.selectRow(0)
    sp._on_equip_all()
    if sp._visible_options and sp._visible_options[0].effect.limit == 1:
        assert "Limit 1" in sp.warn_lbl.text()

    # Equip Greater Iron Rune + Soul Core of Quipolatl for realistic simulator preview
    by_name = {o.item.name: o for o in sp._options}
    if "Greater Iron Rune" in by_name and "Soul Core of Quipolatl" in by_name:
        sp._equip_option_into_slot(by_name["Greater Iron Rune"], 0)
        sp._equip_option_into_slot(by_name["Soul Core of Quipolatl"], 1)
    app.processEvents()

    p_sock = ARTIFACT_DIR / "craft_socketables_simulator_preview.png"
    if p_sock.parent.is_dir():
        dash.grab().save(str(p_sock))

    # Verify mismatch banner appears when pure-ES build inspects physical/attack sword
    es_prof = BuildProfile(damage_types=["lightning"], playstyle_tags=["spell"], defence_layers=["es"])
    dash.set_craft_build_profile(es_prof)
    plan_mismatch = advisor.build_craft_plan(
        item,
        league="Conquerors of Wraeclast",
        quotes=_mock_quotes(),
        rates=_mock_rates(),
        build_profile=es_prof,
        direction_mode="build",
    )
    dash.set_craft_plan(plan_mismatch)
    dash._set_craft_subtab(0)
    assert not dash.craft_mismatch_banner.isHidden()

    # Switching to item goal hides mismatch banner
    dash.set_craft_direction_mode("item", emit=False)
    plan_item = advisor.build_craft_plan(
        item,
        league="Conquerors of Wraeclast",
        quotes=_mock_quotes(),
        rates=_mock_rates(),
        build_profile=es_prof,
        direction_mode="item",
    )
    dash.set_craft_plan(plan_item)
    assert dash.craft_mismatch_banner.isHidden()
    dash.close()
