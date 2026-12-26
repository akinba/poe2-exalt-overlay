"""stat_matcher.py ve trade_client.py testleri."""

import json

import httpx
import pytest

from poe2_exalt_overlay.item_parser import parse_item_text
from poe2_exalt_overlay.models import CurrencyRates, ItemMod, ModOrigin
from poe2_exalt_overlay.samples import SAMPLE_RARE_BODY_ARMOUR, SAMPLE_RARE_BOW
from poe2_exalt_overlay.stat_matcher import StatMatcher, build_trade_site_url
from poe2_exalt_overlay.trade_client import Trade2Client


def test_stat_matcher_bow_and_armour(tmp_path) -> None:
    matcher = StatMatcher(cache_dir=tmp_path)

    bow = parse_item_text(SAMPLE_RARE_BOW)
    rows = matcher.build_filter_rows(bow, min_roll_ratio=0.85)
    by_lbl = {r.label: r for r in rows}

    # Bow Attacks fire an additional Arrow (implicit)
    arrow = by_lbl["Bow Attacks fire an additional Arrow"]
    assert arrow.stat_id == "implicit.stat_3885405204"
    assert arrow.value == 1.0

    # +4 Projectile skills key mod olarak aktif olmali
    proj = by_lbl["+4 to Level of all Projectile Skills"]
    assert proj.stat_id == "explicit.stat_1202301673"
    assert proj.enabled is True
    assert proj.tier_tag == "S T1"

    # Fiziksel hasar DPS içinde olduğu için otomatik kapalı olmalı
    phys = by_lbl["142% increased Physical Damage"]
    assert phys.stat_id == "explicit.stat_1509134228"
    assert phys.note == "DPS içinde"
    assert phys.enabled is False

    # Attack speed silah üzerinde local ID almalı
    atk = by_lbl["19% increased Attack Speed"]
    assert atk.stat_id == "explicit.stat_210067635"

    payload = matcher.build_trade_query(bow, rows, use_base_type=False, match_all=False, instant_only=True)
    assert payload["query"]["status"]["option"] == "securable"
    assert payload["query"]["filters"]["type_filters"]["filters"]["category"]["option"] == "weapon.bow"
    assert "dps" in payload["query"]["filters"]["equipment_filters"]["filters"]
    url = build_trade_site_url("Conquerors of Wraeclast", payload)
    assert "pathofexile2.com/trade/search/poe2/" in url

    # Zırh: rune soketi kapalı, light radius low-value, pseudo toplam direnç açık
    armour = parse_item_text(SAMPLE_RARE_BODY_ARMOUR)
    a_rows = matcher.build_filter_rows(armour, min_roll_ratio=0.85)
    rune_row = next(r for r in a_rows if r.origin_tag == "RUNE")
    assert rune_row.enabled is False
    light_row = next(r for r in a_rows if "Light Radius" in r.label)
    assert light_row.is_low_value is True
    assert light_row.enabled is False
    pseudo_res = next(r for r in a_rows if r.stat_id == "pseudo.pseudo_total_elemental_resistance")
    assert pseudo_res.enabled is True
    assert pseudo_res.value == 79.0


def test_stat_matcher_reduced_mod_inversion(tmp_path) -> None:
    matcher = StatMatcher(cache_dir=tmp_path)
    item = parse_item_text(SAMPLE_RARE_BOW)
    item.mods = [
        ItemMod(
            raw_text="20% reduced Physical Damage",
            clean_text="20% reduced Physical Damage",
            values=[20.0],
            origin=ModOrigin.EXPLICIT,
        )
    ]
    rows = matcher.build_filter_rows(item)
    assert rows[-1].invert is False or any(r.invert for r in rows)
    red_row = next(r for r in rows if "reduced Physical Damage" in r.label)
    assert red_row.invert is True
    red_row.enabled = True
    payload = matcher.build_trade_query(item, [red_row])
    assert payload["query"]["stats"][0]["filters"][0]["value"]["max"] == -17.0


def test_trade2_client_conversion_dedup_and_ratelimit() -> None:
    captured_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.append(dict(request.headers))
        url = str(request.url)
        if "/search/poe2/" in url:
            return httpx.Response(
                200,
                headers={
                    "X-Rate-Limit-Ip": "5:10:60",
                    "X-Rate-Limit-Ip-State": "1:10:0",
                },
                json={"id": "Q123", "total": 12, "result": ["id1", "id2", "id3", "id4"]},
            )
        if "/fetch/" in url:
            return httpx.Response(
                200,
                headers={
                    "X-Rate-Limit-Ip": "6:10:60",
                    "X-Rate-Limit-Ip-State": "1:10:0",
                },
                json={
                    "result": [
                        {
                            "id": "id1",
                            "listing": {
                                "indexed": "2026-12-15T20:00:00Z",
                                "account": {"name": "PriceFixer"},
                                "price": {"amount": 20, "currency": "exalted"},
                                "fee": 5000,
                            },
                            "item": {"name": "Bow A", "typeLine": "Gemini Bow", "ilvl": 82},
                        },
                        {
                            "id": "id2",
                            "listing": {
                                "indexed": "2026-12-15T20:01:00Z",
                                "account": {"name": "PriceFixer"},
                                "price": {"amount": 22, "currency": "exalted"},
                                "fee": 5000,
                            },
                            "item": {"name": "Bow B", "typeLine": "Gemini Bow", "ilvl": 82},
                        },
                        {
                            "id": "id3",
                            "listing": {
                                "indexed": "2026-12-15T20:02:00Z",
                                "account": {"name": "LegitSeller1"},
                                "price": {"amount": 1, "currency": "divine"},
                                "fee": 9000,
                            },
                            "item": {"name": "Bow C", "typeLine": "Gemini Bow", "ilvl": 83},
                        },
                        {
                            "id": "id4",
                            "listing": {
                                "indexed": "2026-12-15T20:03:00Z",
                                "account": {"name": "LegitSeller2"},
                                "price": {"amount": 10, "currency": "chaos"},
                            },
                            "item": {"name": "Bow D", "typeLine": "Gemini Bow", "ilvl": 81},
                        },
                    ]
                },
            )
        return httpx.Response(404)

    rates = CurrencyRates(
        league="Conquerors of Wraeclast",
        exalted_per_divine=190.0,
        exalted_per_chaos=6.0,
        currency_to_exalted={"exalted": 1.0, "divine": 190.0, "chaos": 6.0},
    )
    client = httpx.Client(transport=httpx.MockTransport(handler))
    trade = Trade2Client(poesessid="", http_client=client)
    res = trade.search_and_fetch("Conquerors of Wraeclast", {"query": {}}, rates)

    # Boş POESESSID gönderilmemeli
    assert "cookie" not in captured_headers[0]
    assert res.error is None
    assert res.total == 12
    assert len(res.listings) == 4
    # Sıralama: 20 Ex, 22 Ex, 60 Ex (10 chaos), 190 Ex (1 div)
    assert [l.exalted_value for l in res.listings] == [20.0, 22.0, 60.0, 190.0]
    # PriceFixer tekilleştirildiği için tekil fiyatlar [20.0, 60.0, 190.0] -> medyan 60.0
    assert res.unique_seller_count == 3
    assert res.median_exalted == pytest.approx(60.0)


def test_trade2_client_handles_403_and_rate_limit() -> None:
    def handler403(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"code": 6, "message": "Forbidden"}})

    rates = CurrencyRates(league="Standard", currency_to_exalted={"exalted": 1.0})
    t403 = Trade2Client(http_client=httpx.Client(transport=httpx.MockTransport(handler403)))
    res403 = t403.search_and_fetch("Standard", {"query": {}}, rates)
    assert res403.error is not None
    assert "403" in res403.error

    def handler_near_limit(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "X-Rate-Limit-Ip": "5:10:60",
                "X-Rate-Limit-Ip-State": "4:10:0",
            },
            json={"id": "Q1", "total": 0, "result": []},
        )

    tlim = Trade2Client(http_client=httpx.Client(transport=httpx.MockTransport(handler_near_limit)))
    r1 = tlim.search_and_fetch("Standard", {"query": {}}, rates)
    assert r1.error is None
    # İkinci istek güvenlik payı nedeniyle engellenmeli
    r2 = tlim.search_and_fetch("Standard", {"query": {}}, rates)
    assert r2.error is not None
    assert "hız" in r2.error.lower()


def test_trade2_client_surfaces_http_400_error_message() -> None:
    def handler400(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": 2, "message": "Unknown item type"}})

    rates = CurrencyRates(league="Standard", currency_to_exalted={"exalted": 1.0})
    t400 = Trade2Client(http_client=httpx.Client(transport=httpx.MockTransport(handler400)))
    res400 = t400.search_and_fetch("Standard", {"query": {}}, rates)
    assert res400.error is not None
    assert "400" in res400.error
    assert "Unknown item type" in res400.error


def test_magic_waystone_and_magic_gear_trade_queries() -> None:
    from poe2_exalt_overlay.item_parser import parse_item_text
    from poe2_exalt_overlay.samples import SAMPLE_MAGIC_WAYSTONE
    from poe2_exalt_overlay.stat_matcher import StatMatcher

    waystone = parse_item_text(SAMPLE_MAGIC_WAYSTONE)
    matcher = StatMatcher()
    rows = matcher.build_filter_rows(waystone)
    kinds = [r.filter_kind for r in rows]
    assert "map_tier" in kinds
    assert "map_bonus" in kinds
    assert "map_packsize" in kinds
    assert "map_revives" in kinds
    assert "ilvl" not in kinds

    corr_row = next(r for r in rows if r.filter_kind == "corrupted")
    assert corr_row.enabled is False

    tier_row = next(r for r in rows if r.filter_kind == "map_tier")
    assert tier_row.enabled is True
    assert tier_row.origin_tag == "TIER"
    assert tier_row.min_val == 1.0
    assert tier_row.max_val == 1.0

    q_cat = matcher.build_trade_query(waystone, rows, use_base_type=False)
    filters_cat = q_cat["query"]["filters"]
    assert "type" not in q_cat["query"]
    assert filters_cat["type_filters"]["filters"]["category"] == {"option": "map.waystone"}
    assert filters_cat["map_filters"]["filters"]["map_tier"] == {"min": 1, "max": 1}

    q_base = matcher.build_trade_query(waystone, rows, use_base_type=True)
    assert q_base["query"]["type"] == "Waystone (Tier 1)"

    magic_ring = parse_item_text(
        """Item Class: Rings
Rarity: Magic
Glowing Sapphire Ring of the Cloud
--------
Item Level: 45
--------
+24% to Cold Resistance (implicit)
"""
    )
    ring_rows = matcher.build_filter_rows(magic_ring)
    q_ring = matcher.build_trade_query(magic_ring, ring_rows, use_base_type=True)
    assert "type" not in q_ring["query"]
    assert q_ring["query"]["filters"]["type_filters"]["filters"]["category"] == {"option": "accessory.ring"}


def test_parse_trade_api_item_extended_tiers_colors_and_icons() -> None:
    from poe2_exalt_overlay.item_parser import parse_trade_api_item

    item_obj = {
        "rarity": "Rare",
        "name": "Fate Weaver",
        "typeLine": "Laminated Crossbow",
        "ilvl": 82,
        "icon": "/image/Art/2DItems/Weapons/TwoHandWeapons/Crossbows/Crossbow10.png",
        "socketedItems": [
            {"icon": "/image/Art/2DItems/Currency/Runes/GreaterStormRune.png"},
        ],
        "properties": [
            {"name": "Crossbow", "values": []},
            {"name": "Physical Damage", "values": [["125-240", 1]]},
            {"name": "Elemental Damage", "values": [["18-45", 4], ["1-78", 6]]},
            {"name": "Attacks per Second", "values": [["1.75", 1]]},
        ],
        "requirements": [
            {"name": "Level", "values": [["75", 0]]},
            {"name": "Str", "values": [["92", 0]]},
            {"name": "Dex", "values": [["92", 0]]},
        ],
        "runeMods": ["Adds 1 to 50 Lightning Damage"],
        "fracturedMods": ["+140 to Accuracy Rating"],
        "explicitMods": [
            "120% increased Physical Damage",
            "+18% to Attack Speed",
            {"description": "+35% to Fire Resistance", "category": "desecrated"},
        ],
        "extended": {
            "mods": {
                "explicit": [
                    {"name": "Tyrannical", "tier": "P2"},
                    {"name": "of Quickness", "tier": "S1"},
                ],
                "fractured": [
                    {"name": "Precision", "tier": "P4"},
                ],
                "desecrated": [
                    {"name": "of the Abyss", "tier": "S3"},
                ],
            },
            "hashes": {
                "explicit": [
                    ["explicit.stat_phys", [0]],
                    ["explicit.stat_ias", [1]],
                ],
                "fractured": [
                    ["fractured.stat_acc", [0]],
                ],
                "desecrated": [
                    ["desecrated.stat_fire", [0]],
                ],
            },
        },
    }
    listing_obj = {
        "price": {"amount": 5, "currency": "divine"},
        "fee": 350,
        "note": "~b/o 5 divine",
        "hideout_token": "tok_hideout_123",
    }

    parsed = parse_trade_api_item(item_obj, listing_obj)
    assert parsed.icon_url == "https://web.poecdn.com/image/Art/2DItems/Weapons/TwoHandWeapons/Crossbows/Crossbow10.png"
    assert parsed.socket_icons == ["https://web.poecdn.com/image/Art/2DItems/Currency/Runes/GreaterStormRune.png"]
    assert parsed.note == "~b/o 5 divine"
    assert ("Crossbow", []) in parsed.display_properties
    assert ("Elemental Damage", [("18-45", 4), ("1-78", 6)]) in parsed.display_properties

    by_txt = {m.clean_text: m for m in parsed.mods}
    assert by_txt["120% increased Physical Damage"].affix_type == "prefix"
    assert by_txt["120% increased Physical Damage"].tier == 2
    assert by_txt["+18% to Attack Speed"].affix_type == "suffix"
    assert by_txt["+18% to Attack Speed"].tier == 1
    assert by_txt["+140 to Accuracy Rating"].origin == ModOrigin.FRACTURED
    assert by_txt["+140 to Accuracy Rating"].tier == 4
    assert by_txt["+35% to Fire Resistance"].origin == ModOrigin.DESECRATED
    assert by_txt["+35% to Fire Resistance"].tier == 3


def test_trade2_client_search_tokens_and_travel_to_hideout() -> None:
    post_requests: list[tuple[str, dict, dict]] = []
    whisper_plan: list[tuple[int, dict]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.startswith("/api/trade/search/"):
            return httpx.Response(200, json={"id": "q_tok", "total": 1, "result": ["id_1"]})
        if req.url.path.startswith("/api/trade/fetch/"):
            return httpx.Response(
                200,
                json={
                    "result": [
                        {
                            "id": "id_1",
                            "listing": {
                                "account": {"name": "Seller#777"},
                                "indexed": "2026-12-17T10:00:00Z",
                                "price": {"amount": 4, "currency": "exalted"},
                                "fee": 120,
                                "method": "securable",
                                "hideout_token": "ht_abc",
                                "whisper_token": "wt_def",
                                "whisper": "@Seller Hi",
                                "note": "~b/o 4 exalted",
                            },
                            "item": {
                                "rarity": "Rare",
                                "name": "Tempest Edge",
                                "typeLine": "Broad Sword",
                                "ilvl": 45,
                                "icon": "/image/sword.png",
                                "explicitMods": ["+20% increased Physical Damage"],
                            },
                        }
                    ]
                },
            )
        if req.url.path == "/api/trade/whisper":
            body = json.loads(req.content.decode("utf-8"))
            post_requests.append((req.url.path, body, dict(req.headers)))
            code, payload = whisper_plan.pop(0)
            return httpx.Response(code, json=payload)
        return httpx.Response(404)

    rates = CurrencyRates(league="Standard", currency_to_exalted={"exalted": 1.0})
    client = Trade2Client(poesessid="", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    res = client.search_and_fetch("Standard", {"query": {}}, rates)
    assert len(res.listings) == 1
    lst = res.listings[0]
    assert lst.hideout_token == "ht_abc"
    assert lst.whisper_token == "wt_def"
    assert lst.whisper_text == "@Seller Hi"
    assert lst.note == "~b/o 4 exalted"
    assert lst.icon_url == "https://web.poecdn.com/image/sword.png"

    # 1. POESESSID yoksa securable ilanda HTTP istegi atmadan auth_required doner
    r_no_sess = client.travel_to_hideout(lst)
    assert r_no_sess.status == "auth_required"
    assert len(post_requests) == 0

    # 2. Whisper ilani + POESESSID yok -> panoya kopyalanmak uzere whisper_text doner
    lst_wh_only = Trade2Client(poesessid="").travel_to_hideout(
        type(lst)(**{**lst.__dict__, "sale_type": "whisper", "hideout_token": ""})
    )
    assert lst_wh_only.status == "copied_whisper"
    assert lst_wh_only.whisper_text == "@Seller Hi"
    assert len(post_requests) == 0

    # 3. Valid POESESSID -> success (yalnizca 1 POST, header kontrolu)
    client.set_poesessid("secret_sess_123")
    whisper_plan.append((200, {"success": True}))
    r_ok = client.travel_to_hideout(lst)
    assert r_ok.status == "success"
    assert len(post_requests) == 1
    _, body0, hdr0 = post_requests[0]
    assert body0 == {"token": "ht_abc"}
    assert hdr0.get("x-requested-with") == "XMLHttpRequest"
    assert hdr0.get("origin") == "https://pathofexile2.com"
    assert "POESESSID=secret_sess_123" in (hdr0.get("cookie") or "")

    # 4. In-demand continue akisi (ilk tik -> in_demand, ikinci tik -> continue ile success, oto-retry yok)
    whisper_plan.append((200, {"continue": "cont_999"}))
    r_dem1 = client.travel_to_hideout(lst)
    assert r_dem1.status == "in_demand"
    assert lst.continue_token == "cont_999"
    assert len(post_requests) == 2

    whisper_plan.append((200, {"success": True}))
    r_dem2 = client.travel_to_hideout(lst)
    assert r_dem2.status == "success"
    assert not lst.continue_token
    assert post_requests[2][1] == {"token": "ht_abc", "continue": "cont_999"}

    # 5. Bayat jeton (error.code=6) -> token_expired with http_status
    whisper_plan.append((400, {"error": {"code": 6, "message": "Resource not found"}}))
    r_exp = client.travel_to_hideout(lst)
    assert r_exp.status == "token_expired"
    assert r_exp.http_status == 400

    # 5b. Satilmis / kaldirilmis ilan (error.code=1) -> error with http_status=404
    whisper_plan.append((404, {"error": {"code": 1, "message": "Resource not found; Item no longer available"}}))
    r_sold = client.travel_to_hideout(lst)
    assert r_sold.status == "error"
    assert r_sold.http_status == 404

    # 6. HTTP 401 -> auth_required with http_status=401
    whisper_plan.append((401, {"error": {"message": "Unauthorized"}}))
    r_401 = client.travel_to_hideout(lst)
    assert r_401.status == "auth_required"
    assert r_401.http_status == 401

    # 7. HTTP 403 -> auth_required with http_status=403
    whisper_plan.append((403, {"error": {"code": 6, "message": "Forbidden"}}))
    r_403 = client.travel_to_hideout(lst)
    assert r_403.status == "auth_required"
    assert r_403.http_status == 403

    # 8. Missing hideout/whisper token (unauthenticated search) -> no_token
    lst_no_tok = type(lst)(**{**lst.__dict__, "hideout_token": "", "whisper_token": "", "whisper_text": ""})
    r_notok = client.travel_to_hideout(lst_no_tok)
    assert r_notok.status == "no_token"


def test_localize_trade_api_error_tr_en_zh() -> None:
    from poe2_exalt_overlay.i18n import get_language, set_language
    from poe2_exalt_overlay.trade_client import localize_trade_api_error

    prev = get_language()
    try:
        set_language("tr")
        assert localize_trade_api_error("Resource not found; Item no longer available", 404) == "Bu ilan satılmış veya artık mevcut değil."
        assert localize_trade_api_error("Player is offline", 400) == "Satıcı çevrimdışı."
        assert localize_trade_api_error("This player is in Do Not Disturb mode", 400) == "Satıcı Rahatsız Etmeyin (DND) modunda."
        assert localize_trade_api_error("Hideout is full or unavailable", 400) == "Satıcının Hideout'una şu anda girilemiyor (dolu veya kapalı olabilir)."
        assert localize_trade_api_error("You must be logged in to use this feature", 400) == "Oyunda aktif karakteriniz bulunamadı — Path of Exile 2'ye giriş yapıp tekrar deneyin."
        assert localize_trade_api_error("Query has expired", 400) == "Arama veya ilan jetonunun süresi dolmuş — lütfen aramayı yenileyin."
        assert localize_trade_api_error("", 429) == "Çok fazla istek gönderildi — birkaç saniye bekleyip tekrar deneyin."
        assert localize_trade_api_error("", 401) == "Oturum geçersiz veya süresi dolmuş (POESESSID'i pathofexile2.com'dan yenileyin)."
        assert localize_trade_api_error("", 403) == "İstek sunucu tarafından engellendi (HTTP 403)."
        assert localize_trade_api_error("Request timed out", 0) == "Bağlantı zaman aşımına uğradı — tekrar deneyin."
        assert localize_trade_api_error("ConnectError: failed to establish", 0) == "Sunucuya bağlanılamadı — internet bağlantınızı kontrol edin."
        assert localize_trade_api_error("Completely unexpected GGG quirk", 500) is None

        set_language("en")
        assert localize_trade_api_error("Resource not found; Item no longer available", 404) == "This listing has been sold or is no longer available."

        set_language("zh")
        assert localize_trade_api_error("Resource not found; Item no longer available", 404) == "该商品已售出或已下架。"
    finally:
        set_language(prev)


def test_trap_class_inline_plus_and_shrapnel_trap_skill(tmp_path) -> None:
    trap_txt = """Item Class: Traps
Rarity: Rare
Oblivion Gear
Clockwork Trap
--------
Physical Damage: 53-89 (augmented)
Cold Damage: 29-60 (augmented)
Critical Hit Chance: 10.00%
Attacks per Second: 1.91 (augmented)
--------
Requirements: Level 58
--------
Item Level: 58
--------
Skills which Throw Traps have +1 Cooldown Use (implicit)
--------
Grants Skill: Shrapnel Trap
--------
Adds 22 to 31 Physical Damage
+326 to Accuracy Rating
Adds 29 to 60 Cold Damage
Leeches 6.11% of Physical Damage as Mana
15% reduced Attribute Requirements
6% increased Attack Speed"""

    item = parse_item_text(trap_txt)
    assert item.item_class == "Traps"
    matcher = StatMatcher(cache_dir=tmp_path)
    from poe2_exalt_overlay.stat_matcher import category_for

    assert category_for(item.item_class) == "weapon.trap"

    rows = matcher.build_filter_rows(item)
    by_label = {r.label: r for r in rows}

    # 1. Inline +# mod matched cleanly
    cd_row = by_label["Skills which Throw Traps have +1 Cooldown Use"]
    assert cd_row.stat_id == "implicit.stat_4001105802"

    # 2. Reduced Attribute Requirements matched with invert=True
    attr_row = by_label["15% reduced Attribute Requirements"]
    assert attr_row.stat_id == "explicit.stat_3639275092"
    assert attr_row.invert is True

    # 3. Base-granted Shrapnel Trap skill is selectable as intrinsic_skill
    shrapnel_row = by_label["Grants Skill: Shrapnel Trap"]
    assert shrapnel_row.origin_tag == "SKILL"
    assert shrapnel_row.filter_kind == "intrinsic_skill"
    assert shrapnel_row.enabled is True
    assert "eşleşmedi" not in shrapnel_row.note.lower()

    # Query routes to exact base type when intrinsic skill is checked
    q_with_skill = matcher.build_trade_query(item, rows, instant_only=True, match_all=True)
    assert q_with_skill["query"].get("type") == "Clockwork Trap"

    # And falls back to weapon.trap category when unchecked
    shrapnel_row.enabled = False
    q_no_skill = matcher.build_trade_query(item, rows, instant_only=True, match_all=True)
    assert q_no_skill["query"].get("type") is None
    assert q_no_skill["query"]["filters"]["type_filters"]["filters"]["category"]["option"] == "weapon.trap"


def test_equipment_filter_alias_whitelist_int_cast_and_empty_stats(tmp_path) -> None:
    from poe2_exalt_overlay.models import ParsedItem, TradeFilterRow
    from poe2_exalt_overlay.stat_matcher import CATEGORIES

    matcher = StatMatcher(cache_dir=tmp_path)
    assert CATEGORIES["Jewel"] == "jewel"

    chest = ParsedItem(raw_text="", item_class="Body Armours", rarity="Rare", corrupted=False)
    rows = [
        TradeFilterRow(label="Total Armour", filter_kind="armour", min_val=600.4, enabled=True),
        TradeFilterRow(label="Total Evasion", filter_kind="evasion", min_val=300.6, enabled=True),
        TradeFilterRow(label="ES", filter_kind="es", min_val=150.2, enabled=True),
        TradeFilterRow(label="Sockets", filter_kind="sockets", min_val=2.0, enabled=True),
        TradeFilterRow(label="Item Level", filter_kind="ilvl", min_val=75.0, enabled=True),
        TradeFilterRow(label="Quality", filter_kind="quality", min_val=20.0, enabled=True),
        TradeFilterRow(label="Gem Level", filter_kind="gem_level", min_val=18.0, enabled=True),
        TradeFilterRow(label="Corrupted", filter_kind="corrupted", value=1.0, enabled=True),
        TradeFilterRow(label="Unknown", filter_kind="bogus_filter", min_val=10.0, enabled=True),
    ]
    q = matcher.build_trade_query(chest, rows, rarity_filter="nonunique", instant_only=True)
    eq = q["query"]["filters"]["equipment_filters"]["filters"]
    assert eq == {
        "ar": {"min": 600},
        "ev": {"min": 301},
        "es": {"min": 150},
        "rune_sockets": {"min": 2},
    }
    assert all(isinstance(v["min"], int) for v in eq.values())
    assert "armour" not in eq and "evasion" not in eq and "bogus_filter" not in eq

    tf = q["query"]["filters"]["type_filters"]["filters"]
    assert tf["ilvl"] == {"min": 75} and isinstance(tf["ilvl"]["min"], int)
    assert tf["quality"] == {"min": 20} and isinstance(tf["quality"]["min"], int)
    mf = q["query"]["filters"]["misc_filters"]["filters"]
    assert mf["gem_level"] == {"min": 18} and isinstance(mf["gem_level"]["min"], int)
    assert mf["corrupted"] == {"option": "true"}
    assert "stats" not in q["query"]


def test_unique_name_pops_rare_and_catalog_hides_noise_and_weapon_locals(tmp_path) -> None:
    from poe2_exalt_overlay.models import ParsedItem

    matcher = StatMatcher(cache_dir=tmp_path)
    unique_name = next(iter(matcher._unique_items.keys()))
    placeholder = ParsedItem(raw_text="", item_class="Body Armours", rarity="Rare")
    q = matcher.build_trade_query(placeholder, [], name_query=unique_name, rarity_filter="rare")
    assert q["query"]["name"] == unique_name
    assert "rarity" not in q["query"]["filters"]["type_filters"]["filters"]

    body_cat = matcher.catalog_entries_for_class("Body Armours")
    ids = {e["stat_id"] for e in body_cat}
    refs_low = {e["ref"].lower() for e in body_cat}
    assert "explicit.stat_518292764" not in ids
    assert "explicit.stat_1509134228" not in ids
    assert not any("dnt-unused" in r for r in refs_low)
    assert not any(str(e.get("id", "")).startswith("dummy_") for e in body_cat)


def test_build_filter_rows_keeps_negative_mod_unchecked(tmp_path) -> None:
    matcher = StatMatcher(cache_dir=tmp_path)
    item = parse_item_text(SAMPLE_RARE_BOW)
    item.mods = [
        ItemMod(
            raw_text="-15% to Fire Resistance",
            clean_text="-15% to Fire Resistance",
            values=[-15.0],
            origin=ModOrigin.EXPLICIT,
        )
    ]
    rows = matcher.build_filter_rows(item)
    neg_row = next(r for r in rows if "Fire Resistance" in r.label)
    assert neg_row.enabled is False


def test_refresh_from_trade2_api_infers_scope_and_atomic_cache(tmp_path) -> None:
    payload = {
        "result": [
            {
                "id": "explicit",
                "entries": [
                    {"id": "explicit.stat_999001", "text": "#% increased Deflection Rating"},
                    {"id": "explicit.stat_999002", "text": "+# to Foo (Local)"},
                ],
            }
        ]
    }
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)))
    matcher = StatMatcher(cache_dir=tmp_path)
    try:
        assert matcher.refresh_from_trade2_api(client) is True
    finally:
        client.close()

    cache_file = tmp_path / "trade2_stats.json"
    assert cache_file.exists()
    assert not list(tmp_path.glob("*.tmp"))
    body_cat = matcher.catalog_entries_for_class("Body Armours")
    assert any(e["stat_id"] == "explicit.stat_999001" for e in body_cat)
    local_matches = matcher._index.get("+# to foo (local)") or []
    assert any(m["scope"] == "local" for m in local_matches)


def test_trade2_client_guards_bad_json_amount_order_league_and_ua() -> None:
    from poe2_exalt_overlay import __version__

    # 1. HTTP 200 HTML block returns clean error instead of JSONDecodeError
    html_client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text="<html>blocked</html>"))
    )
    t_html = Trade2Client(http_client=html_client)
    try:
        res = t_html.search_and_fetch("A/B League", {"query": {}}, CurrencyRates(league="A/B League"))
        assert res.error and "invalid JSON" in res.error
        shop_res = t_html.fetch_account_listings("A/B League", "Tester#1234", CurrencyRates(league="A/B League"))
        assert shop_res["error"] and "invalid JSON" in shop_res["error"]
    finally:
        t_html.close()
        html_client.close()

    # 2. Malformed price.amount skipped, sort_by_price=False preserves server order, league encoded safely
    seen_urls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_urls.append(str(req.url))
        if "/search/poe2/" in str(req.url):
            return httpx.Response(200, json={"id": "Q99", "total": 3, "result": ["bad", "new", "old"]})
        return httpx.Response(
            200,
            json={
                "result": [
                    {
                        "id": "bad",
                        "listing": {"price": {"amount": "oops", "currency": "exalted"}, "account": {"name": "B"}},
                        "item": {"name": "Bad"},
                    },
                    {
                        "id": "new",
                        "listing": {
                            "price": {"amount": 50, "currency": "exalted"},
                            "account": {"name": "S1"},
                            "indexed": "2026-12-19T12:00:00Z",
                        },
                        "item": {"name": "NewerItem", "typeLine": "Plate"},
                    },
                    {
                        "id": "old",
                        "listing": {
                            "price": {"amount": 5, "currency": "exalted"},
                            "account": {"name": "S2"},
                            "indexed": "2026-12-18T12:00:00Z",
                        },
                        "item": {"name": "OlderItem", "typeLine": "Plate"},
                    },
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    trade = Trade2Client(http_client=client)
    default_trade = Trade2Client()
    try:
        assert __version__ in default_trade.http.headers["User-Agent"]
        res = trade.search_and_fetch(
            "League/One",
            {"query": {}},
            CurrencyRates(league="League/One", exalted_per_divine=100.0),
            sort_by_price=False,
        )
        assert res.error is None
        assert "League%2FOne" in seen_urls[0]
        assert [lst.listing_id for lst in res.listings] == ["new", "old"]
        assert res.min_exalted == 5.0
        assert res.max_exalted == 50.0
    finally:
        trade.close()
        client.close()
        default_trade.close()


def test_stat_collision_disambiguation_and_duplicate_rarity_merge(tmp_path) -> None:
    from poe2_exalt_overlay.models import ItemMod, ModOrigin

    matcher = StatMatcher(cache_dir=tmp_path)

    # 1. Equipment vs Waystone/Map Rarity
    rar_mod = ItemMod(
        raw_text="16% increased Rarity of Items found",
        clean_text="16% increased Rarity of Items found",
        values=[16.0],
        origin=ModOrigin.EXPLICIT,
    )
    for cls in ("Helmets", "Rings", "Amulets", "Boots", "Gloves", "Body Armours", "Belts", "One Hand Swords"):
        assert matcher.match_mod(rar_mod, cls)[0] == "explicit.stat_3917489142"
    assert matcher.match_mod(rar_mod, "Waystones")[0] == "explicit.stat_2306002879"
    assert matcher.match_mod(rar_mod, "Precursor Tablets")[0] == "explicit.stat_2306002879"

    # 2. Spirit & Charm Slot origin-breadth tie-break
    spirit_mod = ItemMod(raw_text="+30 to Spirit", clean_text="+30 to Spirit", values=[30.0], origin=ModOrigin.EXPLICIT)
    assert matcher.match_mod(spirit_mod, "Amulets")[0] == "explicit.stat_3981240776"
    assert matcher.match_mod(spirit_mod, "Body Armours")[0] == "explicit.stat_3981240776"
    charm_mod = ItemMod(raw_text="Has 2 Charm Slots", clean_text="Has 2 Charm Slots", values=[2.0], origin=ModOrigin.EXPLICIT)
    assert matcher.match_mod(charm_mod, "Belts")[0] == "explicit.stat_1416292992"

    # 3. Wand / Staff / Foci spell damage class disambiguation
    spell_mod = ItemMod(raw_text="20% more Spell Damage", clean_text="20% more Spell Damage", values=[20.0], origin=ModOrigin.EXPLICIT)
    assert matcher.match_mod(spell_mod, "Foci")[0] == "explicit.stat_3217704906"
    assert matcher.match_mod(spell_mod, "Staves")[0] == "explicit.stat_2886964002"
    assert matcher.match_mod(spell_mod, "Wands")[0] == "explicit.stat_586295982"

    # 4. Exact Damnation Shelter helmet repro: Prefix 16% + Suffix 17% Rarity merged -> 33% P+S
    helm_text = """Item Class: Helmets
Rarity: Rare
Damnation Shelter
Sentinel Greathelm
--------
Armour: 329 (augmented)
--------
Item Level: 63
--------
{ Prefix Modifier "Dragon's" (Tier: 1) }
16% increased Rarity of Items found
{ Prefix Modifier "Sturdy" (Tier: 7) }
+55 to Armour
{ Suffix Modifier "of Excavation" (Tier: 2) }
+22 to Accuracy Rating
{ Suffix Modifier "of the Glow" (Tier: 2) }
10% increased Light Radius
{ Suffix Modifier "of Rarity" (Tier: 1) }
17% increased Rarity of Items found
"""
    helm = parse_item_text(helm_text)
    rows = matcher.build_filter_rows(helm, min_roll_ratio=0.85)
    rarity_rows = [r for r in rows if r.stat_id == "explicit.stat_3917489142"]
    assert len(rarity_rows) == 1
    assert not any(r.stat_id == "explicit.stat_2306002879" for r in rows)
    rar_row = rarity_rows[0]
    assert rar_row.value == 33.0
    assert rar_row.min_val == 28.0
    assert rar_row.tier_tag == "P+S"
    assert rar_row.note == "16 + 17"
    assert "33% increased Rarity of Items found" in rar_row.label
    assert rar_row.enabled is True

    query = matcher.build_trade_query(helm, rows, match_all=True, instant_only=True)
    stat_filters = query["query"]["stats"][0]["filters"]
    assert {"id": "explicit.stat_3917489142", "value": {"min": 28.0}} in stat_filters
    assert not any(f["id"] == "explicit.stat_2306002879" for f in stat_filters)


def test_refresh_from_trade2_api_multigroup_preserve_and_negate(tmp_path) -> None:
    from poe2_exalt_overlay.stat_matcher import _infer_scope_from_text

    assert _infer_scope_from_text("+# to Foo (Local)") == "local"
    assert _infer_scope_from_text("#% increased Foo (Global)") == "global"
    assert _infer_scope_from_text("#% increased Armour") == "armour"
    assert _infer_scope_from_text("#% increased Armour from Equipped Body Armour") == "any"
    assert _infer_scope_from_text("#% increased Evasion Rating while Moving") == "any"
    assert _infer_scope_from_text("#% increased Physical Damage") == "weapon"
    assert _infer_scope_from_text("#% increased Physical Damage with Bows") == "any"
    assert _infer_scope_from_text("Adds # to # Fire Damage") == "weapon"

    payload = {
        "result": [
            {
                "id": "explicit",
                "entries": [
                    {"id": "explicit.stat_3917489142", "text": "#% increased Rarity of Items found"},
                    {"id": "explicit.stat_2306002879", "text": "#% increased Rarity of Items found"},
                    {"id": "explicit.stat_888001", "text": "#% increased Nebula Velocity"},
                    {"id": "explicit.stat_888002", "text": "#% less Nebula Drain"},
                ],
            },
            {
                "id": "fractured",
                "entries": [{"id": "fractured.stat_991001", "text": "+# to Fractured Echo"}],
            },
            {
                "id": "desecrated",
                "entries": [{"id": "desecrated.stat_991002", "text": "#% more Abyssal Resonance"}],
            },
            {
                "id": "rune",
                "entries": [{"id": "rune.stat_991003", "text": "+# to Rune Resonance"}],
            },
            {
                "id": "enchant",
                "entries": [{"id": "enchant.stat_991004", "text": "#% faster Enchant Pulse"}],
            },
            {
                "id": "crafted",
                "entries": [{"id": "crafted.stat_991005", "text": "+# to Crafted Ward"}],
            },
            {
                "id": "sanctum",
                "entries": [{"id": "sanctum.stat_991006", "text": "#% increased Resolve Recovery"}],
            },
        ]
    }
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)))
    matcher = StatMatcher(cache_dir=tmp_path)
    try:
        assert matcher.refresh_from_trade2_api(client) is True
    finally:
        client.close()

    # 1. All 6 extra groups ingested into both catalog and matcher index with proper tags
    cat = matcher.catalog_entries_for_class("Body Armours")
    tags_by_sid = {e["stat_id"]: e["tag"] for e in cat}
    assert tags_by_sid["fractured.stat_991001"] == "FRAC"
    assert tags_by_sid["desecrated.stat_991002"] == "DES"
    assert tags_by_sid["rune.stat_991003"] == "RUNE"
    assert tags_by_sid["enchant.stat_991004"] == "ENC"
    assert tags_by_sid["crafted.stat_991005"] == "CRFT"
    assert tags_by_sid["sanctum.stat_991006"] == "SANCT"

    # 2. Negate polarity detection for increased->reduced, more->less, faster->slower
    sid, invert, _ = matcher.match_mod(
        ItemMod(raw_text="12% reduced Nebula Velocity", clean_text="12% reduced Nebula Velocity", values=[12.0], origin=ModOrigin.EXPLICIT),
        "Rings",
    )
    assert sid == "explicit.stat_888001" and invert is True

    sid_less, invert_less, _ = matcher.match_mod(
        ItemMod(raw_text="8% less Abyssal Resonance", clean_text="8% less Abyssal Resonance", values=[8.0], origin=ModOrigin.DESECRATED),
        "Amulets",
    )
    assert sid_less == "desecrated.stat_991002" and invert_less is True

    sid_slow, invert_slow, _ = matcher.match_mod(
        ItemMod(raw_text="15% slower Enchant Pulse", clean_text="15% slower Enchant Pulse", values=[15.0], origin=ModOrigin.ENCHANT),
        "Helmets",
    )
    assert sid_slow == "enchant.stat_991004" and invert_slow is True

    # Standalone "less" entry stays negate=False
    sid_standalone, invert_standalone, _ = matcher.match_mod(
        ItemMod(raw_text="10% less Nebula Drain", clean_text="10% less Nebula Drain", values=[10.0], origin=ModOrigin.EXPLICIT),
        "Rings",
    )
    assert sid_standalone == "explicit.stat_888002" and invert_standalone is False

    # 3. Existing v1.16.0 equipment vs map Rarity disambiguation preserved after API refresh
    rar_mod = ItemMod(
        raw_text="16% increased Rarity of Items found",
        clean_text="16% increased Rarity of Items found",
        values=[16.0],
        origin=ModOrigin.EXPLICIT,
    )
    assert matcher.match_mod(rar_mod, "Helmets")[0] == "explicit.stat_3917489142"
    assert matcher.match_mod(rar_mod, "Waystones")[0] == "explicit.stat_2306002879"


def test_build_trade_site_url_and_seller_url_use_gzip_slug() -> None:
    """PoE 2 1.0: build_trade_site_url and build_seller_trade_url emit H4sI... gzip path slugs."""
    from urllib.parse import urlparse

    from poe2_exalt_overlay.stat_matcher import (
        build_seller_trade_url,
        build_trade_site_url,
        decode_trade_query_slug,
        encode_trade_query_slug,
        to_live_trade_url,
    )

    payload = {
        "query": {
            "status": {"option": "securable"},
            "name": "Agnar",
            "stats": [{"type": "and", "filters": []}],
            "filters": {
                "trade_filters": {
                    "filters": {"price": {"max": 100.0, "option": "exalted"}}
                }
            },
        },
        "sort": {"price": "asc"},
    }
    slug = encode_trade_query_slug(payload)
    assert slug.startswith("H4sI")
    assert "=" not in slug
    decoded = decode_trade_query_slug(slug)
    # Only inner query object is compressed (no outer "sort" wrapper)
    assert decoded == payload["query"]
    assert "sort" not in decoded

    url = build_trade_site_url("Fate of the Vaal", payload)
    assert url == f"https://pathofexile2.com/trade/search/poe2/Fate%20of%20the%20Vaal/{slug}"
    assert "?q=" not in url

    seller_url = build_seller_trade_url("Fate of the Vaal", payload, "M3rcylessMaui#2212")
    assert seller_url.startswith("https://pathofexile2.com/trade/search/poe2/Fate%20of%20the%20Vaal/H4sI")
    assert "?q=" not in seller_url
    seller_slug = urlparse(seller_url).path.rstrip("/").rsplit("/", 1)[-1]
    seller_decoded = decode_trade_query_slug(seller_slug)
    assert seller_decoded is not None
    tf = seller_decoded["filters"]["trade_filters"]["filters"]
    assert tf["account"] == {"input": "M3rcylessMaui#2212"}
    assert tf["price"] == {"max": 100.0, "option": "exalted"}

    live_url = to_live_trade_url(url)
    assert live_url == f"{url}/live"

    # Reject non-H4sI, corrupt, or oversized slugs
    assert decode_trade_query_slug("") is None
    assert decode_trade_query_slug("abc123") is None
    assert decode_trade_query_slug("H4sI_invalid_base64!!!") is None
    assert decode_trade_query_slug(slug, max_bytes=10) is None


def test_parse_trade_api_item_poe2_1_0_flags_domain_and_unrevealed() -> None:
    from poe2_exalt_overlay.item_parser import parse_trade_api_item

    # 1. Pain Barb-style PoE 2 1.0 Trade2 JSON: desecrated=True, no desecratedMods/fracturedMods
    pain_barb = {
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
    parsed = parse_trade_api_item(pain_barb)
    assert parsed.unrevealed_desecrated is False
    by_txt = {m.clean_text: m for m in parsed.mods}

    glory = by_txt["Generate 1 Glory when you kill an enemy"]
    assert glory.origin == ModOrigin.FRACTURED
    assert glory.affix_type == "suffix"
    assert glory.tier == 2

    light = by_txt["Adds 5 to 136 Lightning Damage"]
    assert light.origin == ModOrigin.DESECRATED
    assert light.affix_type == "prefix"
    assert light.tier == 4

    assert by_txt["95% increased Physical Damage"].origin == ModOrigin.EXPLICIT
    assert (by_txt["95% increased Physical Damage"].affix_type, by_txt["95% increased Physical Damage"].tier) == ("prefix", 5)
    assert by_txt["Adds 13 to 17 Cold Damage"].origin == ModOrigin.EXPLICIT
    assert (by_txt["Adds 13 to 17 Cold Damage"].affix_type, by_txt["Adds 13 to 17 Cold Damage"].tier) == ("prefix", 8)
    assert by_txt["Leeches 8.25% of Physical Damage as Life"].origin == ModOrigin.EXPLICIT
    assert (by_txt["Leeches 8.25% of Physical Damage as Life"].affix_type, by_txt["Leeches 8.25% of Physical Damage as Life"].tier) == ("suffix", 2)
    assert by_txt["+2 to Level of all Melee Skills"].origin == ModOrigin.EXPLICIT
    assert (by_txt["+2 to Level of all Melee Skills"].affix_type, by_txt["+2 to Level of all Melee Skills"].tier) == ("suffix", 4)

    # 2. 5-mod Rare with revealed desecrated via flags dict, direct boolean, and list flags
    for desec_entry in (
        {"description": "+30% to Fire Resistance", "flags": {"desecrated": True}, "domain": "desecrated"},
        {"description": "+30% to Fire Resistance", "desecrated": True},
        {"description": "+30% to Fire Resistance", "flags": ["desecrated"]},
    ):
        rare5 = parse_trade_api_item(
            {
                "name": "Storm Edge",
                "typeLine": "Twilight Longsword",
                "frameType": 2,
                "desecrated": True,
                "explicitMods": [
                    "90% increased Physical Damage",
                    "Adds 10 to 20 Fire Damage",
                    "12% increased Attack Speed",
                    "+40 to Accuracy Rating",
                    desec_entry,
                ],
            }
        )
        assert rare5.unrevealed_desecrated is False
        fire_mod = next(m for m in rare5.mods if m.clean_text == "+30% to Fire Resistance")
        assert fire_mod.origin == ModOrigin.DESECRATED

    # 3. 6/6 Rare with desecrated=True and plain-string explicitMods (no veiledMods)
    rare6_plain = parse_trade_api_item(
        {
            "name": "Plain Blade",
            "typeLine": "Twilight Longsword",
            "frameType": 2,
            "desecrated": True,
            "explicitMods": [
                "95% increased Physical Damage",
                "Adds 13 to 17 Cold Damage",
                "Adds 5 to 136 Lightning Damage",
                "Leeches 8.25% of Physical Damage as Life",
                "+2 to Level of all Melee Skills",
                "+12% to Attack Speed",
            ],
        }
    )
    assert rare6_plain.unrevealed_desecrated is False

    # 4a. veiledMods -> unrevealed_desecrated=True and no bogus mod row added
    with_veiled_mods = parse_trade_api_item(
        {
            "name": "Veiled Blade",
            "typeLine": "Twilight Longsword",
            "frameType": 2,
            "veiledMods": ["Desecrated Suffix"],
            "explicitMods": ["95% increased Physical Damage"],
        }
    )
    assert with_veiled_mods.unrevealed_desecrated is True
    assert [m.clean_text for m in with_veiled_mods.mods] == ["95% increased Physical Damage"]

    # 4b. veiled=True -> unrevealed_desecrated=True
    with_veiled_flag = parse_trade_api_item(
        {
            "name": "Flagged Veil",
            "typeLine": "Twilight Longsword",
            "frameType": 2,
            "veiled": True,
        }
    )
    assert with_veiled_flag.unrevealed_desecrated is True

    # 4c. Partially revealed Unique (Heart of the Well-style)
    partial_unique = parse_trade_api_item(
        {
            "name": "Heart of the Well",
            "typeLine": "Diamond",
            "frameType": 3,
            "desecrated": True,
            "explicitMods": [
                {"description": "+10% to All Elemental Resistances", "flags": {"desecrated": True}},
                {"description": "Desecrated Prefix", "flags": {"veiled": True}},
            ],
        }
    )
    assert partial_unique.unrevealed_desecrated is True
    assert len(partial_unique.mods) == 1
    assert partial_unique.mods[0].origin == ModOrigin.DESECRATED
    assert partial_unique.mods[0].clean_text == "+10% to All Elemental Resistances"

    # 4d. Fully revealed Unique with "Desecrated Modifier magnitudes" mod preserved
    unborn_lich = parse_trade_api_item(
        {
            "name": "The Unborn Lich",
            "typeLine": "Ravenous Staff",
            "frameType": 3,
            "desecrated": True,
            "explicitMods": [
                "67% increased Desecrated Modifier magnitudes",
                {"description": "+43 to Spirit", "flags": {"desecrated": True}},
            ],
        }
    )
    assert unborn_lich.unrevealed_desecrated is False
    ul_texts = [m.clean_text for m in unborn_lich.mods]
    assert "67% increased Desecrated Modifier magnitudes" in ul_texts
    spirit_mod = next(m for m in unborn_lich.mods if m.clean_text == "+43 to Spirit")
    assert spirit_mod.origin == ModOrigin.DESECRATED

    # 5. mutatedMods support + direct entry_dict["mods"][0]["tier"] extraction
    mutated = parse_trade_api_item(
        {
            "name": "Mutant Edge",
            "typeLine": "Twilight Longsword",
            "frameType": 2,
            "mutatedMods": ["+25% to Chaos Resistance"],
            "explicitMods": [
                {
                    "description": "Adds 10 to 20 Fire Damage",
                    "flags": {"desecrated": True},
                    "mods": [{"name": "Incinerating", "tier": "P1"}],
                },
            ],
        }
    )
    assert mutated.unrevealed_desecrated is False
    mut_by_txt = {m.clean_text: m for m in mutated.mods}
    assert mut_by_txt["+25% to Chaos Resistance"].origin == ModOrigin.EXPLICIT
    fire_direct = mut_by_txt["Adds 10 to 20 Fire Damage"]
    assert fire_direct.origin == ModOrigin.DESECRATED
    assert fire_direct.affix_type == "prefix"
    assert fire_direct.tier == 1
    assert fire_direct.mod_name == "Incinerating"




