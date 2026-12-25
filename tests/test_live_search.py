"""Unit and offscreen Qt tests for in-app WebSocket Live Search (v1.32.0)."""

from __future__ import annotations

import json

import httpx
from PySide6.QtWidgets import QApplication

from poe2_exalt_overlay.i18n import set_language
from poe2_exalt_overlay.models import CurrencyRates, TradeListing
from poe2_exalt_overlay.trade_client import Trade2Client
from poe2_exalt_overlay.ui.live_search_window import LiveSearchWindow, build_live_ws_url


def test_build_live_ws_url_encodes_league_and_query_id() -> None:
    url = build_live_ws_url("Conquerors of Wraeclast", "abc/123")
    assert url == "wss://pathofexile2.com/api/trade/live/poe2/Conquerors%20of%20Wraeclast/abc%2F123"


def test_trade_client_create_search_and_fetch_listings_by_ids() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path.startswith("/api/trade/search/poe2/"):
            return httpx.Response(200, json={"id": "LIVE_QID", "total": 5, "result": ["x1"]})
        if req.method == "GET" and req.url.path == "/api/trade/fetch/x1,x2":
            assert req.url.params.get("query") == "LIVE_QID"
            assert req.url.params.get("realm") == "poe2"
            return httpx.Response(
                200,
                json={
                    "result": [
                        {
                            "id": "x1",
                            "listing": {
                                "account": {"name": "Speedy#100"},
                                "indexed": "2026-12-20T12:00:00Z",
                                "price": {"amount": 4, "currency": "divine"},
                                "fee": 500,
                                "method": "securable",
                                "hideout_token": "ht_live_1",
                            },
                            "item": {
                                "rarity": "Unique",
                                "name": "Sable Edge",
                                "typeLine": "Covetous Blade",
                                "ilvl": 75,
                                "explicitMods": ["300% increased Physical Damage"],
                            },
                        },
                        {
                            "id": "x2",
                            "listing": {
                                "account": {"name": "Fast#200"},
                                "indexed": "2026-12-20T12:00:02Z",
                                "price": {"amount": 15, "currency": "exalted"},
                                "fee": 80,
                                "method": "securable",
                                "hideout_token": "ht_live_2",
                            },
                            "item": {
                                "rarity": "Rare",
                                "name": "Doom Edge",
                                "typeLine": "Flourished Longsword",
                                "ilvl": 62,
                            },
                        },
                    ]
                },
            )
        return httpx.Response(404)

    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        currency_to_exalted={"exalted": 1.0, "divine": 120.0},
        exalted_per_divine=120.0,
    )
    client = Trade2Client(poesessid="sess_tok", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    qid, live_url, err = client.create_trade_search("Conquerors of Wraeclast", {"query": {}}, live=True)
    assert err == ""
    assert qid == "LIVE_QID"
    assert live_url == "https://pathofexile2.com/trade/search/poe2/Conquerors%20of%20Wraeclast/LIVE_QID/live"

    items = client.fetch_listings_by_ids("Conquerors of Wraeclast", qid, ["x1", "x2"], rates)
    assert len(items) == 2
    assert items[0].item_name == "Sable Edge (Covetous Blade)"
    assert items[0].hideout_token == "ht_live_1"
    assert items[0].exalted_value == 480.0
    assert items[1].seller == "Fast#200"


def test_live_search_window_feed_gone_no_sess_and_i18n() -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")
    win = LiveSearchWindow()

    # Empty POESESSID shows warning banner + Settings button without opening socket
    win.start_session("Conquerors of Wraeclast", "Q1", "https://pathofexile2.com/trade/search/poe2/Standard/Q1/live", "")
    assert win.banner_frame.isHidden() is False
    assert win.settings_btn.isHidden() is False
    assert "POESESSID" in win.status_pill.text()

    # Receive auth/new/gone WebSocket messages directly
    received: list[tuple[str, str, list[str]]] = []
    win.new_ids_received.connect(lambda lg, qid, ids: received.append((lg, qid, ids)))
    win._league = "Standard"
    win._query_id = "Q2"
    win._on_ws_message(json.dumps({"auth": True}))
    assert "CANLI" in win.status_pill.text()

    win._on_ws_message(json.dumps({"new": ["id_a", "id_b"]}))
    assert received == [("Standard", "Q2", ["id_a", "id_b"])]

    lst = TradeListing(
        listing_id="id_a",
        seller="Seller#1",
        indexed="2026-12-20T12:00:00Z",
        age_text="2s ago",
        original_amount=4.0,
        original_currency="divine",
        exalted_value=480.0,
        divine_value=4.0,
        item_name="Sable Edge (Covetous Blade)",
        hideout_token="ht_1",
    )
    win.add_listings([lst])
    assert win.feed_table.rowCount() == 1
    assert "Sable Edge" in win.feed_table.item(0, 1).text()

    # Dedup same listing_id
    win.add_listings([lst])
    assert win.feed_table.rowCount() == 1

    # Mark gone dims row with [SATILDI]
    win._on_ws_message(json.dumps({"gone": ["id_a"]}))
    assert "SATILDI" in win.feed_table.item(0, 1).text()

    # Language switching
    set_language("en")
    win.retranslate_ui()
    assert "Live Search" in win.windowTitle()
    set_language("zh")
    win.retranslate_ui()
    assert "实时搜索" in win.windowTitle()
    set_language("tr")
    win.close()


def test_live_search_filter_studio_payload_prefill_deals_and_preview() -> None:
    from pathlib import Path
    from poe2_exalt_overlay.stat_matcher import StatMatcher
    from poe2_exalt_overlay.ui.live_search_window import (
        LiveSearchFilterSpec,
        LiveStatFilterSpec,
        build_live_search_payload,
    )

    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")

    matcher = StatMatcher()
    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_divine=304.7,
        exalted_per_chaos=10.7,
        currency_to_exalted={"exalted": 1.0, "chaos": 10.7, "divine": 304.7},
    )

    spec = LiveSearchFilterSpec(
        query_text="Painter's Servant Runemastered Torn Gloves",
        item_class="Gloves",
        rarity="unique",
        max_price=5.0,
        price_currency="chaos",
        instant_only=True,
        hide_above_cap=True,
        min_ilvl=60,
        max_req_level=70,
        stats=[
            LiveStatFilterSpec(stat_id="explicit.stat_3372524247", min_val=30.0, max_val=45.0),
        ],
    )
    payload = build_live_search_payload(spec, matcher)
    q = payload["query"]
    assert q["name"] == "Painter's Servant"
    assert q["type"] == "Runemastered Torn Gloves"
    assert q["status"] == {"option": "securable"}
    assert q["filters"]["type_filters"]["filters"]["category"] == {"option": "armour.gloves"}
    assert q["filters"]["type_filters"]["filters"]["rarity"] == {"option": "unique"}
    assert q["filters"]["trade_filters"]["filters"]["price"] == {"max": 5.0, "option": "chaos"}
    assert q["filters"]["type_filters"]["filters"]["ilvl"] == {"min": 60}
    assert q["filters"]["req_filters"]["filters"]["lvl"] == {"max": 70}
    assert q["stats"] == [{"type": "and", "filters": [{"id": "explicit.stat_3372524247", "value": {"min": 30.0, "max": 45.0}}]}]

    # Window prefill + deal highlighting + hide_above_cap check
    win = LiveSearchWindow()
    win.set_catalog_provider(matcher)
    win.set_rates(rates)
    win.prefill_from_payload(payload, label="Painter's Servant")
    win.flt_hide_over_chk.setChecked(True)
    rebuilt = win.build_current_payload()
    assert rebuilt["query"]["filters"]["trade_filters"]["filters"]["price"] == {"max": 5.0, "option": "chaos"}
    assert rebuilt["query"]["filters"]["type_filters"]["filters"]["category"] == {"option": "armour.gloves"}
    assert len(win._stat_rows) == 1

    emitted: list[dict] = []
    win.search_requested.connect(emitted.append)
    win._on_apply_filters_clicked()
    assert len(emitted) == 1

    # 5 Chaos * 10.7 = 53.5 Ex cap -> 32.1 Ex is a DEAL, 90 Ex is hidden!
    deal_lst = TradeListing(
        listing_id="d1",
        seller="FastSeller#11",
        indexed="2026-12-22T20:00:00Z",
        age_text="4sn",
        original_amount=3.0,
        original_currency="chaos",
        exalted_value=32.1,
        divine_value=0.11,
        item_name="Painter's Servant (Runemastered Torn Gloves)",
        item_level=68,
        hideout_token="ht_d1",
    )
    over_lst = TradeListing(
        listing_id="d2",
        seller="Expensive#22",
        indexed="2026-12-22T20:00:01Z",
        age_text="6sn",
        original_amount=90.0,
        original_currency="exalted",
        exalted_value=90.0,
        divine_value=0.30,
        item_name="Painter's Servant (Runemastered Torn Gloves)",
        item_level=70,
        hideout_token="ht_d2",
    )
    win.add_listings([deal_lst, over_lst])
    assert win.feed_table.rowCount() == 1
    assert "FIRSAT" in win.feed_table.item(0, 1).text()

    # Render visual preview
    win._league = "Conquerors of Wraeclast"
    win._query_id = "LIVE_DEMO"
    win._on_ws_message(json.dumps({"auth": True}))
    win.resize(960, 560)
    win.show()
    app.processEvents()
    out = Path(
        "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
        "ca523889-718d-48fe-929e-f06a9b1f1e25/live_search_studio_preview.png"
    )
    win.grab().save(str(out))
    assert out.is_file()
    win.close()


def test_v141_toggle_styles_and_format_payload_conditions() -> None:
    from poe2_exalt_overlay.ui.live_search_window import format_payload_conditions

    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")

    win = LiveSearchWindow()

    # Verify ON vs OFF visual distinction for all 3 toggle buttons
    for btn, expected_on_hex in (
        (win.pin_btn, "#3D3014"),
        (win.sound_btn, "#123326"),
        (win.filter_toggle_btn, "#1C2A42"),
    ):
        btn.setChecked(True)
        app.processEvents()
        on_ss = btn.styleSheet()
        on_txt = btn.text()
        on_tip = btn.toolTip()

        btn.setChecked(False)
        app.processEvents()
        off_ss = btn.styleSheet()
        off_txt = btn.text()
        off_tip = btn.toolTip()

        assert on_ss != off_ss
        assert expected_on_hex in on_ss
        assert "#141821" in off_ss
        assert "●" in on_txt
        assert "○" in off_txt
        assert "AÇIK" in on_tip
        assert "KAPALI" in off_tip

    # format_payload_conditions produces concise readable chips
    payload = {
        "query": {
            "name": "Painter's Servant",
            "status": {"option": "securable"},
            "filters": {
                "type_filters": {
                    "filters": {
                        "rarity": {"option": "unique"},
                        "category": {"option": "armour.gloves"},
                    }
                },
                "trade_filters": {"filters": {"price": {"max": 5.0, "option": "chaos"}}},
                "misc_filters": {"filters": {"ilvl": {"min": 60}}},
                "req_filters": {"filters": {"lvl": {"max": 70}}},
                "equipment_filters": {"filters": {"dps": {"min": 150}}},
            },
            "stats": [
                {
                    "type": "and",
                    "filters": [
                        {"id": "explicit.stat_1", "value": {"min": 30, "max": 45}},
                        {"id": "explicit.stat_2", "value": {"min": 20}},
                        {"id": "explicit.stat_3", "value": {"max": 10}},
                        {"id": "explicit.stat_4"},
                    ],
                }
            ],
        }
    }
    chips = format_payload_conditions(
        payload,
        stat_labels={
            "explicit.stat_1": "Fire Resistance",
            "explicit.stat_2": "Cold Resistance",
            "explicit.stat_3": "Req Str",
            "explicit.stat_4": "Life",
        },
        max_stat_chips=3,
    )
    assert "Unique" in chips
    assert "Gloves" in chips
    assert "≤ 5 chaos" in chips
    assert "iLvl ≥ 60" in chips
    assert "Lvl ≤ 70" in chips
    assert "DPS ≥ 150" in chips
    assert "Instant" in chips
    assert "Fire Resistance 30–45" in chips
    assert "Cold Resistance ≥ 20" in chips
    assert "Req Str ≤ 10" in chips
    assert "+1 stat" in chips
    win.close()


def test_v141_multi_watch_concurrent_routing_summary_and_dock_preview() -> None:
    from pathlib import Path
    from poe2_exalt_overlay.ui.ingame_dock import IngameDockWidget

    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")

    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_divine=304.7,
        exalted_per_chaos=10.7,
        currency_to_exalted={"exalted": 1.0, "chaos": 10.7, "divine": 304.7},
    )
    win = LiveSearchWindow()
    win.set_rates(rates)
    win.pin_btn.setChecked(True)
    win.sound_btn.setChecked(True)
    win.filter_toggle_btn.setChecked(False)
    win.set_filters_visible(False)

    summaries: list[tuple[int, int, object]] = []
    win.watch_summary_changed.connect(lambda a, u, l: summaries.append((a, u, l)))
    received_ids: list[tuple[str, str, list[str]]] = []
    win.new_ids_received.connect(lambda lg, qid, ids: received_ids.append((lg, qid, ids)))

    p1 = {
        "query": {
            "name": "Painter's Servant",
            "status": {"option": "securable"},
            "filters": {
                "type_filters": {
                    "filters": {
                        "rarity": {"option": "unique"},
                        "category": {"option": "armour.gloves"},
                    }
                },
                "trade_filters": {"filters": {"price": {"max": 5.0, "option": "chaos"}}},
                "misc_filters": {"filters": {"ilvl": {"min": 60}}},
            },
            "stats": [
                {"type": "and", "filters": [{"id": "explicit.stat_fire", "value": {"min": 30, "max": 45}}]}
            ],
        }
    }
    p2 = {
        "query": {
            "name": "Astramentis",
            "status": {"option": "securable"},
            "filters": {
                "type_filters": {
                    "filters": {
                        "rarity": {"option": "unique"},
                        "category": {"option": "accessory.amulet"},
                    }
                },
                "trade_filters": {"filters": {"price": {"max": 2.0, "option": "divine"}}},
            },
        }
    }
    win._stat_label_map["explicit.stat_fire"] = "Fire Resistance"

    wid1 = win.add_or_update_watch(
        "Conquerors of Wraeclast",
        "Q_GLOVES",
        "https://pathofexile2.com/trade/search/poe2/Conquerors/Q_GLOVES/live",
        "sess_tok",
        label="Painter's Servant",
        query_payload=p1,
        hide_above_cap=False,
        auto_open=False,
    )
    wid2 = win.add_or_update_watch(
        "Conquerors of Wraeclast",
        "Q_AMULET",
        "https://pathofexile2.com/trade/search/poe2/Conquerors/Q_AMULET/live",
        "sess_tok",
        label="Astramentis",
        query_payload=p2,
        hide_above_cap=False,
        auto_open=False,
    )
    assert wid1 != wid2
    assert len(win._watches) == 2

    # Concurrent auth & independent new messages
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid1)
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid2)
    assert win.active_watch_count() == 2

    win._on_ws_message(json.dumps({"new": ["g1", "g2"]}), watch_id=wid1)
    win._on_ws_message(json.dumps({"new": ["a1"]}), watch_id=wid2)
    assert ("Conquerors of Wraeclast", "Q_GLOVES", ["g1", "g2"]) in received_ids
    assert ("Conquerors of Wraeclast", "Q_AMULET", ["a1"]) in received_ids

    g1 = TradeListing(
        listing_id="g1",
        seller="FastHands#10",
        indexed="2026-12-22T20:40:00Z",
        age_text="3sn",
        original_amount=3.0,
        original_currency="chaos",
        exalted_value=32.1,
        divine_value=0.11,
        item_name="Painter's Servant (Torn Gloves)",
        item_level=68,
        hideout_token="ht_g1",
    )
    g2 = TradeListing(
        listing_id="g2",
        seller="OldSeller#99",
        indexed="2026-12-22T20:39:40Z",
        age_text="22sn",
        original_amount=5.0,
        original_currency="chaos",
        exalted_value=53.5,
        divine_value=0.18,
        item_name="Painter's Servant (Torn Gloves)",
        item_level=62,
        hideout_token="ht_g2",
    )
    a1 = TradeListing(
        listing_id="a1",
        seller="GemSnipe#7",
        indexed="2026-12-22T20:40:05Z",
        age_text="1sn",
        original_amount=1.5,
        original_currency="divine",
        exalted_value=457.0,
        divine_value=1.5,
        item_name="Astramentis (Stellar Amulet)",
        item_level=78,
        hideout_token="ht_a1",
    )

    win.add_listings_for_query("Q_GLOVES", [g1, g2])
    win.add_listings_for_query("Q_AMULET", [a1])

    s1 = win._watches[wid1]
    s2 = win._watches[wid2]
    assert s1.table is not None and s1.table.rowCount() == 2
    assert s2.table is not None and s2.table.rowCount() == 1
    assert win.total_unread_count() == 3
    assert win.quick_snipe_bar.isHidden() is False
    assert "Astramentis" in win.quick_snipe_lbl.text()

    # Check summary emission
    last_active, last_unread, last_lst = summaries[-1]
    assert last_active == 2
    assert last_unread == 3
    assert last_lst is a1

    # Marking g2 gone affects only watch 1 and decrements unread count
    win._on_ws_message(json.dumps({"gone": ["g2"]}), watch_id=wid1)
    assert s1.unread_count == 1
    assert s2.unread_count == 1
    assert win.total_unread_count() == 2
    assert "SATILDI" in s1.table.item(1, 1).text()
    assert "SATILDI" not in s2.table.item(0, 1).text()

    # Render multi-watch dark-theme preview PNG
    out_dir = Path(
        "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
        "ca523889-718d-48fe-929e-f06a9b1f1e25"
    )
    win.resize(1020, 620)
    win.show()
    app.processEvents()
    multi_png = out_dir / "live_multi_watch_preview.png"
    win.grab().save(str(multi_png))
    assert multi_png.is_file()

    # mark_all_read clears unread counts and emits 0
    win.mark_all_read()
    assert win.total_unread_count() == 0
    assert summaries[-1][1] == 0
    win.close()

    # --- IngameDockWidget live pill & 1-click Hideout micro-button ---
    dock = IngameDockWidget()
    dock.set_hud_enabled(True)
    dock.update_hud_telemetry(
        div_rate=304.7,
        chaos_rate=10.7,
        map_timer_text="02:14",
        zone_state="map",
        maps_per_hr=14.0,
        deaths=0,
        build_ok=False,
    )

    ho_emitted: list[object] = []
    click_emitted: list[bool] = []
    dock.live_quick_hideout_requested.connect(ho_emitted.append)
    dock.live_search_clicked.connect(lambda: click_emitted.append(True))

    # Idle
    dock.set_live_status(0, 0, None)
    assert dock.live_pill_btn.objectName() == "DockLivePillIdle"
    assert dock.live_pill_btn.text() == "⚡ Canlı"
    assert dock.live_quick_ho_btn.isHidden() is True

    # Active watching (0 unread)
    dock.set_live_status(2, 0, None)
    assert dock.live_pill_btn.objectName() == "DockLivePillActive"
    assert dock.live_pill_btn.text() == "⚡ 2 Canlı"
    assert dock.live_quick_ho_btn.isHidden() is True

    # Unread drop waiting
    dock.set_live_status(2, 1, a1)
    assert dock.live_pill_btn.objectName() == "DockLivePillUnread"
    assert dock.live_pill_btn.text() == "⚡ 1 Yeni!"
    assert dock.live_quick_ho_btn.isHidden() is False
    assert "Astramentis" in dock.live_pill_btn.toolTip()
    assert "GemSnipe#7" in dock.live_quick_ho_btn.toolTip()

    # Click signals
    dock.live_pill_btn.click()
    dock.live_quick_ho_btn.click()
    assert click_emitted == [True]
    assert ho_emitted == [a1]

    # Render dock bar dark-theme preview PNG
    dock.show()
    app.processEvents()
    dock_png = out_dir / "ingame_dock_live_preview.png"
    dock.grab().save(str(dock_png))
    assert dock_png.is_file()
    dock.close()


def test_v142_collapsed_dock_truthful_ws_and_fallback_poll() -> None:
    from pathlib import Path
    from poe2_exalt_overlay.ui.ingame_dock import IngameDockWidget

    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")

    # 1. fetch_listings_by_ids_detailed & poll_newest_listings
    seen_sorts: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path.startswith("/api/trade/fetch/"):
            return httpx.Response(429, json={"error": {"message": "Rate limit"}})
        if req.method == "POST" and req.url.path.startswith("/api/trade/search/poe2/"):
            body = json.loads(req.content.decode())
            seen_sorts.append(body.get("sort"))
            return httpx.Response(200, json={"id": "POLL_Q", "total": 327, "result": []})
        return httpx.Response(404)

    rates = CurrencyRates(league="Standard", currency_to_exalted={"exalted": 1.0, "chaos": 10.0})
    client = Trade2Client(poesessid="sess_tok", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    items, ferr = client.fetch_listings_by_ids_detailed("Standard", "Q1", ["bad1"], rates)
    assert items == []
    assert "429" in ferr

    poll_res = client.poll_newest_listings("Standard", {"query": {"name": "Painter's Servant"}, "sort": {"price": "asc"}}, rates)
    assert poll_res.total == 327
    assert seen_sorts == [{"indexed": "desc"}]

    # 2. Truthful WS auth status + diagnostics + fallback poll baseline/new/manual
    win = LiveSearchWindow()
    win.set_rates(rates)
    p1 = {
        "query": {
            "status": {"option": "available"},
            "name": "Painter's Servant",
            "type": "Runemastered Torn Gloves",
            "filters": {"type_filters": {"filters": {"rarity": {"option": "unique"}}}},
        }
    }
    wid = win.add_or_update_watch(
        "Conquerors of Wraeclast",
        "Q_PS",
        "https://pathofexile2.com/trade/search/poe2/Conquerors/Q_PS/live",
        "sess_tok",
        label="Painter's Servant",
        query_payload=p1,
        auto_open=False,
    )
    sess = win._watches[wid]

    # Connected without auth:true must NOT show green CANLI
    win._on_watch_connected(wid)
    assert sess.auth_ok is False
    assert "DOĞRULANIYOR" in win.status_pill.text()
    assert "doğrulama bekleniyor" in sess.diag_lbl.text()

    # auth:false surfaces 401 + banner
    win._on_ws_message(json.dumps({"auth": False}), watch_id=wid)
    assert sess.auth_ok is False
    assert "401" in sess.status_lbl.text()
    assert win.banner_frame.isHidden() is False

    # auth:true verifies WS -> green CANLI
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid)
    assert sess.auth_ok is True
    assert "CANLI" in win.status_pill.text()
    assert "doğrulandı" in sess.diag_lbl.text()

    # poll_btn ON/OFF unmistakable styling
    win.poll_btn.setChecked(True)
    app.processEvents()
    assert "#122A33" in win.poll_btn.styleSheet()
    assert "●" in win.poll_btn.text()
    win.poll_btn.setChecked(False)
    app.processEvents()
    assert "#141821" in win.poll_btn.styleSheet()
    assert "○" in win.poll_btn.text()
    win.poll_btn.setChecked(True)

    # ws_ids_received + report_fetch_error visible on card diagnostic line
    win._on_ws_message(json.dumps({"new": ["x1", "x2"]}), watch_id=wid)
    assert sess.ws_ids_received == 2
    assert "ID: 2" in sess.diag_lbl.text()
    win.report_fetch_error("Q_PS", "HTTP 429 rate limit")
    assert "HTTP 429" in sess.diag_lbl.text()

    # First auto-poll baseline-seeds silently (0 unread alert)
    old_lst = TradeListing(
        listing_id="ps_old",
        seller="Old#1",
        indexed="2026-12-22T20:00:00Z",
        age_text="12dk",
        original_amount=2.0,
        original_currency="chaos",
        exalted_value=20.0,
        divine_value=0.07,
        item_name="Painter's Servant (Runemastered Torn Gloves)",
        hideout_token="ht_old",
    )
    new_lst = TradeListing(
        listing_id="ps_new",
        seller="Fresh#9",
        indexed="2026-12-22T20:59:00Z",
        age_text="5sn",
        original_amount=3.0,
        original_currency="chaos",
        exalted_value=30.0,
        divine_value=0.10,
        item_name="Painter's Servant (Runemastered Torn Gloves)",
        hideout_token="ht_new",
    )
    assert win.add_polled_listings("Q_PS", [old_lst], total=327, force_show=False) == 0
    assert win.total_unread_count() == 0
    assert "327" in sess.diag_lbl.text()

    # Second auto-poll detects ps_new as real NEW drop!
    assert win.add_polled_listings("Q_PS", [new_lst, old_lst], total=328, force_show=False) == 1
    assert win.total_unread_count() == 1
    assert sess.table is not None and sess.table.rowCount() == 1
    win.close()

    # 3. Collapsed mini-dock ([PoE2 »]) shows ⚡ N! + 1-click Hideout right below it!
    dock = IngameDockWidget()
    dock.set_hud_enabled(True)
    dock.set_collapsed(True)
    app.processEvents()
    assert dock.collapsed_live_wrap.isHidden() is False
    assert dock.hud_wrap.isHidden() is True
    assert dock.collapsed_live_btn.text() == "⚡"
    assert dock.collapsed_ho_btn.isHidden() is True

    # Active watching (0 unread)
    dock.set_live_status(1, 0, None)
    assert dock.collapsed_live_btn.text() == "⚡ 1"
    assert dock.collapsed_ho_btn.isHidden() is True

    # New listing arrived while collapsed!
    ho_clicks: list[object] = []
    open_clicks: list[bool] = []
    dock.live_quick_hideout_requested.connect(ho_clicks.append)
    dock.live_search_clicked.connect(lambda: open_clicks.append(True))

    dock.set_live_status(1, 2, new_lst)
    app.processEvents()
    assert dock.collapsed_live_btn.text() == "⚡ 2!"
    assert dock.collapsed_live_btn.objectName() == "DockLivePillUnread"
    assert dock.collapsed_ho_btn.isHidden() is False
    assert dock.collapsed_ho_btn.text() == "Hideout"
    assert "Painter's Servant" in dock.collapsed_ho_btn.toolTip()

    dock.collapsed_live_btn.click()
    dock.collapsed_ho_btn.click()
    assert open_clicks == [True]
    assert ho_clicks == [new_lst]

    out_dir = Path(
        "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
        "ca523889-718d-48fe-929e-f06a9b1f1e25"
    )
    dock.show()
    app.processEvents()
    col_png = out_dir / "ingame_dock_collapsed_live_preview.png"
    dock.grab().save(str(col_png))
    assert col_png.is_file()
    dock.close()


def test_v148_listing_expiry_check_passive_display_and_removal() -> None:
    from pathlib import Path
    from PySide6.QtWidgets import QPushButton

    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")

    # 1. Trade2Client.check_listings_availability: mixed alive + null expired, 400 fallback, 429 safe
    fetch_calls: list[str] = []
    mode = {"state": "mixed"}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path.startswith("/api/trade/search/poe2/"):
            return httpx.Response(
                200,
                json={"id": "POLL_EXP", "total": 2, "result": ["alive1", "other2"]},
            )
        if req.method == "GET" and req.url.path.startswith("/api/trade/fetch/"):
            fetch_calls.append(str(req.url))
            st = mode["state"]
            if st == "rate_limit":
                return httpx.Response(429, json={"error": {"message": "Rate limit"}})
            if st == "stale_qid" and req.url.params.get("query") == "OLD_QID":
                return httpx.Response(400, json={"error": {"message": "Query has expired"}})
            ids = req.url.path.split("/fetch/", 1)[1].split(",")
            result = []
            for lid in ids:
                if lid == "alive1":
                    result.append(
                        {
                            "id": "alive1",
                            "listing": {
                                "account": {"name": "SellerLive#1"},
                                "indexed": "2026-12-23T18:00:00Z",
                                "price": {"amount": 5, "currency": "chaos"},
                                "fee": 120,
                                "method": "securable",
                                "hideout_token": "ht_refreshed",
                            },
                            "item": {
                                "rarity": "Unique",
                                "name": "Agnar",
                                "typeLine": "Vampiric Longsword",
                                "ilvl": 72,
                            },
                        }
                    )
                else:
                    result.append(None)
            return httpx.Response(200, json={"result": result})
        return httpx.Response(404)

    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_chaos=11.8,
        currency_to_exalted={"exalted": 1.0, "chaos": 11.8},
    )
    client = Trade2Client(poesessid="sess_tok", http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    # poll_newest_listings captures all_result_ids
    poll_res = client.poll_newest_listings("Conquerors of Wraeclast", {"query": {"name": "Agnar"}}, rates, max_listings=1)
    assert poll_res.all_result_ids == ["alive1", "other2"]
    assert poll_res.query_id == "POLL_EXP"

    # Mixed HTTP 200 -> alive1 refreshed, dead1 expired
    alive_map, expired_set, err = client.check_listings_availability(
        "Conquerors of Wraeclast",
        "Q_EXP",
        ["alive1", "dead1"],
        rates,
    )
    assert err == ""
    assert "alive1" in alive_map
    assert alive_map["alive1"].hideout_token == "ht_refreshed"
    assert expired_set == {"dead1"}

    # Stale query_id 400 -> retries once without ?query=
    fetch_calls.clear()
    mode["state"] = "stale_qid"
    alive_map2, expired_set2, err2 = client.check_listings_availability(
        "Conquerors of Wraeclast",
        "OLD_QID",
        ["alive1", "dead2"],
        rates,
    )
    assert err2 == ""
    assert len(fetch_calls) == 2
    assert "query=OLD_QID" in fetch_calls[0]
    assert "query=" not in fetch_calls[1]
    assert "alive1" in alive_map2
    assert expired_set2 == {"dead2"}

    # HTTP 429 -> NEVER marks items expired
    mode["state"] = "rate_limit"
    alive_map3, expired_set3, err3 = client.check_listings_availability(
        "Conquerors of Wraeclast",
        "Q_EXP",
        ["alive1"],
        rates,
    )
    assert alive_map3 == {}
    assert expired_set3 == set()
    assert "429" in err3

    # 2. LiveSearchWindow reconciliation, passive rendering, token refresh, per-row & bulk removal
    win = LiveSearchWindow()
    win.set_rates(rates)
    p1 = {
        "query": {
            "name": "Agnar",
            "status": {"option": "available"},
            "filters": {
                "type_filters": {"filters": {"rarity": {"option": "unique"}}},
                "trade_filters": {"filters": {"price": {"max": 15.0, "option": "chaos"}}},
            },
        }
    }
    wid = win.add_or_update_watch(
        "Conquerors of Wraeclast",
        "Q_AGNAR",
        "https://pathofexile2.com/trade/search/poe2/Conquerors/Q_AGNAR/live",
        "sess_tok",
        label="Agnar",
        query_payload=p1,
        auto_open=False,
    )
    sess = win._watches[wid]
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid)

    l_active = TradeListing(
        listing_id="a1",
        seller="LiveSeller#101",
        indexed="2026-12-23T18:00:00Z",
        age_text="<1dk",
        original_amount=5.0,
        original_currency="chaos",
        exalted_value=59.0,
        divine_value=0.19,
        item_name="Agnar (Vampiric Longsword)",
        hideout_token="ht_old",
    )
    l_exp = TradeListing(
        listing_id="e1",
        seller="OldSeller#202",
        indexed="2026-12-23T17:40:00Z",
        age_text="20dk",
        original_amount=6.0,
        original_currency="chaos",
        exalted_value=70.8,
        divine_value=0.23,
        item_name="Agnar (Vampiric Longsword)",
        hideout_token="ht_dead",
    )
    l_dismiss = TradeListing(
        listing_id="d1",
        seller="Dismissed#303",
        indexed="2026-12-23T17:50:00Z",
        age_text="10dk",
        original_amount=9.0,
        original_currency="chaos",
        exalted_value=106.2,
        divine_value=0.35,
        item_name="Agnar (Vampiric Longsword)",
        hideout_token="ht_dis",
    )
    win.add_listings_for_query("Q_AGNAR", [l_active, l_exp, l_dismiss])
    assert sess.table is not None and sess.table.rowCount() == 3
    assert win.check_expiry_btn.isEnabled() is True
    assert win.clear_expired_btn.isHidden() is True

    # Poll with complete result set (len >= total) marks missing e1 expired with 0 extra fetch!
    verify_emitted: list[tuple[str, str, list[str], bool]] = []
    win.verify_listings_requested.connect(lambda lg, qid, ids, man: verify_emitted.append((lg, qid, ids, man)))
    win.add_polled_listings(
        "Q_AGNAR",
        [l_active, l_dismiss],
        total=2,
        all_result_ids=["a1", "d1"],
        fresh_query_id="POLL_1",
    )
    assert verify_emitted == []
    assert "e1" in sess.expired_ids
    assert win.clear_expired_btn.isHidden() is False
    assert "(1)" in win.clear_expired_btn.text()
    assert sess.clear_expired_btn is not None and sess.clear_expired_btn.isHidden() is False

    # Poll with total > len(all_result_ids) emits verify_listings_requested for unverified active IDs
    win.add_polled_listings(
        "Q_AGNAR",
        [l_active],
        total=50,
        all_result_ids=["a1"],
        fresh_query_id="POLL_2",
    )
    assert len(verify_emitted) == 1
    assert verify_emitted[0][1] == "POLL_2"
    assert verify_emitted[0][2] == ["d1"]
    assert verify_emitted[0][3] is False

    # apply_availability_check refreshes hideout_token on alive listing and marks dead IDs expired
    refreshed_a1 = TradeListing(
        listing_id="a1",
        seller="LiveSeller#101",
        indexed="2026-12-23T18:01:00Z",
        age_text="1dk",
        original_amount=5.0,
        original_currency="chaos",
        exalted_value=59.0,
        divine_value=0.19,
        item_name="Agnar (Vampiric Longsword)",
        hideout_token="ht_fresh_token",
    )
    win.apply_availability_check(
        "Q_AGNAR",
        alive_listings=[refreshed_a1],
        expired_ids={"d1"},
        manual=True,
    )
    assert l_active.hideout_token == "ht_fresh_token"
    assert "d1" in sess.expired_ids
    assert "(2)" in win.clear_expired_btn.text()

    # Check visual passive state on expired row: tag + strikethrough + disabled Hideout + Quick-Snipe skips expired
    # l_active is at row 0 (inserted last in add_listings reversed), e1 at row 1, d1 at row 2
    assert "SÜRESİ DOLDU" in sess.table.item(1, 1).text()
    assert sess.table.item(1, 1).font().strikeOut() is True
    assert sess.table.item(1, 2).font().strikeOut() is True
    assert "SÜRESİ DOLDU" not in sess.table.item(0, 1).text()
    exp_act_w = sess.table.cellWidget(1, 4)
    exp_btns = exp_act_w.findChildren(QPushButton)
    ho_btn = next(b for b in exp_btns if b.text() == "Hideout")
    assert ho_btn.isEnabled() is False
    assert win.quick_snipe_bar.isHidden() is False
    assert "LiveSeller#101" in win.quick_snipe_lbl.text()

    # Render preview PNG at 960x560 showing active + expired rows with × button and footer controls
    win.set_filters_visible(False)
    win.resize(960, 560)
    win.show()
    app.processEvents()
    out_png = Path(
        "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
        "ca523889-718d-48fe-929e-f06a9b1f1e25/live_search_expiry_preview.png"
    )
    win.grab().save(str(out_png))
    assert out_png.is_file()

    # Per-row remove × removes d1 and remembers it in dismissed_ids so poll doesn't re-add it
    assert win.remove_listing(wid, "d1") is True
    assert "d1" in sess.dismissed_ids
    assert sess.table.rowCount() == 2
    win.add_polled_listings("Q_AGNAR", [l_dismiss], total=1, all_result_ids=["a1"])
    assert sess.table.rowCount() == 2

    # Bulk remove_expired_listings removes ONLY e1, keeping active a1 intact
    assert win.remove_expired_listings(watch_id=wid) == 1
    assert sess.table.rowCount() == 1
    assert "LiveSeller#101" in sess.table.item(0, 3).text()
    assert win.clear_expired_btn.isHidden() is True

    # Marking last active item expired hides Quick-Snipe bar and disables check_expiry_btn
    win.mark_expired(["a1"], watch_id=wid)
    assert win.quick_snipe_bar.isHidden() is True
    assert win.check_expiry_btn.isEnabled() is False
    assert win.clear_expired_btn.isHidden() is False

    # Language switch updates expiry controls and tag
    set_language("en")
    win.retranslate_ui()
    assert "Check Expiry" in win.check_expiry_btn.text()
    assert "Clear Expired (1)" in win.clear_expired_btn.text()
    assert "EXPIRED" in sess.table.item(0, 1).text()

    set_language("zh")
    win.retranslate_ui()
    assert "检查过期" in win.check_expiry_btn.text()
    assert "清理过期 (1)" in win.clear_expired_btn.text()
    assert "已过期" in sess.table.item(0, 1).text()

    set_language("tr")
    win.close()


def test_v149_live_drop_3s_audio_flashing_and_ack() -> None:
    from pathlib import Path
    from unittest.mock import patch

    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap

    from poe2_exalt_overlay.config import AppConfig
    from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
    from poe2_exalt_overlay.ui.ingame_dock import IngameDockWidget
    from poe2_exalt_overlay.ui.theme import DARK_QSS

    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")

    play_calls: list[tuple[tuple, dict]] = []
    stop_calls: list[int] = []
    flash_calls: list[tuple[tuple, dict]] = []

    with (
        patch(
            "poe2_exalt_overlay.ui.live_search_window.play_live_drop_alert",
            side_effect=lambda *a, **kw: (play_calls.append((a, kw)), True)[1],
        ),
        patch(
            "poe2_exalt_overlay.ui.live_search_window.stop_live_drop_alert",
            side_effect=lambda: stop_calls.append(1),
        ),
        patch(
            "poe2_exalt_overlay.ui.live_search_window.flash_window_taskbar",
            side_effect=lambda *a, **kw: (flash_calls.append((a, kw)), True)[1],
        ),
    ):
        win = LiveSearchWindow()
        win.setStyleSheet(DARK_QSS)
        dash = DashboardWindow(AppConfig(language="tr"))
        dash.setStyleSheet(DARK_QSS)
        dock = IngameDockWidget("F9")
        dock.set_hud_enabled(True)
        dock.update_hud_telemetry(div_rate=304.7, chaos_rate=11.8, map_timer_text="02:14", maps_per_hr=14.0)

        dock_col = IngameDockWidget("F9")
        dock_col.set_hud_enabled(True)
        dock_col.set_collapsed(True)

        win.watch_summary_changed.connect(dock.set_live_status)
        win.watch_summary_changed.connect(dock_col.set_live_status)
        win.watch_summary_changed.connect(dash.set_live_alert_status)

        wid = win.add_or_update_watch(
            "Conquerors of Wraeclast",
            "Q_ALERT",
            "https://pathofexile2.com/trade/search/poe2/Conquerors/Q_ALERT/live",
            "sess_tok",
            label="Painter's Servant",
            query_payload={
                "query": {
                    "name": "Painter's Servant",
                    "filters": {
                        "type_filters": {"filters": {"rarity": {"option": "unique"}}},
                        "trade_filters": {"filters": {"price": {"max": 5.0, "option": "divine"}}},
                    },
                }
            },
            auto_open=False,
        )
        sess = win._watches[wid]
        win._on_ws_message(json.dumps({"auth": True}), watch_id=wid)

        drop_item = TradeListing(
            listing_id="drop_1",
            seller="FastSnipe#777",
            indexed="2026-12-23T21:00:00Z",
            age_text="<1dk",
            original_amount=3.0,
            original_currency="divine",
            exalted_value=914.1,
            divine_value=3.0,
            item_name="Painter's Servant (Torn Gloves)",
            hideout_token="ht_live_1",
        )
        win.add_listings_for_query("Q_ALERT", [drop_item])
        app.processEvents()

        # 3.0s audio alert triggered
        assert len(play_calls) == 1
        assert play_calls[0][1].get("enabled") is True
        assert play_calls[0][1].get("duration_s") == 3.0

        # LiveSearchWindow amber pulsing without rebuilding chips
        assert win._alert_pulse_timer.isActive() is True
        assert win._alert_pulse_on is True
        assert "#4A2508" in win.quick_snipe_bar.styleSheet()
        assert "#FFE29A" in sess.card_frame.styleSheet()
        assert "#FF8C1A" in sess.unread_btn.styleSheet()
        chips_before = [
            sess.chips_lay.itemAt(i).widget() for i in range(sess.chips_lay.count())
        ]
        win._on_alert_pulse_tick()
        assert win._alert_pulse_on is False
        assert "#2D1A0B" in win.quick_snipe_bar.styleSheet()
        chips_after = [
            sess.chips_lay.itemAt(i).widget() for i in range(sess.chips_lay.count())
        ]
        assert chips_before == chips_after

        # Dock (expanded & collapsed) amber pulsing + preserves objectName
        assert dock.is_live_alert_flashing() is True
        assert dock.live_pill_btn.objectName() == "DockLivePillUnread"
        assert dock.root.property("alertState") == "unread"
        assert dock.root.property("alertPulse") == "on"
        dock._on_live_alert_pulse_tick()
        assert dock.root.property("alertPulse") == "off"
        dock._on_live_alert_pulse_tick()
        assert dock.root.property("alertPulse") == "on"
        assert dock_col.is_live_alert_flashing() is True
        assert dock_col.collapsed_live_btn.objectName() == "DockLivePillUnread"
        assert dock_col.root.property("alertState") == "unread"

        # Dashboard live_alert_btn & open_live_market_btn amber pulsing
        assert dash.live_alert_btn.isHidden() is False
        assert dash.live_alert_btn.property("alertState") == "unread"
        assert dash.open_live_market_btn.property("alertState") == "unread"
        assert dash.live_alert_btn.property("alertPulse") == "on"
        dash._on_live_alert_pulse_tick()
        assert dash.live_alert_btn.property("alertPulse") == "off"
        dash._on_live_alert_pulse_tick()
        assert dash.live_alert_btn.property("alertPulse") == "on"

        # Put LiveSearchWindow back on pulse-ON for crisp preview screenshot
        win._on_alert_pulse_tick()
        assert win._alert_pulse_on is True

        win.set_filters_visible(False)
        win.resize(960, 420)
        win.show()
        dash.resize(1240, 120)
        dock.show()
        dock_col.show()
        app.processEvents()

        # Programmatic show() must NOT auto-ack unread during the 0.25s guard
        assert win.total_unread_count() == 1

        pm_win = win.grab()
        pm_dock = dock.grab()
        pm_col = dock_col.grab()
        canvas_w = max(pm_win.width(), pm_dock.width(), 980)
        canvas_h = pm_win.height() + pm_dock.height() + pm_col.height() + 92
        canvas = QPixmap(canvas_w, canvas_h)
        canvas.fill(QColor("#0B0E14"))
        p = QPainter(canvas)
        lbl_font = QFont()
        lbl_font.setPixelSize(11)
        lbl_font.setWeight(QFont.Weight.Bold)
        p.setFont(lbl_font)
        p.setPen(QColor("#FFE29A"))
        y = 14
        p.drawText(14, y, "LiveSearchWindow — Pulse ON (Amber Warning Alert)")
        y += 8
        p.drawPixmap(10, y, pm_win)
        y += pm_win.height() + 20
        p.drawText(14, y, "IngameDockWidget (Expanded) — Unread Alert Pulse ON")
        y += 8
        p.drawPixmap(10, y, pm_dock)
        y += pm_dock.height() + 20
        p.drawText(14, y, "IngameDockWidget (Collapsed) — Unread Alert Pulse ON")
        y += 8
        p.drawPixmap(10, y, pm_col)
        p.end()

        out_png = Path(
            "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
            "ca523889-718d-48fe-929e-f06a9b1f1e25/live_drop_alert_flash_preview.png"
        )
        assert canvas.save(str(out_png), "PNG")
        assert out_png.is_file()

        # mark_all_read() stops audio & flash across all 3 surfaces and clears alertState
        stop_calls.clear()
        win.mark_all_read()
        app.processEvents()
        assert win.total_unread_count() == 0
        assert len(stop_calls) >= 1
        assert win._alert_pulse_timer.isActive() is False
        assert dock.is_live_alert_flashing() is False
        assert dock_col.is_live_alert_flashing() is False
        assert dash._live_alert_timer.isActive() is False
        assert dock.root.property("alertState") == "none"
        assert dash.live_alert_btn.property("alertState") == "active"
        assert dash.open_live_market_btn.property("alertState") == "none"

        # Muting stops audio immediately and suppresses sound on subsequent drop while flashing visually
        stop_calls.clear()
        play_calls.clear()
        win.sound_btn.setChecked(False)
        assert len(stop_calls) >= 1
        drop_2 = TradeListing(
            listing_id="drop_2",
            seller="SilentSnipe#888",
            indexed="2026-12-23T21:05:00Z",
            age_text="<1dk",
            original_amount=2.5,
            original_currency="divine",
            exalted_value=761.8,
            divine_value=2.5,
            item_name="Painter's Servant (Torn Gloves)",
            hideout_token="ht_live_2",
        )
        win.add_listings_for_query("Q_ALERT", [drop_2])
        app.processEvents()
        assert play_calls == []
        assert win._alert_pulse_timer.isActive() is True
        assert dock.is_live_alert_flashing() is True

        win.close()
        dash.close()
        dock.close()
        dock_col.close()
    set_language("tr")


def test_v1491_ws_504_transient_friendly_error_and_auto_reconnect() -> None:
    """v1.49.1: HTTP 504/5xx/429 friendly localized warnings, backoff auto-reconnect, 401/403 no retry, 503 signal."""
    from PySide6.QtNetwork import QAbstractSocket

    from poe2_exalt_overlay.i18n import set_language, t
    from poe2_exalt_overlay.ui.live_search_window import LiveSearchWindow

    _app = QApplication.instance() or QApplication([])

    class _FakeWS:
        def __init__(self) -> None:
            self._err = ""
            self._state = QAbstractSocket.SocketState.UnconnectedState
            self.open_calls = 0
            self.close_calls = 0

        def errorString(self) -> str:
            return self._err

        def state(self) -> QAbstractSocket.SocketState:
            return self._state

        def open(self, _req) -> None:
            self.open_calls += 1
            self._state = QAbstractSocket.SocketState.ConnectingState

        def close(self) -> None:
            self.close_calls += 1
            self._state = QAbstractSocket.SocketState.UnconnectedState

        def deleteLater(self) -> None:
            pass

    set_language("tr")
    win = LiveSearchWindow()
    win._poesessid = "sess_v1491"
    emitted_errors: list[tuple[str, int]] = []
    win.ws_error_occurred.connect(lambda msg, code: emitted_errors.append((msg, code)))

    wid1 = win.add_or_update_watch(
        "Fate of the Vaal",
        "Q_LIVE_OK",
        "https://pathofexile2.com/trade2/search/poe2/Fate%20of%20the%20Vaal/Q_LIVE_OK/live",
        "sess_v1491",
        label="Agnar (chaos)",
        auto_open=False,
    )
    wid2 = win.add_or_update_watch(
        "Fate of the Vaal",
        "Q_504",
        "https://pathofexile2.com/trade2/search/poe2/Fate%20of%20the%20Vaal/Q_504/live",
        "sess_v1491",
        label="Agnar (exalted)",
        auto_open=False,
    )
    sess1 = win._watches[wid1]
    sess2 = win._watches[wid2]
    sess1.ws = _FakeWS()
    sess2.ws = _FakeWS()

    # Watch 1 becomes authenticated live
    win._on_ws_message('{"auth": true}', watch_id=wid1)
    assert sess1.auth_ok is True
    assert win.status_pill.text() == t("live.status.live")

    # Watch 2 receives raw Qt HTTP 504 handshake error
    raw_504 = "QWebSocketPrivate::processHandshake: Unhandled http status code: 504 (Gateway Timeout)."
    sess2.ws._err = raw_504
    win._on_watch_error(wid2, None)

    assert "QWebSocketPrivate" not in win.banner_lbl.text()
    assert "504" in win.banner_lbl.text()
    assert win.banner_frame.objectName() == "WarningBanner"
    assert not win.banner_frame.isHidden()
    assert sess2.reconnect_timer is not None and sess2.reconnect_timer.isActive() is True
    assert sess2.reconnect_attempts == 1
    assert sess2.reconnect_next_sec == 5
    assert sess2.status_text == t("live.status.reconnecting")
    assert win._is_watch_active(sess2) is True
    # Global status pill keeps LIVE priority while watch 1 is live
    assert win.status_pill.text() == t("live.status.live")
    assert t("live.diag.reconnecting", sec=5, attempt=1, max_attempts=5) in sess2.diag_lbl.text()
    assert emitted_errors[-1] == (raw_504, 504)

    # HTTP 401 and HTTP 403 must never schedule auto-reconnect
    sess2.ws._err = "QWebSocketPrivate::processHandshake: Unhandled http status code: 401 (Unauthorized)."
    win._on_watch_error(wid2, None)
    assert sess2.status_text == "HTTP 401"
    assert sess2.reconnect_timer.isActive() is False
    assert win.banner_frame.objectName() == "ErrorBanner"

    sess2.ws._err = "QWebSocketPrivate::processHandshake: Unhandled http status code: 403 (Forbidden)."
    win._on_watch_error(wid2, None)
    assert sess2.status_text == "HTTP 403"
    assert sess2.reconnect_timer.isActive() is False
    assert win.banner_frame.objectName() == "ErrorBanner"

    # Successful reconnect (auth: True) clears retry state and banner
    win.start_watch(wid2)
    sess2.ws._err = raw_504
    win._on_watch_error(wid2, None)
    assert sess2.reconnect_attempts == 1
    win._on_ws_message('{"auth": true}', watch_id=wid2)
    assert sess2.reconnect_attempts == 0
    assert sess2.last_ws_error == ""
    assert sess2.reconnect_timer.isActive() is False
    assert win.banner_frame.isHidden() is True

    # Exhausting all 5 transient retries stops retrying and shows ErrorBanner
    sess2.ws._err = raw_504
    for expected_attempt in range(1, 6):
        win._on_watch_error(wid2, None)
        assert sess2.reconnect_attempts == expected_attempt
        assert sess2.reconnect_timer.isActive() is True
    win._on_watch_error(wid2, None)
    assert sess2.reconnect_timer.isActive() is False
    assert win.banner_frame.objectName() == "ErrorBanner"
    assert win.banner_lbl.text() == t("live.err.transient_exhausted", code="HTTP 504 (Gateway Timeout)")
    assert sess2.status_text == t("live.status.error")

    # HTTP 429 uses rate-limit backoff starting at 15s
    win.start_watch(wid2)
    sess2.ws._err = "QWebSocketPrivate::processHandshake: Unhandled http status code: 429 (Too Many Requests)."
    win._on_watch_error(wid2, None)
    assert sess2.reconnect_timer.isActive() is True
    assert sess2.reconnect_next_sec == 15
    assert win.banner_frame.objectName() == "WarningBanner"

    # HTTP 503 emits ws_error_occurred with status 503 for maintenance detection
    sess2.ws._err = "QWebSocketPrivate::processHandshake: Unhandled http status code: 503 (Service Unavailable)."
    win._on_watch_error(wid2, None)
    assert emitted_errors[-1][1] == 503

    # Manual stop_watch while reconnecting cancels timer and sets manual_stop
    assert sess2.reconnect_timer.isActive() is True
    win.stop_watch(wid2)
    assert sess2.manual_stop is True
    assert sess2.reconnect_timer.isActive() is False
    assert sess2.last_ws_error == ""
    assert win.banner_frame.isHidden() is True

    # While watch 2 is live -> unexpected disconnect should schedule reconnect automatically
    win.start_watch(wid2)
    win._on_ws_message('{"auth": true}', watch_id=wid2)
    win._on_watch_disconnected(wid2)
    assert sess2.reconnect_timer.isActive() is True
    assert sess2.status_text == t("live.status.reconnecting")

    win.stop_session()
    win.close()
    set_language("tr")


def test_v1492_live_search_window_minimize_maximize_flags_and_slug_open() -> None:
    """v1.49.2: Minimize/maximize hints, topmost off by default, minimize keeps watches active, H4sI slug decoded."""
    from types import SimpleNamespace

    from PySide6.QtCore import Qt

    from poe2_exalt_overlay.stat_matcher import build_trade_site_url
    from poe2_exalt_overlay.ui.app import PoE2OverlayController
    from poe2_exalt_overlay.ui.live_search_window import LiveSearchWindow

    _app = QApplication.instance() or QApplication([])
    win = LiveSearchWindow()
    flags = win.windowFlags()
    assert bool(flags & Qt.WindowType.WindowMinimizeButtonHint)
    assert bool(flags & Qt.WindowType.WindowMaximizeButtonHint)
    assert bool(flags & Qt.WindowType.WindowCloseButtonHint)
    assert not bool(flags & Qt.WindowType.WindowStaysOnTopHint)

    # Pin toggle turns StayOnTop on/off without losing minimize/maximize hints
    win.pin_btn.setChecked(True)
    flags_pinned = win.windowFlags()
    assert bool(flags_pinned & Qt.WindowType.WindowStaysOnTopHint)
    assert bool(flags_pinned & Qt.WindowType.WindowMinimizeButtonHint)
    assert bool(flags_pinned & Qt.WindowType.WindowMaximizeButtonHint)
    win.pin_btn.setChecked(False)
    flags_unpinned = win.windowFlags()
    assert not bool(flags_unpinned & Qt.WindowType.WindowStaysOnTopHint)
    assert bool(flags_unpinned & Qt.WindowType.WindowMinimizeButtonHint)
    assert bool(flags_unpinned & Qt.WindowType.WindowMaximizeButtonHint)

    # Minimizing must not stop active watches
    wid = win.add_or_update_watch(
        "Fate of the Vaal",
        "Q_MIN",
        "https://pathofexile2.com/trade/search/poe2/Fate%20of%20the%20Vaal/Q_MIN/live",
        "sess_v1492",
        label="Agnar",
        auto_open=False,
    )
    win._on_ws_message('{"auth": true}', watch_id=wid)
    assert win.active_watch_count() == 1
    win.show()
    win.showMinimized()
    _app.processEvents()
    assert win.active_watch_count() == 1

    # _open_overlay_live_search decodes H4sI... slug and registers server query_id via _open_live_query_url
    routed: list[tuple[str, dict, str]] = []
    payload = {
        "query": {
            "status": {"option": "securable"},
            "name": "Agnar",
            "stats": [{"type": "and", "filters": []}],
        },
        "sort": {"price": "asc"},
    }
    slug_url = build_trade_site_url("Fate of the Vaal", payload)
    fake_ctrl = SimpleNamespace(
        live_search_win=win,
        config=SimpleNamespace(poesessid="sess_v1492"),
        _open_live_query_url=lambda lg, pl, label="": routed.append((lg, pl, label)),
        _open_url=lambda _u: (_ for _ in ()).throw(AssertionError("should not fall back to browser")),
        _present_live_search_window=lambda: None,
    )
    PoE2OverlayController._open_overlay_live_search(fake_ctrl, slug_url)
    assert len(routed) == 1
    lg, pl, lbl = routed[0]
    assert lg == "Fate of the Vaal"
    assert pl["query"]["name"] == "Agnar"
    assert pl["sort"] == {"price": "asc"}
    assert lbl == "Agnar"

    win.stop_session()
    win.close()


def test_v150_saved_live_watches_store_restore_paused_and_manual_start(tmp_path) -> None:
    """v1.50.0: LiveWatchStore atomic persistence, paused restore, fresh query registration on ▶, and close preservation."""
    from PySide6.QtNetwork import QAbstractSocket

    from poe2_exalt_overlay.i18n import set_language, t
    from poe2_exalt_overlay.live_watches_store import LiveWatchStore, SavedLiveWatch
    from poe2_exalt_overlay.ui.live_search_window import LiveSearchWindow

    class _FakeWS:
        def __init__(self) -> None:
            self.open_calls = 0
            self.close_calls = 0
            self._state = QAbstractSocket.SocketState.UnconnectedState

        def state(self) -> QAbstractSocket.SocketState:
            return self._state

        def open(self, _req) -> None:
            self.open_calls += 1
            self._state = QAbstractSocket.SocketState.ConnectingState

        def close(self) -> None:
            self.close_calls += 1
            self._state = QAbstractSocket.SocketState.UnconnectedState

        def errorString(self) -> str:
            return ""

        def deleteLater(self) -> None:
            pass

    _app = QApplication.instance() or QApplication([])
    set_language("tr")

    # 1. Missing and corrupt JSON handled safely
    store = LiveWatchStore(tmp_path / "live_watches.json")
    assert store.load() == []
    store.path.write_text("{corrupt json", encoding="utf-8")
    assert store.load() == []

    # 2. Export from win1 (without leaking poesessid)
    payload_a = {
        "query": {"status": {"option": "securable"}, "name": "Agnar", "stats": [{"type": "and", "filters": []}]},
        "sort": {"price": "asc"},
    }
    payload_b = {
        "query": {"status": {"option": "securable"}, "name": "Painter's Servant", "stats": [{"type": "and", "filters": []}]},
        "sort": {"price": "asc"},
    }
    win1 = LiveSearchWindow()
    wid_a = win1.add_or_update_watch(
        "Fate of the Vaal",
        "Q_A",
        "https://pathofexile2.com/trade/search/poe2/Fate%20of%20the%20Vaal/Q_A/live",
        "sess_secret_999",
        label="Agnar",
        query_payload=payload_a,
        hide_above_cap=True,
        auto_open=False,
    )
    win1._toggle_watch_expanded(wid_a)  # collapsed
    wid_b = win1.add_or_update_watch(
        "Fate of the Vaal",
        "Q_B",
        "https://pathofexile2.com/trade/search/poe2/Fate%20of%20the%20Vaal/Q_B/live",
        "sess_secret_999",
        label="Painter's Servant",
        query_payload=payload_b,
        hide_above_cap=False,
        auto_open=False,
    )
    exported = win1.export_saved_watches()
    store.save(exported)
    raw_json = store.path.read_text(encoding="utf-8")
    assert "sess_secret_999" not in raw_json
    assert "poesessid" not in raw_json.lower()

    # Duplicate + invalid rows dropped cleanly on load
    raw_obj = json.loads(raw_json)
    raw_obj["watches"].append(raw_obj["watches"][0])
    raw_obj["watches"].append({"watch_id": "bad:empty", "league": "", "query_id": "", "payload": None})
    store.path.write_text(json.dumps(raw_obj), encoding="utf-8")
    loaded = store.load()
    assert len(loaded) == 2
    assert all(isinstance(w, SavedLiveWatch) for w in loaded)
    win1.close()

    # 3. Restore into win2 strictly paused with identical visual order
    win2 = LiveSearchWindow()
    win2.set_external_watch_starter(True)
    changed_count = 0
    start_requests: list[tuple[str, str, dict, str]] = []

    def _on_changed() -> None:
        nonlocal changed_count
        changed_count += 1

    win2.watches_changed.connect(_on_changed)
    win2.watch_start_requested.connect(lambda wid, lg, pl, lbl: start_requests.append((wid, lg, pl, lbl)))

    restored = win2.restore_saved_watches(loaded, poesessid="sess_v150")
    assert restored == 2
    assert win2.watch_count() == 2
    assert win2.active_watch_count() == 0
    assert changed_count == 0
    assert list(win2._watches.keys()) == [wid_a, wid_b]
    # insertWidget(0, card) puts newest (wid_b) visually on top
    assert win2.watch_list_lay.itemAt(0).widget() is win2._watches[wid_b].card_frame
    assert win2.watch_list_lay.itemAt(1).widget() is win2._watches[wid_a].card_frame

    sess_a = win2._watches[wid_a]
    sess_b = win2._watches[wid_b]
    sess_a.ws = _FakeWS()
    sess_b.ws = _FakeWS()
    assert sess_a.expanded is False and sess_a.hide_above_cap is True
    assert sess_b.expanded is True and sess_b.hide_above_cap is False
    assert sess_a.manual_stop is True and sess_a.needs_registration is True
    assert sess_b.manual_stop is True and sess_b.needs_registration is True
    assert sess_b.status_text == t("live.status.stopped")
    assert sess_b.waiting_lbl.text() == t("live.watch.waiting_stopped")
    assert sess_a.ws.open_calls == 0 and sess_b.ws.open_calls == 0

    # 4. Manual ▶ triggers deferred registration once and completes cleanly
    win2.start_watch(wid_b)
    assert len(start_requests) == 1
    assert start_requests[0][0] == wid_b
    assert sess_b.registering is True
    assert win2.active_watch_count() == 1
    # Duplicate click ignored while registering
    win2.start_watch(wid_b)
    assert len(start_requests) == 1

    win2.complete_watch_registration(
        wid_b,
        league="Fate of the Vaal",
        query_id="Q_B_FRESH",
        live_url="https://pathofexile2.com/trade/search/poe2/Fate%20of%20the%20Vaal/Q_B_FRESH/live",
        poesessid="sess_v150",
    )
    assert sess_b.query_id == "Q_B_FRESH"
    assert sess_b.needs_registration is False
    assert sess_b.registering is False
    assert changed_count == 1
    assert sess_b.ws.open_calls == 1

    # 5. Stopping while registering prevents auto-open when callback returns
    win2.start_watch(wid_a)
    assert sess_a.registering is True
    win2.stop_watch(wid_a)
    assert sess_a.manual_stop is True and sess_a.registering is False
    win2.complete_watch_registration(
        wid_a,
        league="Fate of the Vaal",
        query_id="Q_A_FRESH",
        live_url="https://pathofexile2.com/trade/search/poe2/Fate%20of%20the%20Vaal/Q_A_FRESH/live",
        poesessid="sess_v150",
    )
    assert sess_a.query_id == "Q_A_FRESH"
    assert sess_a.ws.open_calls == 0

    # 6. Top-bar Start button restarts stopped watches
    win2.stop_session()
    prev_open_b = sess_b.ws.open_calls
    win2._on_toggle_clicked()
    assert sess_b.ws.open_calls == prev_open_b + 1

    # 7. Removing a watch emits watches_changed; closing window preserves remaining watches
    prev_changed = changed_count
    win2.remove_watch(wid_a)
    assert changed_count == prev_changed + 1
    assert [w.watch_id for w in win2.export_saved_watches()] == [wid_b]

    win2.close()
    assert [w.watch_id for w in win2.export_saved_watches()] == [wid_b]
    set_language("tr")


def test_v1502_rate_limiter_account_rules_and_smart_fallback_poll() -> None:
    import pytest
    from poe2_exalt_overlay.i18n import t
    from poe2_exalt_overlay.trade_client import (
        RateLimiter,
        RateLimitWaitError,
        _format_http_error,
        format_rate_wait_duration,
    )
    from poe2_exalt_overlay.ui.live_search_window import (
        _GLOBAL_POLL_MIN_GAP_S,
        _WATCH_FALLBACK_COOLDOWN_S,
    )

    app = QApplication.instance() or QApplication([])
    assert app is not None

    # 1. Human-readable long duration formatting across TR/EN/ZH + HTTP 429 formatting
    set_language("tr")
    assert format_rate_wait_duration(3487) == "58 dk 7 sn"
    assert format_rate_wait_duration(3660) == "1 sa 1 dk"
    resp_429 = httpx.Response(429, headers={"Retry-After": "3487"})
    err_tr = _format_http_error(resp_429, "trade.search_err")
    assert "429" in err_tr and "58 dk 7 sn" in err_tr and "3487" not in err_tr

    set_language("en")
    assert format_rate_wait_duration(3487) == "58m 7s"
    err_en = _format_http_error(resp_429, "trade.search_err")
    assert "429" in err_en and "58m 7s" in err_en

    set_language("zh")
    assert format_rate_wait_duration(3487) == "58分7秒"
    err_zh = _format_http_error(resp_429, "trade.search_err")
    assert "429" in err_zh and "58分7秒" in err_zh

    set_language("tr")

    # 2. Multi-rule Ip + Account parsing with Retry-After + background 60% ceiling
    lim_bg = RateLimiter()
    lim_bg.update_from_headers(
        "search",
        httpx.Headers(
            {
                "X-Rate-Limit-Rules": "Ip,Account",
                "X-Rate-Limit-Ip": "10:10:60",
                "X-Rate-Limit-Ip-State": "1:10:0",
                "X-Rate-Limit-Account": "60:300:1800,100:3600:3600",
                "X-Rate-Limit-Account-State": "10:300:0,65:3600:0",
            }
        ),
        status_code=200,
    )
    # Interactive allowed (65 < 99 and 10 < 59), background blocked (65 >= 60 ceiling)
    lim_bg.check("search", background=False)
    with pytest.raises(RateLimitWaitError):
        lim_bg.check("search", background=True)

    # Near-limit Account rule (59/60) blocks interactive calls too even though IP is 1/10
    lim_acct = RateLimiter()
    lim_acct.update_from_headers(
        "search",
        httpx.Headers(
            {
                "X-Rate-Limit-Rules": "Ip,Account",
                "X-Rate-Limit-Ip": "10:10:60",
                "X-Rate-Limit-Ip-State": "1:10:0",
                "X-Rate-Limit-Account": "60:300:1800,100:3600:3600",
                "X-Rate-Limit-Account-State": "59:300:0,65:3600:0",
            }
        ),
        status_code=200,
    )
    with pytest.raises(RateLimitWaitError):
        lim_acct.check("search", background=False)

    # Retry-After: 3487 formats friendly Turkish duration
    lim_ra = RateLimiter()
    lim_ra.update_from_headers(
        "search",
        httpx.Headers({"Retry-After": "3487"}),
        status_code=429,
    )
    with pytest.raises(RateLimitWaitError) as exc_info:
        lim_ra.check("search", background=False)
    msg_ra = str(exc_info.value)
    assert "58 dk" in msg_ra and "3487" not in msg_ra

    # in-flight reserve() prevents parallel burst past safety margin
    lim_res = RateLimiter()
    lim_res.update_from_headers(
        "search",
        httpx.Headers(
            {
                "X-Rate-Limit-Ip": "3:10:60",
                "X-Rate-Limit-Ip-State": "1:10:0",
            }
        ),
        status_code=200,
    )
    with lim_res.reserve("search", background=False):
        with pytest.raises(RateLimitWaitError):
            lim_res.check("search", background=False)
    lim_res.check("search", background=False)

    # 3. Smart Fallback Polling: skips healthy WS, round-robins degraded watches, pauses on cooldown
    import time as _time

    win = LiveSearchWindow()
    poll_events: list[tuple[str, str, bool]] = []
    win.poll_watch_requested.connect(lambda lg, qid, _pl, force: poll_events.append((lg, qid, force)))

    p1 = {"query": {"name": "Agnar", "status": {"option": "available"}}}
    p2 = {"query": {"name": "Painter's Servant", "status": {"option": "available"}}}
    wid1 = win.add_or_update_watch(
        "Conquerors", "Q1", "https://pathofexile2.com/trade/search/poe2/Conquerors/Q1/live",
        "sess_1", label="Agnar 1", query_payload=p1, auto_open=False,
    )
    wid2 = win.add_or_update_watch(
        "Conquerors", "Q2", "https://pathofexile2.com/trade/search/poe2/Conquerors/Q2/live",
        "sess_1", label="Agnar 2", query_payload=p2, auto_open=False,
    )
    s1, s2 = win._watches[wid1], win._watches[wid2]

    # Both watches authenticated & healthy -> 0 automatic polls
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid1)
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid2)
    win._on_poll_timer_tick()
    assert poll_events == []

    # Manual trigger still works while WS is healthy
    win.trigger_watch_poll(wid1, force_show=True)
    assert len(poll_events) == 1 and poll_events[0] == ("Conquerors", "Q1", True)
    poll_events.clear()
    s1.poll_in_flight = False

    # Both watches degraded (auth_ok=False, connected=False, reconnecting)
    s1.connected = False
    s1.auth_ok = False
    s2.connected = False
    s2.auth_ok = False
    s1.status_text = t("live.status.reconnecting")
    s2.status_text = t("live.status.reconnecting")
    s1.registering = True
    s2.registering = True
    s1.last_poll_mono = 0.0
    s2.last_poll_mono = 0.0
    win._last_auto_poll_mono = 0.0

    win._on_poll_timer_tick()
    assert len(poll_events) == 1
    first_qid = poll_events[0][1]
    assert first_qid in ("Q1", "Q2")

    # Calling immediately again within global gap emits 0 polls
    win._on_poll_timer_tick()
    assert len(poll_events) == 1

    # After global gap elapses, round-robin picks the OTHER watch
    win._last_auto_poll_mono = _time.monotonic() - (_GLOBAL_POLL_MIN_GAP_S + 2.0)
    win._on_poll_timer_tick()
    assert len(poll_events) == 2
    assert poll_events[1][1] != first_qid

    # Recording a long rate_limit_wait_s pauses auto-polling completely
    poll_events.clear()
    s1.poll_in_flight = False
    s2.poll_in_flight = False
    s1.last_poll_mono = _time.monotonic() - (_WATCH_FALLBACK_COOLDOWN_S + 5.0)
    s2.last_poll_mono = _time.monotonic() - (_WATCH_FALLBACK_COOLDOWN_S + 5.0)
    win._last_auto_poll_mono = _time.monotonic() - (_GLOBAL_POLL_MIN_GAP_S + 5.0)
    win.add_polled_listings("Q1", [], error="HTTP 429", rate_limit_wait_s=3487.0)
    win._on_poll_timer_tick()
    assert poll_events == []

    # External rate_limit_provider returning > 0 also blocks auto-polling
    win._search_cooldown_until = 0.0
    win.set_rate_limit_provider(lambda bucket, background=True: 120.0 if bucket == "search" else 0.0)
    win._on_poll_timer_tick()
    assert poll_events == []

    # Client-initiated WS ping timer must not exist (browser-parity WebSocket behavior)
    assert not hasattr(win, "_ws_ping_timer")

    win.close()
    set_language("tr")


def test_v1503_tls_ssl_closed_auto_reconnects_and_401_does_not() -> None:
    from PySide6.QtNetwork import QAbstractSocket
    from poe2_exalt_overlay.i18n import t
    from poe2_exalt_overlay.ui.live_search_window import (
        _format_ws_error_code,
        _is_transient_ws_error,
    )

    app = QApplication.instance() or QApplication([])
    assert app is not None
    set_language("tr")

    # 1. Classifier + code label checks
    assert _is_transient_ws_error("The TLS/SSL connection has been closed", 0) is True
    assert _format_ws_error_code("The TLS/SSL connection has been closed", 0) == "Connection Closed"
    assert (
        _is_transient_ws_error("", 0, socket_error=QAbstractSocket.SocketError.RemoteHostClosedError)
        is True
    )
    assert (
        _is_transient_ws_error(
            "HTTP 401 Unauthorized",
            401,
            socket_error=QAbstractSocket.SocketError.RemoteHostClosedError,
        )
        is False
    )

    # 2. LiveSearchWindow schedules auto-reconnect on TLS/SSL closed and recovers cleanly
    class _TlsErrWS:
        def __init__(self) -> None:
            self.err_text = "The TLS/SSL connection has been closed"
            self.open_calls = 0

        def errorString(self) -> str:
            return self.err_text

        def state(self) -> QAbstractSocket.SocketState:
            return QAbstractSocket.SocketState.UnconnectedState

        def open(self, _req: object) -> None:
            self.open_calls += 1

        def close(self) -> None:
            pass

    win = LiveSearchWindow()
    wid = win.add_or_update_watch(
        "Conquerors",
        "Q_TLS",
        "https://pathofexile2.com/trade/search/poe2/Conquerors/Q_TLS/live",
        "sess_tls",
        label="Agnar",
        query_payload={"query": {"name": "Agnar", "status": {"option": "available"}}},
        auto_open=False,
    )
    sess = win._watches[wid]
    sess.ws = _TlsErrWS()  # type: ignore[assignment]
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid)
    assert sess.auth_ok is True

    # Emit Qt6 RemoteHostClosedError with Windows Schannel TLS close text
    win._on_watch_error(wid, QAbstractSocket.SocketError.RemoteHostClosedError)
    assert sess.reconnect_timer is not None and sess.reconnect_timer.isActive()
    assert sess.status_text == t("live.status.reconnecting")
    assert win.active_watch_count() == 1
    assert "Connection Closed" in sess.last_ws_error
    assert "TLS/SSL" not in win.banner_lbl.text()

    # Subsequent disconnected signal keeps reconnect active
    win._on_watch_disconnected(wid)
    assert sess.reconnect_timer.isActive() is True
    assert sess.status_text == t("live.status.reconnecting")

    # Recovery clears error state & hides banner
    win._on_ws_message(json.dumps({"auth": True}), watch_id=wid)
    assert sess.auth_ok is True
    assert sess.reconnect_attempts == 0
    assert sess.last_ws_error == ""
    assert win.banner_frame.isHidden() is True

    # 401 stays strictly fatal / non-retryable even with RemoteHostClosedError
    sess.ws.err_text = "HTTP 401 Unauthorized"
    win._on_watch_error(wid, QAbstractSocket.SocketError.RemoteHostClosedError)
    assert sess.status_text == "HTTP 401"
    assert sess.reconnect_timer.isActive() is False

    win.close()
    set_language("tr")

