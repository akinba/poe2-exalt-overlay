"""Unit and UI tests for Market Explorer smart search, 7-day price chart, and live Trade2 listings."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from poe2_exalt_overlay.config import AppConfig
from poe2_exalt_overlay.economy_client import EconomyClient, _query_tokens, _score_quote_match, _norm_key
from poe2_exalt_overlay.i18n import get_language, set_language
from poe2_exalt_overlay.models import (
    CurrencyRates,
    EconomyQuote,
    ParsedItem,
    TradeListing,
    TradeSearchResult,
)
from poe2_exalt_overlay.stat_matcher import StatMatcher
from poe2_exalt_overlay.ui.sparkline import PriceHistoryChartWidget, reconstruct_price_history


def test_smart_market_matching_handles_full_prefixed_item_names() -> None:
    painters = EconomyQuote(
        name="Painter's Servant",
        base_type="Torn Gloves",
        category="UniqueArmours",
        exalted_value=145.0,
        divine_value=0.49,
        chaos_value=13.4,
        change_7d=18.5,
        sparkline=[0.0, -5.0, 2.0, 7.5, 11.0, 15.2, 18.5],
        listing_count=42,
    )
    divine = EconomyQuote(
        name="Divine Orb",
        base_type="Divine Orb",
        category="Currency",
        exalted_value=298.6,
        divine_value=1.0,
        chaos_value=27.6,
    )
    torn_other = EconomyQuote(
        name="Plaguefinger",
        base_type="Torn Gloves",
        category="UniqueArmours",
        exalted_value=22.0,
        divine_value=0.07,
        chaos_value=2.0,
    )

    # Full game name with league/runemastered prefix still matches Painter's Servant!
    q = _norm_key("Painter's Servant Runemastered Torn Gloves")
    toks = _query_tokens(q)
    assert _score_quote_match(q, toks, painters) is not None
    assert _score_quote_match(q, toks, divine) is None
    assert _score_quote_match(q, toks, torn_other) is None

    # Exact match beats embedded match
    q_exact = _norm_key("Painter's Servant")
    s_exact = _score_quote_match(q_exact, _query_tokens(q_exact), painters)
    s_embed = _score_quote_match(q, toks, painters)
    assert s_exact is not None and s_embed is not None
    assert s_exact[0] < s_embed[0]

    # Reordered tokens match cleanly
    q_rev = _norm_key("Torn Gloves Painter's")
    assert _score_quote_match(q_rev, _query_tokens(q_rev), painters) is not None

    # EconomyClient.search_market uses smart scoring
    econ = EconomyClient()
    try:
        resolved = econ.resolve_league("Standard")
        econ._loaded_categories[resolved] = {"Currency", "UniqueArmours"}
        econ._league_quotes[resolved] = [divine, torn_other, painters]
        hits = econ.search_market(resolved, "Painter's Servant Runemastered Torn Gloves", "ALL")
        assert len(hits) == 1
        assert hits[0].name == "Painter's Servant"
    finally:
        econ.close()


def test_build_market_trade_query_for_unique_base_currency_and_raw_term(tmp_path: Path) -> None:
    matcher = StatMatcher(cache_dir=tmp_path)

    # Embedded unique + base extracted from noisy full name
    assert matcher.find_unique_in_text("Painter's Servant Runemastered Torn Gloves") == "Painter's Servant"
    assert matcher.extract_unique_and_base("Painter's Servant Runemastered Torn Gloves") == (
        "Painter's Servant",
        "Runemastered Torn Gloves",
    )

    q_raw_unique = matcher.build_market_trade_query("Painter's Servant Runemastered Torn Gloves")
    assert q_raw_unique["query"]["name"] == "Painter's Servant"
    assert q_raw_unique["query"]["type"] == "Runemastered Torn Gloves"
    assert q_raw_unique["query"]["filters"]["type_filters"]["filters"]["rarity"] == {"option": "unique"}
    assert q_raw_unique["query"]["status"] == {"option": "available"}
    assert q_raw_unique["sort"] == {"price": "asc"}

    # With EconomyQuote (Unique variant + instant_only) preserves exact base_type
    uq_rm = EconomyQuote(
        name="Painter's Servant",
        base_type="Runemastered Torn Gloves",
        category="UniqueArmours",
        exalted_value=54.1,
        divine_value=0.18,
        chaos_value=5.0,
    )
    q_quote = matcher.build_market_trade_query("", uq_rm, instant_only=True)
    assert q_quote["query"]["name"] == "Painter's Servant"
    assert q_quote["query"]["type"] == "Runemastered Torn Gloves"
    assert q_quote["query"]["status"] == {"option": "securable"}

    # Plain base variant stays isolated from Runemastered
    uq_plain = EconomyQuote(
        name="Painter's Servant",
        base_type="Torn Gloves",
        category="UniqueArmours",
        exalted_value=2.0,
        divine_value=0.007,
        chaos_value=0.2,
    )
    q_plain = matcher.build_market_trade_query("", uq_plain)
    assert q_plain["query"]["name"] == "Painter's Servant"
    assert q_plain["query"]["type"] == "Torn Gloves"

    # Non-unique currency quote
    cq = EconomyQuote(name="Divine Orb", base_type="Divine Orb", category="Currency", exalted_value=298.6, divine_value=1.0, chaos_value=27.6)
    q_curr = matcher.build_market_trade_query("Divine Orb", cq)
    assert q_curr["query"]["type"] == "Divine Orb"
    assert "name" not in q_curr["query"]

    # Arbitrary rare/custom term
    q_term = matcher.build_market_trade_query("Some Unknown Custom Gear")
    assert q_term["query"]["term"] == "Some Unknown Custom Gear"


def test_reconstruct_price_history_pct_and_direct_series() -> None:
    # poe.ninja % change curve: day 0 = 0%, day 6 = +25%, current = 50 Ex -> day 0 = 40 Ex
    up = reconstruct_price_history([0.0, -10.0, 5.0, 25.0], current_exalted=50.0, change_7d=25.0)
    assert len(up) == 4
    assert abs(up[0] - 40.0) < 0.01
    assert abs(up[-1] - 50.0) < 0.01

    # Negative curve: day 0 = 0%, day 6 = -40%, current = 30 Ex -> day 0 = 50 Ex
    down = reconstruct_price_history([0.0, -20.0, -40.0], current_exalted=30.0, change_7d=-40.0)
    assert abs(down[0] - 50.0) < 0.01
    assert abs(down[-1] - 30.0) < 0.01

    # Too short -> empty
    assert reconstruct_price_history([1.0], current_exalted=10.0) == []


def test_market_explorer_chart_and_live_listings_ui_preview() -> None:
    from PySide6.QtWidgets import QApplication
    from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
    from poe2_exalt_overlay.ui.theme import DARK_QSS

    app = QApplication.instance() or QApplication([])
    prev_lang = get_language()
    try:
        set_language("tr")
        cfg = AppConfig()
        win = DashboardWindow(cfg)
        win.setStyleSheet(DARK_QSS)
        win.resize(1160, 740)

        rates = CurrencyRates(
            league="Conquerors of Wraeclast",
            exalted_per_divine=298.6,
            exalted_per_chaos=10.8,
            currency_to_exalted={"exalted": 1.0, "divine": 298.6, "chaos": 10.8},
        )
        win.set_rates_header(rates)

        painters = EconomyQuote(
            name="Painter's Servant",
            base_type="Torn Gloves",
            category="UniqueArmours",
            exalted_value=145.0,
            divine_value=0.49,
            chaos_value=13.4,
            change_7d=18.5,
            sparkline=[0.0, -6.2, 1.5, 5.8, 12.4, 15.1, 18.5],
            listing_count=42,
        )
        widowhail = EconomyQuote(
            name="Widowhail",
            base_type="Crude Bow",
            category="UniqueWeapons",
            exalted_value=84.0,
            divine_value=0.28,
            chaos_value=7.8,
            change_7d=-12.4,
            sparkline=[0.0, -2.5, -5.0, -4.1, -8.3, -10.5, -12.4],
            listing_count=118,
        )
        win.market_search.setText("Painter's Servant")
        win.set_market_rows([painters, widowhail])

        assert win.market_detail_title.text() == "Painter's Servant (Torn Gloves)"
        assert win.market_detail_chg_pill.text() == "+18.5%"
        assert len(win.market_history_chart._values) == 7

        listings = [
            TradeListing(
                listing_id="m1",
                seller="ExileTrader",
                indexed="2026-12-22T19:20:00Z",
                age_text="3dk",
                original_amount=120,
                original_currency="exalted",
                exalted_value=120.0,
                divine_value=0.40,
                sale_type="securable",
                item_name="Painter's Servant Torn Gloves",
                item_level=65,
                hideout_token="ht_m1",
                seller_url="https://pathofexile2.com/trade/search/poe2/Standard/abc",
                parsed_item=ParsedItem(
                    raw_text="",
                    item_class="Gloves",
                    rarity="Unique",
                    name="Painter's Servant",
                    base_type="Torn Gloves",
                    item_level=65,
                    rune_sockets=2,
                ),
            ),
            TradeListing(
                listing_id="m2",
                seller="VaalMaster",
                indexed="2026-12-22T19:10:00Z",
                age_text="13dk",
                original_amount=0.5,
                original_currency="divine",
                exalted_value=149.3,
                divine_value=0.5,
                sale_type="whisper",
                item_name="Painter's Servant Torn Gloves",
                item_level=72,
                corrupted=True,
                seller_url="https://pathofexile2.com/trade/search/poe2/Standard/abc",
                parsed_item=ParsedItem(
                    raw_text="",
                    item_class="Gloves",
                    rarity="Unique",
                    name="Painter's Servant",
                    base_type="Torn Gloves",
                    item_level=72,
                    corrupted=True,
                ),
            ),
        ]
        res = TradeSearchResult(
            query_id="Q_PAINTER",
            total=42,
            trade_url="https://pathofexile2.com/trade/search/poe2/Standard/Q_PAINTER",
            listings=listings,
            min_exalted=120.0,
            median_exalted=145.0,
            max_exalted=220.0,
        )
        win.set_market_live_result(res, matched_quote=painters, query_text="Painter's Servant")
        assert win.market_live_table.rowCount() == 2
        assert win.market_live_open_btn.isEnabled()

        # Signal wiring check
        ho_hits: list[TradeListing] = []
        watch_hits: list[tuple] = []
        win.market_hideout_requested.connect(ho_hits.append)
        win.market_live_watch_requested.connect(lambda q, obj, inst: watch_hits.append((q, obj, inst)))
        win._on_market_hideout_clicked(listings[0])
        win._on_market_live_watch_clicked()
        assert len(ho_hits) == 1 and ho_hits[0].listing_id == "m1"
        assert len(watch_hits) == 1

        # Re-render live table with fewer rows cleans up cellWidgets cleanly
        res2 = TradeSearchResult(
            query_id="Q_PAINTER2",
            total=1,
            trade_url="https://pathofexile2.com/trade/search/poe2/Standard/Q_PAINTER2",
            listings=listings[:1],
            min_exalted=120.0,
            median_exalted=120.0,
            max_exalted=120.0,
        )
        win.set_market_live_result(res2, matched_quote=painters, query_text="Painter's Servant")
        assert win.market_live_table.rowCount() == 1
        assert win.minimumSizeHint().height() <= 660

        # Render full 2-row preview for visual inspection
        win.set_market_live_result(res, matched_quote=painters, query_text="Painter's Servant")
        win.tabs.setCurrentIndex(0)
        win.show()
        app.processEvents()
        # Simulate hovering over day 4 on the chart so preview shows crosshair tooltip!
        if win.market_history_chart._plot_pts:
            win.market_history_chart._hover_idx = 4
            win.market_history_chart.update()
            app.processEvents()

        out = Path(
            "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
            "ca523889-718d-48fe-929e-f06a9b1f1e25/market_explorer_preview.png"
        )
        win.grab().save(str(out))
        assert out.is_file()

        win.close()
        win.deleteLater()
    finally:
        set_language(prev_lang)


def test_item_preview_popup_avoids_action_buttons() -> None:
    """Önizleme penceresi OS click-through olmalı ve İşlem (Trade/Hideout/Fısıltı) butonlarını kapatmamalı."""
    from PySide6.QtCore import QEvent, QPoint, QRect, Qt
    from PySide6.QtWidgets import QApplication

    from poe2_exalt_overlay.i18n import get_language, set_language
    from poe2_exalt_overlay.models import TradeListing, TradeSearchResult
    from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
    from poe2_exalt_overlay.ui.item_preview_popup import ItemPreviewPopup

    app = QApplication.instance() or QApplication([])
    prev_lang = get_language()
    set_language("tr")
    try:
        # 1. OS düzeyinde tıklama geçirgenliği (WindowTransparentForInput)
        popup = ItemPreviewPopup()
        try:
            assert bool(popup.windowFlags() & Qt.WindowType.WindowTransparentForInput)
            assert popup.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is True

            lst = TradeListing(
                listing_id="p1",
                seller="barrynek22#1974",
                indexed="2026-12-22T20:00:00Z",
                age_text="11dk",
                original_amount=1.0,
                original_currency="divine",
                exalted_value=306.4,
                divine_value=1.0,
                sale_type="securable",
                item_name="Agnar (Vampiric Longsword)",
                item_level=79,
                hideout_token="tok_p1",
                seller_url="https://pathofexile2.com/trade/search/poe2/Standard/Q1",
            )
            # Sağ taraftaki tablo için prefer_left=True popup'ı sol tarafa konumlandırır
            anchor = QRect(900, 400, 620, 34)
            popup.show_for_listing(lst, anchor, prefer_left=True)
            app.processEvents()
            assert popup.geometry().right() < anchor.left()
        finally:
            popup.close()
            popup.deleteLater()

        # 2. Piyasa Gezgini Canlı Satış Listesi: popup İşlem sütunu ile çakışmaz ve buton üzerinde gizlenir
        from poe2_exalt_overlay.config import AppConfig
        from poe2_exalt_overlay.ui.theme import DARK_QSS

        cfg = AppConfig()
        win = DashboardWindow(cfg)
        win.setStyleSheet(DARK_QSS)
        win.resize(1400, 860)
        win.tabs.setCurrentIndex(0)
        lst_live = TradeListing(
            listing_id="p2",
            seller="TestSeller#1",
            indexed="2026-12-22T20:00:00Z",
            age_text="2dk",
            original_amount=27.0,
            original_currency="chaos",
            exalted_value=291.9,
            divine_value=0.95,
            sale_type="securable",
            item_name="Agnar (Vampiric Longsword)",
            item_level=79,
            hideout_token="tok_p2",
            seller_url="https://pathofexile2.com/trade/search/poe2/Standard/Q2",
        )
        res = TradeSearchResult(
            query_id="Q2",
            total=1,
            trade_url="https://pathofexile2.com/trade/search/poe2/Standard/Q2",
            listings=[lst_live],
            min_exalted=291.9,
            median_exalted=291.9,
            max_exalted=291.9,
        )
        win.set_market_live_result(res, query_text="Agnar")
        win.show()
        app.processEvents()

        win._show_market_live_preview(0)
        app.processEvents()
        assert win._upg_preview_popup.isVisible()

        action_widget = win.market_live_table.cellWidget(0, 4)
        assert action_widget is not None
        action_global = QRect(
            action_widget.mapToGlobal(QPoint(0, 0)),
            action_widget.size(),
        )
        assert not win._upg_preview_popup.geometry().intersects(action_global)

        # Butonun / İşlem hücresinin üzerine gelindiğinde önizleme gizlenir
        win.eventFilter(action_widget, QEvent(QEvent.Type.Enter))
        assert not win._upg_preview_popup.isVisible()

        # Yükseltme tablosu İşlem sütununda (col == 7) önizleme gizlenir
        win._show_market_live_preview(0)
        win._upg_preview_popup.show()
        win._on_upgrade_cell_entered(0, 7)
        assert not win._upg_preview_popup.isVisible()

        win.close()
        win.deleteLater()
    finally:
        set_language(prev_lang)


def test_unique_roll_filter_bar_and_extraction(tmp_path: Path) -> None:
    """Unique eşyaların gerçek Trade2 modları + gözlemlenen aralıkları çıkarılmalı ve Taban/Tavan filtresi çalışmalı."""
    from PySide6.QtWidgets import QApplication

    from poe2_exalt_overlay.config import AppConfig
    from poe2_exalt_overlay.i18n import get_language, set_language
    from poe2_exalt_overlay.models import EconomyQuote, ItemMod, ModOrigin, ParsedItem, TradeListing, TradeSearchResult
    from poe2_exalt_overlay.smart_search_presets import (
        apply_extra_filters_to_payload,
        extract_unique_stat_options,
        get_smart_presets,
    )
    from poe2_exalt_overlay.stat_matcher import StatMatcher
    from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
    from poe2_exalt_overlay.ui.theme import DARK_QSS

    matcher = StatMatcher()
    cache_file = tmp_path / "unique_mod_cache.json"

    # 1. Canlı Trade2 ilanlarından Agnar'ın değişken modları çıkarılır (rune/enchant dışarıda kalır)
    l1 = TradeListing(
        listing_id="ag1",
        seller="S1#1",
        indexed="2026-12-22T20:00:00Z",
        age_text="5dk",
        original_amount=10,
        original_currency="chaos",
        exalted_value=108.1,
        divine_value=0.35,
        sale_type="whisper",
        item_name="Agnar Runemastered Vampiric Longsword",
        item_level=80,
        parsed_item=ParsedItem(
            raw_text="",
            item_class="Two Hand Swords",
            rarity="Unique",
            name="Agnar",
            base_type="Runemastered Vampiric Longsword",
            mods=[
                ItemMod("Adds 15 to 25 Chaos damage", "Adds 15 to 25 Chaos damage", [15.0, 25.0], ModOrigin.RUNE),
                ItemMod("Leeches 9.58% of Physical Damage as Life", "Leeches 9.58% of Physical Damage as Life", [9.58], ModOrigin.IMPLICIT),
                ItemMod("+6.5% to Critical Hit Chance", "+6.5% to Critical Hit Chance", [6.5], ModOrigin.EXPLICIT),
                ItemMod("+14% to Critical Damage Bonus", "+14% to Critical Damage Bonus", [14.0], ModOrigin.EXPLICIT),
                ItemMod("Hits with this Weapon have 4 to 7 Added Cold Damage per Player Level", "Hits with this Weapon have 4 to 7 Added Cold Damage per Player Level", [4.0, 7.0], ModOrigin.EXPLICIT),
            ],
        ),
    )
    l2 = TradeListing(
        listing_id="ag2",
        seller="S2#2",
        indexed="2026-12-22T20:05:00Z",
        age_text="2dk",
        original_amount=1,
        original_currency="divine",
        exalted_value=306.4,
        divine_value=1.0,
        sale_type="securable",
        item_name="Agnar Runemastered Vampiric Longsword",
        item_level=79,
        parsed_item=ParsedItem(
            raw_text="",
            item_class="Two Hand Swords",
            rarity="Unique",
            name="Agnar",
            base_type="Runemastered Vampiric Longsword",
            mods=[
                ItemMod("Leeches 8.90% of Physical Damage as Life", "Leeches 8.90% of Physical Damage as Life", [8.9], ModOrigin.IMPLICIT),
                ItemMod("+6.24% to Critical Hit Chance", "+6.24% to Critical Hit Chance", [6.24], ModOrigin.EXPLICIT),
                ItemMod("+12% to Critical Damage Bonus", "+12% to Critical Damage Bonus", [12.0], ModOrigin.EXPLICIT),
            ],
        ),
    )

    opts = extract_unique_stat_options("Agnar", [l1, l2], matcher, cache_path=cache_file, persist=True)
    by_id = {o.stat_id: o for o in opts}
    assert "explicit.stat_518292764" in by_id
    assert by_id["explicit.stat_518292764"].obs_min == 6.24
    assert by_id["explicit.stat_518292764"].obs_max == 6.5
    assert by_id["explicit.stat_518292764"].variable is True
    assert by_id["explicit.stat_2694482655"].obs_min == 12.0
    assert by_id["explicit.stat_2694482655"].obs_max == 14.0
    assert by_id["implicit.stat_55876295"].obs_min == 8.9
    assert by_id["implicit.stat_55876295"].obs_max == 9.58
    # Rune mod hariç tutulmalı
    assert all("rune." not in sid for sid in by_id)
    assert cache_file.exists()

    # 2. Akıllı çip ön ayarları Agnar için gerçek flat crit/leech ID'lerini kullanmalı
    agnar_chips = get_smart_presets(item_class="Two Hand Swords", rarity="unique", unique_name="Agnar")
    chip_ids = {c.stat_id for c in agnar_chips if c.stat_id}
    assert "explicit.stat_518292764" in chip_ids
    assert "explicit.stat_2694482655" in chip_ids
    assert "implicit.stat_55876295" in chip_ids

    # 3. apply_extra_filters_to_payload Trade2 sorgusuna min/max, corrupted ve soket filtrelerini ekler
    q_rm = EconomyQuote(
        name="Agnar",
        base_type="Runemastered Vampiric Longsword",
        category="UniqueWeapons",
        exalted_value=325.8,
        divine_value=1.09,
        chaos_value=30.0,
    )
    base_payload = matcher.build_market_trade_query("agnar", q_rm)
    filtered_payload = apply_extra_filters_to_payload(
        base_payload,
        [{"stat_id": "explicit.stat_518292764", "min": 6.4, "max": 7.0}],
        corrupt_state="true",
        min_sockets=3,
    )
    assert filtered_payload["query"]["name"] == "Agnar"
    assert filtered_payload["query"]["type"] == "Runemastered Vampiric Longsword"
    assert filtered_payload["query"]["stats"][0]["filters"] == [
        {"id": "explicit.stat_518292764", "value": {"min": 6.4, "max": 7.0}}
    ]
    assert filtered_payload["query"]["filters"]["misc_filters"]["filters"]["corrupted"] == {"option": "true"}
    assert filtered_payload["query"]["filters"]["equipment_filters"]["filters"]["rune_sockets"] == {"min": 3}

    # 4. DashboardWindow satır içi çubuk, varyant rozeti, Türkçe virgül desteği ve öğe değişiminde sıfırlama
    app = QApplication.instance() or QApplication([])
    prev_lang = get_language()
    set_language("tr")
    try:
        win = DashboardWindow(AppConfig())
        win.setStyleSheet(DARK_QSS)
        win.resize(1280, 820)
        win.set_rates_header(
            CurrencyRates(
                league="Conquerors of Wraeclast",
                exalted_per_divine=306.4,
                exalted_per_chaos=10.8,
                currency_to_exalted={"exalted": 1.0, "divine": 306.4, "chaos": 10.8},
            )
        )
        win.set_market_rows([
            EconomyQuote(
                name="Agnar",
                base_type="Runemastered Vampiric Longsword",
                category="UniqueWeapons",
                exalted_value=325.8,
                divine_value=1.09,
                chaos_value=30.0,
                change_7d=-63.8,
                sparkline=[0.0, -20.0, -35.0, -10.0, -45.0, -60.0, -63.8],
                listing_count=603,
            )
        ])
        res = TradeSearchResult(
            query_id="Q_AGN",
            total=1358,
            trade_url="https://pathofexile2.com/trade/search/poe2/Standard/Q_AGN",
            listings=[l1, l2],
            min_exalted=108.1,
            median_exalted=306.4,
            max_exalted=313.5,
        )
        win.set_market_live_result(res, matched_quote=q_rm, query_text="agnar")
        win.set_market_unique_stat_options(opts, unique_key="agnar")
        win.show()
        app.processEvents()

        assert win.market_live_query_badge.isVisible()
        assert "Runemastered Vampiric Longsword" in win.market_live_query_badge.text()
        assert win.market_roll_bar.isVisible()

        # Paneli aç, Türkçe virgüllü taban (6,4) ve tavan (6,8) gir
        win.market_roll_toggle_btn.setChecked(True)
        lo_edit, hi_edit = win._market_roll_inputs["explicit.stat_518292764"]
        lo_edit.setText("6,4")
        hi_edit.setText("6.8")
        app.processEvents()

        extra = win.get_market_extra_filters()
        assert extra["stat_filters"] == [
            {"stat_id": "explicit.stat_518292764", "min": 6.4, "max": 6.8}
        ]
        assert "1 aktif" in win.market_roll_active_lbl.text()

        # Görsel önizleme kaydet
        out = Path(
            "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
            "ca523889-718d-48fe-929e-f06a9b1f1e25/market_unique_roll_preview.png"
        )
        if out.parent.exists():
            win.grab().save(str(out))

        # Başka bir eşyaya geçince eski Agnar filtreleri temizlenmeli
        other = EconomyQuote(
            name="Widowhail",
            base_type="Crude Bow",
            category="UniqueWeapons",
            exalted_value=84.0,
            divine_value=0.28,
            chaos_value=7.8,
        )
        win._show_market_quote_detail(other)
        assert win.get_market_extra_filters()["stat_filters"] == []

        win.close()
        win.deleteLater()
    finally:
        set_language(prev_lang)


def test_market_detail_hover_preview_and_isolation() -> None:
    """Hovering market_detail_icon shows full PoE 2 tooltip, ignores stale listings, and live-updates."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QEnterEvent
    from PySide6.QtWidgets import QApplication

    from poe2_exalt_overlay.i18n import get_language, set_language
    from poe2_exalt_overlay.item_details import ItemDetailsClient, parse_poe2db_item_html
    from poe2_exalt_overlay.models import ItemMod, ModOrigin, ParsedItem, TradeListing, TradeSearchResult
    from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
    from poe2_exalt_overlay.ui.theme import DARK_QSS

    app = QApplication.instance() or QApplication([])
    prev_lang = get_language()
    set_language("tr")
    try:
        win = DashboardWindow(AppConfig())
        win.setStyleSheet(DARK_QSS)
        win.resize(1280, 820)
        win.tabs.setCurrentIndex(0)

        rune_quote = EconomyQuote(
            name="Emergent Vigour",
            base_type="Emergent Vigour",
            category="Runes",
            exalted_value=5193.0,
            divine_value=15.1,
            chaos_value=372.3,
            change_7d=12.4,
            volume_exalted=167070.0,
            sparkline=[-5.0, -2.0, 1.0, 4.0, 8.0, 10.0, 12.4],
        )
        pragmatism_quote = EconomyQuote(
            name="Pragmatism",
            base_type="Maji Platemail",
            category="UniqueArmours",
            exalted_value=4500.0,
            divine_value=13.0,
            chaos_value=320.0,
        )
        # Capture requested item details signals (no GGG Trade2 search triggered!)
        detail_reqs: list[EconomyQuote] = []
        win.market_item_detail_requested.connect(detail_reqs.append)
        live_reqs: list[str] = []
        win.market_live_search_requested.connect(lambda q, _obj, _inst: live_reqs.append(q))

        win.set_market_rows([rune_quote, pragmatism_quote])

        # First simulate a previous live search for Pragmatism
        prag_item = ParsedItem(
            raw_text="",
            item_class="Body Armours",
            rarity="Unique",
            name="Pragmatism",
            base_type="Maji Platemail",
            mods=[
                ItemMod(
                    raw_text="+17% to Chaos Resistance",
                    clean_text="+17% to Chaos Resistance",
                    origin=ModOrigin.EXPLICIT,
                )
            ],
        )
        prag_lst = TradeListing(
            listing_id="P1",
            seller="ExileOld",
            indexed="",
            age_text="3m",
            original_amount=13.0,
            original_currency="divine",
            exalted_value=4500.0,
            divine_value=13.0,
            item_name="Pragmatism",
            parsed_item=prag_item,
        )
        win.set_market_live_result(
            TradeSearchResult(query_id="Q_PRAG", total=5, trade_url="", listings=[prag_lst]),
            matched_quote=pragmatism_quote,
            query_text="Pragmatism",
        )

        # Now single-click Emergent Vigour
        win._show_market_quote_detail(rune_quote)
        win.show()
        app.processEvents()

        assert live_reqs == []
        assert any(q.name == "Emergent Vigour" for q in detail_reqs)

        # Hover over market_detail_icon -> popup appears with loading state and NO Pragmatism bleed-through
        win.eventFilter(
            win.market_detail_icon,
            QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(100, 100)),
        )
        app.processEvents()
        popup = win._upg_preview_popup
        assert popup.isVisible()
        assert popup.title_lbl.text() == "Emergent Vigour"
        assert "Detaylar yükleniyor" in popup.seller_lbl.text()
        assert "5,193 Ex" in popup.price_lbl.text()
        assert "Chaos Resistance" not in popup.implicits_lbl.text()
        assert "Chaos Resistance" not in popup.base_lbl.text()

        # Simulate async PoE2DB arrival -> open popup updates in place with full Rune/Bonded/descr info
        rune_html = """
        <div class="newItemPopup CurrencyPopup item-popup--poe2">
            <div class="itemHeader singleLine">
                <div class="itemName typeLine"><span class="lc">Filizlenen Kuvveti</span></div>
            </div>
            <div class="content">
                <div class="Stats">
                    <div class="property">Rün</div>
                    <div class="property">Limit:: <span class="colourDefault">1 Kadim Takviye</span></div>
                    <div class="requirements">Gerektirdiği: <span class="colourDefault">Seviye 60</span></div>
                    <div class="implicitMod">Başlık: +1 to maximum Life per 8 Armour on Equipped Helmet</div>
                    <div class="implicitMod">Gövde Zırhı: Gain Maximum Energy Shield equal to 50% of total Strength Requirements of Equipped Armour Items</div>
                    <div class="implicitMod">Ayakkabı: Hits against you have no Critical Damage Bonus while on Consecrated Ground</div>
                    <div class="bondedMod">Bağlı:</div>
                    <div class="bondedMod">Başlık: Ruha +20</div>
                    <div class="bondedMod">Gövde Zırhı: Kuvvete +20</div>
                </div>
                <div class="default fst-italic">
                    Bir silah veya zırhtaki boş bir takviye yuvasına yerleştirip etkisini o eşyaya uygula.
                </div>
            </div>
        </div>
        """
        parsed_rune = parse_poe2db_item_html(rune_html)
        assert parsed_rune is not None
        ckey = ItemDetailsClient.cache_key(rune_quote, "tr")
        win.set_market_item_detail_preview(ckey, parsed_rune)
        app.processEvents()

        assert popup.isVisible()
        assert popup.title_lbl.text() == "Emergent Vigour"
        assert popup.base_lbl.text() == "Filizlenen Kuvveti"
        assert "poe2db.tw" in popup.seller_lbl.text()
        assert "Bağlı:" in popup.implicits_lbl.text()
        assert "Ruha +20" in popup.implicits_lbl.text()
        assert popup.descr_lbl.isVisible()
        assert "boş bir takviye yuvasına" in popup.descr_lbl.text()
        assert not popup.mods_widget.isVisible()

        out_popup = Path(
            "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
            "ca523889-718d-48fe-929e-f06a9b1f1e25/market_detail_hover_preview.png"
        )
        if out_popup.parent.exists():
            popup.grab().save(str(out_popup))

        # Leave hides popup and resets icon border
        win.eventFilter(win.market_detail_hover_box, QEvent(QEvent.Type.Leave))
        app.processEvents()
        assert not popup.isVisible()
        assert "#2F3647" in win.market_detail_icon.styleSheet()

        win.close()
        win.deleteLater()
        app.processEvents()
    finally:
        set_language(prev_lang)



