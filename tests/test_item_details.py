"""Tests for PoE2DB item detail parsing, caching, Trade2 API text parsing, and Market preview assembly."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from poe2_exalt_overlay.item_details import (
    ItemDetailsClient,
    build_market_quote_preview,
    poe2db_lang_code,
    poe2db_slug_candidates,
    parse_poe2db_item_html,
)
from poe2_exalt_overlay.item_parser import parse_trade_api_item
from poe2_exalt_overlay.models import EconomyQuote, ItemMod, ModOrigin, ParsedItem, TradeListing

# Realistic HTML fixtures matching live poe2db.tw markup captured on 2026-12-26
_EMERGENT_VIGOUR_EN_HTML = """
<div class="newItemPopup CurrencyPopup  item-popup--poe2 ">
    <div class="itemHeader singleLine">
        <div class="itemName typeLine"><span class="lc">Emergent Vigour</span></div>
    </div>
    <div class="content">
        <div class="Stats">
            <div class="property"><span class="KeywordPopups">Rune</span></div>
            <div class="property">Limited to: <span class="colourDefault">1 Ancient Augment</span></div>
            <div class="separator"></div>
            <div class="requirements">Requires: <span class="colourDefault">Level 60</span></div>
            <div class="separator"></div>
            <div class="implicitMod"><a class="ItemClasses">Helmets</a>: <span class="mod-value">+1</span> to maximum Life per 8 Armour on Equipped Helmet</div>
            <div class="implicitMod"><a class="ItemClasses">Body Armours</a>: Gain Maximum Energy Shield equal to <span class="mod-value">50</span>% of total<br/>Strength Requirements of Equipped Armour Items</div>
            <div class="implicitMod"><a class="ItemClasses">Boots</a>: Hits against you have no Critical Damage Bonus while on Consecrated Ground</div>
            <div class="separator"></div>
            <div class="bondedMod"><span class="KeywordPopups">Bonded</span>:</div>
            <div class="bondedMod"><a class="ItemClasses">Helmets</a>: <span class="mod-value">+20</span> to Spirit</div>
            <div class="bondedMod"><a class="ItemClasses">Body Armours</a>: <span class="mod-value">+20</span> to Strength</div>
            <div class="bondedMod"><a class="ItemClasses">Boots</a>: <span class="mod-value">20</span>% increased Effect of Consecrated Ground</div>
        </div>
        <div class="separator"></div>
        <div class="default fst-italic">
            Place into an empty Augment Socket in a weapon or armour to apply its effect to that item. Once socketed it cannot be retrieved but can be replaced by other Augment items.
        </div>
    </div>
</div>
<div class="itemboximage">
    <img loading="lazy" class="" src="https://cdn.poe2db.tw/image/Art/2DItems/Currency/Runes/EmergentVigour.webp"/>
</div>
"""

_EMERGENT_VIGOUR_TR_HTML = """
<div class="newItemPopup CurrencyPopup  item-popup--poe2 ">
    <div class="itemHeader singleLine">
        <div class="itemName typeLine"><span class="lc">Filizlenen Kuvveti</span></div>
    </div>
    <div class="content">
        <div class="Stats">
            <div class="property"><span class="KeywordPopups">Rün</span></div>
            <div class="property">Limit:: <span class="colourDefault">1 Kadim Takviye</span></div>
            <div class="separator"></div>
            <div class="requirements">Gerektirdiği: <span class="colourDefault">Seviye 60</span></div>
            <div class="separator"></div>
            <div class="implicitMod">Başlık: +1 to maximum Life per 8 Armour on Equipped Helmet</div>
            <div class="bondedMod">Bağlı:</div>
            <div class="bondedMod">Başlık: Ruha +20</div>
        </div>
        <div class="separator"></div>
        <div class="default fst-italic">
            Bir silah veya zırhtaki boş bir takviye yuvasına yerleştirin.
        </div>
    </div>
</div>
<div class="itemboximage">
    <img loading="lazy" src="https://cdn.poe2db.tw/image/Art/2DItems/Currency/Runes/EmergentVigour.webp"/>
</div>
"""

_OMEN_OF_LIGHT_HTML = """
<div class="newItemPopup CurrencyPopup item-popup--poe2">
    <div class="itemHeader singleLine">
        <div class="itemName typeLine"><span class="lc">Omen of Light</span></div>
    </div>
    <div class="content">
        <div class="Stats">
            <div class="property">Omen</div>
            <div class="property">Stack Size: <span class='colourDefault'>1 / 10</span></div>
            <div class="separator"></div>
            <div class="explicitMod">While this item is active in your inventory your next<br />
Orb of Annulment will remove only Desecrated modifiers</div>
        </div>
        <div class="separator"></div>
        <div class="default fst-italic">
            Right click this item in your inventory to set it to be active. This item is consumed when triggered.
Shift click to unstack.
        </div>
    </div>
</div>
<div class="itemboximage">
    <img loading="lazy" src="https://cdn.poe2db.tw/image/Art/2DItems/Currency/Omens/OmenOnAnnulRemoveAbyssMod.webp"/>
</div>
"""

_PRAGMATISM_HTML = """
<div class="newItemPopup UniquePopup item-popup--poe2">
    <div class="itemHeader doubleLine">
        <div class="itemName"><span class="lc">Pragmatism</span></div>
        <div class="itemName typeLine"><span class="lc">Maji Platemail</span></div>
    </div>
    <div class="content">
        <div class="Stats">
            <div class="property">Body Armours</div>
            <div class="property">Quality: <span class='colourAugmented'>+20%</span></div>
            <div class="property">Armour: <span class='colourAugmented'>(1090-1308)</span></div>
            <div class="property">Evasion Rating: <span class='colourAugmented'>(993-1192)</span></div>
            <div class="separator"></div>
            <div class="requirements">Requires: <span class="colourDefault">Level 65</span>, <span class="colourDefault">67 Str</span>, <span class="colourDefault">67 Dex</span></div>
            <div class="separator"></div>
            <div class="explicitMod"><span class="mod-value">(200<span class="ndash">—</span>260)</span>% increased Armour and Evasion</div>
            <div class="explicitMod">+(10—20)% to all Elemental Resistances</div>
        </div>
        <div class="separator"></div>
        <div class="FlavourText">
            The Wildwood was not Viridi's only gift -<br/>in time, she bestowed another upon the Maji.
        </div>
    </div>
</div>
<div class="itemboximage">
    <img loading="lazy" src="https://cdn.poe2db.tw/image/Art/2DItems/Armours/BodyArmours/Uniques/Pragmatism.webp"/>
</div>
"""

_RAKIATA_GEM_HTML = """
<div class="newItemPopup GemPopup GemUnique item-popup--poe2">
    <div class="itemHeader doubleLine">
        <div class="itemName"><span class="lc">Rakiata's Flow</span></div>
        <div class="itemName typeLine"><span class="lc"><span class="GemTags">Support</span></span></div>
    </div>
    <div class="content">
        <div class="Stats">
            <div class="property">Lineage</div>
            <div class="property">Cost Multiplier: <span class='colourDefault'>120%</span></div>
            <div class="requirements">Requires: <span class="colourDefault">Level 65</span></div>
            <div class="requirements">Support Requirements: <span class="colourDefault">+5 Dex</span></div>
            <div class="separator"></div>
            <div class="secDescrText">Supports Skills that Hit, causing those Hits to treat target Elemental Resistances as inverted.</div>
            <div class="separator"></div>
            <div class="explicitMod">Hits with Supported Skills treat Enemy Monster Elemental Resistance values as inverted if Empowered</div>
        </div>
        <div class="separator"></div>
        <div class="FlavourText">The Tasalio Tribe developed their own Way.</div>
        <div class="separator"></div>
        <div class="default fst-italic">Place into a Skill's Support Gem socket in the Skills Panel.</div>
    </div>
</div>
<div class="itemboximage">
    <img loading="lazy" class="" src="https://cdn.poe2db.tw/image/Art/2DItems/Gems/New/NewSupport/Lineage/Rakiata.webp"/>
    <img loading="lazy" class="supportIcon" src="https://cdn.poe2db.tw/image/art/2dart/skillicons/support/4k/blankgreensupport.webp"/>
</div>
"""


def test_poe2db_slug_and_lang_helpers() -> None:
    assert poe2db_lang_code("tr") == "tr"
    assert poe2db_lang_code("zh") == "cn"
    assert poe2db_lang_code("en") == "us"

    assert poe2db_slug_candidates("Emergent Vigour") == ["Emergent_Vigour"]
    assert poe2db_slug_candidates("Quipolatl's Thesis") == [
        "Quipolatls_Thesis",
        "Quipolatl%27s_Thesis",
    ]
    assert poe2db_slug_candidates("Painter’s Servant", "Torn Gloves", allow_base_fallback=False) == [
        "Painters_Servant",
        "Painter%27s_Servant",
    ]
    assert poe2db_slug_candidates("My Custom Rune (Level 20)", "Iron Rune", allow_base_fallback=True) == [
        "My_Custom_Rune",
        "Iron_Rune",
    ]


def test_parse_poe2db_rune_en_and_tr() -> None:
    item_en = parse_poe2db_item_html(_EMERGENT_VIGOUR_EN_HTML)
    assert item_en is not None
    assert item_en.name == "Emergent Vigour"
    assert item_en.rarity == "Currency"
    assert item_en.item_class == "Rune"
    assert item_en.req_level == 60
    assert any(p[0] == "Limited to" and p[1][0][0] == "1 Ancient Augment" for p in item_en.display_properties)
    imp_texts = [m.clean_text for m in item_en.mods if m.origin == ModOrigin.IMPLICIT]
    bonded_texts = [m.clean_text for m in item_en.mods if m.origin == ModOrigin.RUNE]
    assert len(imp_texts) == 3
    assert "50% of total Strength Requirements" in imp_texts[1]
    assert bonded_texts[0] == "Bonded:"
    assert any("+20 to Spirit" in b for b in bonded_texts)
    assert "empty Augment Socket" in item_en.descr_text
    assert item_en.icon_url.endswith("EmergentVigour.webp")

    item_tr = parse_poe2db_item_html(_EMERGENT_VIGOUR_TR_HTML)
    assert item_tr is not None
    assert item_tr.name == "Filizlenen Kuvveti"
    assert item_tr.item_class == "Rün"
    assert item_tr.req_level == 60
    assert any(p[0] == "Limit" and p[1][0][0] == "1 Kadim Takviye" for p in item_tr.display_properties)
    assert any(m.origin == ModOrigin.RUNE and m.clean_text == "Bağlı:" for m in item_tr.mods)


def test_parse_poe2db_omen_unique_and_gem() -> None:
    omen = parse_poe2db_item_html(_OMEN_OF_LIGHT_HTML)
    assert omen is not None
    assert omen.name == "Omen of Light"
    assert omen.item_class == "Omen"
    exp_mods = [m.clean_text for m in omen.mods if m.origin == ModOrigin.EXPLICIT]
    assert len(exp_mods) == 1
    assert "Orb of Annulment will remove only Desecrated modifiers" in exp_mods[0]
    assert "Right click this item" in omen.descr_text
    assert "Shift click to unstack." in omen.descr_text

    uniq = parse_poe2db_item_html(_PRAGMATISM_HTML)
    assert uniq is not None
    assert uniq.rarity == "Unique"
    assert uniq.name == "Pragmatism"
    assert uniq.base_type == "Maji Platemail"
    assert uniq.req_level == 65
    assert uniq.req_str == 67
    assert uniq.req_dex == 67
    assert any(p[0] == "Armour" and p[1][0][1] == 1 for p in uniq.display_properties)
    assert any("(200-260)% increased Armour and Evasion" in m.clean_text for m in uniq.mods)
    assert len(uniq.flavour_text) == 2

    gem = parse_poe2db_item_html(_RAKIATA_GEM_HTML)
    assert gem is not None
    assert gem.rarity == "Gem"
    assert gem.name == "Rakiata's Flow"
    assert gem.base_type == "Support"
    assert gem.req_level == 65
    assert any(p[0] == "Support Requirements" for p in gem.display_properties)
    assert "treat target Elemental Resistances as inverted" in gem.sec_descr_text
    assert "Skills Panel" in gem.descr_text
    assert gem.icon_url.endswith("Rakiata.webp")
    assert "supportIcon" not in gem.icon_url and "blankgreensupport" not in gem.icon_url


def test_parse_trade_api_item_text_fields() -> None:
    parsed = parse_trade_api_item(
        {
            "name": "",
            "typeLine": "Omen of Light",
            "frameType": 5,
            "utilityMods": ["+10% to Movement Speed"],
            "explicitMods": ["Removes only Desecrated modifiers"],
            "secDescrText": "Applies to your next Annulment.",
            "descrText": "Right click this item in your inventory.\nShift click to unstack.",
            "flavourText": ["Line one.\r\nLine two.", "Line three."],
        }
    )
    assert any(m.origin == ModOrigin.IMPLICIT and "Movement Speed" in m.clean_text for m in parsed.mods)
    assert parsed.sec_descr_text == "Applies to your next Annulment."
    assert parsed.descr_text == "Right click this item in your inventory.\nShift click to unstack."
    assert parsed.flavour_text == ["Line one.", "Line two.", "Line three."]


def test_item_details_client_cache_and_permission_safety(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    q = EconomyQuote(
        name="Emergent Vigour",
        base_type="Emergent Vigour",
        category="Runes",
        exalted_value=5193.0,
        divine_value=15.1,
        chaos_value=372.3,
    )
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "/tr/" in str(request.url):
            return httpx.Response(200, text=_EMERGENT_VIGOUR_TR_HTML)
        return httpx.Response(200, text=_EMERGENT_VIGOUR_EN_HTML)

    transport = httpx.MockTransport(_handler)
    client = ItemDetailsClient(cache_dir=tmp_path / "item_details")
    with httpx.Client(transport=transport) as http_cli:
        first = client.fetch_item_details(q, "tr", client=http_cli)
    assert first is not None
    assert first.name == "Filizlenen Kuvveti"
    assert len(calls) == 1

    # Fresh client hits disk cache with zero network requests
    client2 = ItemDetailsClient(cache_dir=tmp_path / "item_details")
    cached = client2.get_cached(q, "tr")
    assert cached is not None
    assert cached.name == "Filizlenen Kuvveti"

    # Simulate Windows PermissionError on disk read — must fail gracefully returning None
    def _boom(_self):
        raise PermissionError("WinError 5 denied")

    monkeypatch.setattr(Path, "is_file", _boom)
    client3 = ItemDetailsClient(cache_dir=tmp_path / "item_details")
    assert client3.get_cached(q, "tr") is None


def test_build_market_quote_preview_blocks_stale_cross_item_listing() -> None:
    rune_quote = EconomyQuote(
        name="Emergent Vigour",
        base_type="Emergent Vigour",
        category="Runes",
        exalted_value=5193.0,
        divine_value=15.1,
        chaos_value=372.3,
    )
    pragmatism_item = ParsedItem(
        raw_text="",
        item_class="Body Armours",
        rarity="Unique",
        name="Pragmatism",
        base_type="Maji Platemail",
        mods=[ItemMod(raw_text="+17% to Chaos Resistance", clean_text="+17% to Chaos Resistance", origin=ModOrigin.EXPLICIT)],
    )
    stale_listing = TradeListing(
        listing_id="L1",
        seller="seller1",
        indexed="",
        age_text="5m",
        original_amount=15.0,
        original_currency="divine",
        exalted_value=5000.0,
        divine_value=15.0,
        item_name="Pragmatism",
        parsed_item=pragmatism_item,
    )
    cached_tr = parse_poe2db_item_html(_EMERGENT_VIGOUR_TR_HTML)
    assert cached_tr is not None

    # Stale Pragmatism listings must NOT leak into Emergent Vigour even if subject key mistakenly matches
    item, src = build_market_quote_preview(
        rune_quote,
        cached_item=cached_tr,
        live_listings=[stale_listing],
        live_subject_key="Emergent Vigour",
        category_display="Runelar",
    )
    assert src == "poe2db.tw"
    assert item.name == "Emergent Vigour"
    assert item.base_type == "Filizlenen Kuvveti"
    assert not any("Chaos Resistance" in m.clean_text for m in item.mods)
    assert any(m.origin == ModOrigin.RUNE for m in item.mods)

    # Matching Trade2 listing wins over cache and backfills missing descr_text from cache
    rune_live_item = ParsedItem(
        raw_text="",
        item_class="Rune",
        rarity="Currency",
        name="Emergent Vigour",
        base_type="Emergent Vigour",
        mods=[ItemMod(raw_text="Helmets: +1 to Life", clean_text="Helmets: +1 to Life", origin=ModOrigin.IMPLICIT)],
    )
    matching_listing = TradeListing(
        listing_id="L2",
        seller="seller2",
        indexed="",
        age_text="2m",
        original_amount=15.0,
        original_currency="divine",
        exalted_value=5000.0,
        divine_value=15.0,
        item_name="Emergent Vigour",
        parsed_item=rune_live_item,
    )
    item2, src2 = build_market_quote_preview(
        rune_quote,
        cached_item=cached_tr,
        live_listings=[matching_listing],
        live_subject_key="Emergent Vigour",
        category_display="Runelar",
    )
    assert src2 == "Trade2"
    assert item2.descr_text == cached_tr.descr_text
