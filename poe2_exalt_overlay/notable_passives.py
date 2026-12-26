"""PoE 2 Kolye Anoint (Allocates # / Liquid Emotions) çevrimdışı veritabanı ve pano ayrıştırıcı.

Saf Python modülü — Qt bağımlılığı yoktur.
"""

from __future__ import annotations

import json
import re
import sys
import threading
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .data_updater import resolve_data_file

ANOINTS_ENCHANT_STAT_ID = "enchant.stat_2954116742"
ANOINTS_EXPLICIT_STAT_ID = "explicit.stat_2954116742"

_TRADE_MARKUP_RE = re.compile(r"\[[^|\]]*\|([^\]]+)\]")
_BRACKET_ONLY_RE = re.compile(r"\[([^\]]+)\]")
_ORIGIN_SUFFIX_RE = re.compile(
    r"\s*\((?:enchant|implicit|explicit|efsun|örtük|açık|varsayılan|augmented|desecrated)\)\s*$",
    re.IGNORECASE,
)
_EN_ALLOCATES_RE = re.compile(r"^\s*allocates\s+(.+?)\s*$", re.IGNORECASE)
_TR_ALLOCATES_SUFFIX_RE = re.compile(
    r"^\s*(.+?)\s+(?:(?:önemli\s+)?pasif\s+)?(?:yeteneğini\s+|yetenek\s+)?dağıtır\.?\s*$",
    re.IGNORECASE,
)
_TR_ALLOCATES_PREFIX_RE = re.compile(r"^\s*dağıtır\s*:\s*(.+?)\s*$", re.IGNORECASE)
_NODE_ID_RE = re.compile(r"(?:node\s*id|passiveskillshash)\s*[:=#]?\s*(\d{2,6})", re.IGNORECASE)
_NUM_NORM_RE = re.compile(r"[-+]?\d+(?:[.,]\d+)?")

_SKIP_TITLE_EXACT = frozenset({
    "notable passive skill",
    "passive skill",
    "keystone passive skill",
    "keystone",
    "small passive skill",
    "normal",
    "magic",
    "rare",
    "unique",
    "önemli pasif yetenek",
    "pasif yetenek",
    "anahtar taş",
    "kilit taşı",
    "normal",
    "büyülü",
    "nadir",
    "eşsiz",
    "unallocated",
    "allocated",
    "atanmamış",
    "atanmış",
    "dağıtılmış",
    "dağıtılmamış",
})
_SKIP_TITLE_PREFIXES = (
    "item class:",
    "eşya sınıfı:",
    "öğe sınıfı:",
    "rarity:",
    "nadirlik:",
    "enderlik:",
    "requires:",
    "requirements:",
    "gerektirdiği:",
    "gereksinimler:",
    "item level:",
    "eşya seviyesi:",
    "öğe seviyesi:",
    "liquid emotions:",
    "sıvı duygular:",
    "distilled ",
    "damıtılmış ",
    "hold shift",
    "shift ",
    "alt ",
    "ctrl+",
    "note:",
    "not:",
    "--------",
    "{",
    "(",
    "+",
    "-",
    "%",
)


@dataclass(frozen=True)
class NotablePassive:
    option_id: int
    name: str
    tr_name: str = ""
    oils: tuple[str, ...] = ()
    stats_en: tuple[str, ...] = ()
    stats_tr: tuple[str, ...] = ()


def _tr_lower(text: str) -> str:
    return (
        str(text or "")
        .replace("İ", "i")
        .replace("I", "ı")
        .lower()
        .replace("’", "'")
        .replace("‘", "'")
    )


def _norm_name(text: str) -> str:
    s = _tr_lower(text)
    s = _TRADE_MARKUP_RE.sub(r"\1", s)
    s = _BRACKET_ONLY_RE.sub(r"\1", s)
    s = _ORIGIN_SUFFIX_RE.sub("", s)
    return " ".join(s.split()).strip(" \t\r\n.,:;\"'")


def _norm_stat_line(text: str) -> str:
    s = _tr_lower(text)
    s = _TRADE_MARKUP_RE.sub(r"\1", s)
    s = _BRACKET_ONLY_RE.sub(r"\1", s)
    s = _ORIGIN_SUFFIX_RE.sub("", s)
    s = _NUM_NORM_RE.sub("#", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip(" \t\r\n.,:;•◆-")


_LOCK = threading.RLock()
_LOADED = False
_NOTABLES: list[NotablePassive] = []
_BY_ID: dict[int, NotablePassive] = {}
_BY_EN_NAME: dict[str, NotablePassive] = {}
_BY_TR_NAME: dict[str, NotablePassive] = {}
_STAT_TO_NOTABLES: dict[str, list[NotablePassive]] = {}


def _rebuild_indices_locked(items: list[NotablePassive]) -> None:
    _NOTABLES.clear()
    _NOTABLES.extend(items)
    _BY_ID.clear()
    _BY_EN_NAME.clear()
    _BY_TR_NAME.clear()
    _STAT_TO_NOTABLES.clear()
    for n in _NOTABLES:
        _BY_ID[int(n.option_id)] = n
        en_k = _norm_name(n.name)
        if en_k:
            _BY_EN_NAME.setdefault(en_k, n)
        if n.tr_name:
            tr_k = _norm_name(n.tr_name)
            if tr_k:
                _BY_TR_NAME.setdefault(tr_k, n)
        seen_s: set[str] = set()
        for raw_ln in (*n.stats_en, *n.stats_tr):
            sk = _norm_stat_line(raw_ln)
            if len(sk) >= 10 and sk not in seen_s:
                seen_s.add(sk)
                _STAT_TO_NOTABLES.setdefault(sk, []).append(n)


def _bundled_notables_path() -> Path:
    hot = resolve_data_file("notable_passives.json")
    if hot is not None:
        return hot
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "poe2_exalt_overlay" / "data" / "notable_passives.json"
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / "data" / "notable_passives.json"


def _ensure_loaded() -> None:
    global _LOADED
    with _LOCK:
        if _LOADED:
            return
        _LOADED = True
        items: list[NotablePassive] = []
        try:
            path = _bundled_notables_path()
            if path.is_file():
                raw = path.read_text(encoding="utf-8")
                doc = json.loads(raw)
            else:
                doc = {}
        except (OSError, ValueError, TypeError):
            doc = {}

        if isinstance(doc, dict):
            raw_list = doc.get("notables") or []
        elif isinstance(doc, list):
            raw_list = doc
        else:
            raw_list = []

        for ent in raw_list:
            if not isinstance(ent, dict):
                continue
            try:
                opt_id = int(ent["id"])
            except (KeyError, ValueError, TypeError):
                continue
            name = str(ent.get("name") or "").strip()
            if not name:
                continue
            tr_name = str(ent.get("tr_name") or "").strip()
            oils = tuple(str(x).strip() for x in (ent.get("oils") or []) if str(x).strip())
            stats_en = tuple(str(x).strip() for x in (ent.get("stats_en") or []) if str(x).strip())
            stats_tr = tuple(str(x).strip() for x in (ent.get("stats_tr") or []) if str(x).strip())
            items.append(
                NotablePassive(
                    option_id=opt_id,
                    name=name,
                    tr_name=tr_name,
                    oils=oils,
                    stats_en=stats_en,
                    stats_tr=stats_tr,
                )
            )
        items.sort(key=lambda n: n.name.lower())
        _rebuild_indices_locked(items)


def reset_notable_passives_cache() -> None:
    global _LOADED
    with _LOCK:
        _LOADED = False
        _NOTABLES.clear()
        _BY_ID.clear()
        _BY_EN_NAME.clear()
        _BY_TR_NAME.clear()
        _STAT_TO_NOTABLES.clear()


def merge_live_notable_options(options: list[dict[str, Any]]) -> int:
    """Canlı Trade2 API'den gelen Notable option listesini mevcut TR/efekt verilerini kaybetmeden birleştirir."""
    if not options:
        return 0
    _ensure_loaded()
    added = 0
    with _LOCK:
        items_by_id = dict(_BY_ID)
        for opt in options:
            if not isinstance(opt, dict):
                continue
            try:
                opt_id = int(opt["id"])
            except (KeyError, ValueError, TypeError):
                continue
            txt = str(opt.get("text") or "").strip()
            if not txt:
                continue
            existing = items_by_id.get(opt_id)
            if existing is None:
                items_by_id[opt_id] = NotablePassive(option_id=opt_id, name=txt)
                added += 1
            elif existing.name != txt and _norm_name(existing.name) != _norm_name(txt):
                items_by_id[opt_id] = NotablePassive(
                    option_id=opt_id,
                    name=txt,
                    tr_name=existing.tr_name,
                    oils=existing.oils,
                    stats_en=existing.stats_en,
                    stats_tr=existing.stats_tr,
                )
        if added > 0:
            merged = sorted(items_by_id.values(), key=lambda n: n.name.lower())
            _rebuild_indices_locked(merged)
    return added


def all_notables() -> list[NotablePassive]:
    _ensure_loaded()
    with _LOCK:
        return list(_NOTABLES)


def get_notable_by_id(option_id: int) -> NotablePassive | None:
    _ensure_loaded()
    with _LOCK:
        return _BY_ID.get(int(option_id))


def notables_as_trade_options() -> list[dict[str, Any]]:
    _ensure_loaded()
    with _LOCK:
        return [{"id": n.option_id, "text": n.name} for n in _NOTABLES]


def format_notable_display(notable: NotablePassive, lang: str = "tr") -> str:
    low_lang = (lang or "tr").strip().lower()
    if low_lang.startswith("tr") and notable.tr_name and _norm_name(notable.tr_name) != _norm_name(notable.name):
        return f"{notable.name} ({notable.tr_name})"
    return notable.name


def format_notable_tooltip(notable: NotablePassive, lang: str = "tr") -> str:
    low_lang = (lang or "tr").strip().lower()
    stats = (notable.stats_tr if low_lang.startswith("tr") and notable.stats_tr else notable.stats_en)
    parts: list[str] = []
    if stats:
        parts.extend(stats)
    if notable.oils:
        parts.append(f"Liquid Emotions: {', '.join(notable.oils)}")
    return " · ".join(parts)


def search_notables(query: str, limit: int = 40) -> list[NotablePassive]:
    _ensure_loaded()
    q_norm = _tr_lower(query).strip()
    with _LOCK:
        pool = list(_NOTABLES)
    if not q_norm:
        return pool[:limit]
    tokens = [tok for tok in q_norm.split() if tok]
    scored: list[tuple[int, str, NotablePassive]] = []
    for n in pool:
        en_l = _tr_lower(n.name)
        tr_l = _tr_lower(n.tr_name)
        blob = " ".join(
            (
                en_l,
                tr_l,
                " ".join(_tr_lower(s) for s in n.stats_en),
                " ".join(_tr_lower(s) for s in n.stats_tr),
                " ".join(_tr_lower(o) for o in n.oils),
            )
        )
        if not all(tok in blob for tok in tokens):
            continue
        if q_norm in (en_l, tr_l):
            pri = 0
        elif en_l.startswith(q_norm) or (tr_l and tr_l.startswith(q_norm)):
            pri = 1
        elif q_norm in en_l or (tr_l and q_norm in tr_l):
            pri = 2
        else:
            pri = 3
        scored.append((pri, en_l, n))
    scored.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in scored[:limit]]


def _lookup_exact_name(candidate: str) -> NotablePassive | None:
    key = _norm_name(candidate)
    if not key:
        return None
    hit = _BY_EN_NAME.get(key)
    if hit is not None:
        return hit
    hit = _BY_TR_NAME.get(key)
    if hit is not None:
        return hit
    # Strip trailing " (TR Name)" suffix from our own display strings like "Stormcharged (Fırtına Yüklü)"
    m_paren = re.match(r"^(.+?)\s*\(([^()]+)\)\s*$", candidate.strip())
    if m_paren:
        left_k = _norm_name(m_paren.group(1))
        right_k = _norm_name(m_paren.group(2))
        return _BY_EN_NAME.get(left_k) or _BY_TR_NAME.get(right_k) or _BY_EN_NAME.get(right_k)
    return None


def resolve_notable_from_text(raw_text: str) -> NotablePassive | None:
    """Pasif Ağacı Ctrl+C çıktısını, anointed kolye metnini, PoB2 node ID'sini veya düz Notable adını çözer."""
    if not raw_text or not str(raw_text).strip():
        return None
    _ensure_loaded()

    lines = [
        _ORIGIN_SUFFIX_RE.sub("", _BRACKET_ONLY_RE.sub(r"\1", _TRADE_MARKUP_RE.sub(r"\1", ln))).strip()
        for ln in str(raw_text).splitlines()
    ]
    lines = [ln for ln in lines if ln]
    if not lines:
        return None

    with _LOCK:
        # 1. Explicit anoint lines (EN & TR) — handles full pasted Amulets directly
        for ln in lines:
            m_en = _EN_ALLOCATES_RE.match(ln)
            if m_en:
                hit = _lookup_exact_name(m_en.group(1))
                if hit is not None:
                    return hit
            m_tr_pre = _TR_ALLOCATES_PREFIX_RE.match(ln)
            if m_tr_pre:
                hit = _lookup_exact_name(m_tr_pre.group(1))
                if hit is not None:
                    return hit
            m_tr_suf = _TR_ALLOCATES_SUFFIX_RE.match(ln)
            if m_tr_suf:
                hit = _lookup_exact_name(m_tr_suf.group(1))
                if hit is not None:
                    return hit

        # 2. Exact match on full single-line input (supports display strings "EN (TR)")
        if len(lines) == 1:
            hit = _lookup_exact_name(lines[0])
            if hit is not None:
                return hit

        # 3. PoB2 Node ID / PassiveSkillsHash
        for ln in lines:
            m_id = _NODE_ID_RE.search(ln)
            if m_id:
                node_id = int(m_id.group(1))
                if node_id in _BY_ID:
                    return _BY_ID[node_id]

        # 4. Candidate title lines from Passive Tree tooltip paste
        title_candidates: list[str] = []
        for ln in lines:
            low = _tr_lower(ln)
            if low in _SKIP_TITLE_EXACT:
                continue
            if any(low.startswith(pref) for pref in _SKIP_TITLE_PREFIXES):
                continue
            if low[0].isdigit():
                continue
            hit = _lookup_exact_name(ln)
            if hit is not None:
                return hit
            title_candidates.append(ln)

        # 5. Stat-line fingerprint match (in case localized title differs slightly)
        stat_votes: dict[int, int] = {}
        stat_line_count = 0
        for ln in lines:
            sk = _norm_stat_line(ln)
            if len(sk) < 10:
                continue
            matches = _STAT_TO_NOTABLES.get(sk)
            if matches:
                stat_line_count += 1
                for n in matches:
                    stat_votes[n.option_id] = stat_votes.get(n.option_id, 0) + 1
        if stat_votes:
            ranked = sorted(stat_votes.items(), key=lambda kv: kv[1], reverse=True)
            top_id, top_score = ranked[0]
            runner_up = ranked[1][1] if len(ranked) > 1 else 0
            if top_score >= 2 and top_score > runner_up:
                return _BY_ID[top_id]
            if len(ranked) == 1 and stat_line_count == 1:
                return _BY_ID[top_id]

        # 6. High-confidence unambiguous fuzzy name fallback for minor typos
        for cand in title_candidates[:3]:
            c_norm = _norm_name(cand)
            if len(c_norm) < 4:
                continue
            best_score = 0.0
            second_score = 0.0
            best_item: NotablePassive | None = None
            for n in _NOTABLES:
                for label in (n.name, n.tr_name):
                    if not label:
                        continue
                    l_norm = _norm_name(label)
                    sc = SequenceMatcher(None, c_norm, l_norm).ratio()
                    if sc > best_score:
                        if best_item is not None and best_item.option_id != n.option_id:
                            second_score = best_score
                        best_score = sc
                        best_item = n
                    elif sc > second_score and (best_item is None or best_item.option_id != n.option_id):
                        second_score = sc
            if best_item is not None and best_score >= 0.86 and (best_score - second_score) >= 0.05:
                return best_item

    return None
