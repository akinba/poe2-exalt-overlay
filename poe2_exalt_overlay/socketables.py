"""PoE 2 soketlenebilir öğeler (Runes, Soul Cores, Idols, Abyssal Eyes) motoru.

Saf Python modülü — Qt bağımlılığı yoktur.
"""

from __future__ import annotations

import json
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .data_updater import resolve_data_file
from .models import CurrencyRates, EconomyQuote, ModOrigin, ParsedItem

SOCKETABLE_CATEGORIES: tuple[str, ...] = ("Runes", "SoulCores", "Idols", "Abyss")
_SOCKETABLE_CAT_SET = frozenset(SOCKETABLE_CATEGORIES)

# PoE 2 lokal silah ve zırh mod ayrıştırıcıları
_INC_PHYS_RE = re.compile(r"^\+?(\d+(?:\.\d+)?)%\s+increased\s+Physical\s+Damage$", re.IGNORECASE)
_IAS_RE = re.compile(r"^\+?(\d+(?:\.\d+)?)%\s+increased\s+Attack\s+Speed$", re.IGNORECASE)
_FLAT_DMG_RE = re.compile(
    r"^Adds\s+(\d+(?:\.\d+)?)\s+to\s+(\d+(?:\.\d+)?)\s+(Physical|Fire|Cold|Lightning|Chaos)\s+Damage$",
    re.IGNORECASE,
)
_CRIT_FLAT_RE = re.compile(
    r"^\+?(\d+(?:\.\d+)?)%\s+to\s+Critical\s+Hit\s+Chance$",
    re.IGNORECASE,
)
_INC_DEF_RE = re.compile(
    r"^\+?(\d+(?:\.\d+)?)%\s+increased\s+"
    r"(Armour(?:\s+and\s+Evasion(?:\s+Rating)?|\s+and\s+Energy\s+Shield)?|"
    r"Evasion(?:\s+Rating)?(?:\s+and\s+Energy\s+Shield)?|"
    r"(?:maximum\s+)?Energy\s+Shield)$",
    re.IGNORECASE,
)
_FLAT_ARMOUR_RE = re.compile(r"^\+?(\d+(?:\.\d+)?)\s+to\s+Armour$", re.IGNORECASE)
_FLAT_EVASION_RE = re.compile(r"^\+?(\d+(?:\.\d+)?)\s+to\s+Evasion(?:\s+Rating)?$", re.IGNORECASE)
_FLAT_ES_RE = re.compile(r"^\+?(\d+(?:\.\d+)?)\s+to\s+maximum\s+Energy\s+Shield$", re.IGNORECASE)
_EXTRA_DMG_RE = re.compile(
    r"Gain\s+(\d+(?:\.\d+)?)%\s+of\s+(?:Physical\s+)?Damage\s+as\s+Extra\s+(Physical|Fire|Cold|Lightning|Chaos|Damage\s+of\s+a\s+random\s+Element|Damage\s+of\s+all\s+Elements)",
    re.IGNORECASE,
)
_ALDUR_TRANSFORM_MAP: dict[str, tuple[str, tuple[str, ...]]] = {
    "ire of aldur": ("lightning", ("fire", "cold")),
    "breath of aldur": ("cold", ("fire", "lightning")),
    "passion of aldur": ("fire", ("cold", "lightning")),
    "betrayal of aldur": ("chaos", ("fire", "cold", "lightning")),
}
_RES_SINGLE_RE = re.compile(r"\+(\d+(?:\.\d+)?)%\s+to\s+(Fire|Cold|Lightning|Chaos)\s+Resistance", re.IGNORECASE)
_RES_ALL_ELE_RE = re.compile(r"\+(\d+(?:\.\d+)?)%\s+to\s+all\s+Elemental\s+Resistances", re.IGNORECASE)
_FLAT_SPIRIT_RE = re.compile(r"\+(\d+(?:\.\d+)?)\s+to\s+Spirit\b", re.IGNORECASE)
_FLAT_LIFE_RE = re.compile(r"\+(\d+(?:\.\d+)?)\s+to\s+maximum\s+Life\b", re.IGNORECASE)
_PCT_LIFE_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+increased\s+maximum\s+Life\b", re.IGNORECASE)
_MOVE_SPEED_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+increased\s+Movement\s+Speed\b", re.IGNORECASE)
_RARITY_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+increased\s+Rarity\s+of\s+Items\s+found", re.IGNORECASE)
_CRIT_MULT_RE = re.compile(r"\+(\d+(?:\.\d+)?)%\s+to\s+Critical\s+Damage\s+Bonus", re.IGNORECASE)

_GOAL_TAG_BOOSTS: dict[str, dict[str, float]] = {
    "phys_dps": {"phys": 35.0, "attack": 22.0, "speed": 18.0, "crit": 12.0, "skill_level": 20.0},
    "ele_dps": {"ele": 30.0, "lightning": 22.0, "fire": 22.0, "cold": 22.0, "attack": 18.0, "speed": 16.0},
    "bleed": {"bleed": 48.0, "phys": 30.0, "attack": 18.0, "speed": 12.0},
    "ignite": {"ignite": 46.0, "fire": 32.0, "ele": 16.0},
    "poison": {"poison": 48.0, "chaos": 32.0, "speed": 12.0},
    "fire": {"fire": 42.0, "ignite": 28.0, "ele": 20.0, "attack": 10.0, "spell": 10.0},
    "cold": {"cold": 42.0, "freeze": 28.0, "ele": 20.0, "attack": 10.0, "spell": 10.0},
    "lightning": {"lightning": 42.0, "shock": 28.0, "ele": 20.0, "attack": 10.0, "spell": 10.0},
    "chaos": {"chaos": 44.0, "poison": 26.0, "attack": 8.0, "spell": 8.0},
    "crit": {"crit": 48.0, "speed": 22.0, "phys": 18.0, "attack": 16.0, "ele": 14.0},
    "caster": {"spell": 42.0, "skill_level": 30.0, "mana": 18.0, "es": 14.0, "speed": 16.0, "spirit": 16.0},
    "minion": {"minion": 55.0, "spirit": 36.0, "skill_level": 25.0, "life": 12.0, "es": 12.0},
    "defence": {"defence": 28.0, "armour": 24.0, "evasion": 24.0, "es": 24.0, "life": 22.0, "res_all": 20.0, "res_chaos": 18.0},
    "life_res": {"life": 32.0, "res_all": 30.0, "res_chaos": 26.0, "res_fire": 16.0, "res_cold": 16.0, "res_lightning": 16.0, "defence": 18.0, "move_speed": 20.0},
}

_META_POPULAR_BY_SLOT: dict[str, set[str]] = {
    "weapon": {
        "Greater Iron Rune", "Perfect Iron Rune", "Soul Core of Ticaba",
        "Soul Core of Quipolatl", "Soul Core of Topotante", "Soul Core of Citaqualotl",
        "Soul Core of Azcapa", "Farrul's Rune of the Hunt", "Fenumus' Rune of Agony",
        "Citaqualotl's Soul Core of Foulness", "Idol of the Sycophant",
        "Saqawal's Rune of the Sky",
    },
    "wand": {
        "Saqawal's Rune of the Sky", "Hedgewitch Assandra's Rune of Wisdom",
        "Greater Storm Rune", "Greater Desert Rune", "Greater Glacial Rune",
        "Idol of the Sycophant",
    },
    "staff": {
        "Saqawal's Rune of the Sky", "Hedgewitch Assandra's Rune of Wisdom",
        "Greater Storm Rune", "Greater Desert Rune", "Greater Glacial Rune",
        "Idol of the Sycophant",
    },
    "body armour": {
        "Greater Iron Rune", "Iron Rune", "Soul Core of Citaqualotl",
        "Soul Core of Tacati", "Soul Core of Jiquani", "Rabbit Idol",
        "Amanamu's Gaze", "Tecrod's Gaze", "Atziri's Soul Core of Vitality",
    },
    "gloves": {
        "Idol of Sirrius", "Fenumus' Rune of Spinning", "Boar Idol",
        "Cat Idol", "Kurgal's Gaze", "Atziri's Soul Core of Alacrity",
    },
    "boots": {
        "Farrul's Rune of the Chase", "Farrul's Rune of Grace", "Bat Idol",
        "Amanamu's Gaze", "Atziri's Soul Core of Inoculation",
    },
    "helmet": {
        "Bear Idol", "Idol of Eeshta", "Idol of Egrin", "Ulaman's Gaze",
        "Tzamoto's Soul Core of Ferocity", "Quipolatl's Soul Core of Flow",
    },
    "sceptre": {
        "Rabbit Idol", "Idol of Sirrius", "Wolf Idol", "Ox Idol", "Cat Idol", "Bear Idol",
    },
}


@dataclass(frozen=True)
class SocketableSlotEffect:
    slot_key: str
    mods: tuple[str, ...]
    bonded: tuple[str, ...]
    local_mod: bool
    limit: int
    limit_id: str
    socket_bound: bool
    level_req: int
    tags: frozenset[str]


@dataclass(frozen=True)
class SocketableItem:
    name: str
    family: str  # "Rune" | "SoulCore" | "Idol" | "AbyssalEye"
    tier: str  # "lesser" | "normal" | "greater" | "perfect" | "endgame" | "ancient"
    slots: dict[str, SocketableSlotEffect]


@dataclass(frozen=True)
class SocketableOption:
    item: SocketableItem
    effect: SocketableSlotEffect
    matched_slot: str
    unit_price_ex: float | None
    total_price_ex: float | None
    divine_unit: float | None
    change_7d: float | None
    volume_ex: float | None
    icon_url: str
    max_copies: int
    delta_summary: str
    delta_pct: float
    delta_metric: str
    score: float
    value_score: float
    is_meta: bool
    fixes_build_gap: str
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class SocketSimulationResult:
    before_summary: str
    after_summary: str
    delta_summary: str
    delta_pct: float
    weapon_before: dict[str, float] | None
    weapon_after: dict[str, float] | None
    armour_before: dict[str, float] | None
    armour_after: dict[str, float] | None
    global_bonuses: tuple[str, ...]
    bonded_bonuses: tuple[str, ...]
    total_cost_ex: float | None
    total_cost_div: float | None
    warnings: tuple[str, ...]


def _norm_key(text: str) -> str:
    return " ".join((text or "").strip().lower().replace("’", "'").split())


def _bundled_data_path(filename: str) -> Path:
    try:
        hot = resolve_data_file(filename)
        if hot is not None:
            return hot
    except OSError:
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "poe2_exalt_overlay" / "data" / filename
        try:
            if cand.exists():
                return cand
        except OSError:
            pass
    return Path(__file__).resolve().parent / "data" / filename


_LOCK = threading.RLock()
_LOADED = False
_CACHE: dict[str, SocketableItem] = {}
_ICONS_LOADED = False
_BASE_ICONS: dict[str, str] = {}


def load_socketables_db() -> dict[str, SocketableItem]:
    global _LOADED, _CACHE
    with _LOCK:
        if _LOADED:
            return _CACHE
        _LOADED = True
        parsed: dict[str, SocketableItem] = {}
        try:
            path = _bundled_data_path("socketables.json")
            if path.is_file():
                doc = json.loads(path.read_text(encoding="utf-8"))
                raw_items = doc.get("items") if isinstance(doc, dict) else {}
                if isinstance(raw_items, dict):
                    for name, meta in raw_items.items():
                        if not isinstance(meta, dict):
                            continue
                        fam = str(meta.get("family") or "Rune").strip()
                        tier = str(meta.get("tier") or "normal").strip()
                        slots_raw = meta.get("slots") or {}
                        if not isinstance(slots_raw, dict):
                            continue
                        slots: dict[str, SocketableSlotEffect] = {}
                        for sk, sv in slots_raw.items():
                            if not isinstance(sv, dict):
                                continue
                            slots[str(sk).lower()] = SocketableSlotEffect(
                                slot_key=str(sk).lower(),
                                mods=tuple(str(x).strip() for x in (sv.get("mods") or []) if str(x).strip()),
                                bonded=tuple(str(x).strip() for x in (sv.get("bonded") or []) if str(x).strip()),
                                local_mod=bool(sv.get("local_mod", False)),
                                limit=int(sv.get("limit") or 0),
                                limit_id=str(sv.get("limit_id") or "").strip(),
                                socket_bound=bool(sv.get("socket_bound", False)),
                                level_req=int(sv.get("level_req") or 0),
                                tags=frozenset(str(x).strip() for x in (sv.get("tags") or []) if str(x).strip()),
                            )
                        if slots:
                            parsed[str(name)] = SocketableItem(
                                name=str(name),
                                family=fam,
                                tier=tier,
                                slots=slots,
                            )
        except (OSError, ValueError, TypeError):
            parsed = {}
        _CACHE = parsed
        return _CACHE


def _load_base_icons() -> dict[str, str]:
    global _ICONS_LOADED, _BASE_ICONS
    with _LOCK:
        if _ICONS_LOADED:
            return _BASE_ICONS
        _ICONS_LOADED = True
        out: dict[str, str] = {}
        try:
            path = _bundled_data_path("base_icons.json")
            if path.is_file():
                doc = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(doc, dict):
                    for k, v in doc.items():
                        if isinstance(v, str) and v.startswith("http"):
                            out[_norm_key(k)] = v
                        elif isinstance(v, dict):
                            u = str(v.get("icon") or v.get("url") or "")
                            if u.startswith("http"):
                                out[_norm_key(k)] = u
        except (OSError, ValueError, TypeError):
            out = {}
        _BASE_ICONS = out
        return _BASE_ICONS


def reset_socketables_cache() -> None:
    global _LOADED, _CACHE, _ICONS_LOADED, _BASE_ICONS
    with _LOCK:
        _LOADED = False
        _CACHE = {}
        _ICONS_LOADED = False
        _BASE_ICONS = {}


def resolve_socket_slot_keys(item: ParsedItem) -> tuple[str, ...]:
    """Eşyanın item_class ve base_type alanlarından en özgülden genele ModRunes slot anahtarları."""
    cls = (item.item_class or "").strip().lower()
    base = (item.base_type or "").strip().lower()

    if cls == "two hand swords":
        return ("two hand sword", "sword", "weapon")
    if cls == "one hand swords":
        return ("one hand sword", "sword", "weapon")
    if cls == "bows":
        return ("bow", "weapon")
    if cls == "crossbows":
        return ("crossbow", "weapon")
    if cls == "quarterstaves":
        return ("quarterstaff", "weapon")
    if cls == "spears":
        return ("spear", "weapon")
    if cls == "one hand maces":
        return ("one hand mace", "weapon")
    if cls == "two hand maces":
        return ("two hand mace", "weapon")
    if cls in ("one hand axes", "two hand axes", "claws", "flails"):
        return ("weapon",)
    if cls == "daggers":
        return ("dagger", "weapon")
    if cls == "talismans":
        return ("talisman", "weapon")
    if cls == "traps":
        return ("trap", "weapon")
    if cls == "wands":
        return ("wand", "caster")
    if cls == "staves":
        return ("staff", "caster")
    if cls == "sceptres":
        return ("sceptre", "caster")
    if cls == "foci":
        return ("focus",)
    if cls == "body armours":
        return ("body armour", "armour")
    if cls == "helmets":
        return ("helmet", "armour")
    if cls == "gloves":
        return ("gloves", "armour")
    if cls == "boots":
        return ("boots", "armour")
    if cls in ("shields", "bucklers"):
        if "buckler" in base or cls == "bucklers":
            return ("buckler", "shield", "armour")
        if "targe" in base:
            return ("targe", "shield", "armour")
        if "crest shield" in base:
            return ("crest shield", "shield", "armour")
        if "tower shield" in base:
            return ("tower shield", "shield", "armour")
        return ("shield", "armour")
    return ()


def match_socketable_for_item(
    item: ParsedItem,
    sock: SocketableItem,
    slot_keys: tuple[str, ...] | None = None,
) -> tuple[str, SocketableSlotEffect] | None:
    keys = slot_keys if slot_keys is not None else resolve_socket_slot_keys(item)
    for k in keys:
        eff = sock.slots.get(k)
        if eff is not None:
            return k, eff
    return None


def build_socketable_quote_map(quotes: list[EconomyQuote] | None) -> dict[str, EconomyQuote]:
    out: dict[str, EconomyQuote] = {}
    if not quotes:
        return out
    for q in quotes:
        if not q.name:
            continue
        nk = _norm_key(q.name)
        prev = out.get(nk)
        if prev is None:
            out[nk] = q
        elif q.category in _SOCKETABLE_CAT_SET and prev.category not in _SOCKETABLE_CAT_SET:
            out[nk] = q
    return out


def _extract_local_weapon_terms(mod_lines: list[str]) -> dict[str, float]:
    out = {
        "inc_phys": 0.0,
        "ias": 0.0,
        "flat_phys_avg": 0.0,
        "flat_ele_avg": 0.0,
        "flat_chaos_avg": 0.0,
        "crit_flat": 0.0,
    }
    for ln in mod_lines:
        s = (ln or "").strip()
        m = _INC_PHYS_RE.fullmatch(s)
        if m:
            out["inc_phys"] += float(m.group(1))
            continue
        m = _IAS_RE.fullmatch(s)
        if m:
            out["ias"] += float(m.group(1))
            continue
        m = _FLAT_DMG_RE.fullmatch(s)
        if m:
            avg = (float(m.group(1)) + float(m.group(2))) / 2.0
            dt = m.group(3).lower()
            if dt == "physical":
                out["flat_phys_avg"] += avg
            elif dt == "chaos":
                out["flat_chaos_avg"] += avg
            else:
                out["flat_ele_avg"] += avg
            continue
        m = _CRIT_FLAT_RE.fullmatch(s)
        if m:
            out["crit_flat"] += float(m.group(1))
    return out


def _extract_local_armour_terms(mod_lines: list[str]) -> dict[str, float]:
    out = {
        "inc_ar": 0.0,
        "inc_ev": 0.0,
        "inc_es": 0.0,
        "flat_ar": 0.0,
        "flat_ev": 0.0,
        "flat_es": 0.0,
    }
    for ln in mod_lines:
        s = (ln or "").strip()
        m = _INC_DEF_RE.fullmatch(s)
        if m:
            val = float(m.group(1))
            target = m.group(2).lower()
            if "armour" in target:
                out["inc_ar"] += val
            if "evasion" in target:
                out["inc_ev"] += val
            if "energy shield" in target:
                out["inc_es"] += val
            continue
        m = _FLAT_ARMOUR_RE.fullmatch(s)
        if m:
            out["flat_ar"] += float(m.group(1))
            continue
        m = _FLAT_EVASION_RE.fullmatch(s)
        if m:
            out["flat_ev"] += float(m.group(1))
            continue
        m = _FLAT_ES_RE.fullmatch(s)
        if m:
            out["flat_es"] += float(m.group(1))
    return out


def _weapon_baseline(item: ParsedItem) -> dict[str, float] | None:
    w = item.weapon
    if w is None or w.aps <= 0:
        return None
    non_rune_lines = [m.clean_text for m in item.mods if m.origin != ModOrigin.RUNE]
    rune_lines = [m.clean_text for m in item.mods if m.origin == ModOrigin.RUNE]
    non_rune = _extract_local_weapon_terms(non_rune_lines)
    rune = _extract_local_weapon_terms(rune_lines)

    cur_q = max(0.0, float(item.quality or 0))
    cur_inc_phys = non_rune["inc_phys"] + rune["inc_phys"]
    cur_ias = non_rune["ias"] + rune["ias"]
    q_mult = 1.0 + cur_q / 100.0
    p_mult = 1.0 + cur_inc_phys / 100.0
    ias_mult = 1.0 + cur_ias / 100.0

    cur_phys_avg = (w.phys_dps / w.aps) if w.aps > 0 else 0.0
    phys_pre_inc = cur_phys_avg / max(1e-6, p_mult * q_mult)
    base_aps = w.aps / max(1e-6, ias_mult)
    cur_ele_avg = (w.ele_dps / w.aps) if w.aps > 0 else 0.0
    cur_chaos_avg = (w.chaos_dps / w.aps) if w.aps > 0 else 0.0
    cur_crit = float(w.crit_chance or 0.0)

    return {
        "cur_pdps": float(w.phys_dps),
        "cur_edps": float(w.ele_dps),
        "cur_cdps": float(w.chaos_dps),
        "cur_total_dps": float(w.total_dps),
        "cur_aps": float(w.aps),
        "cur_crit": cur_crit,
        "cur_q": cur_q,
        "non_rune_inc_phys": non_rune["inc_phys"],
        "rune_inc_phys": rune["inc_phys"],
        "non_rune_ias": non_rune["ias"],
        "rune_ias": rune["ias"],
        "phys_pre_inc": phys_pre_inc,
        "rune_flat_phys_avg": rune["flat_phys_avg"],
        "base_aps": base_aps,
        "cur_ele_avg": cur_ele_avg,
        "rune_flat_ele_avg": rune["flat_ele_avg"],
        "cur_chaos_avg": cur_chaos_avg,
        "rune_flat_chaos_avg": rune["flat_chaos_avg"],
        "non_rune_crit": max(0.0, cur_crit - rune["crit_flat"]),
        "rune_crit": rune["crit_flat"],
    }


def _armour_baseline(item: ParsedItem) -> dict[str, float] | None:
    a = item.armour
    if a is None:
        return None
    if a.armour <= 0 and a.evasion <= 0 and a.energy_shield <= 0:
        return None
    non_rune_lines = [m.clean_text for m in item.mods if m.origin != ModOrigin.RUNE]
    rune_lines = [m.clean_text for m in item.mods if m.origin == ModOrigin.RUNE]
    non_rune = _extract_local_armour_terms(non_rune_lines)
    rune = _extract_local_armour_terms(rune_lines)
    cur_q = max(0.0, float(item.quality or 0))
    q_mult = 1.0 + cur_q / 100.0

    def _pre(cur_val: float, nr_inc: float, r_inc: float) -> float:
        if cur_val <= 0:
            return 0.0
        return cur_val / max(1e-6, (1.0 + (nr_inc + r_inc) / 100.0) * q_mult)

    return {
        "cur_ar": float(a.armour),
        "cur_ev": float(a.evasion),
        "cur_es": float(a.energy_shield),
        "cur_q": cur_q,
        "nr_inc_ar": non_rune["inc_ar"],
        "nr_inc_ev": non_rune["inc_ev"],
        "nr_inc_es": non_rune["inc_es"],
        "r_inc_ar": rune["inc_ar"],
        "r_inc_ev": rune["inc_ev"],
        "r_inc_es": rune["inc_es"],
        "ar_pre_inc": _pre(float(a.armour), non_rune["inc_ar"], rune["inc_ar"]),
        "ev_pre_inc": _pre(float(a.evasion), non_rune["inc_ev"], rune["inc_ev"]),
        "es_pre_inc": _pre(float(a.energy_shield), non_rune["inc_es"], rune["inc_es"]),
        "r_flat_ar": rune["flat_ar"],
        "r_flat_ev": rune["flat_ev"],
        "r_flat_es": rune["flat_es"],
    }


def _extract_non_local_summary(mods: list[str]) -> list[str]:
    chips: list[str] = []
    for ln in mods:
        s = (ln or "").strip()
        if not s:
            continue
        if (
            _INC_PHYS_RE.fullmatch(s)
            or _IAS_RE.fullmatch(s)
            or _FLAT_DMG_RE.fullmatch(s)
            or _CRIT_FLAT_RE.fullmatch(s)
            or _INC_DEF_RE.fullmatch(s)
            or _FLAT_ARMOUR_RE.fullmatch(s)
            or _FLAT_EVASION_RE.fullmatch(s)
            or _FLAT_ES_RE.fullmatch(s)
        ):
            continue
        chips.append(s)
    return chips


def _estimate_extra_pct(mods: list[str]) -> float:
    total = 0.0
    for ln in mods:
        s = (ln or "").strip()
        low = s.lower()
        if not low.startswith("gain ") or " per " in low:
            continue
        m = _EXTRA_DMG_RE.search(s)
        if m:
            val = float(m.group(1))
            if "all elements" in m.group(2).lower():
                val *= 3.0
            total += val
    return total


def _res_spirit_from_mods(mods: list[str]) -> dict[str, float]:
    out = {"fire": 0.0, "cold": 0.0, "lightning": 0.0, "chaos": 0.0, "spirit": 0.0, "life": 0.0, "life_pct": 0.0, "ms": 0.0, "rarity": 0.0}
    for ln in mods:
        m = _RES_ALL_ELE_RE.search(ln)
        if m:
            v = float(m.group(1))
            out["fire"] += v
            out["cold"] += v
            out["lightning"] += v
        for mr in _RES_SINGLE_RE.finditer(ln):
            out[mr.group(2).lower()] += float(mr.group(1))
        ms = _FLAT_SPIRIT_RE.search(ln)
        if ms:
            out["spirit"] += float(ms.group(1))
        ml = _FLAT_LIFE_RE.search(ln)
        if ml:
            out["life"] += float(ml.group(1))
        mlp = _PCT_LIFE_RE.search(ln)
        if mlp:
            out["life_pct"] += float(mlp.group(1))
        mms = _MOVE_SPEED_RE.search(ln)
        if mms:
            out["ms"] += float(mms.group(1))
        mr = _RARITY_RE.search(ln)
        if mr:
            out["rarity"] += float(mr.group(1))
    return out


def _effective_divine_rate(rates: CurrencyRates | None, quote_map: dict[str, EconomyQuote]) -> float:
    if rates and rates.exalted_per_divine > 0:
        return float(rates.exalted_per_divine)
    div_q = quote_map.get("divine orb")
    if div_q and div_q.exalted_value > 0:
        return float(div_q.exalted_value)
    return 0.0


def _collect_loadout_warnings(
    item: ParsedItem,
    chosen: list[tuple[SocketableItem, SocketableSlotEffect]],
    *,
    replace_existing: bool,
    char_level: int = 0,
) -> list[str]:
    warns: list[str] = []
    if item.corrupted or item.sanctified:
        state_lbl = "Corrupted" if item.corrupted else "Sanctified"
        warns.append(f"⚠ {state_lbl}: Önizleme modu (eşyadaki soketler değiştirilemez).")
    if item.mirrored:
        warns.append("⚠ Mirrored: Önizleme modu.")

    counts: dict[str, int] = {}
    ancient_names: list[str] = []
    has_socket_bound = False
    has_aldur_transform = False
    max_req = 0

    for sock, eff in chosen:
        counts[sock.name] = counts.get(sock.name, 0) + 1
        if eff.limit == 1 and counts[sock.name] > 1:
            msg = f"⚠ Limit 1 çakışması: {sock.name} karakter başına en fazla 1 adet takılabilir."
            if msg not in warns:
                warns.append(msg)
        if eff.limit_id == "AncientAugment":
            ancient_names.append(sock.name)
        if eff.socket_bound:
            has_socket_bound = True
        if _norm_key(sock.name) in _ALDUR_TRANSFORM_MAP:
            has_aldur_transform = True
        if eff.level_req > max_req:
            max_req = eff.level_req

    if len(ancient_names) > 1:
        warns.append(
            f"⚠ Ancient Augment Limit 1: {', '.join(ancient_names)} ortak Limit: 1 paylaşır."
        )
    if has_socket_bound:
        warns.append("⚠ Socket-bound: Bir kez takıldığında çıkarılamaz VE başka öğeyle değiştirilemez (kalıcıdır).")
    if has_aldur_transform and (item.rarity or "").strip().lower() != "rare":
        warns.append("⚠ Yalnızca Rare (Nadir) eşyalara takılabilir (Unique/Magic/Normal desteklenmez).")

    ref_lv = int(char_level or 0)
    if ref_lv <= 0:
        ref_lv = int(item.req_level or 0)
    if max_req > 0 and ref_lv > 0 and max_req > ref_lv:
        warns.append(f"⚠ Seviye uyarısı: Seçilen soket Lv {max_req} ister (eşya/karakter Lv {ref_lv}).")

    has_existing_runes = any(m.origin == ModOrigin.RUNE for m in item.mods)
    if chosen and has_existing_runes and replace_existing and not (item.corrupted or item.sanctified):
        warns.append("ℹ Mevcut soketli öğe ezilir (eski Rune/Core yok olur; Orb of Extraction ile kurtarılabilir).")
    return warns


def simulate_socket_loadout(
    item: ParsedItem,
    chosen: list[tuple[SocketableItem, SocketableSlotEffect]],
    *,
    quotes_by_name: dict[str, EconomyQuote] | None = None,
    rates: CurrencyRates | None = None,
    assume_q20: bool = False,
    replace_existing: bool = True,
    is_shaman: bool = False,
    char_level: int = 0,
) -> SocketSimulationResult:
    qmap = quotes_by_name or {}
    div_rate = _effective_divine_rate(rates, qmap)

    total_ex = 0.0
    any_missing_price = False
    for sock, _eff in chosen:
        q = qmap.get(_norm_key(sock.name))
        if q is not None and q.exalted_value >= 0:
            total_ex += float(q.exalted_value)
        else:
            any_missing_price = True
    cost_ex: float | None = round(total_ex, 2) if (chosen and not any_missing_price) else (0.0 if not chosen else round(total_ex, 2) if total_ex > 0 else None)
    cost_div: float | None = round(cost_ex / div_rate, 3) if (cost_ex is not None and div_rate > 0) else None

    local_mods_chosen: list[str] = []
    global_mods_chosen: list[str] = []
    bonded_list: list[str] = []

    for sock, eff in chosen:
        for ln in eff.mods:
            if eff.local_mod:
                local_mods_chosen.append(ln)
            else:
                global_mods_chosen.append(ln)
        if eff.bonded:
            if is_shaman:
                bonded_list.extend(f"[Bonded] {b}" for b in eff.bonded)

    warnings = tuple(
        _collect_loadout_warnings(item, chosen, replace_existing=replace_existing, char_level=char_level)
    )

    wb = _weapon_baseline(item)
    if wb is not None:
        sim_terms = _extract_local_weapon_terms(local_mods_chosen)
        extra_pct = _estimate_extra_pct(global_mods_chosen)
        sim_q = max(wb["cur_q"], 20.0) if assume_q20 else wb["cur_q"]
        base_inc_phys = wb["non_rune_inc_phys"] if replace_existing else (wb["non_rune_inc_phys"] + wb["rune_inc_phys"])
        base_ias = wb["non_rune_ias"] if replace_existing else (wb["non_rune_ias"] + wb["rune_ias"])
        base_ele_avg = max(0.0, wb["cur_ele_avg"] - (wb["rune_flat_ele_avg"] if replace_existing else 0.0))
        base_chaos_avg = max(0.0, wb["cur_chaos_avg"] - (wb["rune_flat_chaos_avg"] if replace_existing else 0.0))
        base_phys_flat_delta = sim_terms["flat_phys_avg"] - (wb["rune_flat_phys_avg"] if replace_existing else 0.0)
        base_crit = wb["non_rune_crit"] if replace_existing else wb["cur_crit"]

        new_aps = wb["base_aps"] * (1.0 + (base_ias + sim_terms["ias"]) / 100.0)
        new_phys_avg = max(0.0, wb["phys_pre_inc"] + base_phys_flat_delta) * (1.0 + (base_inc_phys + sim_terms["inc_phys"]) / 100.0) * (1.0 + sim_q / 100.0)
        new_pdps = new_phys_avg * new_aps
        new_edps = (base_ele_avg + sim_terms["flat_ele_avg"]) * new_aps
        new_cdps = (base_chaos_avg + sim_terms["flat_chaos_avg"]) * new_aps
        new_tooltip_dps = new_pdps + new_edps + new_cdps
        new_eff_dps = new_tooltip_dps * (1.0 + extra_pct / 100.0)
        new_crit = base_crit + sim_terms["crit_flat"]

        before_dps = wb["cur_total_dps"]
        delta_dps = new_tooltip_dps - before_dps
        delta_eff = new_eff_dps - before_dps
        pct = (delta_dps / before_dps * 100.0) if before_dps > 0 else 0.0
        pct_eff = (delta_eff / before_dps * 100.0) if before_dps > 0 else 0.0

        before_txt = f"DPS {before_dps:.1f}  (pDPS {wb['cur_pdps']:.1f} · APS {wb['cur_aps']:.2f})"
        after_txt = f"DPS {new_tooltip_dps:.1f}  (pDPS {new_pdps:.1f} · APS {new_aps:.2f})"
        if extra_pct > 0:
            delta_txt = f"{delta_dps:+.1f} DPS  /  ~{delta_eff:+.1f} eff. ({pct_eff:+.1f}%)"
            show_pct = pct_eff
        else:
            delta_txt = f"{delta_dps:+.1f} DPS ({pct:+.1f}%)"
            show_pct = pct

        global_chips = tuple(global_mods_chosen + _extract_non_local_summary(local_mods_chosen))
        return SocketSimulationResult(
            before_summary=before_txt,
            after_summary=after_txt,
            delta_summary=delta_txt,
            delta_pct=round(show_pct, 1),
            weapon_before={
                "dps": round(before_dps, 1),
                "pdps": round(wb["cur_pdps"], 1),
                "edps": round(wb["cur_edps"], 1),
                "cdps": round(wb["cur_cdps"], 1),
                "aps": round(wb["cur_aps"], 2),
                "crit": round(wb["cur_crit"], 2),
            },
            weapon_after={
                "dps": round(new_tooltip_dps, 1),
                "eff_dps": round(new_eff_dps, 1),
                "pdps": round(new_pdps, 1),
                "edps": round(new_edps, 1),
                "cdps": round(new_cdps, 1),
                "aps": round(new_aps, 2),
                "crit": round(new_crit, 2),
            },
            armour_before=None,
            armour_after=None,
            global_bonuses=global_chips,
            bonded_bonuses=tuple(bonded_list),
            total_cost_ex=cost_ex,
            total_cost_div=cost_div,
            warnings=warnings,
        )

    ab = _armour_baseline(item)
    if ab is not None:
        sim_a = _extract_local_armour_terms(local_mods_chosen)
        sim_q = max(ab["cur_q"], 20.0) if assume_q20 else ab["cur_q"]
        q_mult = 1.0 + sim_q / 100.0

        def _calc_def(pre: float, nr_inc: float, r_inc: float, add_inc: float, add_flat: float, r_flat: float) -> float:
            if pre <= 0 and add_flat <= 0:
                return 0.0
            base_inc = nr_inc if replace_existing else (nr_inc + r_inc)
            flat_d = add_flat - (r_flat if replace_existing else 0.0)
            return max(0.0, pre + flat_d) * (1.0 + (base_inc + add_inc) / 100.0) * q_mult

        new_ar = _calc_def(ab["ar_pre_inc"], ab["nr_inc_ar"], ab["r_inc_ar"], sim_a["inc_ar"], sim_a["flat_ar"], ab["r_flat_ar"])
        new_ev = _calc_def(ab["ev_pre_inc"], ab["nr_inc_ev"], ab["r_inc_ev"], sim_a["inc_ev"], sim_a["flat_ev"], ab["r_flat_ev"])
        new_es = _calc_def(ab["es_pre_inc"], ab["nr_inc_es"], ab["r_inc_es"], sim_a["inc_es"], sim_a["flat_es"], ab["r_flat_es"])

        cur_sum = ab["cur_ar"] + ab["cur_ev"] + ab["cur_es"]
        new_sum = new_ar + new_ev + new_es
        delta_sum = new_sum - cur_sum
        pct = (delta_sum / cur_sum * 100.0) if cur_sum > 0 else 0.0

        def _fmt(ar: float, ev: float, es: float) -> str:
            parts: list[str] = []
            if ar > 0:
                parts.append(f"AR {int(round(ar))}")
            if ev > 0:
                parts.append(f"EV {int(round(ev))}")
            if es > 0:
                parts.append(f"ES {int(round(es))}")
            return " · ".join(parts) or "—"

        global_chips = tuple(global_mods_chosen + _extract_non_local_summary(local_mods_chosen))
        return SocketSimulationResult(
            before_summary=_fmt(ab["cur_ar"], ab["cur_ev"], ab["cur_es"]),
            after_summary=_fmt(new_ar, new_ev, new_es),
            delta_summary=f"{delta_sum:+.0f} Def ({pct:+.1f}%)" if abs(delta_sum) >= 1 else (global_chips[0][:44] if global_chips else "—"),
            delta_pct=round(pct, 1),
            weapon_before=None,
            weapon_after=None,
            armour_before={"ar": round(ab["cur_ar"]), "ev": round(ab["cur_ev"]), "es": round(ab["cur_es"])},
            armour_after={"ar": round(new_ar), "ev": round(new_ev), "es": round(new_es)},
            global_bonuses=global_chips,
            bonded_bonuses=tuple(bonded_list),
            total_cost_ex=cost_ex,
            total_cost_div=cost_div,
            warnings=warnings,
        )

    global_chips = tuple(global_mods_chosen + local_mods_chosen)
    return SocketSimulationResult(
        before_summary=item.item_class or "—",
        after_summary=global_chips[0][:48] if global_chips else "—",
        delta_summary=f"{len(chosen)} socket" if chosen else "—",
        delta_pct=0.0,
        weapon_before=None,
        weapon_after=None,
        armour_before=None,
        armour_after=None,
        global_bonuses=global_chips,
        bonded_bonuses=tuple(bonded_list),
        total_cost_ex=cost_ex,
        total_cost_div=cost_div,
        warnings=warnings,
    )


def _active_goal_tags(
    goal: str,
    build_profile: Any | None,
    direction_mode: str,
) -> tuple[dict[str, float], dict[str, int], int, bool, int]:
    """(tag_weights, res_deficits, spirit_deficit, is_shaman, char_level) döndürür."""
    weights: dict[str, float] = dict(_GOAL_TAG_BOOSTS.get(goal, _GOAL_TAG_BOOSTS["phys_dps"]))
    res_def: dict[str, int] = {}
    sp_def = 0
    is_shaman = False
    char_level = 0

    if build_profile is not None:
        char_level = int(getattr(build_profile, "level", 0) or 0)
        if hasattr(build_profile, "is_shaman_bonded"):
            is_shaman = bool(build_profile.is_shaman_bonded())
        if direction_mode == "build":
            for dt in (getattr(build_profile, "damage_types", None) or []):
                for k, v in _GOAL_TAG_BOOSTS.get(dt, {}).items():
                    weights[k] = max(weights.get(k, 0.0), v)
                if dt == "phys":
                    weights["phys"] = max(weights.get("phys", 0.0), 40.0)
            for pt in (getattr(build_profile, "playstyle_tags", None) or []):
                if pt in _GOAL_TAG_BOOSTS:
                    for k, v in _GOAL_TAG_BOOSTS[pt].items():
                        weights[k] = max(weights.get(k, 0.0), v * 0.9)
                elif pt == "spell":
                    weights["spell"] = max(weights.get("spell", 0.0), 42.0)
                elif pt == "hit":
                    weights["attack"] = max(weights.get("attack", 0.0), 18.0)
            for dl in (getattr(build_profile, "defence_layers", None) or []):
                weights[dl] = max(weights.get(dl, 0.0), 26.0)
            if hasattr(build_profile, "res_deficits"):
                res_def = dict(build_profile.res_deficits())
            if hasattr(build_profile, "spirit_deficit"):
                sp_def = int(build_profile.spirit_deficit())

    return weights, res_def, sp_def, is_shaman, char_level


def _meta_names_for_slot(slot_keys: tuple[str, ...]) -> set[str]:
    names: set[str] = set()
    for k in slot_keys:
        if k in _META_POPULAR_BY_SLOT:
            names |= _META_POPULAR_BY_SLOT[k]
    return names


def rank_socketables_for_item(
    item: ParsedItem,
    *,
    quotes: list[EconomyQuote] | None = None,
    rates: CurrencyRates | None = None,
    build_profile: Any | None = None,
    direction_mode: str = "item",
    item_goal: str = "auto",
    effective_sockets: int = 1,
    budget_mode: str = "auto",
) -> list[SocketableOption]:
    db = load_socketables_db()
    slot_keys = resolve_socket_slot_keys(item)
    if not db or not slot_keys:
        return []

    qmap = build_socketable_quote_map(quotes)
    base_icons = _load_base_icons()
    div_rate = _effective_divine_rate(rates, qmap)
    meta_names = _meta_names_for_slot(slot_keys)
    eff_goal = item_goal
    if eff_goal == "auto":
        if item.weapon is not None:
            eff_goal = "ele_dps" if item.weapon.ele_dps > item.weapon.phys_dps * 1.15 else "phys_dps"
        elif item.item_class in ("Wands", "Staves", "Foci"):
            eff_goal = "caster"
        elif item.item_class == "Sceptres":
            eff_goal = "minion"
        else:
            eff_goal = "defence"

    tag_weights, res_def, sp_def, is_shaman, char_level = _active_goal_tags(
        eff_goal, build_profile, direction_mode
    )
    sockets_n = max(1, int(effective_sockets or 1))
    is_weapon = item.weapon is not None
    is_armour = item.armour is not None and (item.armour.armour + item.armour.evasion + item.armour.energy_shield) > 0
    is_rare_item = (item.rarity or "").strip().lower() == "rare"
    build_dmg_types = {
        str(x).strip().lower()
        for x in (getattr(build_profile, "damage_types", None) or [])
        if str(x).strip()
    }
    item_non_rune_blob = " ".join(m.clean_text.lower() for m in item.mods if m.origin != ModOrigin.RUNE)

    options: list[SocketableOption] = []
    for sock in db.values():
        matched = match_socketable_for_item(item, sock, slot_keys)
        if matched is None:
            continue
        matched_slot, eff = matched
        max_copies = 1 if eff.limit == 1 else sockets_n
        chosen = [(sock, eff)] * max_copies
        sim = simulate_socket_loadout(
            item,
            chosen,
            quotes_by_name=qmap,
            rates=rates,
            assume_q20=False,
            replace_existing=True,
            is_shaman=is_shaman,
            char_level=char_level,
        )

        quote = qmap.get(_norm_key(sock.name))
        unit_ex = float(quote.exalted_value) if quote is not None else None
        total_ex = round(unit_ex * max_copies, 2) if unit_ex is not None else None
        div_unit = (
            float(quote.divine_value)
            if (quote is not None and quote.divine_value > 0)
            else (round(unit_ex / div_rate, 3) if (unit_ex is not None and div_rate > 0) else None)
        )
        icon_url = (quote.icon_url if quote and quote.icon_url.startswith("http") else "") or base_icons.get(_norm_key(sock.name), "")

        # Kısa Δ özeti
        stats = _res_spirit_from_mods(list(eff.mods))
        delta_summary = sim.delta_summary
        delta_pct = sim.delta_pct
        delta_metric = "dps" if is_weapon else ("def" if is_armour else "stat")
        aldur_info = _ALDUR_TRANSFORM_MAP.get(_norm_key(sock.name))
        matched_srcs: list[str] = []
        if aldur_info is not None:
            target_ele, src_eles = aldur_info
            matched_srcs = [s for s in src_eles if s in item_non_rune_blob]
            shown_srcs = matched_srcs if matched_srcs else list(src_eles)
            delta_summary = f"{'/'.join(s.title() for s in shown_srcs)} → {target_ele.title()}"
            delta_metric = "stat"
        elif not is_weapon and abs(delta_pct) < 0.05:
            extra_pct = _estimate_extra_pct(list(eff.mods))
            if extra_pct > 0:
                total_extra = round(extra_pct * max_copies, 1)
                delta_summary = f"~+{total_extra:.0f}% Extra Dmg"
                delta_pct = total_extra
                delta_metric = "dps"
            else:
                extras: list[str] = []
                if stats["ms"] > 0:
                    extras.append(f"+{stats['ms'] * max_copies:.0f}% MS")
                if stats["life"] > 0:
                    extras.append(f"+{stats['life'] * max_copies:.0f} Life")
                if stats["life_pct"] > 0:
                    extras.append(f"+{stats['life_pct'] * max_copies:.0f}% Life")
                if stats["spirit"] > 0:
                    extras.append(f"+{stats['spirit'] * max_copies:.0f} Spirit")
                if stats["rarity"] > 0:
                    extras.append(f"+{stats['rarity'] * max_copies:.0f}% Rarity")
                res_bits = [
                    f"+{stats[rk] * max_copies:.0f}% {rk[:4].title()}"
                    for rk in ("fire", "cold", "lightning", "chaos")
                    if stats[rk] > 0
                ]
                if res_bits:
                    extras.extend(res_bits[:2])
                if extras:
                    delta_summary = ", ".join(extras)
                    delta_metric = "stat"

        # Skor: etiket uyumu + gerçek yerel artış + Build açığı kapama + meta + bütçe dengesi
        score = 0.0
        for tg in eff.tags:
            score += tag_weights.get(tg, 0.0)
        if is_weapon and delta_pct > 0:
            score += min(45.0, delta_pct * 2.2)
        elif is_armour and delta_pct > 0:
            score += min(30.0, delta_pct * 1.1)
        elif not is_weapon and delta_metric == "dps" and delta_pct > 0:
            score += min(35.0, delta_pct * 1.6)

        if is_shaman and eff.bonded:
            score += 22.0

        fixes_gap = ""
        gap_parts: list[str] = []
        if direction_mode == "build":
            for rk in ("fire", "cold", "lightning", "chaos"):
                need = int(res_def.get(rk, 0) or 0)
                if need > 0 and stats[rk] > 0:
                    gain_r = stats[rk] * max_copies
                    gap_parts.append(f"{rk.title()} Res +{gain_r:.0f}% (-{need}%)")
                    score += 36.0 + min(24.0, gain_r)
            if sp_def > 0 and stats["spirit"] > 0:
                gain_sp = stats["spirit"] * max_copies
                gap_parts.append(f"Spirit +{gain_sp:.0f} (-{sp_def})")
                score += 48.0

        row_warns: list[str] = []
        if aldur_info is not None:
            target_ele, _src_eles = aldur_info
            if not is_rare_item:
                row_warns.append("Sadece Rare")
                score -= 35.0
            elif matched_srcs and (
                eff_goal == target_ele
                or (direction_mode == "build" and target_ele in build_dmg_types)
            ):
                score += 42.0
                gap_parts.append(
                    f"{'/'.join(s.title() for s in matched_srcs)} → {target_ele.title()} dönüşümü"
                )

        if gap_parts:
            fixes_gap = " · ".join(gap_parts)

        is_meta = sock.name in meta_names
        if is_meta:
            score += 18.0

        # Aşırı pahalı vs çok düşük artış cezasını hafif dengele (özellikle budget modda)
        if unit_ex is not None and budget_mode == "budget" and unit_ex > 60.0:
            score -= 14.0
        if sock.tier == "lesser" and (item.item_level or 0) >= 45:
            score -= 18.0
        if sock.family == "Rune" and sock.tier == "greater":
            score += 8.0

        # Fiyat/performans skoru (yüksek = daha iyi F/P)
        perf_basis = max(1.0, delta_pct if delta_pct > 0 else (score * 0.25))
        if total_ex is not None and total_ex > 0:
            value_score = round(perf_basis / max(0.5, total_ex), 3)
        else:
            value_score = 0.0

        # Tekli satır uyarıları (duplicate limit çakışmasını burada gösterme; tek adet/max_copies için göster)
        if eff.limit == 1:
            row_warns.append("Limit: 1")
        if eff.limit_id == "AncientAugment":
            row_warns.append("Ancient (Ortak Limit: 1)")
        if eff.socket_bound:
            row_warns.append("Socket-bound (Kalıcı)")
        ref_lv = char_level if char_level > 0 else int(item.req_level or 0)
        if eff.level_req > 0 and ref_lv > 0 and eff.level_req > ref_lv:
            row_warns.append(f"Lv {eff.level_req}+")

        options.append(
            SocketableOption(
                item=sock,
                effect=eff,
                matched_slot=matched_slot,
                unit_price_ex=unit_ex,
                total_price_ex=total_ex,
                divine_unit=div_unit,
                change_7d=quote.change_7d if quote is not None else None,
                volume_ex=quote.volume_exalted if quote is not None else None,
                icon_url=icon_url,
                max_copies=max_copies,
                delta_summary=delta_summary,
                delta_pct=delta_pct,
                delta_metric=delta_metric,
                score=round(score, 2),
                value_score=value_score,
                is_meta=is_meta,
                fixes_build_gap=fixes_gap,
                warnings=tuple(row_warns),
            )
        )

    options.sort(
        key=lambda o: (
            -o.score,
            o.total_price_ex if o.total_price_ex is not None else 1e9,
            o.item.name.lower(),
        )
    )
    return options
