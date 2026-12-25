"""Pure-Python atomic persistence for saved Live Search watches (zero Qt imports)."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import get_config_dir

DEFAULT_LIVE_WATCHES_FILENAME = "live_watches.json"
MAX_SAVED_LIVE_WATCHES = 50


def _parse_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off", ""):
            return False
    return default


@dataclass
class SavedLiveWatch:
    """Kalıcı olarak saklanan tek bir Canlı Arama tanımı (oturum çerezi veya ilan içermez)."""

    watch_id: str
    league: str
    query_id: str = ""
    live_url: str = ""
    label: str = ""
    payload: dict[str, Any] | None = None
    hide_above_cap: bool = False
    expanded: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "watch_id": str(self.watch_id),
            "league": str(self.league),
            "query_id": str(self.query_id),
            "live_url": str(self.live_url),
            "label": str(self.label),
            "payload": copy.deepcopy(self.payload) if isinstance(self.payload, dict) else None,
            "hide_above_cap": bool(self.hide_above_cap),
            "expanded": bool(self.expanded),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SavedLiveWatch | None:
        if not isinstance(data, dict):
            return None
        watch_id = str(data.get("watch_id") or "").strip()
        league = str(data.get("league") or "").strip()
        query_id = str(data.get("query_id") or "").strip()
        live_url = str(data.get("live_url") or "").strip()
        label = str(data.get("label") or "").strip()
        raw_payload = data.get("payload")
        payload = copy.deepcopy(raw_payload) if isinstance(raw_payload, dict) else None
        if payload is None and not (league and query_id):
            return None
        if not watch_id:
            if league and query_id:
                watch_id = f"{league}:{query_id}"
            else:
                return None
        return cls(
            watch_id=watch_id,
            league=league,
            query_id=query_id,
            live_url=live_url,
            label=label,
            payload=payload,
            hide_above_cap=_parse_bool(data.get("hide_above_cap"), False),
            expanded=_parse_bool(data.get("expanded"), True),
        )


class LiveWatchStore:
    """Manages atomic JSON save/load for ``LiveSearchWindow`` saved watches."""

    def __init__(self, path: Path | None = None) -> None:
        self.path: Path = (
            Path(path) if path is not None else (get_config_dir() / DEFAULT_LIVE_WATCHES_FILENAME)
        )

    def load(self) -> list[SavedLiveWatch]:
        """Load saved live watches; safely ignores missing or corrupt files."""
        try:
            if not self.path.exists():
                return []
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError, ValueError):
            return []
        if not isinstance(data, dict):
            return []
        loaded: list[SavedLiveWatch] = []
        seen_ids: set[str] = set()
        for item in data.get("watches") or []:
            if not isinstance(item, dict):
                continue
            parsed = SavedLiveWatch.from_dict(item)
            if parsed is None or parsed.watch_id in seen_ids:
                continue
            seen_ids.add(parsed.watch_id)
            loaded.append(parsed)
            if len(loaded) >= MAX_SAVED_LIVE_WATCHES:
                break
        return loaded

    def save(self, watches: list[SavedLiveWatch]) -> Path:
        """Atomically persist saved live watches to ``self.path`` via ``os.replace``."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "watches": [w.to_dict() for w in watches[:MAX_SAVED_LIVE_WATCHES]],
        }
        raw = json.dumps(payload, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".live_watches_",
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
