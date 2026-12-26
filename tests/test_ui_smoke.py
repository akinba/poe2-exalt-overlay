"""PySide6 UI smoke ve görsel önizleme testleri (offscreen)."""

import os
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHeaderView

from poe2_exalt_overlay.config import AppConfig
from poe2_exalt_overlay.craft_advisor import CraftAdvisor
from poe2_exalt_overlay.economy_client import EconomyClient
from poe2_exalt_overlay.item_parser import parse_item_text, parse_trade_api_item
from poe2_exalt_overlay.models import (
    CurrencyRates,
    EconomyQuote,
    PriceCheckContext,
    ShopItemAudit,
    ShopScanResult,
    SoldShopEvent,
    TradeListing,
    TradeSearchResult,
    UpgradeSearchResult,
)
from poe2_exalt_overlay.samples import (
    SAMPLE_ADEPT_RUNE,
    SAMPLE_DESECRATED_SWORD,
    SAMPLE_LEVELING_SWORD,
    SAMPLE_RARE_BODY_ARMOUR,
    SAMPLE_RARE_BOW,
)
from poe2_exalt_overlay.stat_matcher import StatMatcher, build_trade_site_url
from poe2_exalt_overlay.trade_client import Trade2Client
from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
from poe2_exalt_overlay.ui.ingame_dock import IngameDockWidget
from poe2_exalt_overlay.ui.overlay_window import OverlayWindow
from poe2_exalt_overlay.ui.theme import DARK_QSS
from poe2_exalt_overlay.upgrade_finder import UpgradeFinder

ARTIFACT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/ca523889-718d-48fe-929e-f06a9b1f1e25"
)


def _get_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    if app.styleSheet() != DARK_QSS:
        app.setStyleSheet(DARK_QSS)
    return app


def test_ui_render_and_capture_previews(tmp_path: Path) -> None:
    app = _get_app()
    matcher = StatMatcher(cache_dir=tmp_path)
    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_divine=195.8,
        exalted_per_chaos=6.35,
        currency_to_exalted={"exalted": 1.0, "divine": 195.8, "chaos": 6.35},
    )

    # 1. Rare Bow Overlay + mock canlı ilanlar
    bow = parse_item_text(SAMPLE_RARE_BOW)
    rows = matcher.build_filter_rows(bow, min_roll_ratio=0.85)
    payload = matcher.build_trade_query(bow, rows)
    ctx_rare = PriceCheckContext(
        item=bow,
        league="Conquerors of Wraeclast",
        rates=rates,
        filter_rows=rows,
        trade_url=build_trade_site_url("Conquerors of Wraeclast", payload),
        mode="trade_rare",
    )

    trade_res_bow = TradeSearchResult(
        query_id="TEST123",
        total=18,
        trade_url=ctx_rare.trade_url,
        listings=[
            TradeListing(
                listing_id="1",
                seller="ExileMerchantTR",
                indexed="",
                age_text="4dk",
                original_amount=145,
                original_currency="exalted",
                exalted_value=145.0,
                divine_value=0.74,
                sale_type="securable",
            ),
            TradeListing(
                listing_id="2",
                seller="WraeclastBowCraft",
                indexed="",
                age_text="18dk",
                original_amount=1,
                original_currency="divine",
                exalted_value=195.8,
                divine_value=1.0,
                sale_type="securable",
            ),
            TradeListing(
                listing_id="3",
                seller="AtlasRunner",
                indexed="",
                age_text="1sa",
                original_amount=215,
                original_currency="exalted",
                exalted_value=215.0,
                divine_value=1.1,
                sale_type="whisper",
            ),
        ],
        unique_seller_count=3,
        min_exalted=145.0,
        median_exalted=195.8,
        max_exalted=215.0,
        suggested_exalted=196.0,
    )

    overlay = OverlayWindow()
    overlay.set_context(ctx_rare)
    overlay.set_trade_result(trade_res_bow)
    overlay.show()
    app.processEvents()
    app.processEvents()
    assert overlay.title_lbl.text() == "Vortex Song"
    assert overlay.listings_table.rowCount() == 3
    assert overlay.find_upgrade_btn.isVisible()
    assert overlay.craft_advice_btn.isVisible()
    assert not overlay.my_price_banner.isVisible()

    out_dir = ARTIFACT_DIR if ARTIFACT_DIR.exists() else tmp_path
    overlay.grab().save(str(out_dir / "overlay_rare_preview.png"))

    # 1b. Kendi Dükkan Eşyası Üzerinde Ctrl+D (Senin Fiyatın vs Piyasa)
    bow_listed = parse_item_text(SAMPLE_RARE_BOW + "\n--------\nNote: ~price 95 exalted\n")
    ctx_listed = PriceCheckContext(
        item=bow_listed,
        league="Conquerors of Wraeclast",
        rates=rates,
        filter_rows=matcher.build_filter_rows(bow_listed, min_roll_ratio=0.85),
        trade_url=ctx_rare.trade_url,
        mode="trade_rare",
    )
    overlay.set_context(ctx_listed)
    overlay.set_trade_result(trade_res_bow)
    overlay.show()
    app.processEvents()
    app.processEvents()
    assert overlay.my_price_banner.isVisible()
    assert "ÇOK DÜŞÜK" in overlay.my_verdict_pill.text()
    overlay.grab().save(str(out_dir / "overlay_shop_compare_preview.png"))

    # 2. Adept Rune x5 Overlay
    rune = parse_item_text(SAMPLE_ADEPT_RUNE)
    rune_quote = EconomyQuote(
        name="Adept Rune",
        base_type="Adept Rune",
        category="Runes",
        exalted_value=6.34,
        divine_value=0.0324,
        chaos_value=1.0,
        change_7d=48.2,
        sparkline=[3.9, 4.1, 4.4, 4.8, 5.2, 5.9, 6.34],
    )
    ctx_rune = PriceCheckContext(
        item=rune,
        league="Conquerors of Wraeclast",
        rates=rates,
        economy_quote=rune_quote,
        trade_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
        mode="economy",
    )
    overlay.set_context(ctx_rune)
    overlay.show()
    app.processEvents()
    app.processEvents()
    assert not overlay.find_upgrade_btn.isVisible()
    assert not overlay.craft_advice_btn.isVisible()
    assert "6.34 Exalted" in overlay.hero_value_lbl.text()
    assert "5x Toplam" in overlay.stack_pill.text()
    overlay.grab().save(str(out_dir / "overlay_rune_preview.png"))

    # 2b. Magic Waystone Overlay
    from poe2_exalt_overlay.samples import SAMPLE_MAGIC_WAYSTONE

    waystone = parse_item_text(SAMPLE_MAGIC_WAYSTONE)
    ctx_waystone = PriceCheckContext(
        item=waystone,
        league="Conquerors of Wraeclast",
        rates=rates,
        filter_rows=matcher.build_filter_rows(waystone),
        trade_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
        mode="trade_rare",
    )
    trade_res_ws = TradeSearchResult(
        query_id="W123",
        total=84,
        trade_url=ctx_waystone.trade_url,
        listings=[
            TradeListing(
                listing_id="w1",
                seller="MapperA",
                indexed="",
                age_text="3dk",
                original_amount=1,
                original_currency="exalted",
                exalted_value=1.0,
                divine_value=0.005,
                sale_type="instant",
            ),
            TradeListing(
                listing_id="w2",
                seller="MapperB",
                indexed="",
                age_text="8dk",
                original_amount=2,
                original_currency="exalted",
                exalted_value=2.0,
                divine_value=0.01,
                sale_type="instant",
            ),
        ],
        unique_seller_count=2,
        min_exalted=1.0,
        median_exalted=1.5,
        max_exalted=2.0,
        suggested_exalted=1.0,
    )
    overlay.set_context(ctx_waystone)
    overlay.set_trade_result(trade_res_ws)
    overlay.show()
    app.processEvents()
    app.processEvents()
    assert overlay.title_lbl.text() == "Waystone (Tier 1) of Drought"
    assert overlay.gear_summary_lbl.isVisible()
    assert "Tier 1" in overlay.gear_summary_lbl.text()
    assert "Monster Lv 65" in overlay.gear_summary_lbl.text()
    assert not overlay.find_upgrade_btn.isVisible()
    assert overlay.listings_table.rowCount() == 2
    overlay.grab().save(str(out_dir / "overlay_waystone_preview.png"))
    overlay.close()

    # 3. Dashboard Window (canlı poe.ninja veya fallback verilerle)
    cfg = AppConfig(account_name="Akin#1234")
    dash = DashboardWindow(cfg)
    econ = EconomyClient(cache_dir=tmp_path)
    try:
        try:
            active = econ.resolve_league("auto")
            live_rates = econ.get_rates(active)
            quotes = econ.search_market(active, "", "ALL")[:40]
            leagues = econ.get_leagues()
        except Exception:
            active = "Conquerors of Wraeclast"
            live_rates = rates
            quotes = [rune_quote]
            leagues = [{"id": active, "name": active}]
        if not quotes:
            quotes = [rune_quote]
        dash.set_leagues(leagues, active)
        dash.set_rates_header(live_rates)
        dash.set_market_rows(quotes)
    finally:
        econ.close()

    dash.show()
    app.processEvents()
    assert dash.market_table.rowCount() > 0
    dash.grab().save(str(out_dir / "dashboard_preview.png"))

    # 4. Dükkanım (Satış Takibi) Sekmesi Önizlemesi
    shop_res = ShopScanResult(
        account_name="Akin#1234",
        league=active,
        total_listed=6,
        tabs=["thx", "6"],
        items=[
            ShopItemAudit(
                listing_id="i1",
                tab_name="thx",
                item=bow_listed,
                listed_amount=95,
                listed_currency="exalted",
                listed_exalted=95.0,
                age_hours=2.0,
                age_text="2sa",
                market_exalted=195.8,
                market_source="trade2",
                diff_pct=-51.5,
                verdict="very_low",
                verdict_label="Çok Düşük!",
                suggested_exalted=196.0,
            ),
            ShopItemAudit(
                listing_id="i2",
                tab_name="thx",
                item=parse_item_text("Item Class: Rings\nRarity: Rare\nEmpyrean Loop\nSapphire Ring\n--------\nItem Level: 79\n--------\n+92 to maximum Life\n"),
                listed_amount=35,
                listed_currency="exalted",
                listed_exalted=35.0,
                age_hours=6.0,
                age_text="6sa",
                market_exalted=45.0,
                market_source="trade2",
                diff_pct=-22.2,
                verdict="low",
                verdict_label="Düşük",
                suggested_exalted=45.0,
            ),
            ShopItemAudit(
                listing_id="i3",
                tab_name="thx",
                item=parse_item_text("Item Class: Body Armours\nRarity: Unique\nTemporalis\nSilk Robe\n--------\nItem Level: 82\n"),
                listed_amount=1,
                listed_currency="divine",
                listed_exalted=195.8,
                age_hours=10.0,
                age_text="10sa",
                market_exalted=190.0,
                market_source="poe.ninja",
                diff_pct=3.1,
                verdict="fair",
                verdict_label="İdeal",
                suggested_exalted=190.0,
            ),
            ShopItemAudit(
                listing_id="i4",
                tab_name="6",
                item=parse_item_text("Item Class: Quarterstaves\nRarity: Rare\nTempest Pillar\nGothic Quarterstaff\n--------\nItem Level: 81\n"),
                listed_amount=80,
                listed_currency="exalted",
                listed_exalted=80.0,
                age_hours=14.0,
                age_text="14sa",
                market_exalted=62.0,
                market_source="trade2",
                diff_pct=29.0,
                verdict="high",
                verdict_label="Biraz Pahalı",
                suggested_exalted=62.0,
            ),
            ShopItemAudit(
                listing_id="i5",
                tab_name="6",
                item=parse_item_text("Item Class: Body Armours\nRarity: Rare\nKraken Shell\nVaal Regalia\n--------\nItem Level: 80\n"),
                listed_amount=120,
                listed_currency="exalted",
                listed_exalted=120.0,
                age_hours=72.0,
                age_text="3g",
                market_exalted=55.0,
                market_source="trade2",
                diff_pct=118.2,
                verdict="very_high",
                verdict_label="Çok Pahalı",
                suggested_exalted=55.0,
                stale=True,
            ),
            ShopItemAudit(
                listing_id="i6",
                tab_name="6",
                item=parse_item_text("Item Class: Spears\nRarity: Rare\nGale Lance\nSpiked Spear\n--------\nItem Level: 77\n"),
                listed_amount=25,
                listed_currency="exalted",
                listed_exalted=25.0,
                age_hours=3.0,
                age_text="3sa",
                verdict="pending",
                verdict_label="Kıyasla",
            ),
        ],
        sold_events=[
            SoldShopEvent(
                listing_id="sold1",
                title="Adept Rune",
                tab_name="thx",
                listed_exalted=4.0,
                listed_raw="4 exalted",
                first_seen="2026-12-15T18:00:00Z",
                sold_detected_at="2026-12-15T18:06:00Z",
                duration_hours=0.1,
                duration_text="6dk",
                speed_hint="Çok hızlı gitti! Ucuza koymuş olabilirsin",
            ),
            SoldShopEvent(
                listing_id="sold2",
                title="Gale Band (Sapphire Ring)",
                tab_name="thx",
                listed_exalted=65.0,
                listed_raw="65 exalted",
                first_seen="2026-12-15T10:00:00Z",
                sold_detected_at="2026-12-15T14:30:00Z",
                duration_hours=4.5,
                duration_text="4.5sa",
                speed_hint="Normal sürede satıldı",
            ),
        ],
    )
    dash.set_shop_result(shop_res)
    dash.open_shop_tab()
    app.processEvents()
    app.processEvents()
    assert dash.shop_table.rowCount() == 6
    assert dash.sold_table.rowCount() == 2
    dash.grab().save(str(out_dir / "shop_tab_preview.png"))

    # 5. Yükseltme Bul (Ekipmanım) Sekmesi Önizlemesi
    sword = parse_item_text(SAMPLE_LEVELING_SWORD)
    armour = parse_item_text(SAMPLE_RARE_BODY_ARMOUR)
    ring = parse_item_text(
        "Item Class: Rings\nRarity: Rare\nGale Band\nSapphire Ring\n--------\n"
        "Requirements:\nLevel: 30\n--------\nItem Level: 34\n"
        "+48 to maximum Life\n+26% to Fire Resistance\n+24% to Cold Resistance\n"
    )
    dash.set_equipped_gear(
        {"Silah (Ana El)": sword, "Zırh": armour, "Yüzük 1": ring},
        selected_slot="Silah (Ana El)",
    )
    dash.upg_max_lvl_spin.setValue(40)
    dash.upg_budget_spin.setValue(25.0)

    dummy_econ = EconomyClient(cache_dir=tmp_path)
    dummy_trade = Trade2Client()
    try:
        finder = UpgradeFinder(cfg, dummy_econ, matcher, dummy_trade)
        dash.set_item_name_catalog(matcher.all_item_names())
        upg_rows = finder.build_upgrade_filter_rows(sword, min_gain_pct=10.0)
        suggestions = matcher.suggest_base_names_for_item(sword)
        dash.set_upgrade_item_context(sword, upg_rows, suggested_names=suggestions)
        assert dash.upg_name_combo.count() >= 2
        assert any(
            dash.upg_name_combo.itemText(i) == "Balanced Longsword"
            for i in range(dash.upg_name_combo.count())
        )
        dash.upg_name_combo.setCurrentText("Flourished Longsword")
        assert dash.current_upgrade_options().name_query == "Flourished Longsword"

        mock_listings = [
            TradeListing(
                listing_id="u1",
                seller="BladeMasterTR",
                indexed="",
                age_text="9dk",
                original_amount=15,
                original_currency="exalted",
                exalted_value=15.0,
                divine_value=0.077,
                sale_type="securable",
                item_name="Viper Edge (Broad Greatsword)",
                item_level=42,
                seller_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
                parsed_item=parse_trade_api_item({
                    "name": "Viper Edge",
                    "typeLine": "Broad Greatsword",
                    "baseType": "Broad Greatsword",
                    "frameType": 2,
                    "ilvl": 42,
                    "properties": [
                        {"name": "Two Handed Sword"},
                        {"name": "Physical Damage", "values": [["152-206", 1]]},
                        {"name": "Elemental Damage", "values": [["24-38", 4]]},
                        {"name": "Critical Hit Chance", "values": [["6.10%", 1]]},
                        {"name": "Attacks per Second", "values": [["1.28", 1]]},
                    ],
                    "requirements": [{"name": "Level", "values": [["38", 0]]}],
                    "explicitMods": ["118% increased Physical Damage", "+55 to maximum Life", "+22% to Fire Resistance"],
                }),
            ),
            TradeListing(
                listing_id="u2",
                seller="ForgeMerchant",
                indexed="",
                age_text="22dk",
                original_amount=8,
                original_currency="exalted",
                exalted_value=8.0,
                divine_value=0.041,
                sale_type="securable",
                item_name="Storm Cleaver (Flourished Longsword)",
                item_level=39,
                seller_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
                parsed_item=parse_trade_api_item({
                    "name": "Storm Cleaver",
                    "typeLine": "Flourished Longsword",
                    "baseType": "Flourished Longsword",
                    "frameType": 2,
                    "ilvl": 39,
                    "properties": [
                        {"name": "Two Handed Sword"},
                        {"name": "Physical Damage", "values": [["130-175", 1]]},
                        {"name": "Critical Hit Chance", "values": [["5.50%", 1]]},
                        {"name": "Attacks per Second", "values": [["1.46", 1]]},
                    ],
                    "requirements": [{"name": "Level", "values": [["35", 0]]}],
                    "explicitMods": ["94% increased Physical Damage", "+34 to maximum Life"],
                }),
            ),
            TradeListing(
                listing_id="u3",
                seller="AtlasLeveler",
                indexed="",
                age_text="1sa",
                original_amount=4,
                original_currency="exalted",
                exalted_value=4.0,
                divine_value=0.02,
                sale_type="whisper",
                item_name="Blight Blade (Flourished Longsword)",
                item_level=36,
                seller_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
                parsed_item=parse_trade_api_item({
                    "name": "Blight Blade",
                    "typeLine": "Flourished Longsword",
                    "baseType": "Flourished Longsword",
                    "frameType": 2,
                    "ilvl": 36,
                    "properties": [
                        {"name": "Two Handed Sword"},
                        {"name": "Physical Damage", "values": [["120-162", 1]]},
                        {"name": "Critical Hit Chance", "values": [["5.00%", 1]]},
                        {"name": "Attacks per Second", "values": [["1.40", 1]]},
                    ],
                    "requirements": [{"name": "Level", "values": [["33", 0]]}],
                    "explicitMods": ["79% increased Physical Damage"],
                }),
            ),
        ]
        cands = [finder.compare_candidate(sword, lst, primary_metric="auto") for lst in mock_listings]
    finally:
        dummy_econ.close()
        dummy_trade.close()

    upg_res = UpgradeSearchResult(
        current_item=sword,
        league=active,
        query_id="UPGDEMO",
        total=27,
        trade_url=build_trade_site_url(active, {"query": {"status": {"option": "securable"}}}),
        candidates=cands,
    )
    dash.set_upgrade_result(upg_res)
    dash.open_upgrade_tab()
    app.processEvents()
    app.processEvents()
    assert dash.gear_list_table.rowCount() == 3
    assert dash.upg_results_table.rowCount() == 3
    assert len(dash._upgrade_filter_widgets) >= 2
    parry_fw = dash._upgrade_filter_widgets[1]
    assert parry_fw.row.label == "Grants Skill: Parry"
    assert parry_fw.row.origin_tag == "SKILL"
    assert parry_fw.row.filter_kind == "intrinsic_skill"
    assert "Parry" in parry_fw.row.note
    assert parry_fw.checkbox.isEnabled()
    assert parry_fw.checkbox.isChecked()
    parry_fw.checkbox.setChecked(False)
    app.processEvents()
    assert not parry_fw.row.enabled
    parry_fw.checkbox.setChecked(True)
    app.processEvents()
    assert parry_fw.row.enabled
    dash.grab().save(str(out_dir / "upgrade_tab_preview.png"))

    # 6. Craft Önerisi Sekmesi Önizlemesi (Foe Razor Desecrated Sword)
    craft_quotes = [
        EconomyQuote(name=n, base_type=n, category=c, exalted_value=v, divine_value=round(v / 220.5, 4), chaos_value=round(v / 7.2, 4))
        for n, c, v in [
            ("Blacksmith's Whetstone", "Currency", 1.38),
            ("Artificer's Orb", "Currency", 1.29),
            ("Greater Iron Rune", "Runes", 8.75),
            ("Perfect Iron Rune", "Runes", 178.3),
            ("Exalted Orb", "Currency", 1.0),
            ("Greater Exalted Orb", "Currency", 12.73),
            ("Perfect Exalted Orb", "Currency", 273.4),
            ("Omen of Greater Exaltation", "Ritual", 7.93),
            ("Omen of Sinistral Exaltation", "Ritual", 6.87),
            ("Omen of Abyssal Echoes", "Ritual", 566.7),
            ("Omen of Light", "Ritual", 1940.4),
            ("Perfect Essence of Haste", "Essences", 4.82),
            ("Chaos Orb", "Currency", 7.21),
            ("Omen of Whittling", "Ritual", 507.2),
            ("Vaal Orb", "Currency", 1.92),
        ]
    ]
    desec_sword = parse_item_text(SAMPLE_DESECRATED_SWORD)
    craft_plan = CraftAdvisor().build_craft_plan(
        desec_sword,
        league=active,
        quotes=craft_quotes,
        rates=rates,
    )
    dash.set_craft_plan(craft_plan)
    dash.open_craft_tab()
    app.processEvents()
    app.processEvents()
    assert dash.craft_table.rowCount() >= 5
    full_rows = dash.craft_table.rowCount()
    dash.craft_show_expensive_chk.setChecked(False)
    app.processEvents()
    filtered_rows = dash.craft_table.rowCount()
    assert 1 <= filtered_rows < full_rows
    dash.craft_show_expensive_chk.setChecked(True)
    app.processEvents()
    assert dash.craft_table.rowCount() == full_rows
    dash._on_craft_row_clicked(0, 0)
    assert "Well of Souls" in dash.craft_detail_body_lbl.text()
    dash.grab().save(str(out_dir / "craft_tab_preview.png"))
    dash.close()


def test_dashboard_layout_resize_persist_and_reset(tmp_path: Path) -> None:
    app = _get_app()
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig()
    dash = DashboardWindow(cfg)

    emitted_layouts: list[dict] = []
    dash.layout_changed.connect(emitted_layouts.append)

    # 1. Tüm tablo sütunları kullanıcı tarafından sürüklenebilir (Interactive) olmalı
    managed_tables = [
        dash.market_table,
        dash.shop_table,
        dash.sold_table,
        dash.gear_list_table,
        dash.upg_results_table,
        dash.craft_table,
        dash.ascendancy_tab.results_table,
        dash.hist_table,
    ]
    for tbl in managed_tables:
        hdr = tbl.horizontalHeader()
        for col in range(tbl.columnCount()):
            assert hdr.sectionResizeMode(col) == QHeaderView.ResizeMode.Interactive

    # 2. Kolon genişlikleri, splitter ve pencere boyutunu değiştir
    dash.show()
    dash.open_upgrade_tab()
    app.processEvents()
    app.processEvents()

    min_hint = dash.minimumSizeHint()
    target_w = max(1240, min_hint.width() + 80)
    target_h = max(820, min_hint.height() + 80)

    dash.resize(target_w, target_h)
    app.processEvents()
    dash.upg_results_table.setColumnWidth(2, 235)
    dash.upg_results_table.setColumnWidth(4, 290)
    dash.ascendancy_tab.results_table.setColumnWidth(0, 130)
    dash.ascendancy_tab.results_table.setColumnWidth(2, 210)
    dash.ascendancy_tab.results_table.setColumnWidth(7, 112)
    dash.upg_h_splitter.setSizes([310, max(400, target_w - 340)])
    dash.upg_v_splitter.setSizes([185, max(260, target_h - 400)])
    app.processEvents()

    expected_h0 = dash.upg_h_splitter.sizes()[0]
    expected_v0 = dash.upg_v_splitter.sizes()[0]

    # Bekleyen timer'ı hemen yazdır ve config.json'a kaydet
    dash.flush_ui_layout()
    assert len(emitted_layouts) >= 1
    saved_layout = emitted_layouts[-1]
    assert saved_layout["window_size"] == [target_w, target_h]
    assert saved_layout["tables"]["upg_results"][2] == 235
    assert saved_layout["tables"]["upg_results"][4] == 290
    assert saved_layout["tables"]["ascendancy_results"][0] == 130
    assert saved_layout["tables"]["ascendancy_results"][2] == 210
    assert saved_layout["tables"]["ascendancy_results"][7] == 112

    cfg.ui_layout = saved_layout
    cfg.save(cfg_path)
    dash.close()

    # 3. Yeniden yüklemede son durum geri gelmeli
    reloaded_cfg = AppConfig.load(cfg_path)
    dash2 = DashboardWindow(reloaded_cfg)
    dash2.show()
    dash2.open_upgrade_tab()
    app.processEvents()
    app.processEvents()

    assert dash2.width() == target_w
    assert dash2.height() == target_h
    assert dash2.upg_results_table.columnWidth(2) == 235
    assert dash2.upg_results_table.columnWidth(4) == 290
    assert dash2.ascendancy_tab.results_table.columnWidth(0) == 130
    assert dash2.ascendancy_tab.results_table.columnWidth(2) == 210
    assert dash2.ascendancy_tab.results_table.columnWidth(7) == 112
    assert abs(dash2.upg_h_splitter.sizes()[0] - expected_h0) <= 12
    assert abs(dash2.upg_v_splitter.sizes()[0] - expected_v0) <= 12

    # 4. Düzeni Sıfırla eski varsayılanlara döndürmeli ve boş layout yayınlamalı
    reset_events: list[dict] = []
    dash2.layout_changed.connect(reset_events.append)
    dash2.reset_ui_layout()
    app.processEvents()

    assert reset_events and reset_events[-1] == {}
    hint2 = dash2.minimumSizeHint()
    expected_def_w = max(DashboardWindow._DEFAULT_WINDOW_SIZE[0], hint2.width())
    expected_def_h = max(DashboardWindow._DEFAULT_WINDOW_SIZE[1], hint2.height())
    assert (dash2.width(), dash2.height()) == (expected_def_w, expected_def_h)
    assert dash2.upg_results_table.columnWidth(2) == DashboardWindow._DEFAULT_TABLE_WIDTHS["upg_results"][2]
    assert dash2.upg_results_table.columnWidth(4) == DashboardWindow._DEFAULT_TABLE_WIDTHS["upg_results"][4]
    assert dash2.ascendancy_tab.results_table.columnWidth(0) == DashboardWindow._DEFAULT_TABLE_WIDTHS["ascendancy_results"][0]
    assert dash2.ascendancy_tab.results_table.columnWidth(7) == DashboardWindow._DEFAULT_TABLE_WIDTHS["ascendancy_results"][7]
    assert dash2.reset_layout_btn.text() == "Sıfırlandı ✓"
    dash2.close()


def test_dashboard_overlay_mode_and_ingame_dock(tmp_path: Path) -> None:
    app = _get_app()
    cfg_path = tmp_path / "overlay_cfg.json"

    # 1. AppConfig clamp & roundtrip
    raw_cfg = AppConfig(
        hotkey_toggle_dashboard="F10",
        dashboard_overlay_mode=True,
        dashboard_opacity=0.2,
        show_ingame_dock=False,
        ui_layout={"dock_pos": [240, 12]},
    )
    raw_cfg.save(cfg_path)
    loaded = AppConfig.load(cfg_path)
    assert loaded.hotkey_toggle_dashboard == "F10"
    assert loaded.dashboard_overlay_mode is True
    assert loaded.dashboard_opacity == pytest.approx(0.55)
    assert loaded.show_ingame_dock is False

    hi_cfg = AppConfig(dashboard_opacity=1.8)
    hi_path = tmp_path / "hi_cfg.json"
    hi_cfg.save(hi_path)
    assert AppConfig.load(hi_path).dashboard_opacity == pytest.approx(1.0)

    # 2. DashboardWindow Oyun Üstü Modu + Esc + Settings payload + dock_pos koruma
    dash = DashboardWindow(loaded)
    assert dash.is_overlay_mode() is True
    assert bool(dash.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) is True
    assert dash.overlay_mode_btn.isChecked() is True
    assert dash.overlay_mode_btn.text() == "Oyun Üstü: AÇIK"

    dash.show()
    app.processEvents()
    assert dash.hide_to_game_btn.isVisible() is True
    assert dash.capture_ui_layout().get("dock_pos") == [240, 12]

    hidden_events: list[bool] = []
    dash.hidden_to_game_requested.connect(lambda: hidden_events.append(True))
    QTest.keyClick(dash, Qt.Key.Key_Escape)
    app.processEvents()
    assert len(hidden_events) == 1
    assert dash.isVisible() is False

    # Tekrar açıp Oyun Üstü Modunu kapat
    dash.show()
    app.processEvents()
    toggled_events: list[bool] = []
    dash.overlay_mode_toggled.connect(toggled_events.append)
    dash.overlay_mode_btn.click()
    app.processEvents()
    assert toggled_events == [False]
    assert dash.is_overlay_mode() is False
    assert bool(dash.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) is False
    assert dash.overlay_mode_btn.text() == "Oyun Üstü: KAPALI"
    assert dash.hide_to_game_btn.isVisible() is False

    # Oyun Üstü Modu kapalıyken Esc pencereyi gizlememeli
    QTest.keyClick(dash, Qt.Key.Key_Escape)
    app.processEvents()
    assert len(hidden_events) == 1
    assert dash.isVisible() is True

    # Ayarları Kaydet yeni anahtarları içermeli
    saved_payloads: list[dict] = []
    dash.settings_saved.connect(saved_payloads.append)
    dash.hk_dashboard_edit.setText("F9")
    dash.dash_overlay_chk.setChecked(True)
    dash.dash_opacity_slider.setValue(90)
    dash.ingame_dock_chk.setChecked(True)
    dash._save_settings()
    app.processEvents()
    assert saved_payloads
    last_payload = saved_payloads[-1]
    assert last_payload["hotkey_toggle_dashboard"] == "F9"
    assert last_payload["dashboard_overlay_mode"] is True
    assert last_payload["dashboard_opacity"] == pytest.approx(0.90)
    assert last_payload["show_ingame_dock"] is True
    assert dash.is_overlay_mode() is True
    dash.close()

    # 3. IngameDockWidget sinyaller, daraltma, konumlandırma ve önizleme görüntüsü
    dock = IngameDockWidget(hotkey_label="F9")
    dock.show()
    dock.position_default()
    app.processEvents()
    app.processEvents()

    assert dock.btn_toggle_panel.text() == "F9"
    out_dir = ARTIFACT_DIR if ARTIFACT_DIR.exists() else tmp_path
    dock.grab().save(str(out_dir / "ingame_dock_preview.png"))

    dock.set_hotkey_label("F10")
    assert dock.btn_toggle_panel.text() == "F10"

    tab_clicks: list[int] = []
    toggle_clicks: list[bool] = []
    dock.tab_requested.connect(tab_clicks.append)
    dock.toggle_dashboard_requested.connect(lambda: toggle_clicks.append(True))

    dock.btn_market.click()
    dock.btn_shop.click()
    dock.btn_upgrade.click()
    dock.btn_craft.click()
    dock.btn_toggle_panel.click()
    app.processEvents()
    assert tab_clicks == [0, 1, 2, 3]
    assert len(toggle_clicks) == 1

    # Daralt / Genişlet
    assert dock.is_collapsed() is False
    dock.btn_collapse.click()
    app.processEvents()
    assert dock.is_collapsed() is True
    assert dock.btn_collapse.text() == "»"
    assert dock.buttons_wrap.isHidden() is True

    dock.btn_collapse.click()
    app.processEvents()
    assert dock.is_collapsed() is False
    assert dock.btn_collapse.text() == "«"
    assert dock.buttons_wrap.isHidden() is False

    dock.restore_position([200, 150])
    app.processEvents()
    dock.restore_position(None)
    app.processEvents()
    dock.close()


def test_ui_live_language_switching_tr_en_zh(tmp_path: Path) -> None:
    from poe2_exalt_overlay.i18n import set_language

    app = _get_app()
    matcher = StatMatcher(cache_dir=tmp_path)
    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_divine=195.8,
        exalted_per_chaos=6.35,
        currency_to_exalted={"exalted": 1.0, "divine": 195.8, "chaos": 6.35},
    )
    rune_quote = EconomyQuote(
        name="Adept Rune",
        base_type="Adept Rune",
        category="Runes",
        exalted_value=6.34,
        divine_value=0.0324,
        chaos_value=1.0,
        change_7d=48.2,
        sparkline=[3.9, 4.1, 4.4, 4.8, 5.2, 5.9, 6.34],
    )
    bow = parse_item_text(SAMPLE_RARE_BOW)
    sword = parse_item_text(SAMPLE_LEVELING_SWORD)
    desec = parse_item_text(SAMPLE_DESECRATED_SWORD)
    ctx_bow = PriceCheckContext(
        item=bow,
        league="Conquerors of Wraeclast",
        rates=rates,
        filter_rows=matcher.build_filter_rows(bow),
        trade_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
        mode="trade_rare",
    )

    out_dir = ARTIFACT_DIR if ARTIFACT_DIR.exists() else tmp_path
    cfg = AppConfig(language="tr", account_name="Akin#1234")
    set_language("tr")
    dash = DashboardWindow(cfg)
    overlay = OverlayWindow()
    dock = IngameDockWidget(hotkey_label="F9")

    try:
        dash.set_leagues([{"id": "Conquerors of Wraeclast", "name": "Conquerors of Wraeclast"}], "Conquerors of Wraeclast")
        dash.set_rates_header(rates)
        dash.set_market_rows([rune_quote])
        dash.set_equipped_gear({"Silah (Ana El)": sword}, selected_slot="Silah (Ana El)")
        dash.set_upgrade_item_context(sword, [])
        plan = CraftAdvisor().build_craft_plan(desec, league="Conquerors of Wraeclast", quotes=[rune_quote], rates=rates)
        dash.set_craft_plan(plan)
        overlay.set_context(ctx_bow)

        emitted_langs: list[str] = []
        dash.language_changed.connect(emitted_langs.append)

        # Verify initial Turkish
        assert dash.tabs.count() == 11
        assert dash.tabs.tabText(0) == "Piyasa Gezgini"
        assert dash.tabs.tabText(4) == "RegEx"
        assert dash.tabs.tabText(5) == "Oturum"
        assert dash.tabs.tabText(6) == "Build"
        assert dash.tabs.tabText(7) == "Ascendancy"
        assert dash.tabs.tabText(10) == "Ayarlar"
        assert dock.btn_market.text() == "Piyasa"
        assert overlay.tab_price_btn.text() == "Fiyat"

        # Switch live to English
        en_idx = dash.lang_combo.findData("en")
        assert en_idx >= 0
        dash.lang_combo.setCurrentIndex(en_idx)
        overlay.retranslate_ui()
        dock.retranslate_ui()
        app.processEvents()
        app.processEvents()

        assert emitted_langs[-1] == "en"
        assert dash.tabs.tabText(0) == "Market Explorer"
        assert dash.tabs.tabText(4) == "RegEx"
        assert dash.tabs.tabText(5) == "Session"
        assert dash.tabs.tabText(6) == "Build"
        assert dash.tabs.tabText(7) == "Ascendancy"
        assert dash.tabs.tabText(10) == "Settings"
        assert dash.gear_list_table.item(0, 0).text() == "Weapon (Main)"
        assert dash.gear_list_table.item(0, 0).data(Qt.ItemDataRole.UserRole) == "Silah (Ana El)"
        assert dock.btn_market.text() == "Market"
        assert dock.btn_shop.text() == "Shop"
        assert overlay.tab_price_btn.text() == "Price"
        assert overlay.tab_quick_btn.text() == "Quick Search"

        dash.tabs.setCurrentIndex(10)
        dash.show()
        dock.show()
        dock.position_default()
        app.processEvents()
        app.processEvents()
        dash.grab().save(str(out_dir / "dashboard_en_preview.png"))
        dock.grab().save(str(out_dir / "ingame_dock_en_preview.png"))

        # Switch live to Simplified Chinese
        zh_idx = dash.lang_combo.findData("zh")
        assert zh_idx >= 0
        dash.lang_combo.setCurrentIndex(zh_idx)
        overlay.retranslate_ui()
        dock.retranslate_ui()
        app.processEvents()
        app.processEvents()

        assert emitted_langs[-1] == "zh"
        assert dash.tabs.tabText(0) == "市集浏览"
        assert dash.tabs.tabText(4) == "正则"
        assert dash.tabs.tabText(5) == "会话"
        assert dash.tabs.tabText(6) == "构筑"
        assert dash.tabs.tabText(7) == "升华"
        assert dash.tabs.tabText(10) == "设置"
        assert dash.gear_list_table.item(0, 0).text() == "主手武器"
        assert dash.gear_list_table.item(0, 0).data(Qt.ItemDataRole.UserRole) == "Silah (Ana El)"
        assert dock.btn_market.text() == "市集"
        assert dock.btn_craft.text() == "制作"
        assert overlay.tab_price_btn.text() == "查价"
        assert overlay.tab_quick_btn.text() == "快速搜索"

        dash.grab().save(str(out_dir / "dashboard_zh_preview.png"))
        dock.grab().save(str(out_dir / "ingame_dock_zh_preview.png"))

        # Switch back live to Turkish
        tr_idx = dash.lang_combo.findData("tr")
        dash.lang_combo.setCurrentIndex(tr_idx)
        overlay.retranslate_ui()
        dock.retranslate_ui()
        app.processEvents()
        assert dash.tabs.tabText(0) == "Piyasa Gezgini"
        assert dash.tabs.tabText(4) == "RegEx"
        assert dash.tabs.tabText(5) == "Oturum"
        assert dash.tabs.tabText(6) == "Build"
        assert dash.tabs.tabText(7) == "Ascendancy"
        assert dash.tabs.tabText(10) == "Ayarlar"
        assert dock.btn_market.text() == "Piyasa"
        assert overlay.tab_price_btn.text() == "Fiyat"
    finally:
        dash.close()
        overlay.close()
        dock.close()
        set_language("tr")


def test_ui_poe2db_fallback_source_display(tmp_path: Path) -> None:
    from poe2_exalt_overlay.i18n import set_language

    app = _get_app()
    fallback_rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_divine=211.0,
        exalted_per_chaos=6.74,
        currency_to_exalted={"exalted": 1.0, "divine": 211.0, "chaos": 6.74},
        source="poe2db.tw",
    )
    fallback_quote = EconomyQuote(
        name="Adept Rune",
        base_type="Adept Rune",
        category="Runes",
        exalted_value=10.1,
        divine_value=0.0479,
        chaos_value=1.5,
        change_7d=48.0,
        sparkline=[1.0, 8.0, 19.0],
        source="poe2db.tw",
    )
    rune = parse_item_text(SAMPLE_ADEPT_RUNE)
    ctx_rune = PriceCheckContext(
        item=rune,
        league="Conquerors of Wraeclast",
        rates=fallback_rates,
        economy_quote=fallback_quote,
        mode="economy",
    )

    dash = DashboardWindow(AppConfig(language="tr"))
    overlay = OverlayWindow()
    try:
        for lang, expected_ticker, expected_caption in (
            ("tr", "poe2db.tw (yedek) + Trade2", "poe2db.tw Piyasa Fiyatı"),
            ("en", "poe2db.tw (fallback) + Trade2", "poe2db.tw Market Price"),
            ("zh", "poe2db.tw (备用) + Trade2", "poe2db.tw 行情"),
        ):
            set_language(lang)
            dash.retranslate_ui()
            dash.set_rates_header(fallback_rates)
            overlay.retranslate_ui()
            overlay.set_context(ctx_rune)
            app.processEvents()
            assert expected_ticker in dash.ticker_lbl.text()
            assert expected_caption in overlay.hero_caption_lbl.text()
    finally:
        dash.close()
        overlay.close()
        set_language("tr")


def test_hover_item_preview_popup_and_trade_hideout_actions(tmp_path: Path) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QLabel, QPushButton
    from poe2_exalt_overlay.i18n import t
    from poe2_exalt_overlay.models import (
        ItemMod,
        ModOrigin,
        ParsedItem,
        UpgradeCandidate,
        WeaponStats,
    )
    from poe2_exalt_overlay.ui.item_preview_popup import ItemPreviewPopup

    app = _get_app()
    rates = CurrencyRates(
        league="Standard",
        exalted_per_divine=210.0,
        currency_to_exalted={"exalted": 1.0, "divine": 210.0},
    )

    rich_item = ParsedItem(
        raw_text="",
        item_class="Crossbows",
        rarity="Rare",
        name="Fate Weaver",
        base_type="Laminated Crossbow",
        item_level=82,
        corrupted=True,
        rune_sockets=2,
        req_level=75,
        req_str=92,
        req_dex=92,
        weapon=WeaponStats(phys_dps=594.9, ele_dps=110.0, total_dps=704.9, aps=1.75, crit_chance=5.8),
        display_properties=[
            ("Crossbow", []),
            ("Physical Damage", [("268-412", 1)]),
            ("Elemental Damage", [("18-45", 4), ("1-78", 6)]),
            ("Critical Hit Chance", [("5.80%", 1)]),
            ("Attacks per Second", [("1.75", 0)]),
        ],
        mods=[
            ItemMod(raw_text="Adds 1 to 50 Lightning Damage", clean_text="Adds 1 to 50 Lightning Damage", origin=ModOrigin.RUNE),
            ItemMod(raw_text="Grants Skill: Level 14 Parry", clean_text="Grants Skill: Level 14 Parry", origin=ModOrigin.IMPLICIT),
            ItemMod(raw_text="+140 to Accuracy Rating", clean_text="+140 to Accuracy Rating", origin=ModOrigin.FRACTURED, tier=4, affix_type="prefix"),
            ItemMod(raw_text="120% increased Physical Damage", clean_text="120% increased Physical Damage", origin=ModOrigin.EXPLICIT, tier=2, affix_type="prefix"),
            ItemMod(raw_text="+18% to Attack Speed", clean_text="+18% to Attack Speed", origin=ModOrigin.EXPLICIT, tier=1, affix_type="suffix"),
            ItemMod(raw_text="+35% to Fire Resistance", clean_text="+35% to Fire Resistance", origin=ModOrigin.DESECRATED, tier=3, affix_type="suffix"),
        ],
        note="~b/o 5 divine",
    )

    lst0 = TradeListing(
        listing_id="lst_ho_0",
        seller="WraeclastSmith#777",
        indexed="2026-12-17T10:00:00Z",
        age_text="3m",
        original_amount=5,
        original_currency="divine",
        exalted_value=1050.0,
        divine_value=5.0,
        sale_type="securable",
        gold_fee=350,
        item_name="Fate Weaver (Laminated Crossbow)",
        item_level=82,
        corrupted=True,
        seller_url="https://www.pathofexile.com/trade2/search/poe2/Standard/q1?account=WraeclastSmith%23777",
        parsed_item=rich_item,
        hideout_token="tok_ho_0",
        whisper_text="@WraeclastSmith Hi",
        note="~b/o 5 divine",
    )
    lst1 = TradeListing(
        listing_id="lst_wh_1",
        seller="WhisperSeller#111",
        indexed="2026-12-17T10:00:00Z",
        age_text="12m",
        original_amount=40,
        original_currency="exalted",
        exalted_value=40.0,
        divine_value=0.19,
        sale_type="whisper",
        item_name="Tempest Edge (Broad Sword)",
        item_level=50,
        seller_url="https://www.pathofexile.com/trade2/search/poe2/Standard/q2?account=WhisperSeller%23111",
        parsed_item=parse_item_text(SAMPLE_LEVELING_SWORD),
        whisper_text="@WhisperSeller Hi, would like to buy Tempest Edge for 40 exalted",
    )

    # 1. ItemPreviewPopup görsel & öznitelik doğrulaması
    popup = ItemPreviewPopup()
    popup.setStyleSheet(DARK_QSS)
    try:
        assert popup.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating) is True
        assert popup.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is True

        popup.show_for_listing(lst0, QRect(120, 120, 580, 32))
        app.processEvents()
        app.processEvents()

        all_txt = " ".join(lbl.text() for lbl in popup.findChildren(QLabel))
        for expected in ("Fate Weaver", "Laminated Crossbow", "P2", "S1", "P4", "S3", "Parry", "350", "WraeclastSmith#777"):
            assert expected in all_txt

        out_dir = ARTIFACT_DIR if ARTIFACT_DIR.exists() else tmp_path
        preview_img = out_dir / "item_preview_popup.png"
        popup.grab().save(str(preview_img))
        assert preview_img.exists() and preview_img.stat().st_size > 1500
    finally:
        popup.close()

    # 2. OverlayWindow 6 sütun + satır Trade ↗ / Hideout / Fısıltı + hover önizleme
    overlay = OverlayWindow()
    overlay.setStyleSheet(DARK_QSS)
    try:
        bow = parse_item_text(SAMPLE_RARE_BOW)
        ctx = PriceCheckContext(
            item=bow,
            league="Standard",
            rates=rates,
            filter_rows=[],
            trade_url="https://www.pathofexile.com/trade2/search/poe2/Standard/base",
            mode="trade_rare",
        )
        overlay.set_context(ctx)
        overlay.set_trade_result(
            TradeSearchResult(
                query_id="q_ov",
                total=2,
                trade_url=ctx.trade_url,
                listings=[lst0, lst1],
                unique_seller_count=2,
                min_exalted=40.0,
                median_exalted=545.0,
                max_exalted=1050.0,
                suggested_exalted=545.0,
            )
        )
        overlay.show()
        app.processEvents()
        assert overlay.listings_table.columnCount() == 6

        trade_urls: list[str] = []
        ho_reqs: list[TradeListing] = []
        overlay.open_trade_url_requested.connect(trade_urls.append)
        overlay.hideout_travel_requested.connect(ho_reqs.append)

        w0 = overlay.listings_table.cellWidget(0, 5)
        w1 = overlay.listings_table.cellWidget(1, 5)
        assert w0 is not None and w1 is not None

        t0 = w0.findChild(QPushButton, "RowTradeBtn")
        h0 = w0.findChild(QPushButton, "RowHideoutBtn")
        h1 = w1.findChild(QPushButton, "RowWhisperBtn")
        assert t0 is not None and h0 is not None and h1 is not None

        t0.click()
        h0.click()
        h1.click()
        app.processEvents()
        assert trade_urls == [lst0.seller_url]
        assert ho_reqs == [lst0, lst1]

        lst0.continue_token = "cont_xyz"
        overlay.show_action_feedback("In demand!", kind="warning", listing=lst0)
        assert h0.text() == t("overlay.btn.row_confirm")
        lst0.continue_token = ""
        overlay.show_action_feedback("Sent!", kind="success", listing=lst0)
        assert overlay.status_banner.objectName() == "SuccessBanner"
        assert h0.text() == t("overlay.btn.row_hideout")

        overlay._show_listing_preview(0)
        app.processEvents()
        assert overlay._preview_popup.isVisible() is True
        overlay._hide_item_preview()
        assert overlay._preview_popup.isVisible() is False
    finally:
        overlay.close()

    # 3. DashboardWindow Yükseltme 8 sütun + satır/alt butonlar + tab geçişinde önizleme gizleme
    dash = DashboardWindow(AppConfig(language="tr"))
    dash.setStyleSheet(DARK_QSS)
    try:
        dash.show()
        dash.open_upgrade_tab()
        assert dash.upg_results_table.columnCount() == 8

        cur_sword = parse_item_text(SAMPLE_LEVELING_SWORD)
        c0 = UpgradeCandidate(
            listing=lst0,
            item=rich_item,
            verdict="big_upgrade",
            primary_label="DPS",
            current_primary=170.0,
            candidate_primary=704.9,
            primary_gain_pct=314.6,
            score=314.6,
        )
        c1 = UpgradeCandidate(
            listing=lst1,
            item=cur_sword,
            verdict="sidegrade",
            primary_label="DPS",
            current_primary=170.0,
            candidate_primary=175.0,
            primary_gain_pct=2.9,
            score=2.9,
        )
        dash.set_upgrade_result(
            UpgradeSearchResult(
                current_item=cur_sword,
                league="Standard",
                query_id="q_upg",
                total=2,
                trade_url="https://www.pathofexile.com/trade2/search/poe2/Standard/upg",
                candidates=[c0, c1],
            )
        )
        app.processEvents()

        d_trade_urls: list[str] = []
        d_ho_reqs: list[TradeListing] = []
        dash.open_trade_url_requested.connect(d_trade_urls.append)
        dash.upgrade_hideout_requested.connect(d_ho_reqs.append)

        uw0 = dash.upg_results_table.cellWidget(0, 7)
        assert uw0 is not None
        ut0 = uw0.findChild(QPushButton, "RowTradeBtn")
        uh0 = uw0.findChild(QPushButton, "RowHideoutBtn")
        assert ut0 is not None and uh0 is not None

        ut0.click()
        uh0.click()
        dash.upg_hideout_btn.click()
        app.processEvents()
        assert d_trade_urls == [lst0.seller_url]
        assert d_ho_reqs == [lst0, lst0]

        dash.set_upgrade_action_feedback("Hideout sent!", kind="success", listing=lst0)
        assert dash.upg_status_banner.objectName() == "SuccessBanner"

        dash._show_upgrade_preview(0)
        app.processEvents()
        assert dash._upg_preview_popup.isVisible() is True
        dash.tabs.setCurrentIndex(0)
        app.processEvents()
        assert dash._upg_preview_popup.isVisible() is False
    finally:
        dash.close()


def test_overlay_card_resize_splitter_persist_and_reset(tmp_path: Path) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    app = _get_app()
    matcher = StatMatcher(cache_dir=tmp_path)
    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_divine=200.0,
        exalted_per_chaos=6.0,
        currency_to_exalted={"exalted": 1.0, "divine": 200.0, "chaos": 6.0},
    )

    bow = parse_item_text(SAMPLE_RARE_BOW)
    rows = matcher.build_filter_rows(bow, min_roll_ratio=0.85)
    payload = matcher.build_trade_query(bow, rows)
    ctx_rare = PriceCheckContext(
        item=bow,
        league="Conquerors of Wraeclast",
        rates=rates,
        filter_rows=rows,
        trade_url=build_trade_site_url("Conquerors of Wraeclast", payload),
        mode="trade_rare",
    )
    trade_res = TradeSearchResult(
        query_id="OV_RESIZE_1",
        total=10,
        trade_url=ctx_rare.trade_url,
        listings=[
            TradeListing(
                listing_id="r1",
                seller="MerchantAlpha#1111",
                indexed="",
                age_text="12dk",
                original_amount=15,
                original_currency="exalted",
                exalted_value=15.0,
                divine_value=0.075,
                sale_type="securable",
            ),
            TradeListing(
                listing_id="r2",
                seller="MerchantBeta#2222",
                indexed="",
                age_text="1sa",
                original_amount=22,
                original_currency="exalted",
                exalted_value=22.0,
                divine_value=0.11,
                sale_type="whisper",
            ),
        ],
        unique_seller_count=2,
        min_exalted=15.0,
        median_exalted=18.5,
        max_exalted=22.0,
        suggested_exalted=19.0,
    )

    overlay = OverlayWindow()
    emitted: list[dict] = []
    overlay.layout_changed.connect(emitted.append)
    try:
        # 1. Kart sabit genişlikte olmamalı; tablolar sürüklenebilir olmalı
        assert overlay.minimumWidth() == OverlayWindow._MIN_WIDTH == 480
        assert overlay.maximumWidth() >= 760
        for tbl in (overlay.listings_table, overlay.quick_table, overlay.unid_table):
            hdr = tbl.horizontalHeader()
            for c in range(tbl.columnCount()):
                assert hdr.sectionResizeMode(c) == QHeaderView.ResizeMode.Interactive

        overlay.set_context(ctx_rare)
        overlay.set_trade_result(trade_res)
        overlay.show()
        app.processEvents()
        app.processEvents()

        # 2. Kenar ve köşe hit-test doğrulaması
        w, h = overlay.width(), overlay.height()
        assert overlay._hit_test_edges(QPoint(2, h // 2)) == OverlayWindow._EDGE_LEFT
        assert overlay._hit_test_edges(QPoint(w - 2, h // 2)) == OverlayWindow._EDGE_RIGHT
        assert overlay._hit_test_edges(QPoint(w // 2, 2)) == OverlayWindow._EDGE_TOP
        assert overlay._hit_test_edges(QPoint(w // 2, h - 2)) == OverlayWindow._EDGE_BOTTOM
        assert overlay._hit_test_edges(QPoint(w - 2, h - 2)) == (
            OverlayWindow._EDGE_RIGHT | OverlayWindow._EDGE_BOTTOM
        )
        assert overlay._hit_test_edges(QPoint(w // 2, h // 2)) == 0

        # 3. Kart boyutunu, iç splitter oranını ve tablo sütun genişliğini değiştir
        avail = QGuiApplication.primaryScreen().availableGeometry()
        target_w = min(760, max(540, avail.width() - 32))
        target_h = min(740, max(560, avail.height() - 32))
        overlay.resize(target_w, target_h)
        app.processEvents()

        sp_total = max(280, sum(overlay.content_splitter.sizes()))
        want_flt = max(150, int(sp_total * 0.56))
        want_lst = max(130, sp_total - want_flt)
        overlay.content_splitter.setSizes([want_flt, want_lst])
        overlay.listings_table.setColumnWidth(4, 240)
        app.processEvents()

        expected_flt, expected_lst = overlay.content_splitter.sizes()
        overlay.flush_ui_layout()
        assert emitted and emitted[-1]["width"] == target_w
        assert emitted[-1]["filter_height"] == expected_flt
        assert emitted[-1]["listings_height"] == expected_lst
        assert emitted[-1]["tables"]["listings"][4] == 240

        # 4. Diske kaydet, yeniden yükle ve yeni OverlayWindow üzerinde geri yükle
        cfg_path = tmp_path / "overlay_layout_cfg.json"
        cfg = AppConfig(ui_layout={"overlay": emitted[-1]})
        cfg.save(cfg_path)
        reloaded = AppConfig.load(cfg_path)
        assert reloaded.ui_layout.get("overlay", {}).get("width") == target_w

        overlay2 = OverlayWindow()
        overlay2.apply_ui_layout(reloaded.ui_layout.get("overlay"))
        overlay2.set_context(ctx_rare)
        overlay2.set_trade_result(trade_res)
        overlay2.show()
        app.processEvents()
        app.processEvents()

        assert overlay2.width() == target_w
        restored_flt, restored_lst = overlay2.content_splitter.sizes()
        assert abs(restored_flt - expected_flt) <= 16
        assert abs(restored_lst - expected_lst) <= 16
        assert overlay2.listings_table.columnWidth(4) == 240

        # 5. Economy modu kullanıcının genişliğini korumalı ama yüksekliği kompakt bırakmalı
        rune = parse_item_text(SAMPLE_ADEPT_RUNE)
        rune_quote = EconomyQuote(
            name="Adept Rune",
            base_type="Adept Rune",
            category="Runes",
            exalted_value=6.34,
            divine_value=0.032,
            chaos_value=1.0,
            change_7d=12.5,
            sparkline=[5.0, 5.5, 6.0, 6.34],
        )
        ctx_eco = PriceCheckContext(
            item=rune,
            league="Conquerors of Wraeclast",
            rates=rates,
            economy_quote=rune_quote,
            trade_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
            mode="economy",
        )
        overlay2.set_context(ctx_eco)
        app.processEvents()
        assert overlay2.width() == target_w
        assert overlay2.height() < 340

        # 6. Sıfırlama (↺) tüm değerleri varsayılana döndürmeli
        reset_payloads: list[dict] = []
        overlay2.layout_changed.connect(reset_payloads.append)
        overlay2.set_context(ctx_rare)
        overlay2.set_trade_result(trade_res)
        overlay2.reset_ui_layout()
        app.processEvents()

        assert reset_payloads and reset_payloads[-1] == {}
        assert overlay2.width() == OverlayWindow._DEFAULT_WIDTH
        assert overlay2.listings_table.columnWidth(4) == OverlayWindow._DEFAULT_TABLE_WIDTHS["listings"][4]
        assert overlay2.reset_layout_btn.text() == "✓"

        # 7. DashboardWindow.capture_ui_layout overlay ayarını korumalı
        dash = DashboardWindow(reloaded)
        assert dash.capture_ui_layout().get("overlay", {}).get("width") == target_w
        dash.close()
        overlay2.close()
    finally:
        overlay.close()


def test_upgrade_paperdoll_and_custom_affix_studio(tmp_path: Path) -> None:
    from poe2_exalt_overlay.i18n import t
    from poe2_exalt_overlay.models import (
        ParsedItem,
        TradeFilterRow,
        TradeListing,
        UpgradeCandidate,
        UpgradeSearchOptions,
        UpgradeSearchResult,
    )

    app = _get_app()
    cfg = AppConfig()
    dash = DashboardWindow(cfg)
    matcher = StatMatcher(cache_dir=tmp_path)
    dash.set_stat_catalog_provider(matcher)

    sword = parse_item_text(SAMPLE_LEVELING_SWORD)
    armour = parse_item_text(SAMPLE_RARE_BODY_ARMOUR)
    helm = parse_item_text(
        "Item Class: Helmets\nRarity: Rare\nCrown of Iron\nSoldier Greathelm\n--------\n"
        "Armour: 240\nRequires:\nLevel: 32\n--------\n+54 to maximum Life\n+22% to Fire Resistance\n"
    )
    ring = parse_item_text(
        "Item Class: Rings\nRarity: Rare\nStorm Coil\nRuby Ring\n--------\n"
        "Requires:\nLevel: 28\n--------\n+42 to maximum Life\n+28% to Cold Resistance\n"
    )
    belt = parse_item_text(
        "Item Class: Belts\nRarity: Rare\nHeavy Binding\nPlate Belt\n--------\n"
        "Requires:\nLevel: 34\n--------\n+68 to maximum Life\n+20% to Lightning Resistance\n"
    )
    life_flask = parse_item_text(
        "Item Class: Life Flasks\nRarity: Magic\nSapping Giant Life Flask\nGiant Life Flask\n--------\n"
        "Recovers 140 Life over 3 Seconds\n"
    )

    try:
        dash.set_equipped_gear(
            {
                "Silah (Ana El)": sword,
                "Zırh": armour,
                "Kask": helm,
                "Yüzük 1": ring,
                "Kemer": belt,
                "Can Şişesi": life_flask,
            },
            selected_slot="Silah (Ana El)",
        )
        dash.show()
        dash.open_upgrade_tab()
        app.processEvents()
        app.processEvents()

        # 1. Paperdoll Set I / II geçişi ve hover önizleme
        dash.paperdoll.set_weapon_set(2)
        app.processEvents()
        assert dash.paperdoll.weapon_set() == 2
        assert dash.paperdoll.slot_rect("Silah II (Ana El)").isValid()
        dash.paperdoll.set_weapon_set(1)
        assert dash.paperdoll.weapon_set() == 1

        dash._on_paperdoll_hover_entered("Zırh", dash.paperdoll.slot_global_rect("Zırh"))
        app.processEvents()
        assert dash._upg_preview_popup.isVisible() is True
        assert t("preview.equipped_tag") in dash._upg_preview_popup.price_lbl.text()
        dash._hide_upgrade_preview()

        # Liste <-> Ekipman görünüm geçişi
        dash.upg_view_list_btn.click()
        app.processEvents()
        assert dash.gear_view_stack.currentIndex() == 1
        dash.upg_view_doll_btn.click()
        app.processEvents()
        assert dash.gear_view_stack.currentIndex() == 0

        # 2. Boş slot tıklaması Custom moda geçirmeli
        dash._on_paperdoll_slot_selected("Eldiven")
        app.processEvents()
        assert dash._upgrade_mode == "custom"
        assert dash.upg_builder_bar.isVisible() is True

        # 3. Silah 1 için pDPS > 100, Attack Speed > 12%, Max Lv <= 45 özel araması
        dash._on_paperdoll_slot_selected("Silah (Ana El)")
        dash.set_upgrade_mode("custom")
        cls_idx = dash.upg_class_combo.findData("Two Hand Swords")
        assert cls_idx >= 0
        dash.upg_class_combo.setCurrentIndex(cls_idx)
        dash.upg_max_lvl_spin.setValue(45)
        dash.upg_budget_spin.setValue(5.0)
        app.processEvents()

        from PySide6.QtWidgets import QStyle, QStyleOptionSpinBox

        for sp in (dash.upg_budget_spin, dash.upg_max_lvl_spin):
            opt = QStyleOptionSpinBox()
            sp.initStyleOption(opt)
            st = sp.style()
            dr = st.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, QStyle.SubControl.SC_SpinBoxDown, sp)
            ur = st.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, QStyle.SubControl.SC_SpinBoxUp, sp)
            assert dr.isValid() and ur.isValid()
            assert dr.right() < ur.left()

        lvl_opt = QStyleOptionSpinBox()
        dash.upg_max_lvl_spin.initStyleOption(lvl_opt)
        lvl_st = dash.upg_max_lvl_spin.style()
        lvl_down = lvl_st.subControlRect(
            QStyle.ComplexControl.CC_SpinBox,
            lvl_opt,
            QStyle.SubControl.SC_SpinBoxDown,
            dash.upg_max_lvl_spin,
        )
        lvl_up = lvl_st.subControlRect(
            QStyle.ComplexControl.CC_SpinBox,
            lvl_opt,
            QStyle.SubControl.SC_SpinBoxUp,
            dash.upg_max_lvl_spin,
        )
        QTest.mouseClick(dash.upg_max_lvl_spin, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, lvl_up.center())
        assert dash.upg_max_lvl_spin.value() == 46
        QTest.mouseClick(dash.upg_max_lvl_spin, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, lvl_down.center())
        assert dash.upg_max_lvl_spin.value() == 45

        rare_idx = dash.upg_rarity_combo.findData("rare")
        assert rare_idx >= 0
        dash.upg_rarity_combo.setCurrentIndex(rare_idx)

        dash._on_quick_chip_clicked("pdps", "kind", "Phys DPS")
        assert len(dash._custom_filter_widgets) == 1
        assert dash._custom_filter_widgets[0].min_edit is not None
        dash._custom_filter_widgets[0].min_edit.setText("100")

        dash.upg_mod_picker_combo.setEditText("saldırı hızı")
        dash._on_mod_picker_text_edited("saldırı hızı")
        dash.upg_mod_min_edit.setText("12")
        dash._on_add_custom_mod_clicked()

        rows = dash.custom_filter_rows()
        assert len(rows) == 2
        assert rows[0].filter_kind == "pdps" and rows[0].min_val == 100.0
        assert rows[1].stat_id == "explicit.stat_210067635" and rows[1].min_val == 12.0

        emitted: list[tuple] = []
        dash.upgrade_custom_search_requested.connect(lambda cls, rws, opts: emitted.append((cls, rws, opts)))
        dash.upg_search_btn.click()
        app.processEvents()

        assert len(emitted) == 1
        em_cls, em_rows, em_opts = emitted[0]
        assert em_cls == "Two Hand Swords"
        assert len(em_rows) == 2
        assert em_opts.max_level == 45
        assert em_opts.rarity_filter == "rare"
        assert em_opts.search_mode == "custom"

        # 4. Özel Arama sonuç tablosu ve ekran görüntüsü yakalama
        cand1_item = parse_item_text(
            "Item Class: Two Hand Swords\nRarity: Rare\nStorm Reaver\nFlourished Longsword\n--------\n"
            "Physical Damage: 90-130 (augmented)\nAttacks per Second: 1.48 (augmented)\nRequires:\nLevel: 44\n--------\n"
            "110% increased Physical Damage\n18% increased Attack Speed\n+42 to Strength\n"
        )
        cand2_item = parse_item_text(
            "Item Class: Two Hand Swords\nRarity: Rare\nBlood Cleaver\nBroad Greatsword\n--------\n"
            "Physical Damage: 75-110 (augmented)\nAttacks per Second: 1.42 (augmented)\nRequires:\nLevel: 41\n--------\n"
            "86% increased Physical Damage\n14% increased Attack Speed\n"
        )
        custom_res = UpgradeSearchResult(
            current_item=ParsedItem(raw_text="", item_class="Two Hand Swords", rarity="Rare"),
            league="Conquerors of Wraeclast",
            query_id="Q_CUSTOM_UI",
            total=14,
            trade_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast/Q_CUSTOM_UI",
            candidates=[
                UpgradeCandidate(
                    listing=TradeListing(
                        listing_id="cu1",
                        seller="BladeForge",
                        indexed="2026-12-17T10:00:00Z",
                        age_text="5dk",
                        original_amount=4.0,
                        original_currency="exalted",
                        exalted_value=4.0,
                        divine_value=0.018,
                        item_name="Storm Reaver Flourished Longsword",
                        item_level=45,
                        parsed_item=cand1_item,
                        seller_url="https://www.pathofexile.com/trade2/search/poe2/Q_CUSTOM_UI",
                    ),
                    item=cand1_item,
                    primary_label=t("upg.metric.pdps"),
                    current_primary=0.0,
                    candidate_primary=162.8,
                    primary_gain_pct=None,
                    score=162.8,
                    pros=["110% increased Physical Damage", "18% increased Attack Speed", "+42 to Strength"],
                    cons=[],
                    verdict="upgrade",
                    verdict_label="Rare",
                ),
                UpgradeCandidate(
                    listing=TradeListing(
                        listing_id="cu2",
                        seller="SteelTrader",
                        indexed="2026-12-17T10:05:00Z",
                        age_text="12dk",
                        original_amount=2.5,
                        original_currency="exalted",
                        exalted_value=2.5,
                        divine_value=0.011,
                        item_name="Blood Cleaver Broad Greatsword",
                        item_level=42,
                        parsed_item=cand2_item,
                        seller_url="https://www.pathofexile.com/trade2/search/poe2/Q_CUSTOM_UI",
                    ),
                    item=cand2_item,
                    primary_label=t("upg.metric.pdps"),
                    current_primary=0.0,
                    candidate_primary=131.4,
                    primary_gain_pct=None,
                    score=131.4,
                    pros=["86% increased Physical Damage", "14% increased Attack Speed"],
                    cons=[],
                    verdict="upgrade",
                    verdict_label="Rare",
                ),
            ],
        )
        dash.set_upgrade_result(custom_res)
        app.processEvents()
        app.processEvents()

        assert dash.upg_results_table.rowCount() == 2
        assert dash.upg_results_table.horizontalHeaderItem(1).text() == t("dash.upg.col.match_type")
        assert dash.upg_results_table.horizontalHeaderItem(4).text() == t("dash.upg.col.mods_summary")

        out_dir = Path("/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/ca523889-718d-48fe-929e-f06a9b1f1e25")
        if out_dir.exists():
            dash.grab().save(str(out_dir / "upgrade_custom_mode_preview.png"))
    finally:
        dash.close()


def test_whats_new_update_dialogs_and_settings_tab(tmp_path: Path) -> None:
    from poe2_exalt_overlay import __version__
    from poe2_exalt_overlay.changelog import render_markdown_release_notes
    from poe2_exalt_overlay.i18n import t
    from poe2_exalt_overlay.ui.update_dialogs import UpdateAvailableDialog, WhatsNewDialog
    from poe2_exalt_overlay.updater import UpdateInfo

    app = _get_app()
    cfg = AppConfig(auto_check_updates=True, show_whats_new=True, last_seen_version="1.8.1")
    dash = DashboardWindow(cfg)
    wn = WhatsNewDialog(current_version=__version__, updated_from="1.8.1", show_on_update=True)
    upd_info = UpdateInfo(
        current_version="1.8.1",
        latest_version=__version__,
        tag_name=f"v{__version__}",
        title=f"PoE2 Exalt Overlay v{__version__}",
        notes_markdown=render_markdown_release_notes(__version__),
        published_at="2026-12-19",
        release_url=f"https://github.com/akinba/poe2-exalt-overlay/releases/tag/v{__version__}",
        asset_name="PoE2-Exalt-Overlay-Setup.exe",
        asset_url="https://example.com/PoE2-Exalt-Overlay-Setup.exe",
        asset_size=48 * 1024 * 1024,
        asset_kind="setup",
        expected_sha256="a" * 64,
        is_update_available=True,
    )
    upd_dlg = UpdateAvailableDialog(upd_info)
    try:
        # 1. What's New dialog with post-update banner
        wn.show()
        app.processEvents()
        assert wn.updated_banner.isVisible() is True
        assert f"v{__version__}" in wn.browser.toPlainText()
        dismissed_vals: list[bool] = []
        wn.dismissed.connect(dismissed_vals.append)
        wn.show_chk.setChecked(True)
        if ARTIFACT_DIR.exists():
            wn.grab().save(str(ARTIFACT_DIR / "whats_new_preview.png"))
        wn.ok_btn.click()
        assert dismissed_vals == [True]

        # 2. Update Available dialog with SHA-256 badge & progress
        upd_dlg.show()
        upd_dlg.set_progress(24 * 1024 * 1024, 48 * 1024 * 1024)
        app.processEvents()
        assert upd_dlg.progress_bar.value() == 50
        from PySide6.QtWidgets import QLabel

        assert any("SHA-256" in lbl.text() for lbl in upd_dlg.findChildren(QLabel))
        if ARTIFACT_DIR.exists():
            upd_dlg.grab().save(str(ARTIFACT_DIR / "update_dialog_preview.png"))

        # 3. Settings tab update controls
        dash.load_config_into_ui(cfg)
        dash.tabs.setCurrentIndex(dash.tabs.count() - 1)
        dash.set_update_status(t("dash.set.upd_up_to_date", ver=__version__), color="#6EE7A8")
        dash.show()
        app.processEvents()
        assert dash.auto_update_chk.isChecked() is True
        assert dash.show_whats_new_chk.isChecked() is True
        assert f"v{__version__}" in dash.ver_badge_lbl.text()
        if ARTIFACT_DIR.exists():
            dash.grab().save(str(ARTIFACT_DIR / "settings_tab_preview.png"))

        # Emitted settings payload includes new fields
        saved_payloads: list[dict] = []
        dash.settings_saved.connect(saved_payloads.append)
        dash.auto_update_chk.setChecked(False)
        dash._save_settings()
        assert saved_payloads[-1]["auto_check_updates"] is False
        assert saved_payloads[-1]["show_whats_new"] is True
    finally:
        wn.close()
        upd_dlg.close()
        dash.close()


def test_overlay_comparison_toggle_buttons(tmp_path: Path) -> None:
    from poe2_exalt_overlay.models import TradeFilterRow
    from poe2_exalt_overlay.ui.overlay_window import _FilterRowWidget, compute_comparison_bounds

    # 1. Pure bounds logic across all 6 states (int + float)
    assert compute_comparison_bounds(10, False, True, True, is_float=False) == (10.0, None, "≥")
    assert compute_comparison_bounds(10, False, False, True, is_float=False) == (11.0, None, ">")
    assert compute_comparison_bounds(10, False, True, False, is_float=False) == (10.0, 10.0, "=")
    assert compute_comparison_bounds(10, True, True, False, is_float=False) == (None, 10.0, "≤")
    assert compute_comparison_bounds(10, True, False, False, is_float=False) == (None, 9.0, "<")
    assert compute_comparison_bounds(10, False, False, False, is_float=False) == (None, None, "")
    assert compute_comparison_bounds(8.5, True, False, False, is_float=True) == (None, 8.4, "<")
    assert compute_comparison_bounds(8.5, False, False, True, is_float=True) == (8.6, None, ">")

    app = _get_app()
    row = TradeFilterRow(
        label="+10 to Cold Resistance",
        stat_id="explicit.stat_4220027924",
        value=10.0,
        min_val=10.0,
        max_val=None,
        enabled=True,
    )
    widget = _FilterRowWidget(row)
    assert widget.cmp_toggle is not None
    assert widget.min_spin is not None

    # Default: >= 10
    assert (widget.cmp_toggle.use_lt, widget.cmp_toggle.use_eq, widget.cmp_toggle.use_gt) == (False, True, True)
    assert (row.min_val, row.max_val) == (10.0, None)
    assert widget.min_spin.prefix() == "≥"

    # Click '<' -> <= 10 (gt turned off automatically)
    widget.cmp_toggle.btn_lt.click()
    assert (widget.cmp_toggle.use_lt, widget.cmp_toggle.use_eq, widget.cmp_toggle.use_gt) == (True, True, False)
    assert (row.min_val, row.max_val) == (None, 10.0)
    assert widget.min_spin.prefix() == "≤"

    matcher = StatMatcher(cache_dir=tmp_path)
    bow = parse_item_text(SAMPLE_RARE_BOW)
    q_le = matcher.build_trade_query(bow, [row], instant_only=True, match_all=True)
    assert q_le["query"]["stats"][0]["filters"][0]["value"] == {"max": 10.0}

    # Click '=' off -> strictly < 10 (max 9)
    widget.cmp_toggle.btn_eq.click()
    assert (widget.cmp_toggle.use_lt, widget.cmp_toggle.use_eq, widget.cmp_toggle.use_gt) == (True, False, False)
    assert (row.min_val, row.max_val) == (None, 9.0)
    assert widget.min_spin.prefix() == "<"
    q_lt = matcher.build_trade_query(bow, [row], instant_only=True, match_all=True)
    assert q_lt["query"]["stats"][0]["filters"][0]["value"] == {"max": 9.0}

    # Click '<' again -> neither '<' nor '>' nor '=' (unbounded / any value)
    widget.cmp_toggle.btn_lt.click()
    assert (widget.cmp_toggle.use_lt, widget.cmp_toggle.use_eq, widget.cmp_toggle.use_gt) == (False, False, False)
    assert (row.min_val, row.max_val) == (None, None)
    assert widget.min_spin.prefix() == ""
    q_any = matcher.build_trade_query(bow, [row], instant_only=True, match_all=True)
    assert "value" not in q_any["query"]["stats"][0]["filters"][0]

    # Click '>' -> strictly > 10 (min 11)
    widget.cmp_toggle.btn_gt.click()
    assert (row.min_val, row.max_val) == (11.0, None)
    assert widget.min_spin.prefix() == ">"

    # Click '=' on -> >= 10, then click '>' off -> exact = 10
    widget.cmp_toggle.btn_eq.click()
    assert (row.min_val, row.max_val) == (10.0, None)
    assert widget.min_spin.prefix() == "≥"
    widget.cmp_toggle.btn_gt.click()
    assert (row.min_val, row.max_val) == (10.0, 10.0)
    assert widget.min_spin.prefix() == "="
    q_eq = matcher.build_trade_query(bow, [row], instant_only=True, match_all=True)
    assert q_eq["query"]["stats"][0]["filters"][0]["value"] == {"min": 10.0, "max": 10.0}

    # Visual capture of full overlay window with comparison buttons
    overlay = OverlayWindow()
    armour = parse_item_text(SAMPLE_RARE_BODY_ARMOUR)
    rows = matcher.build_filter_rows(armour)
    ctx = PriceCheckContext(
        item=armour,
        league="Conquerors of Wraeclast",
        rates=CurrencyRates(league="Conquerors of Wraeclast", exalted_per_divine=195.8, exalted_per_chaos=6.35),
        filter_rows=rows,
        trade_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast",
        mode="trade_rare",
    )
    overlay.set_context(ctx)
    overlay.show()
    cmp_widgets = [rw for rw in overlay._filter_widgets if rw.cmp_toggle is not None]
    assert len(cmp_widgets) >= 3
    cmp_widgets[0].cmp_toggle.btn_lt.click()  # <=
    cmp_widgets[1].cmp_toggle.btn_gt.click()  # =
    cmp_widgets[2].cmp_toggle.btn_eq.click()  # >
    app.processEvents()
    app.processEvents()
    if ARTIFACT_DIR.exists():
        overlay.grab().save(str(ARTIFACT_DIR / "overlay_cmp_buttons_preview.png"))
    overlay.close()
    widget.close()


def test_overlay_position_persist_clamp_and_reset() -> None:
    from PySide6.QtCore import QEvent, QPoint, QPointF
    from PySide6.QtGui import QGuiApplication, QMouseEvent

    app = _get_app()
    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    avail = screen.availableGeometry()

    overlay = OverlayWindow()
    assert overlay._pref_pos is None
    assert "pos" not in overlay.capture_ui_layout()

    saved_events: list[dict] = []
    overlay.layout_changed.connect(saved_events.append)

    # Dragging the header records the new window position and saves it
    target_x = avail.left() + 40
    target_y = avail.top() + 24
    overlay.move(target_x, target_y)
    overlay.show()
    app.processEvents()
    overlay._drag_offset = QPoint(10, 10)
    release_ev = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(20.0, 20.0),
        QPointF(float(target_x + 20), float(target_y + 20)),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    overlay.mouseReleaseEvent(release_ev)
    assert overlay._drag_offset is None
    assert overlay._pref_pos == (overlay.x(), overlay.y())
    drag_saved = overlay.capture_ui_layout()
    assert drag_saved["pos"] == [overlay.x(), overlay.y()]

    # Resizing from left or top edge updates the saved origin too
    edge_x = avail.left() + 60
    edge_y = avail.top() + 30
    overlay.move(edge_x, edge_y)
    overlay._resize_edges = OverlayWindow._EDGE_LEFT
    overlay._end_edge_resize()
    assert overlay._pref_pos == (overlay.x(), overlay.y())
    overlay.close()

    # Flush should have emitted the saved layout with "pos"
    assert saved_events and "pos" in saved_events[-1]

    # A new OverlayWindow restores the saved position instead of jumping to cursor
    restored = OverlayWindow()
    restored.apply_ui_layout({"pos": [target_x, target_y]})
    assert restored._pref_pos == (target_x, target_y)
    restored.show_near_cursor((avail.center().x(), avail.center().y()))
    app.processEvents()
    expected_x = max(avail.left() + 8, min(target_x, avail.right() - restored.width() - 8))
    expected_y = max(avail.top() + 8, min(target_y, avail.bottom() - restored.height() - 8))
    assert (restored.x(), restored.y()) == (expected_x, expected_y)
    restored.close()

    # Off-screen saved position (e.g. disconnected monitor) clamps safely inside primary screen
    clamped = OverlayWindow()
    clamped.apply_ui_layout({"pos": [99999, 99999]})
    clamped.show_near_cursor(None)
    app.processEvents()
    assert avail.left() <= clamped.x() <= avail.right()
    assert avail.top() <= clamped.y() <= avail.bottom()

    # Reset layout clears saved position
    clamped.reset_ui_layout()
    assert clamped._pref_pos is None
    assert "pos" not in clamped.capture_ui_layout()

    # Invalid pos payload is ignored safely
    clamped.apply_ui_layout({"pos": ["bad", "val"]})
    assert clamped._pref_pos is None
    clamped.apply_ui_layout({"pos": [123]})
    assert clamped._pref_pos is None
    clamped.close()


def test_upgrade_custom_armour_sort_chips_and_validation() -> None:
    from poe2_exalt_overlay.i18n import set_language
    from poe2_exalt_overlay.models import ParsedItem

    app = _get_app()
    set_language("tr")
    cfg = AppConfig(language="tr", character_level=0)
    dash = DashboardWindow(cfg)
    dash.show()
    dash.open_upgrade_tab()
    dash.set_upgrade_mode("custom")
    app.processEvents()

    # Dashboard fits comfortably on 1280x720 laptops with Windows taskbar
    assert dash.minimumSizeHint().height() <= 660

    # Selecting weapon pdps_desc, then switching to Body Armours must NOT retain pdps_desc
    dash._on_paperdoll_slot_selected("Silah (Ana El)")
    pdps_idx = dash.upg_sort_combo.findData("pdps_desc")
    assert pdps_idx >= 0
    dash.upg_sort_combo.setCurrentIndex(pdps_idx)
    dash._on_paperdoll_slot_selected("Zırh")
    app.processEvents()

    assert dash.upg_class_combo.currentText() == "Gövde Zırhları"
    assert dash.upg_sort_combo.currentData() == "price_asc"
    sort_codes = [dash.upg_sort_combo.itemData(i) for i in range(dash.upg_sort_combo.count())]
    assert "pdps_desc" not in sort_codes and "dps_desc" not in sort_codes
    assert "best_in_budget" not in sort_codes

    # TR quick chips are localized and map to valid Trade2 keys ("ar", "ev"), never "armour"/"evasion"
    chips = [
        dash.upg_quick_chips_layout.itemAt(i).widget().text()
        for i in range(dash.upg_quick_chips_layout.count())
        if dash.upg_quick_chips_layout.itemAt(i).widget() is not None
    ]
    assert "+ Zırh" in chips and "+ Kaçınma" in chips and "+ Enerji Kalkanı" in chips
    assert "+ Armour" not in chips and "+ Evasion" not in chips

    dash.clear_custom_filters()
    dash._on_quick_chip_clicked("ar", "kind", "+ Zırh")
    dash._on_quick_chip_clicked("ev", "kind", "+ Kaçınma")
    assert [fw.row.filter_kind for fw in dash._custom_filter_widgets] == ["ar", "ev"]
    assert dash._custom_filter_widgets[0].row.label == "[STAT] Toplam Zırh"

    # Retranslate updates [STAT] filter row labels too
    set_language("en")
    dash.retranslate_ui()
    app.processEvents()
    assert dash._custom_filter_widgets[0].text_lbl.text() == "[STAT] Total Armour"
    assert dash._custom_filter_widgets[1].text_lbl.text() == "[STAT] Total Evasion"
    set_language("tr")
    dash.retranslate_ui()
    app.processEvents()

    # Max Lv change in Upgrade Finder does NOT silently mutate Settings char_level_spin
    dash.upg_max_lvl_spin.setValue(70)
    assert dash.char_level_spin.value() == 0

    # min > max blocks custom search with warning banner
    emitted: list[tuple] = []
    dash.upgrade_custom_search_requested.connect(lambda c, r, o: emitted.append((c, r, o)))
    dash._custom_filter_widgets[0].min_edit.setText("600")
    dash._custom_filter_widgets[0].max_edit.setText("200")
    dash._custom_filter_widgets[0]._on_changed()
    dash._on_upgrade_search_clicked()
    assert not emitted
    assert "600" in dash.upg_status_lbl.text() and "200" in dash.upg_status_lbl.text()

    # Valid min=600 emits ar (never armour) and non-DPS sort
    dash._custom_filter_widgets[0].max_edit.setText("")
    dash._custom_filter_widgets[0]._on_changed()
    dash._on_upgrade_search_clicked()
    assert len(emitted) == 1
    assert emitted[0][1][0].filter_kind == "ar"
    assert emitted[0][2].sort_mode == "price_asc"

    # HTTP 400 Invalid filter error appends recovery hint and label is selectable
    dash.set_upgrade_result(
        UpgradeSearchResult(
            current_item=ParsedItem(raw_text="", item_class="Body Armours", rarity="Rare"),
            league="Test",
            query_id="",
            total=0,
            trade_url="",
            error="Trade2 arama hatası (HTTP 400): Invalid filter: armour",
        )
    )
    assert "armour" in dash.upg_status_lbl.text()
    assert "İpucu:" in dash.upg_status_lbl.text()
    assert bool(dash.upg_status_lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)

    # Flasks/Charms omit inapplicable weapon/armour quick chips
    dash._on_paperdoll_slot_selected("Can Şişesi")
    flask_chips = [
        dash.upg_quick_chips_layout.itemAt(i).widget()
        for i in range(dash.upg_quick_chips_layout.count())
        if dash.upg_quick_chips_layout.itemAt(i).widget() is not None
    ]
    assert flask_chips == []

    # Invalid custom mod warns instead of silent no-op
    dash.set_upgrade_status("", kind="warning")
    dash.upg_mod_picker_combo.setEditText("nonexistent affix xyz")
    dash._on_add_custom_mod_clicked()
    assert "nonexistent affix xyz" in dash.upg_status_lbl.text()

    # Dashboard reset preserves dock_pos and overlay keys when present
    dash.config.ui_layout = {"dock_pos": [123, 45], "overlay": {"width": 700}}
    reset_events: list[dict] = []
    dash.layout_changed.connect(reset_events.append)
    dash.reset_ui_layout()
    assert reset_events[-1] == {"dock_pos": [123, 45], "overlay": {"width": 700}}
    dash.close()


def test_overlay_drag_zone_banner_colors_and_dock_resize() -> None:
    from PySide6.QtCore import QEvent, QPoint, QPointF
    from PySide6.QtGui import QMouseEvent
    from poe2_exalt_overlay.i18n import set_language
    from poe2_exalt_overlay.models import ParsedItem

    app = _get_app()
    set_language("tr")
    ov = OverlayWindow()
    ov.show()
    app.processEvents()

    # Drag starts cleanly even inside lower half of header_bar (y=68, formerly dead zone)
    ev = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(200, 68),
        QPointF(ov.mapToGlobal(QPoint(200, 68))),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(ov, ev)
    assert ov._drag_offset is not None
    ov._drag_offset = None

    # Banner colors differ clearly for Error / Warning / Success
    ov.set_trade_result(TradeSearchResult(query_id="", total=0, trade_url="", error="Err"))
    app.processEvents()
    err_col = ov.status_banner_lbl.palette().windowText().color().name().lower()
    ov.show_action_feedback("Warn", kind="warning")
    app.processEvents()
    warn_col = ov.status_banner_lbl.palette().windowText().color().name().lower()
    ov.show_action_feedback("OK", kind="success")
    app.processEvents()
    ok_col = ov.status_banner_lbl.palette().windowText().color().name().lower()
    assert len({err_col, warn_col, ok_col}) == 3
    assert err_col == "#f48b8b" and warn_col == "#f3ca63" and ok_col == "#6ee7a8"

    # Reset layout while visible recenters overlay
    ov.move(10, 10)
    ov._pref_pos = (10, 10)
    ov.reset_ui_layout(emit_signal=False)
    assert (ov.x(), ov.y()) != (10, 10)
    assert ov._pref_pos is None

    # Hero buttons do not clip at min width 480px in TR
    ov.apply_ui_layout({"width": 480})
    item = ParsedItem(
        raw_text="Rarity: Unique\nHeadhunter\nHeavy Belt",
        item_class="Belts",
        rarity="Unique",
        name="Headhunter",
        base_type="Heavy Belt",
    )
    ctx = PriceCheckContext(
        item=item,
        league="Test",
        rates=CurrencyRates(league="Test", exalted_per_divine=150.0, exalted_per_chaos=15.0),
        economy_quote=EconomyQuote(
            name="Headhunter",
            category="UniqueAccessories",
            base_type="Heavy Belt",
            exalted_value=1250.0,
            divine_value=8.3,
            chaos_value=83.0,
        ),
        mode="unique",
    )
    ov.set_context(ctx)
    ov.apply_ui_layout({"width": 480})
    app.processEvents()
    hero_btns = (ov.copy_bo_btn, ov.open_trade_hero_btn, ov.find_upgrade_btn, ov.craft_advice_btn)
    available_w = ov.hero_card.contentsRect().width()
    spacing = 4 * (len(hero_btns) - 1)
    if sum(b.minimumSizeHint().width() for b in hero_btns) + spacing <= available_w:
        for btn in hero_btns:
            assert btn.width() >= btn.minimumSizeHint().width()
    else:
        # Windows offscreen uses a wide fixed fallback font (~214px for 18 chars).
        for btn in hero_btns:
            assert btn.isVisible() and btn.width() > 0
            assert btn.geometry().right() <= ov.hero_card.width()
    ov.close()

    # IngameDockWidget resizes immediately on tr -> en -> zh and collapse
    dock = IngameDockWidget("Ctrl+Shift+F9")
    dock.show()
    sizes: list[int] = []
    for lang in ("tr", "en", "zh"):
        set_language(lang)
        dock.retranslate_ui()
        app.processEvents()
        assert dock.width() == dock.sizeHint().width()
        sizes.append(dock.width())
    assert sizes[0] > sizes[1] > sizes[2]
    dock.set_collapsed(True)
    app.processEvents()
    assert dock.width() == dock.sizeHint().width()
    assert dock.width() < sizes[2]
    dock.close()
    set_language("tr")


def test_faz2_integration_smoke(tmp_path: Path) -> None:
    from poe2_exalt_overlay.build_profile import BuildProfile
    from poe2_exalt_overlay.i18n import set_language

    app = _get_app()
    set_language("en")
    try:
        # 1. Config Faz 2 roundtrip & validation
        cfg_path = tmp_path / "faz2_cfg.json"
        cfg = AppConfig(
            language="en",
            client_log_path="/tmp/Client.txt",
            active_build_preset="deadeye_lightning",
            shop_max_sold_history=300,
            session_hud_enabled=False,
        )
        cfg.save(cfg_path)
        loaded = AppConfig.load(cfg_path)
        assert loaded.client_log_path == "/tmp/Client.txt"
        assert loaded.active_build_preset == "deadeye_lightning"
        assert loaded.shop_max_sold_history == 300
        assert loaded.session_hud_enabled is False

        bad_path = tmp_path / "faz2_bad.json"
        bad_path.write_text(
            '{"active_build_preset":"bogus","shop_max_sold_history":5,"session_hud_enabled":"no"}',
            encoding="utf-8",
        )
        bad_loaded = AppConfig.load(bad_path)
        assert bad_loaded.active_build_preset == "custom"
        assert bad_loaded.shop_max_sold_history == 50
        assert bad_loaded.session_hud_enabled is False

        # 2. Dashboard mounts Session (5), Build (6), Ascendancy (7), and Shop Ledger sub-tab
        dash = DashboardWindow(loaded)
        assert dash.tabs.count() == 11
        assert dash.tabs.tabText(5) == "Session"
        assert dash.tabs.tabText(6) == "Build"
        assert dash.tabs.tabText(7) == "Ascendancy"
        assert dash.shop_sub_stack.count() == 3
        dash.shop_sub_ledger_btn.click()
        app.processEvents()
        assert dash.shop_sub_stack.currentIndex() == 1
        assert dash.session_hud_chk.isChecked() is False
        assert dash.client_log_edit.text() == "/tmp/Client.txt"
        dash.close()

        # 3. Dock Session Mini-HUD chips resize cleanly and respect enabled/collapsed
        dock = IngameDockWidget("F9")
        dock.show()
        dock.set_hud_enabled(True)
        dock.update_hud_telemetry(div_rate=195.0, map_timer_text="03:42", maps_per_hr=14.2, last_sale_text="+45 Ex")
        app.processEvents()
        assert dock.hud_wrap.isVisible()
        assert dock.hud_div_lbl.text() == "1 Div = 195 Ex"
        assert "03:42" in dock.hud_map_lbl.text()
        assert "14.2" in dock.hud_rate_lbl.text()
        assert "+45 Ex" in dock.hud_sale_lbl.text()
        assert dock.width() == dock.sizeHint().width()
        dock.set_hud_enabled(False)
        app.processEvents()
        assert not dock.hud_wrap.isVisible()
        assert dock.width() == dock.sizeHint().width()
        dock.close()

        # 4. Overlay Build Cap / Req verdict chip (shown on gear, hidden on non-gear)
        matcher = StatMatcher(cache_dir=tmp_path)
        rates = CurrencyRates(league="Standard", exalted_per_divine=100.0, exalted_per_chaos=5.0)
        profile = BuildProfile(
            name="Test",
            preset_key="deadeye_lightning",
            fire_res=135,
            cold_res=135,
            lightning_res=135,
            req_int=100,
        )
        ov = OverlayWindow()
        ov.set_build_profile(profile)
        bow = parse_item_text(SAMPLE_RARE_BOW)
        ov.set_context(
            PriceCheckContext(
                item=bow,
                league="Standard",
                rates=rates,
                filter_rows=matcher.build_filter_rows(bow),
                trade_url="https://www.pathofexile.com/trade2",
                mode="trade_rare",
            )
        )
        ov.show()
        app.processEvents()
        assert ov.build_verdict_lbl.isVisible()

        rune = parse_item_text(SAMPLE_ADEPT_RUNE)
        ov.set_context(
            PriceCheckContext(
                item=rune,
                league="Standard",
                rates=rates,
                economy_quote=EconomyQuote(
                    name="Adept Rune",
                    base_type="Adept Rune",
                    category="Runes",
                    exalted_value=5.0,
                    divine_value=0.05,
                    chaos_value=1.0,
                ),
                trade_url="https://www.pathofexile.com/trade2",
                mode="economy",
            )
        )
        app.processEvents()
        assert not ov.build_verdict_lbl.isVisible()
        # Direct non-gear guard (regression check for #64)
        from poe2_exalt_overlay.samples import SAMPLE_MAGIC_WAYSTONE

        ws = parse_item_text(SAMPLE_MAGIC_WAYSTONE)
        ov._refresh_build_verdict(ws, None)
        assert not ov.build_verdict_lbl.isVisible()
        ov._refresh_build_verdict(rune, None)
        assert not ov.build_verdict_lbl.isVisible()
        ov.close()
    finally:
        set_language("tr")


def test_faz3_integration_and_rich_dock_hud(tmp_path: Path) -> None:
    from poe2_exalt_overlay.i18n import set_language
    from poe2_exalt_overlay.ui.app import PoE2OverlayController  # noqa: F401

    app = QApplication.instance() or QApplication([])
    set_language("tr")
    try:
        # 1. Config roundtrip and clamping for Faz 3 fields
        cfg_path = tmp_path / "faz3_cfg.json"
        cfg = AppConfig(
            hud_show_chaos=False,
            hud_show_zone=True,
            hud_show_deaths=False,
            hud_show_build=True,
            watcher_enabled=True,
            watcher_interval_s=90,
        )
        cfg.save(cfg_path)
        loaded = AppConfig.load(cfg_path)
        assert loaded.hud_show_chaos is False
        assert loaded.hud_show_zone is True
        assert loaded.hud_show_deaths is False
        assert loaded.hud_show_build is True
        assert loaded.watcher_enabled is True
        assert loaded.watcher_interval_s == 90

        clamp_path = tmp_path / "faz3_clamp.json"
        clamp_path.write_text('{"watcher_interval_s": 5}', encoding="utf-8")
        assert AppConfig.load(clamp_path).watcher_interval_s == 45
        clamp_path.write_text('{"watcher_interval_s": 999}', encoding="utf-8")
        assert AppConfig.load(clamp_path).watcher_interval_s == 300

        # 2. Dashboard keeps 11 top-level tabs with clean sub-tabs & '?' button
        dash = DashboardWindow(AppConfig(language="tr"))
        assert dash.tabs.count() == 11
        assert dash.market_sub_stack.count() == 2
        assert dash.shop_sub_stack.count() == 3
        assert dash.regex_sub_stack.count() == 2
        cheat_hits: list[int] = []
        dash.cheatsheet_requested.connect(lambda: cheat_hits.append(1))
        dash.btn_cheat.click()
        assert len(cheat_hits) == 1
        triage_hits: list[bool] = []
        dash.shop_triage_toggled.connect(triage_hits.append)
        dash.shop_triage_btn.setChecked(True)
        assert triage_hits == [True]
        dash.market_sub_exchange_btn.click()
        app.processEvents()
        assert dash.market_sub_stack.currentIndex() == 1
        dash.regex_sub_filter_btn.click()
        app.processEvents()
        assert dash.regex_sub_stack.currentIndex() == 1
        dash.open_watcher_tab()
        app.processEvents()
        assert dash.tabs.currentIndex() == 1
        assert dash.shop_sub_stack.currentIndex() == 2
        dash.close()

        # 3. Overlay '?' button emits cheatsheet_requested
        ov = OverlayWindow()
        ov_hits: list[int] = []
        ov.cheatsheet_requested.connect(lambda: ov_hits.append(1))
        ov.btn_cheat.click()
        assert len(ov_hits) == 1
        ov.close()

        # 4. Supercharged IngameDockWidget bottom row, click targets, toggles & preview PNG
        dock = IngameDockWidget("F9")
        dock.set_hud_enabled(True)
        dock.update_hud_telemetry(
            div_rate=300.0,
            chaos_rate=14.0,
            map_timer_text="03:42",
            maps_per_hr=14.2,
            hideout_pct=14.0,
            deaths=2,
            last_sale_text="+45 Ex",
            div_per_hr=2.4,
            build_ok=True,
            watcher_hits=2,
        )
        dock.show()
        app.processEvents()

        assert dock.hud_wrap.isVisible()
        assert dock.hud_div_lbl.text() == "1 Div = 300 Ex"
        assert dock.hud_chaos_lbl.text() == "1 C = 14 Ex"
        assert "03:42" in dock.hud_map_lbl.text()
        assert "14.2" in dock.hud_rate_lbl.text()
        assert "14" in dock.hud_ho_lbl.text()
        assert "2" in dock.hud_deaths_lbl.text()
        assert dock.hud_deaths_lbl.objectName() == "DockHudChipAlert"
        assert "+45 Ex" in dock.hud_sale_lbl.text()
        assert "2.4" in dock.hud_divhr_lbl.text()
        assert "Cap" in dock.hud_build_lbl.text()
        assert "2" in dock.hud_watcher_lbl.text()

        # Save Faz 3 rich Mini-HUD preview
        preview_path = Path(
            "/home/antigravity/.gemini/jetski/brain/v1/default/"
            "jetski_remote_agents_3p_devbox/ca523889-718d-48fe-929e-f06a9b1f1e25/"
            "ingame_dock_faz3_preview.png"
        )
        preview_path.parent.mkdir(parents=True, exist_ok=True)
        assert dock.grab().save(str(preview_path))

        # Verify chip clicks jump to relevant tabs / signals
        tab_clicks: list[int] = []
        watcher_clicks: list[int] = []
        cheat_clicks: list[int] = []
        dock.tab_requested.connect(tab_clicks.append)
        dock.watcher_requested.connect(lambda: watcher_clicks.append(1))
        dock.cheatsheet_requested.connect(lambda: cheat_clicks.append(1))
        dock.hud_div_lbl.click()
        dock.hud_chaos_lbl.click()
        dock.hud_map_lbl.click()
        dock.hud_deaths_lbl.click()
        dock.hud_sale_lbl.click()
        dock.hud_build_lbl.click()
        dock.hud_watcher_lbl.click()
        dock.btn_cheat.click()
        assert tab_clicks == [0, 0, 5, 5, 1, 6]
        assert len(watcher_clicks) == 1
        assert len(cheat_clicks) == 1

        # Verify build break turns alert & zone idle populates bar
        dock.update_hud_telemetry(
            div_rate=300.0,
            chaos_rate=14.0,
            zone_state="hideout",
            deaths=0,
            build_ok=False,
            watcher_hits=0,
        )
        app.processEvents()
        assert dock.hud_map_lbl.text() == "Sığınak"
        assert dock.hud_deaths_lbl.objectName() == "DockHudChipMuted"
        assert dock.hud_build_lbl.objectName() == "DockHudChipAlert"
        assert not dock.hud_watcher_lbl.isVisible()

        # Verify toggles & language switch
        dock.set_hud_chip_options(show_chaos=False, show_deaths=False, show_build=False)
        app.processEvents()
        assert not dock.hud_chaos_lbl.isVisible()
        assert not dock.hud_deaths_lbl.isVisible()
        assert not dock.hud_build_lbl.isVisible()
        for lang, expected_zone in (("en", "Hideout"), ("zh", "藏身处"), ("tr", "Sığınak")):
            set_language(lang)
            dock.retranslate_ui()
            app.processEvents()
            assert dock.hud_map_lbl.text() == expected_zone
            assert dock.width() == dock.sizeHint().width()

        dock.set_collapsed(True)
        app.processEvents()
        assert not dock.hud_wrap.isVisible()
        assert dock.width() == dock.sizeHint().width()
        dock.close()
    finally:
        set_language("tr")


def test_item_preview_popup_poe2_1_0_revealed_desecrated() -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QLabel

    from poe2_exalt_overlay.i18n import set_language, t
    from poe2_exalt_overlay.models import TradeListing
    from poe2_exalt_overlay.ui.item_preview_popup import ItemPreviewPopup

    app = QApplication.instance() or QApplication([])
    set_language("tr")
    parsed = parse_trade_api_item(
        {
            "name": "Pain Barb",
            "typeLine": "Twilight Longsword",
            "frameType": 2,
            "ilvl": 55,
            "desecrated": True,
            "explicitMods": [
                {
                    "description": "Generate 1 Glory when you kill an enemy",
                    "flags": {"fractured": True},
                    "domain": "fractured",
                },
                {"description": "95% increased Physical Damage"},
                {"description": "Adds 13 to 17 Cold Damage"},
                {"description": "Leeches 8.25% of Physical Damage as Life"},
                {"description": "+2 to Level of all Melee Skills"},
                {
                    "description": "Adds 5 to 136 Lightning Damage",
                    "flags": {"desecrated": True},
                    "domain": "desecrated",
                },
            ],
            "extended": {
                "mods": {
                    "explicit": [
                        {"name": "of Glory", "tier": "S2"},
                        {"name": "Cruel", "tier": "P5"},
                        {"name": "Frosted", "tier": "P8"},
                        {"name": "of the Leech", "tier": "S2"},
                        {"name": "of Combat", "tier": "S4"},
                        {"name": "Crackling", "tier": "P4"},
                    ],
                },
                "hashes": {
                    "explicit": [
                        ["explicit.stat_glory", [0]],
                        ["explicit.stat_phys", [1]],
                        ["explicit.stat_cold", [2]],
                        ["explicit.stat_leech", [3]],
                        ["explicit.stat_melee", [4]],
                        ["explicit.stat_light", [5]],
                    ],
                },
            },
        }
    )
    listing = TradeListing(
        listing_id="lst_pain_barb",
        seller="MindZnype#9509",
        indexed="2026-12-26T12:00:00Z",
        age_text="50m",
        original_amount=10,
        original_currency="exalted",
        exalted_value=10.0,
        divine_value=0.05,
        sale_type="securable",
        gold_fee=28295,
        item_name="Pain Barb (Twilight Longsword)",
        item_level=55,
        seller_url="https://www.pathofexile.com/trade2/search/poe2/Conquerors/q1",
        parsed_item=parsed,
    )
    popup = ItemPreviewPopup()
    popup.setStyleSheet(DARK_QSS)
    try:
        popup.show_for_listing(listing, QRect(120, 120, 580, 32))
        app.processEvents()
        labels = popup.findChildren(QLabel)
        desec_lbls = [lbl for lbl in labels if "[DESEC] Adds 5 to 136 Lightning Damage" in lbl.text()]
        assert len(desec_lbls) == 1
        assert "#5CE09A" in desec_lbls[0].styleSheet()

        glory_lbls = [lbl for lbl in labels if "Generate 1 Glory when you kill an enemy" in lbl.text()]
        assert len(glory_lbls) == 1
        assert "#A8935B" in glory_lbls[0].styleSheet()

        all_txt = " ".join(lbl.text() for lbl in labels)
        assert t("dash.craft.unrev_row") not in all_txt
        assert "Açılmamış Desecrated Modifier" not in all_txt
    finally:
        popup.close()
