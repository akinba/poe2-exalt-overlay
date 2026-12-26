"""Pure PoE 2 1.0 Build Profile, Cap Check, Presets & PoB2/.build importer.

Zero Qt imports so core modules and tests can reuse it without a GUI event loop.
PoE 2 1.0 notes:
- Endgame maps apply -60% Elemental Resistance penalty (Fire, Cold, Lightning).
- Chaos Resistance has NO campaign/map penalty in PoE 2.
- PoE 2 supports 3 weapon sets (1 | 2 | 3).
"""

from __future__ import annotations

import base64
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import get_config_dir
from .models import ParsedItem

_DEFAULT_PROFILE_FILENAME = "build_profile.json"
_MAX_POB_XML_BYTES = 5 * 1024 * 1024  # 5 MB decompression guard

_NON_GEAR_CLASSES: frozenset[str] = frozenset({
    "Stackable Currency",
    "Currency",
    "Skill Gems",
    "Support Gems",
    "Spirit Gems",
    "Waystones",
    "Precursor Tablets",
    "Tablets",
    "Divination Cards",
    "Map Fragments",
    "Omen",
    "Omens",
    "Essences",
    "Runes",
    "Soul Cores",
    "Breachstones",
    "Expedition Logbooks",
    "Quest Items",
    "Relics",
    "Trial Coins",
})

_POE1_ONLY_CLASSES: frozenset[str] = frozenset({
    "marauder",
    "duelist",
    "shadow",
    "templar",
    "scion",
    "juggernaut",
    "berserker",
    "chieftain",
    "slayer",
    "gladiator",
    "champion",
    "assassin",
    "saboteur",
    "trickster",
    "inquisitor",
    "hierophant",
    "guardian",
    "ascendant",
})

_SLOT_SET_1: frozenset[str] = frozenset({"Silah (Ana El)", "İkinci El"})
_SLOT_SET_2: frozenset[str] = frozenset({"Silah II (Ana El)", "İkinci El II"})
_SLOT_SET_3: frozenset[str] = frozenset({"Silah III (Ana El)", "İkinci El III"})

# Mod regexes matching PoE 2 English clean_text from item_parser
_RES_SINGLE_RE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)%\s+to\s+(Fire|Cold|Lightning|Chaos)\s+Resistance",
    re.IGNORECASE,
)
_RES_DUAL_RE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)%\s+to\s+(Fire|Cold|Lightning|Chaos)\s+and\s+(Fire|Cold|Lightning|Chaos)\s+Resistances?",
    re.IGNORECASE,
)
_RES_ALL_ELE_RE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)%\s+to\s+all\s+Elemental\s+Resistances",
    re.IGNORECASE,
)
_ATTR_SINGLE_RE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)\s+to\s+(Strength|Dexterity|Intelligence|all Attributes)",
    re.IGNORECASE,
)
_ATTR_DUAL_RE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)\s+to\s+(Strength|Dexterity|Intelligence)\s+and\s+(Strength|Dexterity|Intelligence)",
    re.IGNORECASE,
)
_SPIRIT_MOD_RE = re.compile(
    r"([+-]?\d+(?:\.\d+)?)\s+to\s+Spirit\b",
    re.IGNORECASE,
)


DAMAGE_TYPE_KEYS: tuple[str, ...] = ("phys", "fire", "cold", "lightning", "chaos")
PLAYSTYLE_TAG_KEYS: tuple[str, ...] = (
    "hit",
    "crit",
    "bleed",
    "ignite",
    "poison",
    "freeze",
    "shock",
    "spell",
    "minion",
    "totem",
    "shaman_bonded",
)
DEFENCE_LAYER_KEYS: tuple[str, ...] = ("life", "armour", "evasion", "es")

_VALID_DAMAGE_TYPES = frozenset(DAMAGE_TYPE_KEYS)
_VALID_PLAYSTYLE_TAGS = frozenset(PLAYSTYLE_TAG_KEYS)
_VALID_DEFENCE_LAYERS = frozenset(DEFENCE_LAYER_KEYS)


def _clean_tag_list(raw: Any, allowed: frozenset[str]) -> list[str]:
    if not isinstance(raw, (list, tuple, set)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for val in raw:
        key = str(val or "").strip().lower()
        if key in allowed and key not in seen:
            seen.add(key)
            out.append(key)
    return out


@dataclass(frozen=True)
class BuildPreset:
    key: str
    danger_chips: list[str] = field(default_factory=list)
    regex_chips: list[str] = field(default_factory=list)
    stat_weights: dict[str, float] = field(default_factory=dict)
    hero_hints: list[str] = field(default_factory=list)
    damage_types: tuple[str, ...] = ()
    playstyle_tags: tuple[str, ...] = ()
    defence_layers: tuple[str, ...] = ()


BUILD_PRESETS: dict[str, BuildPreset] = {
    "deadeye_lightning": BuildPreset(
        key="deadeye_lightning",
        danger_chips=["no_ele_pen", "no_max_res", "no_crit"],
        regex_chips=["no_ele_pen", "no_max_res", "ms_25", "dual_res", "breach", "t15_16"],
        stat_weights={
            "dps": 1.0,
            "edps": 1.1,
            "move_speed": 2.8,
            "ele_res": 1.1,
            "life": 0.8,
            "evasion": 0.25,
            "skill_levels": 50.0,
        },
        hero_hints=["+Projectiles / Bow DPS", "30%+ Movement Speed", "Cap Ele Res after -60%"],
        damage_types=("lightning",),
        playstyle_tags=("hit", "crit", "shock"),
        defence_layers=("life", "evasion"),
    ),
    "titan_slam": BuildPreset(
        key="titan_slam",
        danger_chips=["no_less_recovery", "no_max_res", "no_ground_dmg"],
        regex_chips=["no_less_recovery", "no_max_res", "life_70", "dual_res", "overseer", "t15_16"],
        stat_weights={
            "pdps": 1.2,
            "dps": 0.9,
            "life": 1.2,
            "armour": 0.25,
            "ele_res": 1.1,
            "chaos_res": 0.9,
            "attributes": 0.7,
        },
        hero_hints=["High pDPS 2H Mace", "+Life & Armour", "Strength & Chaos Res"],
        damage_types=("phys",),
        playstyle_tags=("hit", "bleed"),
        defence_layers=("life", "armour"),
    ),
    "witch_minions": BuildPreset(
        key="witch_minions",
        danger_chips=["no_ele_weak", "no_max_res", "no_temp_chains"],
        regex_chips=["no_max_res", "spirit", "plus_skill", "life_70", "ritual", "abyss"],
        stat_weights={
            "spirit": 2.5,
            "skill_levels": 60.0,
            "life": 1.0,
            "energy_shield": 0.45,
            "ele_res": 1.1,
            "chaos_res": 0.9,
        },
        hero_hints=["+Spirit on Sceptre/Amulet/Body", "+Level of Minion/All Skills", "Res & EHP"],
        damage_types=("phys", "fire"),
        playstyle_tags=("minion",),
        defence_layers=("life", "es"),
    ),
    "stormweaver_es": BuildPreset(
        key="stormweaver_es",
        danger_chips=["no_less_recovery", "no_ele_pen", "no_max_res"],
        regex_chips=["no_less_recovery", "no_ele_pen", "plus_skill", "dual_res", "delirium", "irradiated"],
        stat_weights={
            "skill_levels": 55.0,
            "spell_damage": 1.5,
            "cast_speed": 3.5,
            "energy_shield": 0.6,
            "ele_res": 1.1,
            "attributes": 0.7,
        },
        hero_hints=["High ES & Int", "+Spell Skill Levels & Cast Speed", "Avoid Less Recovery maps"],
        damage_types=("lightning", "cold"),
        playstyle_tags=("spell", "shock", "crit"),
        defence_layers=("es",),
    ),
    "invoker_crit": BuildPreset(
        key="invoker_crit",
        danger_chips=["no_crit", "no_ele_pen", "no_max_res"],
        regex_chips=["no_crit", "no_ele_pen", "ms_25", "spirit", "breach", "expedition"],
        stat_weights={
            "dps": 1.1,
            "crit": 8.0,
            "aps": 12.0,
            "spirit": 1.8,
            "evasion": 0.25,
            "energy_shield": 0.35,
            "ele_res": 1.0,
        },
        hero_hints=["Quarterstaff DPS + Crit%", "Spirit for Heralds/Buffs", "EV/ES Hybrid & Dex/Int"],
        damage_types=("lightning", "cold"),
        playstyle_tags=("hit", "crit", "freeze", "shock"),
        defence_layers=("evasion", "es"),
    ),
    "custom": BuildPreset(
        key="custom",
        danger_chips=[],
        regex_chips=[],
        stat_weights={},
        hero_hints=[],
        damage_types=(),
        playstyle_tags=(),
        defence_layers=(),
    ),
}

PRESET_ORDER: tuple[str, ...] = (
    "deadeye_lightning",
    "titan_slam",
    "witch_minions",
    "stormweaver_es",
    "invoker_crit",
    "custom",
)


@dataclass
class BuildProfile:
    name: str = ""
    preset_key: str = "custom"
    char_class: str = ""
    level: int = 1
    weapon_set: int = 1  # 1 | 2 | 3
    map_ele_penalty: int = -60  # PoE 2 1.0: -60% Ele Res penalty; Chaos has NO penalty
    target_fire_res: int = 75
    target_cold_res: int = 75
    target_lightning_res: int = 75
    target_chaos_res: int = 0
    fire_res: int = 0
    cold_res: int = 0
    lightning_res: int = 0
    chaos_res: int = 0
    req_str: int = 0
    req_dex: int = 0
    req_int: int = 0
    spirit_total: int = 0
    spirit_reserved: int = 0
    source: str = "manual"  # "manual" | "pob2" | "dotbuild"
    damage_types: list[str] = field(default_factory=list)
    playstyle_tags: list[str] = field(default_factory=list)
    defence_layers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def has_dna(self) -> bool:
        return bool(self.damage_types or self.playstyle_tags or self.defence_layers)

    def is_shaman_bonded(self) -> bool:
        return (
            "shaman_bonded" in self.playstyle_tags
            or "shaman" in (self.char_class or "").lower()
        )

    def res_deficits(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for rk, cur, tgt in (
            ("fire", self.fire_res, self.target_fire_res),
            ("cold", self.cold_res, self.target_cold_res),
            ("lightning", self.lightning_res, self.target_lightning_res),
            ("chaos", self.chaos_res, self.target_chaos_res),
        ):
            if cur < tgt:
                out[rk] = tgt - cur
        return out

    def spirit_deficit(self) -> int:
        if self.spirit_reserved <= 0:
            return 0
        return max(0, self.spirit_reserved - self.spirit_total)

    def dna_summary(self) -> str:
        parts = [
            *[k.title() for k in self.damage_types],
            *[k.replace("_", " ").title() for k in self.playstyle_tags if k != "shaman_bonded"],
            *[("ES" if k == "es" else k.title()) for k in self.defence_layers],
        ]
        if self.is_shaman_bonded():
            parts.append("Bonded")
        return " · ".join(parts)

    def resolved_craft_goal(self, item_category: str = "") -> str:
        cat = (item_category or "").strip().lower()
        dmg = list(self.damage_types)
        tags = list(self.playstyle_tags)
        defs = list(self.defence_layers)
        if not dmg and not tags and not defs and self.preset_key in BUILD_PRESETS:
            preset = BUILD_PRESETS[self.preset_key]
            dmg = list(preset.damage_types)
            tags = list(preset.playstyle_tags)
            defs = list(preset.defence_layers)

        is_armour = cat in (
            "armour",
            "armor",
            "body_armour",
            "body armour",
            "helmet",
            "helmets",
            "gloves",
            "boots",
            "shield",
            "shields",
            "bucklers",
        )
        if is_armour:
            if self.res_deficits() or self.spirit_deficit() > 0:
                return "life_res"
            return "defence"

        if cat in ("jewellery", "jewelry", "ring", "amulet", "belt"):
            if "minion" in tags or self.spirit_deficit() > 0:
                return "minion" if "minion" in tags else "life_res"
            if self.res_deficits():
                return "life_res"
            if "spell" in tags and "hit" not in tags:
                return "caster"
            return "life_res"

        if cat == "sceptre" or (cat == "sceptres") or ("minion" in tags and cat not in ("weapon", "bow", "crossbow")):
            if "minion" in tags:
                return "minion"
        if "bleed" in tags:
            return "bleed"
        if "poison" in tags:
            return "poison"
        if "ignite" in tags:
            return "ignite"
        if cat in ("wand", "wands", "staff", "staves", "focus", "foci", "caster"):
            if "minion" in tags:
                return "minion"
            return "caster"
        if "spell" in tags and "hit" not in tags and "attack" not in cat:
            return "caster"
        for dt in ("lightning", "cold", "fire", "chaos"):
            if dt in dmg:
                return dt
        if "phys" in dmg:
            return "phys_dps"
        if "crit" in tags:
            return "crit"
        if "minion" in tags:
            return "minion"
        if "spell" in tags:
            return "caster"
        return "phys_dps"

    def detect_item_mismatch(self, item: ParsedItem) -> str | None:
        dmg = set(self.damage_types)
        tags = set(self.playstyle_tags)
        defs = set(self.defence_layers)
        if not dmg and not tags and not defs:
            return None

        cls = (item.item_class or "").strip().lower()
        # Weapon mismatch checks
        if item.weapon is not None and cls not in ("wands", "staves", "sceptres", "foci"):
            if ("minion" in tags or "spell" in tags) and "hit" not in tags:
                return f"Build ({self.dna_summary() or self.preset_key}) vs attack weapon ({item.item_class})"
            if dmg == {"phys"} and "bleed" in tags and item.weapon.ele_dps > max(30.0, item.weapon.phys_dps * 1.4):
                return f"Phys/Bleed build vs elemental-heavy weapon (eDPS {item.weapon.ele_dps:.0f} > pDPS {item.weapon.phys_dps:.0f})"
            if dmg and "phys" not in dmg:
                # Only warn when weapon is strongly tilted to an opposing element with zero matching element mods
                mod_blob = " ".join(m.clean_text.lower() for m in item.mods)
                matching_ele = any(dt in mod_blob for dt in dmg if dt in ("fire", "cold", "lightning", "chaos"))
                opposing_eles = [e for e in ("fire", "cold", "lightning") if e not in dmg and f"{e} damage" in mod_blob]
                if not matching_ele and opposing_eles and item.weapon.ele_dps > max(35.0, item.weapon.phys_dps * 1.2):
                    return f"Build wants {'/'.join(sorted(dmg)).title()} vs {opposing_eles[0].title()}-focused weapon"

        # Armour defence mismatch checks
        if item.armour is not None and cls in ("body armours", "helmets", "gloves", "boots", "shields", "bucklers"):
            ar, ev, es = item.armour.armour, item.armour.evasion, item.armour.energy_shield
            if defs and (ar + ev + es) > 0:
                pure_def = defs - {"life"}
                if pure_def == {"es"} and es == 0 and (ar > 0 or ev > 0):
                    return "Build defence is ES, but this item has no Energy Shield"
                if pure_def == {"armour"} and ar == 0 and es > 0 and ev == 0:
                    return "Build defence is Armour, but this item is pure Energy Shield"
                if pure_def == {"evasion"} and ev == 0 and ar > 0 and es == 0:
                    return "Build defence is Evasion, but this item is pure Armour"
        return None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BuildProfile:
        def _int(key: str, default: int, lo: int | None = None, hi: int | None = None) -> int:
            raw = data.get(key, default)
            try:
                val = int(round(float(raw)))
            except (TypeError, ValueError):
                val = default
            if lo is not None:
                val = max(lo, val)
            if hi is not None:
                val = min(hi, val)
            return val

        preset_key = str(data.get("preset_key") or "custom").strip()
        if preset_key not in BUILD_PRESETS:
            preset_key = "custom"

        source = str(data.get("source") or "manual").strip().lower()
        if source not in ("manual", "pob2", "dotbuild"):
            source = "manual"

        return cls(
            name=str(data.get("name") or "").strip(),
            preset_key=preset_key,
            char_class=str(data.get("char_class") or "").strip(),
            level=_int("level", 1, 1, 100),
            weapon_set=_int("weapon_set", 1, 1, 3),
            map_ele_penalty=_int("map_ele_penalty", -60, -120, 0),
            target_fire_res=_int("target_fire_res", 75, -60, 90),
            target_cold_res=_int("target_cold_res", 75, -60, 90),
            target_lightning_res=_int("target_lightning_res", 75, -60, 90),
            target_chaos_res=_int("target_chaos_res", 0, -60, 90),
            fire_res=_int("fire_res", 0, -200, 500),
            cold_res=_int("cold_res", 0, -200, 500),
            lightning_res=_int("lightning_res", 0, -200, 500),
            chaos_res=_int("chaos_res", 0, -200, 500),
            req_str=_int("req_str", 0, 0, 5000),
            req_dex=_int("req_dex", 0, 0, 5000),
            req_int=_int("req_int", 0, 0, 5000),
            spirit_total=_int("spirit_total", 0, 0, 5000),
            spirit_reserved=_int("spirit_reserved", 0, 0, 5000),
            source=source,
            damage_types=_clean_tag_list(data.get("damage_types"), _VALID_DAMAGE_TYPES),
            playstyle_tags=_clean_tag_list(data.get("playstyle_tags"), _VALID_PLAYSTYLE_TAGS),
            defence_layers=_clean_tag_list(data.get("defence_layers"), _VALID_DEFENCE_LAYERS),
        )


@dataclass
class CapCheckResult:
    ok: bool
    chips: list[tuple[str, str, str]] = field(default_factory=list)  # (symbol, label, color_hex)
    cap_breaks: list[str] = field(default_factory=list)
    req_fails: list[str] = field(default_factory=list)


def get_build_profile_path(path: Path | None = None) -> Path:
    return path or (get_config_dir() / _DEFAULT_PROFILE_FILENAME)


def extract_item_contributions(item: ParsedItem) -> dict[str, int]:
    """Extract per-element resistances, attributes, and spirit granted by an item."""
    fire = 0.0
    cold = 0.0
    light = 0.0
    chaos = 0.0
    str_val = 0.0
    dex_val = 0.0
    int_val = 0.0
    spirit = float(item.armour.spirit) if item.armour and item.armour.spirit else 0.0

    for mod in item.mods:
        txt = mod.clean_text.strip()
        if not txt:
            continue

        m_res = _RES_SINGLE_RE.fullmatch(txt)
        if m_res:
            val = float(m_res.group(1))
            kind = m_res.group(2).lower()
            if kind == "fire":
                fire += val
            elif kind == "cold":
                cold += val
            elif kind == "lightning":
                light += val
            elif kind == "chaos":
                chaos += val
            continue

        m_dual = _RES_DUAL_RE.fullmatch(txt)
        if m_dual:
            val = float(m_dual.group(1))
            for kind in (m_dual.group(2).lower(), m_dual.group(3).lower()):
                if kind == "fire":
                    fire += val
                elif kind == "cold":
                    cold += val
                elif kind == "lightning":
                    light += val
                elif kind == "chaos":
                    chaos += val
            continue

        m_all = _RES_ALL_ELE_RE.fullmatch(txt)
        if m_all:
            val = float(m_all.group(1))
            fire += val
            cold += val
            light += val
            continue

        m_attr = _ATTR_SINGLE_RE.fullmatch(txt)
        if m_attr:
            val = float(m_attr.group(1))
            kind = m_attr.group(2).lower()
            if kind == "strength":
                str_val += val
            elif kind == "dexterity":
                dex_val += val
            elif kind == "intelligence":
                int_val += val
            else:
                str_val += val
                dex_val += val
                int_val += val
            continue

        m_da = _ATTR_DUAL_RE.fullmatch(txt)
        if m_da:
            val = float(m_da.group(1))
            for kind in (m_da.group(2).lower(), m_da.group(3).lower()):
                if kind == "strength":
                    str_val += val
                elif kind == "dexterity":
                    dex_val += val
                elif kind == "intelligence":
                    int_val += val
            continue

        m_sp = _SPIRIT_MOD_RE.search(txt)
        if m_sp:
            spirit += float(m_sp.group(1))

    return {
        "fire_res": int(round(fire)),
        "cold_res": int(round(cold)),
        "lightning_res": int(round(light)),
        "chaos_res": int(round(chaos)),
        "str": int(round(str_val)),
        "dex": int(round(dex_val)),
        "int": int(round(int_val)),
        "spirit": int(round(spirit)),
    }


def _is_gear_item(item: ParsedItem) -> bool:
    cls = (item.item_class or "").strip()
    if cls in _NON_GEAR_CLASSES:
        return False
    if item.waystone_tier is not None:
        return False
    if item.gem_level is not None:
        return False
    if item.weapon is not None or item.armour is not None:
        return True
    if any(v is not None for v in (item.req_str, item.req_dex, item.req_int, item.req_level)):
        return True
    return bool(cls)


def infer_build_dna_from_equipped(
    equipped: dict[str, ParsedItem],
) -> tuple[list[str], list[str], list[str]]:
    """Infer (damage_types, playstyle_tags, defence_layers) from equipped PoE 2 items."""
    dmg_scores: dict[str, float] = {k: 0.0 for k in DAMAGE_TYPE_KEYS}
    tags: set[str] = set()
    def_scores: dict[str, float] = {"life": 0.0, "armour": 0.0, "evasion": 0.0, "es": 0.0}

    for item in equipped.values():
        if item is None or not _is_gear_item(item):
            continue
        cls = (item.item_class or "").strip().lower()
        mod_blob = " ".join(m.clean_text.lower() for m in item.mods)

        if item.weapon is not None:
            w = item.weapon
            if cls in ("wands", "staves"):
                tags.add("spell")
            elif cls == "sceptres":
                tags.add("minion")
            else:
                tags.add("hit")
            if w.phys_dps > 0:
                dmg_scores["phys"] += float(w.phys_dps)
            if w.chaos_dps > 0:
                dmg_scores["chaos"] += float(w.chaos_dps)
            if w.ele_dps > 0:
                # Split eDPS hint by explicit mod text when possible
                if "fire damage" in mod_blob:
                    dmg_scores["fire"] += float(w.ele_dps)
                if "cold damage" in mod_blob:
                    dmg_scores["cold"] += float(w.ele_dps)
                if "lightning damage" in mod_blob:
                    dmg_scores["lightning"] += float(w.ele_dps)
            if (w.crit_chance or 0.0) >= 8.5 or "critical" in mod_blob:
                tags.add("crit")

        if item.armour is not None:
            def_scores["armour"] += float(item.armour.armour or 0)
            def_scores["evasion"] += float(item.armour.evasion or 0)
            def_scores["es"] += float(item.armour.energy_shield or 0)

        if "bleed" in mod_blob or "bleeding" in mod_blob:
            tags.add("bleed")
        if "ignite" in mod_blob:
            tags.add("ignite")
            dmg_scores["fire"] += 40.0
        if "poison" in mod_blob:
            tags.add("poison")
            dmg_scores["chaos"] += 40.0
        if "freeze" in mod_blob or "frozen" in mod_blob:
            tags.add("freeze")
        if "shock" in mod_blob:
            tags.add("shock")
        if "minion" in mod_blob or "minions" in mod_blob:
            tags.add("minion")
        if "totem" in mod_blob:
            tags.add("totem")
        if "spell damage" in mod_blob or "cast speed" in mod_blob or "level of all spell" in mod_blob:
            tags.add("spell")
        if "maximum life" in mod_blob:
            def_scores["life"] += 50.0
        if "increased lightning damage" in mod_blob:
            dmg_scores["lightning"] += 35.0
        if "increased fire damage" in mod_blob:
            dmg_scores["fire"] += 35.0
        if "increased cold damage" in mod_blob:
            dmg_scores["cold"] += 35.0
        if "increased chaos damage" in mod_blob:
            dmg_scores["chaos"] += 35.0
        if "increased physical damage" in mod_blob and cls in ("body armours", "helmets", "gloves", "boots", "rings", "amulets", "belts"):
            dmg_scores["phys"] += 25.0

    # Pick dominant damage types (top scores >= 45% of max)
    max_dmg = max(dmg_scores.values()) if dmg_scores else 0.0
    damage_types = (
        [k for k in DAMAGE_TYPE_KEYS if dmg_scores[k] > 0 and dmg_scores[k] >= max_dmg * 0.45]
        if max_dmg > 0
        else []
    )
    playstyle_tags = [k for k in PLAYSTYLE_TAG_KEYS if k in tags]

    def_layers: list[str] = []
    if def_scores["life"] >= 100.0:
        def_layers.append("life")
    max_ar_ev_es = max(def_scores["armour"], def_scores["evasion"], def_scores["es"])
    if max_ar_ev_es > 0:
        for dk in ("armour", "evasion", "es"):
            if def_scores[dk] >= max_ar_ev_es * 0.35:
                def_layers.append(dk)

    return damage_types, playstyle_tags, def_layers


def aggregate_equipped_profile(
    equipped: dict[str, ParsedItem],
    base: BuildProfile | None = None,
) -> BuildProfile:
    """Aggregate gear resistances, attributes & spirit into a BuildProfile.

    PoE 2 1.0 rule: Elemental resistances (Fire, Cold, Lightning) receive the
    ``map_ele_penalty`` (default ``-60``) in endgame maps. Chaos resistance has
    NO campaign/map penalty.
    """
    src = base or BuildProfile()
    wset = src.weapon_set if src.weapon_set in (1, 2, 3) else 1
    ele_pen = int(src.map_ele_penalty)

    has_set_2 = any(slot in _SLOT_SET_2 for slot in equipped)
    has_set_3 = any(slot in _SLOT_SET_3 for slot in equipped)

    fire = 0
    cold = 0
    light = 0
    chaos = 0
    str_sum = 0
    dex_sum = 0
    int_sum = 0
    spirit_sum = 0

    for slot, item in equipped.items():
        if item is None or not _is_gear_item(item):
            continue
        if wset == 1 and (slot in _SLOT_SET_2 or slot in _SLOT_SET_3):
            continue
        if wset == 2 and (slot in _SLOT_SET_1 or slot in _SLOT_SET_3):
            continue
        if wset == 3:
            if has_set_3 and (slot in _SLOT_SET_1 or slot in _SLOT_SET_2):
                continue
            if not has_set_3:
                if has_set_2 and slot in _SLOT_SET_1:
                    continue
                if not has_set_2 and slot in _SLOT_SET_2:
                    continue

        c = extract_item_contributions(item)
        fire += c["fire_res"]
        cold += c["cold_res"]
        light += c["lightning_res"]
        chaos += c["chaos_res"]
        str_sum += c["str"]
        dex_sum += c["dex"]
        int_sum += c["int"]
        spirit_sum += c["spirit"]

    if src.has_dna():
        dmg_types = list(src.damage_types)
        play_tags = list(src.playstyle_tags)
        def_layers = list(src.defence_layers)
    else:
        dmg_types, play_tags, def_layers = infer_build_dna_from_equipped(equipped)

    return BuildProfile(
        name=src.name,
        preset_key=src.preset_key if src.preset_key in BUILD_PRESETS else "custom",
        char_class=src.char_class,
        level=src.level,
        weapon_set=wset,
        map_ele_penalty=ele_pen,
        target_fire_res=src.target_fire_res,
        target_cold_res=src.target_cold_res,
        target_lightning_res=src.target_lightning_res,
        target_chaos_res=src.target_chaos_res,
        fire_res=fire + ele_pen,
        cold_res=cold + ele_pen,
        lightning_res=light + ele_pen,
        chaos_res=chaos,  # PoE 2: NO campaign/map penalty on Chaos Resistance
        req_str=str_sum,
        req_dex=dex_sum,
        req_int=int_sum,
        spirit_total=spirit_sum,
        spirit_reserved=src.spirit_reserved,
        source=src.source,
        damage_types=dmg_types,
        playstyle_tags=play_tags,
        defence_layers=def_layers,
    )


def evaluate_item_against_build(
    item: ParsedItem,
    profile: BuildProfile,
    *,
    replaced_item: ParsedItem | None = None,
) -> CapCheckResult:
    """Evaluate a gear item against a BuildProfile for res caps, attribute reqs & spirit."""
    if not _is_gear_item(item):
        return CapCheckResult(ok=True, chips=[], cap_breaks=[], req_fails=[])

    gain = extract_item_contributions(item)
    loss = extract_item_contributions(replaced_item) if replaced_item is not None else {
        "fire_res": 0,
        "cold_res": 0,
        "lightning_res": 0,
        "chaos_res": 0,
        "str": 0,
        "dex": 0,
        "int": 0,
        "spirit": 0,
    }

    cap_breaks: list[str] = []
    req_fails: list[str] = []
    chips: list[tuple[str, str, str]] = []

    res_checks = (
        ("Fire", profile.fire_res + gain["fire_res"] - loss["fire_res"], profile.target_fire_res),
        ("Cold", profile.cold_res + gain["cold_res"] - loss["cold_res"], profile.target_cold_res),
        ("Light", profile.lightning_res + gain["lightning_res"] - loss["lightning_res"], profile.target_lightning_res),
        ("Chaos", profile.chaos_res + gain["chaos_res"] - loss["chaos_res"], profile.target_chaos_res),
    )

    ok_res_chips: list[tuple[str, str, str]] = []
    for label, projected, target in res_checks:
        diff = projected - target
        if diff < 0:
            msg = f"{label} {diff}% (CAP BREAK!)"
            cap_breaks.append(msg)
            chips.append(("✖", msg, "#F46060"))
        elif target > 0 or projected != 0:
            ok_res_chips.append(("✔", f"{label} +{diff}%" if diff > 0 else f"{label} {projected}%", "#3DDC84"))

    # Attribute requirement checks (only enforce when profile specifies capacity > 0)
    attr_checks = (
        ("Str", item.req_str or 0, profile.req_str, gain["str"], loss["str"]),
        ("Dex", item.req_dex or 0, profile.req_dex, gain["dex"], loss["dex"]),
        ("Int", item.req_int or 0, profile.req_int, gain["int"], loss["int"]),
    )
    for label, required, cur_cap, g_val, l_val in attr_checks:
        if required <= 0 or cur_cap <= 0:
            continue
        avail = cur_cap + g_val - l_val
        diff = avail - required
        if diff < 0:
            msg = f"{label} {diff} (REQ FAIL)"
            req_fails.append(msg)
            chips.append(("✖", msg, "#F46060"))

    # Spirit reservation check
    if profile.spirit_reserved > 0:
        proj_spirit = profile.spirit_total + gain["spirit"] - loss["spirit"]
        spirit_diff = proj_spirit - profile.spirit_reserved
        if spirit_diff < 0:
            msg = f"Spirit {spirit_diff} (SHORT)"
            req_fails.append(msg)
            chips.append(("✖", msg, "#F46060"))

    ok = not cap_breaks and not req_fails
    if ok:
        ele_overcaps = [
            (profile.fire_res + gain["fire_res"] - loss["fire_res"]) - profile.target_fire_res,
            (profile.cold_res + gain["cold_res"] - loss["cold_res"]) - profile.target_cold_res,
            (profile.lightning_res + gain["lightning_res"] - loss["lightning_res"]) - profile.target_lightning_res,
        ]
        min_over = min(ele_overcaps)
        summary = f"All Caps OK (+{min_over}%)" if min_over > 0 else "All Caps OK"
        chips = [("✔", summary, "#3DDC84")] + ok_res_chips

    return CapCheckResult(ok=ok, chips=chips, cap_breaks=cap_breaks, req_fails=req_fails)


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def _parse_pob2_xml(xml_text: str, *, source: str = "pob2") -> tuple[BuildProfile | None, str | None]:
    cleaned = (xml_text or "").lstrip("\ufeff").strip()
    if not cleaned:
        return None, "Empty PoB2 XML payload."

    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError as exc:
        return None, f"Invalid XML format: {exc}"

    if root.tag not in ("PathOfBuilding2", "PathOfBuilding"):
        return None, f"Unsupported build XML root tag: <{root.tag}>"

    build_el = root.find("Build")
    if build_el is None:
        return None, "Missing <Build> element in PoB XML."

    # Detect and cleanly reject PoE 1 builds
    target_ver = str(build_el.attrib.get("targetVersion") or root.attrib.get("targetVersion") or "").strip()
    game_attr = str(build_el.attrib.get("game") or root.attrib.get("game") or "").strip().lower()
    char_class = str(build_el.attrib.get("className") or "").strip()
    asc_class = str(build_el.attrib.get("ascendClassName") or "").strip()

    if game_attr in ("poe1", "poe", "path of exile 1"):
        return None, "PoE 1 Path of Building code detected; please import a PoE 2 (PoB2) code."
    if target_ver.startswith("3_"):
        return None, f"PoE 1 Path of Building code detected (targetVersion={target_ver}); please use PoE 2 (PoB2)."
    if char_class.lower() in _POE1_ONLY_CLASSES or asc_class.lower() in _POE1_ONLY_CLASSES:
        return None, f"PoE 1 class detected ({char_class or asc_class}); please import a PoE 2 (PoB2) code."

    level = max(1, min(100, _to_int(build_el.attrib.get("level"), 1)))
    name = str(build_el.attrib.get("name") or "").strip() or (asc_class or char_class or "PoB2 Build")

    # Weapon set support: PoE 2 supports 1 | 2 | 3
    wset = 1
    for attr in ("activeWeaponSet", "weaponSet", "activeItemSet"):
        if attr in build_el.attrib:
            parsed_ws = _to_int(build_el.attrib.get(attr), 1)
            if 1 <= parsed_ws <= 3:
                wset = parsed_ws
                break
    else:
        items_el = root.find("Items")
        if items_el is not None:
            for attr in ("activeWeaponSet", "weaponSet"):
                if attr in items_el.attrib:
                    parsed_ws = _to_int(items_el.attrib.get(attr), 1)
                    if 1 <= parsed_ws <= 3:
                        wset = parsed_ws
                        break

    stats: dict[str, float] = {}
    for stat_el in build_el.findall("PlayerStat"):
        s_key = str(stat_el.attrib.get("stat") or "").strip()
        if not s_key:
            continue
        try:
            stats[s_key] = float(stat_el.attrib.get("value") or 0.0)
        except ValueError:
            continue

    def _stat(keys: tuple[str, ...], default: int = 0) -> int:
        for k in keys:
            if k in stats:
                return int(round(stats[k]))
        return default

    fire_res = _stat(("FireResist", "FireRes"), 0) + max(0, _stat(("FireResistOverCap",), 0))
    cold_res = _stat(("ColdResist", "ColdRes"), 0) + max(0, _stat(("ColdResistOverCap",), 0))
    light_res = _stat(("LightningResist", "LightningRes"), 0) + max(0, _stat(("LightningResistOverCap",), 0))
    chaos_res = _stat(("ChaosResist", "ChaosRes"), 0)

    target_fire = _stat(("FireResistCap", "FireResistMax"), 75)
    target_cold = _stat(("ColdResistCap", "ColdResistMax"), 75)
    target_light = _stat(("LightningResistCap", "LightningResistMax"), 75)
    target_chaos = _stat(("ChaosResistTarget",), 0)

    spirit_total = _stat(("Spirit", "SpiritTotal"), 0)
    if "SpiritReserved" in stats:
        spirit_reserved = max(0, int(round(stats["SpiritReserved"])))
    elif "SpiritUnreserved" in stats and spirit_total > 0:
        spirit_reserved = max(0, spirit_total - int(round(stats["SpiritUnreserved"])))
    else:
        spirit_reserved = 0

    preset_key = str(build_el.attrib.get("preset") or "custom").strip()
    if preset_key not in BUILD_PRESETS:
        preset_key = "custom"

    # Infer Build DNA & Shaman Bonded from PoB2 ascendancy, skills, items & stats
    pob_text_parts: list[str] = [asc_class.lower(), char_class.lower()]
    skills_el = root.find("Skills")
    if skills_el is not None:
        for gem_el in skills_el.iter("Gem"):
            pob_text_parts.append(str(gem_el.attrib.get("nameSpec") or "").lower())
            pob_text_parts.append(str(gem_el.attrib.get("skillId") or "").lower())
    items_el = root.find("Items")
    if items_el is not None:
        for it_el in items_el.findall("Item"):
            if it_el.text:
                pob_text_parts.append(it_el.text.lower())
    pob_blob = " ".join(pob_text_parts)

    inferred_dmg: list[str] = []
    for dt, kws in (
        ("phys", ("physical", "slam", "mace", "bleed", "rend", "boneshatter")),
        ("fire", ("fire", "ignite", "flame", "ember", "detonate", "incinerate")),
        ("cold", ("cold", "freeze", "frost", "ice", "glacial", "chill")),
        ("lightning", ("lightning", "shock", "spark", "arc", "storm", "tempest")),
        ("chaos", ("chaos", "poison", "contagion", "essence drain", "despair")),
    ):
        if any(kw in pob_blob for kw in kws):
            inferred_dmg.append(dt)
    inferred_tags: list[str] = []
    for pt, kws in (
        ("hit", ("attack", "bow", "mace", "quarterstaff", "sword", "spear", "crossbow")),
        ("crit", ("critical", "crit")),
        ("bleed", ("bleed", "bleeding", "blood")),
        ("ignite", ("ignite",)),
        ("poison", ("poison",)),
        ("freeze", ("freeze", "frozen")),
        ("shock", ("shock",)),
        ("spell", ("spell", "cast speed", "wand", "staff")),
        ("minion", ("minion", "skeleton", "zombie", "spectre", "sceptre", "spirit")),
        ("totem", ("totem",)),
    ):
        if any(kw in pob_blob for kw in kws):
            inferred_tags.append(pt)
    if "shaman" in asc_class.lower() or "wisdom of the maji" in pob_blob:
        inferred_tags.append("shaman_bonded")

    inferred_defs: list[str] = []
    if _stat(("Life",), 0) >= 1200:
        inferred_defs.append("life")
    ar_v = _stat(("Armour",), 0)
    ev_v = _stat(("Evasion",), 0)
    es_v = _stat(("EnergyShield",), 0)
    max_def = max(ar_v, ev_v, es_v)
    if max_def > 0:
        if ar_v >= max_def * 0.35:
            inferred_defs.append("armour")
        if ev_v >= max_def * 0.35:
            inferred_defs.append("evasion")
        if es_v >= max_def * 0.35:
            inferred_defs.append("es")
    if not inferred_dmg and not inferred_tags and not inferred_defs and preset_key in BUILD_PRESETS:
        pr = BUILD_PRESETS[preset_key]
        inferred_dmg = list(pr.damage_types)
        inferred_tags = list(pr.playstyle_tags)
        inferred_defs = list(pr.defence_layers)

    profile = BuildProfile(
        name=name,
        preset_key=preset_key,
        char_class=asc_class if asc_class and asc_class.lower() != "none" else char_class,
        level=level,
        weapon_set=wset,
        map_ele_penalty=-60,
        target_fire_res=max(-60, min(90, target_fire)),
        target_cold_res=max(-60, min(90, target_cold)),
        target_lightning_res=max(-60, min(90, target_light)),
        target_chaos_res=max(-60, min(90, target_chaos)),
        fire_res=fire_res,
        cold_res=cold_res,
        lightning_res=light_res,
        chaos_res=chaos_res,
        req_str=max(0, _stat(("Str", "Strength"), 0)),
        req_dex=max(0, _stat(("Dex", "Dexterity"), 0)),
        req_int=max(0, _stat(("Int", "Intelligence"), 0)),
        spirit_total=max(0, spirit_total),
        spirit_reserved=spirit_reserved,
        source=source,
        damage_types=_clean_tag_list(inferred_dmg, _VALID_DAMAGE_TYPES),
        playstyle_tags=_clean_tag_list(inferred_tags, _VALID_PLAYSTYLE_TAGS),
        defence_layers=_clean_tag_list(inferred_defs, _VALID_DEFENCE_LAYERS),
    )
    return profile, None


def import_pob2_code(code: str) -> tuple[BuildProfile | None, str | None]:
    """Decode a base64 + zlib compressed PoB2 build code into a BuildProfile."""
    raw = (code or "").strip()
    if not raw:
        return None, "Empty PoB2 code."
    if raw.lower().startswith("pob2:"):
        raw = raw[5:].strip()
    raw = "".join(raw.split())
    if not raw:
        return None, "Empty PoB2 code."

    # Normalize URL-safe base64 and restore missing padding
    normalized = raw.replace("-", "+").replace("_", "/")
    pad_len = (-len(normalized)) % 4
    if pad_len:
        normalized += "=" * pad_len

    try:
        compressed = base64.b64decode(normalized, validate=True)
    except Exception:
        return None, "Invalid base64 encoding in PoB2 code."

    try:
        decomp = zlib.decompressobj()
        xml_bytes = decomp.decompress(compressed, _MAX_POB_XML_BYTES + 1)
        if len(xml_bytes) > _MAX_POB_XML_BYTES or decomp.unconsumed_tail:
            return None, "PoB2 payload exceeds maximum allowed size."
    except zlib.error:
        return None, "Failed to decompress zlib PoB2 payload."

    try:
        xml_text = xml_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None, "PoB2 XML is not valid UTF-8."

    return _parse_pob2_xml(xml_text, source="pob2")


def import_build_file(content: str) -> tuple[BuildProfile | None, str | None]:
    """Import a PoE 2 `.build` JSON file, XML file, or raw PoB2 code string."""
    cleaned = (content or "").lstrip("\ufeff").strip()
    if not cleaned:
        return None, "Empty build file content."

    if cleaned.startswith("{"):
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            return None, f"Invalid JSON in .build file: {exc}"
        if not isinstance(data, dict):
            return None, "Invalid .build JSON root: expected an object."

        game = str(data.get("game") or "").strip().lower()
        if game in ("poe1", "poe", "path of exile 1"):
            return None, "PoE 1 .build file detected; please import a PoE 2 build."

        # Flatten common nested sections (resistances/attributes/spirit/stats)
        merged: dict[str, Any] = dict(data)
        for sec_key in ("build", "character", "stats", "resistances", "attributes", "spirit"):
            sec = data.get(sec_key)
            if isinstance(sec, dict):
                for k, v in sec.items():
                    merged.setdefault(k, v)

        # Map common synonym keys
        if "str" in merged and "req_str" not in merged:
            merged["req_str"] = merged["str"]
        if "dex" in merged and "req_dex" not in merged:
            merged["req_dex"] = merged["dex"]
        if "int" in merged and "req_int" not in merged:
            merged["req_int"] = merged["int"]
        if "class" in merged and "char_class" not in merged:
            merged["char_class"] = merged["class"]
        if "className" in merged and "char_class" not in merged:
            merged["char_class"] = merged["className"]
        if "fire" in merged and "fire_res" not in merged:
            merged["fire_res"] = merged["fire"]
        if "cold" in merged and "cold_res" not in merged:
            merged["cold_res"] = merged["cold"]
        if "lightning" in merged and "lightning_res" not in merged:
            merged["lightning_res"] = merged["lightning"]
        if "chaos" in merged and "chaos_res" not in merged:
            merged["chaos_res"] = merged["chaos"]
        if "total" in data.get("spirit", {}) if isinstance(data.get("spirit"), dict) else False:
            merged.setdefault("spirit_total", data["spirit"]["total"])
        if "reserved" in data.get("spirit", {}) if isinstance(data.get("spirit"), dict) else False:
            merged.setdefault("spirit_reserved", data["spirit"]["reserved"])

        merged["source"] = "dotbuild"
        return BuildProfile.from_dict(merged), None

    if cleaned.startswith("<"):
        return _parse_pob2_xml(cleaned, source="dotbuild")

    return import_pob2_code(cleaned)


def save_build_profile(profile: BuildProfile, path: Path | None = None) -> Path:
    """Persist BuildProfile atomically using os.replace()."""
    target = get_build_profile_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            fh.write(json.dumps(profile.to_dict(), ensure_ascii=False, indent=2))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    return target


def load_build_profile(path: Path | None = None) -> BuildProfile:
    """Load BuildProfile from disk, returning a default profile if missing/corrupt."""
    target = get_build_profile_path(path)
    try:
        if not target.exists():
            return BuildProfile()
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return BuildProfile()
        return BuildProfile.from_dict(data)
    except Exception:
        return BuildProfile()
