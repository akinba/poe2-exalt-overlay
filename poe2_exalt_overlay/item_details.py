"""PoE2DB tabanlı eşya detay çekme, önbellekleme ve Piyasa Gezgini önizleme derleyici."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import tempfile
import threading
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import quote as url_quote

import httpx

from . import __version__
from .config import get_cache_dir
from .models import EconomyQuote, ItemMod, ModOrigin, ParsedItem, TradeListing

POE2DB_ITEM_BASE = "https://poe2db.tw"
POSITIVE_CACHE_TTL_SEC = 7 * 24 * 3600.0
NEGATIVE_CACHE_TTL_SEC = 15 * 60.0

_TRAILING_TAG_RE = re.compile(r"\s*(?:\([^)]*\)|\[[^\]]*\])\s*$")
_MULTI_WS_RE = re.compile(r"[ \t\f\v]+")
_LEVEL_REQ_RE = re.compile(r"(?:level|seviye|等级)\s*[:：]?\s*(\d+)", re.IGNORECASE)
_STR_REQ_RE = re.compile(r"(\d+)\s*(?:str|strength|kuv|kuvvet|力量)", re.IGNORECASE)
_DEX_REQ_RE = re.compile(r"(\d+)\s*(?:dex|dexterity|çvk|çeviklik|敏捷)", re.IGNORECASE)
_INT_REQ_RE = re.compile(r"(\d+)\s*(?:int|intelligence|zek|zeka|智慧)", re.IGNORECASE)
_SCALAR_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_ITEMBOX_IMG_RE = re.compile(
    r'<div[^>]*class="[^"]*\bitemboximage\b[^"]*"[^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')

_POPUP_RARITY_MAP: tuple[tuple[str, str], ...] = (
    ("uniquepopup", "Unique"),
    ("gempopup", "Gem"),
    ("currencypopup", "Currency"),
    ("rarepopup", "Rare"),
    ("magicpopup", "Magic"),
    ("normalpopup", "Normal"),
)

_MOD_CLASS_ORIGIN: dict[str, ModOrigin] = {
    "implicitmod": ModOrigin.IMPLICIT,
    "bondedmod": ModOrigin.RUNE,
    "enchantmod": ModOrigin.ENCHANT,
    "fracturedmod": ModOrigin.FRACTURED,
    "explicitmod": ModOrigin.EXPLICIT,
    "desecratedmod": ModOrigin.DESECRATED,
    "craftedmod": ModOrigin.CRAFTED,
}

_VOID_TAGS = frozenset({"br", "img", "hr", "input", "meta", "link", "source", "area", "base", "col", "embed", "param", "track", "wbr"})


def poe2db_lang_code(lang: str | None) -> str:
    low = (lang or "").strip().lower()
    if low.startswith("tr"):
        return "tr"
    if low.startswith("zh") or low.startswith("cn"):
        return "cn"
    return "us"


def normalize_market_subject_key(name: str, base_type: str = "") -> str:
    raw = name if (name or "").strip() else base_type
    cleaned = str(raw or "").strip().lower().replace("’", "'").replace("‘", "'")
    return " ".join(cleaned.split())


def _strip_trailing_tags(text: str) -> str:
    out = str(text or "").strip()
    while True:
        nxt = _TRAILING_TAG_RE.sub("", out).strip()
        if nxt == out:
            break
        out = nxt
    return out


def _slug_variants_for_single(label: str) -> list[str]:
    base = _strip_trailing_tags(label).replace("’", "'").replace("‘", "'").strip()
    if not base:
        return []
    out: list[str] = []
    # Canonical poe2db slug removes apostrophes (e.g. Quipolatls_Thesis, Painters_Servant)
    no_apos = re.sub(r"[\s]+", "_", base.replace("'", "")).strip("_")
    no_apos = re.sub(r"_+", "_", no_apos)
    if no_apos:
        out.append(no_apos)
    if "'" in base:
        with_apos = re.sub(r"\s+", "_", base).strip("_")
        with_apos = re.sub(r"_+", "_", with_apos)
        quoted = url_quote(with_apos, safe="_-()")
        if quoted and quoted not in out:
            out.append(quoted)
    return out


def poe2db_slug_candidates(
    name: str,
    base_type: str = "",
    *,
    allow_base_fallback: bool = False,
) -> list[str]:
    seen: list[str] = []
    for cand in _slug_variants_for_single(name):
        if cand not in seen:
            seen.append(cand)
    if allow_base_fallback and base_type and normalize_market_subject_key(base_type) != normalize_market_subject_key(name):
        for cand in _slug_variants_for_single(base_type):
            if cand not in seen:
                seen.append(cand)
    return seen


def _extract_popup_block(html_text: str) -> tuple[str, str]:
    """İlk ``newItemPopup`` bloğunu ve hemen ardından gelen HTML parçasını döner."""
    m = re.search(r'<div\b[^>]*class="[^"]*\bnewItemPopup\b[^"]*"[^>]*>', html_text, re.IGNORECASE)
    if not m:
        return "", ""
    start = m.start()
    tag_re = re.compile(r"<(/?)div\b[^>]*>", re.IGNORECASE)
    depth = 0
    end = len(html_text)
    for tm in tag_re.finditer(html_text, start):
        if tm.group(1) == "/":
            depth -= 1
            if depth <= 0:
                end = tm.end()
                break
        else:
            depth += 1
    return html_text[start:end], html_text[end : end + 1500]


def _extract_itembox_icon(tail_html: str) -> str:
    m = _ITEMBOX_IMG_RE.search(tail_html or "")
    if not m:
        return ""
    for img_tag in _IMG_TAG_RE.findall(m.group(1)):
        attrs = {k.lower(): (v1 if v1 is not None else v2) for k, v1, v2 in _ATTR_RE.findall(img_tag)}
        cls_tokens = set((attrs.get("class") or "").lower().split())
        if "supporticon" in cls_tokens:
            continue
        src = html.unescape((attrs.get("src") or "").strip())
        if src.startswith("//"):
            src = f"https:{src}"
        if src.startswith(("http://", "https://")):
            return src
    return ""


def _clean_inline_line(raw: str) -> str:
    txt = html.unescape(raw or "")
    txt = txt.replace("\u00a0", " ")
    txt = txt.replace("—", "-").replace("–", "-")
    txt = _MULTI_WS_RE.sub(" ", txt).strip()
    return txt


class _PoE2DBPopupParser(HTMLParser):
    """``div.newItemPopup`` HTML'ini yapısal alanlara ayırır (saf stdlib)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rarity: str = ""
        self.item_names: list[tuple[bool, str]] = []  # (is_type_line, text)
        self.properties: list[tuple[str, bool]] = []  # (raw_text, has_augmented)
        self.requirements_lines: list[str] = []
        self.mods: list[tuple[ModOrigin, str]] = []
        self.sec_descr_lines: list[str] = []
        self.descr_lines: list[str] = []
        self.flavour_lines: list[str] = []
        self.corrupted: bool = False

        self._stack: list[tuple[str, set[str]]] = []
        self._active_role: str | None = None
        self._active_depth: int = 0
        self._active_origin: ModOrigin | None = None
        self._active_is_typeline: bool = False
        self._active_has_aug: bool = False
        self._buf: list[str] = []

    def _flush_active(self) -> None:
        if self._active_role is None:
            return
        raw_joined = "".join(self._buf)
        split_lines = [_clean_inline_line(ln) for ln in raw_joined.splitlines()]
        non_empty = [ln for ln in split_lines if ln]
        single_line = _clean_inline_line(" ".join(non_empty))

        role = self._active_role
        if role == "itemname" and single_line:
            self.item_names.append((self._active_is_typeline, single_line))
        elif role == "property" and single_line:
            self.properties.append((single_line, self._active_has_aug))
        elif role == "requirements" and single_line:
            self.requirements_lines.append(single_line)
        elif role == "mod" and self._active_origin is not None and single_line:
            self.mods.append((self._active_origin, single_line))
        elif role == "secdescr" and non_empty:
            self.sec_descr_lines.extend(non_empty)
        elif role == "descr" and non_empty:
            self.descr_lines.extend(non_empty)
        elif role == "flavour" and non_empty:
            self.flavour_lines.extend(non_empty)
        elif role == "corrupted":
            self.corrupted = True

        self._active_role = None
        self._active_depth = 0
        self._active_origin = None
        self._active_is_typeline = False
        self._active_has_aug = False
        self._buf.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t_low = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        classes = set(attr_map.get("class", "").lower().split())

        if t_low == "br":
            if self._active_role is not None:
                self._buf.append("\n")
            return
        if t_low in _VOID_TAGS:
            return

        if "newitempopup" in classes and not self.rarity:
            for cls_key, rarity_name in _POPUP_RARITY_MAP:
                if cls_key in classes:
                    self.rarity = rarity_name
                    break

        self._stack.append((t_low, classes))
        cur_depth = len(self._stack)

        if self._active_role is not None:
            if "colouraugmented" in classes:
                self._active_has_aug = True
            return

        if t_low != "div":
            return
        if "itemname" in classes:
            self._active_role = "itemname"
            self._active_depth = cur_depth
            self._active_is_typeline = "typeline" in classes
            self._buf.clear()
        elif "property" in classes:
            self._active_role = "property"
            self._active_depth = cur_depth
            self._active_has_aug = "colouraugmented" in classes
            self._buf.clear()
        elif "requirements" in classes:
            self._active_role = "requirements"
            self._active_depth = cur_depth
            self._buf.clear()
        elif "secdescrtext" in classes:
            self._active_role = "secdescr"
            self._active_depth = cur_depth
            self._buf.clear()
        elif "flavourtext" in classes:
            self._active_role = "flavour"
            self._active_depth = cur_depth
            self._buf.clear()
        elif "descrtext" in classes or ("default" in classes and "fst-italic" in classes):
            self._active_role = "descr"
            self._active_depth = cur_depth
            self._buf.clear()
        elif "corrupted" in classes:
            self._active_role = "corrupted"
            self._active_depth = cur_depth
            self._buf.clear()
        else:
            for mod_cls, origin in _MOD_CLASS_ORIGIN.items():
                if mod_cls in classes:
                    self._active_role = "mod"
                    self._active_origin = origin
                    self._active_depth = cur_depth
                    self._buf.clear()
                    break

    def handle_endtag(self, tag: str) -> None:
        t_low = tag.lower()
        if t_low in _VOID_TAGS:
            return
        if not self._stack:
            return
        if self._active_role is not None and len(self._stack) == self._active_depth:
            self._flush_active()
        # Pop matching tag cleanly (tolerate minor unclosed tags)
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == t_low:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if self._active_role is not None:
            self._buf.append(data)


def parse_poe2db_item_html(
    html_text: str,
    *,
    fallback_name: str = "",
    fallback_base: str = "",
) -> ParsedItem | None:
    """PoE2DB eşya sayfasındaki ``newItemPopup`` kartını ``ParsedItem`` nesnesine çevirir."""
    if not html_text or "newItemPopup" not in html_text:
        return None
    popup_html, tail_html = _extract_popup_block(html_text)
    if not popup_html:
        return None

    parser = _PoE2DBPopupParser()
    parser.feed(popup_html)
    parser.close()

    name = ""
    type_line = ""
    for is_type_line, txt in parser.item_names:
        if is_type_line and not type_line:
            type_line = txt
        elif not is_type_line and not name:
            name = txt
    if not name and type_line:
        name = type_line
    elif not name and fallback_name:
        name = fallback_name
    base_type = type_line or fallback_base or name

    display_properties: list[tuple[str, list[tuple[str, int]]]] = []
    item_class = ""
    for raw_prop, has_aug in parser.properties:
        normalized = re.sub(r":{2,}", ":", raw_prop).strip()
        if not normalized:
            continue
        if ":" in normalized:
            p_name, p_val = normalized.split(":", 1)
            p_name = p_name.strip()
            p_val = p_val.strip()
            if p_name and p_val:
                v_type = 1 if has_aug else 0
                display_properties.append((p_name, [(p_val, v_type)]))
            else:
                display_properties.append((normalized, []))
        else:
            if not item_class:
                item_class = normalized
            display_properties.append((normalized, []))

    req_level: int | None = None
    req_str: int | None = None
    req_dex: int | None = None
    req_int: int | None = None
    for req_line in parser.requirements_lines:
        clean_req = re.sub(r":{2,}", ":", req_line).strip()
        m_lvl = _LEVEL_REQ_RE.search(clean_req)
        m_str = _STR_REQ_RE.search(clean_req)
        m_dex = _DEX_REQ_RE.search(clean_req)
        m_int = _INT_REQ_RE.search(clean_req)
        is_standard = bool(clean_req.lower().startswith(("requires", "gerektirdiği", "需求")))
        if is_standard:
            if m_lvl and req_level is None:
                req_level = int(m_lvl.group(1))
            if m_str and req_str is None:
                req_str = int(m_str.group(1))
            if m_dex and req_dex is None:
                req_dex = int(m_dex.group(1))
            if m_int and req_int is None:
                req_int = int(m_int.group(1))
        elif ":" in clean_req:
            r_name, r_val = clean_req.split(":", 1)
            if r_name.strip() and r_val.strip():
                display_properties.append((r_name.strip(), [(r_val.strip(), 0)]))
        else:
            display_properties.append((clean_req, []))

    mods: list[ItemMod] = []
    for origin, txt in parser.mods:
        vals = [float(v) for v in _SCALAR_RE.findall(txt)]
        mods.append(ItemMod(raw_text=txt, clean_text=txt, values=vals, origin=origin))

    sec_descr_text = "\n".join(parser.sec_descr_lines).strip()
    descr_text = "\n".join(parser.descr_lines).strip()
    flavour_text = list(parser.flavour_lines)
    icon_url = _extract_itembox_icon(tail_html)

    if not any((name, display_properties, mods, sec_descr_text, descr_text, flavour_text)):
        return None

    return ParsedItem(
        raw_text="",
        item_class=item_class,
        rarity=parser.rarity or "Normal",
        name=name,
        base_type=base_type,
        corrupted=parser.corrupted,
        mods=mods,
        req_level=req_level,
        req_str=req_str,
        req_dex=req_dex,
        req_int=req_int,
        icon_url=icon_url,
        display_properties=display_properties,
        sec_descr_text=sec_descr_text,
        descr_text=descr_text,
        flavour_text=flavour_text,
    )


def _parsed_item_to_dict(item: ParsedItem) -> dict[str, Any]:
    return {
        "item_class": item.item_class,
        "rarity": item.rarity,
        "name": item.name,
        "base_type": item.base_type,
        "item_level": item.item_level,
        "quality": item.quality,
        "corrupted": item.corrupted,
        "mods": [
            {
                "raw_text": m.raw_text,
                "clean_text": m.clean_text,
                "values": list(m.values),
                "origin": m.origin.value,
                "tier": m.tier,
                "affix_type": m.affix_type,
                "mod_name": m.mod_name,
            }
            for m in item.mods
        ],
        "req_level": item.req_level,
        "req_str": item.req_str,
        "req_dex": item.req_dex,
        "req_int": item.req_int,
        "icon_url": item.icon_url,
        "display_properties": [
            [pname, [[v_s, int(v_t)] for v_s, v_t in vals]]
            for pname, vals in item.display_properties
        ],
        "sec_descr_text": item.sec_descr_text,
        "descr_text": item.descr_text,
        "flavour_text": list(item.flavour_text),
    }


def _dict_to_parsed_item(data: dict[str, Any]) -> ParsedItem | None:
    if not isinstance(data, dict):
        return None
    mods: list[ItemMod] = []
    for m_raw in data.get("mods") or []:
        if not isinstance(m_raw, dict):
            continue
        origin_val = str(m_raw.get("origin") or ModOrigin.EXPLICIT.value)
        try:
            origin = ModOrigin(origin_val)
        except ValueError:
            origin = ModOrigin.EXPLICIT
        mods.append(
            ItemMod(
                raw_text=str(m_raw.get("raw_text") or ""),
                clean_text=str(m_raw.get("clean_text") or ""),
                values=[float(v) for v in (m_raw.get("values") or [])],
                origin=origin,
                tier=m_raw.get("tier"),
                affix_type=m_raw.get("affix_type"),
                mod_name=m_raw.get("mod_name"),
            )
        )
    display_properties: list[tuple[str, list[tuple[str, int]]]] = []
    for entry in data.get("display_properties") or []:
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            pname = str(entry[0])
            vals = [
                (str(pair[0]), int(pair[1]))
                for pair in (entry[1] or [])
                if isinstance(pair, (list, tuple)) and len(pair) == 2
            ]
            display_properties.append((pname, vals))
    return ParsedItem(
        raw_text="",
        item_class=str(data.get("item_class") or ""),
        rarity=str(data.get("rarity") or "Normal"),
        name=str(data.get("name") or ""),
        base_type=str(data.get("base_type") or ""),
        item_level=data.get("item_level"),
        quality=int(data.get("quality") or 0),
        corrupted=bool(data.get("corrupted")),
        mods=mods,
        req_level=data.get("req_level"),
        req_str=data.get("req_str"),
        req_dex=data.get("req_dex"),
        req_int=data.get("req_int"),
        icon_url=str(data.get("icon_url") or ""),
        display_properties=display_properties,
        sec_descr_text=str(data.get("sec_descr_text") or ""),
        descr_text=str(data.get("descr_text") or ""),
        flavour_text=[str(ln) for ln in (data.get("flavour_text") or []) if str(ln).strip()],
    )


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp_path: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            json.dump(payload, fh, ensure_ascii=False)
            fh.flush()
        os.replace(tmp_path, path)
    except OSError:
        pass
    finally:
        if tmp_path:
            try:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass


def _clone_parsed_item(item: ParsedItem) -> ParsedItem:
    return ParsedItem(
        raw_text=item.raw_text,
        item_class=item.item_class,
        rarity=item.rarity,
        name=item.name,
        base_type=item.base_type,
        item_level=item.item_level,
        quality=item.quality,
        corrupted=item.corrupted,
        unidentified=item.unidentified,
        mirrored=item.mirrored,
        sanctified=item.sanctified,
        unrevealed_desecrated=item.unrevealed_desecrated,
        stack_size=item.stack_size,
        max_stack=item.max_stack,
        gem_level=item.gem_level,
        rune_sockets=item.rune_sockets,
        weapon=item.weapon,
        armour=item.armour,
        mods=[
            ItemMod(
                raw_text=m.raw_text,
                clean_text=m.clean_text,
                values=list(m.values),
                origin=m.origin,
                tier=m.tier,
                affix_type=m.affix_type,
                mod_name=m.mod_name,
                roll_min=m.roll_min,
                roll_max=m.roll_max,
            )
            for m in item.mods
        ],
        pseudo_totals=dict(item.pseudo_totals),
        listed_price=item.listed_price,
        listed_currency=item.listed_currency,
        listed_note_type=item.listed_note_type,
        req_level=item.req_level,
        req_str=item.req_str,
        req_dex=item.req_dex,
        req_int=item.req_int,
        waystone_tier=item.waystone_tier,
        monster_level=item.monster_level,
        waystone_revives=item.waystone_revives,
        waystone_pack_size=item.waystone_pack_size,
        waystone_drop_chance=item.waystone_drop_chance,
        waystone_magic_monsters=item.waystone_magic_monsters,
        waystone_rare_monsters=item.waystone_rare_monsters,
        waystone_rarity=item.waystone_rarity,
        area_level=item.area_level,
        num_trials=item.num_trials,
        ultimatum_reward=item.ultimatum_reward,
        ultimatum_sacrifice=item.ultimatum_sacrifice,
        icon_url=item.icon_url,
        socket_icons=list(item.socket_icons),
        display_properties=[
            (pname, list(vals)) for pname, vals in item.display_properties
        ],
        note=item.note,
        sec_descr_text=item.sec_descr_text,
        descr_text=item.descr_text,
        flavour_text=list(item.flavour_text),
        grid_w=item.grid_w,
        grid_h=item.grid_h,
    )


def _infer_rarity_from_category(category: str) -> str:
    cat = (category or "").strip()
    if cat.startswith("Unique"):
        return "Unique"
    if "Gem" in cat:
        return "Gem"
    if cat in ("Fragments", "PrecursorTablets"):
        return "Normal"
    return "Currency"


def _item_has_rich_details(item: ParsedItem | None) -> bool:
    if item is None:
        return False
    return bool(item.mods or item.sec_descr_text or item.descr_text or item.flavour_text or len(item.display_properties) >= 2)


class ItemDetailsClient:
    """PoE2DB eşya açıklamalarını RAM + disk önbelleğiyle (7 gün TTL) çeken istemci."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        positive_ttl: float = POSITIVE_CACHE_TTL_SEC,
        negative_ttl: float = NEGATIVE_CACHE_TTL_SEC,
        timeout: float = 6.0,
    ) -> None:
        self._cache_dir: Path = cache_dir if cache_dir is not None else (get_cache_dir() / "item_details")
        self._positive_ttl = float(positive_ttl)
        self._negative_ttl = float(negative_ttl)
        self._timeout = float(timeout)
        self._lock = threading.RLock()
        self._mem_cache: dict[str, tuple[float, ParsedItem]] = {}
        self._neg_cache: dict[str, float] = {}

    @staticmethod
    def cache_key(quote: EconomyQuote, lang: str | None) -> str:
        return (
            f"{poe2db_lang_code(lang)}"
            f"|{normalize_market_subject_key(quote.name)}"
            f"|{normalize_market_subject_key(quote.base_type)}"
        )

    def _disk_path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return self._cache_dir / f"{digest}.json"

    def get_cached(self, quote: EconomyQuote, lang: str | None) -> ParsedItem | None:
        key = self.cache_key(quote, lang)
        now = time.time()
        with self._lock:
            entry = self._mem_cache.get(key)
            if entry is not None:
                ts, item = entry
                if now - ts <= self._positive_ttl:
                    return _clone_parsed_item(item)
                del self._mem_cache[key]

        disk_file = self._disk_path(key)
        try:
            if not disk_file.is_file():
                return None
            raw = disk_file.read_text(encoding="utf-8")
            doc = json.loads(raw)
        except (OSError, ValueError, TypeError):
            return None

        ts = float(doc.get("fetched_at") or 0.0) if isinstance(doc, dict) else 0.0
        if now - ts > self._positive_ttl:
            return None
        parsed = _dict_to_parsed_item(doc.get("item") if isinstance(doc, dict) else None)
        if parsed is None:
            return None
        with self._lock:
            if len(self._mem_cache) > 400:
                self._mem_cache.clear()
            self._mem_cache[key] = (ts, parsed)
        return _clone_parsed_item(parsed)

    def _store_cached(self, key: str, item: ParsedItem, *, fetched_at: float | None = None) -> None:
        ts = fetched_at if fetched_at is not None else time.time()
        with self._lock:
            if len(self._mem_cache) > 400:
                self._mem_cache.clear()
            self._mem_cache[key] = (ts, _clone_parsed_item(item))
            self._neg_cache.pop(key, None)
        _atomic_write_json(
            self._disk_path(key),
            {"fetched_at": ts, "item": _parsed_item_to_dict(item)},
        )

    def fetch_item_details(
        self,
        quote: EconomyQuote,
        lang: str | None,
        *,
        allow_network: bool = True,
        client: httpx.Client | None = None,
    ) -> ParsedItem | None:
        cached = self.get_cached(quote, lang)
        if cached is not None:
            return cached
        if not allow_network:
            return None

        key = self.cache_key(quote, lang)
        now = time.time()
        with self._lock:
            neg_ts = self._neg_cache.get(key)
            if neg_ts is not None and now - neg_ts <= self._negative_ttl:
                return None

        lang_code = poe2db_lang_code(lang)
        lang_order = [lang_code] if lang_code == "us" else [lang_code, "us"]
        slugs = poe2db_slug_candidates(
            quote.name,
            quote.base_type,
            allow_base_fallback=not (quote.category or "").startswith("Unique"),
        )
        if not slugs:
            return None

        headers = {"User-Agent": f"PoE2-Exalt-Overlay/{__version__}"}
        owns_client = client is None
        http_client = client or httpx.Client(
            timeout=self._timeout,
            follow_redirects=True,
            headers=headers,
        )
        best_item: ParsedItem | None = None
        try:
            for lcode in lang_order:
                for slug in slugs:
                    url = f"{POE2DB_ITEM_BASE}/{lcode}/{slug}"
                    try:
                        resp = http_client.get(url)
                    except Exception:
                        continue
                    if resp.status_code != 200 or not resp.text:
                        continue
                    parsed = parse_poe2db_item_html(
                        resp.text,
                        fallback_name=quote.name,
                        fallback_base=quote.base_type,
                    )
                    if parsed is None:
                        continue
                    if _item_has_rich_details(parsed):
                        self._store_cached(key, parsed)
                        return parsed
                    if best_item is None:
                        best_item = parsed
                if best_item is not None and lcode == "us":
                    break
        finally:
            if owns_client:
                try:
                    http_client.close()
                except Exception:
                    pass

        if best_item is not None:
            self._store_cached(key, best_item)
            return best_item

        with self._lock:
            if len(self._neg_cache) > 400:
                self._neg_cache.clear()
            self._neg_cache[key] = time.time()
        return None


def _subject_matches_quote(subject_key: str, quote: EconomyQuote) -> bool:
    s_norm = normalize_market_subject_key(subject_key)
    if not s_norm:
        return False
    q_name = normalize_market_subject_key(quote.name)
    q_base = normalize_market_subject_key(quote.base_type)
    candidates = {c for c in (q_name, q_base) if c}
    if q_name and q_base and q_name != q_base:
        candidates.add(normalize_market_subject_key(f"{quote.name} {quote.base_type}"))
        candidates.add(normalize_market_subject_key(f"{quote.name} ({quote.base_type})"))
    return s_norm in candidates


def _listing_matches_quote(listing: TradeListing, quote: EconomyQuote) -> bool:
    q_name = normalize_market_subject_key(quote.name)
    q_base = normalize_market_subject_key(quote.base_type)
    parsed = listing.parsed_item
    if parsed is not None:
        p_name = normalize_market_subject_key(parsed.name)
        p_base = normalize_market_subject_key(parsed.base_type)
        if q_name and q_name in (p_name, p_base):
            return True
        if (not q_name or not (quote.category or "").startswith("Unique")) and q_base and q_base in (p_name, p_base):
            return True
        if q_name and p_name and q_name in p_name:
            return True
        return False
    l_name = normalize_market_subject_key(listing.item_name)
    return bool(q_name and l_name and (q_name == l_name or q_name in l_name))


def build_market_quote_preview(
    quote: EconomyQuote,
    *,
    cached_item: ParsedItem | None = None,
    live_listings: list[TradeListing] | None = None,
    live_subject_key: str = "",
    known_unique_mods: list[Any] | None = None,
    category_display: str = "",
) -> tuple[ParsedItem, str]:
    """Piyasa Gezgini hover önizlemesi için en zengin eşleşen ``ParsedItem`` ve kaynak etiketini döner."""
    # Layer 1: Matching live Trade2 listing (strictly checked against stale cross-item listings)
    if live_listings and _subject_matches_quote(live_subject_key, quote):
        first = live_listings[0]
        if _listing_matches_quote(first, quote) and first.parsed_item is not None:
            item = _clone_parsed_item(first.parsed_item)
            if not item.icon_url:
                item.icon_url = first.icon_url or (cached_item.icon_url if cached_item else "") or quote.icon_url
            if cached_item is not None:
                if not item.sec_descr_text and cached_item.sec_descr_text:
                    item.sec_descr_text = cached_item.sec_descr_text
                if not item.descr_text and cached_item.descr_text:
                    item.descr_text = cached_item.descr_text
                if not item.flavour_text and cached_item.flavour_text:
                    item.flavour_text = list(cached_item.flavour_text)
            return item, "Trade2"

    # Layer 2: Cached PoE2DB item details
    if cached_item is not None:
        item = _clone_parsed_item(cached_item)
        if not item.icon_url and quote.icon_url:
            item.icon_url = quote.icon_url
        q_norm = normalize_market_subject_key(quote.name)
        c_norm = normalize_market_subject_key(item.name)
        if quote.name and c_norm and q_norm != c_norm:
            loc_name = item.name
            orig_base = item.base_type
            item.name = quote.name
            if orig_base and normalize_market_subject_key(orig_base) != c_norm:
                item.base_type = f"{loc_name} · {orig_base}"
            else:
                item.base_type = loc_name
        elif not item.name:
            item.name = quote.name
        if not item.base_type and quote.base_type:
            item.base_type = quote.base_type
        return item, "poe2db.tw"

    # Layer 3: Instant offline fallback from EconomyQuote + known unique templates
    rarity = _infer_rarity_from_category(quote.category)
    cat_txt = category_display or quote.category or ""
    props: list[tuple[str, list[tuple[str, int]]]] = []
    if cat_txt:
        props.append((cat_txt, []))
    if quote.variant:
        props.append((quote.variant, []))

    mods: list[ItemMod] = []
    for opt in known_unique_mods or []:
        lbl = str(getattr(opt, "label", "") or "").strip()
        if not lbl:
            continue
        origin_s = str(getattr(opt, "origin", "explicit") or "explicit").lower()
        origin = ModOrigin.IMPLICIT if origin_s == "implicit" else ModOrigin.EXPLICIT
        mods.append(ItemMod(raw_text=lbl, clean_text=lbl, origin=origin))

    fallback = ParsedItem(
        raw_text="",
        item_class=cat_txt,
        rarity=rarity,
        name=quote.name,
        base_type=quote.base_type if quote.base_type and quote.base_type != quote.name else "",
        corrupted=bool(quote.corrupted),
        mods=mods,
        icon_url=quote.icon_url or "",
        display_properties=props,
    )
    return fallback, (quote.source or "poe.ninja")
