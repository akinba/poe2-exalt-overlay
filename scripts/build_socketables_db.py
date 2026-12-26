#!/usr/bin/env python3
"""PathOfBuilding-PoE2 (1.0) ModRunes.lua verisinden tüm Runes, Soul Cores, Idols ve
Abyssal Eyes için çevrimdışı soketlenebilir kataloğu (poe2_exalt_overlay/data/socketables.json)
üretir.

Önemli ayrıştırma kuralları:
- Nested brace depth ile `bonded = { ... }` ve `tradeHashes = { ... }` alt blokları
  temel `mods` listesinden kesinlikle ayrılır.
- `limit`, `limitId` ("AncientAugment"), `localMod`, `isSocketBound`, `levelReq`, `type`
  alanları her slot bloğu için ayrı ayrı çıkarılır.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

DEFAULT_LUA_URL = (
    "https://raw.githubusercontent.com/PathOfBuildingCommunity/"
    "PathOfBuilding-PoE2/dev/src/Data/ModRunes.lua"
)
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_PATH = REPO_ROOT / "poe2_exalt_overlay" / "data" / "socketables.json"

_TOP_KEY_RE = re.compile(r'^\t\["((?:[^"\\]|\\.)*)"\]\s*=\s*\{')
_SLOT_KEY_RE = re.compile(r'^\t\t\["((?:[^"\\]|\\.)*)"\]\s*=\s*\{')
_QUOTED_MOD_RE = re.compile(r'^"((?:[^"\\]|\\.)*)"\s*,?$')
_STR_FIELD_RE = re.compile(r'^(\w+)\s*=\s*"((?:[^"\\]|\\.)*)"\s*,?$')
_INT_FIELD_RE = re.compile(r'^(\w+)\s*=\s*(-?\d+)\s*,?$')
_BOOL_FIELD_RE = re.compile(r'^(\w+)\s*=\s*(true|false)\s*,?$')

_TAG_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("phys", ("physical damage", "increased physical", "armour break", "impale", "broken armour")),
    ("fire", ("fire damage", "ignite", "fire resistance", "burning")),
    ("cold", ("cold damage", "freeze", "chill", "cold resistance")),
    ("lightning", ("lightning damage", "shock", "electrocute", "lightning resistance")),
    ("chaos", ("chaos damage", "poison", "wither", "chaos resistance")),
    ("ele", ("elemental damage", "elemental resistance", "elemental ailment", "elemental skills", "elemental", "of all elements", "of a random element")),
    ("attack", ("attack speed", "attack damage", "attacks with this weapon", "attack skill", "accuracy", "bow attacks", "melee", "slam", "strike", "grenade", "projectile")),
    ("spell", ("spell damage", "cast speed", "spell skill", "arcane surge", "meta skill", "curse", "mark", "focus")),
    ("crit", ("critical hit", "critical damage", "crit")),
    ("speed", ("attack speed", "cast speed", "skill speed", "movement speed", "cooldown recovery", "faster")),
    ("bleed", ("bleed", "bleeding")),
    ("ignite", ("ignite", "flammability")),
    ("poison", ("poison", "wither")),
    ("freeze", ("freeze", "chill")),
    ("shock", ("shock", "electrocute")),
    ("life", ("maximum life", "life per enemy", "life regen", "regenerate", "life leech", "leeches", "recouped as life", "life cost", "life on kill", "life flask")),
    ("mana", ("maximum mana", "mana per enemy", "mana regen", "mana leech", "mana cost", "mana on kill", "mana flask")),
    ("spirit", ("spirit", "reservation efficiency")),
    ("armour", ("armour",)),
    ("evasion", ("evasion", "deflect")),
    ("es", ("energy shield", "runic ward")),
    ("defence", ("armour", "evasion", "energy shield", "deflect", "block", "guard", "stun threshold", "curse", "ailment", "slowing potency", "reduced critical damage", "ward")),
    ("res_fire", ("fire resistance", "all elemental resistances", "all maximum resistances")),
    ("res_cold", ("cold resistance", "all elemental resistances", "all maximum resistances")),
    ("res_lightning", ("lightning resistance", "all elemental resistances", "all maximum resistances")),
    ("res_all", ("all elemental resistances", "all maximum resistances")),
    ("res_chaos", ("chaos resistance", "all maximum resistances")),
    ("move_speed", ("movement speed", "sprinting")),
    ("rarity", ("rarity of items", "quantity of gold")),
    ("minion", ("minion", "companion", "allies in your presence", "offering")),
    ("curse", ("curse", "mark")),
    ("block", ("block chance", "blocked")),
    ("attributes", ("to strength", "to dexterity", "to intelligence", "requirements")),
    ("charge", ("frenzy charge", "endurance charge", "power charge", "charge")),
    ("skill_level", ("to level of all",)),
]


def _unescape_lua_str(val: str) -> str:
    return val.replace('\\"', '"').replace("\\\\", "\\")


def _infer_tags(mods: list[str]) -> list[str]:
    blob = " ".join(mods).lower()
    tags: set[str] = set()
    for tag, keywords in _TAG_PATTERNS:
        if any(kw in blob for kw in keywords):
            tags.add(tag)
    if "of all elements" in blob:
        tags.update(("fire", "cold", "lightning", "ele"))
    if "equivalent lightning modifiers" in blob:
        tags.update(("lightning", "ele", "transform"))
    if "equivalent cold modifiers" in blob:
        tags.update(("cold", "ele", "transform"))
    if "equivalent fire modifiers" in blob:
        tags.update(("fire", "ele", "transform"))
    if "equivalent chaos modifiers" in blob:
        tags.update(("chaos", "transform"))
    if not tags:
        tags.add("utility")
    return sorted(tags)


def _infer_tier(name: str, family: str, limit_id: str, limit: int) -> str:
    low = name.lower()
    if limit_id == "AncientAugment" or family == "AbyssalEye":
        return "ancient"
    if low.startswith("lesser "):
        return "lesser"
    if low.startswith("greater "):
        return "greater"
    if low.startswith("perfect "):
        return "perfect"
    if family == "Rune":
        if any(tok in low for tok in ("ancient ", "farrul", "fenumus", "saqawal", "craiceann", "seske", "mannan", "carved ", "emergent ", "aldur", "cadigan", "astrid", "legacy of")):
            return "endgame"
        return "normal"
    if family == "SoulCore":
        if "thesis" in low:
            return "ancient"
        if low.startswith("soul core of "):
            return "normal"
        return "endgame"
    if family == "Idol":
        if low.startswith("idol of ") or low.startswith("carved "):
            return "endgame"
        return "normal"
    return "endgame" if limit == 1 else "normal"


def _fetch_lua(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "poe2-exalt-overlay-socketables-builder/1.0"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8")


def parse_mod_runes_lua(text: str) -> dict[str, dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {}
    cur_item: str | None = None
    cur_slot: str | None = None
    slot_data: dict[str, Any] | None = None
    # depth relative to slot block body: 0 = direct child of slot, >0 = nested subtable
    sub_depth = 0
    sub_name: str | None = None

    def _finalize_slot() -> None:
        nonlocal cur_slot, slot_data
        if cur_item is None or cur_slot is None or slot_data is None:
            return
        fam = str(slot_data.get("type") or "Rune").strip()
        if fam not in ("Rune", "SoulCore", "Idol", "AbyssalEye"):
            fam = "Rune"
        limit = int(slot_data.get("limit") or 0)
        limit_id = str(slot_data.get("limitId") or "").strip()
        mods = [m for m in slot_data.get("mods", []) if m]
        bonded = [m for m in slot_data.get("bonded", []) if m]
        if not mods and not bonded:
            cur_slot = None
            slot_data = None
            return
        tier = _infer_tier(cur_item, fam, limit_id, limit)
        entry = items.setdefault(cur_item, {"family": fam, "tier": tier, "slots": {}})
        # Bazı öğelerde bir slot daha belirgin limit_id/tier taşıyorsa güncelle
        if limit_id == "AncientAugment" and entry["tier"] != "ancient":
            entry["tier"] = "ancient"
        entry["slots"][cur_slot] = {
            "type": fam,
            "mods": mods,
            "bonded": bonded,
            "local_mod": bool(slot_data.get("localMod", False)),
            "limit": limit,
            "limit_id": limit_id,
            "socket_bound": bool(slot_data.get("isSocketBound", False)),
            "level_req": int(slot_data.get("levelReq") or 0),
            "tags": _infer_tags(mods),
        }
        cur_slot = None
        slot_data = None

    for raw_line in text.splitlines():
        m_top = _TOP_KEY_RE.match(raw_line)
        if m_top:
            _finalize_slot()
            cur_item = _unescape_lua_str(m_top.group(1)).strip()
            cur_slot = None
            slot_data = None
            sub_depth = 0
            sub_name = None
            continue

        if cur_item is None:
            continue

        if raw_line.startswith("\t},"):
            _finalize_slot()
            cur_item = None
            sub_depth = 0
            sub_name = None
            continue

        if sub_depth == 0:
            m_slot = _SLOT_KEY_RE.match(raw_line)
            if m_slot:
                _finalize_slot()
                cur_slot = _unescape_lua_str(m_slot.group(1)).strip().lower()
                slot_data = {"mods": [], "bonded": []}
                sub_depth = 0
                sub_name = None
                continue

        if cur_slot is None or slot_data is None:
            continue

        if sub_depth == 0 and raw_line.startswith("\t\t},"):
            _finalize_slot()
            continue

        s = raw_line.strip()
        if not s or s.startswith("--"):
            continue

        # Sub-table giriş/çıkış takibi (bonded, tradeHashes, statOrder, ...)
        opens = s.count("{")
        closes = s.count("}")

        if sub_depth == 0:
            if "=" in s and s.endswith("{"):
                key = s.split("=", 1)[0].strip()
                if opens > closes:
                    sub_depth = opens - closes
                    sub_name = key
                continue
            m_str = _STR_FIELD_RE.match(s)
            if m_str:
                slot_data[m_str.group(1)] = _unescape_lua_str(m_str.group(2))
                continue
            m_int = _INT_FIELD_RE.match(s)
            if m_int:
                slot_data[m_int.group(1)] = int(m_int.group(2))
                continue
            m_bool = _BOOL_FIELD_RE.match(s)
            if m_bool:
                slot_data[m_bool.group(1)] = m_bool.group(2) == "true"
                continue
            m_mod = _QUOTED_MOD_RE.match(s)
            if m_mod:
                slot_data["mods"].append(_unescape_lua_str(m_mod.group(1)).strip())
                continue
        else:
            # `bonded = { ... }` içindeki doğrudan string satırlarını yakala (statOrder hariç)
            if sub_name == "bonded" and sub_depth == 1:
                m_mod = _QUOTED_MOD_RE.match(s)
                if m_mod:
                    slot_data["bonded"].append(_unescape_lua_str(m_mod.group(1)).strip())
            sub_depth += opens - closes
            if sub_depth <= 0:
                sub_depth = 0
                sub_name = None

    _finalize_slot()
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build offline PoE 2 socketables.json from PoB2 ModRunes.lua")
    parser.add_argument("--lua-file", type=Path, default=None, help="Local ModRunes.lua path")
    parser.add_argument("--url", type=str, default=DEFAULT_LUA_URL, help="Remote ModRunes.lua URL")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH, help="Output socketables.json path")
    args = parser.parse_args(argv)

    if args.lua_file is not None:
        lua_text = args.lua_file.read_text(encoding="utf-8")
        source = str(args.lua_file)
    else:
        lua_text = _fetch_lua(args.url)
        source = args.url

    items = parse_mod_runes_lua(lua_text)
    fam_counts = Counter(v["family"] for v in items.values())
    print(f"Parsed {len(items)} socketables: {dict(fam_counts)}")

    for sample in ("Greater Iron Rune", "Soul Core of Ticaba", "Idol of Sirrius", "Amanamu's Gaze", "Breath of Aldur", "Farrul's Rune of the Hunt"):
        ent = items.get(sample)
        assert ent is not None, f"Missing expected socketable: {sample}"
        first_slot = next(iter(ent["slots"].items()))
        print(f"  {sample}: family={ent['family']} tier={ent['tier']} slot={first_slot[0]} -> {first_slot[1]}")

    assert len(items) >= 300, f"Too few socketables parsed: {len(items)}"
    assert set(fam_counts.keys()) == {"Rune", "SoulCore", "Idol", "AbyssalEye"}
    assert items["Greater Iron Rune"]["slots"]["weapon"]["local_mod"] is True
    assert items["Amanamu's Gaze"]["slots"]["body armour"]["limit_id"] == "AncientAugment"
    assert items["Breath of Aldur"]["slots"]["weapon"]["socket_bound"] is True
    assert len(items["Farrul's Rune of the Hunt"]["slots"]["weapon"]["mods"]) == 1
    assert len(items["Farrul's Rune of the Hunt"]["slots"]["weapon"]["bonded"]) == 1

    out_doc = {
        "version": "1.0",
        "source": source,
        "count": len(items),
        "items": {k: items[k] for k in sorted(items.keys())},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(out_doc, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    args.out.write_text(raw, encoding="utf-8")
    print(f"Wrote {args.out} ({len(raw.encode('utf-8')) / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
