"""Path of Exile 2 ekonomi API istemcisi (poe.ninja + poe2db.tw yedek + poe2scout)."""

from __future__ import annotations

import html
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from . import __version__
from .config import get_cache_dir
from .i18n import category_label
from .models import CurrencyRates, EconomyQuote, ParsedItem

POE_NINJA_BASE = "https://poe.ninja/poe2/api/economy"
POE2DB_BASE = "https://poe2db.tw/us"
POE2SCOUT_BASE = "https://api.poe2scout.com/poe2"

POE2DB_CATEGORY_SLUGS: dict[str, str] = {
    "Currency": "Economy_Currency",
    "Runes": "Economy_Runes",
    "SoulCores": "Economy_Soul_Cores",
    "Fragments": "Economy_Fragments",
    "Essences": "Economy_Essences",
    "Ritual": "Economy_Ritual",
    "Breach": "Economy_Breach",
    "Delirium": "Economy_Delirium",
    "Abyss": "Economy_Abyss",
    "Expedition": "Economy_Expedition",
    "UncutGems": "Economy_Uncut_Gems",
    "Idols": "Economy_Idols",
}

CORE_EXCHANGE_CATEGORIES: tuple[str, ...] = (
    "Currency",
    "Runes",
    "SoulCores",
    "Fragments",
    "Essences",
    "Ritual",
    "Breach",
    "Delirium",
    "Abyss",
    "Idols",
)

ALL_EXCHANGE_CATEGORIES: tuple[str, ...] = CORE_EXCHANGE_CATEGORIES + (
    "Expedition",
    "UncutGems",
    "LineageSupportGems",
    "Verisium",
    "Forgemarks",
)

CORE_STASH_CATEGORIES: tuple[str, ...] = (
    "UniqueWeapons",
    "UniqueArmours",
    "UniqueAccessories",
    "UniqueFlasks",
    "UniqueCharms",
    "UniqueJewels",
)

ALL_STASH_CATEGORIES: tuple[str, ...] = CORE_STASH_CATEGORIES + (
    "UniqueSanctumRelics",
    "UniqueTablets",
    "PrecursorTablets",
)

CATEGORY_LABELS_TR: dict[str, str] = {
    "Currency": "Currency (Birimler)",
    "Runes": "Runelar",
    "SoulCores": "Soul Core'lar",
    "Fragments": "Fragmentler",
    "Essences": "Essence'ler",
    "Ritual": "Omen'ler (Ritual)",
    "Breach": "Catalyst'ler (Breach)",
    "Delirium": "Liquid Emotion'lar",
    "Expedition": "Expedition",
    "UncutGems": "Uncut Gem'ler",
    "LineageSupportGems": "Lineage Gem'ler",
    "Abyss": "Abyssal Bone'lar",
    "Idols": "Idol'lar",
    "Verisium": "Verisium",
    "Forgemarks": "Forgemark & Bloodmark",
    "UniqueWeapons": "Unique Silahlar",
    "UniqueArmours": "Unique Zırhlar",
    "UniqueAccessories": "Unique Takılar",
    "UniqueFlasks": "Unique Flask'lar",
    "UniqueCharms": "Unique Charm'lar",
    "UniqueJewels": "Unique Jewel'lar",
    "UniqueSanctumRelics": "Unique Relic'ler",
    "UniqueTablets": "Unique Tablet'ler",
    "PrecursorTablets": "Precursor Tablet'ler",
}


def get_category_label(category: str, lang: str | None = None) -> str:
    return category_label(category, lang=lang)


_TRADE_CURRENCY_ALIASES: dict[str, list[str]] = {
    "exalted": ["exalted", "exalt", "exa", "exalted-orb"],
    "divine": ["divine", "div", "divine-orb"],
    "chaos": ["chaos", "chaos-orb"],
    "orb-of-alchemy": ["alch", "alchemy", "orb-of-alchemy"],
    "regal-orb": ["regal", "regal-orb"],
    "vaal-orb": ["vaal", "vaal-orb"],
    "orb-of-annulment": ["annul", "orb-of-annulment"],
    "orb-of-chance": ["chance", "orb-of-chance"],
    "mirror-of-kalandra": ["mirror", "mirror-of-kalandra"],
    "gemcutters-prism": ["gcp", "gemcutters-prism"],
    "artificers-orb": ["artificer", "artificers", "artificers-orb"],
    "orb-of-augmentation": ["aug", "orb-of-augmentation"],
    "orb-of-transmutation": ["transmute", "orb-of-transmutation"],
    "glassblowers-bauble": ["bauble", "glassblowers-bauble"],
    "armourers-scrap": ["scrap", "armourers-scrap"],
    "blacksmiths-whetstone": ["whetstone", "blacksmiths-whetstone"],
}


def _norm_key(text: str) -> str:
    return " ".join(text.strip().lower().replace("’", "'").split())


def _atomic_write_text(path: Path, text: str) -> None:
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
            fh.write(text)
            fh.flush()
        os.replace(tmp_path, path)
    except OSError:
        pass
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


class EconomyClient:
    """PoE 2 ekonomi fiyatlarını poe.ninja (ve erişilemezse poe2db.tw yedeği) üzerinden çeker ve Exalted Orb'a normalize eder."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        cache_ttl_seconds: int = 1800,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.cache_dir = (cache_dir or get_cache_dir()) / "economy"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl = cache_ttl_seconds
        self._owns_client = http_client is None
        self.http = http_client or httpx.Client(
            timeout=10.0,
            headers={
                "User-Agent": f"PoE2-Exalt-Overlay/{__version__} (desktop-price-checker)",
                "Accept": "application/json",
            },
            follow_redirects=True,
        )
        self._lock = threading.RLock()
        self._tls = threading.local()
        self._leagues_cache: list[dict[str, str]] = []
        self._leagues_fetched_at: float = 0.0
        self._league_quotes: dict[str, list[EconomyQuote]] = {}
        self._league_rates: dict[str, CurrencyRates] = {}
        self._loaded_categories: dict[str, set[str]] = {}
        self._ninja_blocked_until: float = 0.0
        self._consecutive_transient: int = 0

    @property
    def _last_fetch_blocked(self) -> bool:
        return bool(getattr(self._tls, "blocked", False))

    @_last_fetch_blocked.setter
    def _last_fetch_blocked(self, value: bool) -> None:
        self._tls.blocked = bool(value)

    def _record_fetch_outcome(self, *, hard_block: bool = False, retry_after: float = 0.0, ok: bool = False) -> None:
        now = time.time()
        with self._lock:
            if ok:
                self._consecutive_transient = 0
                return
            if retry_after > 0:
                self._ninja_blocked_until = max(self._ninja_blocked_until, now + min(float(retry_after), 60.0))
                return
            if hard_block:
                self._ninja_blocked_until = max(self._ninja_blocked_until, now + min(self.cache_ttl, 300))
                return
            self._consecutive_transient += 1
            if self._consecutive_transient >= 2:
                self._ninja_blocked_until = max(self._ninja_blocked_until, now + min(self.cache_ttl, 30))

    def _is_ninja_blocked(self) -> bool:
        with self._lock:
            return time.time() < self._ninja_blocked_until

    def close(self) -> None:
        if self._owns_client:
            self.http.close()

    def _safe_slug(self, value: str) -> str:
        return "".join(c if c.isalnum() or c in "-_" else "_" for c in value)

    def _cache_file(self, league: str, kind: str, category: str) -> Path:
        return self.cache_dir / f"{self._safe_slug(league)}__{kind}__{category}.json"

    def _read_disk_cache_payload(self, cache_file: Path) -> dict[str, Any] | list[Any] | None:
        if not cache_file.exists():
            return None
        try:
            cached_obj = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached_obj, dict) and "payload" in cached_obj:
                return cached_obj["payload"]
        except Exception:
            return None
        return None

    def _fetch_json_cached(
        self,
        url: str,
        cache_file: Path,
        force_refresh: bool = False,
        allow_stale: bool = True,
    ) -> dict[str, Any] | list[Any] | None:
        self._last_fetch_blocked = False
        self._tls.retry_after = 0.0
        self._tls.transient_err = False
        now = time.time()
        cached_obj: dict[str, Any] | None = None
        if cache_file.exists():
            try:
                cached_obj = json.loads(cache_file.read_text(encoding="utf-8"))
                fetched_at = float(cached_obj.get("fetched_at", 0.0))
                if not force_refresh and (now - fetched_at) < self.cache_ttl and "payload" in cached_obj:
                    return cached_obj["payload"]
            except Exception:
                cached_obj = None

        headers: dict[str, str] = {}
        if cached_obj and cached_obj.get("etag"):
            headers["If-None-Match"] = str(cached_obj["etag"])

        try:
            resp = self.http.get(url, headers=headers)
            if resp.status_code == 304 and cached_obj and "payload" in cached_obj:
                cached_obj["fetched_at"] = now
                _atomic_write_text(cache_file, json.dumps(cached_obj))
                return cached_obj["payload"]
            if resp.status_code == 200:
                try:
                    payload = resp.json()
                except Exception:
                    # Örn. kurumsal güvenlik duvarı HTTP 200 HTML blok sayfası döndürdüğünde
                    self._last_fetch_blocked = True
                    payload = None
                if payload is not None:
                    wrapper = {
                        "fetched_at": now,
                        "etag": resp.headers.get("ETag", ""),
                        "payload": payload,
                    }
                    _atomic_write_text(cache_file, json.dumps(wrapper))
                    return payload
            elif resp.status_code == 429:
                ra_raw = resp.headers.get("Retry-After")
                wait = 5.0
                if ra_raw:
                    try:
                        wait = max(1.0, min(float(ra_raw), 60.0))
                    except ValueError:
                        wait = 5.0
                self._tls.retry_after = wait
            elif resp.status_code == 403:
                self._last_fetch_blocked = True
            elif resp.status_code >= 500:
                self._tls.transient_err = True
        except httpx.TimeoutException:
            self._tls.transient_err = True
        except Exception:
            self._last_fetch_blocked = True

        if allow_stale and cached_obj and "payload" in cached_obj:
            return cached_obj["payload"]
        return None

    def _fetch_text_cached(
        self,
        url: str,
        cache_file: Path,
        force_refresh: bool = False,
    ) -> str | None:
        now = time.time()
        cached_obj: dict[str, Any] | None = None
        if cache_file.exists():
            try:
                cached_obj = json.loads(cache_file.read_text(encoding="utf-8"))
                fetched_at = float(cached_obj.get("fetched_at", 0.0))
                if not force_refresh and (now - fetched_at) < self.cache_ttl and isinstance(cached_obj.get("text"), str):
                    return cached_obj["text"]
            except Exception:
                cached_obj = None

        headers: dict[str, str] = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        if cached_obj and cached_obj.get("etag"):
            headers["If-None-Match"] = str(cached_obj["etag"])

        try:
            resp = self.http.get(url, headers=headers)
            if resp.status_code == 304 and cached_obj and isinstance(cached_obj.get("text"), str):
                cached_obj["fetched_at"] = now
                _atomic_write_text(cache_file, json.dumps(cached_obj))
                return cached_obj["text"]
            if resp.status_code == 200 and "<tbody" in resp.text:
                text = resp.text
                wrapper = {
                    "fetched_at": now,
                    "etag": resp.headers.get("ETag", ""),
                    "text": text,
                }
                _atomic_write_text(cache_file, json.dumps(wrapper))
                return text
        except Exception:
            pass

        if cached_obj and isinstance(cached_obj.get("text"), str):
            return cached_obj["text"]
        return None

    def get_leagues(self, force_refresh: bool = False) -> list[dict[str, str]]:
        """Aktif PoE 2 lig listesini döndürür (ilk sıra güncel challenge ligi)."""
        now = time.time()
        with self._lock:
            if not force_refresh and self._leagues_cache and (now - self._leagues_fetched_at) < self.cache_ttl:
                return list(self._leagues_cache)
            if force_refresh:
                self._ninja_blocked_until = 0.0
                self._consecutive_transient = 0

        leagues: list[dict[str, str]] = []
        if force_refresh or not self._is_ninja_blocked():
            cache_file = self.cache_dir / "leagues.json"
            data = self._fetch_json_cached(f"{POE_NINJA_BASE}/leagues", cache_file, force_refresh=force_refresh)
            if self._last_fetch_blocked:
                self._record_fetch_outcome(hard_block=True)
            elif getattr(self._tls, "retry_after", 0.0) > 0:
                self._record_fetch_outcome(retry_after=float(getattr(self._tls, "retry_after", 0.0)))
            elif getattr(self._tls, "transient_err", False):
                self._record_fetch_outcome(hard_block=False)
            elif isinstance(data, list):
                self._record_fetch_outcome(ok=True)
                for entry in data:
                    if isinstance(entry, dict) and entry.get("id"):
                        leagues.append({
                            "id": str(entry["id"]),
                            "name": str(entry.get("name") or entry["id"]),
                        })

        if not leagues:
            # poe2scout fallback (yalnızca poe.ninja bloklu değilse veya önbellek varsa)
            scout_file = self.cache_dir / "leagues_scout.json"
            scout_data = (
                self._fetch_json_cached(f"{POE2SCOUT_BASE}/leagues", scout_file, force_refresh=force_refresh)
                if (force_refresh or not self._is_ninja_blocked())
                else self._read_disk_cache_payload(scout_file)
            )
            if isinstance(scout_data, list):
                current = [x for x in scout_data if isinstance(x, dict) and x.get("IsCurrent")]
                others = [x for x in scout_data if isinstance(x, dict) and not x.get("IsCurrent")]
                for entry in current + others:
                    val = entry.get("Value")
                    if val:
                        leagues.append({"id": str(val), "name": str(val)})

        if not leagues:
            leagues = [
                {"id": "Conquerors of Wraeclast", "name": "Conquerors of Wraeclast"},
                {"id": "Standard", "name": "Standard"},
                {"id": "Hardcore", "name": "Hardcore"},
            ]

        with self._lock:
            self._leagues_cache = leagues
            self._leagues_fetched_at = now
        return list(leagues)

    def resolve_league(self, configured_league: str) -> str:
        """'auto' ayarını güncel challenge ligine çözer."""
        leagues = self.get_leagues()
        if not configured_league or configured_league.lower() == "auto":
            return leagues[0]["id"] if leagues else "Standard"
        for lg in leagues:
            if lg["id"].lower() == configured_league.lower():
                return lg["id"]
        return configured_league

    def _compute_core_multipliers(self, core: dict[str, Any], fallback_exalt_per_divine: float = 0.0) -> tuple[float, float, float]:
        primary = str(core.get("primary") or "exalted").lower()
        rates = core.get("rates") or {}

        exalt_per_primary = 1.0 if primary == "exalted" else float(rates.get("exalted") or 0.0)
        chaos_per_primary = 1.0 if primary == "chaos" else float(rates.get("chaos") or 0.0)
        divine_per_primary = 1.0 if primary == "divine" else float(rates.get("divine") or 0.0)

        if exalt_per_primary <= 0 and primary == "divine" and fallback_exalt_per_divine > 0:
            exalt_per_primary = fallback_exalt_per_divine

        return exalt_per_primary, divine_per_primary, chaos_per_primary

    def _parse_exchange_payload(
        self,
        data: dict[str, Any],
        category: str,
        rates_acc: dict[str, float],
        fallback_exalt_per_divine: float = 0.0,
    ) -> tuple[list[EconomyQuote], float, float]:
        core = data.get("core") or {}
        exalt_per_primary, divine_per_primary, chaos_per_primary = self._compute_core_multipliers(
            core, fallback_exalt_per_divine=fallback_exalt_per_divine
        )

        primary = str(core.get("primary") or "exalted").lower()
        core_rates = core.get("rates") or {}

        items_meta: dict[str, dict[str, Any]] = {}
        for item_obj in core.get("items") or []:
            if isinstance(item_obj, dict) and item_obj.get("id"):
                items_meta[str(item_obj["id"])] = item_obj
        for item_obj in data.get("items") or []:
            if isinstance(item_obj, dict) and item_obj.get("id"):
                items_meta[str(item_obj["id"])] = item_obj

        quotes: list[EconomyQuote] = []
        seen_ids: set[str] = set()

        for line in data.get("lines") or []:
            if not isinstance(line, dict):
                continue
            item_id = str(line.get("id") or "")
            if not item_id:
                continue
            meta = items_meta.get(item_id, {})
            name = str(meta.get("name") or item_id.replace("-", " ").title())
            primary_val = float(line.get("primaryValue") or 0.0)
            if category == "Currency" and item_id in ("exalted", "divine", "chaos") and core_rates:
                def _core_val(target: str) -> float:
                    if item_id == target:
                        return 1.0
                    if item_id == primary:
                        val = float(core_rates.get(target) or 0.0)
                        return val if val > 0 else 0.0
                    r_item = float(core_rates.get(item_id) or 0.0)
                    if r_item <= 0:
                        return 0.0
                    if target == primary:
                        return 1.0 / r_item
                    r_target = float(core_rates.get(target) or 0.0)
                    return (r_target / r_item) if r_target > 0 else 0.0

                raw_ex = _core_val("exalted") or (primary_val * exalt_per_primary if exalt_per_primary > 0 else 0.0)
                raw_div = _core_val("divine") or (primary_val * divine_per_primary if divine_per_primary > 0 else 0.0)
                raw_ch = _core_val("chaos") or (primary_val * chaos_per_primary if chaos_per_primary > 0 else 0.0)
            else:
                raw_ex = 1.0 if item_id == "exalted" else (primary_val * exalt_per_primary if exalt_per_primary > 0 else 0.0)
                raw_div = 1.0 if item_id == "divine" else (primary_val * divine_per_primary if divine_per_primary > 0 else 0.0)
                raw_ch = 1.0 if item_id == "chaos" else (primary_val * chaos_per_primary if chaos_per_primary > 0 else 0.0)

            exalted_val = 1.0 if item_id == "exalted" else (round(raw_ex, 6 if 0 < raw_ex < 1.0 else 4) if raw_ex > 0 else 0.0)
            divine_val = 1.0 if item_id == "divine" else (round(raw_div, 6 if 0 < raw_div < 1.0 else 4) if raw_div > 0 else 0.0)
            chaos_val = 1.0 if item_id == "chaos" else (round(raw_ch, 6 if 0 < raw_ch < 1.0 else 4) if raw_ch > 0 else 0.0)

            spark = line.get("sparkline") or {}
            change_7d = spark.get("totalChange") if isinstance(spark, dict) else None
            spark_data = list(spark.get("data") or []) if isinstance(spark, dict) else []
            vol_primary = line.get("volumePrimaryValue")
            vol_ex = round(float(vol_primary) * exalt_per_primary, 2) if (vol_primary is not None and exalt_per_primary > 0) else None

            raw_img = str(meta.get("image") or "").strip()
            icon_url = f"https://web.poecdn.com{raw_img}" if raw_img.startswith("/") else raw_img
            quotes.append(
                EconomyQuote(
                    name=name,
                    base_type=name,
                    category=category,
                    exalted_value=exalted_val,
                    divine_value=divine_val,
                    chaos_value=chaos_val,
                    change_7d=float(change_7d) if change_7d is not None else None,
                    sparkline=spark_data,
                    volume_exalted=vol_ex,
                    icon_url=icon_url,
                    source="poe.ninja",
                )
            )
            seen_ids.add(item_id)
            if exalted_val > 0:
                rates_acc[item_id] = exalted_val
                details_id = str(meta.get("detailsId") or "")
                if details_id:
                    rates_acc[details_id] = exalted_val

        # core.items (Divine Orb, Exalted Orb, Chaos Orb) her zaman indekslensin
        if category == "Currency":
            for core_item in core.get("items") or []:
                if not isinstance(core_item, dict):
                    continue
                cid = str(core_item.get("id") or "")
                cname = str(core_item.get("name") or cid.title())
                if not cid:
                    continue
                if cid == primary:
                    pval = 1.0
                else:
                    r = float(core_rates.get(cid) or 0.0)
                    pval = (1.0 / r) if r > 0 else 0.0

                exalted_val = 1.0 if cid == "exalted" else (round(pval * exalt_per_primary, 4) if exalt_per_primary > 0 else 0.0)
                divine_val = 1.0 if cid == "divine" else (round(pval * divine_per_primary, 4) if divine_per_primary > 0 else 0.0)
                chaos_val = 1.0 if cid == "chaos" else (round(pval * chaos_per_primary, 4) if chaos_per_primary > 0 else 0.0)

                if exalted_val > 0:
                    rates_acc[cid] = exalted_val
                    details_id = str(core_item.get("detailsId") or "")
                    if details_id:
                        rates_acc[details_id] = exalted_val

                if cid not in seen_ids:
                    quotes.append(
                        EconomyQuote(
                            name=cname,
                            base_type=cname,
                            category="Currency",
                            exalted_value=exalted_val,
                            divine_value=divine_val,
                            chaos_value=chaos_val,
                            icon_url=str(core_item.get("image") or ""),
                            source="poe.ninja",
                        )
                    )
                    seen_ids.add(cid)

        ex_per_div = exalt_per_primary if primary == "divine" else (
            exalt_per_primary / divine_per_primary if divine_per_primary > 0 else 0.0
        )
        ex_per_chaos = exalt_per_primary if primary == "chaos" else (
            exalt_per_primary / chaos_per_primary if chaos_per_primary > 0 else 0.0
        )
        return quotes, ex_per_div, ex_per_chaos

    def _parse_poe2db_economy_html(
        self,
        html_text: str,
        category: str,
        rates_acc: dict[str, float],
        ex_per_div: float = 0.0,
        ex_per_chaos: float = 0.0,
    ) -> tuple[list[EconomyQuote], float, float]:
        """poe2db.tw/us/Economy_* HTML tablosunu ayrıştırıp Exalted Orb'a normalize eder."""
        m_tbody = re.search(r"<tbody[^>]*>(.*?)</tbody>", html_text, re.S | re.I)
        if not m_tbody:
            return [], ex_per_div, ex_per_chaos

        rows_html = re.findall(r"<tr[^>]*>(.*?)</tr>", m_tbody.group(1), re.S | re.I)
        parsed_rows: list[tuple[str, str, str, list[tuple[str, str]], float | None, list[float], int | None]] = []

        for row_html in rows_html:
            tds = re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S | re.I)
            if len(tds) < 4:
                continue

            m_anchor = re.search(
                r'<a[^>]*href=["\'](?:[^"\']*?/)?Economy_([^"\'#?]+)["\'][^>]*>(.*?)</a>',
                tds[0],
                re.S | re.I,
            )
            if not m_anchor:
                continue
            item_slug = m_anchor.group(1).strip().lower()
            name = html.unescape(re.sub(r"<[^>]+>", "", m_anchor.group(2)).strip())
            if not item_slug or not name:
                continue

            m_img = re.search(r'<img[^>]*\ssrc=["\']([^"\']+)["\']', tds[0], re.I)
            icon_url = m_img.group(1).strip() if m_img else ""

            pairs = re.findall(
                r'([0-9][0-9,]*(?:\.[0-9]+)?)\s*<a[^>]*href=["\'](?:[^"\']*?/)?Economy_([^"\'#?]+)["\']',
                tds[1],
                re.S | re.I,
            )

            m_pct = re.search(r"([+-]?[0-9]+(?:\.[0-9]+)?)%", tds[2])
            change_7d = float(m_pct.group(1)) if m_pct else None

            spark_data: list[float] = []
            m_svg_h = re.search(r'<svg[^>]*\sheight=["\']([0-9]+(?:\.[0-9]+)?)["\']', tds[2], re.I)
            svg_h = float(m_svg_h.group(1)) if m_svg_h else 22.0
            m_path = re.search(r'<path[^>]*\sd=["\']([^"\']+)["\']', tds[2], re.S | re.I)
            if m_path:
                pts_y = re.findall(r"[ML]\s*[-+]?[0-9]+(?:\.[0-9]+)?[\s,]+([-+]?[0-9]+(?:\.[0-9]+)?)", m_path.group(1), re.I)
                spark_data = [round(svg_h - float(y), 3) for y in pts_y]

            td3_text = re.sub(r"<[^>]+>", " ", tds[3])
            m_vol = re.search(r"([0-9][0-9,]*)", td3_text)
            units_24h = int(m_vol.group(1).replace(",", "")) if m_vol else None

            parsed_rows.append((item_slug, name, icon_url, pairs, change_7d, spark_data, units_24h))

        if category == "Currency":
            found_ex_per_div = 0.0
            found_chaos_per_div = 0.0
            found_ex_per_chaos = 0.0
            for _slug, _name, _icon, pairs, *_ in parsed_rows:
                if len(pairs) < 2:
                    continue
                n1, s1 = float(pairs[0][0].replace(",", "")), pairs[0][1].lower()
                n2, s2 = float(pairs[1][0].replace(",", "")), pairs[1][1].lower()
                if n1 <= 0 or n2 <= 0:
                    continue
                pair_set = {s1, s2}
                if pair_set == {"divine", "exalted"}:
                    found_ex_per_div = (n2 / n1) if s1 == "divine" else (n1 / n2)
                elif pair_set == {"divine", "chaos"}:
                    found_chaos_per_div = (n2 / n1) if s1 == "divine" else (n1 / n2)
                elif pair_set == {"chaos", "exalted"}:
                    found_ex_per_chaos = (n2 / n1) if s1 == "chaos" else (n1 / n2)
            if found_ex_per_div > 0:
                ex_per_div = found_ex_per_div
            if found_ex_per_chaos > 0:
                ex_per_chaos = found_ex_per_chaos
            elif ex_per_div > 0 and found_chaos_per_div > 0:
                ex_per_chaos = ex_per_div / found_chaos_per_div

        quotes: list[EconomyQuote] = []
        for item_slug, name, icon_url, pairs, change_7d, spark_data, units_24h in parsed_rows:
            if len(pairs) < 2:
                continue
            n1, s1 = float(pairs[0][0].replace(",", "")), pairs[0][1].lower()
            n2, s2 = float(pairs[1][0].replace(",", "")), pairs[1][1].lower()
            if s2 == item_slug and n2 > 0:
                ref_slug, ratio = s1, (n1 / n2)
            elif s1 == item_slug and n1 > 0:
                ref_slug, ratio = s2, (n2 / n1)
            else:
                continue

            if item_slug == "exalted":
                exalted_val = 1.0
            elif ref_slug == "exalted":
                exalted_val = ratio
            elif ref_slug == "divine":
                exalted_val = ratio * ex_per_div if ex_per_div > 0 else 0.0
            elif ref_slug == "chaos":
                exalted_val = ratio * ex_per_chaos if ex_per_chaos > 0 else 0.0
            else:
                exalted_val = 0.0

            divine_val = 1.0 if item_slug == "divine" else (exalted_val / ex_per_div if ex_per_div > 0 else 0.0)
            chaos_val = 1.0 if item_slug == "chaos" else (exalted_val / ex_per_chaos if ex_per_chaos > 0 else 0.0)

            exalted_rounded = 1.0 if item_slug == "exalted" else round(exalted_val, 4)
            divine_rounded = 1.0 if item_slug == "divine" else round(divine_val, 4)
            chaos_rounded = 1.0 if item_slug == "chaos" else round(chaos_val, 4)
            vol_ex = round(units_24h * exalted_rounded, 2) if (units_24h is not None and exalted_rounded > 0) else None

            quotes.append(
                EconomyQuote(
                    name=name,
                    base_type=name,
                    category=category,
                    exalted_value=exalted_rounded,
                    divine_value=divine_rounded,
                    chaos_value=chaos_rounded,
                    change_7d=change_7d,
                    sparkline=list(spark_data),
                    volume_exalted=vol_ex,
                    icon_url=icon_url,
                    source="poe2db.tw",
                )
            )
            if exalted_rounded > 0:
                rates_acc[item_slug] = exalted_rounded
                name_slug = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("'", "")).strip("-")
                if name_slug:
                    rates_acc[name_slug] = exalted_rounded

        return quotes, ex_per_div, ex_per_chaos

    def _fetch_poe2db_category(
        self,
        league: str,
        category: str,
        rates_acc: dict[str, float],
        ex_per_div: float = 0.0,
        ex_per_chaos: float = 0.0,
        force_refresh: bool = False,
    ) -> tuple[list[EconomyQuote], float, float]:
        slug = POE2DB_CATEGORY_SLUGS.get(category)
        if not slug:
            return [], ex_per_div, ex_per_chaos
        url = f"{POE2DB_BASE}/{slug}"
        html_text = self._fetch_text_cached(
            url,
            self._cache_file(league, "poe2db", category),
            force_refresh=force_refresh,
        )
        if not html_text:
            return [], ex_per_div, ex_per_chaos
        return self._parse_poe2db_economy_html(
            html_text,
            category,
            rates_acc,
            ex_per_div=ex_per_div,
            ex_per_chaos=ex_per_chaos,
        )

    def _parse_stash_payload(
        self,
        data: dict[str, Any],
        category: str,
        fallback_exalt_per_divine: float = 0.0,
    ) -> list[EconomyQuote]:
        core = data.get("core") or {}
        exalt_per_primary, divine_per_primary, chaos_per_primary = self._compute_core_multipliers(
            core, fallback_exalt_per_divine=fallback_exalt_per_divine
        )
        quotes: list[EconomyQuote] = []
        for line in data.get("lines") or []:
            if not isinstance(line, dict):
                continue
            name = str(line.get("name") or "")
            base_type = str(line.get("baseType") or name)
            if not name:
                continue
            primary_val = float(line.get("primaryValue") or 0.0)
            exalted_val = round(primary_val * exalt_per_primary, 4) if exalt_per_primary > 0 else 0.0
            divine_val = round(primary_val * divine_per_primary, 4) if divine_per_primary > 0 else 0.0
            chaos_val = round(primary_val * chaos_per_primary, 4) if chaos_per_primary > 0 else 0.0

            spark = line.get("sparkLine") or line.get("sparkline") or {}
            change_7d = spark.get("totalChange") if isinstance(spark, dict) else None
            spark_data = list(spark.get("data") or []) if isinstance(spark, dict) else []

            icon_url = str(line.get("icon") or "")
            if icon_url:
                from .icon_resolver import get_icon_resolver

                get_icon_resolver().record_economy_quote(
                    name=name,
                    base_type=base_type,
                    category=category,
                    icon_url=icon_url,
                )

            quotes.append(
                EconomyQuote(
                    name=name,
                    base_type=base_type,
                    category=category,
                    exalted_value=exalted_val,
                    divine_value=divine_val,
                    chaos_value=chaos_val,
                    change_7d=float(change_7d) if change_7d is not None else None,
                    sparkline=spark_data,
                    listing_count=int(line["listingCount"]) if line.get("listingCount") is not None else None,
                    corrupted=bool(line.get("corrupted", False)),
                    icon_url=icon_url,
                    source="poe.ninja",
                    variant=str(line.get("variant") or ""),
                )
            )
        if quotes:
            from .icon_resolver import get_icon_resolver

            get_icon_resolver().record_batch_done()
        return quotes

    def ensure_loaded(
        self,
        league: str,
        include_all_categories: bool = False,
        force_refresh: bool = False,
    ) -> None:
        """Seçili lig için ekonomi verilerini yükler (önbellekli, poe2db.tw yedekli)."""
        resolved = self.resolve_league(league)
        ex_cats = ALL_EXCHANGE_CATEGORIES if include_all_categories else CORE_EXCHANGE_CATEGORIES
        st_cats = ALL_STASH_CATEGORIES if include_all_categories else CORE_STASH_CATEGORIES

        with self._lock:
            loaded_set = set(self._loaded_categories.setdefault(resolved, set()))
            if force_refresh:
                loaded_set.clear()
                self._loaded_categories[resolved].clear()
                self._ninja_blocked_until = 0.0
                self._consecutive_transient = 0
            ninja_unavailable = (not force_refresh) and (time.time() < self._ninja_blocked_until)
            if not force_refresh:
                if ninja_unavailable and all(c in loaded_set for c in ex_cats if c in POE2DB_CATEGORY_SLUGS):
                    return
                if (not ninja_unavailable) and all(c in loaded_set for c in (*ex_cats, *st_cats)):
                    return
            existing = (
                []
                if force_refresh
                else [
                    q
                    for q in self._league_quotes.get(resolved, [])
                    if q.category not in set((*ex_cats, *st_cats)) or q.category in loaded_set
                ]
            )
            prev_rates = self._league_rates.get(resolved)
            rates_obj = CurrencyRates(
                league=resolved,
                exalted_per_divine=prev_rates.exalted_per_divine if prev_rates else 0.0,
                exalted_per_chaos=prev_rates.exalted_per_chaos if prev_rates else 0.0,
                currency_to_exalted=dict(prev_rates.currency_to_exalted) if prev_rates else {},
                fetched_at=prev_rates.fetched_at if prev_rates else 0.0,
                source=prev_rates.source if prev_rates else "poe.ninja",
            )

        rates_acc = dict(rates_obj.currency_to_exalted)
        rates_acc["exalted"] = 1.0

        new_quotes: list[EconomyQuote] = list(existing)
        encoded_league = quote(resolved, safe="")

        # İlk olarak Currency yüklenerek güncel Divine/Chaos -> Exalt kuru çıkarılır
        for cat in ex_cats:
            if not force_refresh and cat in loaded_set:
                continue
            cache_file = self._cache_file(resolved, "exchange", cat)
            payload: dict[str, Any] | list[Any] | None = None

            if not ninja_unavailable:
                url = f"{POE_NINJA_BASE}/exchange/current/overview?league={encoded_league}&type={cat}"
                payload = self._fetch_json_cached(
                    url,
                    cache_file,
                    force_refresh=force_refresh,
                    allow_stale=(cat not in POE2DB_CATEGORY_SLUGS),
                )
                if self._last_fetch_blocked:
                    self._record_fetch_outcome(hard_block=True)
                    ninja_unavailable = True
                elif getattr(self._tls, "retry_after", 0.0) > 0:
                    self._record_fetch_outcome(retry_after=float(getattr(self._tls, "retry_after", 0.0)))
                    ninja_unavailable = True
                elif getattr(self._tls, "transient_err", False):
                    self._record_fetch_outcome(hard_block=False)
                    ninja_unavailable = self._is_ninja_blocked()
                elif isinstance(payload, dict):
                    self._record_fetch_outcome(ok=True)

            if isinstance(payload, dict):
                qs, ex_div, ex_chaos = self._parse_exchange_payload(
                    payload,
                    cat,
                    rates_acc,
                    fallback_exalt_per_divine=rates_obj.exalted_per_divine,
                )
                new_quotes.extend(qs)
                if cat == "Currency" or rates_obj.exalted_per_divine <= 0:
                    if ex_div > 0:
                        rates_obj.exalted_per_divine = round(ex_div, 2)
                    if ex_chaos > 0:
                        rates_obj.exalted_per_chaos = round(ex_chaos, 2)
                loaded_set.add(cat)
                continue

            # poe.ninja başarısız veya engelliyse poe2db.tw yedeğine düş
            if cat in POE2DB_CATEGORY_SLUGS:
                ex_div_cur = rates_obj.exalted_per_divine
                ex_chaos_cur = rates_acc.get("chaos") or rates_obj.exalted_per_chaos
                qs, ex_div, ex_chaos = self._fetch_poe2db_category(
                    resolved,
                    cat,
                    rates_acc,
                    ex_per_div=ex_div_cur,
                    ex_per_chaos=ex_chaos_cur,
                    force_refresh=force_refresh,
                )
                if qs:
                    new_quotes.extend(qs)
                    if cat == "Currency" or rates_obj.exalted_per_divine <= 0:
                        if ex_div > 0:
                            rates_obj.exalted_per_divine = round(ex_div, 2)
                        if ex_chaos > 0:
                            rates_obj.exalted_per_chaos = round(ex_chaos, 2)
                    loaded_set.add(cat)
                    continue

            stale_payload = self._read_disk_cache_payload(cache_file)
            if isinstance(stale_payload, dict):
                qs, ex_div, ex_chaos = self._parse_exchange_payload(
                    stale_payload,
                    cat,
                    rates_acc,
                    fallback_exalt_per_divine=rates_obj.exalted_per_divine,
                )
                new_quotes.extend(qs)
                if cat == "Currency" or rates_obj.exalted_per_divine <= 0:
                    if ex_div > 0:
                        rates_obj.exalted_per_divine = round(ex_div, 2)
                    if ex_chaos > 0:
                        rates_obj.exalted_per_chaos = round(ex_chaos, 2)
                loaded_set.add(cat)

        for cat in st_cats:
            if not force_refresh and cat in loaded_set:
                continue
            cache_file = self._cache_file(resolved, "stash", cat)
            payload: dict[str, Any] | list[Any] | None = None
            if not ninja_unavailable:
                url = f"{POE_NINJA_BASE}/stash/current/item/overview?league={encoded_league}&type={cat}"
                payload = self._fetch_json_cached(
                    url,
                    cache_file,
                    force_refresh=force_refresh,
                    allow_stale=True,
                )
                if self._last_fetch_blocked:
                    self._record_fetch_outcome(hard_block=True)
                    ninja_unavailable = True
                elif getattr(self._tls, "retry_after", 0.0) > 0:
                    self._record_fetch_outcome(retry_after=float(getattr(self._tls, "retry_after", 0.0)))
                    ninja_unavailable = True
                elif getattr(self._tls, "transient_err", False):
                    self._record_fetch_outcome(hard_block=False)
                    ninja_unavailable = self._is_ninja_blocked()
                elif isinstance(payload, dict):
                    self._record_fetch_outcome(ok=True)
            else:
                payload = self._read_disk_cache_payload(cache_file)

            if isinstance(payload, dict):
                qs = self._parse_stash_payload(
                    payload,
                    cat,
                    fallback_exalt_per_divine=rates_obj.exalted_per_divine,
                )
                new_quotes.extend(qs)
                loaded_set.add(cat)

        # Trade2 kısa para birimi kodlarını eşle
        if rates_obj.exalted_per_divine > 0:
            rates_acc["divine"] = rates_obj.exalted_per_divine
            rates_acc["div"] = rates_obj.exalted_per_divine
        if rates_obj.exalted_per_chaos > 0:
            rates_acc["chaos"] = rates_obj.exalted_per_chaos
        rates_acc["exalted"] = 1.0
        rates_acc["exalt"] = 1.0
        rates_acc["exa"] = 1.0

        for ninja_key, aliases in _TRADE_CURRENCY_ALIASES.items():
            found_val = None
            for cand in (ninja_key, *aliases):
                v = rates_acc.get(cand)
                if v and v > 0:
                    found_val = v
                    break
            if found_val and found_val > 0:
                rates_acc[ninja_key] = found_val
                for alias in aliases:
                    rates_acc[alias] = found_val

        sources = {q.source for q in new_quotes if q.source}
        if "poe2db.tw" in sources and "poe.ninja" not in sources:
            rates_obj.source = "poe2db.tw"
        elif "poe.ninja" in sources and "poe2db.tw" in sources:
            rates_obj.source = "poe.ninja + poe2db.tw"
        else:
            rates_obj.source = "poe.ninja"

        rates_obj.currency_to_exalted = rates_acc
        rates_obj.fetched_at = time.time()

        with self._lock:
            self._loaded_categories[resolved] = loaded_set
            self._league_rates[resolved] = rates_obj
            self._league_quotes[resolved] = new_quotes

    def get_rates(self, league: str) -> CurrencyRates:
        resolved = self.resolve_league(league)
        self.ensure_loaded(resolved, include_all_categories=False)
        with self._lock:
            return self._league_rates.get(resolved) or CurrencyRates(league=resolved, currency_to_exalted={"exalted": 1.0})

    def get_all_quotes(self, league: str, include_all: bool = False) -> list[EconomyQuote]:
        resolved = self.resolve_league(league)
        self.ensure_loaded(resolved, include_all_categories=include_all)
        with self._lock:
            return list(self._league_quotes.get(resolved, []))

    def lookup_item(self, league: str, item: ParsedItem) -> EconomyQuote | None:
        """Ayrıştırılmış bir eşyayı poe.ninja fiyat listesinde arar."""
        resolved = self.resolve_league(league)
        self.ensure_loaded(resolved, include_all_categories=False)
        with self._lock:
            quotes = list(self._league_quotes.get(resolved, []))

        target_name = _norm_key(item.name or item.base_type)
        target_base = _norm_key(item.base_type)
        if not target_name and not target_base:
            return None

        def _find(qlist: list[EconomyQuote]) -> EconomyQuote | None:
            if item.rarity == "Unique":
                exact = [
                    q for q in qlist
                    if q.category.startswith("Unique")
                    and _norm_key(q.name) == target_name
                    and (not target_base or _norm_key(q.base_type) == target_base)
                ]
                if not exact:
                    exact = [
                        q for q in qlist
                        if q.category.startswith("Unique") and _norm_key(q.name) == target_name
                    ]
                if exact:
                    corr_match = [q for q in exact if q.corrupted == item.corrupted]
                    pool = corr_match or [q for q in exact if not q.corrupted] or exact
                    # En yüksek listing sayısına sahip varyantı öne al
                    pool.sort(key=lambda x: (x.listing_count or 0, x.exalted_value), reverse=True)
                    return pool[0]
                return None

            # Currency / Rune / Soul Core / Fragment / Essence / Gem
            candidates = [
                q for q in qlist
                if not q.category.startswith("Unique")
                and (_norm_key(q.name) == target_name or _norm_key(q.name) == target_base)
            ]
            if not candidates and target_name.endswith("s"):
                singular = target_name[:-1]
                candidates = [
                    q for q in qlist
                    if not q.category.startswith("Unique") and _norm_key(q.name) == singular
                ]
            if candidates:
                return candidates[0]
            return None

        match = _find(quotes)
        if match is None:
            # İkincil kategorileri de yükleyip tekrar dene (UncutGems, Abyss, Idols vb.)
            self.ensure_loaded(resolved, include_all_categories=True)
            with self._lock:
                all_quotes = list(self._league_quotes.get(resolved, []))
            match = _find(all_quotes)
        return match

    def lookup_unidentified_unique(self, league: str, base_type: str) -> list[EconomyQuote]:
        """Tanımsız (Unidentified) bir Unique tabanının tüm olası Unique fiyatlarını döndürür."""
        resolved = self.resolve_league(league)
        self.ensure_loaded(resolved, include_all_categories=False)
        target = _norm_key(base_type)
        matches: dict[str, EconomyQuote] = {}
        with self._lock:
            quotes = list(self._league_quotes.get(resolved, []))
        for q in quotes:
            if not q.category.startswith("Unique"):
                continue
            if _norm_key(q.base_type) == target:
                existing = matches.get(q.name)
                if existing is None or (existing.corrupted and not q.corrupted):
                    matches[q.name] = q
        return sorted(matches.values(), key=lambda x: x.exalted_value, reverse=True)

    def search_market(
        self,
        league: str,
        query: str = "",
        category: str | None = None,
        include_all: bool = False,
    ) -> list[EconomyQuote]:
        """Piyasa gezgini ve hızlı arama için akıllı isim/kategori filtreler."""
        resolved = self.resolve_league(league)
        is_non_core = bool(
            category
            and category != "ALL"
            and category not in CORE_EXCHANGE_CATEGORIES
            and category not in CORE_STASH_CATEGORIES
        )
        self.ensure_loaded(resolved, include_all_categories=bool(include_all or is_non_core))
        with self._lock:
            quotes = list(self._league_quotes.get(resolved, []))
        q_norm = _norm_key(query)
        q_tokens = _query_tokens(q_norm)

        scored: list[tuple[int, int, float, EconomyQuote]] = []
        for q in quotes:
            if category and category != "ALL" and q.category != category:
                continue
            if not q_norm:
                scored.append((0, 0, q.exalted_value, q))
                continue
            score = _score_quote_match(q_norm, q_tokens, q)
            if score is not None:
                tier, sub_rank = score
                scored.append((tier, sub_rank, q.exalted_value, q))

        # Önce en iyi eşleşme kademesi (küçük = daha iyi), sonra yüksek değer
        scored.sort(key=lambda item: (item[0], item[1], -item[2]))
        return [item[3] for item in scored]


def _query_tokens(norm_text: str) -> list[str]:
    return [tok for tok in re.split(r"[^a-z0-9']+", norm_text) if tok]


def _score_quote_match(q_norm: str, q_tokens: list[str], quote: EconomyQuote) -> tuple[int, int] | None:
    """Eşya adını sorguyla 4 kademede eşleştirir; eşleşmezse ``None`` döner.

    Kademe 0: Tam ad/taban eşleşmesi
    Kademe 1: Alt dize eşleşmesi (ad, taban veya "ad taban")
    Kademe 2: Sorgudaki tüm kelimelerin ad+taban içinde geçmesi (farklı sıra dahil)
    Kademe 3: Bilinen eşya adının tüm kelimelerinin uzun sorgu içinde geçmesi
              (örn. "Painter's Servant Runemastered Torn Gloves" -> "Painter's Servant")
    """
    name_norm = _norm_key(quote.name)
    base_norm = _norm_key(quote.base_type)
    combined = f"{name_norm} {base_norm}".strip() if base_norm and base_norm != name_norm else name_norm

    if q_norm == name_norm or q_norm == base_norm or q_norm == combined:
        return (0, 0 if q_norm == name_norm else 1)

    if q_norm in name_norm:
        return (1, 0)
    if q_norm in base_norm or q_norm in combined:
        return (1, 1)

    if not q_tokens:
        return None

    comb_tokens = set(_query_tokens(combined))
    if all(tok in comb_tokens for tok in q_tokens):
        return (2, len(comb_tokens) - len(q_tokens))

    # Uzun oyun içi tam adlardan bilinen Unique/eşya adını yakala
    name_tokens = _query_tokens(name_norm)
    q_token_set = set(q_tokens)
    if len(name_tokens) >= 2 and all(tok in q_token_set for tok in name_tokens):
        extra = len(q_token_set) - len(name_tokens)
        return (3, extra)
    if (
        len(name_tokens) == 1
        and len(name_tokens[0]) >= 5
        and len(q_tokens) >= 2
        and name_tokens[0] in q_token_set
        and quote.category.startswith("Unique")
    ):
        return (3, len(q_token_set))

    return None
