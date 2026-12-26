"""Uygulama içi gerçek zamanlı PoE 2 WebSocket Çoklu Anlık Arama (Multi-Watch Live Market Manager).

Tamamen pasiftir: otomatik satın alma, fısıltı veya ışınlanma yapmaz.
Birden fazla eşya/filtre sorgusunu eşzamanlı olarak ayrı WebSocket bağlantılarıyla
izler, her takibin koşul özetini ve son düşen ilanlarını kendi kartında gösterir
ve kullanıcının tek tıkla 'Hideout' veya 'Trade ↗' butonuna basmasına olanak tanır.
"""

from __future__ import annotations

import copy
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import quote

from PySide6.QtCore import QEvent, QStringListModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QCloseEvent, QColor, QMouseEvent, QShowEvent
from PySide6.QtNetwork import QAbstractSocket, QNetworkRequest
from PySide6.QtWebSockets import QWebSocket
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..alerts import play_live_drop_alert, stop_live_drop_alert
from ..i18n import t
from ..live_watches_store import SavedLiveWatch
from ..models import CurrencyRates, TradeListing
from ..notable_passives import ANOINTS_ENCHANT_STAT_ID, get_notable_by_id
from ..smart_search_presets import (
    ItemSuggestion,
    SmartPresetChip,
    format_human_query_summary,
    strip_suggestion_suffix,
)
from ..stat_matcher import CATEGORIES, WEIGHTED_SPIRIT_STAT_ID, build_trade_site_url, to_live_trade_url
from ..win_hook import flash_window_taskbar
from .search_studio import (
    SharedCorruptToggle,
    SharedItemNameEdit,
    SharedQueryPreviewPill,
    SharedStatChipsBar,
    SharedStatFilterRow,
)
from .theme import DARK_QSS, DarkDoubleSpinBox, DarkSpinBox, format_exalted

_COL_TIME = 0
_COL_ITEM = 1
_COL_PRICE = 2
_COL_SELLER = 3
_COL_ACT = 4
_MAX_WATCH_ROWS = 25
_MAX_VISIBLE_TABLE_ROWS = 8
_ROW_HEIGHT_PX = 30
_TABLE_HDR_HEIGHT_PX = 25
_POLL_INTERVAL_MS = 30_000
_WATCH_FALLBACK_COOLDOWN_S = 90.0
_GLOBAL_POLL_MIN_GAP_S = 30.0
_EXPIRY_CHECK_INTERVAL_MS = 90_000
_WATCH_EXPIRY_COOLDOWN_S = 120.0
_WS_RECONNECT_DELAYS_MS: tuple[int, ...] = (5_000, 10_000, 20_000, 30_000, 60_000)
_WS_RATE_LIMIT_DELAYS_MS: tuple[int, ...] = (15_000, 30_000, 60_000)
_WS_HTTP_STATUS_RE = re.compile(
    r"\b(?:status(?:\s+code)?[:\s]+|http[\s/]*)?(4\d\d|5\d\d)\b",
    re.IGNORECASE,
)
_WS_TRANSIENT_MARKERS: tuple[str, ...] = (
    "timeout",
    "timed out",
    "gateway",
    "bad gateway",
    "service unavailable",
    "remote host closed",
    "connection refused",
    "connection reset",
    "tls/ssl connection has been closed",
    "connection has been closed",
    "connection closed",
    "ssl connection",
    "broken pipe",
    "host not found",
    "operation timed out",
    "network",
    "temporary failure",
    "proxy",
    "ssl handshake failed",
)
_WS_TRANSIENT_SOCKET_ERRORS: tuple[QAbstractSocket.SocketError, ...] = (
    QAbstractSocket.SocketError.RemoteHostClosedError,
    QAbstractSocket.SocketError.ConnectionRefusedError,
    QAbstractSocket.SocketError.HostNotFoundError,
    QAbstractSocket.SocketError.SocketTimeoutError,
    QAbstractSocket.SocketError.NetworkError,
    QAbstractSocket.SocketError.SslHandshakeFailedError,
    QAbstractSocket.SocketError.ProxyConnectionRefusedError,
    QAbstractSocket.SocketError.ProxyConnectionClosedError,
    QAbstractSocket.SocketError.ProxyConnectionTimeoutError,
    QAbstractSocket.SocketError.SslInternalError,
    QAbstractSocket.SocketError.TemporaryError,
)


def _parse_ws_http_status(err_txt: str) -> int:
    """Qt WebSocket errorString içinden HTTP durum kodunu (4xx/5xx) çıkarır."""
    low = (err_txt or "").lower()
    if "www-authenticate" in low or "unauthorized" in low:
        return 401
    if "forbidden" in low:
        return 403
    m = _WS_HTTP_STATUS_RE.search(err_txt or "")
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    return 0


def _is_transient_ws_error(err_txt: str, http_status: int, socket_error: Any = None) -> bool:
    """Geçici sunucu/ağ kaynaklı ve otomatik yeniden bağlanılabilir WS hatası mı?"""
    if http_status in (401, 403):
        return False
    low = (err_txt or "").lower()
    if "unauthorized" in low or "forbidden" in low or "www-authenticate" in low:
        return False
    if http_status == 429 or http_status in (408, 500, 502, 503, 504, 520, 521, 522, 523, 524, 525, 526):
        return True
    if 500 <= http_status < 600:
        return True
    if socket_error in _WS_TRANSIENT_SOCKET_ERRORS:
        return True
    return any(marker in low for marker in _WS_TRANSIENT_MARKERS)


def _format_ws_error_code(err_txt: str, http_status: int, socket_error: Any = None) -> str:
    """Ham Qt QWebSocketPrivate mesajını sızdırmadan kısa ve anlaşılır kod etiketi üretir."""
    if http_status > 0:
        reasons = {
            408: "Request Timeout",
            429: "Too Many Requests",
            500: "Internal Server Error",
            502: "Bad Gateway",
            503: "Service Unavailable",
            504: "Gateway Timeout",
            520: "Web Server Error",
            521: "Web Server Down",
            522: "Connection Timed Out",
            523: "Origin Unreachable",
            524: "A Timeout Occurred",
        }
        reason = reasons.get(http_status, "")
        return f"HTTP {http_status} ({reason})" if reason else f"HTTP {http_status}"
    low = (err_txt or "").lower()
    if "timed out" in low or "timeout" in low or socket_error in (
        QAbstractSocket.SocketError.SocketTimeoutError,
        QAbstractSocket.SocketError.ProxyConnectionTimeoutError,
    ):
        return "Timeout"
    if (
        "remote host closed" in low
        or "connection reset" in low
        or "tls/ssl connection has been closed" in low
        or "connection has been closed" in low
        or "connection closed" in low
        or socket_error in (
            QAbstractSocket.SocketError.RemoteHostClosedError,
            QAbstractSocket.SocketError.ProxyConnectionClosedError,
        )
    ):
        return "Connection Closed"
    if "connection refused" in low or socket_error in (
        QAbstractSocket.SocketError.ConnectionRefusedError,
        QAbstractSocket.SocketError.ProxyConnectionRefusedError,
    ):
        return "Connection Refused"
    if "ssl" in low or "tls" in low or socket_error in (
        QAbstractSocket.SocketError.SslHandshakeFailedError,
        QAbstractSocket.SocketError.SslInternalError,
    ):
        return "TLS/SSL Error"
    return "Network Error"

_LIVE_CATEGORY_ITEMS: tuple[tuple[str, str], ...] = (
    ("", "ALL"),
    ("All Weapons", "All Weapons"),
    ("One Hand Weapons", "One Hand Weapons"),
    ("One Hand Melee", "One Hand Melee"),
    ("Two Hand Melee", "Two Hand Melee"),
    ("Two Hand Swords", "Two Hand Swords"),
    ("One Hand Swords", "One Hand Swords"),
    ("Two Hand Axes", "Two Hand Axes"),
    ("One Hand Axes", "One Hand Axes"),
    ("Two Hand Maces", "Two Hand Maces"),
    ("One Hand Maces", "One Hand Maces"),
    ("Bows", "Bows"),
    ("Crossbows", "Crossbows"),
    ("Quarterstaves", "Quarterstaves"),
    ("Staves", "Staves"),
    ("Wands", "Wands"),
    ("Sceptres", "Sceptres"),
    ("Spears", "Spears"),
    ("Daggers", "Daggers"),
    ("Claws", "Claws"),
    ("Flails", "Flails"),
    ("Talismans", "Talismans"),
    ("Traps", "Traps"),
    ("All Armour", "All Armour"),
    ("Helmets", "Helmets"),
    ("Body Armours", "Body Armours"),
    ("Gloves", "Gloves"),
    ("Boots", "Boots"),
    ("Shields", "Shields"),
    ("Bucklers", "Bucklers"),
    ("Foci", "Foci"),
    ("Quivers", "Quivers"),
    ("All Accessories", "All Accessories"),
    ("Rings", "Rings"),
    ("Amulets", "Amulets"),
    ("Belts", "Belts"),
    ("Jewels", "Jewels"),
    ("Flasks", "Flasks"),
    ("Life Flasks", "Life Flasks"),
    ("Mana Flasks", "Mana Flasks"),
    ("Charms", "Charms"),
    ("Maps", "Maps"),
    ("Waystones", "Waystones"),
    ("Precursor Tablets", "Precursor Tablets"),
    ("Pinnacle Keys", "Pinnacle Keys"),
    ("Sanctum Relics", "Sanctum Relics"),
    ("Skill Gems", "Skill Gems"),
    ("Support Gems", "Support Gems"),
    ("Spirit Gems", "Spirit Gems"),
    ("Uncut Skill Gems", "Uncut Skill Gems"),
    ("Uncut Support Gems", "Uncut Support Gems"),
    ("Uncut Spirit Gems", "Uncut Spirit Gems"),
)

_LIVE_CATEGORY_KEYS: frozenset[str] = frozenset(k for k, _ in _LIVE_CATEGORY_ITEMS if k)

_TRADE_CATEGORY_TO_CLASS: dict[str, str] = {}
for _cls_k, _cat_v in CATEGORIES.items():
    if _cat_v not in _TRADE_CATEGORY_TO_CLASS:
        _TRADE_CATEGORY_TO_CLASS[_cat_v] = _cls_k
    elif (
        _cls_k in _LIVE_CATEGORY_KEYS
        and _TRADE_CATEGORY_TO_CLASS[_cat_v] not in _LIVE_CATEGORY_KEYS
    ):
        _TRADE_CATEGORY_TO_CLASS[_cat_v] = _cls_k
del _cls_k, _cat_v

_RARITY_LABELS: dict[str, str] = {
    "unique": "Unique",
    "rare": "Rare",
    "magic": "Magic",
    "normal": "Normal",
    "nonunique": "Non-Unique",
}


def _tr(key: str, fallback: str, **kwargs: Any) -> str:
    """i18n anahtarı henüz eklenmemişse ham anahtar yerine güvenli yedek metin döndürür."""
    val = t(key, **kwargs)
    if val == key:
        try:
            return fallback.format(**kwargs) if kwargs else fallback
        except Exception:
            return fallback
    return val


@dataclass
class LiveStatFilterSpec:
    stat_id: str
    min_val: float | None = None
    max_val: float | None = None
    display: str = ""
    option_id: int | None = None
    option_text: str = ""
    invert: bool = False


_LIVE_PRICE_CURRENCIES: tuple[tuple[str, str], ...] = (
    ("Exalted", "exalted"),
    ("Chaos", "chaos"),
    ("Divine", "divine"),
    ("Chance", "chance"),
    ("Alch", "alch"),
    ("Regal", "regal"),
    ("Vaal", "vaal"),
)
_ALLOWED_PRICE_CURRENCIES: frozenset[str] = frozenset(code for _lbl, code in _LIVE_PRICE_CURRENCIES)


@dataclass
class LiveSearchFilterSpec:
    query_text: str = ""
    item_class: str = ""
    rarity: str = "any"
    min_price: float = 0.0
    max_price: float = 0.0
    price_currency: str = "exalted"  # exalted | chaos | divine | chance | alch | regal | vaal
    instant_only: bool = False
    hide_above_cap: bool = False
    min_ilvl: int = 0
    max_req_level: int = 0
    min_dps: float = 0.0
    corrupt_state: str = ""  # "" | "true" | "false"
    stats: list[LiveStatFilterSpec] = field(default_factory=list)
    preserved_filters: dict[str, Any] = field(default_factory=dict)


@dataclass
class LiveWatchSession:
    """Tek bir eşzamanlı PoE 2 Live Search WebSocket oturumu ve kart UI referansları."""

    watch_id: str
    league: str
    query_id: str
    live_url: str
    payload: dict[str, Any] | None = None
    label: str = ""
    conditions: list[str] = field(default_factory=list)
    listings: list[TradeListing] = field(default_factory=list)
    sold_ids: set[str] = field(default_factory=set)
    expired_ids: set[str] = field(default_factory=set)
    dismissed_ids: set[str] = field(default_factory=set)
    unread_count: int = 0
    min_exalted: float = 0.0
    cap_exalted: float = 0.0
    hide_above_cap: bool = False
    connected: bool = False
    auth_ok: bool = False
    expanded: bool = True
    status_text: str = ""
    status_color: str = "#8E97AD"
    ws: QWebSocket | None = None

    # İç takip kümeleri ve tanılama (diagnostics)
    listing_ids: set[str] = field(default_factory=set)
    unread_ids: set[str] = field(default_factory=set)
    ws_ids_received: int = 0
    fetch_errors: int = 0
    last_fetch_error: str = ""
    last_ws_event: str = ""
    last_poll_time: str = ""
    poll_total: int | None = None
    poll_error: str = ""
    poll_initialized: bool = False
    poll_baseline_ids: set[str] = field(default_factory=set)
    poll_in_flight: bool = False
    expiry_check_in_flight: bool = False
    last_expiry_check_time: str = ""
    manual_stop: bool = False
    reconnect_attempts: int = 0
    reconnect_max_attempts: int = 0
    reconnect_next_sec: int = 0
    reconnect_timer: QTimer | None = None
    last_ws_error: str = ""
    ws_error_is_retry: bool = False
    needs_registration: bool = False
    registering: bool = False
    last_poll_mono: float = 0.0
    last_expiry_mono: float = 0.0
    ws_connected_mono: float = 0.0

    # Kart UI referansları (bir kez oluşturulur, yerinde güncellenir)
    card_frame: QFrame | None = None
    collapse_btn: QPushButton | None = None
    status_lbl: QLabel | None = None
    label_lbl: QLabel | None = None
    chips_lay: QHBoxLayout | None = None
    unread_btn: QPushButton | None = None
    clear_expired_btn: QPushButton | None = None
    check_btn: QPushButton | None = None
    toggle_btn: QPushButton | None = None
    trade_btn: QPushButton | None = None
    edit_btn: QPushButton | None = None
    remove_btn: QPushButton | None = None
    body_frame: QWidget | None = None
    diag_lbl: QLabel | None = None
    waiting_lbl: QLabel | None = None
    table: QTableWidget | None = None


def build_live_ws_url(league: str, query_id: str) -> str:
    """PoE 2 1.0 resmi WebSocket Anlık Arama adresini üretir."""
    return f"wss://pathofexile2.com/api/trade/live/poe2/{quote(league.strip(), safe='')}/{quote(query_id.strip(), safe='')}"


def _convert_price_to_exalted(amount: float, currency: str, rates: CurrencyRates | None) -> float:
    if amount <= 0:
        return 0.0
    cur = (currency or "exalted").strip().lower()
    if cur in ("exalted", "exalt", "exa"):
        return amount
    if rates is None:
        return amount
    mult = rates.currency_to_exalted.get(cur, 0.0)
    if mult <= 0 and cur in ("divine", "div"):
        mult = rates.exalted_per_divine
    if mult <= 0 and cur == "chaos":
        mult = rates.exalted_per_chaos
    return amount * mult if mult > 0 else amount


def _extract_price_bounds(payload: dict[str, Any] | None, rates: CurrencyRates | None) -> tuple[float, float]:
    if not isinstance(payload, dict):
        return 0.0, 0.0
    q_obj = payload.get("query") or {}
    if not isinstance(q_obj, dict):
        return 0.0, 0.0
    trf = (((q_obj.get("filters") or {}).get("trade_filters") or {}).get("filters")) or {}
    price = trf.get("price")
    if not isinstance(price, dict):
        return 0.0, 0.0
    cur = str(price.get("option") or "exalted")
    min_ex = 0.0
    max_ex = 0.0
    if price.get("min") is not None:
        try:
            amt_min = float(price["min"])
            min_ex = _convert_price_to_exalted(amt_min, cur, rates) if amt_min > 0 else 0.0
        except (TypeError, ValueError):
            pass
    if price.get("max") is not None:
        try:
            amt_max = float(price["max"])
            max_ex = _convert_price_to_exalted(amt_max, cur, rates) if amt_max > 0 else 0.0
        except (TypeError, ValueError):
            pass
    return min_ex, max_ex


def _extract_price_cap(payload: dict[str, Any] | None, rates: CurrencyRates | None) -> float:
    return _extract_price_bounds(payload, rates)[1]


def _fmt_num(val: Any) -> str:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    if f.is_integer():
        return str(int(f))
    return f"{f:g}"


def _shorten_stat_label(stat_id: str, stat_labels: dict[str, str] | None = None) -> str:
    sid = (stat_id or "").strip()
    if stat_labels and sid in stat_labels:
        raw = re.sub(r"^\[[A-Z]+\]\s*", "", stat_labels[sid].strip())
        raw = re.sub(r"\s+", " ", raw).replace("#", "").strip()
        raw = re.sub(r"^[+%]\s*", "", raw)
        raw = re.sub(r"^(?:to|of)\s+", "", raw, flags=re.IGNORECASE)
        raw = raw.strip(" :,-")
        if len(raw) > 20:
            raw = raw[:18].rstrip() + "…"
        return raw
    parts = sid.split(".")
    tail = parts[-1] if parts else sid
    if tail.startswith("stat_"):
        return f"stat {tail[5:11]}"
    return tail[:18]


def format_payload_conditions(
    payload: dict[str, Any] | None,
    *,
    stat_labels: dict[str, str] | None = None,
    max_stat_chips: int = 3,
) -> list[str]:
    """Trade2 sorgu payload'ını kısa, okunabilir koşul etiketlerine (chip) çevirir."""
    if not isinstance(payload, dict):
        return []
    q_obj = payload.get("query") or {}
    if not isinstance(q_obj, dict):
        return []

    chips: list[str] = []
    q_filters = q_obj.get("filters") or {}

    # Rarity & category
    tf = ((q_filters.get("type_filters") or {}).get("filters")) or {}
    if isinstance(tf.get("rarity"), dict):
        rar = str(tf["rarity"].get("option") or "").strip().lower()
        if rar and rar != "any":
            chips.append(_RARITY_LABELS.get(rar, rar.capitalize()))
    if isinstance(tf.get("category"), dict):
        cat_opt = str(tf["category"].get("option") or "").strip()
        if cat_opt:
            chips.append(_TRADE_CATEGORY_TO_CLASS.get(cat_opt, cat_opt.split(".")[-1].capitalize()))

    # Price cap / range
    trf = ((q_filters.get("trade_filters") or {}).get("filters")) or {}
    if isinstance(trf.get("price"), dict):
        p = trf["price"]
        cur = str(p.get("option") or "exalted").strip().lower()
        p_min, p_max = p.get("min"), p.get("max")
        if p_min is not None and p_max is not None:
            chips.append(f"{_fmt_num(p_min)}–{_fmt_num(p_max)} {cur}")
        elif p_max is not None:
            chips.append(f"≤ {_fmt_num(p_max)} {cur}")
        elif p_min is not None:
            chips.append(f"≥ {_fmt_num(p_min)} {cur}")

    # iLvl / Req Lvl / DPS
    mf = ((q_filters.get("misc_filters") or {}).get("filters")) or {}
    ilvl = tf.get("ilvl") if isinstance(tf.get("ilvl"), dict) else (mf.get("ilvl") if isinstance(mf.get("ilvl"), dict) else None)
    if isinstance(ilvl, dict):
        if ilvl.get("min") is not None:
            chips.append(f"iLvl ≥ {_fmt_num(ilvl['min'])}")
        elif ilvl.get("max") is not None:
            chips.append(f"iLvl ≤ {_fmt_num(ilvl['max'])}")

    rf = ((q_filters.get("req_filters") or {}).get("filters")) or {}
    if isinstance(rf.get("lvl"), dict):
        lvl = rf["lvl"]
        if lvl.get("max") is not None:
            chips.append(f"Lvl ≤ {_fmt_num(lvl['max'])}")
        elif lvl.get("min") is not None:
            chips.append(f"Lvl ≥ {_fmt_num(lvl['min'])}")

    ef = ((q_filters.get("equipment_filters") or {}).get("filters")) or {}
    if isinstance(ef.get("dps"), dict):
        dps = ef["dps"]
        if dps.get("min") is not None:
            chips.append(f"DPS ≥ {_fmt_num(dps['min'])}")

    # Instant buyout status
    status_opt = str(((q_obj.get("status") or {}).get("option")) or "").strip().lower()
    if status_opt == "securable":
        chips.append(_tr("live.flt.instant_chip", "Instant"))

    # Stats summary
    stat_entries: list[str] = []
    for grp in q_obj.get("stats") or []:
        if not isinstance(grp, dict):
            continue
        grp_type = str(grp.get("type") or "and").strip().lower()
        grp_filters = grp.get("filters") or []
        if grp_type == "weight" and any("stat_3981240776" in str(f.get("id") or "") for f in grp_filters if isinstance(f, dict)):
            gv = grp.get("value") if isinstance(grp.get("value"), dict) else {}
            v_min, v_max = gv.get("min"), gv.get("max")
            if v_min is not None and v_max is not None:
                stat_entries.append(f"Spirit (All) {_fmt_num(v_min)}–{_fmt_num(v_max)}")
            elif v_min is not None:
                stat_entries.append(f"Spirit (All) ≥ {_fmt_num(v_min)}")
            elif v_max is not None:
                stat_entries.append(f"Spirit (All) ≤ {_fmt_num(v_max)}")
            else:
                stat_entries.append("Spirit (All)")
            continue
        for flt in grp_filters:
            if not isinstance(flt, dict) or not flt.get("id"):
                continue
            sid = str(flt["id"])
            val = flt.get("value") if isinstance(flt.get("value"), dict) else {}
            if sid.endswith(".stat_2954116742"):
                if "option" in val:
                    from ..notable_passives import get_notable_by_id

                    try:
                        nb = get_notable_by_id(int(val["option"]))
                    except (ValueError, TypeError):
                        nb = None
                    stat_entries.append(f"Allocates: {nb.name if nb else val['option']}")
                else:
                    stat_entries.append(t("dash.upg.anoint_any_chip"))
                continue
            s_lbl = _shorten_stat_label(sid, stat_labels)
            v_min, v_max = val.get("min"), val.get("max")
            if v_min is not None and v_max is not None:
                stat_entries.append(f"{s_lbl} {_fmt_num(v_min)}–{_fmt_num(v_max)}")
            elif v_min is not None:
                stat_entries.append(f"{s_lbl} ≥ {_fmt_num(v_min)}")
            elif v_max is not None:
                stat_entries.append(f"{s_lbl} ≤ {_fmt_num(v_max)}")
            else:
                stat_entries.append(s_lbl)

    if stat_entries:
        chips.extend(stat_entries[:max_stat_chips])
        extra = len(stat_entries) - max_stat_chips
        if extra > 0:
            chips.append(f"+{extra} stat")

    return chips


def _derive_watch_label(payload: dict[str, Any] | None, *, fallback: str = "") -> str:
    if isinstance(payload, dict):
        q_obj = payload.get("query") or {}
        if isinstance(q_obj, dict):
            name = str(q_obj.get("name") or "").strip()
            q_type = str(q_obj.get("type") or "").strip()
            term = str(q_obj.get("term") or "").strip()
            if name:
                return name
            if q_type:
                return q_type
            if term:
                return term
            tf = (((q_obj.get("filters") or {}).get("type_filters") or {}).get("filters")) or {}
            if isinstance(tf.get("category"), dict):
                cat_opt = str(tf["category"].get("option") or "").strip()
                cls_name = _TRADE_CATEGORY_TO_CLASS.get(cat_opt)
                if cls_name:
                    return cls_name
    return fallback.strip() or "Live Watch"


def build_live_search_payload(
    spec: LiveSearchFilterSpec,
    matcher: Any | None = None,
) -> dict[str, Any]:
    """Canlı arama filtrelerinden resmi PoE 2 Trade2 JSON sorgusunu üretir."""
    status_opt = "securable" if spec.instant_only else "available"
    q_obj: dict[str, Any] = {
        "status": {"option": status_opt},
        "stats": [{"type": "and", "filters": []}],
    }
    preserved = spec.preserved_filters if isinstance(spec.preserved_filters, dict) else {}
    filters: dict[str, Any] = {}
    type_filters: dict[str, Any] = copy.deepcopy(preserved.get("type_filters") or {})
    req_filters: dict[str, Any] = copy.deepcopy(preserved.get("req_filters") or {})
    misc_filters: dict[str, Any] = copy.deepcopy(preserved.get("misc_filters") or {})
    equip_filters: dict[str, Any] = copy.deepcopy(preserved.get("equipment_filters") or {})
    map_filters: dict[str, Any] = copy.deepcopy(preserved.get("map_filters") or {})
    trade_filters: dict[str, Any] = {}

    raw_name = strip_suggestion_suffix(spec.query_text or "")
    if raw_name:
        if matcher is not None and hasattr(matcher, "build_market_trade_query"):
            base_q = matcher.build_market_trade_query(raw_name, None, instant_only=spec.instant_only)
            inner = base_q.get("query") or {}
            for k in ("name", "type", "term"):
                if inner.get(k):
                    q_obj[k] = inner[k]
            tf_inner = ((inner.get("filters") or {}).get("type_filters") or {}).get("filters") or {}
            if "rarity" in tf_inner:
                type_filters["rarity"] = dict(tf_inner["rarity"])
        else:
            q_obj["term"] = raw_name

    # Kullanıcı açıkça bir kategori seçtiyse uygula
    cls = (spec.item_class or "").strip()
    if cls and cls != "ALL":
        cat_opt = CATEGORIES.get(cls)
        if cat_opt:
            type_filters["category"] = {"option": cat_opt}

    # Nadirlik override'ı (Unique olarak çözümlenmiş 'name' sorgusunu nonunique/rare ile ezme)
    rarity = (spec.rarity or "any").strip().lower()
    if rarity and rarity != "any":
        if not (q_obj.get("name") and rarity != "unique"):
            type_filters["rarity"] = {"option": rarity}

    # Fiyat aralığı filtresi (Min / Maks — exalted / chaos / divine / chance / alch / regal / vaal)
    price_obj: dict[str, Any] = copy.deepcopy(preserved.get("trade_filters_price") or {})
    has_min = bool(spec.min_price and spec.min_price > 0)
    has_max = bool(spec.max_price and spec.max_price > 0)
    if has_min or has_max:
        cur = (spec.price_currency or "exalted").strip().lower()
        if cur not in _ALLOWED_PRICE_CURRENCIES:
            cur = "exalted"
        if has_min:
            price_obj["min"] = float(spec.min_price)
        if has_max:
            price_obj["max"] = float(spec.max_price)
        price_obj["option"] = cur
    if price_obj:
        trade_filters["price"] = price_obj

    if spec.min_ilvl and spec.min_ilvl > 0:
        type_filters["ilvl"] = {"min": int(spec.min_ilvl)}
    if spec.max_req_level and spec.max_req_level > 0:
        req_filters["lvl"] = {"max": int(spec.max_req_level)}
    if spec.min_dps and spec.min_dps > 0:
        equip_filters["dps"] = {"min": float(spec.min_dps)}
    corr_opt = (spec.corrupt_state or "").strip().lower()
    if corr_opt in ("true", "false"):
        misc_filters["corrupted"] = {"option": corr_opt}
    elif corr_opt == "any":
        misc_filters.pop("corrupted", None)

    if type_filters:
        filters["type_filters"] = {"filters": type_filters}
    if req_filters:
        filters["req_filters"] = {"filters": req_filters}
    if misc_filters:
        filters["misc_filters"] = {"filters": misc_filters}
    if equip_filters:
        filters["equipment_filters"] = {"filters": equip_filters}
    if map_filters:
        filters["map_filters"] = {"filters": map_filters}
    if trade_filters:
        filters["trade_filters"] = {"filters": trade_filters}
    if filters:
        q_obj["filters"] = filters

    stat_filters: list[dict[str, Any]] = []
    weight_groups: list[dict[str, Any]] = []
    for st in spec.stats:
        sid = (st.stat_id or "").strip()
        if not sid:
            continue
        if sid == WEIGHTED_SPIRIT_STAT_ID:
            w_val: dict[str, float] = {}
            lo, hi = st.min_val, st.max_val
            if st.invert:
                lo, hi = (-hi if hi is not None else None), (-lo if lo is not None else None)
            if lo is not None:
                w_val["min"] = float(lo)
            if hi is not None:
                w_val["max"] = float(hi)
            w_grp: dict[str, Any] = {
                "type": "weight",
                "filters": [
                    {"id": f"{orig}.stat_3981240776", "value": {"weight": 1}}
                    for orig in ("explicit", "implicit", "fractured", "desecrated", "enchant")
                ],
            }
            if w_val:
                w_grp["value"] = w_val
            weight_groups.append(w_grp)
            continue
        if st.option_id is not None:
            stat_filters.append({"id": sid, "value": {"option": int(st.option_id)}})
            continue
        if sid.endswith(".stat_2954116742"):
            stat_filters.append({"id": sid})
            continue
        val_obj: dict[str, float] = {}
        lo, hi = st.min_val, st.max_val
        if st.invert:
            lo, hi = (-hi if hi is not None else None), (-lo if lo is not None else None)
        if lo is not None:
            val_obj["min"] = float(lo)
        if hi is not None:
            val_obj["max"] = float(hi)
        entry: dict[str, Any] = {"id": sid}
        if val_obj:
            entry["value"] = val_obj
        stat_filters.append(entry)

    grp_type = str(preserved.get("stats_group_type") or "and").strip().lower()
    grp_val = preserved.get("stats_group_value")
    stats_out: list[dict[str, Any]] = []
    if stat_filters and grp_type and grp_type != "and":
        stat_group: dict[str, Any] = {"type": grp_type, "filters": stat_filters}
        if isinstance(grp_val, dict) and grp_val:
            stat_group["value"] = copy.deepcopy(grp_val)
        stats_out.append(stat_group)
    elif stat_filters or not weight_groups:
        stats_out.append({"type": "and", "filters": stat_filters})
    stats_out.extend(weight_groups)
    q_obj["stats"] = stats_out
    return {"query": q_obj, "sort": {"price": "asc"}}


def _parse_optional_float(text: str) -> float | None:
    s = (text or "").strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _clear_layout_widgets(lay: QHBoxLayout | QVBoxLayout) -> None:
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()


def _format_listing_price(lst: TradeListing) -> str:
    price_txt = (
        f"{lst.original_amount:g} {lst.original_currency}"
        if lst.original_amount
        else format_exalted(lst.exalted_value)
    )
    if lst.exalted_value > 0 and (lst.original_currency or "").lower() != "exalted":
        price_txt = f"{price_txt} ({format_exalted(lst.exalted_value)})"
    return price_txt


class _LiveStatFilterRow(SharedStatFilterRow):
    """SharedStatFilterRow üzerine kurulu geriye dönük uyumlu Live Search stat satırı."""

    def __init__(
        self,
        entries: list[dict[str, Any]],
        *,
        stat_id: str = "",
        min_val: float | None = None,
        max_val: float | None = None,
        option_id: int | None = None,
        option_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            entries,
            stat_id=stat_id,
            min_val=min_val,
            max_val=max_val,
            option_id=option_id,
            option_text=option_text,
            parent=parent,
        )

    def to_spec(self) -> LiveStatFilterSpec | None:
        uni = self.to_unified_spec()
        if uni is None or not uni.stat_id:
            return None
        return LiveStatFilterSpec(
            stat_id=uni.stat_id,
            min_val=uni.min_val,
            max_val=uni.max_val,
            display=uni.display,
            option_id=uni.option_id,
            option_text=uni.option_text,
            invert=uni.invert,
        )


class LiveSearchWindow(QDialog):
    """Non-modal, çoklu eşzamanlı WebSocket takipli ve Filtre Stüdyosu destekli Anlık Market penceresi."""

    new_ids_received = Signal(str, str, list)  # league, query_id, item_ids
    search_requested = Signal(object)  # Trade2 query payload dict
    hideout_requested = Signal(object)  # TradeListing
    open_url_requested = Signal(str)
    open_settings_requested = Signal()
    watch_summary_changed = Signal(int, int, object)  # active_watch_count, total_unread_count, latest_unsold_listing
    poll_watch_requested = Signal(str, str, object, bool)  # league, query_id, payload, force_show
    verify_listings_requested = Signal(str, str, list, bool)  # league, query_id, listing_ids, manual
    drop_alert_triggered = Signal(object, int)  # latest_listing, total_unread
    ws_error_occurred = Signal(str, int)  # error_message, http_status
    watches_changed = Signal()
    watch_start_requested = Signal(str, str, object, str)  # watch_id, league, payload, label

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LiveSearchWindow")
        self.setStyleSheet(DARK_QSS)
        self.setModal(False)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setMinimumSize(780, 480)
        self.resize(960, 620)

        # Geriye dönük uyumluluk alanları (birincil aktif takibi yansıtır)
        self._league: str = ""
        self._query_id: str = ""
        self._live_url: str = ""
        self._query_payload: dict[str, Any] | None = None
        self._poesessid: str = ""
        self._connected: bool = False
        self._auth_ok: bool = False
        self._sound_enabled: bool = True
        self._poll_enabled: bool = True
        self._matcher: Any = None
        self._stat_label_map: dict[str, str] = {}
        self._rates: CurrencyRates | None = None
        self._stat_rows: list[_LiveStatFilterRow] = []
        self._preserved_filters: dict[str, Any] = {}
        self._min_exalted: float = 0.0
        self._cap_exalted: float = 0.0
        self._hide_above_cap: bool = False

        # Çoklu takip durumu
        self._watches: dict[str, LiveWatchSession] = {}
        self._primary_watch_id: str = ""
        self._editing_watch_id: str = ""
        self._has_external_watch_starter: bool = False
        self._suppress_watch_persist: bool = False
        self._latest_snipe_listing: TradeListing | None = None
        self._latest_snipe_url: str = ""
        self._last_explicit_status: tuple[str, str] = ("", "#8E97AD")

        # Kalıcı uyarı / yanıp sönme durumu
        self._alert_pulse_on: bool = False
        self._alert_taskbar_active: bool = False
        self._suppress_activate_ack_until: float = 0.0
        self._alert_pulse_timer = QTimer(self)
        self._alert_pulse_timer.setInterval(420)
        self._alert_pulse_timer.timeout.connect(self._on_alert_pulse_tick)

        # Eski tekli socket & boş tablo yedek referansları (hiç silinmez)
        self._ws = QWebSocket(parent=self)
        self._empty_feed_table = self._create_feed_table()
        self._empty_feed_table.hide()
        self.feed_table: QTableWidget = self._empty_feed_table

        # Hız limiti farkındalıklı yedek yoklama durumu
        self._rate_limit_provider: Any = None
        self._search_cooldown_until: float = 0.0
        self._fetch_cooldown_until: float = 0.0
        self._last_auto_poll_mono: float = 0.0
        self._last_auto_expiry_mono: float = 0.0

        # GGG WebSocket sessiz düşme durumuna karşı güvenli yedek kontrol zamanlayıcısı
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(_POLL_INTERVAL_MS)
        self._poll_timer.timeout.connect(self._on_poll_timer_tick)

        # Yedek yoklama kapsamındaki olmayan takipler için periyodik süre kontrolü
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setInterval(_EXPIRY_CHECK_INTERVAL_MS)
        self._expiry_timer.timeout.connect(self._on_expiry_timer_tick)

        self._build_ui()
        self.retranslate_ui()
        self._apply_toggle_button_styles()
        self._update_empty_state()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Header card
        hdr = QFrame()
        hdr.setObjectName("SurfaceCard")
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(10, 7, 10, 7)
        hdr_lay.setSpacing(6)

        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet("color:#F0CF7F;font-size:13px;font-weight:700;background:transparent;")
        hdr_lay.addWidget(self.title_lbl)

        self.status_pill = QLabel()
        self.status_pill.setObjectName("BadgePill")
        hdr_lay.addWidget(self.status_pill)

        hdr_lay.addStretch(1)

        self.filter_toggle_btn = QPushButton()
        self.filter_toggle_btn.setCheckable(True)
        self.filter_toggle_btn.setChecked(True)
        self.filter_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.filter_toggle_btn.toggled.connect(self._on_filter_toggle)
        hdr_lay.addWidget(self.filter_toggle_btn)

        self.pin_btn = QPushButton()
        self.pin_btn.setCheckable(True)
        self.pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_btn.toggled.connect(self._on_pin_toggled)
        hdr_lay.addWidget(self.pin_btn)

        self.sound_btn = QPushButton()
        self.sound_btn.setCheckable(True)
        self.sound_btn.setChecked(True)
        self.sound_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sound_btn.toggled.connect(self._on_sound_toggled)
        hdr_lay.addWidget(self.sound_btn)

        self.poll_btn = QPushButton()
        self.poll_btn.setCheckable(True)
        self.poll_btn.setChecked(True)
        self.poll_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.poll_btn.toggled.connect(self._on_poll_toggled)
        hdr_lay.addWidget(self.poll_btn)

        self.clear_btn = QPushButton()
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setStyleSheet("QPushButton { padding: 3px 9px; font-size: 11px; }")
        self.clear_btn.clicked.connect(self.clear_feed)
        hdr_lay.addWidget(self.clear_btn)

        self.browser_btn = QPushButton()
        self.browser_btn.setObjectName("GoldOutlineBtn")
        self.browser_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browser_btn.setStyleSheet(
            "QPushButton#GoldOutlineBtn { padding: 3px 9px; font-size: 11px; }"
        )
        self.browser_btn.clicked.connect(self._on_open_browser)
        hdr_lay.addWidget(self.browser_btn)

        self.toggle_btn = QPushButton()
        self.toggle_btn.setObjectName("GoldButton")
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_btn.setStyleSheet("QPushButton#GoldButton { padding: 3px 11px; font-size: 11px; font-weight: 700; }")
        self.toggle_btn.clicked.connect(self._on_toggle_clicked)
        hdr_lay.addWidget(self.toggle_btn)

        root.addWidget(hdr)

        # Collapsible Filter Studio card
        self.filter_card = QFrame()
        self.filter_card.setObjectName("SurfaceCard")
        fc_lay = QVBoxLayout(self.filter_card)
        fc_lay.setContentsMargins(10, 8, 10, 8)
        fc_lay.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.flt_name_edit = SharedItemNameEdit()
        self.flt_name_edit.setFixedHeight(26)
        self.flt_name_edit.setMinimumWidth(220)
        self.flt_name_edit.item_picked.connect(self._on_item_suggestion_picked)
        self.flt_name_edit.textChanged.connect(lambda _t: self._refresh_studio_helpers())
        self.flt_name_edit.returnPressed.connect(self._on_apply_filters_clicked)
        row1.addWidget(self.flt_name_edit, 3)

        self.flt_cat_combo = QComboBox()
        self.flt_cat_combo.setFixedHeight(26)
        self.flt_cat_combo.setMinimumWidth(148)
        for cls_key, _label in _LIVE_CATEGORY_ITEMS:
            self.flt_cat_combo.addItem(cls_key or t("live.flt.cat_all"), cls_key)
        self.flt_cat_combo.currentIndexChanged.connect(self._on_filter_class_changed)
        row1.addWidget(self.flt_cat_combo)

        self.flt_rarity_combo = QComboBox()
        self.flt_rarity_combo.setFixedHeight(26)
        self.flt_rarity_combo.setMinimumWidth(104)
        for val, key in (
            ("any", "live.flt.rarity_all"),
            ("unique", "live.flt.rarity_unique"),
            ("rare", "live.flt.rarity_rare"),
            ("magic", "live.flt.rarity_magic"),
            ("normal", "live.flt.rarity_normal"),
            ("nonunique", "live.flt.rarity_nonunique"),
        ):
            self.flt_rarity_combo.addItem(t(key), val)
        self.flt_rarity_combo.currentIndexChanged.connect(lambda _i: self._refresh_studio_helpers())
        row1.addWidget(self.flt_rarity_combo)
        fc_lay.addLayout(row1)

        # Row 2: Buyout Price (Min – Max + Currency) & Item/Req/DPS bounds
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.flt_max_price_lbl = QLabel()
        self.flt_max_price_lbl.setStyleSheet("color:#F0CF7F;font-size:11px;font-weight:700;background:transparent;")
        row2.addWidget(self.flt_max_price_lbl)

        self.flt_min_price_spin = DarkDoubleSpinBox()
        self.flt_min_price_spin.setRange(0.0, 99999.0)
        self.flt_min_price_spin.setDecimals(1)
        self.flt_min_price_spin.setSingleStep(5.0)
        self.flt_min_price_spin.setFixedSize(96, 26)
        self.flt_min_price_spin.valueChanged.connect(lambda _v: (self._sync_cap_exalted(), self._refresh_query_preview()))
        row2.addWidget(self.flt_min_price_spin)

        price_sep = QLabel("–")
        price_sep.setStyleSheet("color:#7D879E;font-size:12px;font-weight:700;background:transparent;")
        row2.addWidget(price_sep)

        self.flt_max_price_spin = DarkDoubleSpinBox()
        self.flt_max_price_spin.setRange(0.0, 99999.0)
        self.flt_max_price_spin.setDecimals(1)
        self.flt_max_price_spin.setSingleStep(5.0)
        self.flt_max_price_spin.setFixedSize(96, 26)
        self.flt_max_price_spin.valueChanged.connect(lambda _v: (self._sync_cap_exalted(), self._refresh_query_preview()))
        row2.addWidget(self.flt_max_price_spin)

        self.flt_currency_combo = QComboBox()
        self.flt_currency_combo.setFixedHeight(26)
        self.flt_currency_combo.setMinimumWidth(86)
        for cur_label, cur_code in _LIVE_PRICE_CURRENCIES:
            self.flt_currency_combo.addItem(cur_label, cur_code)
        self.flt_currency_combo.currentIndexChanged.connect(lambda _i: (self._sync_cap_exalted(), self._refresh_query_preview()))
        row2.addWidget(self.flt_currency_combo)

        row2.addSpacing(6)
        self.flt_ilvl_lbl = QLabel()
        self.flt_ilvl_lbl.setStyleSheet("color:#9DA7BE;font-size:10px;background:transparent;")
        row2.addWidget(self.flt_ilvl_lbl)
        self.flt_ilvl_spin = DarkSpinBox()
        self.flt_ilvl_spin.setRange(0, 100)
        self.flt_ilvl_spin.setFixedSize(80, 26)
        self.flt_ilvl_spin.valueChanged.connect(lambda _v: self._refresh_query_preview())
        row2.addWidget(self.flt_ilvl_spin)

        self.flt_req_lvl_lbl = QLabel()
        self.flt_req_lvl_lbl.setStyleSheet("color:#9DA7BE;font-size:10px;background:transparent;")
        row2.addWidget(self.flt_req_lvl_lbl)
        self.flt_req_lvl_spin = DarkSpinBox()
        self.flt_req_lvl_spin.setRange(0, 100)
        self.flt_req_lvl_spin.setFixedSize(80, 26)
        self.flt_req_lvl_spin.valueChanged.connect(lambda _v: self._refresh_query_preview())
        row2.addWidget(self.flt_req_lvl_spin)

        self.flt_dps_lbl = QLabel()
        self.flt_dps_lbl.setStyleSheet("color:#9DA7BE;font-size:10px;background:transparent;")
        row2.addWidget(self.flt_dps_lbl)
        self.flt_dps_spin = DarkDoubleSpinBox()
        self.flt_dps_spin.setRange(0.0, 9999.0)
        self.flt_dps_spin.setDecimals(0)
        self.flt_dps_spin.setSingleStep(25.0)
        self.flt_dps_spin.setFixedSize(86, 26)
        self.flt_dps_spin.valueChanged.connect(lambda _v: self._refresh_query_preview())
        row2.addWidget(self.flt_dps_spin)
        row2.addStretch(1)
        fc_lay.addLayout(row2)

        # Row 3: Corrupt / Instant / Hide Outside Range toggles (clean breathing room at 900px)
        row2b = QHBoxLayout()
        row2b.setSpacing(10)
        self.corrupt_toggle = SharedCorruptToggle()
        self.corrupt_toggle.state_changed.connect(lambda _s: self._refresh_query_preview())
        row2b.addWidget(self.corrupt_toggle)

        self.flt_instant_chk = QCheckBox()
        self.flt_instant_chk.toggled.connect(lambda _c: self._refresh_query_preview())
        row2b.addWidget(self.flt_instant_chk)

        self.flt_hide_over_chk = QCheckBox()
        self.flt_hide_over_chk.toggled.connect(lambda _c: self._sync_cap_exalted())
        row2b.addWidget(self.flt_hide_over_chk)

        row2b.addStretch(1)
        fc_lay.addLayout(row2b)

        # Smart 1-click chips bar (Unique / Magic / Rare / Vaal Hunt)
        self.smart_chips_bar = SharedStatChipsBar()
        self.smart_chips_bar.chip_clicked.connect(self._on_smart_chip_clicked)
        fc_lay.addWidget(self.smart_chips_bar)

        # Stat rows stack
        self.stat_rows_lay = QVBoxLayout()
        self.stat_rows_lay.setContentsMargins(0, 0, 0, 0)
        self.stat_rows_lay.setSpacing(3)
        fc_lay.addLayout(self.stat_rows_lay)

        # Live Query Preview + Action Row
        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.query_preview_pill = SharedQueryPreviewPill()
        row3.addWidget(self.query_preview_pill, 1)

        self.flt_add_stat_btn = QPushButton()
        self.flt_add_stat_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.flt_add_stat_btn.setFixedHeight(28)
        self.flt_add_stat_btn.setStyleSheet("QPushButton { padding: 0 10px; }")
        self.flt_add_stat_btn.clicked.connect(lambda: self._add_stat_row())
        row3.addWidget(self.flt_add_stat_btn)

        self.flt_clear_btn = QPushButton()
        self.flt_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.flt_clear_btn.setFixedHeight(28)
        self.flt_clear_btn.setStyleSheet("QPushButton { padding: 0 10px; }")
        self.flt_clear_btn.clicked.connect(self.clear_filters)
        row3.addWidget(self.flt_clear_btn)

        self.flt_apply_btn = QPushButton()
        self.flt_apply_btn.setObjectName("GoldButton")
        self.flt_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.flt_apply_btn.setFixedHeight(28)
        self.flt_apply_btn.setStyleSheet(
            "QPushButton#GoldButton { padding: 0 14px; font-weight: 700; "
            "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #D4AF5A, stop:1 #9E7A2C); "
            "color: #14110A; border: 1px solid #F0CF7F; border-radius: 5px; }"
            "QPushButton#GoldButton:hover { border-color: #FFF0B8; }"
        )
        self.flt_apply_btn.clicked.connect(self._on_apply_filters_clicked)
        row3.addWidget(self.flt_apply_btn)
        fc_lay.addLayout(row3)

        root.addWidget(self.filter_card)

        # Info / error banner (+ 1-click typo correction button)
        self._pending_typo_suggestion: ItemSuggestion | None = None
        self.banner_frame = QFrame()
        self.banner_frame.setObjectName("WarningBanner")
        b_lay = QHBoxLayout(self.banner_frame)
        b_lay.setContentsMargins(10, 6, 10, 6)
        b_lay.setSpacing(8)
        self.banner_lbl = QLabel("")
        self.banner_lbl.setWordWrap(True)
        self.banner_lbl.setStyleSheet("color:#F3CA63;font-size:11px;background:transparent;")
        b_lay.addWidget(self.banner_lbl, 1)

        self.typo_fix_btn = QPushButton()
        self.typo_fix_btn.setObjectName("GoldButton")
        self.typo_fix_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.typo_fix_btn.setFixedHeight(24)
        self.typo_fix_btn.setStyleSheet(
            "QPushButton#GoldButton { padding: 0 10px; font-size: 11px; font-weight: 700; "
            "background: #C99A32; color: #14110A; border: 1px solid #FFE29A; border-radius: 4px; }"
            "QPushButton#GoldButton:hover { background: #E3B64B; }"
        )
        self.typo_fix_btn.clicked.connect(self._on_apply_typo_fix)
        self.typo_fix_btn.hide()
        b_lay.addWidget(self.typo_fix_btn)

        self.settings_btn = QPushButton()
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self.open_settings_requested.emit)
        self.settings_btn.hide()
        b_lay.addWidget(self.settings_btn)
        self.banner_frame.hide()
        root.addWidget(self.banner_frame)

        # Quick-Snipe Bar (newest unsold live drop for 1-click Hideout)
        self.quick_snipe_bar = QFrame()
        self.quick_snipe_bar.setObjectName("QuickSnipeBar")
        self.quick_snipe_bar.setStyleSheet(
            "QFrame#QuickSnipeBar { background: #13281E; border: 1.5px solid #48B982; border-radius: 7px; }"
        )
        qs_lay = QHBoxLayout(self.quick_snipe_bar)
        qs_lay.setContentsMargins(10, 6, 10, 6)
        qs_lay.setSpacing(8)

        self.quick_snipe_lbl = QLabel("")
        self.quick_snipe_lbl.setStyleSheet(
            "color: #E7FFF2; font-size: 12px; font-weight: 700; background: transparent;"
        )
        self.quick_snipe_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        qs_lay.addWidget(self.quick_snipe_lbl, 1)

        self.quick_snipe_ho_btn = QPushButton("Hideout")
        self.quick_snipe_ho_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_snipe_ho_btn.setFixedHeight(28)
        self.quick_snipe_ho_btn.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F3CA63, stop:1 #C99A32); "
            "color: #14110A; border: 1.5px solid #FFE7A3; border-radius: 5px; "
            "font-size: 12px; font-weight: 800; padding: 0 16px; }"
            "QPushButton:hover { border-color: #FFFFFF; background: #F7D77A; }"
        )
        self.quick_snipe_ho_btn.clicked.connect(self._on_quick_snipe_hideout)
        qs_lay.addWidget(self.quick_snipe_ho_btn)

        self.quick_snipe_tr_btn = QPushButton("Trade ↗")
        self.quick_snipe_tr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_snipe_tr_btn.setFixedHeight(28)
        self.quick_snipe_tr_btn.setStyleSheet(
            "QPushButton { background: #1E2433; border: 1px solid #4A556E; border-radius: 5px; "
            "color: #E5EAF4; font-size: 11px; font-weight: 600; padding: 0 10px; }"
            "QPushButton:hover { border-color: #F3CA63; color: #F3CA63; }"
        )
        self.quick_snipe_tr_btn.clicked.connect(self._on_quick_snipe_trade)
        qs_lay.addWidget(self.quick_snipe_tr_btn)

        self.quick_snipe_bar.hide()
        root.addWidget(self.quick_snipe_bar)

        # Scrollable Watch Cards stack
        self.watch_scroll = QScrollArea()
        self.watch_scroll.setWidgetResizable(True)
        self.watch_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.watch_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { width: 8px; background: #0E1118; border-radius: 4px; }"
            "QScrollBar::handle:vertical { background: #343E54; border-radius: 4px; min-height: 24px; }"
            "QScrollBar::handle:vertical:hover { background: #526180; }"
        )

        self.watch_container = QWidget()
        self.watch_container.setStyleSheet("background: transparent;")
        self.watch_list_lay = QVBoxLayout(self.watch_container)
        self.watch_list_lay.setContentsMargins(0, 0, 2, 0)
        self.watch_list_lay.setSpacing(8)

        self.empty_state_card = QFrame()
        self.empty_state_card.setObjectName("SurfaceCard")
        es_lay = QVBoxLayout(self.empty_state_card)
        es_lay.setContentsMargins(20, 28, 20, 28)
        self.empty_state_lbl = QLabel()
        self.empty_state_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_state_lbl.setWordWrap(True)
        self.empty_state_lbl.setStyleSheet("color:#8E97AD;font-size:12px;background:transparent;")
        es_lay.addWidget(self.empty_state_lbl)
        self.watch_list_lay.addWidget(self.empty_state_card)
        self.watch_list_lay.addStretch(1)

        self.watch_scroll.setWidget(self.watch_container)
        root.addWidget(self.watch_scroll, 1)

        # Footer feedback bar
        ftr = QHBoxLayout()
        ftr.setSpacing(8)
        self.count_lbl = QLabel()
        self.count_lbl.setStyleSheet("color:#9DA7BE;font-size:11px;background:transparent;")
        ftr.addWidget(self.count_lbl)

        self.check_expiry_btn = QPushButton()
        self.check_expiry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_expiry_btn.setFixedHeight(22)
        self.check_expiry_btn.setStyleSheet(
            "QPushButton { background: #14222B; border: 1px solid #2E5A6C; border-radius: 4px; "
            "color: #88E3FF; font-size: 10px; font-weight: 600; padding: 0 8px; }"
            "QPushButton:hover { border-color: #6CE5FF; color: #FFFFFF; background: #1B303D; }"
            "QPushButton:disabled { color: #5C657A; border-color: #2A3242; background: #131720; }"
        )
        self.check_expiry_btn.clicked.connect(lambda: self.check_all_listings_expiry(manual=True))
        ftr.addWidget(self.check_expiry_btn)

        self.clear_expired_btn = QPushButton()
        self.clear_expired_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_expired_btn.setFixedHeight(22)
        self.clear_expired_btn.setStyleSheet(
            "QPushButton { background: #261A1E; border: 1px solid #6E3A42; border-radius: 4px; "
            "color: #F4A3A3; font-size: 10px; font-weight: 600; padding: 0 8px; }"
            "QPushButton:hover { border-color: #F46060; color: #FFE0E0; background: #362027; }"
        )
        self.clear_expired_btn.clicked.connect(lambda: self.remove_expired_listings())
        self.clear_expired_btn.hide()
        ftr.addWidget(self.clear_expired_btn)

        ftr.addStretch(1)
        self.action_lbl = QLabel("")
        self.action_lbl.setStyleSheet("color:#CFD6E6;font-size:11px;font-weight:600;background:transparent;")
        ftr.addWidget(self.action_lbl)
        root.addLayout(ftr)

    # --- Public API ---

    @property
    def active_query_id(self) -> str:
        sess = self._primary_watch()
        return sess.query_id if sess is not None else self._query_id

    @property
    def active_league(self) -> str:
        sess = self._primary_watch()
        return sess.league if sess is not None else self._league

    @property
    def active_query_payload(self) -> dict[str, Any] | None:
        sess = self._primary_watch()
        return sess.payload if sess is not None else self._query_payload

    def active_watch_count(self) -> int:
        return sum(1 for w in self._watches.values() if self._is_watch_active(w))

    def watch_count(self) -> int:
        return len(self._watches)

    def set_poesessid(self, poesessid: str) -> None:
        self._poesessid = (poesessid or "").strip()

    def set_external_watch_starter(self, enabled: bool) -> None:
        self._has_external_watch_starter = bool(enabled)

    def set_rate_limit_provider(self, provider: Any) -> None:
        self._rate_limit_provider = provider

    def _rate_limit_remaining(self, bucket: str, *, background: bool = True) -> float:
        now = time.monotonic()
        local_until = self._search_cooldown_until if bucket == "search" else self._fetch_cooldown_until
        best = max(0.0, local_until - now)
        provider = self._rate_limit_provider
        if callable(provider):
            try:
                ext = float(provider(bucket, background=background))
                if ext > best:
                    best = ext
            except Exception:
                pass
        return best

    def _normalized_watch_live_url(
        self,
        league: str,
        live_url: str,
        payload: dict[str, Any] | None,
    ) -> str:
        url = (live_url or "").strip()
        if (not url or "?q=" in url) and league and isinstance(payload, dict):
            return to_live_trade_url(build_trade_site_url(league, payload))
        return url

    def export_saved_watches(self) -> list[SavedLiveWatch]:
        """Kayıt sırasını (en eskiden en yeniye) koruyarak kalıcı takip listesini döndürür."""
        items: list[SavedLiveWatch] = []
        for sess in self._watches.values():
            norm_url = self._normalized_watch_live_url(sess.league, sess.live_url, sess.payload)
            items.append(
                SavedLiveWatch(
                    watch_id=sess.watch_id,
                    league=sess.league,
                    query_id=sess.query_id,
                    live_url=norm_url,
                    label=sess.label,
                    payload=copy.deepcopy(sess.payload) if isinstance(sess.payload, dict) else None,
                    hide_above_cap=bool(sess.hide_above_cap),
                    expanded=bool(sess.expanded),
                )
            )
        return items

    def restore_saved_watches(
        self,
        saved: list[SavedLiveWatch],
        *,
        poesessid: str | None = None,
    ) -> int:
        """Kaydedilmiş canlı aramaları WebSocket açmadan durdurulmuş/pasif halde yükler."""
        if poesessid is not None:
            self.set_poesessid(poesessid)
        restored = 0
        self._suppress_watch_persist = True
        try:
            for item in saved or []:
                if not isinstance(item, SavedLiveWatch):
                    continue
                if item.watch_id in self._watches:
                    continue
                has_payload = isinstance(item.payload, dict)
                if not has_payload and not (item.league and item.query_id):
                    continue
                norm_url = self._normalized_watch_live_url(item.league, item.live_url, item.payload)
                label = (item.label or "").strip() or _derive_watch_label(
                    item.payload,
                    fallback=item.query_id or item.league,
                )
                conditions = (
                    format_payload_conditions(item.payload, stat_labels=self._stat_label_map)
                    if has_payload
                    else []
                )
                min_ex, cap_ex = (
                    _extract_price_bounds(item.payload, self._rates)
                    if has_payload
                    else (0.0, 0.0)
                )
                ws = self._create_watch_socket(item.watch_id)
                sess = LiveWatchSession(
                    watch_id=item.watch_id,
                    league=item.league,
                    query_id=item.query_id,
                    live_url=norm_url,
                    payload=copy.deepcopy(item.payload) if has_payload else None,
                    label=label,
                    conditions=conditions,
                    min_exalted=min_ex,
                    cap_exalted=cap_ex,
                    hide_above_cap=bool(item.hide_above_cap),
                    expanded=bool(item.expanded),
                    status_text=t("live.status.stopped"),
                    status_color="#8E97AD",
                    ws=ws,
                    manual_stop=True,
                    needs_registration=has_payload,
                    registering=False,
                )
                self._watches[item.watch_id] = sess
                self._build_watch_card(sess)
                self._set_primary_watch(item.watch_id)
                restored += 1
        finally:
            self._suppress_watch_persist = False

        if restored > 0:
            self._update_empty_state()
            prim = self._primary_watch()
            self._update_window_title(prim.label if (prim is not None and len(self._watches) == 1) else "")
            self._sync_global_state()
            self.show_action_feedback(t("live.saved.restored", count=restored), kind="info")
        return restored

    def complete_watch_registration(
        self,
        watch_id: str,
        *,
        league: str,
        query_id: str,
        live_url: str,
        poesessid: str,
        error: str = "",
    ) -> None:
        """Geri yüklenen bir takibin taze query_id kaydı tamamlandığında çağrılır."""
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        self.set_poesessid(poesessid)
        sess.registering = False
        if error and not query_id:
            sess.needs_registration = True
            sess.status_text = t("live.status.error")
            sess.status_color = "#F48B8B"
            sess.last_ws_error = error
            sess.ws_error_is_retry = False
            self._show_banner(error, kind="error", show_settings=(not self._poesessid))
            self._refresh_watch_header(sess)
            self._sync_global_state()
            return

        sess.league = (league or "").strip() or sess.league
        sess.query_id = (query_id or "").strip()
        sess.live_url = (live_url or "").strip() or sess.live_url
        sess.needs_registration = False
        sess.last_ws_error = ""
        sess.ws_error_is_retry = False
        if not self._suppress_watch_persist:
            self.watches_changed.emit()

        if sess.manual_stop:
            sess.status_text = t("live.status.stopped")
            sess.status_color = "#8E97AD"
            self._refresh_watch_header(sess)
            self._sync_global_state()
            return

        if not any(w.last_ws_error for w in self._watches.values() if w.watch_id != watch_id):
            self._hide_banner()
        self._refresh_watch_header(sess)
        self._open_watch_socket(sess, reset_attempts=True)

    def fail_watch_registration(self, watch_id: str, error: str) -> None:
        self.complete_watch_registration(
            watch_id,
            league="",
            query_id="",
            live_url="",
            poesessid=self._poesessid,
            error=error,
        )

    def total_unread_count(self) -> int:
        return sum(w.unread_count for w in self._watches.values())

    def watch_payload(self, query_id: str) -> dict[str, Any] | None:
        qid = (query_id or "").strip()
        for w in self._watches.values():
            if w.query_id == qid:
                return w.payload
        return self._query_payload

    def set_catalog_provider(self, matcher: Any) -> None:
        self._matcher = matcher
        self._stat_label_map.clear()
        if matcher is not None and hasattr(matcher, "catalog_entries_for_class"):
            try:
                for e in matcher.catalog_entries_for_class(""):
                    sid = str(e.get("stat_id") or "").strip()
                    disp = str(e.get("display") or e.get("ref") or "").strip()
                    if sid and disp and sid not in self._stat_label_map:
                        self._stat_label_map[sid] = disp
            except Exception:
                pass
        self._stat_label_map.setdefault(WEIGHTED_SPIRIT_STAT_ID, "+# total to Spirit (Explicit + Implicit)")
        self._stat_label_map.setdefault(ANOINTS_ENCHANT_STAT_ID, "Allocates #")
        self._stat_label_map.setdefault("explicit.stat_3981240776", "# to Spirit")
        entries = self._current_catalog_entries()
        for row in self._stat_rows:
            row.set_entries(entries)
        for sess in self._watches.values():
            if sess.payload:
                sess.conditions = format_payload_conditions(sess.payload, stat_labels=self._stat_label_map)
                self._refresh_watch_header(sess)

    def set_rates(self, rates: CurrencyRates | None) -> None:
        self._rates = rates
        self._sync_cap_exalted()
        for sess in self._watches.values():
            if sess.payload:
                new_min, new_cap = _extract_price_bounds(sess.payload, self._rates)
                if new_min != sess.min_exalted or new_cap != sess.cap_exalted:
                    sess.min_exalted = new_min
                    sess.cap_exalted = new_cap
                    self._render_watch_feed(sess)

    def set_filters_visible(self, visible: bool) -> None:
        self.filter_toggle_btn.setChecked(visible)
        self.filter_card.setVisible(visible)
        self._apply_toggle_button_styles()

    def current_filter_spec(self) -> LiveSearchFilterSpec:
        stat_specs = []
        for row in self._stat_rows:
            spec = row.to_spec()
            if spec is not None:
                stat_specs.append(spec)
        return LiveSearchFilterSpec(
            query_text=strip_suggestion_suffix(self.flt_name_edit.text()),
            item_class=str(self.flt_cat_combo.currentData() or ""),
            rarity=str(self.flt_rarity_combo.currentData() or "any"),
            min_price=float(self.flt_min_price_spin.value()),
            max_price=float(self.flt_max_price_spin.value()),
            price_currency=str(self.flt_currency_combo.currentData() or "exalted"),
            instant_only=self.flt_instant_chk.isChecked(),
            hide_above_cap=self.flt_hide_over_chk.isChecked(),
            min_ilvl=int(self.flt_ilvl_spin.value()),
            max_req_level=int(self.flt_req_lvl_spin.value()),
            min_dps=float(self.flt_dps_spin.value()),
            corrupt_state=self.corrupt_toggle.corrupt_state(),
            stats=stat_specs,
            preserved_filters=copy.deepcopy(self._preserved_filters),
        )

    def build_current_payload(self) -> dict[str, Any]:
        return build_live_search_payload(self.current_filter_spec(), self._matcher)

    def clear_filters(self) -> None:
        self.flt_name_edit.clear()
        self.flt_cat_combo.setCurrentIndex(0)
        self.flt_rarity_combo.setCurrentIndex(0)
        self.flt_min_price_spin.setValue(0.0)
        self.flt_max_price_spin.setValue(0.0)
        self.flt_currency_combo.setCurrentIndex(0)
        self.flt_ilvl_spin.setValue(0)
        self.flt_req_lvl_spin.setValue(0)
        self.flt_dps_spin.setValue(0.0)
        self.corrupt_toggle.set_corrupt_state("")
        self.flt_instant_chk.setChecked(False)
        self.flt_hide_over_chk.setChecked(False)
        for row in list(self._stat_rows):
            self._remove_stat_row(row)
        self._preserved_filters = {}
        self._min_exalted = 0.0
        self._cap_exalted = 0.0
        self._hide_above_cap = False
        self._editing_watch_id = ""
        self._pending_typo_suggestion = None
        if hasattr(self, "typo_fix_btn"):
            self.typo_fix_btn.hide()
        self._refresh_studio_helpers()

    def prefill_from_payload(self, payload: dict[str, Any] | None, *, label: str = "") -> None:
        """Mevcut Trade2 sorgusunu Filtre Stüdyosu alanlarına yükler."""
        if not isinstance(payload, dict):
            return
        q_obj = payload.get("query") or {}
        if not isinstance(q_obj, dict):
            return
        self.clear_filters()

        name = str(q_obj.get("name") or "").strip()
        q_type = str(q_obj.get("type") or "").strip()
        term = str(q_obj.get("term") or "").strip()
        if name and q_type and q_type.lower() != name.lower():
            self.flt_name_edit.setText(f"{name} {q_type}")
        else:
            self.flt_name_edit.setText(name or q_type or term)

        status_opt = str(((q_obj.get("status") or {}).get("option")) or "").lower()
        self.flt_instant_chk.setChecked(status_opt == "securable")

        q_filters = q_obj.get("filters") or {}
        preserved: dict[str, Any] = {}

        tf = ((q_filters.get("type_filters") or {}).get("filters")) or {}
        if isinstance(tf.get("category"), dict):
            cat_opt = str(tf["category"].get("option") or "")
            cls_name = _TRADE_CATEGORY_TO_CLASS.get(cat_opt, "")
            idx = self.flt_cat_combo.findData(cls_name)
            if idx >= 0:
                self.flt_cat_combo.setCurrentIndex(idx)
        if isinstance(tf.get("rarity"), dict):
            rar = str(tf["rarity"].get("option") or "any").lower()
            idx = self.flt_rarity_combo.findData(rar)
            if idx >= 0:
                self.flt_rarity_combo.setCurrentIndex(idx)
        extra_tf = {k: copy.deepcopy(v) for k, v in tf.items() if k not in ("category", "rarity", "ilvl")}
        if extra_tf:
            preserved["type_filters"] = extra_tf

        trf = ((q_filters.get("trade_filters") or {}).get("filters")) or {}
        if isinstance(trf.get("price"), dict):
            p_min = trf["price"].get("min")
            p_max = trf["price"].get("max")
            p_opt = str(trf["price"].get("option") or "exalted").lower()
            if p_min is not None:
                try:
                    self.flt_min_price_spin.setValue(float(p_min))
                except (TypeError, ValueError):
                    pass
            if p_max is not None:
                try:
                    self.flt_max_price_spin.setValue(float(p_max))
                except (TypeError, ValueError):
                    pass
            idx = self.flt_currency_combo.findData(p_opt)
            if idx >= 0:
                self.flt_currency_combo.setCurrentIndex(idx)
            extra_price = {k: copy.deepcopy(v) for k, v in trf["price"].items() if k not in ("min", "max", "option")}
            if extra_price:
                preserved["trade_filters_price"] = extra_price

        mf = ((q_filters.get("misc_filters") or {}).get("filters")) or {}
        ilvl_obj = tf.get("ilvl") if isinstance(tf.get("ilvl"), dict) else (mf.get("ilvl") if isinstance(mf.get("ilvl"), dict) else None)
        if isinstance(ilvl_obj, dict) and ilvl_obj.get("min") is not None:
            try:
                self.flt_ilvl_spin.setValue(int(ilvl_obj["min"]))
            except (TypeError, ValueError):
                pass
        if isinstance(mf.get("corrupted"), dict):
            corr_opt = str(mf["corrupted"].get("option") or "").lower()
            self.corrupt_toggle.set_corrupt_state(corr_opt)
        extra_mf = {k: copy.deepcopy(v) for k, v in mf.items() if k not in ("ilvl", "corrupted")}
        if extra_mf:
            preserved["misc_filters"] = extra_mf

        rf = ((q_filters.get("req_filters") or {}).get("filters")) or {}
        if isinstance(rf.get("lvl"), dict) and rf["lvl"].get("max") is not None:
            try:
                self.flt_req_lvl_spin.setValue(int(rf["lvl"]["max"]))
            except (TypeError, ValueError):
                pass
        extra_rf = {k: copy.deepcopy(v) for k, v in rf.items() if k != "lvl"}
        if extra_rf:
            preserved["req_filters"] = extra_rf

        ef = ((q_filters.get("equipment_filters") or {}).get("filters")) or {}
        if isinstance(ef.get("dps"), dict) and ef["dps"].get("min") is not None:
            try:
                self.flt_dps_spin.setValue(float(ef["dps"]["min"]))
            except (TypeError, ValueError):
                pass
        extra_ef = {k: copy.deepcopy(v) for k, v in ef.items() if k != "dps"}
        if extra_ef:
            preserved["equipment_filters"] = extra_ef

        map_f = ((q_filters.get("map_filters") or {}).get("filters")) or {}
        if isinstance(map_f, dict) and map_f:
            preserved["map_filters"] = copy.deepcopy(map_f)

        stat_groups = [g for g in (q_obj.get("stats") or []) if isinstance(g, dict)]
        preserved_group = False
        for grp in stat_groups:
            grp_type = str(grp.get("type") or "and").strip().lower()
            grp_filters = [f for f in (grp.get("filters") or []) if isinstance(f, dict) and f.get("id")]
            if grp_type == "weight" and grp_filters and all("stat_3981240776" in str(f.get("id") or "") for f in grp_filters):
                gv = grp.get("value") if isinstance(grp.get("value"), dict) else {}
                self._add_stat_row(
                    stat_id=WEIGHTED_SPIRIT_STAT_ID,
                    min_val=float(gv["min"]) if gv.get("min") is not None else None,
                    max_val=float(gv["max"]) if gv.get("max") is not None else None,
                )
                continue
            if not preserved_group and grp_type and grp_type != "and":
                preserved["stats_group_type"] = grp_type
                if isinstance(grp.get("value"), dict):
                    preserved["stats_group_value"] = copy.deepcopy(grp["value"])
                preserved_group = True
            for flt in grp_filters:
                val = flt.get("value") if isinstance(flt.get("value"), dict) else {}
                opt_raw = val.get("option") if isinstance(val, dict) else None
                if opt_raw is not None:
                    try:
                        opt_id = int(opt_raw)
                    except (TypeError, ValueError):
                        opt_id = None
                    if opt_id is not None:
                        nb = get_notable_by_id(opt_id)
                        self._add_stat_row(
                            stat_id=str(flt["id"]),
                            option_id=opt_id,
                            option_text=nb.name if nb is not None else str(opt_id),
                        )
                        continue
                self._add_stat_row(
                    stat_id=str(flt["id"]),
                    min_val=float(val["min"]) if isinstance(val, dict) and val.get("min") is not None else None,
                    max_val=float(val["max"]) if isinstance(val, dict) and val.get("max") is not None else None,
                )
        self._preserved_filters = preserved
        self._sync_cap_exalted()

    def add_or_update_watch(
        self,
        league: str,
        query_id: str,
        live_url: str,
        poesessid: str,
        *,
        label: str = "",
        query_payload: dict[str, Any] | None = None,
        watch_id: str | None = None,
        hide_above_cap: bool = False,
        auto_open: bool = True,
    ) -> str:
        """Yeni bir eşzamanlı canlı takip ekler veya mevcut olanı günceller."""
        lg = (league or "").strip()
        qid = (query_id or "").strip()
        url = (live_url or "").strip()
        self._poesessid = (poesessid or "").strip()
        self._sync_cap_exalted()

        # Mevcut watch eşleştirmesi
        target_id = (watch_id or "").strip()
        editing_in_place = False
        if not target_id:
            for existing_id, existing in self._watches.items():
                if existing.league == lg and existing.query_id == qid and qid:
                    target_id = existing_id
                    break
        if not target_id and self._editing_watch_id and self._editing_watch_id in self._watches:
            target_id = self._editing_watch_id
            editing_in_place = True
        if self._editing_watch_id and (not target_id or target_id == self._editing_watch_id):
            self._editing_watch_id = ""
        if not target_id:
            target_id = f"{lg}:{qid}" if (lg and qid) else f"watch:{uuid.uuid4().hex[:10]}"

        effective_label = (label or "").strip() or _derive_watch_label(query_payload, fallback=qid or lg)
        conditions = format_payload_conditions(query_payload, stat_labels=self._stat_label_map)
        min_ex, cap_ex = (
            _extract_price_bounds(query_payload, self._rates)
            if query_payload
            else (self._min_exalted, self._cap_exalted)
        )

        sess = self._watches.get(target_id)
        if sess is None:
            ws = self._create_watch_socket(target_id)
            sess = LiveWatchSession(
                watch_id=target_id,
                league=lg,
                query_id=qid,
                live_url=url,
                payload=query_payload,
                label=effective_label,
                conditions=conditions,
                min_exalted=min_ex,
                cap_exalted=cap_ex,
                hide_above_cap=bool(hide_above_cap),
                status_text=t("live.status.stopped"),
                status_color="#8E97AD",
                ws=ws,
                needs_registration=not bool(qid),
                registering=False,
            )
            self._watches[target_id] = sess
            self._build_watch_card(sess)
        else:
            needs_reconnect = (sess.league != lg) or (sess.query_id != qid)
            sess.league = lg
            sess.query_id = qid
            sess.live_url = url
            if qid:
                sess.needs_registration = False
                sess.registering = False
            if query_payload is not None:
                sess.payload = query_payload
                sess.conditions = conditions
                sess.min_exalted = min_ex
                sess.cap_exalted = cap_ex
            if label or (editing_in_place and query_payload is not None):
                sess.label = effective_label
            sess.hide_above_cap = bool(hide_above_cap)
            if needs_reconnect:
                self._stop_watch_socket(sess)
                sess.listings.clear()
                sess.listing_ids.clear()
                sess.sold_ids.clear()
                sess.expired_ids.clear()
                sess.dismissed_ids.clear()
                sess.unread_ids.clear()
                sess.unread_count = 0
                self._render_watch_feed(sess)

        self._set_primary_watch(target_id)
        self._update_empty_state()
        self._update_window_title(effective_label if len(self._watches) == 1 else "")
        if not self._suppress_watch_persist:
            self.watches_changed.emit()

        if not self._poesessid:
            sess.status_text = t("live.status.no_sess")
            sess.status_color = "#F3CA63"
            self._last_explicit_status = (sess.status_text, sess.status_color)
            self._show_banner(t("live.err.no_sess"), kind="warning", show_settings=True)
            self._refresh_watch_header(sess)
            self._sync_global_state()
            return target_id

        if not qid or not lg:
            sess.status_text = t("live.status.stopped")
            sess.status_color = "#8E97AD"
            self._last_explicit_status = (sess.status_text, sess.status_color)
            self._show_banner(t("live.err.no_query"), kind="warning", show_settings=False)
            self._refresh_watch_header(sess)
            self._sync_global_state()
            return target_id

        self._hide_banner()
        self._refresh_watch_header(sess)
        if auto_open:
            self._open_watch_socket(sess)
        else:
            self._sync_global_state()
        return target_id

    def start_session(
        self,
        league: str,
        query_id: str,
        live_url: str,
        poesessid: str,
        *,
        label: str = "",
        query_payload: dict[str, Any] | None = None,
    ) -> None:
        """Geriye dönük uyumlu oturum başlatma: varsayılan takibi günceller/başlatır."""
        self._sync_cap_exalted()
        target_id = self._primary_watch_id if self._primary_watch_id in self._watches else "default"
        existing = self._watches.get(target_id)
        if existing is not None:
            self._stop_watch_socket(existing)
            existing.listings.clear()
            existing.listing_ids.clear()
            existing.sold_ids.clear()
            existing.expired_ids.clear()
            existing.dismissed_ids.clear()
            existing.unread_ids.clear()
            existing.unread_count = 0
            self._render_watch_feed(existing)
        self.action_lbl.setText("")
        self.add_or_update_watch(
            league,
            query_id,
            live_url,
            poesessid,
            label=label,
            query_payload=query_payload,
            watch_id=target_id,
            hide_above_cap=self.flt_hide_over_chk.isChecked(),
            auto_open=True,
        )

    def stop_watch(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        self._stop_watch_socket(sess, manual=True)
        sess.status_text = t("live.status.stopped")
        sess.status_color = "#8E97AD"
        if not any(w.last_ws_error for w in self._watches.values()):
            self._hide_banner()
        self._refresh_watch_header(sess)
        self._sync_global_state()

    def start_watch(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        if not self._poesessid:
            sess.status_text = t("live.status.no_sess")
            sess.status_color = "#F3CA63"
            self._last_explicit_status = (sess.status_text, sess.status_color)
            self._show_banner(t("live.err.no_sess"), kind="warning", show_settings=True)
            self._refresh_watch_header(sess)
            self._sync_global_state()
            return
        if sess.registering:
            return
        if (sess.needs_registration or not sess.query_id) and isinstance(sess.payload, dict) and self._has_external_watch_starter:
            sess.manual_stop = False
            sess.registering = True
            sess.last_ws_error = ""
            sess.ws_error_is_retry = False
            sess.status_text = t("live.status.connecting")
            sess.status_color = "#F3CA63"
            self._refresh_watch_header(sess)
            self._sync_global_state()
            self.watch_start_requested.emit(
                sess.watch_id,
                sess.league,
                copy.deepcopy(sess.payload),
                sess.label,
            )
            return
        if not sess.query_id or not sess.league:
            if isinstance(sess.payload, dict):
                self.search_requested.emit(copy.deepcopy(sess.payload))
            else:
                self._on_apply_filters_clicked()
            return
        self._hide_banner()
        self._open_watch_socket(sess, reset_attempts=True)

    def toggle_watch(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        if self._is_watch_active(sess):
            self.stop_watch(watch_id)
        else:
            self.start_watch(watch_id)

    def remove_watch(self, watch_id: str) -> None:
        sess = self._watches.pop(watch_id, None)
        if sess is None:
            return
        self._stop_watch_socket(sess, manual=True)
        if sess.reconnect_timer is not None:
            sess.reconnect_timer.deleteLater()
            sess.reconnect_timer = None
        if sess.ws is not None:
            sess.ws.deleteLater()
            sess.ws = None
        if sess.table is not None:
            self._cleanup_table_widgets(sess.table)
        if sess.card_frame is not None:
            self.watch_list_lay.removeWidget(sess.card_frame)
            sess.card_frame.hide()
            sess.card_frame.setParent(None)
            sess.card_frame.deleteLater()
            sess.card_frame = None
        if self._primary_watch_id == watch_id:
            next_id = next(iter(self._watches.keys()), "")
            self._set_primary_watch(next_id)
        if not any(w.last_ws_error for w in self._watches.values()):
            self._hide_banner()
        self._update_empty_state()
        if not self._suppress_watch_persist:
            self.watches_changed.emit()
        self._sync_global_state()

    def stop_session(self) -> None:
        """Tüm aktif canlı takip WebSocket bağlantılarını durdurur."""
        stop_live_drop_alert()
        for sess in self._watches.values():
            self._stop_watch_socket(sess, manual=True)
            sess.status_text = t("live.status.stopped")
            sess.status_color = "#8E97AD"
            self._refresh_watch_header(sess)
        self._last_explicit_status = (t("live.status.stopped"), "#8E97AD")
        self._sync_global_state()

    def add_listings_for_query(self, query_id: str, listings: list[TradeListing]) -> None:
        """Belirli bir query_id'ye ait yeni ilanları o takibin kartına ekler."""
        qid = (query_id or "").strip()
        target: LiveWatchSession | None = None
        for sess in self._watches.values():
            if qid and sess.query_id == qid:
                target = sess
                break
        if target is None:
            target = self._primary_watch()
        if target is None:
            target = self._ensure_default_watch()
        self._add_listings_to_watch(target, listings)

    def add_listings(self, listings: list[TradeListing]) -> None:
        """Arka plandan gelen yeni ilanları birincil/varsayılan takibe ekler."""
        sess = self._primary_watch() or self._ensure_default_watch()
        # Filtre stüdyosu cap'i güncellendiyse payload'suz/default takibe yansıt
        if sess.payload is None or sess.watch_id == "default":
            self._sync_cap_exalted()
            if self._min_exalted > 0:
                sess.min_exalted = self._min_exalted
            if self._cap_exalted > 0:
                sess.cap_exalted = self._cap_exalted
            sess.hide_above_cap = self._hide_above_cap
        self._add_listings_to_watch(sess, listings)

    def report_fetch_error(self, query_id: str, error_msg: str) -> None:
        """WebSocket yeni ID yolladığında /fetch hatası oluşursa kullanıcıya açıkça gösterir."""
        err = (error_msg or "").strip()
        if not err:
            return
        qid = (query_id or "").strip()
        target: LiveWatchSession | None = None
        for sess in self._watches.values():
            if qid and sess.query_id == qid:
                target = sess
                break
        if target is None:
            target = self._primary_watch()
        if target is not None:
            target.fetch_errors += 1
            target.last_fetch_error = err
            self._refresh_watch_header(target)
        self.show_action_feedback(err, kind="error")

    def _is_listing_passive(self, sess: LiveWatchSession, lst: TradeListing) -> bool:
        lid = (lst.listing_id or "").strip()
        return bool(lid and (lid in sess.sold_ids or lid in sess.expired_ids))

    def _active_listing_ids(self, sess: LiveWatchSession) -> list[str]:
        return [
            lst.listing_id.strip()
            for lst in sess.listings
            if (lst.listing_id or "").strip() and not self._is_listing_passive(sess, lst)
        ]

    def _passive_count(self, sess: LiveWatchSession) -> int:
        return sum(1 for lst in sess.listings if self._is_listing_passive(sess, lst))

    def _refresh_existing_listing(self, target: TradeListing, fresh: TradeListing) -> None:
        if fresh.hideout_token:
            target.hideout_token = fresh.hideout_token
        if fresh.whisper_token:
            target.whisper_token = fresh.whisper_token
        if fresh.whisper_text:
            target.whisper_text = fresh.whisper_text
        if fresh.age_text:
            target.age_text = fresh.age_text
        if fresh.original_amount > 0:
            target.original_amount = fresh.original_amount
        if fresh.original_currency:
            target.original_currency = fresh.original_currency
        if fresh.exalted_value > 0:
            target.exalted_value = fresh.exalted_value
        if fresh.divine_value > 0:
            target.divine_value = fresh.divine_value
        if fresh.gold_fee is not None:
            target.gold_fee = fresh.gold_fee
        if fresh.seller_url:
            target.seller_url = fresh.seller_url

    def trigger_watch_poll(self, watch_id: str, *, force_show: bool = True) -> None:
        """Tek bir takip için güvenli HTTP en-yeni-ilan kontrolü (veya payload yoksa süre kontrolü) başlatır."""
        sess = self._watches.get(watch_id)
        if sess is None or sess.poll_in_flight:
            return
        if not sess.league or not isinstance(sess.payload, dict):
            if self._active_listing_ids(sess):
                self.check_watch_listings_expiry(watch_id, manual=force_show)
                return
            if force_show:
                self.show_action_feedback(
                    _tr("live.poll.no_payload", "Bu takip için yeniden kontrol edilebilecek sorgu filtresi yok."),
                    kind="warning",
                )
            return
        sess.poll_in_flight = True
        sess.poll_error = ""
        self._refresh_watch_header(sess)
        self.poll_watch_requested.emit(sess.league, sess.query_id, dict(sess.payload), bool(force_show))

    def _on_poll_timer_tick(self) -> None:
        if not self._poll_enabled or not self._poesessid:
            return
        if self._rate_limit_remaining("search", background=True) > 0.0:
            return
        now = time.monotonic()
        if self._last_auto_poll_mono > 0.0 and (now - self._last_auto_poll_mono) < _GLOBAL_POLL_MIN_GAP_S:
            return
        eligible: list[tuple[float, str]] = []
        for wid, sess in list(self._watches.items()):
            if not self._is_watch_active(sess):
                continue
            if sess.poll_in_flight or not isinstance(sess.payload, dict):
                continue
            if sess.status_text in ("HTTP 401", "HTTP 403", "HTTP 429"):
                continue
            # Sağlıklı doğrulanmış WebSocket açıkken gereksiz HTTP arama isteği atma
            if sess.auth_ok:
                continue
            # Yeni açılan WS bağlantısına doğrulama için kısa süre tanı
            if (
                sess.connected
                and not sess.auth_ok
                and sess.ws_connected_mono > 0.0
                and (now - sess.ws_connected_mono) < 20.0
            ):
                continue
            if sess.last_poll_mono > 0.0 and (now - sess.last_poll_mono) < _WATCH_FALLBACK_COOLDOWN_S:
                continue
            eligible.append((sess.last_poll_mono, wid))
        if not eligible:
            return
        eligible.sort(key=lambda pair: pair[0])
        _ts, chosen_wid = eligible[0]
        chosen = self._watches.get(chosen_wid)
        if chosen is None:
            return
        self._last_auto_poll_mono = now
        chosen.last_poll_mono = now
        self.trigger_watch_poll(chosen_wid, force_show=False)

    def _on_expiry_timer_tick(self) -> None:
        if not self._poesessid:
            return
        if self._rate_limit_remaining("fetch", background=True) > 0.0:
            return
        now = time.monotonic()
        eligible: list[tuple[float, str]] = []
        for wid, sess in list(self._watches.items()):
            if not self._is_watch_active(sess):
                continue
            if sess.poll_in_flight or sess.expiry_check_in_flight:
                continue
            if sess.status_text in ("HTTP 401", "HTTP 403", "HTTP 429"):
                continue
            # Yedek yoklama bu takibi zaten kapsıyorsa (WS sağlıklı değilse) çift istek atma
            if self._poll_enabled and isinstance(sess.payload, dict) and not sess.auth_ok:
                continue
            if not self._active_listing_ids(sess):
                continue
            if sess.last_expiry_mono > 0.0 and (now - sess.last_expiry_mono) < _WATCH_EXPIRY_COOLDOWN_S:
                continue
            eligible.append((sess.last_expiry_mono, wid))
        if not eligible:
            return
        eligible.sort(key=lambda pair: pair[0])
        _ts, chosen_wid = eligible[0]
        chosen = self._watches.get(chosen_wid)
        if chosen is None:
            return
        self._last_auto_expiry_mono = now
        chosen.last_expiry_mono = now
        self.check_watch_listings_expiry(chosen_wid, manual=False)

    def _on_poll_toggled(self, checked: bool) -> None:
        self._poll_enabled = bool(checked)
        self._apply_toggle_button_styles()
        self._sync_poll_timer()

    def _sync_poll_timer(self) -> None:
        should_run = self._poll_enabled and bool(self._poesessid) and self.active_watch_count() > 0
        if should_run:
            if not self._poll_timer.isActive():
                self._poll_timer.start()
        elif self._poll_timer.isActive():
            self._poll_timer.stop()

        need_expiry_timer = bool(self._poesessid) and any(
            self._is_watch_active(w)
            and bool(self._active_listing_ids(w))
            and (w.auth_ok or not self._poll_enabled or not isinstance(w.payload, dict))
            for w in self._watches.values()
        )
        if need_expiry_timer:
            if not self._expiry_timer.isActive():
                self._expiry_timer.start()
        elif self._expiry_timer.isActive():
            self._expiry_timer.stop()

    def add_polled_listings(
        self,
        query_id: str,
        listings: list[TradeListing],
        *,
        total: int = 0,
        error: str = "",
        force_show: bool = False,
        all_result_ids: list[str] | None = None,
        fresh_query_id: str = "",
        rate_limit_wait_s: float = 0.0,
    ) -> int:
        """Yedek HTTP kontrolünden dönen en yeni ilanları işler; aktif ilanların süresini de uzlaştırır."""
        qid = (query_id or "").strip()
        target: LiveWatchSession | None = None
        for sess in self._watches.values():
            if qid and sess.query_id == qid:
                target = sess
                break
        if target is None:
            return 0

        now_mono = time.monotonic()
        target.poll_in_flight = False
        target.last_poll_mono = now_mono
        target.last_poll_time = datetime.now().strftime("%H:%M:%S")
        if rate_limit_wait_s > 0.0:
            self._search_cooldown_until = max(
                self._search_cooldown_until,
                now_mono + float(rate_limit_wait_s),
            )
        if error:
            err_clean = error.strip()
            target.poll_error = err_clean
            err_low = err_clean.lower()
            if rate_limit_wait_s <= 0.0 and any(
                tok in err_low for tok in ("429", "hız", "rate limit", "限流")
            ):
                self._search_cooldown_until = max(self._search_cooldown_until, now_mono + 60.0)
            self._refresh_watch_header(target)
            if force_show:
                self.show_action_feedback(err_clean, kind="error")
            return 0

        target.poll_error = ""
        target.poll_total = int(total) if total is not None else target.poll_total

        # Mevcut aktif ilanları taze token / yaş / fiyat ile güncelle
        fresh_by_id = {
            lst.listing_id.strip(): lst
            for lst in listings
            if (lst.listing_id or "").strip()
        }
        refreshed_any = False
        for existing in target.listings:
            eid = (existing.listing_id or "").strip()
            if eid and eid in fresh_by_id:
                self._refresh_existing_listing(existing, fresh_by_id[eid])
                if eid in target.expired_ids and eid not in target.sold_ids:
                    target.expired_ids.discard(eid)
                refreshed_any = True

        added_count = 0
        if not target.poll_initialized:
            target.poll_initialized = True
            for lst in listings:
                lid = (lst.listing_id or "").strip()
                if lid:
                    target.poll_baseline_ids.add(lid)
            if force_show and listings:
                # Kullanıcı elle ↻ bastıysa en yeni 5 ilanı hemen göster (Hideout için)
                eligible = [
                    lst
                    for lst in listings[:5]
                    if (lst.listing_id or "").strip() not in target.dismissed_ids
                ]
                if eligible:
                    self._add_listings_to_watch(target, eligible, mark_unread=False, beep=False)
                    added_count = len(eligible)
        else:
            new_items: list[TradeListing] = []
            for lst in listings:
                lid = (lst.listing_id or "").strip()
                if lid and (
                    lid in target.poll_baseline_ids
                    or lid in target.listing_ids
                    or lid in target.dismissed_ids
                ):
                    continue
                if lid:
                    target.poll_baseline_ids.add(lid)
                new_items.append(lst)

            if new_items:
                self._add_listings_to_watch(target, new_items, mark_unread=True, beep=True)
                added_count = len(new_items)
            elif force_show and not target.listings and listings:
                eligible = [
                    lst
                    for lst in listings[:5]
                    if (lst.listing_id or "").strip() not in target.dismissed_ids
                ]
                if eligible:
                    self._add_listings_to_watch(target, eligible, mark_unread=False, beep=False)
                    added_count = len(eligible)

        # Süre dolma uzlaştırması: listedeki aktif ilanlar hâlâ arama sonucunda mı?
        active_ids = self._active_listing_ids(target)
        newly_expired = 0
        if active_ids:
            if total == 0:
                newly_expired = self.mark_expired(active_ids, watch_id=target.watch_id)
            elif all_result_ids is not None:
                result_set = {str(x).strip() for x in all_result_ids if str(x).strip()}
                if len(result_set) >= total:
                    missing = [lid for lid in active_ids if lid not in result_set]
                    if missing:
                        newly_expired = self.mark_expired(missing, watch_id=target.watch_id)
                else:
                    unverified = [lid for lid in active_ids if lid not in result_set]
                    if unverified and not target.expiry_check_in_flight:
                        target.expiry_check_in_flight = True
                        self.verify_listings_requested.emit(
                            target.league,
                            fresh_query_id or target.query_id,
                            unverified[:20],
                            False,
                        )

        if refreshed_any and added_count == 0 and newly_expired == 0:
            self._render_watch_feed(target)
        self._refresh_watch_header(target)
        self._sync_global_state()
        return added_count

    def mark_gone(self, gone_ids: list[str], *, watch_id: str | None = None) -> None:
        clean = [str(g).strip() for g in gone_ids if str(g).strip()]
        if not clean:
            return
        targets = (
            [self._watches[watch_id]]
            if watch_id and watch_id in self._watches
            else list(self._watches.values())
        )
        any_changed = False
        for sess in targets:
            changed = False
            for g in clean:
                if g not in sess.sold_ids and (watch_id is not None or g in sess.listing_ids):
                    sess.sold_ids.add(g)
                    sess.expired_ids.discard(g)
                    if g in sess.unread_ids:
                        sess.unread_ids.discard(g)
                        sess.unread_count = max(0, sess.unread_count - 1)
                    changed = True
            if changed:
                any_changed = True
                self._render_watch_feed(sess)
                self._refresh_watch_header(sess)
        if any_changed:
            self._sync_global_state()

    def mark_expired(self, expired_ids: list[str] | set[str], *, watch_id: str | None = None) -> int:
        clean = [str(e).strip() for e in expired_ids if str(e).strip()]
        if not clean:
            return 0
        targets = (
            [self._watches[watch_id]]
            if watch_id and watch_id in self._watches
            else list(self._watches.values())
        )
        newly_marked = 0
        any_changed = False
        for sess in targets:
            changed = False
            for eid in clean:
                if eid in sess.sold_ids or eid in sess.expired_ids:
                    continue
                if eid in sess.listing_ids:
                    sess.expired_ids.add(eid)
                    if eid in sess.unread_ids:
                        sess.unread_ids.discard(eid)
                        sess.unread_count = max(0, sess.unread_count - 1)
                    changed = True
                    newly_marked += 1
            if changed:
                any_changed = True
                self._render_watch_feed(sess)
                self._refresh_watch_header(sess)
        if any_changed:
            self._sync_global_state()
        return newly_marked

    def check_watch_listings_expiry(self, watch_id: str, *, manual: bool = True) -> bool:
        sess = self._watches.get(watch_id)
        if sess is None or sess.expiry_check_in_flight:
            return False
        active_ids = self._active_listing_ids(sess)
        if not active_ids:
            if manual:
                self.show_action_feedback(t("live.expiry.none_active"), kind="info")
            return False
        sess.expiry_check_in_flight = True
        self._refresh_watch_header(sess)
        if manual:
            self.show_action_feedback(t("live.expiry.checking"), kind="info")
        self.verify_listings_requested.emit(
            sess.league,
            sess.query_id,
            active_ids[:20],
            bool(manual),
        )
        return True

    def check_all_listings_expiry(self, *, manual: bool = True) -> int:
        dispatched = 0
        for wid, sess in list(self._watches.items()):
            if sess.expiry_check_in_flight:
                continue
            if self._active_listing_ids(sess):
                if self.check_watch_listings_expiry(wid, manual=manual):
                    dispatched += 1
        if manual and dispatched == 0:
            self.show_action_feedback(t("live.expiry.none_active"), kind="info")
        return dispatched

    def apply_availability_check(
        self,
        query_id: str,
        *,
        alive_listings: list[TradeListing],
        expired_ids: set[str] | list[str],
        error: str = "",
        manual: bool = False,
        watch_id: str | None = None,
        rate_limit_wait_s: float = 0.0,
    ) -> int:
        sess: LiveWatchSession | None = None
        if watch_id and watch_id in self._watches:
            sess = self._watches[watch_id]
        else:
            qid = (query_id or "").strip()
            for candidate in self._watches.values():
                if qid and candidate.query_id == qid:
                    sess = candidate
                    break
        if sess is None:
            sess = self._primary_watch()
        if sess is None:
            return 0

        now_mono = time.monotonic()
        sess.expiry_check_in_flight = False
        sess.last_expiry_mono = now_mono
        sess.last_expiry_check_time = datetime.now().strftime("%H:%M:%S")
        if rate_limit_wait_s > 0.0:
            self._fetch_cooldown_until = max(
                self._fetch_cooldown_until,
                now_mono + float(rate_limit_wait_s),
            )

        if error:
            err_low = error.lower()
            if rate_limit_wait_s <= 0.0 and any(
                tok in err_low for tok in ("429", "hız", "rate limit", "限流")
            ):
                self._fetch_cooldown_until = max(self._fetch_cooldown_until, now_mono + 60.0)
            self._refresh_watch_header(sess)
            if manual:
                self.show_action_feedback(error.strip(), kind="error")
            return 0

        alive_by_id = {
            lst.listing_id.strip(): lst
            for lst in alive_listings
            if (lst.listing_id or "").strip()
        }
        changed = False
        for existing in sess.listings:
            lid = (existing.listing_id or "").strip()
            if lid and lid in alive_by_id:
                self._refresh_existing_listing(existing, alive_by_id[lid])
                if lid in sess.expired_ids and lid not in sess.sold_ids:
                    sess.expired_ids.discard(lid)
                changed = True

        newly_expired = 0
        for raw_eid in expired_ids:
            eid = str(raw_eid or "").strip()
            if not eid or eid in sess.sold_ids or eid in sess.expired_ids:
                continue
            if eid in sess.listing_ids:
                sess.expired_ids.add(eid)
                if eid in sess.unread_ids:
                    sess.unread_ids.discard(eid)
                    sess.unread_count = max(0, sess.unread_count - 1)
                newly_expired += 1
                changed = True

        if changed:
            self._render_watch_feed(sess)
        self._refresh_watch_header(sess)
        self._sync_global_state()

        if manual:
            if newly_expired > 0:
                self.show_action_feedback(t("live.expiry.found", count=newly_expired), kind="warning")
            else:
                self.show_action_feedback(t("live.expiry.all_active"), kind="success")
        return newly_expired

    def remove_listing(self, watch_id: str, listing_id: str = "", row_idx: int = -1) -> bool:
        sess = self._watches.get(watch_id)
        if sess is None:
            return False
        target_idx = -1
        clean_lid = (listing_id or "").strip()
        if clean_lid:
            for idx, lst in enumerate(sess.listings):
                if (lst.listing_id or "").strip() == clean_lid:
                    target_idx = idx
                    break
        elif 0 <= row_idx < len(sess.listings):
            target_idx = row_idx
        if target_idx < 0:
            return False

        removed = sess.listings.pop(target_idx)
        rid = (removed.listing_id or "").strip()
        if rid:
            sess.listing_ids.discard(rid)
            sess.sold_ids.discard(rid)
            sess.expired_ids.discard(rid)
            sess.dismissed_ids.add(rid)
            sess.poll_baseline_ids.add(rid)
            if rid in sess.unread_ids:
                sess.unread_ids.discard(rid)
                sess.unread_count = max(0, sess.unread_count - 1)

        self._render_watch_feed(sess)
        self._refresh_watch_header(sess)
        self._sync_global_state()
        return True

    def remove_expired_listings(self, *, watch_id: str | None = None) -> int:
        targets = (
            [self._watches[watch_id]]
            if watch_id and watch_id in self._watches
            else list(self._watches.values())
        )
        total_removed = 0
        for sess in targets:
            kept: list[TradeListing] = []
            removed_here = 0
            for lst in sess.listings:
                if self._is_listing_passive(sess, lst):
                    rid = (lst.listing_id or "").strip()
                    if rid:
                        sess.listing_ids.discard(rid)
                        sess.sold_ids.discard(rid)
                        sess.expired_ids.discard(rid)
                        sess.dismissed_ids.add(rid)
                        sess.poll_baseline_ids.add(rid)
                        if rid in sess.unread_ids:
                            sess.unread_ids.discard(rid)
                            sess.unread_count = max(0, sess.unread_count - 1)
                    removed_here += 1
                else:
                    kept.append(lst)
            if removed_here > 0:
                sess.listings = kept
                total_removed += removed_here
                self._render_watch_feed(sess)
                self._refresh_watch_header(sess)

        if total_removed > 0:
            self._sync_global_state()
            self.show_action_feedback(t("live.expiry.removed", count=total_removed), kind="info")
        return total_removed

    def stop_drop_alert_feedback(self, *, stop_audio: bool = True, stop_flash: bool = True) -> None:
        """Canlı düşüş sesli uyarısını, yanıp sönmeyi ve görev çubuğu uyarısını durdurur."""
        if stop_audio:
            stop_live_drop_alert()
        if stop_flash:
            if self._alert_pulse_timer.isActive():
                self._alert_pulse_timer.stop()
            self._alert_pulse_on = False
            if self._alert_taskbar_active:
                if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
                    flash_window_taskbar(int(self.winId()), start=False)
                self._alert_taskbar_active = False
            self._apply_alert_pulse_styles()

    def _trigger_live_drop_alert(self, latest_added: TradeListing | None) -> None:
        """Yeni ilan düştüğünde 3sn ses, yanıp sönen kehribar uyarı ve görev çubuğu bildirimi başlatır."""
        if self._sound_enabled:
            play_live_drop_alert(enabled=True, duration_s=3.0)
        if not self._alert_pulse_timer.isActive():
            self._alert_pulse_on = True
            self._alert_pulse_timer.start()
        if not self.isVisible() or not self.isActiveWindow():
            if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
                flash_window_taskbar(int(self.winId()), start=True, count=0, until_focus=True)
                self._alert_taskbar_active = True
        self._apply_alert_pulse_styles()
        self.drop_alert_triggered.emit(latest_added, self.total_unread_count())

    def _on_alert_pulse_tick(self) -> None:
        if self.total_unread_count() <= 0:
            self.stop_drop_alert_feedback(stop_audio=False, stop_flash=True)
            return
        self._alert_pulse_on = not self._alert_pulse_on
        self._apply_alert_pulse_styles()

    def _apply_alert_pulse_styles(self) -> None:
        total_unread = self.total_unread_count()
        pulse = self._alert_pulse_on and total_unread > 0

        if self.quick_snipe_bar.isVisible() or self._latest_snipe_listing is not None:
            if total_unread > 0:
                if pulse:
                    self.quick_snipe_bar.setStyleSheet(
                        "QFrame#QuickSnipeBar { background: #4A2508; border: 1.5px solid #FFE29A; border-radius: 7px; }"
                    )
                else:
                    self.quick_snipe_bar.setStyleSheet(
                        "QFrame#QuickSnipeBar { background: #2D1A0B; border: 1.5px solid #FF9F1C; border-radius: 7px; }"
                    )
            else:
                self.quick_snipe_bar.setStyleSheet(
                    "QFrame#QuickSnipeBar { background: #181E2B; border: 1px solid #4A556E; border-radius: 7px; }"
                )

        for sess in self._watches.values():
            if sess.card_frame is None:
                continue
            has_unread = sess.unread_count > 0
            active = self._is_watch_active(sess)
            if has_unread:
                if pulse:
                    sess.card_frame.setStyleSheet(
                        "QFrame#WatchCard { background: #2E1F10; border: 1.5px solid #FFE29A; border-radius: 7px; }"
                    )
                    if sess.unread_btn is not None:
                        sess.unread_btn.setStyleSheet(
                            "QPushButton { background: #FF8C1A; border: 1px solid #FFF5C0; border-radius: 9px; "
                            "color: #140A02; font-size: 10px; font-weight: 800; padding: 1px 7px; }"
                            "QPushButton:hover { background: #FFA742; }"
                        )
                else:
                    sess.card_frame.setStyleSheet(
                        "QFrame#WatchCard { background: #1F160E; border: 1.5px solid #D97706; border-radius: 7px; }"
                    )
                    if sess.unread_btn is not None:
                        sess.unread_btn.setStyleSheet(
                            "QPushButton { background: #7A2E0E; border: 1px solid #FF9F1C; border-radius: 9px; "
                            "color: #FFE9A8; font-size: 10px; font-weight: 800; padding: 1px 7px; }"
                            "QPushButton:hover { background: #963B14; }"
                        )
            else:
                border_col = "#2D6E52" if active else "#2C3448"
                sess.card_frame.setStyleSheet(
                    f"QFrame#WatchCard {{ background: #141822; border: 1px solid {border_col}; border-radius: 7px; }}"
                )
                if sess.unread_btn is not None:
                    sess.unread_btn.setStyleSheet(
                        "QPushButton { background: #163A28; border: 1px solid #6EE7A8; border-radius: 9px; "
                        "color: #A7F3D0; font-size: 10px; font-weight: 800; padding: 1px 7px; }"
                        "QPushButton:hover { background: #1E4E36; }"
                    )

    def mark_all_read(self) -> None:
        """Tüm takiplerdeki okunmamış sayaçlarını sıfırlar ve uyarıyı susturur."""
        for sess in self._watches.values():
            if sess.unread_count > 0 or sess.unread_ids:
                sess.unread_count = 0
                sess.unread_ids.clear()
                self._refresh_watch_header(sess)
        self.stop_drop_alert_feedback()
        self._sync_global_state()

    def clear_feed(self) -> None:
        for sess in self._watches.values():
            sess.listings.clear()
            sess.listing_ids.clear()
            sess.sold_ids.clear()
            sess.expired_ids.clear()
            sess.dismissed_ids.clear()
            sess.unread_ids.clear()
            sess.unread_count = 0
            self._render_watch_feed(sess)
            self._refresh_watch_header(sess)
        self.stop_drop_alert_feedback()
        self._sync_global_state()

    def show_action_feedback(self, message: str, kind: str = "info") -> None:
        colors = {"success": "#6EE7A8", "warning": "#F3CA63", "error": "#F48B8B"}
        col = colors.get(kind, "#CFD6E6")
        self.action_lbl.setStyleSheet(f"color:{col};font-size:11px;font-weight:600;background:transparent;")
        self.action_lbl.setText(message)

    def show_error_banner(self, message: str, *, show_settings: bool = False) -> None:
        self._show_banner(message, kind="error", show_settings=show_settings)

    def retranslate_ui(self) -> None:
        self._update_window_title("")
        self.clear_btn.setText(t("live.btn.clear"))
        self.browser_btn.setText(t("live.btn.browser"))
        self.settings_btn.setText(t("live.btn.settings"))
        self.empty_state_lbl.setText(
            _tr(
                "live.empty_watches",
                "Henüz aktif canlı takip yok. Yukarıdan filtre girip '⚡ Canlı Aramayı Başlat' deyin.",
            )
        )
        self.quick_snipe_ho_btn.setText(_tr("live.snipe.hideout", "Hideout"))

        self.flt_name_edit.setPlaceholderText(t("live.flt.name_ph"))
        if self.flt_cat_combo.count() > 0:
            self.flt_cat_combo.setItemText(0, t("live.flt.cat_all"))
        rar_keys = [
            "live.flt.rarity_all",
            "live.flt.rarity_unique",
            "live.flt.rarity_rare",
            "live.flt.rarity_magic",
            "live.flt.rarity_normal",
            "live.flt.rarity_nonunique",
        ]
        for idx, rk in enumerate(rar_keys):
            if idx < self.flt_rarity_combo.count():
                self.flt_rarity_combo.setItemText(idx, t(rk))

        self.flt_max_price_lbl.setText(t("live.flt.price_lbl"))
        self.flt_min_price_spin.setToolTip(t("live.flt.min_price_tip"))
        self.flt_max_price_spin.setToolTip(t("live.flt.max_price_tip"))
        self.flt_ilvl_lbl.setText(t("live.flt.ilvl_min"))
        self.flt_req_lvl_lbl.setText(t("live.flt.req_lvl_max"))
        self.flt_dps_lbl.setText(t("live.flt.dps_min"))
        self.flt_instant_chk.setText(t("live.flt.instant"))
        self.flt_hide_over_chk.setText(t("live.flt.hide_over"))
        self.flt_hide_over_chk.setToolTip(t("live.flt.hide_over_tip"))
        self.flt_add_stat_btn.setText(t("live.flt.add_stat"))
        self.flt_clear_btn.setText(t("live.flt.clear_flt"))
        self.flt_apply_btn.setText(t("live.flt.apply"))
        if hasattr(self, "check_expiry_btn"):
            self.check_expiry_btn.setText(t("live.btn.check_expiry"))
            self.check_expiry_btn.setToolTip(t("live.btn.check_expiry_tip"))
        if hasattr(self, "clear_expired_btn"):
            self.clear_expired_btn.setToolTip(t("live.btn.clear_expired_all_tip"))
        for row in self._stat_rows:
            row.retranslate()

        self._apply_table_headers(self._empty_feed_table)
        for sess in self._watches.values():
            if sess.table is not None:
                self._apply_table_headers(sess.table)
            if sess.payload:
                sess.conditions = format_payload_conditions(sess.payload, stat_labels=self._stat_label_map)
            self._refresh_watch_header(sess)
            self._render_watch_feed(sess)

        self._apply_toggle_button_styles()
        self._sync_global_state()

    # --- Internal Toggle Button Styling ---

    def _apply_toggle_button_styles(self) -> None:
        on_txt = _tr("live.toggle.on", "AÇIK")
        off_txt = _tr("live.toggle.off", "KAPALI")

        # Filter Studio button — Blue active / Slate inactive
        flt_on = self.filter_toggle_btn.isChecked()
        self.filter_toggle_btn.setText(f"{'●' if flt_on else '○'} {t('live.flt.toggle')}")
        self.filter_toggle_btn.setToolTip(f"{t('live.flt.toggle')}: {on_txt if flt_on else off_txt}")
        if flt_on:
            self.filter_toggle_btn.setStyleSheet(
                "QPushButton { background: #1C2A42; border: 1.5px solid #8AB4F8; border-radius: 5px; "
                "color: #D2E3FC; font-size: 11px; font-weight: 700; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #AECBFA; background: #233554; }"
            )
        else:
            self.filter_toggle_btn.setStyleSheet(
                "QPushButton { background: #141821; border: 1px solid #30384A; border-radius: 5px; "
                "color: #6E788E; font-size: 11px; font-weight: 500; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #4A5670; color: #A6B0C6; }"
            )

        # Pin button — Gold active / Slate inactive
        pin_on = self.pin_btn.isChecked()
        self.pin_btn.setText(f"{'●' if pin_on else '○'} {t('live.btn.pin')}")
        self.pin_btn.setToolTip(f"{t('live.btn.pin')}: {on_txt if pin_on else off_txt}")
        if pin_on:
            self.pin_btn.setStyleSheet(
                "QPushButton { background: #3D3014; border: 1.5px solid #F3CA63; border-radius: 5px; "
                "color: #FFE394; font-size: 11px; font-weight: 700; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #FFF0BF; background: #4B3B18; }"
            )
        else:
            self.pin_btn.setStyleSheet(
                "QPushButton { background: #141821; border: 1px solid #30384A; border-radius: 5px; "
                "color: #6E788E; font-size: 11px; font-weight: 500; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #4A5670; color: #A6B0C6; }"
            )

        # Sound button — Emerald active / Slate inactive
        snd_on = self.sound_btn.isChecked()
        self.sound_btn.setText(f"{'●' if snd_on else '○'} {t('live.btn.sound')}")
        self.sound_btn.setToolTip(
            t("live.alert.sound_tip", state=(on_txt if snd_on else off_txt))
        )
        if snd_on:
            self.sound_btn.setStyleSheet(
                "QPushButton { background: #123326; border: 1.5px solid #6EE7A8; border-radius: 5px; "
                "color: #A7F3D0; font-size: 11px; font-weight: 700; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #BBF7D0; background: #184433; }"
            )
        else:
            self.sound_btn.setStyleSheet(
                "QPushButton { background: #141821; border: 1px solid #30384A; border-radius: 5px; "
                "color: #6E788E; font-size: 11px; font-weight: 500; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #4A5670; color: #A6B0C6; }"
            )

        # Fallback Poll button — Cyan active / Slate inactive
        poll_on = self.poll_btn.isChecked()
        poll_lbl = _tr("live.btn.poll", "Yedek Kontrol")
        self.poll_btn.setText(f"{'●' if poll_on else '○'} {poll_lbl}")
        self.poll_btn.setToolTip(
            _tr(
                "live.btn.poll_tip",
                "Akıllı Yedek Kontrol (hız limiti dostu): WebSocket koptuğunda veya yanıt vermediğinde otomatik HTTP kontrolü yapar; WebSocket bağlıyken gereksiz API isteği atmaz ({state})",
                state=(on_txt if poll_on else off_txt),
            )
        )
        if poll_on:
            self.poll_btn.setStyleSheet(
                "QPushButton { background: #122A33; border: 1.5px solid #6CE5FF; border-radius: 5px; "
                "color: #BCEFFF; font-size: 11px; font-weight: 700; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #E0F9FF; background: #173642; }"
            )
        else:
            self.poll_btn.setStyleSheet(
                "QPushButton { background: #141821; border: 1px solid #30384A; border-radius: 5px; "
                "color: #6E788E; font-size: 11px; font-weight: 500; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #4A5670; color: #A6B0C6; }"
            )

    # --- Internal Filter Studio helpers ---

    def _current_catalog_entries(self) -> list[dict[str, Any]]:
        if self._matcher is None or not hasattr(self._matcher, "catalog_entries_for_class"):
            return []
        cls = str(self.flt_cat_combo.currentData() or "")
        return self._matcher.catalog_entries_for_class(cls)

    def _on_filter_class_changed(self, _idx: int) -> None:
        entries = self._current_catalog_entries()
        for row in self._stat_rows:
            row.set_entries(entries)
        self._refresh_studio_helpers()

    def _on_item_suggestion_picked(self, sug: ItemSuggestion) -> None:
        if sug.item_class:
            idx = self.flt_cat_combo.findData(sug.item_class)
            if idx >= 0:
                self.flt_cat_combo.blockSignals(True)
                self.flt_cat_combo.setCurrentIndex(idx)
                self.flt_cat_combo.blockSignals(False)
        if sug.kind == "unique":
            u_idx = self.flt_rarity_combo.findData("unique")
            if u_idx >= 0:
                self.flt_rarity_combo.blockSignals(True)
                self.flt_rarity_combo.setCurrentIndex(u_idx)
                self.flt_rarity_combo.blockSignals(False)
        entries = self._current_catalog_entries()
        for row in self._stat_rows:
            row.set_entries(entries)
        self._pending_typo_suggestion = None
        if hasattr(self, "typo_fix_btn"):
            self.typo_fix_btn.hide()
        self._hide_banner()
        self._refresh_studio_helpers()

    def _on_smart_chip_clicked(self, chip: SmartPresetChip) -> None:
        if chip.kind == "corrupt":
            self.corrupt_toggle.set_corrupt_state(chip.corrupt_opt)
        elif chip.kind == "ilvl" and chip.min_val is not None:
            self.flt_ilvl_spin.setValue(int(chip.min_val))
        elif chip.kind == "quality" and chip.min_val is not None:
            tf_extra = dict(self._preserved_filters.get("type_filters") or {})
            tf_extra["quality"] = {"min": int(chip.min_val)}
            self._preserved_filters["type_filters"] = tf_extra
        elif chip.kind == "sockets" and chip.min_val is not None:
            ef_extra = dict(self._preserved_filters.get("equipment_filters") or {})
            ef_extra["rune_sockets"] = {"min": int(chip.min_val)}
            self._preserved_filters["equipment_filters"] = ef_extra
        elif chip.kind == "equipment":
            if chip.filter_kind == "dps" and chip.min_val is not None:
                self.flt_dps_spin.setValue(float(chip.min_val))
            elif chip.filter_kind:
                ef_extra = dict(self._preserved_filters.get("equipment_filters") or {})
                ef_extra[chip.filter_kind] = {"min": float(chip.min_val or 0)}
                self._preserved_filters["equipment_filters"] = ef_extra
        elif chip.stat_id:
            for existing in self._stat_rows:
                spec = existing.to_spec()
                if spec is not None and spec.stat_id == chip.stat_id:
                    existing.min_spin.setFocus()
                    return
            self._add_stat_row(stat_id=chip.stat_id, min_val=chip.min_val, max_val=chip.max_val)
        self._refresh_query_preview()

    def _on_apply_typo_fix(self) -> None:
        sug = self._pending_typo_suggestion
        if sug is None:
            return
        self.flt_name_edit.setText(sug.query_text)
        self._on_item_suggestion_picked(sug)
        self._on_apply_filters_clicked()

    def _refresh_studio_helpers(self) -> None:
        cls = str(self.flt_cat_combo.currentData() or "")
        rar = str(self.flt_rarity_combo.currentData() or "any")
        raw_name = self.flt_name_edit.text().strip()
        if hasattr(self, "flt_name_edit"):
            self.flt_name_edit.set_scope(cls, rar)
        if hasattr(self, "smart_chips_bar"):
            self.smart_chips_bar.update_context(cls, rar, raw_name)
        self._refresh_query_preview()

    def _refresh_query_preview(self) -> None:
        if not hasattr(self, "query_preview_pill"):
            return
        raw_name = self.flt_name_edit.text().strip()
        if raw_name and not self.flt_name_edit.is_known_name(raw_name):
            typo = self.flt_name_edit.best_typo_match(raw_name)
            if typo is not None:
                msg = _tr(
                    "studio.typo.preview",
                    "⚠ '{typed}' katalogda yok — Bunu mu demek istediniz: {sug}?",
                    typed=raw_name,
                    sug=typo.display,
                )
                self.query_preview_pill.set_summary(msg, warn=True)
                return
        payload = self.build_current_payload()
        conds = format_payload_conditions(payload, stat_labels=self._stat_label_map)
        summary = format_human_query_summary(
            payload,
            conditions=conds,
            corrupt_state=self.corrupt_toggle.corrupt_state(),
        )
        prefix = _tr("studio.preview.prefix", "Aranacak:")
        if summary:
            self.query_preview_pill.set_summary(f"{prefix} {summary}", warn=False)
        else:
            self.query_preview_pill.set_summary(
                _tr("studio.preview.empty", "Aranacak: Tüm eşyalar (filtre ekleyin veya eşya adı yazın)"),
                warn=False,
            )

    def _add_stat_row(
        self,
        *,
        stat_id: str = "",
        min_val: float | None = None,
        max_val: float | None = None,
        option_id: int | None = None,
        option_text: str = "",
    ) -> _LiveStatFilterRow:
        row = _LiveStatFilterRow(
            self._current_catalog_entries(),
            stat_id=stat_id,
            min_val=min_val,
            max_val=max_val,
            option_id=option_id,
            option_text=option_text,
            parent=self.filter_card,
        )
        row.removed.connect(self._remove_stat_row)
        row.changed.connect(self._refresh_query_preview)
        self._stat_rows.append(row)
        self.stat_rows_lay.addWidget(row)
        self._refresh_query_preview()
        return row

    def _remove_stat_row(self, row: _LiveStatFilterRow) -> None:
        if row in self._stat_rows:
            self._stat_rows.remove(row)
        self.stat_rows_lay.removeWidget(row)
        row.hide()
        row.setParent(None)
        row.deleteLater()
        self._refresh_query_preview()

    def _sync_cap_exalted(self) -> None:
        min_p = float(self.flt_min_price_spin.value())
        max_p = float(self.flt_max_price_spin.value())
        cur = str(self.flt_currency_combo.currentData() or "exalted")
        self._min_exalted = _convert_price_to_exalted(min_p, cur, self._rates) if min_p > 0 else 0.0
        self._cap_exalted = _convert_price_to_exalted(max_p, cur, self._rates) if max_p > 0 else 0.0
        self._hide_above_cap = self.flt_hide_over_chk.isChecked()

    def _on_filter_toggle(self, checked: bool) -> None:
        self.filter_card.setVisible(checked)
        self._apply_toggle_button_styles()

    def _on_apply_filters_clicked(self) -> None:
        raw_name = strip_suggestion_suffix(self.flt_name_edit.text())
        if raw_name != self.flt_name_edit.text().strip():
            self.flt_name_edit.blockSignals(True)
            self.flt_name_edit.setText(raw_name)
            self.flt_name_edit.blockSignals(False)
        if raw_name and not self.flt_name_edit.is_known_name(raw_name):
            typo = self.flt_name_edit.best_typo_match(raw_name)
            if typo is not None:
                self._pending_typo_suggestion = typo
                self._show_banner(
                    _tr(
                        "studio.typo.banner",
                        "'{typed}' katalogda bulunamadı. Yanlış yazılmış olabilir — önerilen eşya: {sug}",
                        typed=raw_name,
                        sug=typo.display,
                    ),
                    kind="warning",
                    show_settings=False,
                )
                self.typo_fix_btn.setText(
                    _tr("studio.typo.fix_btn", "Seç ve Ara: {name}", name=typo.name)
                )
                self.typo_fix_btn.show()
                return
        self._pending_typo_suggestion = None
        if hasattr(self, "typo_fix_btn"):
            self.typo_fix_btn.hide()
        self._sync_cap_exalted()
        payload = self.build_current_payload()
        self._query_payload = payload
        self.search_requested.emit(payload)

    # --- Internal Watch Card Construction & Rendering ---

    def _create_feed_table(self) -> QTableWidget:
        tbl = QTableWidget(0, 5)
        tbl.setAlternatingRowColors(True)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tbl.setShowGrid(True)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(_ROW_HEIGHT_PX)
        tbl.setStyleSheet(
            "QTableWidget { background: #10141D; alternate-background-color: #141925; "
            "border: 1px solid #262E40; border-radius: 5px; font-size: 11px; }"
            "QHeaderView::section { background: #171C28; color: #9DA7BE; font-size: 10px; "
            "font-weight: 700; padding: 3px 6px; border: none; border-bottom: 1px solid #2A3347; }"
        )
        hh = tbl.horizontalHeader()
        hh.setMinimumSectionSize(52)
        hh.setSectionResizeMode(_COL_TIME, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(_COL_ITEM, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(_COL_PRICE, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(_COL_SELLER, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(_COL_ACT, QHeaderView.ResizeMode.Fixed)
        tbl.setColumnWidth(_COL_ACT, 184)
        self._apply_table_headers(tbl)
        return tbl

    def _apply_table_headers(self, tbl: QTableWidget) -> None:
        tbl.setHorizontalHeaderLabels(
            [
                t("live.col.time"),
                t("live.col.item"),
                t("live.col.price"),
                t("live.col.seller"),
                t("live.col.act"),
            ]
        )

    def _build_watch_card(self, sess: LiveWatchSession) -> None:
        card = QFrame()
        card.setObjectName("WatchCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(10, 7, 10, 7)
        card_lay.setSpacing(6)

        # Header row
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)

        collapse_btn = QPushButton("▼" if sess.expanded else "▸")
        collapse_btn.setFixedSize(22, 22)
        collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        collapse_btn.setStyleSheet(
            "QPushButton { background: #191F2E; border: 1px solid #30394E; border-radius: 4px; "
            "color: #CFD6E6; font-size: 10px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { border-color: #F3CA63; color: #F3CA63; }"
        )
        collapse_btn.clicked.connect(lambda _c=False, wid=sess.watch_id: self._toggle_watch_expanded(wid))
        hdr.addWidget(collapse_btn)

        status_lbl = QLabel()
        hdr.addWidget(status_lbl)

        label_lbl = QLabel()
        label_lbl.setStyleSheet("color:#F5E2B8;font-size:12px;font-weight:700;background:transparent;")
        hdr.addWidget(label_lbl)

        chips_lay = QHBoxLayout()
        chips_lay.setContentsMargins(2, 0, 2, 0)
        chips_lay.setSpacing(4)
        hdr.addLayout(chips_lay)

        unread_btn = QPushButton()
        unread_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        unread_btn.setToolTip(_tr("live.watch.mark_read_tip", "Okundu olarak işaretle"))
        unread_btn.setStyleSheet(
            "QPushButton { background: #163A28; border: 1px solid #6EE7A8; border-radius: 9px; "
            "color: #A7F3D0; font-size: 10px; font-weight: 800; padding: 1px 7px; }"
            "QPushButton:hover { background: #1E4E36; }"
        )
        unread_btn.clicked.connect(lambda _c=False, wid=sess.watch_id: self._mark_watch_read(wid))
        unread_btn.hide()
        hdr.addWidget(unread_btn)

        hdr.addStretch(1)

        clear_expired_btn = QPushButton()
        clear_expired_btn.setFixedHeight(23)
        clear_expired_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_expired_btn.setStyleSheet(
            "QPushButton { background: #261A1E; border: 1px solid #6E3A42; border-radius: 4px; "
            "color: #F4A3A3; font-size: 10px; font-weight: 600; padding: 0 7px; }"
            "QPushButton:hover { border-color: #F46060; color: #FFE0E0; background: #362027; }"
        )
        clear_expired_btn.clicked.connect(
            lambda _c=False, wid=sess.watch_id: self.remove_expired_listings(watch_id=wid)
        )
        clear_expired_btn.hide()
        hdr.addWidget(clear_expired_btn)

        check_btn = QPushButton("↻")
        check_btn.setFixedSize(26, 23)
        check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        check_btn.setToolTip(_tr("live.watch.check_tip", "En yeni ilanları şimdi kontrol et (HTTP yedek kontrol)"))
        check_btn.setStyleSheet(
            "QPushButton { background: #14242E; border: 1px solid #2E6478; border-radius: 4px; "
            "color: #88E3FF; font-size: 13px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { border-color: #6CE5FF; color: #FFFFFF; background: #1B3340; }"
            "QPushButton:disabled { color: #5C657A; border-color: #343C4F; }"
        )
        check_btn.clicked.connect(lambda _c=False, wid=sess.watch_id: self.trigger_watch_poll(wid, force_show=True))
        hdr.addWidget(check_btn)

        toggle_btn = QPushButton()
        toggle_btn.setFixedSize(28, 23)
        toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle_btn.setStyleSheet(
            "QPushButton { background: #1A2030; border: 1px solid #39445C; border-radius: 4px; "
            "color: #E5EAF4; font-size: 12px; font-weight: 700; padding: 0 0 1px 0; }"
            "QPushButton:hover { border-color: #6EE7A8; color: #6EE7A8; }"
        )
        toggle_btn.clicked.connect(lambda _c=False, wid=sess.watch_id: self.toggle_watch(wid))
        hdr.addWidget(toggle_btn)

        trade_btn = QPushButton("Trade ↗")
        trade_btn.setFixedHeight(23)
        trade_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        trade_btn.setStyleSheet(
            "QPushButton { background: #1E2433; border: 1px solid #4A556E; border-radius: 4px; "
            "color: #E5EAF4; font-size: 10px; font-weight: 600; padding: 0 7px; }"
            "QPushButton:hover { border-color: #F3CA63; color: #F3CA63; }"
        )
        trade_btn.clicked.connect(lambda _c=False, wid=sess.watch_id: self._open_watch_url(wid))
        hdr.addWidget(trade_btn)

        edit_btn = QPushButton(_tr("live.watch.edit", "Düzenle"))
        edit_btn.setFixedHeight(23)
        edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_btn.setStyleSheet(
            "QPushButton { background: #1C2435; border: 1px solid #3C4966; border-radius: 4px; "
            "color: #B9C8E8; font-size: 10px; font-weight: 600; padding: 0 7px; }"
            "QPushButton:hover { border-color: #8AB4F8; color: #E2ECFF; }"
        )
        edit_btn.clicked.connect(lambda _c=False, wid=sess.watch_id: self._edit_watch(wid))
        hdr.addWidget(edit_btn)

        rm_btn = QPushButton("×")
        rm_btn.setFixedSize(24, 23)
        rm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rm_btn.setToolTip(_tr("live.watch.remove_tip", "Bu takibi kaldır"))
        rm_btn.setStyleSheet(
            "QPushButton { background: #231920; border: 1px solid #59333A; border-radius: 4px; "
            "color: #F48B8B; font-size: 13px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { border-color: #F46060; color: #FFD0D0; }"
        )
        rm_btn.clicked.connect(lambda _c=False, wid=sess.watch_id: self.remove_watch(wid))
        hdr.addWidget(rm_btn)

        card_lay.addLayout(hdr)

        # Collapsible body with diagnostic line + waiting label + embedded feed table
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 2, 0, 0)
        body_lay.setSpacing(4)

        diag_lbl = QLabel("")
        diag_lbl.setStyleSheet("color:#7D88A1;font-size:10px;padding:0px 8px;background:transparent;")
        body_lay.addWidget(diag_lbl)

        waiting_lbl = QLabel(_tr("live.watch.waiting", "Yeni ilan bekleniyor..."))
        waiting_lbl.setStyleSheet("color:#6E788E;font-size:11px;font-style:italic;padding:2px 8px 4px 8px;background:transparent;")
        body_lay.addWidget(waiting_lbl)

        table = self._create_feed_table()
        table.hide()
        body_lay.addWidget(table)

        card_lay.addWidget(body)

        sess.card_frame = card
        sess.collapse_btn = collapse_btn
        sess.status_lbl = status_lbl
        sess.label_lbl = label_lbl
        sess.chips_lay = chips_lay
        sess.unread_btn = unread_btn
        sess.clear_expired_btn = clear_expired_btn
        sess.check_btn = check_btn
        sess.toggle_btn = toggle_btn
        sess.trade_btn = trade_btn
        sess.edit_btn = edit_btn
        sess.remove_btn = rm_btn
        sess.body_frame = body
        sess.diag_lbl = diag_lbl
        sess.waiting_lbl = waiting_lbl
        sess.table = table

        # En yeni eklenen takip kartını en üste yerleştir (stretch'ten önce)
        self.watch_list_lay.insertWidget(0, card)
        self._refresh_watch_header(sess)
        self._render_watch_feed(sess)

    def _refresh_watch_header(self, sess: LiveWatchSession) -> None:
        if sess.card_frame is None:
            return
        active = self._is_watch_active(sess)
        has_unread = sess.unread_count > 0
        if has_unread:
            if self._alert_pulse_on:
                border_col, bg_col = "#FFE29A", "#2E1F10"
            else:
                border_col, bg_col = "#D97706", "#1F160E"
            sess.card_frame.setStyleSheet(
                f"QFrame#WatchCard {{ background: {bg_col}; border: 1.5px solid {border_col}; border-radius: 7px; }}"
            )
        else:
            border_col = "#2D6E52" if active else "#2C3448"
            sess.card_frame.setStyleSheet(
                f"QFrame#WatchCard {{ background: #141822; border: 1px solid {border_col}; border-radius: 7px; }}"
            )

        if sess.collapse_btn is not None:
            sess.collapse_btn.setText("▼" if sess.expanded else "▸")
        if sess.body_frame is not None:
            sess.body_frame.setVisible(sess.expanded)

        st_txt = sess.status_text or t("live.status.stopped")
        st_col = sess.status_color or "#8E97AD"
        if sess.status_lbl is not None:
            sess.status_lbl.setText(st_txt)
            sess.status_lbl.setStyleSheet(
                f"background:#10141D;border:1px solid {st_col};border-radius:9px;"
                f"color:{st_col};font-size:9px;font-weight:800;padding:2px 7px;"
            )

        if sess.label_lbl is not None:
            sess.label_lbl.setText(sess.label or sess.query_id or sess.league or "Live Watch")
            sess.label_lbl.setToolTip(f"{sess.league} · {sess.query_id}\n{sess.live_url}".strip())

        if sess.chips_lay is not None:
            _clear_layout_widgets(sess.chips_lay)
            visible_chips = sess.conditions[:6]
            overflow = sess.conditions[6:]
            for ch_txt in visible_chips:
                chip = QLabel(ch_txt)
                chip.setStyleSheet(
                    "background:#1C2232;border:1px solid #30394E;border-radius:8px;"
                    "color:#BAC4D8;font-size:9px;font-weight:600;padding:1px 6px;"
                )
                sess.chips_lay.addWidget(chip)
            if overflow:
                more = QLabel(f"+{len(overflow)}")
                more.setToolTip(" · ".join(overflow))
                more.setStyleSheet(
                    "background:#1C2232;border:1px solid #3F4B66;border-radius:8px;"
                    "color:#9DA7BE;font-size:9px;font-weight:700;padding:1px 5px;"
                )
                sess.chips_lay.addWidget(more)

        if sess.unread_btn is not None:
            if has_unread:
                sess.unread_btn.setText(_tr("live.watch.unread", "+{count} Yeni", count=sess.unread_count))
                if self._alert_pulse_on:
                    sess.unread_btn.setStyleSheet(
                        "QPushButton { background: #FF8C1A; border: 1px solid #FFF5C0; border-radius: 9px; "
                        "color: #140A02; font-size: 10px; font-weight: 800; padding: 1px 7px; }"
                        "QPushButton:hover { background: #FFA742; }"
                    )
                else:
                    sess.unread_btn.setStyleSheet(
                        "QPushButton { background: #7A2E0E; border: 1px solid #FF9F1C; border-radius: 9px; "
                        "color: #FFE9A8; font-size: 10px; font-weight: 800; padding: 1px 7px; }"
                        "QPushButton:hover { background: #963B14; }"
                    )
                sess.unread_btn.show()
            else:
                sess.unread_btn.hide()

        if sess.clear_expired_btn is not None:
            passive_cnt = self._passive_count(sess)
            if passive_cnt > 0:
                sess.clear_expired_btn.setText(t("live.watch.clear_expired", count=passive_cnt))
                sess.clear_expired_btn.setToolTip(t("live.watch.clear_expired_tip"))
                sess.clear_expired_btn.show()
            else:
                sess.clear_expired_btn.hide()

        if sess.check_btn is not None:
            can_check = (not sess.poll_in_flight and not sess.expiry_check_in_flight) and (
                isinstance(sess.payload, dict) or bool(self._active_listing_ids(sess))
            )
            sess.check_btn.setEnabled(can_check)
            sess.check_btn.setToolTip(_tr("live.watch.check_tip", "En yeni ilanları şimdi kontrol et (HTTP yedek kontrol)"))
        if sess.toggle_btn is not None:
            if sess.registering:
                sess.toggle_btn.setText("…")
                sess.toggle_btn.setEnabled(False)
                sess.toggle_btn.setStyleSheet(
                    "QPushButton { background: #1A2030; border: 1px solid #8A7643; border-radius: 4px; "
                    "color: #F3CA63; font-size: 12px; font-weight: 700; padding: 0 0 1px 0; }"
                )
                sess.toggle_btn.setToolTip(t("live.status.connecting"))
            else:
                sess.toggle_btn.setEnabled(True)
                sess.toggle_btn.setText("⏸" if active else "▶")
                if active:
                    sess.toggle_btn.setStyleSheet(
                        "QPushButton { background: #1A2030; border: 1px solid #39445C; border-radius: 4px; "
                        "color: #E5EAF4; font-size: 12px; font-weight: 700; padding: 0 0 1px 0; }"
                        "QPushButton:hover { border-color: #F3CA63; color: #F3CA63; }"
                    )
                else:
                    sess.toggle_btn.setStyleSheet(
                        "QPushButton { background: #142B22; border: 1px solid #3E8E68; border-radius: 4px; "
                        "color: #6EE7A8; font-size: 12px; font-weight: 700; padding: 0 0 1px 0; }"
                        "QPushButton:hover { border-color: #86EFAC; color: #D1FAE5; background: #1A3A2D; }"
                    )
                sess.toggle_btn.setToolTip(
                    _tr("live.watch.pause_tip", "Bu takibi duraklat")
                    if active
                    else _tr("live.watch.resume_tip", "Bu takibi sürdür")
                )
        if sess.edit_btn is not None:
            sess.edit_btn.setText(_tr("live.watch.edit", "Düzenle"))
        if sess.remove_btn is not None:
            sess.remove_btn.setToolTip(_tr("live.watch.remove_tip", "Bu takibi kaldır"))
        if sess.waiting_lbl is not None:
            sess.waiting_lbl.setText(
                _tr("live.watch.waiting", "Yeni ilan bekleniyor...")
                if active
                else _tr("live.watch.waiting_stopped", "Durduruldu — başlatmak için ▶ butonuna basın")
            )
        if sess.diag_lbl is not None:
            parts: list[str] = []
            if sess.auth_ok:
                parts.append(_tr("live.diag.auth_ok", "WS: doğrulandı ✓"))
            elif sess.connected:
                parts.append(_tr("live.diag.auth_wait", "WS: doğrulama bekleniyor…"))
            elif sess.reconnect_timer is not None and sess.reconnect_timer.isActive():
                parts.append(
                    _tr(
                        "live.diag.reconnecting",
                        "WS: {sec}sn sonra yeniden bağlanacak ({attempt}/{max_attempts})",
                        sec=max(1, sess.reconnect_next_sec or 1),
                        attempt=max(1, sess.reconnect_attempts),
                        max_attempts=max(1, sess.reconnect_max_attempts or len(_WS_RECONNECT_DELAYS_MS)),
                    )
                )
            elif active:
                parts.append(_tr("live.diag.connecting", "WS: bağlanıyor…"))
            else:
                parts.append(_tr("live.diag.offline", "WS: kapalı"))
            parts.append(f"ID: {sess.ws_ids_received}")
            if sess.last_ws_event:
                parts.append(sess.last_ws_event)
            if sess.poll_in_flight or sess.expiry_check_in_flight:
                parts.append(_tr("live.diag.polling", "Kontrol ediliyor…"))
            elif sess.last_poll_time:
                tot_txt = f" · {sess.poll_total}" if sess.poll_total is not None else ""
                parts.append(_tr("live.diag.last_poll", "Yedek: {ts}{tot}", ts=sess.last_poll_time, tot=tot_txt))
            if sess.last_fetch_error:
                parts.append(f"⚠ {sess.last_fetch_error}")
                sess.diag_lbl.setStyleSheet("color:#F48B8B;font-size:10px;padding:0px 8px;background:transparent;")
            elif sess.last_ws_error:
                parts.append(f"⚠ {sess.last_ws_error}")
                color = "#F3CA63" if sess.ws_error_is_retry else "#F48B8B"
                sess.diag_lbl.setStyleSheet(f"color:{color};font-size:10px;padding:0px 8px;background:transparent;")
            elif sess.poll_error:
                parts.append(f"⚠ {sess.poll_error}")
                sess.diag_lbl.setStyleSheet("color:#F3CA63;font-size:10px;padding:0px 8px;background:transparent;")
            else:
                sess.diag_lbl.setStyleSheet("color:#7D88A1;font-size:10px;padding:0px 8px;background:transparent;")
            sess.diag_lbl.setText("  ·  ".join(parts))

    def _cleanup_table_widgets(self, tbl: QTableWidget) -> None:
        for r in range(tbl.rowCount()):
            old_w = tbl.cellWidget(r, _COL_ACT)
            if old_w is not None:
                tbl.removeCellWidget(r, _COL_ACT)
                old_w.hide()
                old_w.setParent(None)
                old_w.deleteLater()

    def _render_watch_feed(self, sess: LiveWatchSession) -> None:
        tbl = sess.table
        if tbl is None:
            return
        self._cleanup_table_widgets(tbl)
        tbl.setRowCount(0)

        rows = sess.listings[:_MAX_WATCH_ROWS]
        if not rows:
            tbl.hide()
            if sess.waiting_lbl is not None:
                sess.waiting_lbl.show()
            return

        if sess.waiting_lbl is not None:
            sess.waiting_lbl.hide()
        tbl.setRowCount(len(rows))
        now_fallback = datetime.now().strftime("%H:%M:%S")
        passive_bg = QBrush(QColor("#0D1018"))
        passive_fg = QBrush(QColor("#646D82"))

        for row_idx, lst in enumerate(rows):
            is_sold = bool(lst.listing_id and lst.listing_id in sess.sold_ids)
            is_expired = bool(lst.listing_id and lst.listing_id in sess.expired_ids)
            is_passive = is_sold or is_expired
            is_deal = (
                (not is_passive)
                and sess.cap_exalted > 0
                and 0 < lst.exalted_value <= sess.cap_exalted
            )

            ts_txt = lst.age_text or now_fallback
            ts_item = QTableWidgetItem(ts_txt)
            ts_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            ts_item.setForeground(passive_fg if is_passive else QBrush(QColor("#A6B0C6")))
            if is_passive:
                ts_item.setBackground(passive_bg)
            tbl.setItem(row_idx, _COL_TIME, ts_item)

            title = lst.item_name or (lst.parsed_item.display_title if lst.parsed_item else "—")
            if is_sold:
                title = f"[{t('live.sold_tag')}] {title}"
            elif is_expired:
                title = f"[{t('live.expired_tag')}] {title}"
            elif is_deal:
                title = f"★ [{t('live.flt.deal_tag')}] {title}"
            item_cell = QTableWidgetItem(title)
            item_cell.setForeground(
                passive_fg if is_passive else QBrush(QColor("#6EE7A8" if is_deal else "#F0CF7F"))
            )
            if is_passive:
                item_cell.setBackground(passive_bg)
                it_font = item_cell.font()
                it_font.setStrikeOut(True)
                item_cell.setFont(it_font)

            tip_lines: list[str] = []
            if is_passive:
                tip_lines.append(t("live.passive_tip"))
            if lst.parsed_item is not None and lst.parsed_item.mods:
                tip_lines.append(title)
                if lst.item_level:
                    tip_lines.append(f"iLvl {lst.item_level}")
                if lst.gold_fee is not None:
                    tip_lines.append(f"Fee: {lst.gold_fee} Gold")
                tip_lines.extend(m.clean_text for m in lst.parsed_item.mods[:12] if m.clean_text)
            if tip_lines:
                item_cell.setToolTip("\n".join(tip_lines))
            tbl.setItem(row_idx, _COL_ITEM, item_cell)

            price_item = QTableWidgetItem(_format_listing_price(lst))
            price_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            price_item.setForeground(passive_fg if is_passive else QBrush(QColor("#6EE7A8")))
            if is_passive:
                price_item.setBackground(passive_bg)
                pr_font = price_item.font()
                pr_font.setStrikeOut(True)
                price_item.setFont(pr_font)
            tbl.setItem(row_idx, _COL_PRICE, price_item)

            seller_item = QTableWidgetItem(lst.seller or "—")
            seller_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            seller_item.setForeground(passive_fg if is_passive else QBrush(QColor("#CFD6E6")))
            if is_passive:
                seller_item.setBackground(passive_bg)
            tbl.setItem(row_idx, _COL_SELLER, seller_item)

            act_w = QWidget(tbl.viewport())
            act_lay = QHBoxLayout(act_w)
            act_lay.setContentsMargins(4, 2, 4, 2)
            act_lay.setSpacing(4)

            ho_btn = QPushButton("Hideout")
            ho_btn.setFixedHeight(22)
            ho_btn.setEnabled(not is_passive)
            ho_btn.setCursor(
                Qt.CursorShape.ArrowCursor if is_passive else Qt.CursorShape.PointingHandCursor
            )
            ho_btn.setStyleSheet(
                "QPushButton { background: #2B2414; border: 1px solid #8A6D2D; border-radius: 4px; "
                "color: #F3CA63; font-size: 10px; font-weight: 700; padding: 0 8px; }"
                "QPushButton:hover { border-color: #F3CA63; background: #3A2F19; }"
                "QPushButton:disabled { background: #161A24; color: #525B70; border: 1px solid #2A3142; }"
            )
            if is_passive:
                ho_btn.setToolTip(t("live.passive_tip"))
            ho_btn.clicked.connect(
                lambda _c=False, _lst=lst, _wid=sess.watch_id: self._emit_hideout(_wid, _lst)
            )
            act_lay.addWidget(ho_btn)

            tr_btn = QPushButton("Trade ↗")
            tr_btn.setFixedHeight(22)
            tr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            if is_passive:
                tr_btn.setStyleSheet(
                    "QPushButton { background: #151923; border: 1px solid #303747; border-radius: 4px; "
                    "color: #828BA0; font-size: 10px; font-weight: 600; padding: 0 7px; }"
                    "QPushButton:hover { border-color: #8A7643; color: #D8C082; }"
                )
            else:
                tr_btn.setStyleSheet(
                    "QPushButton { background: #1E2433; border: 1px solid #4A556E; border-radius: 4px; "
                    "color: #E5EAF4; font-size: 10px; font-weight: 600; padding: 0 7px; }"
                    "QPushButton:hover { border-color: #C8A24A; color: #F3CA63; }"
                )
            tr_btn.clicked.connect(
                lambda _c=False, _u=(lst.seller_url or sess.live_url): self.open_url_requested.emit(_u)
            )
            act_lay.addWidget(tr_btn)

            rm_row_btn = QPushButton("×")
            rm_row_btn.setFixedSize(22, 22)
            rm_row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            rm_row_btn.setToolTip(t("live.row.remove_tip"))
            if is_passive:
                rm_row_btn.setStyleSheet(
                    "QPushButton { background: #2A191F; border: 1px solid #7A3B45; border-radius: 4px; "
                    "color: #F4A3A3; font-size: 12px; font-weight: 700; padding: 0; }"
                    "QPushButton:hover { border-color: #F46060; color: #FFE0E0; background: #3D2029; }"
                )
            else:
                rm_row_btn.setStyleSheet(
                    "QPushButton { background: #1B1820; border: 1px solid #3D2E36; border-radius: 4px; "
                    "color: #B47E87; font-size: 12px; font-weight: 700; padding: 0; }"
                    "QPushButton:hover { border-color: #F46060; color: #FFD0D0; background: #2E1B22; }"
                )
            rm_row_btn.clicked.connect(
                lambda _c=False, _wid=sess.watch_id, _lid=lst.listing_id, _idx=row_idx: self.remove_listing(
                    _wid, _lid, _idx
                )
            )
            act_lay.addWidget(rm_row_btn)

            tbl.setCellWidget(row_idx, _COL_ACT, act_w)

        vis_rows = min(len(rows), _MAX_VISIBLE_TABLE_ROWS)
        tbl.setFixedHeight(_TABLE_HDR_HEIGHT_PX + vis_rows * _ROW_HEIGHT_PX + 8)
        tbl.show()

    def _toggle_watch_expanded(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        sess.expanded = not sess.expanded
        self._refresh_watch_header(sess)
        if not self._suppress_watch_persist:
            self.watches_changed.emit()

    def _mark_watch_read(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        sess.unread_count = 0
        sess.unread_ids.clear()
        stop_live_drop_alert()
        self._refresh_watch_header(sess)
        self._sync_global_state()

    def _edit_watch(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        self._set_primary_watch(watch_id)
        if sess.payload:
            self.prefill_from_payload(sess.payload, label=sess.label)
        else:
            self.flt_name_edit.setText(sess.label)
        self._editing_watch_id = watch_id
        self.set_filters_visible(True)
        self.flt_name_edit.setFocus()
        self.show_action_feedback(
            _tr("live.watch.editing", "Düzenleniyor: {label}", label=sess.label or sess.query_id),
            kind="info",
        )

    def _open_watch_url(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess and sess.live_url:
            self.open_url_requested.emit(sess.live_url)

    def _emit_hideout(self, watch_id: str, lst: TradeListing) -> None:
        stop_live_drop_alert()
        sess = self._watches.get(watch_id)
        if sess is not None and lst.listing_id and lst.listing_id in sess.unread_ids:
            sess.unread_ids.discard(lst.listing_id)
            sess.unread_count = max(0, sess.unread_count - 1)
            self._refresh_watch_header(sess)
            self._sync_global_state()
        self.hideout_requested.emit(lst)

    def _add_listings_to_watch(
        self,
        sess: LiveWatchSession,
        listings: list[TradeListing],
        *,
        mark_unread: bool = True,
        beep: bool = True,
    ) -> None:
        added = 0
        unread_added = 0
        latest_added: TradeListing | None = None
        for lst in reversed(listings):
            lid = (lst.listing_id or "").strip()
            if lid and (lid in sess.listing_ids or lid in sess.dismissed_ids):
                continue
            if sess.hide_above_cap:
                if sess.min_exalted > 0 and lst.exalted_value < sess.min_exalted:
                    continue
                if sess.cap_exalted > 0 and lst.exalted_value > sess.cap_exalted:
                    continue
            sess.listings.insert(0, lst)
            latest_added = lst
            if lid:
                sess.listing_ids.add(lid)
                if mark_unread and lid not in sess.sold_ids and lid not in sess.expired_ids:
                    sess.unread_ids.add(lid)
                    sess.unread_count += 1
                    unread_added += 1
            elif mark_unread:
                sess.unread_count += 1
                unread_added += 1
            while len(sess.listings) > _MAX_WATCH_ROWS:
                dropped = sess.listings.pop()
                did = (dropped.listing_id or "").strip()
                if did:
                    sess.listing_ids.discard(did)
                    if did in sess.unread_ids:
                        sess.unread_ids.discard(did)
                        sess.unread_count = max(0, sess.unread_count - 1)
            added += 1

        if added > 0:
            sess.last_fetch_error = ""
            self._render_watch_feed(sess)
            self._refresh_watch_header(sess)
            self._sync_global_state()
            if beep and unread_added > 0:
                self._trigger_live_drop_alert(latest_added)

    # --- Internal WebSocket slots ---

    def _create_watch_socket(self, watch_id: str) -> QWebSocket:
        ws = QWebSocket(parent=self)
        ws.connected.connect(lambda wid=watch_id: self._on_watch_connected(wid))
        ws.disconnected.connect(lambda wid=watch_id: self._on_watch_disconnected(wid))
        ws.textMessageReceived.connect(lambda msg, wid=watch_id: self._on_ws_message(msg, watch_id=wid))
        ws.errorOccurred.connect(lambda err, wid=watch_id: self._on_watch_error(wid, err))
        return ws

    def _cancel_watch_reconnect(self, sess: LiveWatchSession) -> None:
        if sess.reconnect_timer is not None:
            try:
                sess.reconnect_timer.stop()
            except Exception:
                pass
        sess.reconnect_next_sec = 0

    def _schedule_watch_reconnect(
        self,
        sess: LiveWatchSession,
        *,
        delays_ms: tuple[int, ...],
        code_label: str,
        is_rate_limit: bool,
    ) -> bool:
        """Geçici WS hatalarında üstel geri çekilmeyle otomatik yeniden bağlanma planlar."""
        if sess.manual_stop or not self._poesessid or not sess.query_id or not sess.league:
            self._cancel_watch_reconnect(sess)
            return False
        max_attempts = len(delays_ms)
        if sess.reconnect_attempts >= max_attempts:
            self._cancel_watch_reconnect(sess)
            return False
        delay_ms = delays_ms[sess.reconnect_attempts]
        sess.reconnect_attempts += 1
        sess.reconnect_max_attempts = max_attempts
        sec = max(1, int(round(delay_ms / 1000.0)))
        sess.reconnect_next_sec = sec
        if sess.reconnect_timer is None:
            tmr = QTimer(self)
            tmr.setSingleShot(True)
            wid = sess.watch_id
            tmr.timeout.connect(lambda w=wid: self._on_watch_reconnect_timeout(w))
            sess.reconnect_timer = tmr
        sess.reconnect_timer.start(delay_ms)
        sess.status_text = t("live.status.reconnecting")
        sess.status_color = "#F3CA63"
        sess.last_ws_error = f"{code_label} · {sec}s ({sess.reconnect_attempts}/{max_attempts})"
        sess.ws_error_is_retry = True
        banner_msg = (
            t(
                "live.err.http_429_retry",
                sec=sec,
                attempt=sess.reconnect_attempts,
                max_attempts=max_attempts,
            )
            if is_rate_limit
            else t(
                "live.err.transient_retry",
                code=code_label,
                sec=sec,
                attempt=sess.reconnect_attempts,
                max_attempts=max_attempts,
            )
        )
        self._show_banner(banner_msg, kind="warning", show_settings=False)
        return True

    def _on_watch_reconnect_timeout(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None or sess.manual_stop or not self._poesessid:
            return
        if sess.connected or sess.auth_ok:
            return
        sess.reconnect_next_sec = 0
        self._open_watch_socket(sess, reset_attempts=False)

    def _open_watch_socket(self, sess: LiveWatchSession, *, reset_attempts: bool = True) -> None:
        self._cancel_watch_reconnect(sess)
        sess.manual_stop = False
        if reset_attempts:
            sess.reconnect_attempts = 0
            sess.reconnect_max_attempts = 0
            sess.last_ws_error = ""
            sess.ws_error_is_retry = False
        if sess.ws is None:
            sess.ws = self._create_watch_socket(sess.watch_id)
        url = build_live_ws_url(sess.league, sess.query_id)
        req = QNetworkRequest(QUrl(url))
        req.setRawHeader(b"Origin", b"https://pathofexile2.com")
        req.setRawHeader(b"User-Agent", f"poe2-exalt-overlay/{__version__}".encode("ascii", "ignore"))
        if self._poesessid:
            req.setRawHeader(b"Cookie", f"POESESSID={self._poesessid}".encode("utf-8", "ignore"))
        sess.status_text = t("live.status.connecting")
        sess.status_color = "#F3CA63"
        self._last_explicit_status = (sess.status_text, sess.status_color)
        self._refresh_watch_header(sess)
        if isinstance(sess.ws, QWebSocket):
            try:
                if sess.ws.state() != QAbstractSocket.SocketState.UnconnectedState:
                    sess.ws.abort()
            except Exception:
                pass
        sess.ws.open(req)
        self._sync_global_state()

    def _stop_watch_socket(self, sess: LiveWatchSession, *, manual: bool = True) -> None:
        self._cancel_watch_reconnect(sess)
        if manual:
            sess.manual_stop = True
            sess.registering = False
            sess.reconnect_attempts = 0
            sess.reconnect_max_attempts = 0
            sess.last_ws_error = ""
            sess.ws_error_is_retry = False
        sess.connected = False
        sess.auth_ok = False
        if sess.ws is not None:
            try:
                if sess.ws.state() != QAbstractSocket.SocketState.UnconnectedState:
                    sess.ws.close()
            except Exception:
                pass

    def _on_watch_connected(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        self._cancel_watch_reconnect(sess)
        sess.connected = True
        sess.auth_ok = False
        sess.ws_connected_mono = time.monotonic()
        sess.status_text = _tr("live.status.authenticating", "DOĞRULANIYOR…")
        sess.status_color = "#F3CA63"
        sess.last_ws_event = datetime.now().strftime("%H:%M:%S")
        if not any(w.last_ws_error for w in self._watches.values() if w.watch_id != watch_id):
            self._hide_banner()
        self._refresh_watch_header(sess)
        self._sync_global_state()

    def _on_watch_disconnected(self, watch_id: str) -> None:
        sess = self._watches.get(watch_id)
        if sess is None:
            return
        was_live = sess.connected
        sess.connected = False
        sess.auth_ok = False
        if was_live:
            if not sess.manual_stop and self._poesessid:
                if not (sess.reconnect_timer is not None and sess.reconnect_timer.isActive()):
                    if not self._schedule_watch_reconnect(
                        sess,
                        delays_ms=_WS_RECONNECT_DELAYS_MS,
                        code_label="Connection Closed",
                        is_rate_limit=False,
                    ):
                        sess.status_text = t("live.status.stopped")
                        sess.status_color = "#8E97AD"
            else:
                sess.status_text = t("live.status.stopped")
                sess.status_color = "#8E97AD"
        self._refresh_watch_header(sess)
        self._sync_global_state()

    def _on_watch_error(self, watch_id: str, err: Any = None) -> None:
        sess = self._watches.get(watch_id)
        if sess is None or sess.manual_stop:
            return
        err_txt = str(sess.ws.errorString() if sess.ws is not None else "")
        http_status = _parse_ws_http_status(err_txt)
        low = err_txt.lower()
        sess.connected = False
        sess.auth_ok = False
        if "www-authenticate" in low or http_status == 401 or "unauthorized" in low:
            self._cancel_watch_reconnect(sess)
            sess.status_text = "HTTP 401"
            sess.status_color = "#F48B8B"
            sess.last_ws_error = "HTTP 401"
            sess.ws_error_is_retry = False
            self._show_banner(t("live.err.http_401"), kind="error", show_settings=True)
        elif http_status == 403 or "forbidden" in low:
            self._cancel_watch_reconnect(sess)
            sess.status_text = "HTTP 403"
            sess.status_color = "#F48B8B"
            sess.last_ws_error = "HTTP 403"
            sess.ws_error_is_retry = False
            self._show_banner(t("live.err.http_403"), kind="error", show_settings=False)
        elif http_status == 429:
            code_label = _format_ws_error_code(err_txt, http_status, socket_error=err)
            if not self._schedule_watch_reconnect(
                sess,
                delays_ms=_WS_RATE_LIMIT_DELAYS_MS,
                code_label=code_label,
                is_rate_limit=True,
            ):
                sess.status_text = "HTTP 429"
                sess.status_color = "#F48B8B"
                sess.last_ws_error = code_label
                sess.ws_error_is_retry = False
                self._show_banner(t("live.err.http_429"), kind="error", show_settings=False)
        elif _is_transient_ws_error(err_txt, http_status, socket_error=err):
            code_label = _format_ws_error_code(err_txt, http_status, socket_error=err)
            if not self._schedule_watch_reconnect(
                sess,
                delays_ms=_WS_RECONNECT_DELAYS_MS,
                code_label=code_label,
                is_rate_limit=False,
            ):
                sess.status_text = t("live.status.error")
                sess.status_color = "#F48B8B"
                sess.last_ws_error = code_label
                sess.ws_error_is_retry = False
                self._show_banner(
                    t("live.err.transient_exhausted", code=code_label),
                    kind="error",
                    show_settings=False,
                )
        else:
            self._cancel_watch_reconnect(sess)
            sess.status_text = t("live.status.error")
            sess.status_color = "#F48B8B"
            clean_err = err_txt or "Connection closed"
            sess.last_ws_error = clean_err
            sess.ws_error_is_retry = False
            self._show_banner(
                t("live.err.generic", err=clean_err),
                kind="error",
                show_settings=False,
            )
        self._last_explicit_status = (sess.status_text, sess.status_color)
        self._refresh_watch_header(sess)
        self._sync_global_state()
        self.ws_error_occurred.emit(err_txt, int(http_status))

    def _on_ws_message(self, raw_msg: str, *, watch_id: str | None = None) -> None:
        try:
            data = json.loads(raw_msg)
        except Exception:
            return
        if not isinstance(data, dict):
            return

        if watch_id is not None and watch_id in self._watches:
            sess = self._watches[watch_id]
        else:
            sess = self._primary_watch() or self._ensure_default_watch()
            # Eski test/çağrı kalıbı uyumluluğu: doğrudan win._league / win._query_id atandıysa senkronize et
            if self._league:
                sess.league = self._league
            if self._query_id:
                sess.query_id = self._query_id

        sess.last_ws_event = datetime.now().strftime("%H:%M:%S")

        if data.get("auth") is True:
            self._cancel_watch_reconnect(sess)
            sess.reconnect_attempts = 0
            sess.reconnect_max_attempts = 0
            sess.last_ws_error = ""
            sess.ws_error_is_retry = False
            sess.auth_ok = True
            sess.connected = True
            sess.status_text = t("live.status.live")
            sess.status_color = "#6EE7A8"
            if not any(w.last_ws_error for w in self._watches.values()):
                self._hide_banner()
            self._refresh_watch_header(sess)
            self._sync_global_state()
        elif data.get("auth") is False:
            self._cancel_watch_reconnect(sess)
            sess.auth_ok = False
            sess.status_text = "HTTP 401"
            sess.status_color = "#F48B8B"
            sess.last_ws_error = "HTTP 401"
            sess.ws_error_is_retry = False
            self._show_banner(t("live.err.http_401"), kind="error", show_settings=True)
            self._refresh_watch_header(sess)
            self._sync_global_state()

        if data.get("error"):
            err_msg = str(data.get("error"))
            sess.last_fetch_error = err_msg
            self._show_banner(t("live.err.generic", err=err_msg), kind="error", show_settings=False)
            self._refresh_watch_header(sess)

        new_ids = data.get("new")
        if isinstance(new_ids, list) and new_ids:
            clean = [str(x).strip() for x in new_ids if str(x).strip()][:10]
            if clean:
                sess.ws_ids_received += len(clean)
                self._refresh_watch_header(sess)
                self.new_ids_received.emit(sess.league, sess.query_id, clean)

        gone_ids = data.get("gone")
        if isinstance(gone_ids, list) and gone_ids:
            self.mark_gone([str(x) for x in gone_ids], watch_id=sess.watch_id if watch_id else None)

    # --- Internal Helpers & Global Sync ---

    def _primary_watch(self) -> LiveWatchSession | None:
        if self._primary_watch_id and self._primary_watch_id in self._watches:
            return self._watches[self._primary_watch_id]
        if self._watches:
            first_id = next(iter(self._watches.keys()))
            self._primary_watch_id = first_id
            return self._watches[first_id]
        return None

    def _ensure_default_watch(self) -> LiveWatchSession:
        wid = self._primary_watch_id if self._primary_watch_id in self._watches else "default"
        sess = self._watches.get(wid)
        if sess is not None:
            return sess
        ws = self._create_watch_socket(wid)
        self._sync_cap_exalted()
        sess = LiveWatchSession(
            watch_id=wid,
            league=self._league,
            query_id=self._query_id,
            live_url=self._live_url,
            payload=self._query_payload,
            label=_derive_watch_label(self._query_payload, fallback=self._query_id or self._league or "Live Watch"),
            conditions=format_payload_conditions(self._query_payload, stat_labels=self._stat_label_map),
            min_exalted=self._min_exalted,
            cap_exalted=self._cap_exalted,
            hide_above_cap=self._hide_above_cap,
            status_text=t("live.status.stopped"),
            status_color="#8E97AD",
            ws=ws,
        )
        self._watches[wid] = sess
        self._build_watch_card(sess)
        self._set_primary_watch(wid)
        self._update_empty_state()
        return sess

    def _set_primary_watch(self, watch_id: str) -> None:
        self._primary_watch_id = watch_id
        sess = self._watches.get(watch_id)
        if sess is not None:
            self._league = sess.league
            self._query_id = sess.query_id
            self._live_url = sess.live_url
            self._query_payload = sess.payload
            if sess.ws is not None:
                self._ws = sess.ws
            if sess.table is not None:
                self.feed_table = sess.table
        else:
            self.feed_table = self._empty_feed_table

    def _is_watch_active(self, sess: LiveWatchSession) -> bool:
        ws_connecting = (
            sess.ws is not None and sess.ws.state() == QAbstractSocket.SocketState.ConnectingState
        )
        reconnecting = sess.reconnect_timer is not None and sess.reconnect_timer.isActive()
        return sess.connected or sess.auth_ok or sess.registering or ws_connecting or reconnecting

    def _latest_unsold_listing(self) -> tuple[TradeListing | None, str, str]:
        """En yeni satılmamış/süresi dolmamış ilanı (tercihen okunmamış) döndürür -> (listing, watch_id, url)."""
        best_unread: tuple[TradeListing, str, str] | None = None
        best_any: tuple[TradeListing, str, str] | None = None
        for sess in reversed(list(self._watches.values())):
            for lst in sess.listings:
                if self._is_listing_passive(sess, lst):
                    continue
                url = lst.seller_url or sess.live_url
                if best_any is None:
                    best_any = (lst, sess.watch_id, url)
                if lst.listing_id and lst.listing_id in sess.unread_ids:
                    best_unread = (lst, sess.watch_id, url)
                    break
            if best_unread is not None:
                break
        if best_unread is not None:
            return best_unread
        if best_any is not None:
            return best_any
        return None, "", ""

    def _update_quick_snipe_bar(self, latest: TradeListing | None, url: str, total_unread: int) -> None:
        self._latest_snipe_listing = latest
        self._latest_snipe_url = url
        if latest is None:
            self.quick_snipe_bar.hide()
            return
        title = latest.item_name or (latest.parsed_item.display_title if latest.parsed_item else "—")
        price_txt = _format_listing_price(latest)
        seller = latest.seller or "—"
        prefix = _tr("live.snipe.prefix", "⚡ Yeni:")
        self.quick_snipe_lbl.setText(f"{prefix} {title}  ·  {price_txt}  ·  {seller}")
        if total_unread > 0:
            if self._alert_pulse_on:
                self.quick_snipe_bar.setStyleSheet(
                    "QFrame#QuickSnipeBar { background: #4A2508; border: 1.5px solid #FFE29A; border-radius: 7px; }"
                )
            else:
                self.quick_snipe_bar.setStyleSheet(
                    "QFrame#QuickSnipeBar { background: #2D1A0B; border: 1.5px solid #FF9F1C; border-radius: 7px; }"
                )
        else:
            self.quick_snipe_bar.setStyleSheet(
                "QFrame#QuickSnipeBar { background: #181E2B; border: 1px solid #4A556E; border-radius: 7px; }"
            )
        self.quick_snipe_bar.show()

    def _on_quick_snipe_hideout(self) -> None:
        if self._latest_snipe_listing is None:
            return
        lst = self._latest_snipe_listing
        wid = ""
        for sess in self._watches.values():
            if lst.listing_id and lst.listing_id in sess.listing_ids:
                wid = sess.watch_id
                break
        self._emit_hideout(wid, lst)

    def _on_quick_snipe_trade(self) -> None:
        stop_live_drop_alert()
        if self._latest_snipe_url:
            self.open_url_requested.emit(self._latest_snipe_url)

    def _update_empty_state(self) -> None:
        self.empty_state_card.setVisible(len(self._watches) == 0)

    def _update_window_title(self, label: str) -> None:
        base_title = t("live.title")
        if label:
            self.setWindowTitle(f"{base_title} — {label}")
            self.title_lbl.setText(f"{base_title} · {label}")
        else:
            self.setWindowTitle(base_title)
            self.title_lbl.setText(base_title)

    def _sync_global_state(self) -> None:
        active_cnt = self.active_watch_count()
        live_cnt = sum(1 for w in self._watches.values() if w.auth_ok)
        auth_wait_cnt = sum(1 for w in self._watches.values() if w.connected and not w.auth_ok)
        connecting_cnt = sum(
            1
            for w in self._watches.values()
            if (not w.connected and not w.auth_ok)
            and (
                w.registering
                or (w.ws is not None and w.ws.state() == QAbstractSocket.SocketState.ConnectingState)
            )
        )
        reconnecting_cnt = sum(
            1
            for w in self._watches.values()
            if (not w.connected and not w.auth_ok)
            and w.reconnect_timer is not None
            and w.reconnect_timer.isActive()
        )
        self._connected = (live_cnt + auth_wait_cnt) > 0
        self._auth_ok = live_cnt > 0

        if live_cnt > 0:
            st_txt = t("live.status.live") if live_cnt == 1 else f"{t('live.status.live')} ({live_cnt})"
            self._set_status(st_txt, "#6EE7A8")
        elif auth_wait_cnt > 0:
            self._set_status(_tr("live.status.authenticating", "DOĞRULANIYOR…"), "#F3CA63")
        elif connecting_cnt > 0:
            self._set_status(t("live.status.connecting"), "#F3CA63")
        elif reconnecting_cnt > 0:
            self._set_status(t("live.status.reconnecting"), "#F3CA63")
        else:
            prim = self._primary_watch()
            if prim is not None and prim.status_text:
                self._set_status(prim.status_text, prim.status_color or "#8E97AD")
            elif self._last_explicit_status[0]:
                self._set_status(self._last_explicit_status[0], self._last_explicit_status[1])
            else:
                self._set_status(t("live.status.stopped"), "#8E97AD")

        self.toggle_btn.setText(t("live.btn.stop") if active_cnt > 0 else t("live.btn.start"))

        total_listings = sum(len(w.listings) for w in self._watches.values())
        total_passive = sum(self._passive_count(w) for w in self._watches.values())
        total_active_listings = sum(len(self._active_listing_ids(w)) for w in self._watches.values())
        if len(self._watches) > 1:
            if total_passive > 0:
                self.count_lbl.setText(
                    t(
                        "live.watch.summary_with_passive",
                        watches=len(self._watches),
                        count=total_listings,
                        passive=total_passive,
                    )
                )
            else:
                self.count_lbl.setText(
                    _tr(
                        "live.watch.summary",
                        "{watches} takip · {count} ilan yakalandı",
                        watches=len(self._watches),
                        count=total_listings,
                    )
                )
        elif total_passive > 0:
            self.count_lbl.setText(
                t("live.count_with_passive", count=total_listings, passive=total_passive)
            )
        else:
            self.count_lbl.setText(t("live.count", count=total_listings))

        if hasattr(self, "check_expiry_btn"):
            self.check_expiry_btn.setEnabled(total_active_listings > 0)
        if hasattr(self, "clear_expired_btn"):
            if total_passive > 0:
                self.clear_expired_btn.setText(t("live.btn.clear_expired_all", count=total_passive))
                self.clear_expired_btn.show()
            else:
                self.clear_expired_btn.hide()

        self._sync_poll_timer()
        total_unread = self.total_unread_count()
        latest_lst, _latest_wid, latest_url = self._latest_unsold_listing()
        self._update_quick_snipe_bar(latest_lst, latest_url, total_unread)
        if total_unread > 0:
            if not self._alert_pulse_timer.isActive():
                self._alert_pulse_on = True
                self._alert_pulse_timer.start()
        else:
            if self._alert_pulse_timer.isActive() or self._alert_taskbar_active or self._alert_pulse_on:
                self.stop_drop_alert_feedback(stop_audio=False, stop_flash=True)
        self._apply_alert_pulse_styles()
        self.watch_summary_changed.emit(active_cnt, total_unread, latest_lst)

    def _set_status(self, text: str, color: str) -> None:
        self.status_pill.setText(text)
        self.status_pill.setStyleSheet(
            f"background:#161B28;border:1px solid {color};border-radius:10px;"
            f"color:{color};font-size:10px;font-weight:700;padding:2px 8px;"
        )

    def _show_banner(self, text: str, *, kind: str = "warning", show_settings: bool = False) -> None:
        is_err = kind == "error"
        self.banner_frame.setObjectName("ErrorBanner" if is_err else "WarningBanner")
        self.banner_lbl.setStyleSheet(
            f"color:{'#F48B8B' if is_err else '#F3CA63'};font-size:11px;background:transparent;"
        )
        self.banner_lbl.setText(text)
        self.typo_fix_btn.hide()
        self.settings_btn.setVisible(show_settings)
        self.banner_frame.style().unpolish(self.banner_frame)
        self.banner_frame.style().polish(self.banner_frame)
        self.banner_frame.show()

    def _hide_banner(self) -> None:
        self.typo_fix_btn.hide()
        self.banner_frame.hide()

    def _on_toggle_clicked(self) -> None:
        if self.active_watch_count() > 0:
            self.stop_session()
            return
        if not self._poesessid:
            self._last_explicit_status = (t("live.status.no_sess"), "#F3CA63")
            self._set_status(t("live.status.no_sess"), "#F3CA63")
            self._show_banner(t("live.err.no_sess"), kind="warning", show_settings=True)
            return
        if self._watches:
            self._hide_banner()
            for wid in list(self._watches.keys()):
                self.start_watch(wid)
        else:
            self._on_apply_filters_clicked()

    def _on_pin_toggled(self, checked: bool) -> None:
        self._apply_toggle_button_styles()
        was_visible = self.isVisible()
        was_minimized = self.isMinimized()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, checked)
        if was_visible:
            if was_minimized:
                self.showMinimized()
            else:
                self.show()

    def _on_sound_toggled(self, checked: bool) -> None:
        self._sound_enabled = bool(checked)
        if not self._sound_enabled:
            stop_live_drop_alert()
        self._apply_toggle_button_styles()

    def _on_open_browser(self) -> None:
        sess = self._primary_watch()
        url = (sess.live_url if sess is not None else "") or self._live_url
        if url:
            self.open_url_requested.emit(url)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not event.spontaneous():
            self._suppress_activate_ack_until = time.monotonic() + 0.25
        elif self.total_unread_count() > 0:
            self.mark_all_read()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and not self.isMinimized():
            if time.monotonic() >= self._suppress_activate_ack_until and self.total_unread_count() > 0:
                self.mark_all_read()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.total_unread_count() > 0:
            self.mark_all_read()
        super().mousePressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.stop_drop_alert_feedback()
        self.stop_session()
        super().closeEvent(event)
