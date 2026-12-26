"""Path of Exile 2 (1.0) eşya analizi, craft adımı ve canlı currency maliyet öneri motoru."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Literal

from .economy_client import EconomyClient, _norm_key
from .i18n import craft_budget_label, craft_risk_label, t
from .models import (
    CraftItemAnalysis,
    CraftPlanResult as _BaseCraftPlanResult,
    CraftRecommendation,
    CurrencyRates,
    EconomyQuote,
    ItemMod,
    ModOrigin,
    ParsedItem,
)
from .socketables import SocketableOption, rank_socketables_for_item

_CRAFT_POOLS_PATH = Path(__file__).resolve().parent / "data" / "craft_pools.json"


@lru_cache(maxsize=1)
def load_craft_pools() -> dict[str, Any]:
    """Load the versioned PoE 2 1.0 estimated crafting mod-pool metadata."""
    try:
        from .data_updater import resolve_data_file

        path = resolve_data_file("craft_pools.json") or _CRAFT_POOLS_PATH
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


@dataclass
class CraftEVOption:
    """Honest EV comparison entry for an exalt/omen/reroll crafting action."""

    option_id: str
    label: str
    currencies: list[str]
    total_cost_ex: float | None
    est_hit_chance_pct: float | None
    estimated: bool = True
    odds_marker: str = "Est."
    expected_cost_per_hit_ex: float | None = None
    risk: Literal["safe", "medium", "high"] = "safe"
    note: str = ""


@dataclass
class WaystoneGradeResult:
    """Juice-vs-Safety craft grade for Waystones and Precursor Tablets."""

    kind: Literal["waystone", "tablet"]
    tier: int | None
    bucket: Literal["sustain_t1_14", "juice_t15_16", "tablet"]
    mod_count: int
    nexus_ready: bool
    juice_score: int
    danger_count: int
    action: Literal["Exalt", "Desecrate", "Vaal", "Run As-Is", "Bulk-Sell"]
    reason: str


@dataclass
class CraftPlanResult(_BaseCraftPlanResult):
    """Backwards-compatible CraftPlanResult enriched with EV options, socketables, and build direction."""

    ev_options: list[CraftEVOption] = field(default_factory=list)
    waystone_grade: WaystoneGradeResult | None = None
    direction_mode: str = "item"
    active_direction_label: str = ""
    build_mismatch_hint: str = ""
    effective_sockets: int = 0
    socketable_options: list[SocketableOption] = field(default_factory=list)
    is_shaman_bonded: bool = False


_DANGER_WAYSTONE_PATTERNS = (
    "cannot regenerate",
    "no regen",
    "minus maximum",
    "-max",
    "elemental weakness",
    "temporal chains",
    "penetrate",
    "penetration",
    "critical hit chance",
    "critical damage",
    "less recovery",
    "reduced recovery",
    "reflect",
)

_MARTIAL_WEAPON_CLASSES = {
    "Two Hand Swords",
    "One Hand Swords",
    "Two Hand Axes",
    "One Hand Axes",
    "Two Hand Maces",
    "One Hand Maces",
    "Bows",
    "Crossbows",
    "Quarterstaves",
    "Spears",
    "Claws",
    "Daggers",
    "Flails",
    "Talismans",
}

_CASTER_WEAPON_CLASSES = {"Wands", "Staves", "Sceptres"}
_ARMOUR_CLASSES = {"Body Armours", "Helmets", "Gloves", "Boots"}
_SHIELD_CLASSES = {"Shields", "Tower Shields", "Crest Shields", "Targes", "Bucklers", "Foci"}
_JEWELLERY_CLASSES = {"Rings", "Amulets", "Belts"}
_FLASK_CHARM_CLASSES = {"Life Flasks", "Mana Flasks", "Charms"}

_TWO_SOCKET_CLASSES = {
    "Two Hand Swords",
    "Two Hand Axes",
    "Two Hand Maces",
    "Bows",
    "Crossbows",
    "Quarterstaves",
    "Staves",
    "Talismans",
    "Body Armours",
}

_ONE_SOCKET_CLASSES = {
    "One Hand Swords",
    "One Hand Axes",
    "One Hand Maces",
    "Spears",
    "Claws",
    "Daggers",
    "Flails",
    "Wands",
    "Sceptres",
    "Helmets",
    "Gloves",
    "Boots",
    "Shields",
    "Tower Shields",
    "Crest Shields",
    "Targes",
    "Bucklers",
    "Foci",
}

_AFFIX_ORIGINS = {
    ModOrigin.EXPLICIT,
    ModOrigin.FRACTURED,
    ModOrigin.DESECRATED,
    ModOrigin.CRAFTED,
}

_PHYS_PCT_RE = re.compile(r"^\+?(\d+(?:\.\d+)?)%\s+increased\s+physical\s+damage$", re.IGNORECASE)
_ACC_RE = re.compile(r"^\+?\d+(?:\.\d+)?\s+to\s+accuracy\s+rating$", re.IGNORECASE)
_DEF_PCT_RE = re.compile(
    r"^\+?(\d+(?:\.\d+)?)%\s+increased\s+(?:armour|evasion|energy\s+shield|armour\s+and\s+evasion|armour\s+and\s+energy\s+shield|evasion\s+and\s+energy\s+shield)",
    re.IGNORECASE,
)
_STUN_RECOV_RE = re.compile(r"stun\s+and\s+ailment\s+threshold|block\s+and\s+stun\s+recovery", re.IGNORECASE)


def _classify_item_category(item: ParsedItem) -> str:
    cls = (item.item_class or "").strip()
    if cls in _MARTIAL_WEAPON_CLASSES:
        return "martial_weapon"
    if cls in _CASTER_WEAPON_CLASSES:
        return "caster_weapon"
    if cls in _ARMOUR_CLASSES:
        return "armour"
    if cls in _SHIELD_CLASSES:
        return "shield"
    if cls in _JEWELLERY_CLASSES:
        return "jewellery"
    if cls == "Quivers":
        return "quiver"
    if cls == "Jewels":
        return "jewel"
    if cls == "Waystones" or item.waystone_tier is not None:
        return "waystone"
    if cls == "Precursor Tablets" or "precursor tablet" in cls.lower():
        return "tablet"
    if cls in _FLASK_CHARM_CLASSES:
        return "flask"

    bt = (item.base_type or "").lower()
    if any(k in bt for k in ("sword", "axe", "mace", "bow", "crossbow", "quarterstaff", "spear", "claw", "dagger", "flail")):
        return "martial_weapon"
    if any(k in bt for k in ("wand", "sceptre", " staff")):
        return "caster_weapon"
    if any(k in bt for k in ("greaves", "boots", "gloves", "gauntlets", "helm", "hood", "crown", "coat", "robe", "plate", "armour", "cuirass", "brigandine")):
        return "armour"
    if any(k in bt for k in ("shield", "buckler", "targe", "focus")):
        return "shield"
    if any(k in bt for k in ("ring", "amulet", "belt", "sash")):
        return "jewellery"
    if "quiver" in bt:
        return "quiver"
    if "jewel" in bt:
        return "jewel"
    if "waystone" in bt:
        return "waystone"
    if "tablet" in bt:
        return "tablet"
    if "flask" in bt:
        return "flask"
    return "other"


def _max_sockets_for_item(item: ParsedItem, category: str) -> int:
    cls = (item.item_class or "").strip()
    if cls in _TWO_SOCKET_CLASSES:
        return 2
    if cls in _ONE_SOCKET_CLASSES:
        return 1
    if category == "martial_weapon":
        bt = (item.base_type or "").lower()
        if any(k in bt for k in ("longsword", "greatsword", "greataxe", "maul", "bow", "crossbow", "quarterstaff", "two hand")):
            return 2
        return 1
    if category == "caster_weapon":
        return 2 if "staff" in (item.base_type or "").lower() else 1
    if category == "shield":
        return 1
    if category == "armour":
        return 2 if "body" in cls.lower() or "robe" in (item.base_type or "").lower() or "plate" in (item.base_type or "").lower() else 1
    return 0


def _max_quality_for_item(item: ParsedItem, category: str) -> int:
    cls = (item.item_class or "").strip()
    if category in ("martial_weapon", "caster_weapon", "armour", "shield"):
        return 20
    if cls in ("Rings", "Amulets"):
        return 20
    if cls in ("Life Flasks", "Mana Flasks") or "flask" in (item.base_type or "").lower():
        return 20
    return 0


def _infer_affix_side(clean_text: str, category: str) -> str:
    low = clean_text.strip().lower()
    if not low:
        return "unknown"

    # Açık Suffix kalıpları
    if any(
        k in low
        for k in (
            "attack speed",
            "cast speed",
            "critical hit",
            "critical strike",
            "critical damage",
            "level of all",
            "to strength",
            "to dexterity",
            "to intelligence",
            "to all attributes",
            "resistance",
            "to accuracy rating",
            "life per enemy killed",
            "mana per enemy killed",
            "leeches ",
            "life regeneration",
            "mana regeneration",
            "rarity of items found",
            "reduced attribute requirements",
            "light radius",
            "stun threshold",
            "elemental ailment threshold",
            "charge recovery",
            "charges gained",
            "projectile speed",
            "arrow speed",
            "skill effect duration",
            "cooldown recovery",
            "minion damage",  # çoğunlukla prefix olsa da bazı bağlamlarda değişebilir; aşağıda prefix kontrolü var
        )
    ):
        # istisnalar: "minion damage" / "minion life" prefix olabilir, diğer tüm suffix desenleri net
        if "minion" not in low:
            return "suffix"

    if "causes bleeding" in low or "chance to poison" in low or "chance to blind" in low or "chance to maim" in low:
        return "suffix"

    # Açık Prefix kalıpları
    if any(
        k in low
        for k in (
            "increased physical damage",
            "increased elemental damage with attacks",
            "increased spell damage",
            "increased fire damage",
            "increased cold damage",
            "increased lightning damage",
            "increased chaos damage",
            "adds ",
            "to maximum life",
            "to maximum mana",
            "to maximum energy shield",
            "increased energy shield",
            "to armour",
            "increased armour",
            "to evasion rating",
            "increased evasion",
            "movement speed",
            "to spirit",
            "increased elemental damage",
            "gain ",
            "minion",
        )
    ):
        return "prefix"

    if category == "waystone":
        if any(k in low for k in ("pack size", "rare monsters", "magic monsters", "item rarity", "waystones found")):
            return "prefix"
        return "suffix"

    return "unknown"


def _count_affix_slots(item: ParsedItem, category: str) -> tuple[int, int, int, int, bool]:
    """(occupied, prefix_count, suffix_count, unknown_side_count, exact) döndürür."""
    relevant: list[ItemMod] = [
        m
        for m in item.mods
        if m.origin in _AFFIX_ORIGINS and not m.clean_text.strip().lower().startswith("grants skill:")
    ]

    if relevant and all(m.affix_type in ("prefix", "suffix") for m in relevant):
        seen_keys: set[tuple[str, str, int | None]] = set()
        prefixes = 0
        suffixes = 0
        for idx, mod in enumerate(relevant):
            side = (mod.affix_type or "").lower()
            if mod.mod_name:
                key = (side, mod.mod_name.lower(), mod.tier)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
            else:
                # aynı tipten adsız satırları ayrı say
                _ = idx
            if side == "prefix":
                prefixes += 1
            elif side == "suffix":
                suffixes += 1
        unk = 1 if item.unrevealed_desecrated and not any(m.origin == ModOrigin.DESECRATED for m in relevant) else 0
        total = prefixes + suffixes + unk
        exact = unk == 0
        return total, prefixes, suffixes, unk, exact

    # Standart Ctrl+C metni: sezgisel yan çıkarımı + bariz hybrid birleştirme
    entries: list[tuple[str, str]] = [
        (_infer_affix_side(m.clean_text, category), m.clean_text.strip()) for m in relevant
    ]

    # Silah/Quiver için %Phys + Accuracy hybrid çiftini tek prefix olarak birleştir (en az 2 %Phys varsa)
    if category in ("martial_weapon", "quiver"):
        phys_pct_count = sum(1 for _s, t in entries if _PHYS_PCT_RE.match(t))
        if phys_pct_count >= 2:
            acc_idx = next((i for i, (_s, t) in enumerate(entries) if _ACC_RE.match(t)), None)
            if acc_idx is not None:
                entries.pop(acc_idx)

    # Zırh için çift %Def + Stun Recovery hybrid birleştirme
    if category in ("armour", "shield"):
        def_pct_count = sum(1 for _s, t in entries if _DEF_PCT_RE.match(t))
        if def_pct_count >= 2:
            rec_idx = next((i for i, (_s, t) in enumerate(entries) if _STUN_RECOV_RE.search(t)), None)
            if rec_idx is not None:
                entries.pop(rec_idx)

    prefixes = sum(1 for s, _t in entries if s == "prefix")
    suffixes = sum(1 for s, _t in entries if s == "suffix")
    unk = sum(1 for s, _t in entries if s == "unknown")
    if item.unrevealed_desecrated and not any(m.origin == ModOrigin.DESECRATED for m in relevant):
        unk += 1

    total = prefixes + suffixes + unk
    return total, prefixes, suffixes, unk, False


def _detect_damage_profile(item: ParsedItem, category: str) -> str:
    if category == "caster_weapon":
        return "caster"
    if category == "martial_weapon":
        if item.weapon:
            if item.weapon.phys_dps >= item.weapon.ele_dps * 1.15 and item.weapon.phys_dps > 0:
                return "physical"
            if item.weapon.ele_dps > item.weapon.phys_dps * 1.25:
                return "elemental"
            return "physical" if item.weapon.phys_dps > 0 else "elemental"
        # Modlardan çıkar
        low_mods = " ".join(m.clean_text.lower() for m in item.mods)
        if "physical damage" in low_mods:
            return "physical"
        if any(k in low_mods for k in ("fire damage", "cold damage", "lightning damage", "elemental damage")):
            return "elemental"
        return "physical"
    if category in ("armour", "shield"):
        return "defence"
    if category in ("jewellery", "quiver", "jewel"):
        low_mods = " ".join(m.clean_text.lower() for m in item.mods)
        if "spell" in low_mods or "cast speed" in low_mods:
            return "caster"
        if "adds " in low_mods or "attack" in low_mods:
            return "physical"
        return "defence"
    if category == "waystone":
        return "utility"
    return "unknown"


def _effective_item_level(item: ParsedItem) -> int:
    if item.item_level and item.item_level > 0:
        return int(item.item_level)
    if item.req_level and item.req_level > 0:
        return int(item.req_level)
    return 0


class CraftAdvisor:
    """Path of Exile 2 (1.0) eşyaları için craft analizi ve canlı fiyatlı currency önerileri üretir."""

    def __init__(self, economy: EconomyClient | None = None) -> None:
        self.economy = economy

    def analyze_item(self, item: ParsedItem) -> CraftItemAnalysis:
        cat = _classify_item_category(item)
        max_q = _max_quality_for_item(item, cat)
        max_sock = _max_sockets_for_item(item, cat)
        cur_q = max(0, int(item.quality or 0))
        cur_sock = max(0, int(item.rune_sockets or 0))
        missing_q = max(0, max_q - cur_q)
        missing_sock = max(0, max_sock - cur_sock)

        filled_rune_mods = sum(1 for m in item.mods if m.origin == ModOrigin.RUNE)
        has_fractured = any(m.origin == ModOrigin.FRACTURED for m in item.mods)
        has_crafted = any(m.origin == ModOrigin.CRAFTED for m in item.mods)
        has_desecrated = bool(
            item.unrevealed_desecrated or any(m.origin == ModOrigin.DESECRATED for m in item.mods)
        )

        # Kilit durumları
        is_locked = False
        lock_reason = ""
        can_modify_affixes = False
        can_quality_socket = False

        if item.mirrored:
            is_locked = True
            lock_reason = t("craft.lock.mirrored")
        elif item.corrupted:
            is_locked = True
            lock_reason = t("craft.lock.corrupted")
        elif item.sanctified:
            is_locked = True
            lock_reason = t("craft.lock.sanctified")
        elif item.unidentified:
            can_modify_affixes = False
            can_quality_socket = False
            lock_reason = t("craft.lock.unid")
        elif item.rarity in ("Currency", "Gem") or cat == "other":
            is_locked = True
            lock_reason = t("craft.lock.other")
        else:
            can_quality_socket = True
            can_modify_affixes = item.rarity in ("Normal", "Magic", "Rare")

        if item.rarity == "Rare":
            max_affixes = 4 if cat == "jewel" else 6
        elif item.rarity == "Magic":
            max_affixes = 2
        else:
            max_affixes = 0

        if item.rarity in ("Magic", "Rare") and not item.unidentified:
            occ, pre, suf, unk, exact = _count_affix_slots(item, cat)
            if max_affixes > 0:
                occ = min(max_affixes, occ)
            open_aff = max(0, max_affixes - occ)
        else:
            occ = pre = suf = unk = 0
            open_aff = 0
            exact = False

        eff_lvl = _effective_item_level(item)
        if eff_lvl > 0 and eff_lvl < 65:
            tier_hint = "leveling"
        elif eff_lvl >= 78:
            tier_hint = "endgame"
        else:
            tier_hint = "mid"

        profile = _detect_damage_profile(item, cat)

        highlights: list[str] = []
        if item.weapon:
            w = item.weapon
            if missing_q > 0 and w.pdps_q20 > w.phys_dps:
                highlights.append(
                    t("craft.hl.dps_q20", dps=w.total_dps, pdps=w.phys_dps, dps20=w.total_dps_q20, pdps20=w.pdps_q20)
                )
            else:
                highlights.append(
                    t("craft.hl.dps", dps=w.total_dps, pdps=w.phys_dps, edps=w.ele_dps, aps=w.aps)
                )
        elif item.armour:
            arm_parts = []
            if item.armour.armour > 0:
                arm_parts.append(f"Armour {int(item.armour.armour)}")
            if item.armour.evasion > 0:
                arm_parts.append(f"Evasion {int(item.armour.evasion)}")
            if item.armour.energy_shield > 0:
                arm_parts.append(f"ES {int(item.armour.energy_shield)}")
            if item.armour.spirit > 0:
                arm_parts.append(f"Spirit {int(item.armour.spirit)}")
            if arm_parts:
                highlights.append(t("craft.hl.defence", parts=" · ".join(arm_parts)))

        if item.unrevealed_desecrated:
            highlights.append(t("craft.hl.unrevealed_desec"))
        elif has_desecrated:
            highlights.append(t("craft.hl.has_desec"))
        if has_fractured:
            highlights.append(t("craft.hl.fractured"))
        if has_crafted:
            highlights.append(t("craft.hl.crafted"))

        for m in item.mods:
            low = m.clean_text.lower()
            if "level of all" in low or "grants skill:" in low:
                highlights.append(t("craft.hl.featured_stat", text=m.clean_text))

        return CraftItemAnalysis(
            item=item,
            item_category=cat,
            can_modify_affixes=can_modify_affixes,
            can_quality_socket=can_quality_socket,
            is_locked=is_locked,
            lock_reason=lock_reason,
            max_affixes=max_affixes,
            occupied_affixes=occ,
            open_affixes=open_aff,
            prefix_count=pre,
            suffix_count=suf,
            unknown_side_count=unk,
            affix_counts_exact=exact,
            max_quality=max_q,
            current_quality=cur_q,
            missing_quality=missing_q,
            max_sockets=max_sock,
            current_sockets=cur_sock,
            missing_sockets=missing_sock,
            filled_rune_mods=filled_rune_mods,
            has_desecrated=has_desecrated,
            unrevealed_desecrated=item.unrevealed_desecrated,
            has_fractured=has_fractured,
            has_crafted=has_crafted,
            item_tier_hint=tier_hint,
            damage_profile=profile,
            highlights=highlights,
        )

    def _build_price_index(
        self,
        league: str,
        quotes: Iterable[EconomyQuote] | None,
        rates: CurrencyRates | None,
    ) -> tuple[str, CurrencyRates, dict[str, float]]:
        resolved_league = league or (rates.league if rates else "")
        resolved_rates = rates or CurrencyRates(league=resolved_league)

        if quotes is None and self.economy is not None:
            resolved_league = self.economy.resolve_league(resolved_league or "auto")
            self.economy.ensure_loaded(resolved_league, include_all_categories=True)
            quotes = self.economy.get_all_quotes(resolved_league, include_all=True)
            if rates is None:
                resolved_rates = self.economy.get_rates(resolved_league)

        price_map: dict[str, float] = {}
        if quotes:
            for q in quotes:
                if q.category.startswith("Unique"):
                    continue
                if q.exalted_value and q.exalted_value > 0:
                    price_map[_norm_key(q.name)] = float(q.exalted_value)

        price_map.setdefault("exalted orb", 1.0)
        if resolved_rates.exalted_per_divine > 0:
            price_map.setdefault("divine orb", float(resolved_rates.exalted_per_divine))
        if resolved_rates.exalted_per_chaos > 0:
            price_map.setdefault("chaos orb", float(resolved_rates.exalted_per_chaos))
        price_map.setdefault("well of souls", 0.0)
        return resolved_league, resolved_rates, price_map

    def _lookup_price(self, currency_name: str, price_map: dict[str, float]) -> float | None:
        key = _norm_key(currency_name)
        if key in price_map:
            return round(price_map[key], 2)
        return None

    def _make_rec(
        self,
        *,
        step_order: int,
        phase: str,
        phase_label: str,
        currency_name: str,
        price_map: dict[str, float],
        quantity: int = 1,
        risk: str = "safe",
        budget_tier: str = "budget",
        category_tag: str = "",
        action_title: str = "",
        why: str = "",
        warning: str = "",
        synergy_with: str = "",
    ) -> CraftRecommendation:
        unit_p = 0.0 if _norm_key(currency_name) == "well of souls" else self._lookup_price(currency_name, price_map)
        total_p = round(unit_p * quantity, 2) if unit_p is not None else None
        return CraftRecommendation(
            step_order=step_order,
            phase=phase,  # type: ignore[arg-type]
            phase_label=phase_label,
            currency_name=currency_name,
            quantity=quantity,
            unit_price_ex=unit_p,
            total_cost_ex=total_p,
            risk=risk,  # type: ignore[arg-type]
            risk_label=craft_risk_label(risk),
            budget_tier=budget_tier,  # type: ignore[arg-type]
            budget_label=craft_budget_label(budget_tier),
            category_tag=category_tag,
            action_title=action_title,
            why=why,
            warning=warning,
            synergy_with=synergy_with,
        )

    def _pick_quality_currency(self, analysis: CraftItemAnalysis, effective_goal: str) -> tuple[str, str]:
        cat = analysis.item_category
        cls = (analysis.item.item_class or "").strip()
        if cat == "martial_weapon":
            return "Blacksmith's Whetstone", t("craft.qual.martial")
        if cat == "caster_weapon":
            return "Arcanist's Etcher", t("craft.qual.caster")
        if cat in ("armour", "shield"):
            return "Armourer's Scrap", t("craft.qual.armour")
        if cat == "flask":
            return "Glassblower's Bauble", t("craft.qual.flask")
        if cls in ("Rings", "Amulets"):
            cat_map = {
                "phys_dps": ("Reaver Catalyst", t("craft.qual.cat_phys")),
                "bleed": ("Reaver Catalyst", t("craft.qual.cat_phys")),
                "crit": ("Reaver Catalyst", t("craft.qual.cat_phys")),
                "ele_dps": ("Xoph's Catalyst", t("craft.qual.cat_ele")),
                "fire": ("Xoph's Catalyst", t("craft.qual.cat_ele")),
                "ignite": ("Xoph's Catalyst", t("craft.qual.cat_ele")),
                "cold": ("Tul's Catalyst", t("craft.qual.cat_cold")),
                "lightning": ("Esh's Catalyst", t("craft.qual.cat_lightning")),
                "chaos": ("Chayula's Catalyst", t("craft.qual.cat_chaos")),
                "poison": ("Chayula's Catalyst", t("craft.qual.cat_chaos")),
                "caster": ("Sibilant Catalyst", t("craft.qual.cat_caster")),
                "defence": ("Carapace Catalyst", t("craft.qual.cat_def")),
                "life_res": ("Flesh Catalyst", t("craft.qual.cat_life")),
                "minion": ("Flesh Catalyst", t("craft.qual.cat_life")),
            }
            return cat_map.get(effective_goal, ("Flesh Catalyst", t("craft.qual.cat_default")))
        return "Armourer's Scrap", t("craft.qual.fallback")

    def _pick_runes_for_item(
        self,
        analysis: CraftItemAnalysis,
        effective_goal: str,
        price_map: dict[str, float],
    ) -> list[tuple[str, str, str, str, str]]:
        """(currency_name, budget_tier, action_title, why, synergy) listesi döndürür."""
        cat = analysis.item_category
        if cat == "martial_weapon":
            if effective_goal in ("ele_dps", "lightning", "fire", "cold", "ignite"):
                rune_name = {
                    "fire": "Greater Desert Rune",
                    "ignite": "Greater Desert Rune",
                    "cold": "Greater Glacial Rune",
                }.get(effective_goal, "Greater Storm Rune")
                return [
                    (
                        rune_name,
                        "budget",
                        t("craft.rune.ele_title"),
                        t("craft.rune.ele_why"),
                        t("craft.rune.ele_syn"),
                    ),
                    (
                        "Soul Core of Quipolatl",
                        "endgame",
                        t("craft.rune.aspd_title"),
                        t("craft.rune.aspd_why"),
                        "",
                    ),
                ]
            iron_price = self._lookup_price("Iron Rune", price_map)
            g_iron_price = self._lookup_price("Greater Iron Rune", price_map)
            prefer_name = "Greater Iron Rune"
            alt_note = t("craft.rune.phys_alt")
            if iron_price and g_iron_price and iron_price < g_iron_price * 0.85:
                prefer_name = "Iron Rune"
            tier_budget = "budget" if (g_iron_price is None or g_iron_price <= 20.0) else "mid"
            return [
                (
                    prefer_name,
                    tier_budget,
                    t("craft.rune.phys_title"),
                    t("craft.rune.phys_why"),
                    alt_note,
                ),
                (
                    "Perfect Iron Rune",
                    "endgame",
                    t("craft.rune.perf_phys_title"),
                    t("craft.rune.perf_phys_why"),
                    t("craft.rune.perf_phys_syn"),
                ),
            ]
        if cat == "caster_weapon":
            return [
                (
                    "Greater Iron Rune",
                    "budget",
                    t("craft.rune.caster_title"),
                    t("craft.rune.caster_why"),
                    t("craft.rune.caster_syn"),
                ),
            ]
        if cat in ("armour", "shield"):
            return [
                (
                    "Iron Rune",
                    "budget",
                    t("craft.rune.def_title"),
                    t("craft.rune.def_why"),
                    t("craft.rune.def_syn"),
                ),
            ]
        return []

    def _pick_abyss_bone(self, analysis: CraftItemAnalysis) -> tuple[str, str]:
        cat = analysis.item_category
        eff_lvl = _effective_item_level(analysis.item)
        if cat in ("martial_weapon", "caster_weapon", "quiver"):
            family = "Jawbone"
        elif cat in ("armour", "shield"):
            family = "Rib"
        elif cat == "jewellery":
            family = "Collarbone"
        elif cat == "jewel":
            return "Preserved Cranium", t("craft.bone.jewel")
        elif cat in ("waystone", "tablet"):
            return "Preserved Vertebrae", t("craft.bone.waystone")
        else:
            return "", ""

        if 0 < eff_lvl <= 64:
            return (
                f"Preserved {family}",
                t("craft.bone.low_lvl", lvl=eff_lvl, family=family),
            )
        return (
            f"Preserved {family}",
            t("craft.bone.high_lvl", family=family),
        )

    def _pick_perfect_essence(self, analysis: CraftItemAnalysis, effective_goal: str) -> list[tuple[str, str, str]]:
        """(essence_name, title, why) listesi."""
        cat = analysis.item_category
        low_mods = " ".join(m.clean_text.lower() for m in analysis.item.mods)
        out: list[tuple[str, str, str]] = []
        if cat == "martial_weapon":
            if "attack speed" not in low_mods:
                out.append((
                    "Perfect Essence of Haste",
                    t("craft.ess.haste_title"),
                    t("craft.ess.haste_why"),
                ))
            if effective_goal in ("fire", "ignite") and "fire damage" not in low_mods:
                out.append((
                    "Perfect Essence of Flames",
                    t("craft.ess.flames_title"),
                    t("craft.ess.flames_why"),
                ))
            elif effective_goal == "cold" and "cold damage" not in low_mods:
                out.append((
                    "Perfect Essence of Ice",
                    t("craft.ess.ice_title"),
                    t("craft.ess.ice_why"),
                ))
            elif effective_goal == "lightning" and "lightning damage" not in low_mods:
                out.append((
                    "Perfect Essence of Electricity",
                    t("craft.ess.elec_title"),
                    t("craft.ess.elec_why"),
                ))
            if effective_goal in ("phys_dps", "bleed", "crit") and "level of all" not in low_mods:
                out.append((
                    "Perfect Essence of Battle",
                    t("craft.ess.battle_title"),
                    t("craft.ess.battle_why"),
                ))
            if effective_goal in ("phys_dps", "bleed", "crit") and "adds " not in low_mods:
                out.append((
                    "Perfect Essence of Abrasion",
                    t("craft.ess.abra_title"),
                    t("craft.ess.abra_why"),
                ))
        elif cat == "caster_weapon":
            out.append((
                "Perfect Essence of Sorcery",
                t("craft.ess.sorc_title"),
                t("craft.ess.sorc_why"),
            ))
        elif cat in ("armour", "shield"):
            out.append((
                "Perfect Essence of Enhancement",
                t("craft.ess.enh_title"),
                t("craft.ess.enh_why"),
            ))
        elif cat == "jewellery":
            out.append((
                "Perfect Essence of the Mind",
                t("craft.ess.mind_title"),
                t("craft.ess.mind_why"),
            ))
        return out

    @staticmethod
    def _pool_key_for_item(item: ParsedItem, category: str) -> str:
        cls = (item.item_class or "").strip()
        pools = load_craft_pools().get("item_pools") or {}
        for pool_name, pool_data in pools.items():
            if cls and cls in (pool_data.get("classes") or []):
                return pool_name
        fallback = {
            "martial_weapon": "Weapons",
            "caster_weapon": "Weapons",
            "armour": "Body Armour",
            "shield": "Body Armour",
            "waystone": "Waystones",
            "tablet": "Tablets",
        }
        if category == "jewellery":
            bt = (item.base_type or "").lower()
            if "ring" in bt:
                return "Rings"
            if "amulet" in bt:
                return "Amulets"
            return "Belts"
        return fallback.get(category, "Weapons")

    @staticmethod
    def _estimate_hit_chance_pct(
        pool_key: str,
        *,
        goal: str,
        side: str = "any",
        min_mod_level: int = 0,
        item_level: int = 0,
    ) -> float | None:
        """Compute honest community-estimated desired-tag hit % from craft_pools.json.

        Never claims exact GGG odds; always accompanied by estimated=True / 'Est.'.
        """
        pools = load_craft_pools().get("item_pools") or {}
        pool_entry = pools.get(pool_key)
        if not isinstance(pool_entry, dict):
            return None
        mods = pool_entry.get("mods") or []
        if not mods:
            return None

        total_w = 0.0
        desired_w = 0.0
        eff_floor = min_mod_level if min_mod_level > 0 else 0
        eff_cap = item_level if item_level > 0 else 100

        mapped_goal = {
            "bleed": "phys_dps",
            "crit": "phys_dps",
            "fire": "ele_dps",
            "cold": "ele_dps",
            "lightning": "ele_dps",
            "ignite": "ele_dps",
            "chaos": "ele_dps",
            "poison": "ele_dps",
            "minion": "caster" if pool_key == "Weapons" else "life_res",
        }.get(goal, goal)

        for m in mods:
            m_side = str(m.get("side") or "")
            if side in ("prefix", "suffix") and m_side != side:
                continue
            tiers = [int(x) for x in (m.get("min_ilvl_tiers") or [1])]
            eligible_tiers = [lv for lv in tiers if lv >= eff_floor and lv <= eff_cap]
            if not eligible_tiers:
                continue
            # Higher tier floors shrink junk tiers slightly relative to total pool weight.
            tier_ratio = max(0.35, len(eligible_tiers) / max(1, len(tiers)))
            w = float(m.get("est_weight") or 0.0) * tier_ratio
            total_w += w
            desired_for = set(m.get("desired_for") or [])
            if goal in desired_for or mapped_goal in desired_for:
                desired_w += w

        if total_w <= 0:
            return None
        pct = (desired_w / total_w) * 100.0
        return round(max(1.0, min(95.0, pct)), 1)

    def grade_waystone_or_tablet(self, item: ParsedItem) -> WaystoneGradeResult | None:
        """Grade Waystones (T1-14 sustain vs T15-16 juice & 4-mod Nexus readiness) and Precursor Tablets."""
        cat = _classify_item_category(item)
        if cat not in ("waystone", "tablet"):
            return None

        affix_mods = [
            m
            for m in item.mods
            if m.origin in _AFFIX_ORIGINS and not m.clean_text.strip().lower().startswith("grants skill:")
        ]
        mod_count = len(affix_mods)
        low_text = " ".join((m.clean_text or m.raw_text).lower() for m in affix_mods)
        danger_count = sum(1 for pat in _DANGER_WAYSTONE_PATTERNS if pat in low_text)
        has_desec = bool(item.unrevealed_desecrated or any(m.origin == ModOrigin.DESECRATED for m in item.mods))

        if cat == "tablet":
            juice = 0
            if "quantity" in low_text:
                juice += 28
            if "rarity" in low_text:
                juice += 22
            if "pack size" in low_text:
                juice += 20
            if "rare monster" in low_text:
                juice += 18
            if "additional" in low_text:
                juice += 15
            if "waystone" in low_text:
                juice += 12
            juice = min(100, juice + min(20, mod_count * 8))

            if item.corrupted:
                action: Literal["Exalt", "Desecrate", "Vaal", "Run As-Is", "Bulk-Sell"] = "Run As-Is"
                reason = "Corrupted tablet — cannot modify further; run as-is."
            elif mod_count < 2 and item.rarity in ("Magic", "Rare"):
                action = "Exalt"
                reason = f"Tablet has only {mod_count} mod(s); add mods before running."
            elif juice >= 55:
                action = "Run As-Is"
                reason = f"Strong juice score ({juice}/100) — slot into high-tier tower setup."
            elif juice < 25:
                action = "Bulk-Sell"
                reason = f"Low juice score ({juice}/100) — sell in bulk rather than investing currency."
            else:
                action = "Run As-Is"
                reason = f"Solid utility tablet ({juice}/100) — ready to run."

            return WaystoneGradeResult(
                kind="tablet",
                tier=None,
                bucket="tablet",
                mod_count=mod_count,
                nexus_ready=False,
                juice_score=juice,
                danger_count=danger_count,
                action=action,
                reason=reason,
            )

        # Waystone grading (T1-14 sustain vs T15-16 juice & 4-mod Corrupted Nexus readiness)
        tier = item.waystone_tier
        if tier is None:
            m_tier = re.search(r"tier\s*(\d+)", f"{item.base_type} {item.raw_text}".lower())
            if m_tier:
                tier = int(m_tier.group(1))
        bucket: Literal["sustain_t1_14", "juice_t15_16", "tablet"] = (
            "juice_t15_16" if (tier is not None and tier >= 15) else "sustain_t1_14"
        )
        nexus_ready = mod_count >= 4

        juice = 0
        juice += min(30, int(item.waystone_rarity or 0) // 3)
        juice += min(25, int(item.waystone_pack_size or 0))
        juice += min(25, int(item.waystone_rare_monsters or 0) // 2)
        juice += min(20, int(item.waystone_drop_chance or 0) // 8)
        if juice == 0:
            if "rarity" in low_text:
                juice += 18
            if "pack size" in low_text:
                juice += 18
            if "rare monster" in low_text:
                juice += 18
            if "waystone" in low_text:
                juice += 12
        juice = min(100, juice + min(24, mod_count * 4))

        if item.corrupted:
            action = "Run As-Is" if danger_count < 3 else "Bulk-Sell"
            reason = (
                "Corrupted Waystone — cannot craft further. "
                + ("4+ mods: Nexus ready." if nexus_ready else f"Only {mod_count}/4 mods (NOT Nexus ready).")
            )
        elif bucket == "sustain_t1_14":
            if not nexus_ready:
                action = "Exalt"
                reason = (
                    f"Sustain T{tier or '?'} has {mod_count}/4 mods — NOT Corrupted Nexus ready; "
                    "Exalt/Regal up to 4 mods before entering a Nexus."
                )
            elif danger_count >= 2:
                action = "Bulk-Sell"
                reason = f"Sustain T{tier or '?'} has {danger_count} dangerous mods — bulk-sell or skip."
            else:
                action = "Run As-Is"
                reason = f"Sustain T{tier or '?'} ({mod_count} mods, Nexus ready, safe) — run as-is."
        else:
            if not nexus_ready:
                action = "Exalt"
                reason = (
                    f"Juice T{tier} has {mod_count}/4 mods — NOT Nexus ready; "
                    "Exalt to reach 4+ mods before juicing or running Nexus."
                )
            elif item.unrevealed_desecrated:
                action = "Desecrate"
                reason = f"Juice T{tier} has an unrevealed Desecrated mod — reveal at Well of Souls first."
            elif danger_count >= 3:
                action = "Bulk-Sell"
                reason = f"Juice T{tier} has {danger_count} rippy mods — high rip risk, bulk-sell."
            elif mod_count < 6 and not has_desec and juice >= 45:
                action = "Desecrate"
                reason = f"Juice T{tier} ({mod_count} mods, juice {juice}/100) — Desecrate for extra upside."
            elif mod_count >= 6 and juice >= 60 and danger_count <= 1:
                action = "Vaal"
                reason = f"High-juice safe T{tier} ({mod_count} mods, juice {juice}/100) — Vaal Orb candidate for T16!"
            else:
                action = "Run As-Is"
                reason = f"Juice T{tier} ({mod_count} mods, Nexus ready, juice {juice}/100) — run as-is."

        return WaystoneGradeResult(
            kind="waystone",
            tier=tier,
            bucket=bucket,
            mod_count=mod_count,
            nexus_ready=nexus_ready,
            juice_score=juice,
            danger_count=danger_count,
            action=action,
            reason=reason,
        )

    def compute_craft_ev_options(
        self,
        item: ParsedItem,
        economy_rates: CurrencyRates | None = None,
        *,
        quotes: list[EconomyQuote] | None = None,
        rates: CurrencyRates | None = None,
        league: str = "",
        goal: str = "auto",
    ) -> list[CraftEVOption]:
        """Compare Normal/Greater/Perfect Exalt + Omens using live prices and honest Est./? markers.

        Removed PoE 2 mechanics (such as Homogenising Exaltation) are intentionally excluded.
        """
        analysis = self.analyze_item(item)
        if analysis.is_locked or item.unidentified:
            return []

        eff_rates = rates or economy_rates
        _res_league, _res_rates, price_map = self._build_price_index(league, quotes, eff_rates)
        eff_lvl = _effective_item_level(item)
        pool_key = self._pool_key_for_item(item, analysis.item_category)

        if goal == "auto":
            eff_goal = {
                "physical": "phys_dps",
                "elemental": "ele_dps",
                "caster": "caster",
                "defence": "defence",
                "utility": "juice",
            }.get(analysis.damage_profile, "life_res" if analysis.item_category in ("armour", "shield", "jewellery") else "phys_dps")
        else:
            eff_goal = goal

        def _sum_cost(currencies: list[str]) -> float | None:
            total = 0.0
            for cname in currencies:
                if _norm_key(cname) == "well of souls":
                    continue
                p = self._lookup_price(cname, price_map)
                if p is None:
                    return None
                total += p
            return round(total, 2)

        def _opt(
            option_id: str,
            label: str,
            currencies: list[str],
            *,
            hit_pct: float | None,
            odds_marker: str = "Est.",
            risk: Literal["safe", "medium", "high"] = "safe",
            note: str = "",
        ) -> CraftEVOption:
            cost = _sum_cost(currencies)
            ev_hit = round(cost / (hit_pct / 100.0), 2) if (cost is not None and hit_pct and hit_pct > 0) else None
            return CraftEVOption(
                option_id=option_id,
                label=label,
                currencies=currencies,
                total_cost_ex=cost,
                est_hit_chance_pct=hit_pct,
                estimated=True,
                odds_marker=odds_marker,
                expected_cost_per_hit_ex=ev_hit,
                risk=risk,
                note=note,
            )

        opts: list[CraftEVOption] = []
        if item.rarity == "Rare" and analysis.open_affixes > 0:
            opts.append(_opt(
                "normal_exalt",
                "Normal Exalt (any tier)",
                ["Exalted Orb"],
                hit_pct=self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="any", min_mod_level=0, item_level=eff_lvl),
                note="Est. pool weight (no minimum modifier level floor).",
            ))
            opts.append(_opt(
                "greater_exalt",
                "Greater Exalt (iLv 35+ floor)",
                ["Greater Exalted Orb"],
                hit_pct=self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="any", min_mod_level=35, item_level=eff_lvl),
                note="Minimum modifier level 35; Est. hit %.",
            ))
            opts.append(_opt(
                "perfect_exalt",
                "Perfect Exalt (iLv 50+ floor)",
                ["Perfect Exalted Orb"],
                hit_pct=self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="any", min_mod_level=50, item_level=eff_lvl),
                note="Minimum modifier level 50; Est. hit %.",
            ))

            if analysis.prefix_count < 3:
                opts.append(_opt(
                    "sinistral_exalt",
                    "Omen of Sinistral Exaltation + Exalt (Prefix)",
                    ["Omen of Sinistral Exaltation", "Exalted Orb"],
                    hit_pct=self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="prefix", min_mod_level=0, item_level=eff_lvl),
                    note="Forces a Prefix slot; Est. hit %.",
                ))
            if analysis.suffix_count < 3:
                opts.append(_opt(
                    "dextral_exalt",
                    "Omen of Dextral Exaltation + Exalt (Suffix)",
                    ["Omen of Dextral Exaltation", "Exalted Orb"],
                    hit_pct=self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="suffix", min_mod_level=0, item_level=eff_lvl),
                    note="Forces a Suffix slot; Est. hit %.",
                ))
            if analysis.open_affixes >= 2:
                single_pct = self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="any", min_mod_level=0, item_level=eff_lvl)
                two_pct = round(min(99.0, (1.0 - (1.0 - single_pct / 100.0) ** 2) * 100.0), 1) if single_pct else None
                opts.append(_opt(
                    "greater_exaltation_omen",
                    "Omen of Greater Exaltation + Exalt (2 mods)",
                    ["Omen of Greater Exaltation", "Exalted Orb"],
                    hit_pct=two_pct,
                    note="Adds 2 modifiers on next Exalt; Est. ≥1 desired hit %.",
                ))
            if (item.item_class or "") in ("Rings", "Amulets"):
                base_pct = self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="any", min_mod_level=0, item_level=eff_lvl)
                boosted = round(min(95.0, base_pct * 1.35), 1) if base_pct else None
                opts.append(_opt(
                    "catalysing_exaltation",
                    "Omen of Catalysing Exaltation + Exalt",
                    ["Omen of Catalysing Exaltation", "Exalted Orb"],
                    hit_pct=boosted,
                    note="Consumes Catalyst quality on Ring/Amulet to bias matching tag; Est. only.",
                ))

        if item.rarity == "Rare":
            opts.append(_opt(
                "whittling_chaos",
                "Omen of Whittling + Chaos Orb",
                ["Omen of Whittling", "Chaos Orb"],
                hit_pct=self._estimate_hit_chance_pct(pool_key, goal=eff_goal, side="any", min_mod_level=0, item_level=eff_lvl),
                risk="medium",
                note="Removes lowest iLv mod before Chaos reroll; verify target mod first!",
            ))
            opts.append(_opt(
                "putrefaction_chaos",
                "Omen of Putrefaction + Chaos Orb (Desecrated)",
                ["Omen of Putrefaction", "Chaos Orb"],
                hit_pct=None,
                odds_marker="?",
                risk="high",
                note="DESTRUCTIVE RISK — Desecrated odds are unpublished by GGG (? / Est.).",
            ))

        if analysis.has_desecrated:
            opts.append(_opt(
                "omen_of_light",
                "Omen of Light + Annul (Remove Desecrated)",
                ["Omen of Light", "Orb of Annulment"],
                hit_pct=100.0,
                odds_marker="Est.",
                risk="safe",
                note="Targeted removal of Desecrated modifier only (preserves other mods).",
            ))
        if analysis.unrevealed_desecrated:
            opts.append(_opt(
                "abyssal_echoes",
                "Omen of Abyssal Echoes + Well of Souls",
                ["Omen of Abyssal Echoes", "Well of Souls"],
                hit_pct=None,
                odds_marker="?",
                risk="safe",
                note="Reroll Well choices once — Desecrated reveal odds are unpublished (? / Est.).",
            ))

        return opts

    def build_craft_plan(
        self,
        item: ParsedItem,
        league: str = "",
        budget_mode: str = "auto",
        goal: str = "auto",
        quotes: list[EconomyQuote] | None = None,
        rates: CurrencyRates | None = None,
        build_profile: Any | None = None,
        direction_mode: str = "item",
    ) -> CraftPlanResult:
        analysis = self.analyze_item(item)
        resolved_league, resolved_rates, price_map = self._build_price_index(league, quotes, rates)

        eff_budget = analysis.item_tier_hint if budget_mode == "auto" else budget_mode
        if budget_mode == "auto":
            eff_budget = {"leveling": "budget", "mid": "mid", "endgame": "endgame"}.get(analysis.item_tier_hint, "mid")

        req_dir = "build" if str(direction_mode or "item").strip().lower() == "build" else "item"
        is_shaman = bool(
            build_profile is not None
            and hasattr(build_profile, "is_shaman_bonded")
            and build_profile.is_shaman_bonded()
        )
        build_has_ctx = bool(
            build_profile is not None
            and (
                (hasattr(build_profile, "has_dna") and build_profile.has_dna())
                or str(getattr(build_profile, "preset_key", "custom")) != "custom"
                or (hasattr(build_profile, "res_deficits") and bool(build_profile.res_deficits()))
                or (hasattr(build_profile, "spirit_deficit") and int(build_profile.spirit_deficit() or 0) > 0)
            )
        )
        mismatch_hint = ""
        if req_dir == "build" and build_profile is not None and hasattr(build_profile, "detect_item_mismatch"):
            mismatch_hint = str(build_profile.detect_item_mismatch(item) or "")

        if goal != "auto":
            eff_goal = goal
            dir_label = t("dash.craft.dir.item") + f": {eff_goal}"
        elif req_dir == "build" and build_has_ctx and hasattr(build_profile, "resolved_craft_goal"):
            eff_goal = str(build_profile.resolved_craft_goal(analysis.item_category))
            dna_txt = build_profile.dna_summary() if hasattr(build_profile, "dna_summary") else ""
            dir_label = dna_txt or str(getattr(build_profile, "name", "") or getattr(build_profile, "preset_key", ""))
        else:
            eff_goal = {
                "physical": "phys_dps",
                "elemental": "ele_dps",
                "caster": "caster",
                "defence": "defence",
            }.get(analysis.damage_profile, "life_res" if analysis.item_category in ("armour", "shield", "jewellery") else "phys_dps")
            dir_label = t("dash.craft.dir.item") + f": {eff_goal}"

        effective_sockets = max(int(analysis.current_sockets or 0), int(analysis.max_sockets or 0))
        socketable_options = (
            rank_socketables_for_item(
                item,
                quotes=quotes,
                rates=resolved_rates,
                build_profile=build_profile,
                direction_mode=req_dir,
                item_goal=eff_goal,
                effective_sockets=max(1, effective_sockets) if effective_sockets > 0 else 1,
                budget_mode=eff_budget,
            )
            if effective_sockets > 0
            else []
        )

        warnings: list[str] = []
        recs: list[CraftRecommendation] = []
        step = 1

        # 1. Kilitli eşyalar (Corrupted / Mirrored / Sanctified / Currency / Gem)
        if analysis.is_locked:
            warnings.append(analysis.lock_reason)
            return CraftPlanResult(
                analysis=analysis,
                budget_mode=budget_mode,  # type: ignore[arg-type]
                goal=eff_goal,  # type: ignore[arg-type]
                league=resolved_league,
                rates=resolved_rates,
                verdict_headline=t("craft.verdict.locked"),
                safe_total_ex=0.0,
                warnings=warnings,
                recommendations=[],
                waystone_grade=self.grade_waystone_or_tablet(item),
                direction_mode=req_dir,
                active_direction_label=dir_label,
                build_mismatch_hint=mismatch_hint,
                effective_sockets=effective_sockets,
                socketable_options=socketable_options,
                is_shaman_bonded=is_shaman,
            )

        # 2. Tanımsız (Unidentified) eşyalar
        if item.unidentified:
            warnings.append(analysis.lock_reason)
            recs.append(
                self._make_rec(
                    step_order=1,
                    phase="immediate",
                    phase_label=t("craft.phase.first"),
                    currency_name="Scroll of Wisdom",
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.base"),
                    action_title=t("craft.unid.title"),
                    why=t("craft.unid.why"),
                )
            )
            return CraftPlanResult(
                analysis=analysis,
                budget_mode=budget_mode,  # type: ignore[arg-type]
                goal=eff_goal,  # type: ignore[arg-type]
                league=resolved_league,
                rates=resolved_rates,
                verdict_headline=t("craft.verdict.unid"),
                safe_total_ex=recs[0].total_cost_ex or 0.0,
                warnings=warnings,
                recommendations=recs,
                direction_mode=req_dir,
                active_direction_label=dir_label,
                build_mismatch_hint=mismatch_hint,
                effective_sockets=effective_sockets,
                socketable_options=socketable_options,
                is_shaman_bonded=is_shaman,
            )

        # Bütçe/seviye uyarısı
        eff_lvl = _effective_item_level(item)
        if analysis.item_tier_hint == "leveling":
            lvl_txt = f"Lv {item.req_level or eff_lvl} / iLv {eff_lvl}"
            warnings.append(t("craft.warn.leveling", lvl_txt=lvl_txt))

        if 0 < eff_lvl <= 35 and item.rarity in ("Magic", "Rare"):
            warnings.append(
                "Forgemark warning (iLv ≤ 35): Upgrading Forgemarks only work up to item level 35 "
                "(Acts 1–2 leveling tool); Basic/Greater/Perfect Forgemarks REPLACE the modifier instead of upgrading it."
            )

        waystone_grade = self.grade_waystone_or_tablet(item)
        if waystone_grade is not None:
            if waystone_grade.kind == "waystone" and not waystone_grade.nexus_ready:
                warnings.append(
                    f"Corrupted Nexus check: {waystone_grade.mod_count}/4 modifiers — NOT ready for a Corrupted Nexus (requires 4+)."
                )
            elif waystone_grade.action == "Bulk-Sell":
                warnings.append(f"Waystone/Tablet grade: Bulk-Sell — {waystone_grade.reason}")

        # --- ADIM A: Açılmamış Desecrated Mod varsa EN ÖNCE Well of Souls ---
        if analysis.unrevealed_desecrated:
            hint_key = {
                "bleed": "phys_dps",
                "crit": "phys_dps",
                "fire": "ele_dps",
                "cold": "ele_dps",
                "lightning": "ele_dps",
                "ignite": "ele_dps",
                "chaos": "ele_dps",
                "poison": "ele_dps",
                "minion": "caster" if analysis.item_category in ("martial_weapon", "caster_weapon") else "life_res",
            }.get(eff_goal, eff_goal)
            goal_mods_hint = {
                "phys_dps": t("craft.goal.phys_dps"),
                "ele_dps": t("craft.goal.ele_dps"),
                "caster": t("craft.goal.caster"),
                "defence": t("craft.goal.defence"),
                "life_res": t("craft.goal.life_res"),
            }.get(hint_key, t("craft.goal.default"))
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="immediate",
                    phase_label=t("craft.phase.priority1"),
                    currency_name="Well of Souls",
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.abyss"),
                    action_title=t("craft.well.title"),
                    why=t("craft.well.why", goal_hint=goal_mods_hint),
                    synergy_with=t("craft.well.syn"),
                )
            )
            step += 1

            echo_price = self._lookup_price("Omen of Abyssal Echoes", price_map)
            echo_warn = t("craft.echo.warn_default")
            if echo_price and echo_price >= 50:
                echo_warn = t("craft.echo.warn_price", price=echo_price)
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="abyss",
                    phase_label=t("craft.phase.abyss_opt"),
                    currency_name="Omen of Abyssal Echoes",
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="endgame",
                    category_tag=t("craft.tag.abyss_omen"),
                    action_title=t("craft.echo.title"),
                    why=t("craft.echo.why"),
                    warning=echo_warn,
                )
            )
            step += 1

        # --- ADIM B: Kesin ve Güvenli Temel Güçlendirme (Quality + Soket + Rune) ---
        if analysis.can_quality_socket and analysis.missing_quality > 0:
            q_curr, q_why = self._pick_quality_currency(analysis, eff_goal)
            qty = analysis.missing_quality if (item.item_class or "") in ("Rings", "Amulets") else math.ceil(analysis.missing_quality / 4.0)
            if item.weapon and analysis.item_category == "martial_weapon":
                q_why = q_why + t(
                    "craft.qual.wpn_dps",
                    pdps=item.weapon.phys_dps,
                    pdps20=item.weapon.pdps_q20,
                    dps20=item.weapon.total_dps_q20,
                )
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="immediate",
                    phase_label=t("craft.phase.guaranteed"),
                    currency_name=q_curr,
                    price_map=price_map,
                    quantity=qty,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.quality"),
                    action_title=t("craft.qual.title", cur=analysis.current_quality, maxq=analysis.max_quality, qty=qty, curr=q_curr),
                    why=q_why,
                )
            )
            step += 1

        if analysis.can_quality_socket and analysis.missing_sockets > 0:
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="immediate",
                    phase_label=t("craft.phase.guaranteed"),
                    currency_name="Artificer's Orb",
                    price_map=price_map,
                    quantity=analysis.missing_sockets,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.socket"),
                    action_title=t("craft.sock.title", missing=analysis.missing_sockets, cur=analysis.current_sockets, maxs=analysis.max_sockets),
                    why=t("craft.sock.why", maxs=analysis.max_sockets),
                )
            )
            step += 1

        empty_or_missing_sockets = max(0, effective_sockets - analysis.filled_rune_mods)
        if analysis.can_quality_socket and effective_sockets > 0:
            sockets_already_full = (analysis.missing_sockets == 0 and empty_or_missing_sockets == 0)
            rune_qty = max(1, effective_sockets if sockets_already_full else empty_or_missing_sockets)
            base_socket_names: set[str] = set()
            for r_name, r_tier, r_title, r_why, r_syn in self._pick_runes_for_item(analysis, eff_goal, price_map):
                base_socket_names.add(r_name.lower())
                warn_parts: list[str] = []
                if r_tier == "endgame":
                    warn_parts.append(t("craft.rune.endgame_warn"))
                if sockets_already_full:
                    warn_parts.append(t("craft.sock_alt.overwrite_warn"))
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="immediate",
                        phase_label=t("craft.phase.endgame_sock") if r_tier == "endgame" else t("craft.phase.guaranteed"),
                        currency_name=r_name,
                        price_map=price_map,
                        quantity=rune_qty,
                        risk="safe",
                        budget_tier="mid" if (sockets_already_full and r_tier == "budget") else r_tier,
                        category_tag=t("craft.tag.rune_core"),
                        action_title=f"{rune_qty}x {r_name} — {r_title}",
                        why=r_why,
                        warning=" · ".join(warn_parts),
                        synergy_with=r_syn,
                    )
                )
                step += 1

            # Append top 2 Soul Core / Idol / Abyssal Eye / meta alternatives without double-counting safe_total_ex
            alt_added = 0
            for opt in socketable_options:
                if alt_added >= 2:
                    break
                if opt.item.name.lower() in base_socket_names:
                    continue
                if opt.item.family == "Rune" and opt.item.tier in ("lesser", "normal"):
                    continue
                if opt.item.family == "Rune" and not opt.is_meta and not opt.fixes_build_gap:
                    continue
                alt_tier = "endgame" if (opt.total_price_ex is not None and opt.total_price_ex >= 60.0) or opt.item.tier in ("endgame", "ancient", "perfect") else "mid"
                alt_qty = max(1, min(opt.max_copies, effective_sockets))
                why_bits = [opt.delta_summary]
                if opt.fixes_build_gap:
                    why_bits.append(opt.fixes_build_gap)
                elif opt.effect.mods:
                    why_bits.append(opt.effect.mods[0])
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="socket_alt",
                        phase_label=t("craft.sock_alt.phase", family=opt.item.family),
                        currency_name=opt.item.name,
                        price_map=price_map,
                        quantity=alt_qty,
                        risk="safe",
                        budget_tier=alt_tier,
                        category_tag=opt.item.family,
                        action_title=t("craft.sock_alt.title", qty=alt_qty, name=opt.item.name, delta=opt.delta_summary),
                        why=" · ".join(b for b in why_bits if b),
                        warning=" · ".join(opt.warnings),
                        synergy_with=t("craft.sock_alt.syn"),
                    )
                )
                step += 1
                alt_added += 1

        # --- ADIM C: Unique Eşyalar ---
        if item.rarity == "Unique":
            if eff_budget == "endgame":
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="reroll",
                        phase_label=t("craft.phase.reroll_roll"),
                        currency_name="Divine Orb",
                        price_map=price_map,
                        quantity=1,
                        risk="medium",
                        budget_tier="endgame",
                        category_tag=t("craft.tag.currency"),
                        action_title=t("craft.divine.title"),
                        why=t("craft.divine.why"),
                        warning=t("craft.divine.warn"),
                    )
                )
                step += 1
            if analysis.can_quality_socket:
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="finish",
                        phase_label=t("craft.phase.final_risky"),
                        currency_name="Vaal Orb",
                        price_map=price_map,
                        quantity=1,
                        risk="high",
                        budget_tier="budget",
                        category_tag=t("craft.tag.corrupt"),
                        action_title=t("craft.vaal.title_unique"),
                        why=t("craft.vaal.why_unique"),
                        warning="⚠ DESTRUCTIVE: " + t("craft.vaal.warn_unique"),
                    )
                )
                step += 1

            safe_total = sum(
                r.total_cost_ex or 0.0
                for r in recs
                if r.risk == "safe" and r.budget_tier != "endgame"
            )
            return CraftPlanResult(
                analysis=analysis,
                budget_mode=budget_mode,  # type: ignore[arg-type]
                goal=eff_goal,  # type: ignore[arg-type]
                league=resolved_league,
                rates=resolved_rates,
                verdict_headline=t("craft.verdict.unique"),
                safe_total_ex=round(safe_total, 2),
                warnings=warnings,
                recommendations=recs,
                ev_options=self.compute_craft_ev_options(item, resolved_rates, quotes=quotes, league=resolved_league, goal=eff_goal),
                waystone_grade=waystone_grade,
            )

        # --- ADIM D: Normal (Beyaz) Eşyalar ---
        if item.rarity == "Normal":
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="expand",
                    phase_label=t("craft.phase.to_rare"),
                    currency_name="Orb of Alchemy",
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.currency"),
                    action_title=t("craft.alch.title"),
                    why=t("craft.alch.why"),
                )
            )
            step += 1
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="expand",
                    phase_label=t("craft.phase.alt_start"),
                    currency_name="Orb of Transmutation",
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.currency"),
                    action_title=t("craft.trans.title"),
                    why=t("craft.trans.why"),
                    synergy_with=t("craft.trans.syn"),
                )
            )
            step += 1

        # --- ADIM E: Magic (Mavi) Eşyalar ---
        if item.rarity == "Magic":
            if analysis.open_affixes > 0:
                aug_curr = "Greater Orb of Augmentation" if eff_lvl >= 44 and eff_budget != "budget" else "Orb of Augmentation"
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="expand",
                        phase_label=t("craft.phase.add_magic2"),
                        currency_name=aug_curr,
                        price_map=price_map,
                        quantity=1,
                        risk="safe",
                        budget_tier="budget",
                        category_tag=t("craft.tag.currency"),
                        action_title=t("craft.aug.title", curr=aug_curr),
                        why=t("craft.aug.why") + (t("craft.aug.why_greater") if "Greater" in aug_curr else ""),
                    )
                )
                step += 1

            regal_curr = "Greater Regal Orb" if eff_lvl >= 35 and eff_budget != "budget" else "Regal Orb"
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="expand",
                    phase_label=t("craft.phase.up_rare"),
                    currency_name=regal_curr,
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.currency"),
                    action_title=t("craft.regal.title", curr=regal_curr),
                    why=t("craft.regal.why"),
                    synergy_with=t("craft.regal.syn"),
                )
            )
            step += 1

            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="reroll",
                    phase_label=t("craft.phase.reroll_bad"),
                    currency_name="Orb of Alchemy",
                    price_map=price_map,
                    quantity=1,
                    risk="high",
                    budget_tier="budget",
                    category_tag=t("craft.tag.currency"),
                    action_title=t("craft.alch_magic.title"),
                    why=t("craft.alch_magic.why"),
                    warning=t("craft.alch_magic.warn"),
                )
            )
            step += 1

        # --- ADIM F: Rare (Sarı) Eşyalar — Boş Slota Exalted + Synergy Omenleri ---
        if item.rarity == "Rare" and analysis.open_affixes > 0:
            open_cnt = analysis.open_affixes
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="expand",
                    phase_label=t("craft.phase.fill_slots"),
                    currency_name="Exalted Orb",
                    price_map=price_map,
                    quantity=open_cnt,
                    risk="safe",
                    budget_tier="budget",
                    category_tag=t("craft.tag.currency"),
                    action_title=t("craft.exalt.title", open=open_cnt),
                    why=(
                        t("craft.exalt.why", occ=analysis.occupied_affixes, maxa=analysis.max_affixes, open=open_cnt)
                        + (t("craft.exalt.why_well") if analysis.unrevealed_desecrated else "")
                    ),
                    synergy_with=t("craft.exalt.syn", pre=analysis.prefix_count, suf=analysis.suffix_count)
                    + (t("craft.exalt.syn_unk", unk=analysis.unknown_side_count) if analysis.unknown_side_count else ""),
                )
            )
            step += 1

            g_qty = min(open_cnt, 2)
            g_note = t("craft.g_exalt.why")
            if 0 < eff_lvl < 35:
                g_note += t("craft.g_exalt.why_low", lvl=eff_lvl)
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="expand",
                    phase_label=t("craft.phase.mid_exalt"),
                    currency_name="Greater Exalted Orb",
                    price_map=price_map,
                    quantity=g_qty,
                    risk="safe",
                    budget_tier="mid",
                    category_tag=t("craft.tag.tiered_orb"),
                    action_title=t("craft.g_exalt.title", qty=g_qty),
                    why=g_note,
                    synergy_with=t("craft.g_exalt.syn"),
                )
            )
            step += 1

            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="expand",
                    phase_label=t("craft.phase.endgame_exalt"),
                    currency_name="Perfect Exalted Orb",
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="endgame",
                    category_tag=t("craft.tag.tiered_orb"),
                    action_title=t("craft.p_exalt.title"),
                    why=t("craft.p_exalt.why"),
                    warning=t("craft.p_exalt.warn"),
                )
            )
            step += 1

            if open_cnt >= 2:
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="expand",
                        phase_label=t("craft.phase.omen_synergy"),
                        currency_name="Omen of Greater Exaltation",
                        price_map=price_map,
                        quantity=1,
                        risk="safe",
                        budget_tier="mid",
                        category_tag=t("craft.tag.ritual_omen"),
                        action_title=t("craft.omen_g.title"),
                        why=t("craft.omen_g.why"),
                    )
                )
                step += 1

            if analysis.prefix_count < 3 and eff_goal in ("phys_dps", "ele_dps", "caster"):
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="expand",
                        phase_label=t("craft.phase.omen_target"),
                        currency_name="Omen of Sinistral Exaltation",
                        price_map=price_map,
                        quantity=1,
                        risk="safe",
                        budget_tier="mid",
                        category_tag=t("craft.tag.ritual_omen"),
                        action_title=t("craft.omen_sin.title"),
                        why=t("craft.omen_sin.why"),
                    )
                )
                step += 1
            elif analysis.suffix_count < 3:
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="expand",
                        phase_label=t("craft.phase.omen_target"),
                        currency_name="Omen of Dextral Exaltation",
                        price_map=price_map,
                        quantity=1,
                        risk="safe",
                        budget_tier="mid",
                        category_tag=t("craft.tag.ritual_omen"),
                        action_title=t("craft.omen_dex.title"),
                        why=t("craft.omen_dex.why"),
                    )
                )
                step += 1

            if (item.item_class or "") in ("Rings", "Amulets"):
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="expand",
                        phase_label=t("craft.phase.cat_omen"),
                        currency_name="Omen of Catalysing Exaltation",
                        price_map=price_map,
                        quantity=1,
                        risk="safe",
                        budget_tier="mid",
                        category_tag=t("craft.tag.ritual_omen"),
                        action_title=t("craft.omen_cat.title"),
                        why=t("craft.omen_cat.why"),
                    )
                )
                step += 1

        # --- ADIM G: Rare Eşyalarda Abyss / Desecration (Kemikler & Abyss Omenleri) ---
        if item.rarity == "Rare" and not analysis.has_desecrated:
            bone_name, bone_why = self._pick_abyss_bone(analysis)
            if bone_name:
                bone_why_full = bone_why
                if analysis.open_affixes == 0:
                    bone_why_full += t("craft.bone.full_warn")
                if analysis.item_category in ("martial_weapon", "caster_weapon", "jewellery") and 0 < eff_lvl < 65:
                    bone_why_full += " " + t("craft.omen.ilvl_gate_note", lvl=eff_lvl)
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="abyss",
                        phase_label=t("craft.phase.abyss_craft"),
                        currency_name=bone_name,
                        price_map=price_map,
                        quantity=1,
                        risk="safe" if analysis.open_affixes > 0 else "medium",
                        budget_tier="budget",
                        category_tag=t("craft.tag.abyss_bone"),
                        action_title=t("craft.bone.title", bone=bone_name),
                        why=bone_why_full,
                        warning=t("craft.bone.warn") if analysis.open_affixes == 0 else "",
                        synergy_with=t("craft.bone.syn"),
                    )
                )
                step += 1

                if analysis.item_category in ("martial_weapon", "caster_weapon", "jewellery"):
                    faction_omen = ""
                    faction_title = ""
                    faction_why = ""
                    if eff_goal in ("cold", "caster"):
                        faction_omen = "Omen of the Blackblooded"
                        faction_title = t("craft.omen.blackblooded_title")
                        faction_why = t("craft.omen.blackblooded_why")
                    elif eff_goal in ("lightning", "bleed", "chaos", "poison"):
                        faction_omen = "Omen of the Sovereign"
                        faction_title = t("craft.omen.sovereign_title")
                        faction_why = t("craft.omen.sovereign_why")
                    elif eff_goal in ("phys_dps", "ele_dps", "fire", "ignite", "crit", "minion"):
                        faction_omen = "Omen of the Liege"
                        faction_title = t("craft.liege.title")
                        faction_why = t("craft.liege.why")

                    if faction_omen and (eff_lvl == 0 or eff_lvl >= 65):
                        recs.append(
                            self._make_rec(
                                step_order=step,
                                phase="abyss",
                                phase_label=t("craft.phase.abyss_faction"),
                                currency_name=faction_omen,
                                price_map=price_map,
                                quantity=1,
                                risk="safe",
                                budget_tier="budget",
                                category_tag=t("craft.tag.abyss_omen"),
                                action_title=faction_title,
                                why=faction_why,
                                warning=t("craft.omen.timing_warn"),
                            )
                        )
                        step += 1

                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="abyss",
                        phase_label=t("craft.phase.abyss_dir"),
                        currency_name="Omen of Sinistral Necromancy",
                        price_map=price_map,
                        quantity=1,
                        risk="safe",
                        budget_tier="endgame",
                        category_tag=t("craft.tag.abyss_omen"),
                        action_title=t("craft.necro.title"),
                        why=t("craft.necro.why"),
                        warning=t("craft.necro.warn"),
                    )
                )
                step += 1

        elif item.rarity == "Rare" and analysis.has_desecrated:
            light_why = t("craft.light.why_unrev") if analysis.unrevealed_desecrated else t("craft.light.why_rev")
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="abyss",
                    phase_label=t("craft.phase.desec_rescue"),
                    currency_name="Omen of Light",
                    price_map=price_map,
                    quantity=1,
                    risk="safe",
                    budget_tier="endgame",
                    category_tag=t("craft.tag.abyss_omen"),
                    action_title=t("craft.light.title"),
                    why=light_why,
                    warning=t("craft.light.warn"),
                )
            )
            step += 1

        # --- ADIM H: Hedefli Perfect Essence Seçenekleri (Rare, henüz Crafted yoksa) ---
        if item.rarity == "Rare" and not analysis.has_crafted:
            ess_list = self._pick_perfect_essence(analysis, eff_goal)
            for e_name, e_title, e_why in ess_list[:2]:
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="target",
                        phase_label=t("craft.phase.target_ess"),
                        currency_name=e_name,
                        price_map=price_map,
                        quantity=1,
                        risk="high",
                        budget_tier="endgame" if "Battle" in e_name else "mid",
                        category_tag=t("craft.tag.perf_ess"),
                        action_title=f"{e_name} — {e_title}",
                        why=e_why,
                        warning=t("craft.ess.warn"),
                        synergy_with=t("craft.ess.syn"),
                    )
                )
                step += 1

        # --- ADIM I: Yeniden Zarlama / Kurtarma (Chaos / Whittling / Fracturing / Divine) ---
        if item.rarity == "Rare":
            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="reroll",
                    phase_label=t("craft.phase.risky_swap"),
                    currency_name="Chaos Orb",
                    price_map=price_map,
                    quantity=1,
                    risk="high",
                    budget_tier="mid",
                    category_tag=t("craft.tag.currency"),
                    action_title=t("craft.chaos.title"),
                    why=t("craft.chaos.why"),
                    warning="⚠ DESTRUCTIVE: " + t("craft.chaos.warn"),
                    synergy_with=t("craft.chaos.syn"),
                )
            )
            step += 1

            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="reroll",
                    phase_label=t("craft.phase.target_annul"),
                    currency_name="Orb of Annulment",
                    price_map=price_map,
                    quantity=1,
                    risk="high",
                    budget_tier="mid",
                    category_tag=t("craft.tag.currency"),
                    action_title="Orb of Annulment (raw — high risk)",
                    why="Opens a modifier slot by removing 1 modifier.",
                    warning="⚠ DESTRUCTIVE: Removes a random modifier — may delete a T1/key mod! Pair with an Annulment Omen (e.g. Omen of Light for Desecrated) when possible.",
                )
            )
            step += 1

            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="reroll",
                    phase_label=t("craft.phase.target_annul"),
                    currency_name="Omen of Whittling",
                    price_map=price_map,
                    quantity=1,
                    risk="medium",
                    budget_tier="endgame",
                    category_tag=t("craft.tag.ritual_omen"),
                    action_title=t("craft.whit.title"),
                    why=t("craft.whit.why"),
                    warning=t("craft.whit.warn"),
                )
            )
            step += 1

            fracturable_cnt = sum(1 for m in item.mods if m.origin in (ModOrigin.EXPLICIT, ModOrigin.CRAFTED))
            if not analysis.has_fractured and fracturable_cnt >= 4:
                recs.append(
                    self._make_rec(
                        step_order=step,
                        phase="reroll",
                        phase_label=t("craft.phase.fracture"),
                        currency_name="Fracturing Orb",
                        price_map=price_map,
                        quantity=1,
                        risk="high",
                        budget_tier="endgame",
                        category_tag=t("craft.tag.currency"),
                        action_title=t("craft.frac.title"),
                        why=t("craft.frac.why"),
                        warning=t("craft.frac.warn"),
                    )
                )
                step += 1

        # --- ADIM J: Son Aşama (Quality Overcap / Sanctification / Vaal Orb) ---
        if analysis.can_quality_socket and item.rarity == "Rare":
            if eff_budget == "endgame":
                infuser = {
                    "martial_weapon": "Vaal Blacksmith's Infuser",
                    "caster_weapon": "Vaal Arcanist's Infuser",
                    "armour": "Vaal Armourer's Infuser",
                    "shield": "Vaal Armourer's Infuser",
                    "jewellery": "Vaal Catalysing Infuser",
                }.get(analysis.item_category, "")
                if infuser:
                    recs.append(
                        self._make_rec(
                            step_order=step,
                            phase="finish",
                            phase_label=t("craft.phase.overcap"),
                            currency_name=infuser,
                            price_map=price_map,
                            quantity=1,
                            risk="high",
                            budget_tier="endgame",
                            category_tag=t("craft.tag.vaal_qual"),
                            action_title=t("craft.inf.title", infuser=infuser),
                            why=t("craft.inf.why"),
                            warning=t("craft.inf.warn"),
                        )
                    )
                    step += 1

            recs.append(
                self._make_rec(
                    step_order=step,
                    phase="finish",
                    phase_label=t("craft.phase.final_risky"),
                    currency_name="Vaal Orb",
                    price_map=price_map,
                    quantity=1,
                    risk="high",
                    budget_tier="budget",
                    category_tag=t("craft.tag.corrupt"),
                    action_title=t("craft.vaal.title_rare"),
                    why=t("craft.vaal.why_rare"),
                    warning="⚠ DESTRUCTIVE: " + t("craft.vaal.warn_rare"),
                )
            )
            step += 1

        # Güvenli temel maliyet (mutually-exclusive üst tier veya alternatif soket satırlarını çift saymadan)
        if eff_budget == "endgame":
            safe_total = sum(
                r.total_cost_ex or 0.0
                for r in recs
                if r.risk == "safe"
                and r.phase != "socket_alt"
                and (r.budget_tier != "endgame" or r.currency_name in ("Perfect Exalted Orb", "Perfect Iron Rune"))
            )
        else:
            safe_total = sum(
                r.total_cost_ex or 0.0
                for r in recs
                if r.risk == "safe" and r.phase != "socket_alt" and r.budget_tier == "budget"
            )

        # Özet karar cümlesi
        if analysis.unrevealed_desecrated:
            verdict = (
                t("craft.verdict.desec_open", open=analysis.open_affixes)
                if analysis.open_affixes > 0
                else t("craft.verdict.desec_full")
            )
        elif item.rarity == "Rare" and analysis.open_affixes > 0:
            verdict = t("craft.verdict.rare_open", open=analysis.open_affixes) + (
                t("craft.verdict.rare_open_bone") if not analysis.has_desecrated else ""
            )
        elif item.rarity == "Rare":
            verdict = t("craft.verdict.rare_full")
        elif item.rarity == "Magic":
            verdict = t("craft.verdict.magic")
        elif item.rarity == "Normal":
            verdict = t("craft.verdict.normal")
        else:
            verdict = t("craft.verdict.default")

        ev_options = self.compute_craft_ev_options(
            item,
            resolved_rates,
            quotes=quotes,
            league=resolved_league,
            goal=eff_goal,
        )

        return CraftPlanResult(
            analysis=analysis,
            budget_mode=budget_mode,  # type: ignore[arg-type]
            goal=eff_goal,  # type: ignore[arg-type]
            league=resolved_league,
            rates=resolved_rates,
            verdict_headline=verdict,
            safe_total_ex=round(safe_total, 2),
            warnings=warnings,
            recommendations=recs,
            ev_options=ev_options,
            waystone_grade=waystone_grade,
            direction_mode=req_dir,
            active_direction_label=dir_label,
            build_mismatch_hint=mismatch_hint,
            effective_sockets=effective_sockets,
            socketable_options=socketable_options,
            is_shaman_bonded=is_shaman,
        )
