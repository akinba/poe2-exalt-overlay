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


@dataclass(frozen=True)
class BuildPreset:
    key: str
    danger_chips: list[str] = field(default_factory=list)
    regex_chips: list[str] = field(default_factory=list)
    stat_weights: dict[str, float] = field(default_factory=dict)
    hero_hints: list[str] = field(default_factory=list)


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
    ),
    "custom": BuildPreset(
        key="custom",
        danger_chips=[],
        regex_chips=[],
        stat_weights={},
        hero_hints=[],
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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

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
