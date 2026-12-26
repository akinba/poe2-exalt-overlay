"""Giydiğiniz eşyalar için bütçeye ve seviye sınırına göre daha iyi yükseltme (upgrade) arama motoru."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .config import AppConfig, get_config_dir
from .economy_client import EconomyClient
from .i18n import t, upgrade_verdict_label
from .item_parser import parse_item_text
from .models import (
    CurrencyRates,
    ParsedItem,
    TradeFilterRow,
    TradeListing,
    UpgradeCandidate,
    UpgradeSearchOptions,
    UpgradeSearchResult,
    UpgradeStatDelta,
)
from .stat_matcher import (
    ARMOUR_CLASSES,
    ATTACK_WEAPON_CLASSES,
    StatMatcher,
    WEAPON_CLASSES,
    build_trade_site_url,
    normalize_mod_template,
)
from .trade_client import Trade2Client

if TYPE_CHECKING:
    from .build_profile import BuildProfile

SLOT_ORDER: tuple[str, ...] = (
    "Silah (Ana El)",
    "İkinci El",
    "Kask",
    "Zırh",
    "Eldiven",
    "Çizme",
    "Kolye",
    "Kemer",
    "Yüzük 1",
    "Yüzük 2",
    "Mücevher",
    "Diğer Ekipman",
    "Silah II (Ana El)",
    "İkinci El II",
    "Silah III (Ana El)",
    "İkinci El III",
    "Can Şişesi",
    "Mana Şişesi",
    "Tılsım 1",
    "Tılsım 2",
    "Tılsım 3",
)

_CLASS_TO_SLOT: dict[str, str] = {
    "Helmets": "Kask",
    "Body Armours": "Zırh",
    "Gloves": "Eldiven",
    "Boots": "Çizme",
    "Amulets": "Kolye",
    "Belts": "Kemer",
    "Shields": "İkinci El",
    "Targes": "İkinci El",
    "Tower Shields": "İkinci El",
    "Crest Shields": "İkinci El",
    "Foci": "İkinci El",
    "Bucklers": "İkinci El",
    "Quivers": "İkinci El",
    "Life Flasks": "Can Şişesi",
    "Mana Flasks": "Mana Şişesi",
    "Jewels": "Mücevher",
}

_OFFHAND_CLASSES = {"Shields", "Targes", "Tower Shields", "Crest Shields", "Foci", "Bucklers", "Quivers"}
_CASTER_WEAPON_CLASSES = {"Wands", "Sceptres", "Staves"}
_OFFHAND_EXCLUDED_WEAPONS = {
    "Bows",
    "Crossbows",
    "Staves",
    "Quarterstaves",
    "Two Hand Swords",
    "Two Hand Axes",
    "Two Hand Maces",
    "Talismans",
    "Traps",
    "All Weapons",
    "Two Hand Melee",
}

SLOT_ITEM_CLASSES: dict[str, tuple[str, ...]] = {
    "Silah (Ana El)": (
        "All Weapons", "Two Hand Melee", "One Hand Weapons", "One Hand Melee",
        "Two Hand Swords", "One Hand Swords", "Bows", "Crossbows",
        "Spears", "Quarterstaves", "Two Hand Maces", "One Hand Maces",
        "Two Hand Axes", "One Hand Axes", "Wands", "Sceptres",
        "Staves", "Claws", "Daggers", "Flails", "Talismans", "Traps",
    ),
    "Silah II (Ana El)": (
        "All Weapons", "Two Hand Melee", "One Hand Weapons", "One Hand Melee",
        "Two Hand Swords", "One Hand Swords", "Bows", "Crossbows",
        "Spears", "Quarterstaves", "Two Hand Maces", "One Hand Maces",
        "Two Hand Axes", "One Hand Axes", "Wands", "Sceptres",
        "Staves", "Claws", "Daggers", "Flails", "Talismans", "Traps",
    ),
    "Silah III (Ana El)": (
        "All Weapons", "Two Hand Melee", "One Hand Weapons", "One Hand Melee",
        "Two Hand Swords", "One Hand Swords", "Bows", "Crossbows",
        "Spears", "Quarterstaves", "Two Hand Maces", "One Hand Maces",
        "Two Hand Axes", "One Hand Axes", "Wands", "Sceptres",
        "Staves", "Claws", "Daggers", "Flails", "Talismans", "Traps",
    ),
    "İkinci El": (
        "Shields", "Bucklers", "Targes", "Tower Shields", "Crest Shields", "Foci", "Quivers",
        "One Hand Weapons", "One Hand Swords", "One Hand Axes",
        "One Hand Maces", "Daggers", "Claws", "Wands", "Sceptres",
    ),
    "İkinci El II": (
        "Shields", "Bucklers", "Targes", "Tower Shields", "Crest Shields", "Foci", "Quivers",
        "One Hand Weapons", "One Hand Swords", "One Hand Axes",
        "One Hand Maces", "Daggers", "Claws", "Wands", "Sceptres",
    ),
    "İkinci El III": (
        "Shields", "Bucklers", "Targes", "Tower Shields", "Crest Shields", "Foci", "Quivers",
        "One Hand Weapons", "One Hand Swords", "One Hand Axes",
        "One Hand Maces", "Daggers", "Claws", "Wands", "Sceptres",
    ),
    "Kask": ("Helmets",),
    "Zırh": ("Body Armours",),
    "Eldiven": ("Gloves",),
    "Çizme": ("Boots",),
    "Kolye": ("Amulets",),
    "Yüzük 1": ("Rings",),
    "Yüzük 2": ("Rings",),
    "Kemer": ("Belts",),
    "Can Şişesi": ("Life Flasks",),
    "Mana Şişesi": ("Mana Flasks",),
    "Tılsım 1": ("Charms",),
    "Tılsım 2": ("Charms",),
    "Tılsım 3": ("Charms",),
    "Mücevher": ("Jewels",),
    "Diğer Ekipman": ("All Weapons", "All Armour", "All Accessories", "Jewels", "Flasks"),
}

_MOVEMENT_SPEED_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+increased\s+Movement\s+Speed", re.IGNORECASE)
_SKILL_LEVEL_RE = re.compile(r"\+?(\d+)\s+to\s+Level\s+of\s+all.*Skills", re.IGNORECASE)
_SPELL_DMG_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+increased\s+Spell\s+Damage", re.IGNORECASE)
_CAST_SPD_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+increased\s+Cast\s+Speed", re.IGNORECASE)
_CHAOS_RES_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)%\s+to\s+Chaos\s+Resistance", re.IGNORECASE)
_SPIRIT_RE = re.compile(r"^\s*\+?(\d+(?:\.\d+)?)\s+to\s+Spirit\b", re.IGNORECASE)


def is_slot_compatible(item: ParsedItem, slot: str) -> bool:
    """Yapıştırılan veya seçilen eşyanın verilen ekipman slotuna uyumlu olup olmadığını kontrol eder."""
    cls = item.item_class
    if not slot:
        return False
    if slot in ("Silah (Ana El)", "Silah II (Ana El)", "Silah III (Ana El)"):
        return cls in WEAPON_CLASSES
    if slot in ("İkinci El", "İkinci El II", "İkinci El III"):
        return cls in _OFFHAND_CLASSES or cls in (WEAPON_CLASSES - _OFFHAND_EXCLUDED_WEAPONS)
    if slot in ("Yüzük 1", "Yüzük 2"):
        return cls == "Rings"
    if slot in ("Tılsım 1", "Tılsım 2", "Tılsım 3"):
        return cls == "Charms"
    allowed = SLOT_ITEM_CLASSES.get(slot, ())
    return cls in allowed or slot == "Diğer Ekipman"


def _slot_item_title(entry: Any) -> str:
    if isinstance(entry, ParsedItem):
        return entry.display_title
    if isinstance(entry, dict):
        return str(entry.get("title") or "")
    return ""


def _pick_ordered_slot(
    item: ParsedItem,
    existing_slots: dict[str, Any] | None,
    candidates: tuple[str, ...],
) -> str:
    if not existing_slots:
        return candidates[0]
    for slot in candidates:
        cur = existing_slots.get(slot)
        cur_title = _slot_item_title(cur)
        if not cur or cur_title == item.display_title:
            return slot
    return candidates[0]


def infer_gear_slot(
    item: ParsedItem,
    existing_slots: dict[str, Any] | None = None,
    *,
    preferred_weapon_set: int = 1,
) -> str:
    """Eşyanın item_class değerinden ekipman slotunu belirler."""
    cls = item.item_class
    if cls in WEAPON_CLASSES:
        by_set = {
            1: ("Silah (Ana El)", "Silah II (Ana El)", "Silah III (Ana El)"),
            2: ("Silah II (Ana El)", "Silah (Ana El)", "Silah III (Ana El)"),
            3: ("Silah III (Ana El)", "Silah (Ana El)", "Silah II (Ana El)"),
        }
        return _pick_ordered_slot(item, existing_slots, by_set.get(preferred_weapon_set, by_set[1]))
    if cls in _OFFHAND_CLASSES:
        by_set = {
            1: ("İkinci El", "İkinci El II", "İkinci El III"),
            2: ("İkinci El II", "İkinci El", "İkinci El III"),
            3: ("İkinci El III", "İkinci El", "İkinci El II"),
        }
        return _pick_ordered_slot(item, existing_slots, by_set.get(preferred_weapon_set, by_set[1]))
    if cls == "Rings":
        return _pick_ordered_slot(item, existing_slots, ("Yüzük 1", "Yüzük 2"))
    if cls == "Charms":
        return _pick_ordered_slot(item, existing_slots, ("Tılsım 1", "Tılsım 2", "Tılsım 3"))
    return _CLASS_TO_SLOT.get(cls, "Diğer Ekipman")


def summarize_equipped_item(item: ParsedItem) -> str:
    """Sol slot listesinde gösterilecek kısa özet."""
    parts: list[str] = []
    if item.weapon and item.weapon.total_dps > 0:
        parts.append(f"{item.weapon.total_dps:.0f} DPS")
    elif item.armour:
        a = item.armour
        if a.energy_shield > 0:
            parts.append(f"ES {int(a.energy_shield)}")
        if a.armour > 0:
            parts.append(f"AR {int(a.armour)}")
        if a.evasion > 0:
            parts.append(f"EV {int(a.evasion)}")
        if a.spirit > 0:
            parts.append(f"Spr {int(a.spirit)}")
    life = item.pseudo_totals.get("total_life", 0.0)
    res = item.pseudo_totals.get("total_ele_res", 0.0)
    if life > 0:
        parts.append(t("upg.summary.life", val=int(life)))
    if res > 0:
        parts.append(t("upg.summary.res", val=int(res)))
    if item.req_level:
        parts.append(f"Lv{item.req_level}")
    return " · ".join(parts[:3]) or item.rarity or item.item_class


class EquippedGearStore:
    """Kullanıcının kendi giydiği ekipman metinlerini yerel diskte saklar."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (get_config_dir() / "equipped_gear.json")

    def _read_raw(self) -> dict[str, dict[str, Any]]:
        try:
            if not self.path.exists():
                return {}
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _write_raw(self, payload: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as fh:
                tmp_path = fh.name
                fh.write(json.dumps(payload, ensure_ascii=False, indent=2))
                fh.flush()
            os.replace(tmp_path, self.path)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def load_all(self) -> dict[str, ParsedItem]:
        raw = self._read_raw()
        out: dict[str, ParsedItem] = {}
        ordered_keys = [s for s in SLOT_ORDER if s in raw] + [k for k in raw if k not in SLOT_ORDER]
        for slot in ordered_keys:
            rec = raw.get(slot)
            if not isinstance(rec, dict) or not rec.get("raw_text"):
                continue
            try:
                out[slot] = parse_item_text(str(rec["raw_text"]))
            except Exception:
                continue
        return out

    def save_item(
        self,
        item: ParsedItem,
        slot: str | None = None,
        *,
        preferred_weapon_set: int = 1,
    ) -> str:
        raw = self._read_raw()
        if slot and is_slot_compatible(item, slot):
            target_slot = slot
        else:
            target_slot = slot or infer_gear_slot(item, raw, preferred_weapon_set=preferred_weapon_set)
            if slot and not is_slot_compatible(item, slot):
                target_slot = infer_gear_slot(item, raw, preferred_weapon_set=preferred_weapon_set)
        raw[target_slot] = {
            "title": item.display_title,
            "item_class": item.item_class,
            "raw_text": item.raw_text,
            "updated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        self._write_raw(raw)
        return target_slot

    def remove_slot(self, slot: str) -> None:
        raw = self._read_raw()
        if slot in raw:
            del raw[slot]
            self._write_raw(raw)


def extract_item_metrics(item: ParsedItem) -> dict[str, float]:
    """İki eşyayı sayısal olarak kıyaslamak için tüm temel metrikleri çıkarır."""
    w = item.weapon
    a = item.armour
    armour = float(a.armour) if a else 0.0
    evasion = float(a.evasion) if a else 0.0
    es = float(a.energy_shield) if a else 0.0

    move_spd = 0.0
    skill_lv = 0.0
    spell_dmg = 0.0
    cast_spd = 0.0
    chaos_res = 0.0
    mod_spirit = 0.0
    for mod in item.mods:
        txt = mod.clean_text
        m_ms = _MOVEMENT_SPEED_RE.search(txt)
        if m_ms:
            move_spd += float(m_ms.group(1))
        m_sk = _SKILL_LEVEL_RE.search(txt)
        if m_sk:
            skill_lv += float(m_sk.group(1))
        m_sd = _SPELL_DMG_RE.search(txt)
        if m_sd:
            spell_dmg += float(m_sd.group(1))
        m_cs = _CAST_SPD_RE.search(txt)
        if m_cs:
            cast_spd += float(m_cs.group(1))
        m_cr = _CHAOS_RES_RE.search(txt)
        if m_cr:
            chaos_res += float(m_cr.group(1))
        m_sp = _SPIRIT_RE.search(txt)
        if m_sp:
            mod_spirit += float(m_sp.group(1))

    if "total_chaos_res" in item.pseudo_totals:
        chaos_res = float(item.pseudo_totals["total_chaos_res"])

    header_spirit = float(a.spirit) if a else 0.0
    return {
        "dps": float(w.total_dps) if w else 0.0,
        "pdps": float(w.phys_dps) if w else 0.0,
        "edps": float(w.ele_dps) if w else 0.0,
        "aps": float(w.aps) if w else 0.0,
        "crit": float(w.crit_chance) if w else 0.0,
        "armour": armour,
        "evasion": evasion,
        "energy_shield": es,
        "total_def": round(armour + evasion + (es * 2.5), 1),
        "block": float(a.block_chance) if a else 0.0,
        "spirit": max(header_spirit, mod_spirit),
        "life": float(item.pseudo_totals.get("total_life", 0.0)),
        "ele_res": float(item.pseudo_totals.get("total_ele_res", 0.0)),
        "all_res": float(item.pseudo_totals.get("total_all_res", 0.0)),
        "chaos_res": round(chaos_res, 1),
        "attributes": float(item.pseudo_totals.get("total_attributes", 0.0)),
        "move_speed": round(move_spd, 1),
        "skill_levels": round(skill_lv, 1),
        "spell_damage": round(spell_dmg, 1),
        "cast_speed": round(cast_spd, 1),
        "sockets": float(item.rune_sockets),
        "req_level": float(item.req_level or 0),
        "req_str": float(item.req_str or 0),
        "req_dex": float(item.req_dex or 0),
        "req_int": float(item.req_int or 0),
    }


def _composite_power_score(m: dict[str, float]) -> float:
    return round(
        (m["skill_levels"] * 45.0)
        + (m["spirit"] * 1.6)
        + (m["spell_damage"] * 1.2)
        + (m["cast_speed"] * 3.0)
        + (m["move_speed"] * 2.5)
        + (m["life"] * 0.8)
        + (m["ele_res"] * 1.0)
        + (m["attributes"] * 0.5)
        + (m["dps"] * 0.6)
        + (m["total_def"] * 0.15),
        1,
    )


class UpgradeFinder:
    """Kullanıcının mevcut ekipmanından daha iyisini bütçeye göre arayan motor."""

    def __init__(
        self,
        config: AppConfig,
        economy: EconomyClient,
        matcher: StatMatcher,
        trade: Trade2Client,
    ) -> None:
        self.config = config
        self.economy = economy
        self.matcher = matcher
        self.trade = trade

    def build_upgrade_filter_rows(
        self,
        item: ParsedItem,
        min_gain_pct: float = 10.0,
        primary_metric: str = "auto",
    ) -> list[TradeFilterRow]:
        """Mevcut eşyadan daha iyi sonuçlar getirecek Trade2 filtre satırlarını oluşturur."""
        gain_mult = 1.0 + (max(0.0, float(min_gain_pct)) / 100.0)
        is_attack_weapon = item.weapon is not None and item.item_class in ATTACK_WEAPON_CLASSES
        is_armour = (item.armour is not None or item.item_class in ARMOUR_CLASSES or item.item_class in _OFFHAND_CLASSES) and not is_attack_weapon
        rows: list[TradeFilterRow] = []

        # 1. Saldırı Silahı (Kılıç, Yay, Mızrak, Balta vb.)
        if item.weapon is not None and is_attack_weapon:
            w = item.weapon
            if primary_metric == "pdps" and w.phys_dps > 0:
                rows.append(TradeFilterRow(
                    label=t("upg.flt.pdps", val=w.phys_dps),
                    filter_kind="pdps",
                    value=w.phys_dps,
                    min_val=round(w.phys_dps * gain_mult, 1),
                    enabled=True,
                    origin_tag="pDPS",
                    is_key_mod=True,
                ))
            elif primary_metric == "edps" and w.ele_dps > 0:
                rows.append(TradeFilterRow(
                    label=t("upg.flt.edps", val=w.ele_dps),
                    filter_kind="edps",
                    value=w.ele_dps,
                    min_val=round(w.ele_dps * gain_mult, 1),
                    enabled=True,
                    origin_tag="eDPS",
                    is_key_mod=True,
                ))
            elif w.total_dps > 0:
                rows.append(TradeFilterRow(
                    label=t("upg.flt.dps", val=w.total_dps),
                    filter_kind="dps",
                    value=w.total_dps,
                    min_val=round(w.total_dps * gain_mult, 1),
                    enabled=True,
                    origin_tag="DPS",
                    is_key_mod=True,
                ))
            if w.crit_chance >= 7.0:
                rows.append(TradeFilterRow(
                    label=t("upg.flt.crit", val=w.crit_chance),
                    filter_kind="crit",
                    value=w.crit_chance,
                    min_val=round(w.crit_chance * 0.95, 1),
                    enabled=False,
                    origin_tag="CRIT",
                ))

        # 2. Zırh / Savunma
        if item.armour is not None and is_armour:
            a = item.armour
            def_mult = gain_mult if primary_metric in ("auto", "defence") else 0.90
            best_def_val = max(a.armour, a.evasion, a.energy_shield * 2.0)
            if a.armour > 0:
                is_dom = (a.armour == best_def_val) and a.armour >= 30
                rows.append(TradeFilterRow(
                    label=t("upg.flt.ar", val=int(a.armour)),
                    filter_kind="ar",
                    value=a.armour,
                    min_val=float(int(round(a.armour * (def_mult if is_dom else 0.9)))),
                    enabled=is_dom and primary_metric != "life_res",
                    origin_tag="DEF",
                    is_key_mod=is_dom,
                ))
            if a.evasion > 0:
                is_dom = (a.evasion == best_def_val) and a.evasion >= 30
                rows.append(TradeFilterRow(
                    label=t("upg.flt.ev", val=int(a.evasion)),
                    filter_kind="ev",
                    value=a.evasion,
                    min_val=float(int(round(a.evasion * (def_mult if is_dom else 0.9)))),
                    enabled=is_dom and primary_metric != "life_res",
                    origin_tag="DEF",
                    is_key_mod=is_dom,
                ))
            if a.energy_shield > 0:
                is_dom = ((a.energy_shield * 2.0) == best_def_val) and a.energy_shield >= 15
                rows.append(TradeFilterRow(
                    label=t("upg.flt.es", val=int(a.energy_shield)),
                    filter_kind="es",
                    value=a.energy_shield,
                    min_val=float(int(round(a.energy_shield * (def_mult if is_dom else 0.9)))),
                    enabled=is_dom and primary_metric != "life_res",
                    origin_tag="DEF",
                    is_key_mod=is_dom,
                ))
            if a.spirit > 0:
                rows.append(TradeFilterRow(
                    label=t("upg.flt.spirit", val=int(a.spirit)),
                    filter_kind="spirit",
                    value=a.spirit,
                    min_val=float(int(a.spirit)),
                    enabled=True,
                    origin_tag="SPR",
                    is_key_mod=True,
                ))

        # 3. Mod ve Pseudo korumaları (mevcut Life / Direnç / Hız / Skill seviyesini düşürmeden geliştir)
        base_rows = self.matcher.build_filter_rows(item, min_roll_ratio=1.0)
        for row in base_rows:
            if row.filter_kind in ("dps", "pdps", "edps", "crit", "ar", "ev", "es", "spirit", "ilvl", "quality", "sockets", "corrupted"):
                continue

            if row.stat_id == "pseudo.pseudo_total_life":
                life = row.value or 0.0
                if life >= 25:
                    mult = gain_mult if primary_metric == "life_res" else 0.85
                    row.enabled = not is_attack_weapon
                    row.min_val = float(int(round(life * mult)))
                    rows.append(row)
                continue

            if row.stat_id == "pseudo.pseudo_total_elemental_resistance":
                res = row.value or 0.0
                if res >= 20:
                    mult = gain_mult if primary_metric == "life_res" else 0.85
                    row.enabled = not is_attack_weapon
                    row.min_val = float(int(round(res * mult)))
                    rows.append(row)
                continue

            if row.origin_tag == "SKILL" or row.label.strip().lower().startswith("grants skill:"):
                row.origin_tag = "SKILL"
                row.is_key_mod = True
                row.enabled = bool(row.stat_id or row.filter_kind == "intrinsic_skill")
                rows.append(row)
                continue

            # Saldırı silahında yerel modlar zaten DPS'e dahil, yükseltmede kilitlenmez
            if is_attack_weapon:
                row.enabled = False
                rows.append(row)
                continue

            # Çizmelerde Hareket Hızı (Movement Speed) her zaman korunsun
            tmpl_low = normalize_mod_template(row.label).lower()
            if item.item_class == "Boots" and "movement speed" in tmpl_low and row.stat_id:
                row.enabled = True
                row.min_val = float(int(row.value or 10))
                rows.append(row)
                continue

            if row.option_id is not None:
                row.enabled = False
                rows.append(row)
                continue

            # Takılar / Büyücü silahlarında önemli modları koru (direnç ve life pseudo ile kapsanıyorsa açma)
            if not is_armour and row.is_key_mod and row.stat_id and not re.search(r"to (Fire|Cold|Lightning) Resistance|to maximum Life", row.label, re.I):
                if row.value and ("skill" in tmpl_low or "spirit" in tmpl_low):
                    row.enabled = True
                    row.min_val = float(row.value)
                elif row.enabled and row.value:
                    row.min_val = float(int(round(row.value * 0.90))) if row.value >= 10 else float(row.value)
            else:
                row.enabled = False
            rows.append(row)

        # Tek elemental direnç varsa ve toplam direnç pseudo satırı oluşmadıysa ek koruma
        if not is_attack_weapon and not any(r.stat_id == "pseudo.pseudo_total_elemental_resistance" for r in rows):
            ele_res = item.pseudo_totals.get("total_ele_res", 0.0)
            if ele_res >= 20:
                mult = gain_mult if primary_metric == "life_res" else 0.85
                rows.append(TradeFilterRow(
                    label=t("stat.pseudo.ele_label", val=int(ele_res)),
                    stat_id="pseudo.pseudo_total_elemental_resistance",
                    value=ele_res,
                    min_val=float(int(round(ele_res * mult))),
                    enabled=True,
                    origin_tag="PSD",
                    is_key_mod=True,
                    note=t("upg.flt.ele_res_note"),
                ))

        def _row_priority(r: TradeFilterRow) -> int:
            if r.filter_kind in ("dps", "pdps", "edps", "ar", "ev", "es", "spirit", "crit"):
                return 0
            if r.origin_tag == "SKILL":
                return 1
            if r.enabled:
                return 2
            if (r.stat_id or r.filter_kind) and r.origin_tag != "RUNE" and not r.note:
                return 3
            return 4

        rows.sort(key=_row_priority)
        return rows

    _METRIC_SORT_KEYS: dict[str, tuple[str, bool]] = {
        # sort_mode -> (extract_item_metrics key, descending)
        "dps_desc": ("dps", True),
        "pdps_desc": ("pdps", True),
        "edps_desc": ("edps", True),
        "aps_desc": ("aps", True),
        "crit_desc": ("crit", True),
        "spell_desc": ("spell_damage", True),
        "cast_desc": ("cast_speed", True),
        "skill_desc": ("skill_levels", True),
        "def_desc": ("total_def", True),
        "ar_desc": ("armour", True),
        "ev_desc": ("evasion", True),
        "es_desc": ("energy_shield", True),
        "block_desc": ("block", True),
        "life_desc": ("life", True),
        "res_desc": ("ele_res", True),
        "chaos_res_desc": ("chaos_res", True),
        "spirit_desc": ("spirit", True),
        "attr_desc": ("attributes", True),
        "move_desc": ("move_speed", True),
        "sockets_desc": ("sockets", True),
        "req_lvl_asc": ("req_level", False),
    }

    @staticmethod
    def _resolve_sort_order(sort_mode: str, target_class: str, *, max_budget: float | None = None) -> dict[str, str]:
        """Map UI sort_mode to a guaranteed-valid PoE 2 Trade2 API sort object."""
        is_unlimited = max_budget is not None and max_budget <= 0
        direct_map: dict[str, dict[str, str]] = {
            "price_asc": {"price": "asc"},
            "cheapest_upgrade": {"price": "asc"},
            "value_ratio": {"price": "asc"},
            "ilvl_desc": {"price": "asc"},
            "req_lvl_asc": {"price": "asc"},
            "price_desc": {"price": "desc"},
            "best_in_budget": {"price": "asc" if is_unlimited else "desc"},
            "power_desc": {"price": "desc"},
            "newest": {"indexed": "desc"},
            "dps_desc": {"dps": "desc"},
            "pdps_desc": {"pdps": "desc"},
            "edps_desc": {"edps": "desc"},
        }
        if sort_mode in ("dps_desc", "pdps_desc", "edps_desc"):
            if target_class not in ATTACK_WEAPON_CLASSES:
                return {"price": "asc"}
            return dict(direct_map[sort_mode])
        if sort_mode in direct_map:
            return dict(direct_map[sort_mode])
        # Metric sorts (life/res/def/ar/ev/es/move/spirit/aps/crit/spell/etc.):
        # pull the highest-value items inside the user's budget first, then rank locally.
        return {"price": "asc" if is_unlimited else "desc"}

    @classmethod
    def _sort_candidates(
        cls,
        candidates: list[UpgradeCandidate],
        sort_mode: str,
        *,
        is_custom: bool = False,
    ) -> None:
        """Sort fetched UpgradeCandidate entries deterministically for any sort_mode."""
        if sort_mode == "price_asc":
            candidates.sort(key=lambda c: (c.listing.exalted_value, -c.score))
        elif sort_mode == "price_desc":
            candidates.sort(key=lambda c: (-c.listing.exalted_value, -c.score))
        elif sort_mode == "cheapest_upgrade":
            if is_custom:
                candidates.sort(key=lambda c: (c.listing.exalted_value, -c.candidate_primary))
            else:
                candidates.sort(
                    key=lambda c: (
                        0 if (c.primary_gain_pct or 0.0) >= 0 else 1,
                        c.listing.exalted_value,
                        -c.score,
                    )
                )
        elif sort_mode == "newest":
            candidates.sort(key=lambda c: c.listing.indexed or "", reverse=True)
        elif sort_mode == "ilvl_desc":
            candidates.sort(
                key=lambda c: (
                    -(c.item.item_level or c.listing.item_level or 0),
                    -c.score,
                    c.listing.exalted_value,
                )
            )
        elif sort_mode == "value_ratio":
            def _ratio_key(c: UpgradeCandidate) -> tuple[float, float, float]:
                price = max(0.05, float(c.listing.exalted_value or 0.0))
                base_val = c.candidate_primary if (is_custom and c.candidate_primary > 0) else max(0.0, c.score)
                return (-(base_val / price), -base_val, price)
            candidates.sort(key=_ratio_key)
        elif sort_mode in cls._METRIC_SORT_KEYS:
            m_key, descending = cls._METRIC_SORT_KEYS[sort_mode]
            if descending:
                candidates.sort(
                    key=lambda c: (
                        -float(extract_item_metrics(c.item).get(m_key, 0.0)),
                        -c.score,
                        c.listing.exalted_value,
                    )
                )
            else:
                # For req_lvl_asc put 0/missing at the bottom if others exist
                candidates.sort(
                    key=lambda c: (
                        1 if float(extract_item_metrics(c.item).get(m_key, 0.0)) <= 0 else 0,
                        float(extract_item_metrics(c.item).get(m_key, 0.0)),
                        -c.score,
                        c.listing.exalted_value,
                    )
                )
        elif sort_mode in ("power_desc", "best_in_budget"):
            if is_custom:
                candidates.sort(key=lambda c: (-c.candidate_primary, -c.score, c.listing.exalted_value))
            else:
                candidates.sort(key=lambda c: (-c.score, c.listing.exalted_value))
        else:
            candidates.sort(key=lambda c: (-c.score, c.listing.exalted_value))

    def build_upgrade_query(
        self,
        item: ParsedItem,
        filter_rows: list[TradeFilterRow],
        options: UpgradeSearchOptions,
    ) -> dict[str, Any]:
        price_cur = None if options.budget_currency == "exalted_eq" else options.budget_currency
        target_cls = options.item_class_override or item.item_class
        sort_order = self._resolve_sort_order(options.sort_mode, target_cls, max_budget=options.max_budget)
        target_item = item
        if options.item_class_override and options.item_class_override != item.item_class:
            target_item = replace(item, item_class=options.item_class_override)
        return self.matcher.build_trade_query(
            item=target_item,
            filter_rows=filter_rows,
            use_base_type=options.same_base_only,
            match_all=options.match_all_mods,
            instant_only=options.instant_only,
            max_price=options.max_budget if options.max_budget > 0 else None,
            price_currency=price_cur,
            max_req_level=options.max_level if (options.max_level and options.max_level > 0) else None,
            sort_order=sort_order,
            include_uniques=options.include_uniques,
            upgrade_search=True,
            name_query=options.name_query,
        )

    def build_custom_query(
        self,
        item_class: str,
        filter_rows: list[TradeFilterRow],
        options: UpgradeSearchOptions,
    ) -> dict[str, Any]:
        """Seçilen slot/sınıf ve özel affix/suffix filtreleriyle Trade2 sorgu JSON'u oluşturur."""
        price_cur = None if options.budget_currency == "exalted_eq" else options.budget_currency
        target_cls = options.item_class_override or item_class or "All Weapons"
        sort_order = self._resolve_sort_order(options.sort_mode, target_cls, max_budget=options.max_budget)
        placeholder = ParsedItem(
            raw_text="",
            item_class=target_cls,
            rarity="Rare",
            name="",
            base_type="",
        )
        return self.matcher.build_trade_query(
            item=placeholder,
            filter_rows=filter_rows,
            use_base_type=False,
            match_all=options.match_all_mods,
            instant_only=options.instant_only,
            max_price=options.max_budget if options.max_budget > 0 else None,
            price_currency=price_cur,
            max_req_level=options.max_level if (options.max_level and options.max_level > 0) else None,
            sort_order=sort_order,
            include_uniques=(options.rarity_filter in ("any", "unique")),
            upgrade_search=True,
            name_query=options.name_query,
            rarity_filter=options.rarity_filter,
        )

    def compare_candidate(
        self,
        current: ParsedItem,
        listing: TradeListing,
        primary_metric: str = "auto",
        *,
        build_profile: BuildProfile | None = None,
        keep_caps_and_reqs: bool = False,
    ) -> UpgradeCandidate:
        """Aday eşyayı mevcut giyilen eşyayla stat bazında kıyaslar."""
        cand = listing.parsed_item or ParsedItem(raw_text=listing.item_name, name=listing.item_name)
        m_cur = extract_item_metrics(current)
        m_cand = extract_item_metrics(cand)

        is_caster = current.item_class in _CASTER_WEAPON_CLASSES
        is_atk = (not is_caster) and (
            (current.item_class in ATTACK_WEAPON_CLASSES)
            or (m_cur["dps"] > 0 and m_cur["total_def"] <= 0)
        )
        if primary_metric in ("dps", "pdps", "edps"):
            p_key = primary_metric
            p_label = t(f"upg.metric.{p_key}")
            cur_p, cand_p = m_cur[p_key], m_cand[p_key]
            p_unit = " DPS"
        elif is_atk and primary_metric == "auto" and m_cur["dps"] > 0:
            p_key, p_label, p_unit = "dps", t("upg.metric.dps"), " DPS"
            cur_p, cand_p = m_cur["dps"], m_cand["dps"]
        elif (primary_metric == "defence" or (m_cur["total_def"] > 0 and primary_metric == "auto")):
            if m_cur["energy_shield"] > 0 and m_cur["armour"] == 0 and m_cur["evasion"] == 0:
                p_key, p_label, p_unit = "energy_shield", "Energy Shield", " ES"
            elif m_cur["armour"] > 0 and m_cur["evasion"] == 0 and m_cur["energy_shield"] == 0:
                p_key, p_label, p_unit = "armour", "Armour", " AR"
            elif m_cur["evasion"] > 0 and m_cur["armour"] == 0 and m_cur["energy_shield"] == 0:
                p_key, p_label, p_unit = "evasion", "Evasion", " EV"
            else:
                p_key, p_label, p_unit = "total_def", t("upg.metric.total_def"), ""
            cur_p, cand_p = m_cur[p_key], m_cand[p_key]
        else:
            p_label, p_unit = t("upg.metric.power_score"), ""
            cur_p = _composite_power_score(m_cur)
            cand_p = _composite_power_score(m_cand)

        gain_pct: float | None = None
        if cur_p > 0:
            gain_pct = round(((cand_p - cur_p) / cur_p) * 100.0, 1)

        # Tüm metrik farkları (Artı & Eksi)
        tracked: tuple[tuple[str, str, str, int], ...] = (
            ("dps", t("upg.metric.dps"), "", 1),
            ("pdps", t("upg.metric.pdps"), "", 1),
            ("edps", t("upg.metric.edps"), "", 1),
            ("aps", t("upg.stat.aps"), "", 2),
            ("crit", t("upg.stat.crit"), "%", 2),
            ("armour", "Armour", "", 0),
            ("evasion", "Evasion", "", 0),
            ("energy_shield", "Energy Shield", "", 0),
            ("spirit", "Spirit", "", 0),
            ("life", t("upg.stat.life"), "", 0),
            ("ele_res", t("upg.stat.ele_res"), "%", 0),
            ("chaos_res", "Chaos Res", "%", 0),
            ("all_res", t("upg.stat.all_res"), "%", 0),
            ("move_speed", t("upg.stat.move_speed"), "%", 0),
            ("skill_levels", t("upg.stat.skill_levels"), "", 0),
            ("spell_damage", t("upg.stat.spell_damage"), "%", 0),
            ("cast_speed", t("upg.stat.cast_speed"), "%", 0),
            ("attributes", t("upg.stat.attributes"), "", 0),
            ("sockets", "Sockets", "", 0),
            ("req_level", "Req Lv", "", 0),
            ("req_str", "Req Str", "", 0),
            ("req_dex", "Req Dex", "", 0),
            ("req_int", "Req Int", "", 0),
        )
        req_keys = {"req_level", "req_str", "req_dex", "req_int"}

        deltas: list[UpgradeStatDelta] = []
        pros: list[str] = []
        cons: list[str] = []
        for key, lbl, unit, dec in tracked:
            c0 = m_cur[key]
            c1 = m_cand[key]
            if c0 == 0 and c1 == 0:
                continue
            d = round(c1 - c0, dec if dec > 0 else 1)
            deltas.append(UpgradeStatDelta(label=lbl, current_val=c0, candidate_val=c1, delta=d, unit=unit))
            if abs(d) < (0.04 if dec == 2 else 0.5):
                continue
            val_str = f"{abs(d):.{dec}f}" if dec > 0 else f"{int(round(abs(d)))}"
            if key in req_keys:
                if d > 0:
                    cons.append(f"+{val_str}{unit} {lbl}")
                continue
            if d > 0:
                pros.append(f"+{val_str}{unit} {lbl}")
            else:
                cons.append(f"-{val_str}{unit} {lbl}")

        loss_penalty = (
            max(0.0, m_cur["ele_res"] - m_cand["ele_res"]) * 0.25
            + max(0.0, m_cur["chaos_res"] - m_cand["chaos_res"]) * 0.25
            + max(0.0, m_cur["life"] - m_cand["life"]) * 0.15
            + max(0.0, m_cur["skill_levels"] - m_cand["skill_levels"]) * 20.0
            + max(0.0, m_cur["move_speed"] - m_cand["move_speed"]) * 1.0
            + max(0.0, m_cur["spirit"] - m_cand["spirit"]) * 0.5
            + max(0.0, m_cur["spell_damage"] - m_cand["spell_damage"]) * 0.3
            + max(0.0, m_cur["cast_speed"] - m_cand["cast_speed"]) * 0.8
            + max(0.0, m_cur["sockets"] - m_cand["sockets"]) * 5.0
        )

        bonus_pts = (
            max(0.0, m_cand["life"] - m_cur["life"]) * 0.15
            + max(0.0, m_cand["ele_res"] - m_cur["ele_res"]) * 0.25
            + max(0.0, m_cand["chaos_res"] - m_cur["chaos_res"]) * 0.25
            + max(0.0, m_cand["skill_levels"] - m_cur["skill_levels"]) * 20.0
        )

        build_issues: list[str] = []
        build_penalty = 0.0
        if build_profile is not None:
            from .build_profile import evaluate_item_against_build

            cap_res = evaluate_item_against_build(cand, build_profile, replaced_item=current)
            if not cap_res.ok:
                build_issues = list(cap_res.cap_breaks) + list(cap_res.req_fails)
                per_issue = 50.0 if keep_caps_and_reqs else 15.0
                build_penalty = per_issue * len(build_issues)
                cons = build_issues + cons

        score = round((gain_pct if gain_pct is not None else 0.0) + bonus_pts - loss_penalty - build_penalty, 1)

        eff_gain = gain_pct if gain_pct is not None else score
        if eff_gain >= 25.0:
            verdict = "big_upgrade"
        elif eff_gain >= 5.0:
            verdict = "upgrade"
        elif eff_gain > -5.0:
            verdict = "sidegrade"
        else:
            verdict = "uncertain"
        if build_issues and keep_caps_and_reqs and verdict in ("big_upgrade", "upgrade"):
            verdict = "uncertain"
        verdict_lbl = upgrade_verdict_label(verdict)

        return UpgradeCandidate(
            listing=listing,
            item=cand,
            primary_label=p_label,
            current_primary=round(cur_p, 1),
            candidate_primary=round(cand_p, 1),
            primary_gain_pct=gain_pct,
            score=score,
            deltas=deltas,
            pros=pros[:4],
            cons=cons[:3],
            verdict=verdict,  # type: ignore[arg-type]
            verdict_label=verdict_lbl,
        )

    def _custom_candidate_from_listing(
        self,
        item_class: str,
        listing: TradeListing,
        options: UpgradeSearchOptions,
    ) -> UpgradeCandidate:
        from .models import ModOrigin

        cand = listing.parsed_item or ParsedItem(
            raw_text=listing.item_name,
            name=listing.item_name,
            item_class=item_class,
        )
        m = extract_item_metrics(cand)

        sort_primary_labels: dict[str, tuple[str, str]] = {
            "pdps_desc": ("pdps", t("upg.metric.pdps")),
            "dps_desc": ("dps", t("upg.metric.dps")),
            "edps_desc": ("edps", "Elemental DPS"),
            "aps_desc": ("aps", "APS"),
            "crit_desc": ("crit", "Crit %"),
            "spell_desc": ("spell_damage", "Spell %"),
            "cast_desc": ("cast_speed", "Cast %"),
            "skill_desc": ("skill_levels", "+Skill"),
            "def_desc": ("total_def", t("upg.metric.total_def")),
            "ar_desc": ("armour", "Armour"),
            "ev_desc": ("evasion", "Evasion"),
            "es_desc": ("energy_shield", "ES"),
            "block_desc": ("block", "Block %"),
            "life_desc": ("life", t("upg.stat.life")),
            "res_desc": ("ele_res", t("upg.stat.ele_res")),
            "chaos_res_desc": ("chaos_res", "Chaos Res %"),
            "spirit_desc": ("spirit", "Spirit"),
            "attr_desc": ("attributes", "Attr"),
            "move_desc": ("move_speed", "Move %"),
            "sockets_desc": ("sockets", "Sockets"),
        }
        chosen_metric = sort_primary_labels.get(options.sort_mode)
        if chosen_metric and m.get(chosen_metric[0], 0.0) > 0:
            p_label = chosen_metric[1]
            cand_p = float(m[chosen_metric[0]])
        elif options.sort_mode == "ilvl_desc" and (cand.item_level or listing.item_level):
            p_label = "iLvl"
            cand_p = float(cand.item_level or listing.item_level or 0)
        elif options.sort_mode == "req_lvl_asc" and m["req_level"] > 0:
            p_label = "Req Lv"
            cand_p = m["req_level"]
        elif (options.sort_mode == "pdps_desc" or options.primary_metric == "pdps") and m["pdps"] > 0:
            p_label = t("upg.metric.pdps")
            cand_p = m["pdps"]
        elif m["dps"] > 0:
            p_label = t("upg.metric.dps")
            cand_p = m["dps"]
        elif m["total_def"] > 0:
            if m["energy_shield"] > 0 and m["armour"] == 0 and m["evasion"] == 0:
                p_label, cand_p = "Energy Shield", m["energy_shield"]
            elif m["armour"] > 0 and m["evasion"] == 0 and m["energy_shield"] == 0:
                p_label, cand_p = "Armour", m["armour"]
            elif m["evasion"] > 0 and m["armour"] == 0 and m["energy_shield"] == 0:
                p_label, cand_p = "Evasion", m["evasion"]
            else:
                p_label, cand_p = t("upg.metric.total_def"), m["total_def"]
        else:
            p_label = t("upg.metric.power_score")
            cand_p = _composite_power_score(m)

        stat_deltas: list[UpgradeStatDelta] = []
        if m["dps"] > 0:
            stat_deltas.append(UpgradeStatDelta(label=t("upg.metric.dps"), current_val=0.0, candidate_val=m["dps"], delta=m["dps"]))
        if m["pdps"] > 0:
            stat_deltas.append(UpgradeStatDelta(label=t("upg.metric.pdps"), current_val=0.0, candidate_val=m["pdps"], delta=m["pdps"]))
        if m["aps"] > 0:
            stat_deltas.append(UpgradeStatDelta(label="APS", current_val=0.0, candidate_val=m["aps"], delta=m["aps"]))
        if m["armour"] > 0:
            stat_deltas.append(UpgradeStatDelta(label="Armour", current_val=0.0, candidate_val=m["armour"], delta=m["armour"]))
        if m["evasion"] > 0:
            stat_deltas.append(UpgradeStatDelta(label="Evasion", current_val=0.0, candidate_val=m["evasion"], delta=m["evasion"]))
        if m["energy_shield"] > 0:
            stat_deltas.append(UpgradeStatDelta(label="ES", current_val=0.0, candidate_val=m["energy_shield"], delta=m["energy_shield"]))
        if m["life"] > 0:
            stat_deltas.append(UpgradeStatDelta(label=t("upg.stat.life"), current_val=0.0, candidate_val=m["life"], delta=m["life"]))
        if m["ele_res"] > 0:
            stat_deltas.append(UpgradeStatDelta(label=t("upg.stat.ele_res"), current_val=0.0, candidate_val=m["ele_res"], delta=m["ele_res"], unit="%"))
        if m["chaos_res"] > 0:
            stat_deltas.append(UpgradeStatDelta(label="Chaos Res", current_val=0.0, candidate_val=m["chaos_res"], delta=m["chaos_res"], unit="%"))
        if m["spirit"] > 0:
            stat_deltas.append(UpgradeStatDelta(label="Spirit", current_val=0.0, candidate_val=m["spirit"], delta=m["spirit"]))
        if m["move_speed"] > 0:
            stat_deltas.append(UpgradeStatDelta(label="Move", current_val=0.0, candidate_val=m["move_speed"], delta=m["move_speed"], unit="%"))

        anoint_mods: list[str] = []
        other_mods: list[str] = []
        for mod in cand.mods:
            if mod.origin == ModOrigin.RUNE:
                continue
            txt = mod.clean_text.strip()
            if mod.origin == ModOrigin.ENCHANT and txt.lower().startswith("allocates "):
                from .i18n import get_language
                from .notable_passives import format_notable_display, resolve_notable_from_text

                nb = resolve_notable_from_text(txt)
                if nb is not None:
                    anoint_mods.append(f"✦ Allocates {format_notable_display(nb, get_language())}")
                else:
                    anoint_mods.append(f"✦ {txt}")
            else:
                other_mods.append(mod.clean_text)
        key_mods = anoint_mods + other_mods
        score = round(_composite_power_score(m) + cand_p, 1)
        return UpgradeCandidate(
            listing=listing,
            item=cand,
            primary_label=p_label,
            current_primary=0.0,
            candidate_primary=round(cand_p, 1),
            primary_gain_pct=None,
            score=score,
            deltas=stat_deltas[:6],
            pros=key_mods[:4],
            cons=[],
            verdict="upgrade",
            verdict_label=cand.rarity or "Rare",
        )

    def search_custom(
        self,
        item_class: str,
        filter_rows: list[TradeFilterRow],
        options: UpgradeSearchOptions,
        league: str,
        rates: CurrencyRates,
    ) -> UpgradeSearchResult:
        """Mevcut eşya olmadan, kullanıcının seçtiği stat ve affix'lerle Trade2'de ilan arar."""
        self.trade.set_poesessid(self.config.poesessid)
        payload = self.build_custom_query(item_class, filter_rows, options)
        res = self.trade.search_and_fetch(
            league=league,
            query_payload=payload,
            rates=rates,
            max_listings=20,
            exclude_account=self.config.account_name,
            sort_by_price=(options.sort_mode == "price_asc"),
        )
        target_cls = options.item_class_override or item_class or "All Weapons"
        placeholder = ParsedItem(raw_text="", item_class=target_cls, rarity="Rare")
        if res.error:
            return UpgradeSearchResult(
                current_item=placeholder,
                league=league,
                query_id=res.query_id,
                total=res.total,
                trade_url=res.trade_url,
                error=res.error,
            )

        candidates = [
            self._custom_candidate_from_listing(target_cls, lst, options)
            for lst in res.listings
        ]
        self._sort_candidates(candidates, options.sort_mode, is_custom=True)

        return UpgradeSearchResult(
            current_item=placeholder,
            league=league,
            query_id=res.query_id,
            total=res.total,
            trade_url=res.trade_url,
            candidates=candidates,
            warning=res.warning,
        )

    def search_upgrades(
        self,
        current_item: ParsedItem,
        filter_rows: list[TradeFilterRow],
        options: UpgradeSearchOptions,
        league: str,
        rates: CurrencyRates,
        *,
        build_profile: BuildProfile | None = None,
        keep_caps_and_reqs: bool = False,
    ) -> UpgradeSearchResult:
        """Trade2 üzerinden bütçe içindeki daha iyi adayları çeker ve kıyaslayıp sıralar."""
        self.trade.set_poesessid(self.config.poesessid)

        eff_profile = build_profile if build_profile is not None else getattr(options, "build_profile", None)
        eff_keep_caps = bool(keep_caps_and_reqs or getattr(options, "keep_caps_and_reqs", False))

        target_cls = options.item_class_override or current_item.item_class
        want_2h_parry_multi = (
            target_cls == "Two Hand Swords"
            and not options.name_query.strip()
            and not options.same_base_only
            and any(
                r.enabled
                and r.filter_kind == "intrinsic_skill"
                and r.label.strip().lower() == "grants skill: parry"
                for r in filter_rows
            )
            and (options.max_level is None or options.max_level >= 79)
        )

        if want_2h_parry_multi:
            merged_listings: list[TradeListing] = []
            seen_ids: set[str] = set()
            total_sum = 0
            first_qid = ""
            first_url = ""
            warnings: list[str] = []
            last_error: str | None = None

            for base_name in ("Balanced Longsword", "Flourished Longsword"):
                sub_opts = replace(options, name_query=base_name)
                sub_payload = self.build_upgrade_query(current_item, filter_rows, sub_opts)
                sub_res = self.trade.search_and_fetch(
                    league=league,
                    query_payload=sub_payload,
                    rates=rates,
                    max_listings=12,
                    exclude_account=self.config.account_name,
                    sort_by_price=(options.sort_mode == "price_asc"),
                )
                if not first_url and sub_res.trade_url:
                    first_url = sub_res.trade_url
                if sub_res.error:
                    last_error = f"{base_name}: {sub_res.error}"
                    continue
                if not first_qid and sub_res.query_id:
                    first_qid = sub_res.query_id
                    first_url = sub_res.trade_url
                total_sum += sub_res.total
                if sub_res.warning:
                    warnings.append(sub_res.warning)
                for lst in sub_res.listings:
                    if lst.listing_id not in seen_ids:
                        seen_ids.add(lst.listing_id)
                        merged_listings.append(lst)

            if not merged_listings and last_error and total_sum == 0:
                return UpgradeSearchResult(
                    current_item=current_item,
                    league=league,
                    query_id=first_qid,
                    total=0,
                    trade_url=first_url,
                    error=last_error,
                )
            if last_error:
                warnings.append(last_error)

            candidates = [
                self.compare_candidate(
                    current_item,
                    lst,
                    primary_metric=options.primary_metric,
                    build_profile=eff_profile,
                    keep_caps_and_reqs=eff_keep_caps,
                )
                for lst in merged_listings
            ]
            self._sort_candidates(candidates, options.sort_mode, is_custom=False)
            return UpgradeSearchResult(
                current_item=current_item,
                league=league,
                query_id=first_qid,
                total=total_sum,
                trade_url=first_url,
                candidates=candidates,
                warning=" · ".join(warnings) if warnings else None,
            )

        payload = self.build_upgrade_query(current_item, filter_rows, options)
        res = self.trade.search_and_fetch(
            league=league,
            query_payload=payload,
            rates=rates,
            max_listings=20,
            exclude_account=self.config.account_name,
            sort_by_price=(options.sort_mode == "price_asc"),
        )
        if res.error:
            return UpgradeSearchResult(
                current_item=current_item,
                league=league,
                query_id=res.query_id,
                total=res.total,
                trade_url=res.trade_url,
                error=res.error,
            )

        candidates = [
            self.compare_candidate(
                current_item,
                lst,
                primary_metric=options.primary_metric,
                build_profile=eff_profile,
                keep_caps_and_reqs=eff_keep_caps,
            )
            for lst in res.listings
        ]

        self._sort_candidates(candidates, options.sort_mode, is_custom=False)

        return UpgradeSearchResult(
            current_item=current_item,
            league=league,
            query_id=res.query_id,
            total=res.total,
            trade_url=res.trade_url,
            candidates=candidates,
            warning=res.warning,
        )
