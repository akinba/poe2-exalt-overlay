"""Uygulama yapılandırması ve yerel önbellek yolları."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_VALID_BUDGET_CURRENCIES = ("exalted_eq", "exalted", "divine", "chaos")
_BOOL_FIELDS = (
    "dashboard_overlay_mode",
    "show_ingame_dock",
    "auto_check_updates",
    "show_whats_new",
    "instant_buyout_only",
    "hideout_f5_open_world_map",
    "show_dashboard_on_start",
    "stash_highlight_enabled",
    "stash_heatmap_enabled",
    "alerts_enabled",
    "chat_macros_enabled",
    "session_hud_enabled",
    "hud_show_chaos",
    "hud_show_zone",
    "hud_show_deaths",
    "hud_show_build",
    "watcher_enabled",
    "show_news_ticker",
    "maintenance_alerts_enabled",
)
_VALID_BUILD_PRESETS = (
    "deadeye_lightning",
    "titan_slam",
    "witch_minions",
    "stormweaver_es",
    "invoker_crit",
    "custom",
)
_HOTKEY_FIELDS = (
    "hotkey_price_check",
    "hotkey_open_trade",
    "hotkey_quick_search",
    "hotkey_toggle_dashboard",
    "hotkey_hideout",
)


def _parse_bool(val: Any, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        if isinstance(val, float) and not math.isfinite(val):
            return default
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off", ""):
            return False
    return default


def _parse_float(
    val: Any,
    default: float,
    min_val: float | None = None,
    max_val: float | None = None,
) -> float:
    if isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    if min_val is not None:
        num = max(min_val, num)
    if max_val is not None:
        num = min(max_val, num)
    return num


def _parse_int(
    val: Any,
    default: int,
    min_val: int | None = None,
    max_val: int | None = None,
) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, float) and not math.isfinite(val):
        return default
    try:
        num = int(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if min_val is not None:
        num = max(min_val, num)
    if max_val is not None:
        num = min(max_val, num)
    return num


def get_config_dir() -> Path:
    """Platforma göre ayar dizinini döndürür."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "PoE2ExaltOverlay"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "poe2-exalt-overlay"


def get_cache_dir() -> Path:
    """Platforma göre önbellek dizinini döndürür."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "PoE2ExaltOverlay" / "cache"
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".cache")
    return base / "poe2-exalt-overlay"


@dataclass
class AppConfig:
    league: str = "auto"
    language: str = "tr"
    hotkey_price_check: str = "Ctrl+D"
    hotkey_open_trade: str = "Ctrl+Alt+D"
    hotkey_quick_search: str = "Ctrl+Shift+D"
    hotkey_toggle_dashboard: str = "F9"
    hotkey_hideout: str = "F5"
    hideout_f5_open_world_map: bool = True
    overlay_opacity: float = 0.94
    dashboard_overlay_mode: bool = True
    dashboard_opacity: float = 0.95
    show_ingame_dock: bool = True
    instant_buyout_only: bool = True
    min_roll_ratio: float = 0.85
    poesessid: str = ""
    account_name: str = ""
    character_level: int = 0
    upgrade_budget: float = 20.0
    upgrade_budget_currency: str = "exalted_eq"
    show_dashboard_on_start: bool = True
    auto_check_updates: bool = True
    show_whats_new: bool = True
    last_seen_version: str = ""
    skipped_version: str = ""
    stash_highlight_enabled: bool = True
    stash_highlight_grid: int = 12
    stash_highlight_rect: list[int] | None = None
    stash_heatmap_enabled: bool = True
    alerts_enabled: bool = True
    alerts_mid_exalted: float = 15.0
    alerts_high_divines: float = 1.0
    chat_macros_enabled: bool = False
    client_log_path: str = ""
    active_build_preset: str = "custom"
    shop_max_sold_history: int = 500
    session_hud_enabled: bool = True
    hud_show_chaos: bool = True
    hud_show_zone: bool = True
    hud_show_deaths: bool = True
    hud_show_build: bool = True
    watcher_enabled: bool = False
    watcher_interval_s: int = 60
    show_news_ticker: bool = True
    maintenance_alerts_enabled: bool = True
    quick_replies: list[str] = field(
        default_factory=lambda: [
            "/remaining",
            "/passives",
            "/dnd",
            "1 min in map",
            "ty gl!",
            "sold, sry",
        ]
    )
    history: list[dict[str, Any]] = field(default_factory=list)
    ui_layout: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def config_path(cls) -> Path:
        return get_config_dir() / "config.json"

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        target = path or cls.config_path()
        try:
            if not target.exists():
                return cls()
            raw = json.loads(target.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        if not isinstance(raw, dict):
            return cls()
        defaults = asdict(cls())
        merged: dict[str, Any] = {}
        for k, default_val in defaults.items():
            val = raw.get(k, default_val)
            if k == "language":
                raw_lang = val.strip().lower() if isinstance(val, str) else "tr"
                if raw_lang in ("zh-cn", "zh_cn", "zh-hans", "zh"):
                    val = "zh"
                elif raw_lang in ("tr", "en"):
                    val = raw_lang
                else:
                    val = "tr"
            elif k == "overlay_opacity":
                val = _parse_float(val, default_val, 0.45, 1.0)
            elif k == "dashboard_opacity":
                val = _parse_float(val, default_val, 0.55, 1.0)
            elif k in _BOOL_FIELDS:
                val = _parse_bool(val, default_val)
            elif k in _HOTKEY_FIELDS:
                val = val.strip() if isinstance(val, str) and val.strip() else default_val
            elif k == "upgrade_budget_currency":
                if isinstance(val, str) and val.strip() in _VALID_BUDGET_CURRENCIES:
                    val = val.strip()
                else:
                    val = default_val
            elif k in ("league", "poesessid", "account_name"):
                val = val if isinstance(val, str) else default_val
            elif k == "client_log_path":
                val = val.strip() if isinstance(val, str) else default_val
            elif k == "active_build_preset":
                raw_preset = val.strip() if isinstance(val, str) else default_val
                val = raw_preset if raw_preset in _VALID_BUILD_PRESETS else "custom"
            elif k == "shop_max_sold_history":
                val = _parse_int(val, default_val, 50, 5000)
            elif k == "watcher_interval_s":
                val = _parse_int(val, default_val, 45, 300)
            elif k in ("last_seen_version", "skipped_version"):
                val = val.strip() if isinstance(val, str) else default_val
            elif k == "stash_highlight_grid":
                g = _parse_int(val, default_val, 12, 24)
                val = 24 if g >= 24 else 12
            elif k == "stash_highlight_rect":
                if isinstance(val, (list, tuple)) and len(val) == 4:
                    parsed_r = [_parse_int(v, -999999) for v in val]
                    if parsed_r[2] >= 120 and parsed_r[3] >= 120 and all(v > -900000 for v in parsed_r):
                        val = parsed_r
                    else:
                        val = None
                else:
                    val = None
            elif k == "min_roll_ratio":
                val = _parse_float(val, default_val, 0.5, 1.0)
            elif k == "character_level":
                val = _parse_int(val, default_val, 0, 100)
            elif k == "upgrade_budget":
                val = _parse_float(val, default_val, 0.0, None)
            elif k == "alerts_mid_exalted":
                val = _parse_float(val, default_val, 1.0, None)
            elif k == "alerts_high_divines":
                val = _parse_float(val, default_val, 0.1, None)
            elif k == "quick_replies":
                if isinstance(val, (list, tuple)):
                    cleaned_replies: list[str] = []
                    for item in val:
                        if not isinstance(item, str):
                            continue
                        s = item.replace("\r", " ").replace("\n", " ").strip()
                        if s:
                            cleaned_replies.append(s[:250])
                    val = cleaned_replies[:24]
                else:
                    val = list(default_val)
            elif k == "history" and not isinstance(val, list):
                val = []
            elif k == "ui_layout" and not isinstance(val, dict):
                val = {}
            merged[k] = val
        return cls(**merged)

    def save(self, path: Path | None = None) -> Path:
        target = path or self.config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(self)
        payload["history"] = payload["history"][:50]
        encoded = json.dumps(payload, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.",
            suffix=".tmp",
            dir=str(target.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(encoded)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return target

    def add_history(self, entry: dict[str, Any], max_items: int = 40) -> None:
        self.history.insert(0, entry)
        self.history = self.history[:max_items]
        self.save()
