"""Passive, rate-limit-safe live Trade2 search watcher (pure, zero Qt imports).

Safety guarantees:
- Enforces ``MIN_POLL_INTERVAL_S = 45`` seconds between polls per rule.
- Deduplicates listings by ``listing_id``.
- Automatically pauses a rule when HTTP 403 or 429 is returned.
- NEVER auto-buys, auto-whispers, or auto-teleports.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import get_config_dir
from .models import TradeListing, TradeSearchResult

MIN_POLL_INTERVAL_S = 45
MAX_POLL_INTERVAL_S = 300
DEFAULT_WATCHER_FILENAME = "live_watcher.json"
_MAX_SEEN_IDS = 1000
_MAX_HITS = 200

_RATE_LIMIT_RE = re.compile(r"\b429\b|rate[\s_-]*limit|too many requests", re.IGNORECASE)
_FORBIDDEN_RE = re.compile(r"\b403\b|forbidden|cloudflare|access denied", re.IGNORECASE)


def clamp_poll_interval(interval_s: int | float) -> int:
    """Clamp poll interval into safe Trade2 bounds (at least ``MIN_POLL_INTERVAL_S``)."""
    try:
        val = int(round(float(interval_s)))
    except (TypeError, ValueError):
        val = 60
    return max(MIN_POLL_INTERVAL_S, min(MAX_POLL_INTERVAL_S, val))


@dataclass
class WatchRule:
    """A single passive Trade2 search watch rule."""

    rule_id: str
    name: str
    league: str
    query_payload: dict[str, Any] = field(default_factory=dict)
    max_price_ex: float | None = None
    interval_s: int = 60
    enabled: bool = True
    last_seen_ids: set[str] = field(default_factory=set)
    last_checked_at: float = 0.0
    hit_count: int = 0
    status: str = "idle"

    def __post_init__(self) -> None:
        self.interval_s = max(MIN_POLL_INTERVAL_S, int(self.interval_s or 60))
        if not isinstance(self.last_seen_ids, set):
            self.last_seen_ids = {str(x) for x in (self.last_seen_ids or ()) if x}
        if not isinstance(self.query_payload, dict):
            self.query_payload = {}
        if self.max_price_ex is not None:
            try:
                mp = float(self.max_price_ex)
                self.max_price_ex = mp if mp > 0 else None
            except (TypeError, ValueError):
                self.max_price_ex = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "name": self.name,
            "league": self.league,
            "query_payload": self.query_payload,
            "max_price_ex": self.max_price_ex,
            "interval_s": max(MIN_POLL_INTERVAL_S, int(self.interval_s)),
            "enabled": bool(self.enabled),
            "last_seen_ids": sorted(self.last_seen_ids)[-_MAX_SEEN_IDS:],
            "last_checked_at": float(self.last_checked_at),
            "hit_count": int(self.hit_count),
            "status": str(self.status),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WatchRule:
        return cls(
            rule_id=str(data.get("rule_id") or "").strip(),
            name=str(data.get("name") or "").strip() or "Rule",
            league=str(data.get("league") or "").strip(),
            query_payload=dict(data.get("query_payload") or {}),
            max_price_ex=data.get("max_price_ex"),
            interval_s=int(data.get("interval_s") or 60),
            enabled=bool(data.get("enabled", True)),
            last_seen_ids={str(x) for x in (data.get("last_seen_ids") or []) if x},
            last_checked_at=float(data.get("last_checked_at") or 0.0),
            hit_count=int(data.get("hit_count") or 0),
            status=str(data.get("status") or "idle"),
        )


@dataclass(frozen=True)
class WatchHit:
    """A newly discovered listing matching a ``WatchRule`` (passive alert only)."""

    rule_id: str
    rule_name: str
    listing: TradeListing
    found_at: float


class LiveSearchWatcher:
    """Manages passive Trade2 watch rules, polling intervals, dedup, and persistence."""

    def __init__(self, path: Path | None = None) -> None:
        self.path: Path = Path(path) if path is not None else (get_config_dir() / DEFAULT_WATCHER_FILENAME)
        self._rules: dict[str, WatchRule] = {}
        self._hits: list[WatchHit] = []

    @property
    def rules(self) -> list[WatchRule]:
        return list(self._rules.values())

    @property
    def hits(self) -> list[WatchHit]:
        return list(self._hits)

    def get_rule(self, rule_id: str) -> WatchRule | None:
        return self._rules.get(rule_id)

    def add_rule(self, rule: WatchRule) -> WatchRule:
        rule.interval_s = max(MIN_POLL_INTERVAL_S, int(rule.interval_s or 60))
        self._rules[rule.rule_id] = rule
        return rule

    def remove_rule(self, rule_id: str) -> bool:
        return self._rules.pop(rule_id, None) is not None

    def set_rule_enabled(self, rule_id: str, enabled: bool) -> bool:
        rule = self._rules.get(rule_id)
        if rule is None:
            return False
        rule.enabled = bool(enabled)
        if rule.enabled:
            if rule.status.startswith("paused"):
                rule.status = "idle"
        else:
            if not rule.status.startswith("paused_4"):
                rule.status = "paused"
        return True

    def clear_hits(self) -> None:
        self._hits.clear()

    def due_rules(self, now: float) -> list[WatchRule]:
        """Return enabled rules whose safe cooldown window has elapsed."""
        current = float(now)
        due: list[WatchRule] = []
        for rule in self._rules.values():
            if not rule.enabled:
                continue
            min_wait = max(MIN_POLL_INTERVAL_S, int(rule.interval_s))
            if rule.last_checked_at <= 0.0 or (current - rule.last_checked_at) >= min_wait:
                due.append(rule)
        return due

    def record_poll_result(
        self,
        rule_id: str,
        result: TradeSearchResult,
        now: float,
    ) -> list[WatchHit]:
        """Process a Trade2 search response, dedup listings, and pause on 403/429."""
        rule = self._rules.get(rule_id)
        if rule is None:
            return []

        current = float(now)
        rule.last_checked_at = current

        err = (result.error or "").strip()
        if err:
            if _RATE_LIMIT_RE.search(err):
                rule.enabled = False
                rule.status = "paused_429"
                return []
            if _FORBIDDEN_RE.search(err):
                rule.enabled = False
                rule.status = "paused_403"
                return []
            rule.status = f"error: {err[:60]}"
            return []

        rule.status = "ok"
        new_hits: list[WatchHit] = []
        for listing in result.listings or []:
            lid = (listing.listing_id or "").strip()
            if not lid or lid in rule.last_seen_ids:
                continue
            rule.last_seen_ids.add(lid)
            if (
                rule.max_price_ex is not None
                and rule.max_price_ex > 0
                and (listing.exalted_value <= 0 or listing.exalted_value > rule.max_price_ex)
            ):
                continue
            rule.hit_count += 1
            hit = WatchHit(
                rule_id=rule.rule_id,
                rule_name=rule.name,
                listing=listing,
                found_at=current,
            )
            new_hits.append(hit)

        if len(rule.last_seen_ids) > _MAX_SEEN_IDS:
            # Trim deterministically while preserving newly added IDs.
            new_ids = {h.listing.listing_id for h in new_hits}
            keep = list(new_ids)
            for oid in rule.last_seen_ids:
                if len(keep) >= _MAX_SEEN_IDS:
                    break
                if oid not in new_ids:
                    keep.append(oid)
            rule.last_seen_ids = set(keep)

        if new_hits:
            self._hits = (new_hits + self._hits)[:_MAX_HITS]
        return new_hits

    def save(self) -> Path:
        """Atomically persist watch rules to ``self.path`` via ``os.replace``."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "rules": [r.to_dict() for r in self._rules.values()],
        }
        raw = json.dumps(payload, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".live_watcher_",
            suffix=".tmp",
            dir=str(self.path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return self.path

    def load(self) -> None:
        """Load persisted watch rules if present; safely ignore missing/corrupt files."""
        try:
            if not self.path.exists():
                return
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        loaded: dict[str, WatchRule] = {}
        for item in data.get("rules") or []:
            if not isinstance(item, dict):
                continue
            rule = WatchRule.from_dict(item)
            if rule.rule_id:
                loaded[rule.rule_id] = rule
        self._rules = loaded
