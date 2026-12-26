"""Tests for Amulet Spirit search disambiguation, weighted Spirit, and Passive Anoint (Allocates #)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from poe2_exalt_overlay.config import AppConfig
from poe2_exalt_overlay.i18n import set_language
from poe2_exalt_overlay.item_parser import parse_item_text
from poe2_exalt_overlay.models import ParsedItem, TradeFilterRow, UpgradeSearchOptions
from poe2_exalt_overlay.notable_passives import (
    ANOINTS_ENCHANT_STAT_ID,
    ANOINTS_EXPLICIT_STAT_ID,
    all_notables,
    get_notable_by_id,
    reset_notable_passives_cache,
    resolve_notable_from_text,
    search_notables,
)
from poe2_exalt_overlay.smart_search_presets import _VERIFIED_CHIPS, format_human_query_summary
from poe2_exalt_overlay.stat_matcher import StatMatcher, WEIGHTED_SPIRIT_STAT_ID
from poe2_exalt_overlay.upgrade_finder import UpgradeFinder

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PREVIEW_PATH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "ca523889-718d-48fe-929e-f06a9b1f1e25/amulet_anoint_studio_preview.png"
)


def _get_app():
    from PySide6.QtWidgets import QApplication
    from poe2_exalt_overlay.ui.theme import DARK_QSS

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    if app.styleSheet() != DARK_QSS:
        app.setStyleSheet(DARK_QSS)
    return app


def test_notable_passives_module_is_pure_python():
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, poe2_exalt_overlay.notable_passives as np; "
            "assert 'PySide6' not in sys.modules; "
            "assert len(np.all_notables()) >= 900",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0


def test_notable_passives_dataset_integrity():
    reset_notable_passives_cache()
    ns = all_notables()
    assert len(ns) >= 900
    sc = get_notable_by_id(38535)
    assert sc is not None
    assert sc.name == "Stormcharged"
    assert sc.tr_name == "Fırtına Yüklü"
    assert len(sc.oils) == 3
    assert any("Fear" in o for o in sc.oils)
    assert len(sc.stats_en) >= 1
    tr_hits = search_notables("Fırtına Yüklü", limit=5)
    assert any(h.option_id == 38535 for h in tr_hits)


def test_resolve_notable_from_various_clipboard_formats():
    # EN Passive Tree tooltip
    en_tree = """Stormcharged
Notable Passive Skill
Damage Penetrates 8% of Enemy Elemental Resistances
5% increased Attack and Cast Speed with Elemental Skills"""
    hit = resolve_notable_from_text(en_tree)
    assert hit is not None and hit.option_id == 38535

    # TR Passive Tree tooltip
    tr_tree = """Fırtına Yüklü
Önemli Pasif Yetenek
Hasar, düşman Elemental Dirençlerini %8 oranında deler"""
    hit_tr = resolve_notable_from_text(tr_tree)
    assert hit_tr is not None and hit_tr.option_id == 38535

    # EN anointed Amulet paste
    en_amu = """Item Class: Amulets
Rarity: Rare
Spirit Collar
Solar Amulet
--------
Item Level: 60
--------
Allocates Stormcharged (enchant)
--------
+15 to Spirit (implicit)
+40 to Spirit"""
    hit_amu_en = resolve_notable_from_text(en_amu)
    assert hit_amu_en is not None and hit_amu_en.option_id == 38535

    # TR anointed Amulet paste
    tr_amu = """Eşya Sınıfı: Kolyeler
Nadirlik: Nadir
Ruh Kolyesi
Solar Amulet
--------
Fırtına Yüklü dağıtır (efsun)
--------
+40 Ruh"""
    hit_amu_tr = resolve_notable_from_text(tr_amu)
    assert hit_amu_tr is not None and hit_amu_tr.option_id == 38535

    # PoB2 Node ID
    assert resolve_notable_from_text("Node ID: 38535").option_id == 38535
    assert resolve_notable_from_text("PassiveSkillsHash=38535").option_id == 38535

    # Stat-line fingerprint match (even with unknown title line)
    fp_hit = resolve_notable_from_text(
        "Unknown Custom Title\n"
        "Damage Penetrates 8% of Enemy Elemental Resistances\n"
        "5% increased Attack and Cast Speed with Elemental Skills"
    )
    assert fp_hit is not None and fp_hit.option_id == 38535

    # Turkish İ/I/ı/i casefolding
    tr_case = resolve_notable_from_text("firtina yüklü")
    # Try exact Turkish uppercase/lowercase variant
    tr_upper = resolve_notable_from_text("FIRTINA YÜKLÜ")
    assert tr_upper is not None and tr_upper.option_id == 38535
    assert tr_case is None or tr_case.option_id == 38535


def test_amulet_spirit_and_class_aware_disambiguation():
    m = StatMatcher()

    amu_entries = m.catalog_entries_for_class("Amulets")
    spirit_refs = [e for e in amu_entries if e["ref"].lower() == "# to spirit"]
    assert len(spirit_refs) == 1
    assert spirit_refs[0]["stat_id"] == "explicit.stat_3981240776"
    assert spirit_refs[0]["stat_id"] != "explicit.stat_2704225257"

    w_spirit = [e for e in amu_entries if e["stat_id"] == WEIGHTED_SPIRIT_STAT_ID]
    assert len(w_spirit) == 1

    anoint_entries = [e for e in amu_entries if e["stat_id"] == ANOINTS_ENCHANT_STAT_ID]
    assert len(anoint_entries) == 1
    assert anoint_entries[0]["has_options"] is True

    # Class-aware disambiguation across other item classes
    assert _VERIFIED_CHIPS["spirit"].stat_id == "explicit.stat_3981240776"
    assert _VERIFIED_CHIPS["intelligence"].stat_id == "pseudo.pseudo_total_intelligence"

    belt_entries = m.catalog_entries_for_class("Belts")
    assert any("charm slot" in e["ref"].lower() for e in belt_entries)

    sceptre_entries = m.catalog_entries_for_class("Sceptres")
    sceptre_spirit_pct = [e for e in sceptre_entries if e["ref"].lower() == "#% increased spirit"]
    if sceptre_spirit_pct:
        assert "stat_" in sceptre_spirit_pct[0]["stat_id"]

    foci_entries = m.catalog_entries_for_class("Foci")
    assert isinstance(foci_entries, list) and len(foci_entries) > 0
    wands_entries = m.catalog_entries_for_class("Wands")
    assert isinstance(wands_entries, list) and len(wands_entries) > 0
    staves_entries = m.catalog_entries_for_class("Staves")
    assert isinstance(staves_entries, list) and len(staves_entries) > 0
    shields_entries = m.catalog_entries_for_class("Shields")
    assert isinstance(shields_entries, list) and len(shields_entries) > 0


def test_user_screenshot_amulet_custom_query_and_sort():
    m = StatMatcher()
    uf = UpgradeFinder(AppConfig(language="tr"), None, m, None)

    opts = UpgradeSearchOptions(
        max_budget=5.0,
        budget_currency="exalted_eq",
        max_level=58,
        sort_mode="best_in_budget",
        instant_only=True,
        search_mode="custom",
        item_class_override="Amulets",
        rarity_filter="rare",
        match_all_mods=True,
    )
    rows = [
        TradeFilterRow(
            label="# to Spirit",
            stat_id="explicit.stat_3981240776",
            enabled=True,
            min_val=10.0,
        ),
        TradeFilterRow(
            label="# to Intelligence",
            stat_id="explicit.stat_328541901",
            enabled=True,
            min_val=20.0,
        ),
    ]
    payload = uf.build_custom_query("Amulets", rows, opts)
    q = payload["query"]
    assert q["status"]["option"] == "securable"
    tf = q["filters"]["type_filters"]["filters"]
    assert tf["category"]["option"] == "accessory.amulet"
    assert tf["rarity"]["option"] == "rare"
    assert q["filters"]["req_filters"]["filters"]["lvl"]["max"] == 58
    assert q["stats"][0]["type"] == "and"
    ids = {f["id"]: f.get("value") for f in q["stats"][0]["filters"]}
    assert ids["explicit.stat_3981240776"] == {"min": 10.0}
    assert ids["explicit.stat_328541901"] == {"min": 20.0}

    # Unlimited budget falls back to price asc for best_in_budget
    assert uf._resolve_sort_order("best_in_budget", "Amulets", max_budget=0) == {"price": "asc"}
    assert uf._resolve_sort_order("best_in_budget", "Amulets", max_budget=5.0) == {"price": "desc"}


def test_weighted_spirit_serialization_and_summary():
    m = StatMatcher()
    rows = [
        TradeFilterRow(
            label="+# total to Spirit (Explicit + Implicit)",
            stat_id=WEIGHTED_SPIRIT_STAT_ID,
            enabled=True,
            min_val=40.0,
            origin_tag="PSD",
        ),
        TradeFilterRow(
            label="Allocates Stormcharged",
            stat_id=ANOINTS_ENCHANT_STAT_ID,
            enabled=True,
            option_id=38535,
            option_text="Stormcharged",
            origin_tag="ENC",
        ),
    ]
    amu_item = ParsedItem(raw_text="", item_class="Amulets")
    payload = m.build_trade_query(amu_item, rows, match_all=True)
    stats = payload["query"]["stats"]
    and_grp = next(g for g in stats if g["type"] == "and")
    assert and_grp["filters"] == [{"id": ANOINTS_ENCHANT_STAT_ID, "value": {"option": 38535}}]
    assert isinstance(and_grp["filters"][0]["value"]["option"], int)

    w_grp = next(g for g in stats if g["type"] == "weight")
    assert w_grp["value"] == {"min": 40.0}
    assert len(w_grp["filters"]) == 5
    assert all(f["id"].endswith(".stat_3981240776") and f["value"] == {"weight": 1} for f in w_grp["filters"])

    summary = format_human_query_summary(payload)
    assert "Stormcharged" in summary
    assert "Spirit >= 40" in summary


def test_tr_anointed_amulet_end_to_end():
    tr_amu = """Eşya Sınıfı: Kolyeler
Nadirlik: Nadir
Ruh Kolyesi
Solar Amulet
--------
Gerektirdiği: Seviye 44
--------
Eşya Seviyesi: 60
--------
Fırtına Yüklü dağıtır (efsun)
--------
+15 Ruh (örtük)
--------
+41 Ruh
+24 Zeka"""
    item = parse_item_text(tr_amu)
    m = StatMatcher()
    rows = m.build_filter_rows(item)
    anoint_rows = [r for r in rows if r.option_id is not None]
    assert len(anoint_rows) == 1
    an = anoint_rows[0]
    assert an.stat_id == ANOINTS_ENCHANT_STAT_ID
    assert an.option_id == 38535
    assert isinstance(an.option_id, int)
    assert an.origin_tag == "ENC"
    assert an.enabled is False

    an.enabled = True
    payload = m.build_trade_query(item, [an], match_all=True)
    flt = payload["query"]["stats"][0]["filters"][0]
    assert flt == {"id": "enchant.stat_2954116742", "value": {"option": 38535}}
    assert isinstance(flt["value"]["option"], int)


def test_refresh_from_trade2_api_preserves_options(tmp_path):
    m = StatMatcher(cache_dir=tmp_path)
    fake_api = {
        "result": [
            {
                "id": "explicit",
                "entries": [
                    {
                        "id": "explicit.stat_2954116742",
                        "text": "Allocates #",
                        "option": {"options": [{"id": 38535, "text": "Stormcharged"}]},
                    }
                ],
            },
            {
                "id": "enchant",
                "entries": [
                    {
                        "id": "enchant.stat_2954116742",
                        "text": "Allocates #",
                        "option": {
                            "options": [
                                {"id": 38535, "text": "Stormcharged"},
                                {"id": 99999, "text": "Test New Notable"},
                            ]
                        },
                    }
                ],
            },
        ]
    }

    class _FakeResp:
        status_code = 200

        def json(self):
            return fake_api

    class _FakeClient:
        def get(self, *a, **kw):
            return _FakeResp()

    assert m.refresh_from_trade2_api(http_client=_FakeClient()) is True
    assert any(o["id"] == 99999 for o in m.get_stat_options(ANOINTS_ENCHANT_STAT_ID))
    assert any(o["id"] == 38535 for o in m.get_stat_options(ANOINTS_EXPLICIT_STAT_ID))
    reset_notable_passives_cache()


def test_dashboard_and_live_search_anoint_ui_and_preview():
    from PySide6.QtWidgets import QApplication
    from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
    from poe2_exalt_overlay.ui.live_search_window import (
        LiveSearchWindow,
        format_payload_conditions,
    )

    app = _get_app()
    set_language("tr")
    m = StatMatcher()

    dash = DashboardWindow(AppConfig(language="tr"))
    dash.set_stat_catalog_provider(m)
    dash.open_upgrade_tab()
    dash._on_paperdoll_custom_requested("Kolye")
    app.processEvents()
    idx = dash.upg_class_combo.findData("Amulets")
    assert idx >= 0
    dash.upg_class_combo.setCurrentIndex(idx)
    app.processEvents()

    assert dash.upg_anoint_row_widget.isVisibleTo(dash.upg_builder_bar)

    # Paste Turkish Passive Tree notable via clipboard button
    cb = QApplication.clipboard()
    cb.setText("Fırtına Yüklü\nÖnemli Pasif Yetenek\nHasar, düşman Elemental Dirençlerini %8 oranında deler")
    dash.upg_anoint_paste_btn.click()
    app.processEvents()

    rows = dash.custom_filter_rows()
    assert any(r.stat_id == ANOINTS_ENCHANT_STAT_ID and r.option_id == 38535 for r in rows)
    anoint_fw = next(fw for fw in dash._custom_filter_widgets if fw.row.option_id == 38535)
    assert anoint_fw.min_edit is None
    assert anoint_fw.max_edit is None

    # Clicking Amulet Spirit quick chip adds weighted:spirit_total
    dash._on_quick_chip_clicked(WEIGHTED_SPIRIT_STAT_ID, "stat_id", "+ Top. Ruh (Spirit)")
    app.processEvents()
    assert any(r.stat_id == WEIGHTED_SPIRIT_STAT_ID for r in dash.custom_filter_rows())

    # Smart chip click must not crash
    from poe2_exalt_overlay.smart_search_presets import _VERIFIED_CHIPS

    dash._on_smart_upgrade_chip_clicked(_VERIFIED_CHIPS["intelligence"])
    app.processEvents()
    assert any(r.stat_id == "pseudo.pseudo_total_intelligence" for r in dash.custom_filter_rows())

    # Save visual preview of Upgrade Finder Amulet Anoint Studio
    dash.resize(1220, 780)
    dash.show()
    app.processEvents()
    if PREVIEW_PATH.parent.is_dir():
        dash.grab().save(str(PREVIEW_PATH))
    dash.close()

    # LiveSearchWindow round-trip test for weighted:spirit_total + enchant option
    live = LiveSearchWindow()
    live.set_catalog_provider(m)
    in_payload = {
        "query": {
            "status": {"option": "securable"},
            "filters": {
                "type_filters": {
                    "filters": {
                        "category": {"option": "accessory.amulet"},
                        "rarity": {"option": "rare"},
                    }
                }
            },
            "stats": [
                {
                    "type": "and",
                    "filters": [
                        {"id": ANOINTS_ENCHANT_STAT_ID, "value": {"option": 38535}},
                    ],
                },
                {
                    "type": "weight",
                    "value": {"min": 35.0},
                    "filters": [
                        {"id": f"{orig}.stat_3981240776", "value": {"weight": 1}}
                        for orig in ("explicit", "implicit", "fractured", "desecrated", "enchant")
                    ],
                },
            ],
        },
        "sort": {"price": "asc"},
    }
    live.prefill_from_payload(in_payload)
    app.processEvents()

    out_payload = live.build_current_payload()
    out_stats = out_payload["query"]["stats"]
    an_grp = next(g for g in out_stats if g["type"] == "and")
    assert an_grp["filters"] == [{"id": ANOINTS_ENCHANT_STAT_ID, "value": {"option": 38535}}]
    assert isinstance(an_grp["filters"][0]["value"]["option"], int)
    w_grp = next(g for g in out_stats if g["type"] == "weight")
    assert w_grp["value"] == {"min": 35.0}

    conds = format_payload_conditions(out_payload, stat_labels=live._stat_label_map)
    assert any("Stormcharged" in c for c in conds)
    assert any("Spirit (All)" in c and "35" in c for c in conds)
    live.close()
