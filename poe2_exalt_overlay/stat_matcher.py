"""PoE 2 mod eşleştirme ve resmi Trade2 sorgu üreticisi."""

from __future__ import annotations

import base64
import copy
import gzip
import json
import os
import re
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .config import get_cache_dir
from .i18n import t
from .models import ItemMod, ModOrigin, ParsedItem, TradeFilterRow
from .notable_passives import (
    ANOINTS_ENCHANT_STAT_ID,
    ANOINTS_EXPLICIT_STAT_ID,
    NotablePassive,
    get_notable_by_id,
    merge_live_notable_options,
    notables_as_trade_options,
    reset_notable_passives_cache,
    resolve_notable_from_text,
)
from .passive_tree_map import reset_passive_tree_map_cache
from .socketables import reset_socketables_cache

WEIGHTED_SPIRIT_STAT_ID = "weighted:spirit_total"
_EQUIPMENT_SPIRIT_ORIGINS = ("explicit", "implicit", "fractured", "desecrated", "enchant")

CATEGORIES: dict[str, str] = {
    "Gloves": "armour.gloves",
    "Boots": "armour.boots",
    "Helmets": "armour.helmet",
    "Body Armours": "armour.chest",
    "Shields": "armour.shield",
    "Foci": "armour.focus",
    "Bucklers": "armour.buckler",
    "Quivers": "armour.quiver",
    "Rings": "accessory.ring",
    "Amulets": "accessory.amulet",
    "Belts": "accessory.belt",
    "Jewel": "jewel",
    "Jewels": "jewel",
    "Bows": "weapon.bow",
    "Crossbows": "weapon.crossbow",
    "Wands": "weapon.wand",
    "Sceptres": "weapon.sceptre",
    "Staves": "weapon.staff",
    "Quarterstaves": "weapon.warstaff",
    "Claws": "weapon.claw",
    "Daggers": "weapon.dagger",
    "One Hand Swords": "weapon.onesword",
    "One Hand Axes": "weapon.oneaxe",
    "One Hand Maces": "weapon.onemace",
    "Spears": "weapon.spear",
    "Flails": "weapon.flail",
    "Two Hand Swords": "weapon.twosword",
    "Two Hand Axes": "weapon.twoaxe",
    "Two Hand Maces": "weapon.twomace",
    "Talismans": "weapon.talisman",
    "Traps": "weapon.trap",
    "Targes": "armour.shield",
    "Tower Shields": "armour.shield",
    "Crest Shields": "armour.shield",
    "Life Flasks": "flask.life",
    "Mana Flasks": "flask.mana",
    "Flasks": "flask",
    "Charms": "flask.charm",
    "Waystones": "map.waystone",
    "Maps": "map",
    "Precursor Tablets": "map.tablet",
    "Tablets": "map.tablet",
    "Tablet": "map.tablet",
    "Map Fragments": "map.fragment",
    "Pinnacle Keys": "map.fragment",
    "Relics": "sanctum.relic",
    "Sanctum Relics": "sanctum.relic",
    "Skill Gems": "gem.activegem",
    "Support Gems": "gem.supportgem",
    "Spirit Gems": "gem.spiritgem",
    "Uncut Skill Gems": "gem",
    "Uncut Support Gems": "gem",
    "Uncut Spirit Gems": "gem",
    "All Weapons": "weapon",
    "One Hand Weapons": "weapon.one",
    "One Hand Melee": "weapon.onemelee",
    "Two Hand Melee": "weapon.twomelee",
    "All Armour": "armour",
    "All Accessories": "accessory",
}

_EQUIPMENT_FILTER_ALIASES: dict[str, str] = {
    "armour": "ar",
    "evasion": "ev",
}

_VALID_EQUIPMENT_FILTERS: frozenset[str] = frozenset({
    "dps",
    "pdps",
    "edps",
    "crit",
    "aps",
    "damage",
    "ar",
    "ev",
    "es",
    "ward",
    "block",
    "spirit",
    "rune_sockets",
})

_INT_FILTER_KEYS: frozenset[str] = frozenset({
    "ar",
    "ev",
    "es",
    "ward",
    "ilvl",
    "quality",
    "gem_level",
    "rune_sockets",
})

_WEAPON_ONLY_LOCAL_KEYWORDS: tuple[str, ...] = (
    "increased physical damage",
    "adds # to # physical damage",
    "adds # to # fire damage",
    "adds # to # cold damage",
    "adds # to # lightning damage",
    "adds # to # chaos damage",
    "increased attack speed",
    "to critical hit chance",
    "to critical strike chance",
    "increased critical hit chance",
    "increased critical strike chance",
)

WEAPON_CLASSES = {
    "All Weapons", "One Hand Weapons", "One Hand Melee", "Two Hand Melee",
    "Bows", "Crossbows", "Wands", "Sceptres", "Staves", "Quarterstaves",
    "Claws", "Daggers", "One Hand Swords", "One Hand Axes", "One Hand Maces",
    "Spears", "Flails", "Two Hand Swords", "Two Hand Axes", "Two Hand Maces",
    "Talismans", "Traps",
}

ATTACK_WEAPON_CLASSES = WEAPON_CLASSES - {"Wands", "Sceptres", "Staves"}
ARMOUR_CLASSES = {"Gloves", "Boots", "Helmets", "Body Armours", "Shields", "Targes", "Tower Shields", "Crest Shields", "Foci", "Bucklers"}

_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")

_LOW_VALUE_PATTERNS = (
    "light radius",
    "thorns",
    "stun threshold",
    "stun recovery",
    "attribute requirements",
    "reduced attribute",
    "life on kill",
    "mana on kill",
)

_KEY_MOD_HINTS_BY_SLOT: dict[str, tuple[str, ...]] = {
    "armour.boots": ("movement speed", "maximum life", "energy shield", "resistance"),
    "armour.gloves": ("attack speed", "level of all", "critical", "maximum life", "adds ", "resistance"),
    "armour.helmet": ("level of all", "spirit", "critical", "rarity of items", "maximum life", "resistance"),
    "armour.chest": ("spirit", "maximum life", "resistance", "additional physical damage reduction"),
    "armour.shield": ("chance to block", "level of all", "maximum life", "resistance"),
    "armour.focus": ("level of all", "spell damage", "cast speed", "critical", "energy shield", "resistance"),
    "armour.quiver": ("level of all projectile", "attack speed", "bow skills", "damage with bow", "adds ", "critical", "projectile speed"),
    "accessory.amulet": ("level of all", "spirit", "maximum life", "maximum energy shield", "rarity", "attributes", "resistance"),
    "accessory.ring": ("adds ", "rarity", "maximum life", "maximum mana", "resistance", "cast speed", "attack speed", "attributes"),
    "accessory.belt": ("charm", "maximum life", "resistance", "flask"),
    "weapon": ("level of all", "additional arrow", "spell damage", "cast speed", "extra ", "spirit", "critical damage"),
}

_LOCAL_WEAPON_MODS = (
    "increased physical damage",
    "adds # to # physical damage",
    "adds # to # fire damage",
    "adds # to # cold damage",
    "adds # to # lightning damage",
    "adds # to # chaos damage",
    "increased attack speed",
    "to critical hit chance",
    "to critical strike chance",
)

_LOCAL_ARMOUR_MODS = (
    "increased armour",
    "increased evasion",
    "increased energy shield",
    "to armour",
    "to evasion rating",
    "to maximum energy shield",
    "increased armour and evasion",
    "increased armour and energy shield",
    "increased evasion and energy shield",
    "increased armour, evasion and energy shield",
    "to chance to block",
)


_INTRINSIC_NO_TRADE_SKILLS = frozenset({
    "grants skill: parry",
    "grants skill: raise shield",
    "grants skill: spear throw",
})

_ITEM_CLASS_TO_CATALOG_CATEGORY: dict[str, str] = {
    "Two Hand Swords": "Two Hand Sword",
    "One Hand Swords": "One Hand Sword",
    "Two Hand Axes": "Two Hand Axe",
    "One Hand Axes": "One Hand Axe",
    "Two Hand Maces": "Two Hand Mace",
    "One Hand Maces": "One Hand Mace",
    "Body Armours": "Body Armour",
    "Bows": "Bow",
    "Crossbows": "Crossbow",
    "Wands": "Wand",
    "Sceptres": "Sceptre",
    "Staves": "Staff",
    "Quarterstaves": "Warstaff",
    "Spears": "Spear",
    "Flails": "Flail",
    "Claws": "Claw",
    "Daggers": "Dagger",
    "Talismans": "Talisman",
    "Traps": "TrapTool",
    "Rings": "Ring",
    "Amulets": "Amulet",
    "Belts": "Belt",
    "Boots": "Boots",
    "Gloves": "Gloves",
    "Helmets": "Helmet",
    "Bucklers": "Buckler",
    "Targes": "Targe",
    "Shields": "Shield",
    "Tower Shields": "Shield",
    "Crest Shields": "Shield",
    "Foci": "Focus",
    "Quivers": "Quiver",
    "Life Flasks": "Flask",
    "Mana Flasks": "Flask",
    "Flasks": "Flask",
    "Charms": "Charm",
    "Jewels": "Jewel",
}

_MACRO_CLASS_CATALOG_CATEGORIES: dict[str, tuple[str, ...]] = {
    "All Weapons": (
        "Two Hand Sword", "One Hand Sword", "Two Hand Axe", "One Hand Axe",
        "Two Hand Mace", "One Hand Mace", "Bow", "Crossbow", "Spear",
        "Warstaff", "Staff", "Wand", "Sceptre", "Claw", "Dagger", "Flail", "Talisman", "TrapTool",
    ),
    "Two Hand Melee": ("Two Hand Sword", "Two Hand Axe", "Two Hand Mace", "Warstaff", "Talisman"),
    "One Hand Weapons": ("One Hand Sword", "One Hand Axe", "One Hand Mace", "Spear", "Wand", "Sceptre", "Dagger", "Claw", "Flail", "TrapTool"),
    "One Hand Melee": ("One Hand Sword", "One Hand Axe", "One Hand Mace", "Spear", "Dagger", "Claw", "Flail"),
    "All Armour": ("Helmet", "Body Armour", "Gloves", "Boots", "Shield", "Targe", "Buckler", "Focus"),
    "All Accessories": ("Amulet", "Ring", "Belt"),
}

_STAT_SEARCH_ALIASES: tuple[tuple[str, str], ...] = (
    ("attack speed", "saldırı hızı atış hızı attack speed 攻速"),
    ("physical damage", "fiziksel hasar fizik hasar physical damage 物理伤害"),
    ("elemental damage", "elemental hasar ateş buz yıldırım hasarı elemental damage 元素伤害"),
    ("fire damage", "ateş hasarı fire damage 火焰伤害"),
    ("cold damage", "soğuk buz hasarı cold damage 冰霜伤害"),
    ("lightning damage", "yıldırım şimşek hasarı lightning damage 闪电伤害"),
    ("chaos damage", "kaos hasarı chaos damage 混沌伤害"),
    ("maximum life", "maksimum can hayat yaşam max life maximum life 生命 最大生命"),
    ("elemental resistance", "elemental direnç toplam direnç ele res resistance 抗性 元素抗性"),
    ("fire resistance", "ateş direnci fire res fire resistance 火抗"),
    ("cold resistance", "soğuk buz direnci cold res cold resistance 冰抗"),
    ("lightning resistance", "yıldırım direnci lightning res lightning resistance 闪抗"),
    ("chaos resistance", "kaos direnci chaos res chaos resistance 混沌抗性"),
    ("movement speed", "hareket hızı koşma hızı movement speed move speed 移速"),
    ("critical", "kritik şansı kritik hasar crit critical 暴击"),
    ("spell damage", "büyü hasarı spell damage 法术伤害"),
    ("cast speed", "büyü hızı cast speed 施法速度"),
    ("level of all", "beceri seviyesi skill level level of all 技能等级"),
    ("spirit", "ruh spirit 精魂"),
    ("rarity", "nadirlik düşürme rarity magic find 稀有度"),
    ("charm", "tılsım charm 护符"),
    ("maximum mana", "maksimum mana mana 魔力"),
    ("energy shield", "enerji kalkanı energy shield 能量护盾"),
    ("armour", "zırh armour 护甲"),
    ("evasion", "kaçınma evasion 闪避"),
    ("attributes", "tüm özellikler nitelik attributes 属性"),
    ("strength", "güç str strength 力量"),
    ("dexterity", "çeviklik dex dexterity 敏捷"),
    ("intelligence", "zeka int intelligence 智慧"),
    ("accuracy", "isabet accuracy 命中"),
    ("leech", "can çalma emme leech 偷取"),
    ("block", "blok engelleme block 格挡"),
    ("flask", "şişe iksir flask 药剂"),
    ("socket", "soket yuva socket 插槽"),
    ("grants skill", "beceri verir yetenek skill 赋予技能"),
    ("requirement", "gereksinim gereksinimi azaltılmış requirement requirements reduced 需求 属性需求 降低需求"),
)


def _bundled_stats_path() -> Path:
    from .data_updater import resolve_data_file

    hot = resolve_data_file("core_stats.json")
    if hot is not None:
        return hot
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "poe2_exalt_overlay" / "data" / "core_stats.json"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "data" / "core_stats.json"


def _bundled_item_names_path() -> Path:
    from .data_updater import resolve_data_file

    hot = resolve_data_file("item_names.json")
    if hot is not None:
        return hot
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "poe2_exalt_overlay" / "data" / "item_names.json"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "data" / "item_names.json"


def normalize_mod_template(text: str) -> str:
    """Rakamları '#' ile değiştirerek mod şablonunu üretir."""
    t = _NUM_RE.sub("#", text.strip())
    t = re.sub(r"\s+", " ", t)
    return t


def _lookup_variants(template: str) -> list[str]:
    base = template.strip().lower()
    if base in _INTRINSIC_NO_TRADE_SKILLS:
        return [base]
    variants = [base]
    if base.startswith("+#"):
        variants.append(base[1:])
    elif base.startswith("#"):
        variants.append("+" + base)
    # Handle mid-sentence "+#" vs "#" (e.g. "Skills which Throw Traps have +1 Cooldown Use")
    if "+#" in base:
        stripped_plus = base.replace("+#", "#")
        if stripped_plus not in variants:
            variants.append(stripped_plus)
    elif "#" in base:
        with_plus = re.sub(r"(?<!\S)#", "+#", base)
        if with_plus not in variants:
            variants.append(with_plus)
    if base.startswith("grants skill: level # "):
        skill_name = base[len("grants skill: level # "):].strip()
        if skill_name:
            variants.append(f"grants skill: {skill_name}")
    elif base.startswith("grants skill:"):
        skill_name = base[len("grants skill:"):].strip()
        if skill_name and not skill_name.startswith("level # "):
            variants.append(f"grants skill: level # {skill_name}")
    return variants


def category_for(item_class: str) -> str | None:
    return CATEGORIES.get(item_class)


def default_match_count(enabled_stat_count: int) -> int:
    if enabled_stat_count <= 2:
        return enabled_stat_count
    if enabled_stat_count == 3:
        return 2
    return max(2, enabled_stat_count - 1)


def _round_min_val(val: float, ratio: float) -> float:
    if val <= 0:
        return val
    scaled = val * ratio
    if val >= 10:
        return float(int(scaled))
    if val <= 5 and float(int(val)) == val:
        return float(max(1, int(scaled)))
    return round(scaled, 1)


def _atomic_write_text(path: Path, text: str) -> None:
    """Dosyayı geçici dosya + os.replace ile atomik olarak yazar."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            fh.write(text)
            fh.flush()
        os.replace(tmp_path, path)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


_SUPPORTED_TRADE2_GROUPS: frozenset[str] = frozenset({
    "explicit",
    "pseudo",
    "implicit",
    "skill",
    "fractured",
    "desecrated",
    "rune",
    "enchant",
    "crafted",
    "sanctum",
})

_NON_LOCAL_SCOPE_MARKERS: tuple[str, ...] = (
    "from equipped",
    "while ",
    " on enemies",
    " to allies",
    " for minions",
    "minions have",
    "minions deal",
    " with ",
    " for ",
    " if ",
    " per ",
    " when ",
    " during ",
    " against ",
    " in map",
    " in your presence",
)

_ARMOUR_LOCAL_KEYWORDS: tuple[str, ...] = (
    "increased armour",
    "to armour",
    "increased evasion",
    "to evasion rating",
    "increased energy shield",
    "to maximum energy shield",
    "increased block chance",
    "to chance to block",
    "to block chance",
)

_POLARITY_SWAP_PAIRS: tuple[tuple[str, str], ...] = (
    (" increased ", " reduced "),
    (" more ", " less "),
    (" faster ", " slower "),
)


def _negate_counterpart_template(tmpl: str) -> str | None:
    """'increased/more/faster' şablonu için ters kutuplu ('reduced/less/slower') eşdeğeri üretir."""
    low = tmpl.lower()
    for pos, neg in _POLARITY_SWAP_PAIRS:
        if pos in low:
            idx = low.find(pos)
            return tmpl[:idx] + neg + tmpl[idx + len(pos):]
    return None


def _infer_scope_from_text(text: str) -> str:
    low = normalize_mod_template(text).strip().lower()
    if "(local)" in low:
        return "local"
    if "(global)" in low:
        return "global"
    if any(marker in low for marker in _NON_LOCAL_SCOPE_MARKERS):
        return "any"
    if any(kw in low for kw in _ARMOUR_LOCAL_KEYWORDS):
        return "armour"
    bare = low.lstrip("+").removeprefix("#% ").removeprefix("# ").strip()
    if bare in _WEAPON_ONLY_LOCAL_KEYWORDS or any(
        bare.startswith(kw) and bare == kw for kw in _WEAPON_ONLY_LOCAL_KEYWORDS
    ):
        return "weapon"
    return "any"


def _cast_filter_range(key: str, rng: dict[str, float]) -> dict[str, int | float]:
    if key in _INT_FILTER_KEYS:
        out: dict[str, int | float] = {}
        if "min" in rng:
            out["min"] = int(round(rng["min"]))
        if "max" in rng:
            out["max"] = int(round(rng["max"]))
        return out
    return dict(rng)


class StatMatcher:
    """PoE 2 mod satırlarını Trade2 stat ID'lerine eşler ve sorgu JSON'u oluşturur."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        self.cache_dir = cache_dir or get_cache_dir()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # template_lower -> list of entry dicts {ids, scope, negate, value, ref}
        self._index: dict[str, list[dict[str, Any]]] = {}
        self._catalog_entries: list[dict[str, Any]] = []
        self._catalog_class_cache: dict[str, list[dict[str, Any]]] = {}
        self._stat_options: dict[str, list[dict[str, Any]]] = {}
        self._base_items: dict[str, str] = {}
        self._unique_items: dict[str, str] = {}
        self._base_lower: dict[str, str] = {}
        self._unique_lower: dict[str, str] = {}
        self._load_bundled_catalog()
        self._load_item_names_catalog()

    def reload_data_catalogs(self) -> None:
        """Sıcak veri paketi güncellemesi veya geri dönüşü sonrası katalogları temizleyip yeniden yükler."""
        reset_notable_passives_cache()
        reset_passive_tree_map_cache()
        reset_socketables_cache()
        with self._lock:
            self._index = {}
            self._catalog_entries = []
            self._catalog_class_cache.clear()
            self._stat_options = {}
            self._base_items = {}
            self._unique_items = {}
            self._base_lower = {}
            self._unique_lower = {}
            self._load_bundled_catalog()
            self._load_item_names_catalog()

    def _load_item_names_catalog(self) -> None:
        path = _bundled_item_names_path()
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return
        bases = data.get("bases")
        if isinstance(bases, dict):
            self._base_items = {str(k): str(v) for k, v in bases.items() if k}
            self._base_lower = {k.lower(): k for k in self._base_items}
        uniques = data.get("uniques")
        if isinstance(uniques, dict):
            self._unique_items = {str(k): str(v) for k, v in uniques.items() if k}
            self._unique_lower = {k.lower(): k for k in self._unique_items}

    def all_item_names(self) -> list[str]:
        return sorted(set(self._base_items.keys()) | set(self._unique_items.keys()))

    def resolve_item_name_query(self, raw_query: str, fallback_base_type: str = "") -> tuple[str, str]:
        q = raw_query.strip()
        if not q:
            return "", ""
        ql = q.lower()
        if ql in self._unique_lower:
            return "unique", self._unique_lower[ql]
        if ql in self._base_lower:
            return "base", self._base_lower[ql]
        for prefix in ("superior ", "exceptional "):
            if ql.startswith(prefix):
                stripped = ql[len(prefix):].strip()
                if stripped in self._base_lower:
                    return "base", self._base_lower[stripped]
        fb = fallback_base_type.strip()
        if fb and fb.lower() == ql:
            return "base", fb
        return "term", q

    def find_unique_in_text(self, raw_query: str) -> str:
        """'Painter's Servant Runemastered Torn Gloves' gibi tam isim içinden bilinen Unique adını çıkarır."""
        unique_name, _base_name = self.extract_unique_and_base(raw_query)
        return unique_name

    def extract_unique_and_base(self, raw_query: str) -> tuple[str, str]:
        """Tam eşya adından hem Unique adını hem varsa taban eşya adını (örn. Runemastered Torn Gloves) çıkarır."""
        q_clean = " ".join(raw_query.strip().lower().replace("’", "'").split())
        if not q_clean:
            return "", ""
        if q_clean in self._unique_lower:
            return self._unique_lower[q_clean], ""
        # En uzun eşleşen Unique adını seç (yanlış kısa alt-string eşleşmesini önler)
        best_u = ""
        best_span: tuple[int, int] | None = None
        for u_low in self._unique_lower:
            if len(u_low) < 4:
                continue
            pat = r"(?<![a-z0-9'])" + re.escape(u_low) + r"(?![a-z0-9'])"
            m = re.search(pat, q_clean)
            if m and len(u_low) > len(best_u):
                best_u = u_low
                best_span = m.span()
        if not best_u or best_span is None:
            return "", ""
        unique_name = self._unique_lower[best_u]
        rem = (q_clean[:best_span[0]] + " " + q_clean[best_span[1]:]).strip(" ()-–—·,")
        rem = " ".join(rem.split())
        if not rem:
            return unique_name, ""
        if rem in self._base_lower:
            return unique_name, self._base_lower[rem]
        best_b = ""
        for b_low in self._base_lower:
            if len(b_low) < 4:
                continue
            pat = r"(?<![a-z0-9'])" + re.escape(b_low) + r"(?![a-z0-9'])"
            if re.search(pat, rem) and len(b_low) > len(best_b):
                best_b = b_low
        return unique_name, (self._base_lower[best_b] if best_b else "")

    def build_market_trade_query(
        self,
        raw_query: str,
        quote: Any | None = None,
        *,
        instant_only: bool = False,
    ) -> dict[str, Any]:
        """Piyasa Gezgini'ndeki herhangi bir eşya için Trade2 canlı satış sorgusu üretir."""
        status_opt = "securable" if instant_only else "available"
        q_obj: dict[str, Any] = {
            "status": {"option": status_opt},
            "stats": [{"type": "and", "filters": []}],
        }
        q_clean = (raw_query or "").strip()

        if quote is not None:
            q_name = str(getattr(quote, "name", "") or "").strip()
            q_base = str(getattr(quote, "base_type", "") or "").strip()
            q_cat = str(getattr(quote, "category", "") or "").strip()
            q_var = str(getattr(quote, "variant", "") or "").strip().lower()
            if q_cat.startswith("Unique") and q_name:
                q_obj["name"] = q_name
                if q_base and q_base.lower() != q_name.lower():
                    q_obj["type"] = q_base
                q_obj["filters"] = {"type_filters": {"filters": {"rarity": {"option": "unique"}}}}
            elif q_name:
                q_obj["type"] = q_name
                if q_cat == "PrecursorTablets" and q_var in ("normal", "magic", "rare"):
                    q_obj["filters"] = {"type_filters": {"filters": {"rarity": {"option": q_var}}}}
        elif q_clean:
            kind, canonical = self.resolve_item_name_query(q_clean)
            if kind == "unique":
                q_obj["name"] = canonical
                q_obj["filters"] = {"type_filters": {"filters": {"rarity": {"option": "unique"}}}}
            elif kind == "base":
                q_obj["type"] = canonical
            else:
                embedded_unique, embedded_base = self.extract_unique_and_base(q_clean)
                if embedded_unique:
                    q_obj["name"] = embedded_unique
                    if embedded_base and embedded_base.lower() != embedded_unique.lower():
                        q_obj["type"] = embedded_base
                    q_obj["filters"] = {"type_filters": {"filters": {"rarity": {"option": "unique"}}}}
                else:
                    q_obj["term"] = q_clean

        return {
            "query": q_obj,
            "sort": {"price": "asc"},
        }

    def suggest_base_names_for_item(self, item: ParsedItem) -> list[str]:
        suggestions: list[str] = []
        seen: set[str] = set()

        def _add(name: str) -> None:
            clean = name.strip()
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                suggestions.append(clean)

        if item.base_type:
            _add(item.base_type)

        has_parry = any(
            m.clean_text.strip().lower() == "grants skill: parry"
            for m in item.mods
        )
        if item.item_class == "Two Hand Swords" and has_parry:
            _add("Flourished Longsword")
            _add("Balanced Longsword")

        for base_name in self.suggest_base_names_for_class(item.item_class):
            _add(base_name)
        return suggestions

    def suggest_base_names_for_class(self, item_class: str) -> list[str]:
        """Seçilen slot / sınıf (veya makro kategori) için uyumlu taban eşya isimlerini döndürür."""
        cls = item_class.strip()
        if not cls:
            return []
        cats: set[str] = set()
        single_cat = _ITEM_CLASS_TO_CATALOG_CATEGORY.get(cls)
        if single_cat:
            cats.add(single_cat)
        for mc in _MACRO_CLASS_CATALOG_CATEGORIES.get(cls, ()):
            cats.add(mc)
        if not cats:
            return []
        if cls == "Life Flasks":
            return sorted(
                b for b, c in self._base_items.items()
                if c in cats and "mana" not in b.lower()
            )
        if cls == "Mana Flasks":
            return sorted(
                b for b, c in self._base_items.items()
                if c in cats and "mana" in b.lower()
            )
        return sorted(b for b, c in self._base_items.items() if c in cats)

    def suggest_unique_names_for_class(self, item_class: str) -> list[str]:
        """Seçilen slot / sınıf (veya makro kategori) için uyumlu eşsiz (Unique) eşya isimlerini döndürür."""
        cls = item_class.strip()
        if not cls:
            return sorted(self._unique_items.keys())
        cats: set[str] = set()
        single_cat = _ITEM_CLASS_TO_CATALOG_CATEGORY.get(cls)
        if single_cat:
            cats.add(single_cat)
        for mc in _MACRO_CLASS_CATALOG_CATEGORIES.get(cls, ()):
            cats.add(mc)
        if not cats:
            return []
        base_cat_lower = {k.lower(): v for k, v in self._base_items.items()}
        out: list[str] = []
        for u_name, base_name in self._unique_items.items():
            b_cat = self._base_items.get(base_name) or base_cat_lower.get(base_name.lower(), "")
            if b_cat in cats:
                out.append(u_name)
        return sorted(out)

    def _register_entry(
        self,
        matcher_str: str,
        ids: dict[str, str],
        scope: str = "any",
        negate: bool = False,
        fixed_value: float | None = None,
        ref: str = "",
        entry_id: str = "",
    ) -> None:
        for key in _lookup_variants(matcher_str):
            bucket = self._index.setdefault(key, [])
            bucket.append({
                "id": entry_id,
                "ids": ids,
                "scope": scope,
                "negate": negate,
                "fixed_value": fixed_value,
                "ref": ref or matcher_str,
            })

    def _load_bundled_catalog(self) -> None:
        path = _bundled_stats_path()
        if not path.exists():
            return
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return
        self._catalog_entries = []
        self._catalog_class_cache.clear()
        for entry in entries:
            ids = entry.get("ids") or {}
            scope = entry.get("scope") or "any"
            ref = entry.get("ref") or ""
            entry_id = str(entry.get("id") or "")
            if ids and ref:
                first_neg = False
                first_val: float | None = None
                matchers = entry.get("matchers") or []
                if matchers and isinstance(matchers[0], dict):
                    first_neg = bool(matchers[0].get("negate", False))
                    if matchers[0].get("value") is not None:
                        try:
                            first_val = float(matchers[0]["value"])
                        except (TypeError, ValueError):
                            first_val = None
                self._catalog_entries.append({
                    "id": entry_id,
                    "ref": ref,
                    "ids": dict(ids),
                    "scope": scope,
                    "negate": first_neg,
                    "fixed_value": first_val,
                })
            for m in entry.get("matchers") or []:
                m_str = m.get("string")
                if m_str:
                    self._register_entry(
                        m_str,
                        ids=ids,
                        scope=scope,
                        negate=bool(m.get("negate", False)),
                        fixed_value=float(m["value"]) if m.get("value") is not None else None,
                        ref=ref,
                        entry_id=entry_id,
                    )

    def refresh_from_trade2_api(self, http_client: httpx.Client | None = None) -> bool:
        """Mümkünse /api/trade2/data/stats verisini çekip 24 saat önbellekler."""
        cache_file = self.cache_dir / "trade2_stats.json"
        now = time.time()
        payload: dict[str, Any] | None = None

        if cache_file.exists():
            try:
                wrapper = json.loads(cache_file.read_text(encoding="utf-8"))
                if (now - float(wrapper.get("fetched_at", 0))) < 86400 and isinstance(wrapper.get("payload"), dict):
                    payload = wrapper["payload"]
            except Exception:
                payload = None

        if payload is None and http_client is not None:
            try:
                resp = http_client.get("https://pathofexile2.com/api/trade/data/stats", timeout=8.0)
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict):
                        payload = data
                        try:
                            _atomic_write_text(cache_file, json.dumps({"fetched_at": now, "payload": payload}))
                        except OSError:
                            pass
            except Exception:
                pass

        if not payload or not isinstance(payload.get("result"), list):
            return False

        with self._lock:
            existing_by_sid: dict[str, dict[str, Any]] = {}
            suffix_candidates: dict[str, list[dict[str, Any]]] = {}
            existing_refs: set[str] = set()
            for entry in self._catalog_entries:
                ref_low = str(entry.get("ref") or "").lower()
                if ref_low:
                    existing_refs.add(ref_low)
                for val_sid in (entry.get("ids") or {}).values():
                    sid_s = str(val_sid)
                    if sid_s:
                        existing_by_sid[sid_s] = entry
                        if "." in sid_s:
                            sfx = sid_s.split(".", 1)[1]
                            suffix_candidates.setdefault(sfx, []).append(entry)
            existing_by_unique_suffix: dict[str, dict[str, Any]] = {
                sfx: lst[0]
                for sfx, lst in suffix_candidates.items()
                if len({id(e) for e in lst}) == 1
            }

            existing_index_sids: set[tuple[str, str, str]] = set()
            for idx_key, bucket in self._index.items():
                for cand in bucket:
                    for cg, csid in (cand.get("ids") or {}).items():
                        existing_index_sids.add((idx_key, str(cg), str(csid)))

            api_templates_lower: set[str] = set()
            parsed_entries: list[tuple[str, str, str, str, list[dict[str, Any]]]] = []
            for group in payload["result"]:
                if not isinstance(group, dict):
                    continue
                g_id = str(group.get("id") or "explicit")
                if g_id not in _SUPPORTED_TRADE2_GROUPS:
                    continue
                for st in group.get("entries") or []:
                    if not isinstance(st, dict):
                        continue
                    text = st.get("text")
                    sid = st.get("id")
                    if not text or not sid:
                        continue
                    tmpl = normalize_mod_template(text)
                    api_templates_lower.add(tmpl.lower())
                    opt_obj = st.get("option")
                    opt_list: list[dict[str, Any]] = []
                    if isinstance(opt_obj, dict) and isinstance(opt_obj.get("options"), list):
                        for o_ent in opt_obj["options"]:
                            if isinstance(o_ent, dict) and o_ent.get("id") is not None and o_ent.get("text"):
                                try:
                                    opt_list.append({"id": int(o_ent["id"]), "text": str(o_ent["text"])})
                                except (ValueError, TypeError):
                                    continue
                    parsed_entries.append((g_id, str(sid), str(text), tmpl, opt_list))

            for g_id, sid, text, tmpl, opt_list in parsed_entries:
                if opt_list:
                    self._stat_options[sid] = opt_list
                    if sid.endswith(".stat_2954116742"):
                        merge_live_notable_options(opt_list)
                matched_entry = existing_by_sid.get(sid)
                if matched_entry is None and "." in sid:
                    matched_entry = existing_by_unique_suffix.get(sid.split(".", 1)[1])

                if matched_entry is not None:
                    entry_id = str(matched_entry.get("id") or sid)
                    scope = str(matched_entry.get("scope") or _infer_scope_from_text(text))
                    if g_id not in (matched_entry.get("ids") or {}):
                        matched_entry.setdefault("ids", {})[g_id] = sid
                        existing_by_sid[sid] = matched_entry
                else:
                    entry_id = sid
                    scope = _infer_scope_from_text(text)

                primary_variants = _lookup_variants(tmpl)
                if not any((vk, g_id, sid) in existing_index_sids for vk in primary_variants):
                    self._register_entry(
                        tmpl,
                        ids={g_id: sid},
                        scope=scope,
                        negate=False,
                        ref=text,
                        entry_id=entry_id,
                    )
                    for vk in primary_variants:
                        existing_index_sids.add((vk, g_id, sid))

                neg_tmpl = _negate_counterpart_template(tmpl)
                if neg_tmpl and neg_tmpl.lower() not in api_templates_lower:
                    neg_variants = _lookup_variants(neg_tmpl)
                    if not any((vk, g_id, sid) in existing_index_sids for vk in neg_variants):
                        self._register_entry(
                            neg_tmpl,
                            ids={g_id: sid},
                            scope=scope,
                            negate=True,
                            ref=text,
                            entry_id=entry_id,
                        )
                        for vk in neg_variants:
                            existing_index_sids.add((vk, g_id, sid))

                allow_dup_option_sid = bool(opt_list) and sid not in existing_by_sid
                if allow_dup_option_sid or (sid not in existing_by_sid and text.lower() not in existing_refs):
                    new_entry = {
                        "id": entry_id,
                        "ref": text,
                        "ids": {g_id: sid},
                        "scope": scope,
                        "negate": False,
                        "fixed_value": None,
                        "has_options": bool(opt_list),
                    }
                    self._catalog_entries.append(new_entry)
                    existing_by_sid[sid] = new_entry
                    existing_refs.add(text.lower())
            self._catalog_class_cache.clear()
        return True

    def get_stat_options(self, stat_id: str) -> list[dict[str, Any]]:
        sid = str(stat_id or "").strip()
        if not sid:
            return []
        with self._lock:
            cached = self._stat_options.get(sid)
            if cached:
                return list(cached)
        if sid in (ANOINTS_ENCHANT_STAT_ID, ANOINTS_EXPLICIT_STAT_ID) or sid.endswith(".stat_2954116742"):
            return notables_as_trade_options()
        return []

    def resolve_notable_option(self, text: str) -> NotablePassive | None:
        return resolve_notable_from_text(text)

    def option_label(self, stat_id: str, option_id: int) -> str:
        sid = str(stat_id or "").strip()
        try:
            oid = int(option_id)
        except (ValueError, TypeError):
            return str(option_id)
        if sid in (ANOINTS_ENCHANT_STAT_ID, ANOINTS_EXPLICIT_STAT_ID) or sid.endswith(".stat_2954116742"):
            nb = get_notable_by_id(oid)
            if nb is not None:
                return nb.name
        for opt in self.get_stat_options(sid):
            if int(opt.get("id", -1)) == oid:
                return str(opt.get("text") or oid)
        return str(oid)

    def catalog_entries_for_class(self, item_class: str = "") -> list[dict[str, Any]]:
        """Affix / Stat seçici için eşya sınıfına uygun scope'lu, TR/EN/ZH aranabilir mod listesi üretir."""
        cls = item_class.strip()
        with self._lock:
            if cls in self._catalog_class_cache:
                return list(self._catalog_class_cache[cls])
            catalog_snapshot = list(self._catalog_entries)

        is_weapon = cls in WEAPON_CLASSES
        is_armour = cls in ARMOUR_CLASSES or cls == "All Armour"
        best_by_ref: dict[str, tuple[tuple[int, int, int], dict[str, Any]]] = {}

        _HIGH_PRI_KEYWORDS = (
            "#% increased physical damage",
            "adds # to # physical damage",
            "#% increased attack speed",
            "# to maximum life",
            "#% total elemental resistance",
            "#% increased movement speed",
            "# to spirit",
            "# total to spirit",
            "# total to intelligence",
            "# total to strength",
            "# total to dexterity",
            "allocates #",
            "# to level of all",
            "#% to critical",
            "#% increased spell damage",
            "#% increased cast speed",
            "#% increased rarity",
            "# to all attributes",
            "#% to chaos resistance",
            "# to maximum energy shield",
            "# to armour",
            "# to evasion",
        )

        for entry in catalog_snapshot:
            entry_id = str(entry.get("id") or "")
            ref = str(entry.get("ref") or "").strip().replace("\n", " ")
            ids = entry.get("ids") or {}
            scope = str(entry.get("scope") or "any")
            has_options = bool(entry.get("has_options", False))
            if not ref or not ids:
                continue
            ref_low = ref.lower()
            if entry_id.startswith("dummy_") or "dnt-unused" in ref_low:
                continue

            # Silah seçiliyken zırh local modlarını veya tam tersini ele (Belts için Charm Slot istisnası)
            if cls:
                if is_weapon and scope == "armour":
                    continue
                if not is_weapon and scope == "weapon":
                    continue
                if (not is_weapon and not is_armour) and scope == "local":
                    if not (cls == "Belts" and "charm slot" in ref_low):
                        continue
                if is_armour and not is_weapon and scope == "local":
                    norm_ref_low = normalize_mod_template(ref_low).lstrip("+")
                    if any(kw in norm_ref_low for kw in _WEAPON_ONLY_LOCAL_KEYWORDS):
                        continue

            if "pseudo" in ids and len(ids) == 1:
                stat_id = str(ids["pseudo"])
                tag = "PSD"
                id_score = 4
            elif "explicit" in ids:
                stat_id = str(ids["explicit"])
                tag = "LCL" if scope in ("local", "weapon", "armour") else "MOD"
                id_score = 5
            elif "pseudo" in ids:
                stat_id = str(ids["pseudo"])
                tag = "PSD"
                id_score = 4
            elif "implicit" in ids:
                stat_id = str(ids["implicit"])
                tag = "IMP"
                id_score = 3
            elif "skill" in ids:
                stat_id = str(ids["skill"])
                tag = "SKILL"
                id_score = 2
            else:
                first_k = next(iter(ids.keys()))
                stat_id = str(ids[first_k])
                tag = {
                    "fractured": "FRAC",
                    "desecrated": "DES",
                    "rune": "RUNE",
                    "enchant": "ENC",
                    "crafted": "CRFT",
                    "sanctum": "SANCT",
                }.get(first_k, "MOD")
                id_score = 1

            # Class-aware collision tie-breaker (fixes # to Spirit, Spell More Damage, Mana on Kill, etc.)
            context_score = 0
            eid_low = entry_id.lower()
            if eid_low == "base_spirit_from_equipment" or stat_id.endswith(".stat_3981240776"):
                context_score = 5
            elif eid_low == "base_spirit" or stat_id.endswith(".stat_2704225257"):
                context_score = -5
            elif eid_low == "foci_mod_all_spell_damage_+%_final" or eid_low.startswith("foci_mod_"):
                context_score = 4 if cls == "Foci" else -3
            elif eid_low.startswith("wand_mod_"):
                context_score = 4 if cls == "Wands" else -3
            elif eid_low.startswith("staff_mod_"):
                context_score = 4 if cls == "Staves" else -3
            elif eid_low == "local_spirit_+%":
                context_score = 4 if cls == "Sceptres" else -3
            elif eid_low == "spirit_+%":
                context_score = 4 if cls != "Sceptres" else -2
            elif eid_low == "recover_%_maximum_mana_on_kill":
                context_score = 4 if cls == "Shields" else -2
            elif eid_low == "maximum_mana_%_gained_on_kill":
                context_score = 4 if cls != "Shields" else -2
            elif eid_low == "base_all_attributes":
                context_score = 4 if is_weapon else -3
            elif eid_low == "additional_all_attributes":
                context_score = 4 if not is_weapon else -2
            elif eid_low == "local_charm_slots":
                context_score = 4 if cls == "Belts" else 1
            elif eid_low == "local_additional_charm_slots":
                context_score = -2

            if scope == "weapon":
                scope_score = 10 if is_weapon else -5
            elif scope == "armour":
                scope_score = 10 if is_armour else -5
            elif scope == "local":
                scope_score = 8 if (is_weapon or is_armour or (cls == "Belts" and "charm slot" in ref_low)) else -4
            elif scope == "global":
                scope_score = 7 if (not is_weapon and not is_armour) else 2
            else:
                scope_score = 4

            # Keep explicit.stat_2954116742 (Jewels) separate from enchant.stat_2954116742 (Amulets)
            ref_key = ref.lower().lstrip("+")
            if ref_key == "allocates #":
                continue  # Injected explicitly below with accurate class-scoped stat_id and option metadata

            rank_tuple = (scope_score * 10 + id_score, context_score, len(ids))
            prev = best_by_ref.get(ref_key)
            if prev is not None and prev[0] >= rank_tuple:
                continue

            aliases: list[str] = []
            for kw, alias_txt in _STAT_SEARCH_ALIASES:
                if kw in ref_key:
                    aliases.append(alias_txt)
            if tag == "PSD":
                aliases.append("pseudo toplam")
            elif tag == "LCL":
                aliases.append("local yerel")

            display = f"[{tag}] {ref}"
            search_blob = f"{display} {' '.join(aliases)} {stat_id}".lower()
            pri = 2
            if any(hp in ref_key for hp in _HIGH_PRI_KEYWORDS):
                pri = 0
            elif tag in ("PSD", "LCL", "MOD"):
                pri = 1

            rec = {
                "ref": ref,
                "stat_id": stat_id,
                "tag": tag,
                "scope": scope,
                "display": display,
                "search_text": search_blob,
                "invert": bool(entry.get("negate", False)),
                "fixed_value": entry.get("fixed_value"),
                "has_value": ("#" in ref) and (entry.get("fixed_value") is None) and (not has_options),
                "has_options": has_options,
                "_pri": pri,
                "_sub": 1,
            }
            best_by_ref[ref_key] = (rank_tuple, rec)

            # In PoE 2 Trade2, stats like "#% reduced Attribute Requirements" are stored as
            # "#% increased Attribute Requirements" with negative values. Expose an intuitive
            # inverted companion entry so players can search "reduced attribute" and enter Min=35.
            if (
                not rec["invert"]
                and " increased " in ref_key
                and (
                    "attribute requirements" in ref_key
                    or "strength requirement" in ref_key
                    or "dexterity requirement" in ref_key
                    or "intelligence requirement" in ref_key
                    or "duration on you" in ref_key
                )
            ):
                inv_ref = re.sub(r"\bincreased\b", "reduced", ref, count=1, flags=re.I)
                inv_key = inv_ref.lower().lstrip("+")
                if inv_key not in best_by_ref:
                    inv_display = f"[{tag}] {inv_ref}"
                    inv_blob = f"{inv_display} {ref_key} {' '.join(aliases)} {stat_id} reduced azaltılmış düşürülmüş 降低".lower()
                    best_by_ref[inv_key] = (
                        (rank_tuple[0] + 1, rank_tuple[1], rank_tuple[2]),
                        {
                            "ref": inv_ref,
                            "stat_id": stat_id,
                            "tag": tag,
                            "scope": scope,
                            "display": inv_display,
                            "search_text": inv_blob,
                            "invert": True,
                            "fixed_value": entry.get("fixed_value"),
                            "has_value": ("#" in inv_ref) and (entry.get("fixed_value") is None),
                            "has_options": False,
                            "_pri": pri,
                            "_sub": 0,
                        },
                    )

        # Synthetic weighted total Spirit (Explicit + Implicit + Fractured + Desecrated + Enchant)
        if cls in ("", "Amulets", "Body Armours", "Sceptres", "All Accessories", "All Armour"):
            best_by_ref["__weighted_spirit_total__"] = (
                (999, 999, 999),
                {
                    "ref": "+# total to Spirit (Explicit + Implicit)",
                    "stat_id": WEIGHTED_SPIRIT_STAT_ID,
                    "tag": "PSD",
                    "scope": "global",
                    "display": "[PSD] +# total to Spirit (Explicit + Implicit)",
                    "search_text": "[psd] +# total to spirit (explicit + implicit) ruh spirit toplam pseudo weighted:spirit_total 精魂",
                    "invert": False,
                    "fixed_value": None,
                    "has_value": True,
                    "has_options": False,
                    "_pri": 0,
                    "_sub": 0,
                },
            )

        # Option-based Allocates # (Amulet Instilling / Megalomaniac Jewel)
        if cls in ("", "Amulets", "All Accessories"):
            best_by_ref["__anoint_enchant__"] = (
                (998, 998, 998),
                {
                    "ref": "Allocates #",
                    "stat_id": ANOINTS_ENCHANT_STAT_ID,
                    "tag": "ENC",
                    "scope": "global",
                    "display": "[ENC] Allocates #",
                    "search_text": f"[enc] allocates # anoint notable pasif kolye dağıtır instilled efsun 涂油 {ANOINTS_ENCHANT_STAT_ID}",
                    "invert": False,
                    "fixed_value": None,
                    "has_value": False,
                    "has_options": True,
                    "_pri": 0,
                    "_sub": 0,
                },
            )
        if cls in ("", "Jewels"):
            best_by_ref["__anoint_jewel__"] = (
                (997, 997, 997),
                {
                    "ref": "Allocates # (Jewel)",
                    "stat_id": ANOINTS_EXPLICIT_STAT_ID,
                    "tag": "MOD",
                    "scope": "global",
                    "display": "[MOD] Allocates # (Jewel)",
                    "search_text": f"[mod] allocates # jewel megalomaniac notable pasif dağıtır {ANOINTS_EXPLICIT_STAT_ID}",
                    "invert": False,
                    "fixed_value": None,
                    "has_value": False,
                    "has_options": True,
                    "_pri": 0,
                    "_sub": 1,
                },
            )

        items = [pair[1] for pair in best_by_ref.values()]
        items.sort(key=lambda d: (d["_pri"], d["_sub"], d["ref"].lower()))
        for d in items:
            d.pop("_pri", None)
            d.pop("_sub", None)
        with self._lock:
            self._catalog_class_cache[cls] = items
            return list(items)

    def match_mod(self, mod: ItemMod, item_class: str) -> tuple[str | None, bool, float | None]:
        """Mod satırını uygun Trade2 stat ID'lerine eşler -> (stat_id, invert, fixed_value)."""
        tmpl = normalize_mod_template(mod.clean_text)
        if tmpl.strip().lower() in _INTRINSIC_NO_TRADE_SKILLS:
            return None, False, None
        candidates: list[dict[str, Any]] = []
        with self._lock:
            for key in _lookup_variants(tmpl):
                candidates.extend(self._index.get(key, []))

        if not candidates:
            return None, False, None

        is_weapon = item_class in WEAPON_CLASSES
        is_armour = item_class in ARMOUR_CLASSES
        cls_lower = (item_class or "").strip().lower()
        is_map_like = (
            item_class in ("Waystones", "Precursor Tablets", "Tablets", "Maps", "Map")
            or "waystone" in cls_lower
            or "tablet" in cls_lower
            or cls_lower in ("map", "maps")
        )
        origin_key = mod.origin.value
        is_granted_skill = mod.clean_text.strip().lower().startswith("grants skill:")

        def _score(cand: dict[str, Any]) -> tuple[int, int, int, int]:
            scope = cand.get("scope", "any")
            ids = cand.get("ids", {})
            cand_id = str(cand.get("id") or "").strip().lower()
            ref_lower = str(cand.get("ref") or "").strip().lower()

            context_score = 0
            if cand_id.startswith("dummy_"):
                context_score = -2
            elif (
                cand_id.startswith("map_")
                or cand_id.startswith("maps_")
                or " in map" in ref_lower
                or ref_lower.startswith("map contains ")
            ):
                context_score = 2 if is_map_like else -2
            elif cand_id.startswith("foci_mod_"):
                context_score = 2 if item_class == "Foci" else -1
            elif cand_id.startswith("wand_mod_"):
                context_score = 2 if item_class == "Wands" else -1
            elif cand_id.startswith("staff_mod_"):
                context_score = 2 if item_class == "Staves" else -1

            scope_score = 0
            if is_weapon:
                if scope in ("weapon", "local"):
                    scope_score = 3
                elif scope == "any":
                    scope_score = 2
                elif scope == "global":
                    scope_score = 1
            elif is_armour:
                if scope in ("armour", "local"):
                    scope_score = 3
                elif scope == "any":
                    scope_score = 2
                elif scope == "global":
                    scope_score = 1
            else:
                if scope in ("global", "any"):
                    scope_score = 3
                else:
                    scope_score = 0

            if is_granted_skill and "skill" in ids:
                origin_score = 3
            elif origin_key in ids:
                origin_score = 2
            elif "explicit" in ids:
                origin_score = 1
            else:
                origin_score = 0
            return (context_score, scope_score, origin_score, len(ids))

        best = max(candidates, key=_score)
        ids = best["ids"]
        if is_granted_skill and "skill" in ids:
            stat_id = ids["skill"]
        else:
            stat_id = ids.get(origin_key) or ids.get("explicit") or next(iter(ids.values()), None)
        return stat_id, bool(best.get("negate")), best.get("fixed_value")

    def build_filter_rows(
        self,
        item: ParsedItem,
        min_roll_ratio: float = 0.85,
    ) -> list[TradeFilterRow]:
        """Eşya için etkileşimli Trade2 filtre satırlarını oluşturur."""
        rows: list[TradeFilterRow] = []
        category = category_for(item.item_class)
        is_unique = item.rarity == "Unique" and bool(item.name) and not item.unidentified
        is_normal = item.rarity == "Normal"
        is_gem = (
            item.rarity == "Gem"
            or "Gem" in item.item_class
            or "uncut" in (item.base_type or "").lower()
        )

        # 1. Silah DPS / Saldırı filtreleri
        if item.weapon:
            w = item.weapon
            if w.total_dps_q20 > 0 and item.item_class in ATTACK_WEAPON_CLASSES:
                if w.phys_dps > 0 and w.ele_dps > 0:
                    rows.append(
                        TradeFilterRow(
                            label=t("stat.dps_q20", val=w.total_dps_q20) + (t("stat.raw_dps", val=w.total_dps) if item.quality < 20 else ""),
                            filter_kind="dps",
                            value=w.total_dps_q20,
                            min_val=_round_min_val(w.total_dps_q20, 0.90),
                            enabled=not is_unique,
                            origin_tag="DPS",
                            is_key_mod=True,
                        )
                    )
                elif w.phys_dps >= w.ele_dps and w.phys_dps > 0:
                    rows.append(
                        TradeFilterRow(
                            label=t("stat.pdps_q20", val=w.pdps_q20),
                            filter_kind="pdps",
                            value=w.pdps_q20,
                            min_val=_round_min_val(w.pdps_q20, 0.90),
                            enabled=not is_unique,
                            origin_tag="pDPS",
                            is_key_mod=True,
                        )
                    )
                elif w.ele_dps > 0:
                    rows.append(
                        TradeFilterRow(
                            label=t("stat.edps", val=w.ele_dps),
                            filter_kind="edps",
                            value=w.ele_dps,
                            min_val=_round_min_val(w.ele_dps, 0.90),
                            enabled=not is_unique,
                            origin_tag="eDPS",
                            is_key_mod=True,
                        )
                    )
                if w.crit_chance >= 7.5:
                    rows.append(
                        TradeFilterRow(
                            label=t("stat.crit", val=w.crit_chance),
                            filter_kind="crit",
                            value=w.crit_chance,
                            min_val=round(w.crit_chance * 0.92, 1),
                            enabled=False,
                            origin_tag="CRIT",
                        )
                    )

        # 2. Zırh / Savunma filtreleri
        if item.armour and not is_unique and not is_normal:
            a = item.armour
            if a.armour > 0:
                rows.append(
                    TradeFilterRow(
                        label=f"Armour: {int(a.armour)}",
                        filter_kind="ar",
                        value=a.armour,
                        min_val=_round_min_val(a.armour, 0.85),
                        enabled=a.armour >= 350,
                        origin_tag="DEF",
                    )
                )
            if a.evasion > 0:
                rows.append(
                    TradeFilterRow(
                        label=f"Evasion Rating: {int(a.evasion)}",
                        filter_kind="ev",
                        value=a.evasion,
                        min_val=_round_min_val(a.evasion, 0.85),
                        enabled=a.evasion >= 350,
                        origin_tag="DEF",
                    )
                )
            if a.energy_shield > 0:
                rows.append(
                    TradeFilterRow(
                        label=f"Energy Shield: {int(a.energy_shield)}",
                        filter_kind="es",
                        value=a.energy_shield,
                        min_val=_round_min_val(a.energy_shield, 0.85),
                        enabled=a.energy_shield >= 120,
                        origin_tag="DEF",
                    )
                )
            if a.spirit > 0:
                rows.append(
                    TradeFilterRow(
                        label=f"Spirit: {int(a.spirit)}",
                        filter_kind="spirit",
                        value=a.spirit,
                        min_val=float(int(a.spirit)),
                        enabled=True,
                        origin_tag="SPR",
                        is_key_mod=True,
                    )
                )

        # 2b. Waystone / Harita özellikleri
        if item.waystone_tier is not None:
            rows.append(
                TradeFilterRow(
                    label=f"Waystone Tier: T{item.waystone_tier}",
                    filter_kind="map_tier",
                    value=float(item.waystone_tier),
                    min_val=float(item.waystone_tier),
                    max_val=float(item.waystone_tier),
                    enabled=True,
                    origin_tag="TIER",
                    is_key_mod=True,
                )
            )
        if item.waystone_drop_chance is not None and item.waystone_drop_chance > 0:
            rows.append(
                TradeFilterRow(
                    label=f"Waystone Drop Chance: +{item.waystone_drop_chance}%",
                    filter_kind="map_bonus",
                    value=float(item.waystone_drop_chance),
                    min_val=float(item.waystone_drop_chance),
                    enabled=False,
                    origin_tag="MAP",
                )
            )
        if item.waystone_pack_size is not None and item.waystone_pack_size > 0:
            rows.append(
                TradeFilterRow(
                    label=f"Pack Size: +{item.waystone_pack_size}%",
                    filter_kind="map_packsize",
                    value=float(item.waystone_pack_size),
                    min_val=float(item.waystone_pack_size),
                    enabled=False,
                    origin_tag="MAP",
                )
            )
        if item.waystone_revives is not None:
            rows.append(
                TradeFilterRow(
                    label=f"Revives Available: {item.waystone_revives}",
                    filter_kind="map_revives",
                    value=float(item.waystone_revives),
                    min_val=float(item.waystone_revives),
                    enabled=False,
                    origin_tag="MAP",
                )
            )
        if item.waystone_rarity is not None and item.waystone_rarity > 0:
            rows.append(
                TradeFilterRow(
                    label=f"Item Rarity: +{item.waystone_rarity}%",
                    filter_kind="map_iir",
                    value=float(item.waystone_rarity),
                    min_val=float(item.waystone_rarity),
                    enabled=False,
                    origin_tag="MAP",
                )
            )
        if item.waystone_magic_monsters is not None and item.waystone_magic_monsters > 0:
            rows.append(
                TradeFilterRow(
                    label=f"Magic Monsters: +{item.waystone_magic_monsters}%",
                    filter_kind="map_magic_monsters",
                    value=float(item.waystone_magic_monsters),
                    min_val=float(item.waystone_magic_monsters),
                    enabled=False,
                    origin_tag="MAP",
                )
            )
        if item.waystone_rare_monsters is not None and item.waystone_rare_monsters > 0:
            rows.append(
                TradeFilterRow(
                    label=f"Rare Monsters: +{item.waystone_rare_monsters}%",
                    filter_kind="map_rare_monsters",
                    value=float(item.waystone_rare_monsters),
                    min_val=float(item.waystone_rare_monsters),
                    enabled=False,
                    origin_tag="MAP",
                )
            )

        # 3. Eşya modları
        key_hints = _KEY_MOD_HINTS_BY_SLOT.get(category or "", ())
        if item.item_class in WEAPON_CLASSES:
            key_hints = key_hints + _KEY_MOD_HINTS_BY_SLOT["weapon"]

        _single_ele_re = re.compile(r"to (Fire|Cold|Lightning) Resistance\b", re.I)
        _dual_ele_re = re.compile(
            r"to (Fire|Cold|Lightning) and (Fire|Cold|Lightning) Resistances?\b", re.I
        )
        _all_ele_re = re.compile(r"to all Elemental Resistances?\b", re.I)
        ele_res_count = 0
        for m in item.mods:
            if _dual_ele_re.search(m.clean_text):
                ele_res_count += 2
            elif _single_ele_re.search(m.clean_text) or _all_ele_re.search(m.clean_text):
                ele_res_count += 1

        merge_idx_by_stat: dict[str, int] = {}
        merge_parts_by_idx: dict[int, list[str]] = {}
        for mod in item.mods:
            mod_stripped = mod.clean_text.strip()
            if mod_stripped.lower().startswith("allocates ") and "jewel socket" not in mod_stripped.lower():
                nb = resolve_notable_from_text(mod_stripped)
                if nb is not None:
                    is_ench = mod.origin == ModOrigin.ENCHANT
                    rows.append(
                        TradeFilterRow(
                            label=f"Allocates {nb.name}",
                            stat_id=ANOINTS_ENCHANT_STAT_ID if is_ench else ANOINTS_EXPLICIT_STAT_ID,
                            enabled=False,
                            origin_tag="ENC" if is_ench else "EXP",
                            tier_tag="ENC" if is_ench else "MOD",
                            is_key_mod=True,
                            option_id=int(nb.option_id),
                            option_text=nb.name,
                        )
                    )
                    continue

            stat_id, invert, fixed_val = self.match_mod(mod, item.item_class)
            tmpl_lower = normalize_mod_template(mod.clean_text).lower().lstrip("+")
            is_granted_skill = mod.clean_text.strip().lower().startswith("grants skill:")
            is_low = (not is_granted_skill) and any(pat in tmpl_lower for pat in _LOW_VALUE_PATTERNS)

            is_in_dps = (
                not is_granted_skill
                and item.weapon is not None
                and item.item_class in ATTACK_WEAPON_CLASSES
                and any(pat in tmpl_lower for pat in _LOCAL_WEAPON_MODS)
            )
            is_in_def = (
                not is_granted_skill
                and item.armour is not None
                and any(pat in tmpl_lower for pat in _LOCAL_ARMOUR_MODS)
            )

            val: float | None = None
            if fixed_val is not None:
                val = fixed_val
            elif len(mod.values) == 1:
                val = mod.values[0]
            elif len(mod.values) >= 2:
                val = round(sum(mod.values) / len(mod.values), 1)

            min_val: float | None = None
            if is_granted_skill:
                min_val = float(int(val)) if val is not None else None
            elif val is not None:
                if is_unique:
                    min_val = val
                elif fixed_val is not None:
                    min_val = fixed_val
                else:
                    min_val = _round_min_val(val, min_roll_ratio)

            is_key = is_granted_skill or (
                (not is_low)
                and (not is_in_dps)
                and (not is_in_def)
                and any(hint in tmpl_lower for hint in key_hints)
            )
            if mod.origin == ModOrigin.RUNE and not is_granted_skill:
                is_key = False

            # Tagler
            origin_map = {
                ModOrigin.EXPLICIT: "EXP",
                ModOrigin.IMPLICIT: "IMP",
                ModOrigin.RUNE: "RUNE",
                ModOrigin.ENCHANT: "ENC",
                ModOrigin.FRACTURED: "FRAC",
                ModOrigin.DESECRATED: "DES",
                ModOrigin.CRAFTED: "CRFT",
            }
            origin_tag = "SKILL" if is_granted_skill else origin_map.get(mod.origin, "EXP")
            tier_tag = ""
            if mod.affix_type and mod.tier:
                letter = mod.affix_type[0].upper()
                tier_tag = f"{letter} T{mod.tier}"
            elif mod.tier:
                tier_tag = f"T{mod.tier}"

            mod_low = mod.clean_text.strip().lower()
            is_intrinsic_skill = (
                mod_low in _INTRINSIC_NO_TRADE_SKILLS
                or (is_granted_skill and stat_id is None)
            )
            row_filter_kind = "intrinsic_skill" if is_intrinsic_skill else ""
            if is_intrinsic_skill:
                is_key = True
                stat_id = None

            note = ""
            if is_in_dps:
                note = t("stat.note.in_dps")
            elif is_in_def:
                note = t("stat.note.in_defence")
            elif mod.origin == ModOrigin.RUNE and not is_granted_skill:
                note = t("stat.note.rune_socket")
            elif is_intrinsic_skill:
                if mod_low == "grants skill: parry" and item.item_class == "Two Hand Swords":
                    note = t("stat.note.parry_swords")
                elif mod_low == "grants skill: parry" and item.item_class == "Targes":
                    note = t("stat.note.parry_targes")
                else:
                    note = t("stat.note.intrinsic_skill")
            elif stat_id is None:
                note = t("stat.note.unmatched")

            # Varsayılan aktiflik: Unique'lerde rollar kapalı (isteğe bağlı), Rarelarda key modlar açık
            # Eğer 2+ elemental direnç varsa bireyseller yerine pseudo toplam direnci açacağız
            is_single_ele_res = bool(_single_ele_re.search(mod.clean_text))
            enabled = (
                not is_unique
                and not is_normal
                and (stat_id is not None or is_intrinsic_skill)
                and (
                    is_granted_skill
                    or (
                        not is_in_dps
                        and not is_in_def
                        and mod.origin != ModOrigin.RUNE
                        and is_key
                        and not (ele_res_count >= 2 and is_single_ele_res)
                        and not (val is not None and val < 0)
                    )
                )
            )

            can_merge_explicit = (
                mod.origin == ModOrigin.EXPLICIT
                and not is_granted_skill
                and not is_intrinsic_skill
                and not is_in_dps
                and not is_in_def
                and not invert
                and stat_id is not None
                and fixed_val is None
                and len(mod.values) == 1
                and val is not None
                and val > 0
            )
            if can_merge_explicit and stat_id in merge_idx_by_stat:
                prev_idx = merge_idx_by_stat[stat_id]
                prev = rows[prev_idx]
                if prev.value is not None:
                    fmt_prev = (
                        str(int(prev.value))
                        if float(prev.value).is_integer()
                        else f"{prev.value:g}"
                    )
                    fmt_cur = str(int(val)) if float(val).is_integer() else f"{val:g}"
                    new_val = prev.value + val
                    fmt_new = str(int(new_val)) if float(new_val).is_integer() else f"{new_val:g}"
                    parts = merge_parts_by_idx.setdefault(prev_idx, [fmt_prev])
                    parts.append(fmt_cur)
                    prev.value = new_val
                    prev.min_val = new_val if is_unique else _round_min_val(new_val, min_roll_ratio)
                    prev.label = re.sub(r"\d+(?:\.\d+)?", fmt_new, prev.label, count=1)
                    prev.note = " + ".join(parts)
                    if prev.tier_tag and tier_tag:
                        prev_l = prev.tier_tag[0].upper()
                        cur_l = tier_tag[0].upper()
                        if prev_l != cur_l and {prev_l, cur_l} == {"P", "S"}:
                            prev.tier_tag = "P+S"
                        elif tier_tag not in prev.tier_tag:
                            prev.tier_tag = f"{prev.tier_tag}+{tier_tag}"
                    prev.enabled = prev.enabled or enabled
                    prev.is_key_mod = prev.is_key_mod or is_key
                    continue

            new_idx = len(rows)
            rows.append(
                TradeFilterRow(
                    label=mod.clean_text,
                    stat_id=stat_id,
                    filter_kind=row_filter_kind,
                    value=val,
                    min_val=min_val,
                    invert=invert,
                    enabled=enabled,
                    origin_tag=origin_tag,
                    tier_tag=tier_tag,
                    note=note,
                    is_key_mod=is_key,
                    is_low_value=is_low,
                )
            )
            if can_merge_explicit and stat_id is not None:
                merge_idx_by_stat[stat_id] = new_idx

        # 4. Pseudo toplam satırları (Life ve Elemental Resistance)
        if not is_unique and not is_normal:
            total_life = item.pseudo_totals.get("total_life", 0.0)
            if total_life > 0:
                rows.append(
                    TradeFilterRow(
                        label=t("stat.pseudo.life_label", val=int(total_life)),
                        stat_id="pseudo.pseudo_total_life",
                        value=total_life,
                        min_val=_round_min_val(total_life, min_roll_ratio),
                        enabled=False,
                        origin_tag="PSD",
                        note=t("stat.pseudo.life_note"),
                    )
                )
            total_ele = item.pseudo_totals.get("total_ele_res", 0.0)
            if total_ele > 0 and ele_res_count >= 2:
                rows.append(
                    TradeFilterRow(
                        label=t("stat.pseudo.ele_label", val=int(total_ele)),
                        stat_id="pseudo.pseudo_total_elemental_resistance",
                        value=total_ele,
                        min_val=_round_min_val(total_ele, min_roll_ratio),
                        enabled=True,
                        origin_tag="PSD",
                        is_key_mod=True,
                        note=t("stat.pseudo.ele_note"),
                    )
                )

        # 5. Meta filtreler (iLvl, Soket, Gem Level, Corrupted)
        if item.item_level is not None and not is_unique and item.waystone_tier is None:
            rows.append(
                TradeFilterRow(
                    label=f"Item Level: {item.item_level}",
                    filter_kind="ilvl",
                    value=float(item.item_level),
                    min_val=float(item.item_level),
                    enabled=is_normal or item.item_level >= 81,
                    origin_tag="META",
                )
            )
        if item.rune_sockets > 0:
            rows.append(
                TradeFilterRow(
                    label=t("stat.sockets_label", val=item.rune_sockets),
                    filter_kind="sockets",
                    value=float(item.rune_sockets),
                    min_val=float(item.rune_sockets),
                    enabled=item.corrupted,
                    origin_tag="SOCK",
                )
            )
        if is_gem and item.gem_level is not None:
            rows.append(
                TradeFilterRow(
                    label=t("stat.gem_level_label", val=item.gem_level),
                    filter_kind="gem_level",
                    value=float(item.gem_level),
                    min_val=float(item.gem_level),
                    enabled=True,
                    origin_tag="GEM",
                )
            )
        if item.quality > 0 and is_gem:
            rows.append(
                TradeFilterRow(
                    label=f"Quality: +{item.quality}%",
                    filter_kind="quality",
                    value=float(item.quality),
                    min_val=float(item.quality),
                    enabled=item.quality >= 15,
                    origin_tag="QUAL",
                )
            )
        if not is_gem and item.rarity != "Currency":
            rows.append(
                TradeFilterRow(
                    label=t("stat.corrupted_yes") if item.corrupted else t("stat.corrupted_no"),
                    filter_kind="corrupted",
                    value=1.0 if item.corrupted else 0.0,
                    enabled=(not is_normal and item.waystone_tier is None) or item.corrupted,
                    origin_tag="CORR",
                )
            )

        return rows

    def build_trade_query(
        self,
        item: ParsedItem,
        filter_rows: list[TradeFilterRow],
        use_base_type: bool = False,
        match_all: bool = False,
        instant_only: bool = True,
        max_price: float | None = None,
        price_currency: str | None = None,
        max_req_level: int | None = None,
        sort_order: dict[str, str] | None = None,
        include_uniques: bool = False,
        upgrade_search: bool = False,
        name_query: str = "",
        rarity_filter: str | None = None,
    ) -> dict[str, Any]:
        """GGG /api/trade2/search/poe2/{league} JSON sorgu gövdesini üretir."""
        is_unique = (
            (not upgrade_search)
            and rarity_filter is None
            and item.rarity == "Unique"
            and bool(item.name)
            and not item.unidentified
        )
        is_gem = item.rarity == "Gem" or "Gem" in item.item_class
        category = category_for(item.item_class)

        stat_filters: list[dict[str, Any]] = []
        type_filters: dict[str, Any] = {}
        equipment_filters: dict[str, Any] = {}
        misc_filters: dict[str, Any] = {}
        map_filters: dict[str, Any] = {}

        if not is_gem and item.rarity != "Currency":
            if rarity_filter is not None:
                rf = rarity_filter.strip().lower()
                if rf and rf != "any":
                    type_filters["rarity"] = {"option": rf}
            elif upgrade_search:
                if not include_uniques:
                    type_filters["rarity"] = {"option": "nonunique"}
            elif is_unique:
                type_filters["rarity"] = {"option": "unique"}
            elif item.rarity == "Normal":
                type_filters["rarity"] = {"option": "normal"}
            else:
                type_filters["rarity"] = {"option": "nonunique"}

        safe_base_for_query = bool(item.base_type) and (
            item.rarity != "Magic" or item.base_type.startswith("Waystone (Tier ")
        )
        by_base = (
            is_unique
            or use_base_type
            or not category
            or is_gem
            or item.rarity == "Currency"
        ) and safe_base_for_query
        if not by_base and category:
            type_filters["category"] = {"option": category}

        resolved_name_kind, resolved_name_val = self.resolve_item_name_query(
            name_query,
            fallback_base_type=item.base_type,
        )
        resolved_embedded_base = ""
        if resolved_name_kind == "term":
            embedded_unique, embedded_base = self.extract_unique_and_base(resolved_name_val)
            if embedded_unique:
                resolved_name_kind = "unique"
                resolved_name_val = embedded_unique
                if embedded_base and embedded_base.lower() != embedded_unique.lower():
                    resolved_embedded_base = embedded_base
        if resolved_name_kind == "unique":
            if type_filters.get("rarity", {}).get("option") not in (None, "unique"):
                type_filters.pop("rarity", None)
            type_filters.pop("category", None)
        elif resolved_name_kind == "base":
            type_filters.pop("category", None)
        elif resolved_name_kind == "term":
            if category:
                type_filters["category"] = {"option": category}

        want_intrinsic_parry = any(
            r.enabled
            and r.filter_kind == "intrinsic_skill"
            and r.label.strip().lower() == "grants skill: parry"
            for r in filter_rows
        )
        if not resolved_name_kind and want_intrinsic_parry:
            if item.item_class == "Two Hand Swords":
                if max_req_level is not None and max_req_level < 79:
                    target_parry_base = "Flourished Longsword"
                elif item.base_type in ("Flourished Longsword", "Balanced Longsword"):
                    target_parry_base = item.base_type
                else:
                    target_parry_base = "Flourished Longsword"
                resolved_name_kind = "base"
                resolved_name_val = target_parry_base
                type_filters.pop("category", None)
            elif item.item_class == "Targes":
                resolved_name_kind = "term"
                resolved_name_val = "Targe"
        elif (
            not resolved_name_kind
            and safe_base_for_query
            and any(r.enabled and r.filter_kind == "intrinsic_skill" for r in filter_rows)
        ):
            resolved_name_kind = "base"
            resolved_name_val = item.base_type
            type_filters.pop("category", None)

        map_filter_kinds = {
            "map_tier",
            "map_revives",
            "map_packsize",
            "map_bonus",
            "map_iir",
            "map_magic_monsters",
            "map_rare_monsters",
        }

        extra_stat_groups: list[dict[str, Any]] = []
        for row in filter_rows:
            if not row.enabled:
                continue
            if row.filter_kind:
                fk = _EQUIPMENT_FILTER_ALIASES.get(row.filter_kind, row.filter_kind)
                if fk == "intrinsic_skill":
                    continue
                if fk == "corrupted":
                    if row.value is not None:
                        is_corr = bool(row.value)
                    elif row.min_val is not None:
                        is_corr = bool(row.min_val)
                    else:
                        is_corr = bool(item.corrupted)
                    misc_filters["corrupted"] = {"option": "true" if is_corr else "false"}
                    continue
                rng: dict[str, float] = {}
                if row.min_val is not None:
                    rng["min"] = row.min_val
                if row.max_val is not None:
                    rng["max"] = row.max_val
                if not rng:
                    continue
                if fk in map_filter_kinds:
                    map_rng: dict[str, int] = {}
                    if "min" in rng:
                        map_rng["min"] = int(round(rng["min"]))
                    if "max" in rng:
                        map_rng["max"] = int(round(rng["max"]))
                    map_filters[fk] = map_rng
                elif fk == "ilvl":
                    type_filters["ilvl"] = _cast_filter_range("ilvl", rng)
                elif fk == "quality":
                    type_filters["quality"] = _cast_filter_range("quality", rng)
                elif fk == "gem_level":
                    misc_filters["gem_level"] = _cast_filter_range("gem_level", rng)
                elif fk == "sockets":
                    equipment_filters["rune_sockets"] = _cast_filter_range("rune_sockets", rng)
                elif fk in _VALID_EQUIPMENT_FILTERS:
                    equipment_filters[fk] = _cast_filter_range(fk, rng)
                else:
                    continue
            elif row.stat_id:
                if row.stat_id == WEIGHTED_SPIRIT_STAT_ID:
                    w_val: dict[str, float] = {}
                    if row.min_val is not None:
                        w_val["min"] = row.min_val
                    if row.max_val is not None:
                        w_val["max"] = row.max_val
                    w_grp: dict[str, Any] = {
                        "type": "weight",
                        "filters": [
                            {"id": f"{orig}.stat_3981240776", "value": {"weight": 1}}
                            for orig in _EQUIPMENT_SPIRIT_ORIGINS
                        ],
                    }
                    if w_val:
                        w_grp["value"] = w_val
                    extra_stat_groups.append(w_grp)
                    continue
                if row.option_id is not None:
                    stat_filters.append({"id": row.stat_id, "value": {"option": int(row.option_id)}})
                    continue
                if row.stat_id.endswith(".stat_2954116742"):
                    stat_filters.append({"id": row.stat_id})
                    continue
                lo = (-row.max_val if row.max_val is not None else None) if row.invert else row.min_val
                hi = (-row.min_val if row.min_val is not None else None) if row.invert else row.max_val
                val_obj: dict[str, float] = {}
                if lo is not None:
                    val_obj["min"] = lo
                if hi is not None:
                    val_obj["max"] = hi
                entry: dict[str, Any] = {"id": row.stat_id}
                if val_obj:
                    entry["value"] = val_obj
                stat_filters.append(entry)

        query_obj: dict[str, Any] = {
            "status": {"option": "securable" if instant_only else "available"},
            "filters": {
                "type_filters": {"filters": type_filters},
            },
        }
        stats_groups: list[dict[str, Any]] = []
        if stat_filters:
            if match_all or len(stat_filters) <= 2:
                stats_groups.append({"type": "and", "filters": stat_filters})
            else:
                stats_groups.append({
                    "type": "count",
                    "filters": stat_filters,
                    "value": {"min": default_match_count(len(stat_filters))},
                })
        stats_groups.extend(extra_stat_groups)
        if stats_groups:
            query_obj["stats"] = stats_groups
        if resolved_name_kind == "unique":
            query_obj["name"] = resolved_name_val
            if resolved_embedded_base:
                query_obj["type"] = resolved_embedded_base
        elif resolved_name_kind == "base":
            query_obj["type"] = resolved_name_val
        elif resolved_name_kind == "term":
            query_obj["term"] = resolved_name_val
        else:
            if is_unique:
                query_obj["name"] = item.name
            if by_base and item.base_type and safe_base_for_query:
                query_obj["type"] = item.base_type
        if equipment_filters:
            query_obj["filters"]["equipment_filters"] = {"filters": equipment_filters}
        if misc_filters:
            query_obj["filters"]["misc_filters"] = {"filters": misc_filters}
        if map_filters:
            query_obj["filters"]["map_filters"] = {"filters": map_filters}
        if max_req_level is not None and max_req_level > 0:
            query_obj["filters"]["req_filters"] = {
                "filters": {"lvl": {"max": int(max_req_level)}},
            }
        if max_price is not None and max_price > 0:
            price_filter: dict[str, Any] = {"max": round(float(max_price), 2)}
            if price_currency and price_currency != "exalted_eq":
                price_filter["option"] = price_currency
            query_obj["filters"]["trade_filters"] = {
                "filters": {"price": price_filter},
            }

        return {
            "query": query_obj,
            "sort": dict(sort_order) if sort_order else {"price": "asc"},
        }

    def find_sanctum_stat_id(self, keyword: str) -> str | None:
        """Yalnızca doğrulanmış katalogdan (önce sanctum.* grubu) Relic/Sanctum stat ID'si döndürür."""
        kw = keyword.strip().lower()
        if not kw:
            return None
        with self._lock:
            entries = list(self._catalog_entries)
        fallback_sid: str | None = None
        for entry in entries:
            ref = str(entry.get("ref") or "").lower()
            if kw not in ref:
                continue
            ids = entry.get("ids") or {}
            if "sanctum" in ids and ids["sanctum"]:
                return str(ids["sanctum"])
            if fallback_sid is None and "explicit" in ids and ids["explicit"]:
                # Avoid unrelated global equipment mods unless no sanctum group exists
                if any(tok in ref for tok in ("honour", "merchant", "sacred water", "fountain", "relic", "zarokh")):
                    fallback_sid = str(ids["explicit"])
        return fallback_sid

    def build_trial_trade_query(
        self,
        kind: str,
        *,
        min_area_level: int | None = None,
        max_area_level: int | None = None,
        min_budget: float = 0.0,
        max_budget: float = 0.0,
        budget_currency: str = "exalted_eq",
        instant_only: bool = True,
        sort_mode: str = "price_asc",
        name_query: str = "",
        relic_filters: list[TradeFilterRow] | None = None,
    ) -> dict[str, Any]:
        """Djinn Barya, Inscribed Ultimatum ve Sanctum Relics için doğrulanmış Trade2 sorgusu üretir.

        Not: Trade2'de ayrı bir 'area_level' veya 'num_trials' filtresi kullanılmaz (HTTP 400 riski).
        PoE 2'de Djinn Barya ve Inscribed Ultimatum için Item Level == Area Level olduğundan
        alan seviyesi aralığı güvenli şekilde type_filters.filters.ilvl ile gönderilir.
        """
        norm_kind = (kind or "barya").strip().lower()
        type_filters: dict[str, Any] = {}
        stat_filters: list[dict[str, Any]] = []

        # Area Level -> ilvl mapping (PoE 2 Barya & Ultimatum always satisfy ilvl == Area Level)
        ilvl_rng: dict[str, int] = {}
        if min_area_level is not None and int(min_area_level) > 0:
            ilvl_rng["min"] = int(min_area_level)
        if max_area_level is not None and int(max_area_level) > 0:
            ilvl_rng["max"] = int(max_area_level)
        if ilvl_rng:
            type_filters["ilvl"] = ilvl_rng

        query_obj: dict[str, Any] = {
            "status": {"option": "securable" if instant_only else "available"},
            "filters": {
                "type_filters": {"filters": type_filters},
            },
        }

        cleaned_name = (name_query or "").strip()
        if norm_kind == "barya":
            query_obj["type"] = cleaned_name or "Djinn Barya"
        elif norm_kind == "ultimatum":
            query_obj["type"] = cleaned_name or "Inscribed Ultimatum"
        elif norm_kind == "relic":
            if cleaned_name:
                rk, rv = self.resolve_item_name_query(cleaned_name)
                if rk == "unique":
                    query_obj["name"] = rv
                elif rk == "base":
                    query_obj["type"] = rv
                else:
                    type_filters["category"] = {"option": "sanctum.relic"}
                    query_obj["term"] = rv
            else:
                type_filters["category"] = {"option": "sanctum.relic"}
        else:
            query_obj["type"] = cleaned_name or "Djinn Barya"

        for row in relic_filters or ():
            if not row.enabled:
                continue
            sid = (row.stat_id or "").strip()
            if not sid:
                continue
            lo = (-row.max_val if row.max_val is not None else None) if row.invert else row.min_val
            hi = (-row.min_val if row.min_val is not None else None) if row.invert else row.max_val
            val_obj: dict[str, float] = {}
            if lo is not None:
                val_obj["min"] = lo
            if hi is not None:
                val_obj["max"] = hi
            entry: dict[str, Any] = {"id": sid}
            if val_obj:
                entry["value"] = val_obj
            stat_filters.append(entry)

        if stat_filters:
            query_obj["stats"] = [{"type": "and", "filters": stat_filters}]

        price_filter: dict[str, Any] = {}
        if min_budget is not None and float(min_budget) > 0:
            price_filter["min"] = round(float(min_budget), 2)
        if max_budget is not None and float(max_budget) > 0:
            price_filter["max"] = round(float(max_budget), 2)
        if budget_currency and budget_currency != "exalted_eq":
            price_filter["option"] = budget_currency
        if price_filter:
            query_obj["filters"]["trade_filters"] = {
                "filters": {"price": price_filter},
            }

        sort_map: dict[str, dict[str, str]] = {
            "price_asc": {"price": "asc"},
            "price_desc": {"price": "desc"},
            "newest": {"indexed": "desc"},
            # Client-side re-sorted in AscendancyFinder (never send unverified Trade2 sort keys)
            "ilvl_desc": {"price": "asc"},
            "profit_desc": {"price": "asc"},
        }
        return {
            "query": query_obj,
            "sort": dict(sort_map.get(sort_mode, {"price": "asc"})),
        }


def encode_trade_query_slug(query_payload: dict[str, Any]) -> str:
    """PoE 2 1.0 ``pathofexile2.com/trade/search/poe2/{league}/{slug}`` yol parçasını üretir.

    Yalnızca iç ``query`` nesnesi sıkıştırılır (dış ``sort`` sarmalayıcısı değil):
    ``base64url(gzip(json, mtime=0))`` (dolgu ``=`` olmadan, ``H4sI`` ile başlar).
    """
    if isinstance(query_payload, dict) and isinstance(query_payload.get("query"), dict):
        inner = query_payload["query"]
    elif isinstance(query_payload, dict):
        inner = query_payload
    else:
        inner = {}
    raw = json.dumps(inner, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    gz = gzip.compress(raw, mtime=0)
    return base64.urlsafe_b64encode(gz).decode("ascii").rstrip("=")


def decode_trade_query_slug(slug: str, *, max_bytes: int = 256 * 1024) -> dict[str, Any] | None:
    """``H4sI...`` biçimli gzip+base64url Trade2 sorgu yol parçasını güvenli biçimde çözer."""
    clean = (slug or "").strip()
    if not clean.startswith("H4sI") or max_bytes <= 0:
        return None
    try:
        padded = clean + "=" * ((4 - (len(clean) % 4)) % 4)
        compressed = base64.urlsafe_b64decode(padded.encode("ascii"))
        decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
        out = decomp.decompress(compressed, max_bytes + 1)
        if len(out) > max_bytes or decomp.unconsumed_tail:
            return None
        out += decomp.flush()
        if len(out) > max_bytes or not decomp.eof:
            return None
        data = json.loads(out.decode("utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def build_trade_site_url(league: str, query_payload: dict[str, Any]) -> str:
    """PoE 2 1.0 uyumlu, süresi dolmayan resmi Trade tarayıcı bağlantısını (gzip slug) döndürür."""
    slug = encode_trade_query_slug(query_payload)
    return f"https://pathofexile2.com/trade/search/poe2/{quote(league, safe='')}/{slug}"


def to_live_trade_url(url: str) -> str:
    """Herhangi bir PoE 2 Trade arama bağlantısını resmi 1.0 Anlık Arama (/live) URL'sine çevirir.

    PoE 2 1.0 sonrası Live Search WebSocket'i ``pathofexile2.com/trade/search/poe2/...``
    alan adı üzerinden sorunsuz çalışır. Sunucu ``query_id`` içeren bağlantılarda
    doğrudan ``.../live`` eki eklenir.
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    # Split query/fragment safely
    base, sep_q, query = raw.partition("?")
    if not sep_q:
        base, sep_f, frag = raw.partition("#")
        suffix = f"#{frag}" if sep_f else ""
    else:
        suffix = f"?{query}"

    # Upgrade legacy pathofexile.com/trade2 -> pathofexile2.com/trade (1.0 live-search host)
    normalized = re.sub(
        r"^https?://(?:www\.)?pathofexile\.com/trade2/search/",
        "https://pathofexile2.com/trade/search/",
        base,
        flags=re.IGNORECASE,
    )
    normalized = normalized.rstrip("/")
    # Append /live only when URL has a server-side search query_id segment:
    # .../trade/search/poe2/{league}/{query_id}
    if re.search(r"/trade/search/poe2/[^/]+/[^/]+$", normalized, flags=re.IGNORECASE):
        if not normalized.lower().endswith("/live"):
            normalized = f"{normalized}/live"
    return f"{normalized}{suffix}"


def build_seller_trade_url(league: str, query_payload: dict[str, Any], seller: str) -> str:
    """Belirli bir satıcının ilanını en üste getiren Trade2 linkini üretir."""
    cloned = copy.deepcopy(query_payload)
    filters = cloned.setdefault("query", {}).setdefault("filters", {})
    tf_filters = filters.setdefault("trade_filters", {}).setdefault("filters", {})
    tf_filters["account"] = {"input": seller}
    return build_trade_site_url(league, cloned)
