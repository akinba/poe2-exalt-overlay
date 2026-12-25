"""Pure (zero-Qt) PoE 2 mapping session tracker with portal re-entry guard."""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .client_log import (
    LogEvent,
    _is_entered_town_name,
    _is_hideout_area,
    _town_name_from_area_id,
    _tr_lower,
)

_MAX_RECENT_ZONES = 50
_MAP_AREA_ID_PREFIXES = ("map", "endgame_map", "atlas", "pinnacle", "citadel", "uber")


@dataclass
class ZoneVisit:
    zone_name: str
    area_id: str = ""
    area_level: int | None = None
    instance_key: str = ""
    entered_at: float = 0.0
    left_at: float | None = None
    duration_s: float = 0.0
    deaths: int = 0
    is_hideout: bool = False
    is_town: bool = False
    is_map: bool = False
    completed: bool = False


@dataclass(frozen=True)
class SessionSnapshot:
    is_running: bool = False
    elapsed_s: float = 0.0
    active_map_name: str = ""
    active_map_area_id: str = ""
    active_map_level: int | None = None
    active_map_elapsed_s: float = 0.0
    current_zone_name: str = ""
    current_in_hideout: bool = False
    current_in_town: bool = False
    maps_completed: int = 0
    maps_per_hour: float = 0.0
    hideout_pct: float = 0.0
    hideout_s: float = 0.0
    deaths: int = 0
    levels_gained: int = 0
    exalted_earned: float = 0.0
    divine_rate: float = 0.0
    div_per_hour: float = 0.0
    recent_zones: list[ZoneVisit] = field(default_factory=list)


def _norm_key(text: str) -> str:
    return _tr_lower(text.strip())


def _classify_zone(
    area_name: str,
    area_id: str,
    area_level: int | None,
) -> tuple[bool, bool, bool]:
    """Return `(is_hideout, is_town, is_map)` for a zone transition."""
    is_hideout = _is_hideout_area(area_id) or _is_hideout_area(area_name)
    if is_hideout:
        return True, False, False

    town_from_id = _town_name_from_area_id(area_id) if area_id else None
    is_town = town_from_id is not None or _is_entered_town_name(area_name)
    if is_town:
        return False, True, False

    id_low = area_id.strip().lower()
    if id_low.startswith(_MAP_AREA_ID_PREFIXES):
        return False, False, True
    if area_level is not None and area_level >= 65:
        return False, False, True
    if not area_id and area_level is None and area_name.strip():
        return False, False, True
    return False, False, False


def _display_zone_name(area_name: str, area_id: str) -> str:
    if area_name.strip():
        return area_name.strip()
    if area_id.strip():
        town = _town_name_from_area_id(area_id)
        return town or area_id.strip()
    return ""


def _copy_visit(visit: ZoneVisit) -> ZoneVisit:
    return ZoneVisit(
        zone_name=visit.zone_name,
        area_id=visit.area_id,
        area_level=visit.area_level,
        instance_key=visit.instance_key,
        entered_at=visit.entered_at,
        left_at=visit.left_at,
        duration_s=visit.duration_s,
        deaths=visit.deaths,
        is_hideout=visit.is_hideout,
        is_town=visit.is_town,
        is_map=visit.is_map,
        completed=visit.completed,
    )


class SessionTracker:
    """Tracks live mapping session metrics from ClientLogTailer events.

    Same-instance re-entry guard:
    Returning to the active map after a hideout/town trip (matching `instance_key`,
    or matching `area_name` when no distinct `instance_key` is present) resumes the
    active map visit and timer instead of double-counting `maps_completed`.
    """

    def __init__(self, now_fn: Callable[[], float] = time.time) -> None:
        self._now_fn = now_fn
        self._running: bool = False
        self._last_tick: float | None = None
        self._elapsed_s: float = 0.0
        self._hideout_s: float = 0.0

        self._deaths: int = 0
        self._levels_gained: int = 0
        self._last_char_level: int | None = None
        self._exalted_earned: float = 0.0
        self._divine_rate: float = 0.0
        self._maps_completed: int = 0

        self._recent_zones: list[ZoneVisit] = []
        self._current_visit: ZoneVisit | None = None
        self._active_map: ZoneVisit | None = None
        self._last_area_gen_ts: float | None = None
        self._last_area_gen_key: str = ""
        self._in_active_map_now: bool = False

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._last_tick = float(self._now_fn())

    def pause(self) -> None:
        if not self._running:
            return
        self._advance_to(self._safe_now())
        self._running = False
        self._last_tick = None

    def reset(self) -> None:
        self._elapsed_s = 0.0
        self._hideout_s = 0.0
        self._deaths = 0
        self._levels_gained = 0
        self._last_char_level = None
        self._exalted_earned = 0.0
        self._maps_completed = 0
        self._recent_zones.clear()
        self._current_visit = None
        self._active_map = None
        self._last_area_gen_ts = None
        self._last_area_gen_key = ""
        self._in_active_map_now = False
        self._last_tick = float(self._now_fn()) if self._running else None

    def set_divine_rate(self, exalted_per_divine: float) -> None:
        try:
            rate = float(exalted_per_divine)
        except (TypeError, ValueError):
            return
        if not math.isfinite(rate) or rate < 0:
            return
        self._divine_rate = rate

    def add_realized_profit(self, exalted: float) -> None:
        try:
            val = float(exalted)
        except (TypeError, ValueError):
            return
        if not math.isfinite(val):
            return
        self._exalted_earned += val

    def _safe_now(self) -> float:
        now = float(self._now_fn())
        if self._last_tick is not None and now < self._last_tick:
            return self._last_tick
        return now

    def _event_ts(self, ev: LogEvent) -> float:
        now = float(self._now_fn())
        if ev.timestamp > 0:
            if self._last_tick is None or abs(ev.timestamp - now) <= 86400.0:
                if self._last_tick is not None:
                    return max(self._last_tick, ev.timestamp)
                return ev.timestamp
        return self._safe_now()

    def _advance_to(self, ts: float) -> None:
        if not self._running:
            return
        if self._last_tick is None:
            self._last_tick = ts
            return
        delta = ts - self._last_tick
        if delta <= 0:
            return
        self._elapsed_s += delta
        if self._current_visit is not None:
            self._current_visit.duration_s += delta
            if self._current_visit.is_hideout:
                self._hideout_s += delta
        self._last_tick = ts

    def _append_visit(self, visit: ZoneVisit) -> None:
        self._recent_zones.append(visit)
        if len(self._recent_zones) > _MAX_RECENT_ZONES:
            overflow = len(self._recent_zones) - _MAX_RECENT_ZONES
            del self._recent_zones[:overflow]

    def _is_same_active_map(
        self,
        area_name: str,
        area_id: str,
        instance_key: str,
    ) -> bool:
        active = self._active_map
        if active is None:
            return False

        # If both carry explicit instance keys with seeds, compare them directly
        # so opening a brand-new instance of the same map layout counts separately.
        if active.instance_key and instance_key:
            active_has_seed = "#" in active.instance_key
            new_has_seed = "#" in instance_key
            if active_has_seed and new_has_seed:
                return active.instance_key == instance_key
            if active.instance_key == instance_key:
                return True

        # Portal re-entry without seed: match by area_id or area_name
        if area_id and active.area_id and area_id.strip().lower() == active.area_id.strip().lower():
            return True
        if area_name and active.zone_name and _norm_key(area_name) == _norm_key(active.zone_name):
            return True
        return False

    def _handle_zone_transition(
        self,
        ev: LogEvent,
        ts: float,
    ) -> None:
        name = _display_zone_name(ev.area_name, ev.area_id)
        if not name:
            return
        is_hideout, is_town, is_map = _classify_zone(ev.area_name, ev.area_id, ev.area_level)

        # Pair `area_entered` directly following `area_generated` (same zone load).
        if (
            ev.kind == "area_entered"
            and self._current_visit is not None
            and self._last_area_gen_ts is not None
            and abs(ts - self._last_area_gen_ts) <= 60.0
            and (
                (ev.instance_key and ev.instance_key == self._last_area_gen_key)
                or (ev.area_id and ev.area_id.lower() == self._current_visit.area_id.lower())
            )
        ):
            self._current_visit.zone_name = name
            if ev.area_id and not self._current_visit.area_id:
                self._current_visit.area_id = ev.area_id
            if ev.area_level is not None and self._current_visit.area_level is None:
                self._current_visit.area_level = ev.area_level
            if ev.instance_key and not self._current_visit.instance_key:
                self._current_visit.instance_key = ev.instance_key
            self._last_area_gen_ts = None
            self._last_area_gen_key = ""
            return

        if ev.kind == "area_generated":
            self._last_area_gen_ts = ts
            self._last_area_gen_key = ev.instance_key
        else:
            self._last_area_gen_ts = None
            self._last_area_gen_key = ""

        # Same-instance re-entry guard for maps (portal back from hideout/town).
        if is_map and self._is_same_active_map(ev.area_name, ev.area_id, ev.instance_key):
            active = self._active_map
            assert active is not None
            if self._current_visit is not None and self._current_visit is not active:
                self._current_visit.left_at = ts
            # Enrich active map metadata if entering with better info
            if ev.area_name.strip() and active.zone_name == active.area_id:
                active.zone_name = ev.area_name.strip()
            if ev.area_level is not None and active.area_level is None:
                active.area_level = ev.area_level
            if ev.instance_key and "#" in ev.instance_key and "#" not in active.instance_key:
                active.instance_key = ev.instance_key
            active.left_at = None
            self._current_visit = active
            self._in_active_map_now = True
            return

        # Close previous non-map visit or mark previous map complete when moving to a new map.
        if self._current_visit is not None:
            self._current_visit.left_at = ts

        # Consecutive hideout/town entered events without leaving shouldn't duplicate rows.
        if (
            self._current_visit is not None
            and (is_hideout and self._current_visit.is_hideout)
            and _norm_key(name) == _norm_key(self._current_visit.zone_name)
        ):
            self._current_visit.left_at = None
            return

        if is_map:
            if self._active_map is not None:
                self._active_map.completed = True
                if self._active_map.left_at is None:
                    self._active_map.left_at = ts
            visit = ZoneVisit(
                zone_name=name,
                area_id=ev.area_id,
                area_level=ev.area_level,
                instance_key=ev.instance_key,
                entered_at=ts,
                is_map=True,
            )
            self._active_map = visit
            self._current_visit = visit
            self._in_active_map_now = True
            self._maps_completed += 1
            self._append_visit(visit)
            return

        # Hideout, town, or campaign zone.
        visit = ZoneVisit(
            zone_name=name,
            area_id=ev.area_id,
            area_level=ev.area_level,
            instance_key=ev.instance_key,
            entered_at=ts,
            is_hideout=is_hideout,
            is_town=is_town,
            is_map=False,
        )
        self._current_visit = visit
        self._in_active_map_now = False
        self._append_visit(visit)

    def ingest_events(self, events: list[LogEvent]) -> None:
        if not self._running or not events:
            return
        for ev in events:
            ts = self._event_ts(ev)
            self._advance_to(ts)

            if ev.kind in ("area_generated", "area_entered"):
                self._handle_zone_transition(ev, ts)
            elif ev.kind == "death":
                self._deaths += 1
                if self._current_visit is not None:
                    self._current_visit.deaths += 1
            elif ev.kind == "level_up":
                if ev.area_level is not None and ev.area_level > 0:
                    if self._last_char_level is None:
                        self._levels_gained += 1
                    elif ev.area_level > self._last_char_level:
                        self._levels_gained += ev.area_level - self._last_char_level
                    self._last_char_level = ev.area_level
                else:
                    self._levels_gained += 1

    def snapshot(self) -> SessionSnapshot:
        if self._running:
            self._advance_to(self._safe_now())

        elapsed = self._elapsed_s
        hideout_pct = (self._hideout_s / elapsed * 100.0) if elapsed > 0 else 0.0
        hideout_pct = max(0.0, min(100.0, hideout_pct))
        maps_per_hour = (self._maps_completed * 3600.0 / elapsed) if elapsed >= 1.0 else 0.0
        div_per_hour = (
            (self._exalted_earned / self._divine_rate) * 3600.0 / elapsed
            if elapsed >= 1.0 and self._divine_rate > 0
            else 0.0
        )

        active = self._active_map
        cur = self._current_visit
        return SessionSnapshot(
            is_running=self._running,
            elapsed_s=elapsed,
            active_map_name=active.zone_name if active is not None else "",
            active_map_area_id=active.area_id if active is not None else "",
            active_map_level=active.area_level if active is not None else None,
            active_map_elapsed_s=active.duration_s if active is not None else 0.0,
            current_zone_name=cur.zone_name if cur is not None else "",
            current_in_hideout=cur.is_hideout if cur is not None else False,
            current_in_town=cur.is_town if cur is not None else False,
            maps_completed=self._maps_completed,
            maps_per_hour=maps_per_hour,
            hideout_pct=hideout_pct,
            hideout_s=self._hideout_s,
            deaths=self._deaths,
            levels_gained=self._levels_gained,
            exalted_earned=self._exalted_earned,
            divine_rate=self._divine_rate,
            div_per_hour=div_per_hour,
            recent_zones=[_copy_visit(v) for v in self._recent_zones],
        )


def save_snapshot(snapshot: SessionSnapshot, path: Path | str) -> None:
    """Atomically write a SessionSnapshot as UTF-8 JSON using os.replace()."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(snapshot)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=target.name + ".", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def load_snapshot(path: Path | str) -> SessionSnapshot | None:
    """Load a SessionSnapshot JSON file, returning None if missing or malformed."""
    target = Path(path)
    try:
        if not target.is_file():
            return None
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        zones_raw = raw.get("recent_zones") or []
        zones: list[ZoneVisit] = []
        if isinstance(zones_raw, list):
            for entry in zones_raw[-_MAX_RECENT_ZONES:]:
                if not isinstance(entry, dict):
                    continue
                lvl = entry.get("area_level")
                zones.append(
                    ZoneVisit(
                        zone_name=str(entry.get("zone_name", "")),
                        area_id=str(entry.get("area_id", "")),
                        area_level=int(lvl) if isinstance(lvl, (int, float)) and not isinstance(lvl, bool) else None,
                        instance_key=str(entry.get("instance_key", "")),
                        entered_at=float(entry.get("entered_at", 0.0) or 0.0),
                        left_at=float(entry["left_at"]) if entry.get("left_at") is not None else None,
                        duration_s=float(entry.get("duration_s", 0.0) or 0.0),
                        deaths=int(entry.get("deaths", 0) or 0),
                        is_hideout=bool(entry.get("is_hideout", False)),
                        is_town=bool(entry.get("is_town", False)),
                        is_map=bool(entry.get("is_map", False)),
                        completed=bool(entry.get("completed", False)),
                    )
                )
        active_lvl = raw.get("active_map_level")
        return SessionSnapshot(
            is_running=bool(raw.get("is_running", False)),
            elapsed_s=float(raw.get("elapsed_s", 0.0) or 0.0),
            active_map_name=str(raw.get("active_map_name", "")),
            active_map_area_id=str(raw.get("active_map_area_id", "")),
            active_map_level=int(active_lvl) if isinstance(active_lvl, (int, float)) and not isinstance(active_lvl, bool) else None,
            active_map_elapsed_s=float(raw.get("active_map_elapsed_s", 0.0) or 0.0),
            current_zone_name=str(raw.get("current_zone_name", "")),
            current_in_hideout=bool(raw.get("current_in_hideout", False)),
            current_in_town=bool(raw.get("current_in_town", False)),
            maps_completed=int(raw.get("maps_completed", 0) or 0),
            maps_per_hour=float(raw.get("maps_per_hour", 0.0) or 0.0),
            hideout_pct=float(raw.get("hideout_pct", 0.0) or 0.0),
            hideout_s=float(raw.get("hideout_s", 0.0) or 0.0),
            deaths=int(raw.get("deaths", 0) or 0),
            levels_gained=int(raw.get("levels_gained", 0) or 0),
            exalted_earned=float(raw.get("exalted_earned", 0.0) or 0.0),
            divine_rate=float(raw.get("divine_rate", 0.0) or 0.0),
            div_per_hour=float(raw.get("div_per_hour", 0.0) or 0.0),
            recent_zones=zones,
        )
    except Exception:
        return None
