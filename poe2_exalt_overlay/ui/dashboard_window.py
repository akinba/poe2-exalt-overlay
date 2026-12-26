"""Kontrol Paneli penceresi: Piyasa Gezgini, Test/Pano Sorgulama, Geçmiş ve Ayarlar."""

from __future__ import annotations

import html
import re
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRect, QStringListModel, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QCursor,
    QDesktopServices,
    QDoubleValidator,
    QGuiApplication,
    QKeyEvent,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import AppConfig
from ..news_client import NewsFeedSnapshot, ServerNotice
from .news_ticker import NewsTickerBar
from ..economy_client import (
    ALL_EXCHANGE_CATEGORIES,
    ALL_STASH_CATEGORIES,
    CORE_EXCHANGE_CATEGORIES,
    CORE_STASH_CATEGORIES,
)
from ..i18n import (
    SUPPORTED_LANGUAGES,
    category_label,
    craft_budget_label,
    craft_risk_label,
    get_language,
    sample_label,
    set_language,
    shop_verdict_label,
    slot_label,
    t,
    upgrade_verdict_label,
)
from ..item_details import ItemDetailsClient, build_market_quote_preview
from ..models import (
    CraftPlanResult,
    CraftRecommendation,
    CurrencyRates,
    EconomyQuote,
    ModOrigin,
    ParsedItem,
    ShopItemAudit,
    ShopScanResult,
    SoldShopEvent,
    TradeFilterRow,
    TradeListing,
    TradeSearchResult,
    UpgradeCandidate,
    UpgradeSearchOptions,
    UpgradeSearchResult,
)
from ..icon_resolver import get_icon_resolver
from ..notable_passives import (
    ANOINTS_ENCHANT_STAT_ID,
    NotablePassive,
    format_notable_display,
    format_notable_tooltip,
    resolve_notable_from_text,
    search_notables,
)
from ..samples import SAMPLES
from ..shop_tracker import build_reprice_ladder
from ..smart_search_presets import UniqueStatOption, get_known_unique_mods
from ..stat_matcher import ARMOUR_CLASSES, WEAPON_CLASSES, WEIGHTED_SPIRIT_STAT_ID
from ..upgrade_finder import SLOT_ITEM_CLASSES, SLOT_ORDER, UpgradeFinder, summarize_equipped_item
from ..win_hook import IS_WINDOWS, set_window_topmost
from .item_preview_popup import ItemPreviewPopup, _get_icon_fetcher
from .paperdoll_widget import EquipmentPaperdollWidget
from .passive_tree_dialog import PassiveTreePickerDialog
from .search_studio import SharedCorruptToggle
from .sparkline import PriceHistoryChartWidget
from .tabs.ascendancy_tab import AscendancyTabWidget, DEFAULT_RESULTS_COL_WIDTHS
from .tabs.socketables_panel import SocketablesPanel
from .tabs.build_tab import BuildTabWidget
from .tabs.exchange_tab import ExchangeTabWidget
from .tabs.filter_tab import FilterTabWidget
from .tabs.ledger_tab import LedgerTabWidget
from .tabs.regex_tab import RegexTabWidget
from .tabs.session_tab import SessionTabWidget
from .tabs.watcher_tab import WatcherTabWidget
from .theme import (
    DarkDoubleSpinBox,
    DarkSpinBox,
    create_exalt_icon,
    format_b_o,
    format_divine,
    format_exalted,
)


_VERDICT_COLORS: dict[str, str] = {
    "very_low": "#F46060",
    "low": "#F39C4F",
    "fair": "#3DDC84",
    "high": "#6EA8FE",
    "very_high": "#D17CF2",
    "stale": "#E6B84C",
    "pending": "#8E97AD",
}

_UPGRADE_VERDICT_COLORS: dict[str, str] = {
    "big_upgrade": "#3DDC84",
    "upgrade": "#7CE8A6",
    "sidegrade": "#F3CA63",
    "uncertain": "#9DA7BE",
}

_CRAFT_RISK_COLORS: dict[str, str] = {
    "safe": "#3DDC84",
    "medium": "#F3CA63",
    "high": "#F46060",
}

_CRAFT_BUDGET_COLORS: dict[str, str] = {
    "budget": "#7CE8A6",
    "mid": "#6EA8FE",
    "endgame": "#D17CF2",
}


class _OptionalFloatEdit(QLineEdit):
    """Boş bırakıldığında None döndüren sayısal alt/üst sınır girişi."""

    def __init__(
        self,
        initial: float | None = None,
        placeholder: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("FilterBoundEdit")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setPlaceholderText(placeholder)
        val = QDoubleValidator(-999999.0, 999999.0, 2, self)
        val.setNotation(QDoubleValidator.Notation.StandardNotation)
        self.setValidator(val)
        self.set_value(initial)

    def value(self) -> float | None:
        txt = self.text().strip().replace(",", ".")
        if not txt or txt in ("-", "+", "."):
            return None
        try:
            return float(txt)
        except ValueError:
            return None

    def set_value(self, val: float | None) -> None:
        if val is None:
            self.setText("")
        elif abs(val - int(val)) < 1e-6:
            self.setText(str(int(val)))
        else:
            self.setText(f"{val:.1f}")


class _UpgradeFilterRowWidget(QWidget):
    """Yükseltme ve özel affix araması için kompakt Min/Maks filtre satırı."""

    removed = Signal(object)
    changed = Signal()

    def __init__(
        self,
        row: TradeFilterRow,
        removable: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.row = row
        self.setMinimumHeight(26)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(6)

        self.checkbox = QCheckBox()
        self.checkbox.setChecked(row.enabled)
        self.checkbox.setEnabled(bool(row.stat_id or row.filter_kind))
        self.checkbox.setToolTip(
            row.note if row.note and not (row.stat_id or row.filter_kind) else t("dash.upg.flt_tip")
        )
        self.checkbox.toggled.connect(self._on_changed)
        lay.addWidget(self.checkbox)

        tag_lbl = QLabel(row.tier_tag or row.origin_tag)
        tag_lbl.setFixedWidth(48)
        tag_lbl.setFixedHeight(18)
        tag_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if row.origin_tag == "SKILL":
            tag_lbl.setStyleSheet(
                "background:#1B2730;border:1px solid #C89B3C;border-radius:3px;color:#6FE7D8;font-size:10px;font-weight:700;"
            )
        elif row.origin_tag == "ENC":
            tag_lbl.setStyleSheet(
                "background:#261A33;border:1px solid #8E56B8;border-radius:3px;color:#E2B8FF;font-size:10px;font-weight:700;"
            )
        elif row.origin_tag in ("STAT", "PSD"):
            tag_lbl.setStyleSheet(
                "background:#231F14;border:1px solid #967736;border-radius:3px;color:#F3CA63;font-size:10px;font-weight:700;"
            )
        elif row.is_key_mod:
            tag_lbl.setStyleSheet(
                "background:#242B3D;border:1px solid #39445F;border-radius:3px;color:#F3CA63;font-size:10px;font-weight:700;"
            )
        else:
            tag_lbl.setStyleSheet(
                "background:#1D2230;border:1px solid #2F384E;border-radius:3px;color:#9DA7BE;font-size:10px;font-weight:600;"
            )
        lay.addWidget(tag_lbl)

        text_lbl = QLabel(row.label)
        text_lbl.setToolTip(row.label)
        text_lbl.setMinimumWidth(80)
        text_lbl.setStyleSheet("color:#D4DAE8;background:transparent;font-size:11px;")
        lay.addWidget(text_lbl, 1)
        self.text_lbl = text_lbl

        self.note_lbl: QLabel | None = None
        if row.note:
            note_lbl = QLabel(row.note)
            note_lbl.setStyleSheet("color:#7E879E;background:transparent;font-size:10px;")
            lay.addWidget(note_lbl)
            self.note_lbl = note_lbl

        self.min_edit: _OptionalFloatEdit | None = None
        self.max_edit: _OptionalFloatEdit | None = None
        has_numeric = (
            row.option_id is None
            and not (row.stat_id and row.stat_id.endswith(".stat_2954116742"))
            and row.filter_kind not in ("corrupted", "intrinsic_skill")
            and (row.value is not None or row.min_val is not None or row.max_val is not None or bool(row.stat_id) or bool(row.filter_kind))
        )
        if has_numeric:
            init_min = row.min_val if row.min_val is not None else row.value
            min_e = _OptionalFloatEdit(init_min, placeholder=t("dash.upg.min_ph"))
            min_e.setFixedWidth(56)
            min_e.setFixedHeight(22)
            min_e.textChanged.connect(self._on_changed)
            lay.addWidget(min_e)
            self.min_edit = min_e

            max_e = _OptionalFloatEdit(row.max_val, placeholder=t("dash.upg.max_ph"))
            max_e.setFixedWidth(56)
            max_e.setFixedHeight(22)
            max_e.textChanged.connect(self._on_changed)
            lay.addWidget(max_e)
            self.max_edit = max_e

        self.remove_btn: QPushButton | None = None
        if removable:
            rm_btn = QPushButton("×")
            rm_btn.setFixedSize(20, 20)
            rm_btn.setToolTip(t("dash.upg.rm_filter_tip"))
            rm_btn.setStyleSheet(
                "QPushButton { background:#181D29; border:1px solid #2D3549; border-radius:4px; "
                "color:#9DA7BE; font-weight:700; padding:0px; }"
                "QPushButton:hover { background:#35191D; border-color:#D9535F; color:#FFD3D7; }"
            )
            rm_btn.clicked.connect(lambda: self.removed.emit(self))
            lay.addWidget(rm_btn)
            self.remove_btn = rm_btn

    def _on_changed(self) -> None:
        self.row.enabled = self.checkbox.isChecked()
        if self.min_edit is not None:
            self.row.min_val = self.min_edit.value()
        if self.max_edit is not None:
            self.row.max_val = self.max_edit.value()
        self.changed.emit()


class DashboardWindow(QMainWindow):
    """Sistem tepsisinden veya başlangıçta açılan yönetim penceresi."""

    _DEFAULT_WINDOW_SIZE = (1240, 760)
    _DEFAULT_SPLITTER_SIZES: dict[str, list[int]] = {
        "upg_h": [292, 900],
        "upg_v": [260, 248],
        "shop_v": [330, 128],
        "craft_h": [295, 733],
        "craft_v": [335, 165],
        "ascendancy_main": [820, 360],
    }
    _DEFAULT_TABLE_WIDTHS: dict[str, list[int]] = {
        "market": [310, 140, 105, 95, 95, 78, 140],
        "market_live": [142, 110, 48, 280, 156],
        "shop": [68, 290, 102, 102, 76, 128, 60, 118],
        "sold": [240, 78, 106, 66, 480],
        "gear_list": [76, 124],
        "upg_results": [54, 96, 124, 108, 134, 36, 86, 146],
        "craft_steps": [34, 100, 155, 42, 114, 96, 178],
        "craft_socketables": [188, 76, 198, 120, 52, 78, 52],
        "ascendancy_results": list(DEFAULT_RESULTS_COL_WIDTHS),
        "history": [76, 380, 96, 136, 260],
    }

    refresh_requested = Signal(bool)  # include_all_categories
    check_text_requested = Signal(str)
    open_quote_requested = Signal(object)
    open_trade_url_requested = Signal(str)
    market_filter_changed = Signal(str, str, bool)  # query, category, include_all
    market_live_search_requested = Signal(str, object, bool)  # raw_query, selected_quote_or_None, instant_only
    market_live_watch_requested = Signal(str, object, bool)  # raw_query, selected_quote_or_None, instant_only
    market_hideout_requested = Signal(object)  # TradeListing
    market_item_detail_requested = Signal(object)  # EconomyQuote
    open_live_market_requested = Signal()
    settings_saved = Signal(dict)
    layout_changed = Signal(dict)

    shop_scan_requested = Signal(str)
    shop_audit_item_requested = Signal(object)
    shop_batch_audit_requested = Signal(list)
    shop_batch_stop_requested = Signal()
    shop_open_overlay_requested = Signal(object)
    shop_open_site_requested = Signal(str)
    shop_highlight_audit_changed = Signal(object)
    shop_highlight_toggled = Signal(bool)
    shop_highlight_calibrate_requested = Signal()
    shop_highlight_context_changed = Signal(bool)
    shop_heatmap_toggled = Signal(bool)
    shop_triage_toggled = Signal(bool)
    shop_heatmap_audits_changed = Signal(list)
    shop_active_tab_changed = Signal(str)

    upgrade_paste_gear_requested = Signal()
    upgrade_paste_slot_requested = Signal(str)  # target slot key
    upgrade_load_sample_requested = Signal()
    upgrade_remove_gear_requested = Signal(str)
    upgrade_gear_selected = Signal(str, float, str)  # slot, min_gain_pct, primary_metric
    upgrade_search_requested = Signal(object, list, object)  # ParsedItem, rows, UpgradeSearchOptions
    upgrade_open_trade_requested = Signal(object, list, object)
    upgrade_live_search_requested = Signal(object, list, object)
    upgrade_custom_search_requested = Signal(str, list, object)  # item_class, rows, UpgradeSearchOptions
    upgrade_custom_open_trade_requested = Signal(str, list, object)
    upgrade_custom_live_search_requested = Signal(str, list, object)
    upgrade_hideout_requested = Signal(object)  # TradeListing
    upgrade_send_to_craft_requested = Signal(object)  # ParsedItem

    craft_paste_requested = Signal()
    craft_load_sample_requested = Signal()
    craft_gear_selected = Signal(str)  # slot name
    craft_options_changed = Signal(object, str, str)  # ParsedItem, budget_mode, goal
    craft_send_to_upgrade_requested = Signal(object)  # ParsedItem
    craft_refresh_prices_requested = Signal()

    ascendancy_search_requested = Signal(object)  # AscendancySearchOptions
    ascendancy_open_trade_requested = Signal(object)  # AscendancySearchOptions
    ascendancy_live_search_requested = Signal(object)  # AscendancySearchOptions
    ascendancy_hideout_requested = Signal(object)  # TradeListing

    overlay_mode_toggled = Signal(bool)
    hidden_to_game_requested = Signal()
    language_changed = Signal(str)
    check_updates_requested = Signal()
    check_data_update_requested = Signal()
    reset_data_pack_requested = Signal()
    whats_new_requested = Signal()
    cheatsheet_requested = Signal()
    news_refresh_requested = Signal()
    news_url_requested = Signal(str)
    maintenance_notice_dismissed = Signal(str)

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        set_language(config.language)
        self._overlay_mode: bool = bool(config.dashboard_overlay_mode)
        self._live_active_count: int = 0
        self._live_unread_count: int = 0
        self._live_latest_listing: object | None = None
        self._live_alert_pulse_on: bool = False
        self._live_alert_timer = QTimer(self)
        self._live_alert_timer.setInterval(420)
        self._live_alert_timer.timeout.connect(self._on_live_alert_pulse_tick)
        self._market_rows: list[EconomyQuote] = []
        self._market_selected_quote: EconomyQuote | None = None
        self._market_live_listings: list[TradeListing] = []
        self._market_live_url: str = ""
        self._market_live_row_buttons: list[tuple[TradeListing, QPushButton]] = []
        self._market_preview_row: int = -1
        self._market_live_subject_key: str = ""
        self._market_detail_hover_active: bool = False
        self._market_detail_cache: dict[str, ParsedItem] = {}
        self._market_detail_pending: set[str] = set()
        self._market_detail_failed: set[str] = set()
        self._item_details_client: ItemDetailsClient | None = None
        self._market_last_result: TradeSearchResult | None = None
        self._market_last_query: str = ""
        self._market_roll_key: str = ""
        self._market_roll_options: list[UniqueStatOption] = []
        self._market_roll_inputs: dict[str, tuple[QLineEdit, QLineEdit]] = {}
        self._market_icon_url: str = ""
        self._market_icon_fetcher = _get_icon_fetcher()
        self._market_icon_fetcher.icon_ready.connect(self._on_market_icon_ready)
        self._history_entries: list[dict] = []
        self._shop_scan_result: ShopScanResult | None = None
        self._filtered_shop_items: list[ShopItemAudit] = []
        self._shop_batch_running: bool = False
        self._last_rates: CurrencyRates | None = None
        self._last_leagues: list[dict[str, str]] = []
        self._last_active_league: str = ""
        self._last_upgrade_result: UpgradeSearchResult | None = None
        self._settings_form_labels: dict[str, QLabel] = {}
        self._sample_btns: list[tuple[str, QPushButton]] = []
        self._shop_status_is_default: bool = True
        self._upg_status_is_default: bool = True
        self._craft_status_is_default: bool = True

        self._equipped_gear: dict[str, ParsedItem] = {}
        self._selected_gear_slot: str = "Silah (Ana El)"
        self._upgrade_mode: str = "upgrade"  # "upgrade" | "custom"
        self._stat_catalog_provider: Any = None
        self._upgrade_current_item: ParsedItem | None = None
        self._upgrade_filter_widgets: list[_UpgradeFilterRowWidget] = []
        self._custom_filter_widgets: list[_UpgradeFilterRowWidget] = []
        self._custom_catalog_entries: list[dict[str, Any]] = []
        self._custom_entry_by_display: dict[str, dict[str, Any]] = {}
        self._upg_last_result_was_custom: bool = False
        self._upgrade_candidates: list[UpgradeCandidate] = []
        self._upg_row_hideout_buttons: list[tuple[TradeListing, QPushButton]] = []
        self._upg_preview_row: int = -1
        self._upg_preview_popup = ItemPreviewPopup()

        self._craft_current_item: ParsedItem | None = None
        self._craft_plan: CraftPlanResult | None = None
        self._craft_visible_recs: list[CraftRecommendation] = []
        self._craft_direction_mode: str = "build"
        self._craft_build_profile: Any | None = None

        self._restoring_layout: bool = True
        self._managed_splitters: dict[str, QSplitter] = {}
        self._managed_tables: dict[str, QTableWidget] = {}
        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.setInterval(350)
        self._layout_save_timer.timeout.connect(self._emit_layout_changed)

        self.setWindowTitle(t("dash.title"))
        self.setWindowIcon(create_exalt_icon())
        self.resize(*self._DEFAULT_WINDOW_SIZE)

        self._build_ui()
        self.tabs.currentChanged.connect(self._on_main_tab_changed)
        self.load_config_into_ui(config)
        self.apply_ui_layout(config.ui_layout)
        self._restoring_layout = False

    def _make_kpi_card(self, caption: str, initial_val: str, color: str) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("SurfaceCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(2)
        cap = QLabel(caption)
        cap.setStyleSheet("color:#8E97AD;font-size:11px;background:transparent;")
        val = QLabel(initial_val)
        val.setStyleSheet(f"color:{color};font-size:15px;font-weight:700;background:transparent;")
        lay.addWidget(cap)
        lay.addWidget(val)
        return card, cap, val

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_lay = QVBoxLayout(central)
        main_lay.setContentsMargins(12, 6, 12, 6)
        main_lay.setSpacing(5)

        # Üst başlık
        hdr = QFrame()
        hdr.setObjectName("GoldCard")
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(12, 7, 12, 7)
        hdr_lay.setSpacing(8)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(create_exalt_icon(34).pixmap(34, 34))
        icon_lbl.setStyleSheet("background:transparent;")
        hdr_lay.addWidget(icon_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 0, 0, 0)
        brand_row.setSpacing(8)
        self.brand_lbl = QLabel(t("dash.brand"))
        self.brand_lbl.setStyleSheet("font-size:16px;font-weight:700;color:#F3CA63;background:transparent;")
        brand_row.addWidget(self.brand_lbl)

        self.header_ver_btn = QPushButton(f"v{__version__}")
        self.header_ver_btn.setObjectName("HeaderVerBadge")
        self.header_ver_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header_ver_btn.setToolTip(t("dash.hdr.ver_tip"))
        self.header_ver_btn.setStyleSheet(
            "QPushButton#HeaderVerBadge {"
            "  background-color: #1B2030;"
            "  border: 1px solid #5E4C28;"
            "  border-radius: 9px;"
            "  color: #E3C26E;"
            "  font-size: 10px;"
            "  font-weight: 700;"
            "  padding: 1px 8px;"
            "}"
            "QPushButton#HeaderVerBadge:hover {"
            "  border-color: #F3CA63;"
            "  color: #FFF2C6;"
            "}"
        )
        self.header_ver_btn.clicked.connect(self.whats_new_requested.emit)
        brand_row.addWidget(self.header_ver_btn)
        brand_row.addStretch(1)

        self.ticker_lbl = QLabel(t("dash.ticker.loading"))
        self.ticker_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ticker_lbl.setStyleSheet("color:#B5BED4;font-size:12px;background:transparent;")
        title_box.addLayout(brand_row)
        title_box.addWidget(self.ticker_lbl)
        hdr_lay.addLayout(title_box, 1)

        self.live_alert_btn = QPushButton("")
        self.live_alert_btn.setObjectName("DashLiveAlertBtn")
        self.live_alert_btn.setFixedHeight(26)
        self.live_alert_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.live_alert_btn.setStyleSheet(
            "QPushButton#DashLiveAlertBtn[alertState=\"active\"] {"
            "  background-color: #10241B; border: 1px solid #2D6E52; border-radius: 5px; "
            "  color: #6EE7A8; font-size: 11px; font-weight: 700; padding: 2px 9px;"
            "}"
            "QPushButton#DashLiveAlertBtn[alertState=\"unread\"] {"
            "  background-color: #7A2E0E; border: 1px solid #FF9F1C; border-radius: 5px; "
            "  color: #FFE9A8; font-size: 11px; font-weight: 800; padding: 2px 10px;"
            "}"
            "QPushButton#DashLiveAlertBtn[alertState=\"unread\"][alertPulse=\"on\"] {"
            "  background-color: #FF8C1A; border: 1px solid #FFF5C0; color: #140A02; font-weight: 800;"
            "}"
        )
        self.live_alert_btn.clicked.connect(self.open_live_market_requested.emit)
        self.live_alert_btn.hide()
        hdr_lay.addWidget(self.live_alert_btn)

        self.league_badge = QLabel(t("dash.league_badge", league="—"))
        self.league_badge.setObjectName("GoldPill")
        hdr_lay.addWidget(self.league_badge)

        self.overlay_mode_btn = QPushButton(t("dash.btn.overlay_on"))
        self.overlay_mode_btn.setObjectName("ChipButton")
        self.overlay_mode_btn.setCheckable(True)
        self.overlay_mode_btn.setChecked(self._overlay_mode)
        self.overlay_mode_btn.setToolTip(t("dash.tip.overlay_mode"))
        self.overlay_mode_btn.clicked.connect(self._on_overlay_mode_btn_clicked)
        hdr_lay.addWidget(self.overlay_mode_btn)

        self.hide_to_game_btn = QPushButton(t("dash.btn.hide_to_game"))
        self.hide_to_game_btn.setToolTip(t("dash.tip.hide_to_game"))
        self.hide_to_game_btn.clicked.connect(self.hide_to_game)
        hdr_lay.addWidget(self.hide_to_game_btn)

        self.refresh_btn = QPushButton(t("dash.btn.refresh"))
        self.refresh_btn.setObjectName("GoldButton")
        self.refresh_btn.clicked.connect(lambda: self.refresh_requested.emit(self.all_cats_chk.isChecked()))
        hdr_lay.addWidget(self.refresh_btn)

        self.reset_layout_btn = QPushButton(t("dash.btn.reset_layout"))
        self.reset_layout_btn.setToolTip(t("dash.tip.reset_layout"))
        self.reset_layout_btn.clicked.connect(self.reset_ui_layout)
        hdr_lay.addWidget(self.reset_layout_btn)

        self.btn_cheat = QPushButton(t("dock.btn.cheat"))
        self.btn_cheat.setObjectName("ChipButton")
        self.btn_cheat.setFixedSize(28, 28)
        self.btn_cheat.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cheat.setToolTip(t("cs.open_tip"))
        self.btn_cheat.clicked.connect(self.cheatsheet_requested.emit)
        hdr_lay.addWidget(self.btn_cheat)

        main_lay.addWidget(hdr)

        self.news_ticker = NewsTickerBar(central)
        self.news_ticker.refresh_requested.connect(self.news_refresh_requested.emit)
        self.news_ticker.open_url_requested.connect(self.news_url_requested.emit)
        self.news_ticker.notice_dismissed.connect(self.maintenance_notice_dismissed.emit)
        main_lay.addWidget(self.news_ticker)

        # Sekmeler
        self.tabs = QTabWidget()
        main_lay.addWidget(self.tabs, 1)

        # --- Sekme 1: Piyasa Gezgini (Fiyatlar / Ange Flip & ROI) ---
        market_tab = QWidget()
        market_outer_lay = QVBoxLayout(market_tab)
        market_outer_lay.setContentsMargins(10, 10, 10, 10)
        market_outer_lay.setSpacing(8)

        mkt_sub_row = QHBoxLayout()
        mkt_sub_row.setSpacing(6)
        self.market_sub_group = QButtonGroup(self)
        self.market_sub_group.setExclusive(True)
        self.market_sub_prices_btn = QPushButton(t("dash.mkt.sub.prices"))
        self.market_sub_prices_btn.setObjectName("ChipButton")
        self.market_sub_prices_btn.setCheckable(True)
        self.market_sub_prices_btn.setChecked(True)
        self.market_sub_exchange_btn = QPushButton(t("dash.mkt.sub.exchange"))
        self.market_sub_exchange_btn.setObjectName("ChipButton")
        self.market_sub_exchange_btn.setCheckable(True)
        self.market_sub_group.addButton(self.market_sub_prices_btn, 0)
        self.market_sub_group.addButton(self.market_sub_exchange_btn, 1)
        mkt_sub_row.addWidget(self.market_sub_prices_btn)
        mkt_sub_row.addWidget(self.market_sub_exchange_btn)
        mkt_sub_row.addStretch(1)
        self.open_live_market_btn = QPushButton(t("live.flt.open_studio"))
        self.open_live_market_btn.setObjectName("GoldOutlineBtn")
        self.open_live_market_btn.setToolTip(t("live.flt.open_studio_tip"))
        self.open_live_market_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_live_market_btn.setFixedHeight(26)
        self.open_live_market_btn.clicked.connect(self.open_live_market_requested.emit)
        mkt_sub_row.addWidget(self.open_live_market_btn)
        market_outer_lay.addLayout(mkt_sub_row)

        self.market_sub_stack = QStackedWidget()
        market_prices_page = QWidget()
        m_lay = QVBoxLayout(market_prices_page)
        m_lay.setContentsMargins(0, 0, 0, 0)
        m_lay.setSpacing(8)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(8)

        self.cat_combo = QComboBox()
        self.cat_combo.addItem(t("cat.ALL"), "ALL")
        for cat in ALL_EXCHANGE_CATEGORIES + ALL_STASH_CATEGORIES:
            self.cat_combo.addItem(category_label(cat), cat)
        self.cat_combo.currentIndexChanged.connect(self._emit_market_filter)
        ctrl_row.addWidget(self.cat_combo)

        self.market_search = QLineEdit()
        self.market_search.setPlaceholderText(t("dash.mkt.ph"))
        self.market_search.textChanged.connect(self._emit_market_filter)
        self.market_search.returnPressed.connect(self._on_market_live_search_clicked)
        ctrl_row.addWidget(self.market_search, 1)

        self.all_cats_chk = QCheckBox(t("dash.mkt.all_cats"))
        self.all_cats_chk.setToolTip(t("dash.mkt.all_cats_tip"))
        self.all_cats_chk.toggled.connect(self._emit_market_filter)
        ctrl_row.addWidget(self.all_cats_chk)

        self.market_live_btn = QPushButton(t("dash.mkt.live_btn"))
        self.market_live_btn.setObjectName("GoldButton")
        self.market_live_btn.setToolTip(t("dash.mkt.live_tip"))
        self.market_live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_live_btn.clicked.connect(self._on_market_live_search_clicked)
        ctrl_row.addWidget(self.market_live_btn)

        self.show_overlay_btn = QPushButton(t("dash.mkt.show_overlay"))
        self.show_overlay_btn.clicked.connect(self._open_selected_market_row)
        ctrl_row.addWidget(self.show_overlay_btn)

        m_lay.addLayout(ctrl_row)

        self.market_splitter = QSplitter(Qt.Orientation.Vertical)
        self.market_splitter.setChildrenCollapsible(False)

        self.market_table = QTableWidget(0, 7)
        self.market_table.setHorizontalHeaderLabels([
            t("dash.mkt.col.item"),
            t("dash.mkt.col.cat"),
            t("dash.mkt.col.ex"),
            t("dash.mkt.col.div"),
            t("dash.mkt.col.chaos"),
            t("dash.mkt.col.chg"),
            t("dash.mkt.col.vol"),
        ])
        self.market_table.setAlternatingRowColors(True)
        self.market_table.verticalHeader().setVisible(False)
        self.market_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.market_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.market_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._configure_resizable_table("market", self.market_table)
        self.market_table.itemSelectionChanged.connect(self._on_market_selection_changed)
        self.market_table.cellDoubleClicked.connect(lambda r, _c: self._on_market_row_double_clicked(r))
        self.market_splitter.addWidget(self.market_table)

        # Alt panel: Sol = 7 Günlük Değer Grafiği, Sağ = Canlı Satış Listesi (Trade2)
        self.market_detail_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.market_detail_splitter.setChildrenCollapsible(False)

        chart_card = QFrame()
        chart_card.setObjectName("SurfaceCard")
        chart_card.setMinimumWidth(260)
        cc_lay = QVBoxLayout(chart_card)
        cc_lay.setContentsMargins(10, 8, 10, 8)
        cc_lay.setSpacing(6)

        cc_hdr = QHBoxLayout()
        cc_hdr.setSpacing(8)
        self.market_detail_hover_box = QFrame()
        self.market_detail_hover_box.setStyleSheet("background:transparent;border:none;")
        self.market_detail_hover_box.setMouseTracking(True)
        self.market_detail_hover_box.setToolTip(t("dash.mkt.icon_hover_tip"))
        hover_lay = QHBoxLayout(self.market_detail_hover_box)
        hover_lay.setContentsMargins(0, 0, 0, 0)
        hover_lay.setSpacing(8)

        self.market_detail_icon = QLabel("")
        self.market_detail_icon.setFixedSize(36, 36)
        self.market_detail_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.market_detail_icon.setStyleSheet("background:#0E1118;border:1px solid #2F3647;border-radius:5px;")
        self.market_detail_icon.setMouseTracking(True)
        self.market_detail_icon.hide()
        hover_lay.addWidget(self.market_detail_icon)

        cc_title_col = QVBoxLayout()
        cc_title_col.setSpacing(1)
        self.market_detail_title = QLabel(t("dash.mkt.chart_title"))
        self.market_detail_title.setStyleSheet("color:#F0CF7F;font-size:12px;font-weight:700;background:transparent;")
        self.market_detail_title.setWordWrap(False)
        self.market_detail_title.setMouseTracking(True)
        cc_title_col.addWidget(self.market_detail_title)
        self.market_detail_meta = QLabel("")
        self.market_detail_meta.setStyleSheet("color:#9DA7BE;font-size:10px;background:transparent;")
        self.market_detail_meta.setMouseTracking(True)
        cc_title_col.addWidget(self.market_detail_meta)
        hover_lay.addLayout(cc_title_col, 1)
        self.market_detail_hover_box.installEventFilter(self)
        self.market_detail_icon.installEventFilter(self)
        self.market_detail_title.installEventFilter(self)
        self.market_detail_meta.installEventFilter(self)
        cc_hdr.addWidget(self.market_detail_hover_box, 1)

        self.market_detail_chg_pill = QLabel("")
        self.market_detail_chg_pill.setStyleSheet("color:#9DA7BE;font-size:11px;font-weight:700;background:transparent;")
        cc_hdr.addWidget(self.market_detail_chg_pill)
        cc_lay.addLayout(cc_hdr)

        self.market_price_row = QHBoxLayout()
        self.market_price_row.setSpacing(10)
        self.market_price_ex_lbl = QLabel("—")
        self.market_price_ex_lbl.setStyleSheet("color:#F3CA63;font-size:14px;font-weight:700;background:transparent;")
        self.market_price_row.addWidget(self.market_price_ex_lbl)
        self.market_price_div_lbl = QLabel("")
        self.market_price_div_lbl.setStyleSheet("color:#CFD6E6;font-size:11px;background:transparent;")
        self.market_price_row.addWidget(self.market_price_div_lbl)
        self.market_price_chaos_lbl = QLabel("")
        self.market_price_chaos_lbl.setStyleSheet("color:#9DA7BE;font-size:11px;background:transparent;")
        self.market_price_row.addWidget(self.market_price_chaos_lbl)
        self.market_price_row.addStretch(1)
        cc_lay.addLayout(self.market_price_row)

        self.market_history_chart = PriceHistoryChartWidget()
        self.market_history_chart.setMinimumHeight(104)
        cc_lay.addWidget(self.market_history_chart, 1)

        self.market_chart_src_lbl = QLabel("")
        self.market_chart_src_lbl.setStyleSheet("color:#7D87A0;font-size:10px;background:transparent;")
        cc_lay.addWidget(self.market_chart_src_lbl)

        self.market_detail_splitter.addWidget(chart_card)

        live_card = QFrame()
        live_card.setObjectName("SurfaceCard")
        lc_lay = QVBoxLayout(live_card)
        lc_lay.setContentsMargins(10, 8, 10, 8)
        lc_lay.setSpacing(6)

        lc_hdr = QHBoxLayout()
        lc_hdr.setSpacing(6)
        self.market_live_title_lbl = QLabel(t("dash.mkt.live_title"))
        self.market_live_title_lbl.setStyleSheet("color:#F0CF7F;font-size:12px;font-weight:700;background:transparent;")
        lc_hdr.addWidget(self.market_live_title_lbl)

        self.market_live_query_badge = QLabel("")
        self.market_live_query_badge.setToolTip(t("dash.mkt.roll.query_badge_tip"))
        self.market_live_query_badge.setStyleSheet(
            "color:#E8D39B;background:#221D12;border:1px solid #6E5828;"
            "border-radius:4px;padding:1px 6px;font-size:10px;font-weight:600;"
        )
        self.market_live_query_badge.hide()
        lc_hdr.addWidget(self.market_live_query_badge)

        self.market_live_status_lbl = QLabel(t("dash.mkt.live_idle"))
        self.market_live_status_lbl.setStyleSheet("color:#9DA7BE;font-size:10px;background:transparent;")
        lc_hdr.addWidget(self.market_live_status_lbl, 1)

        self.market_live_instant_chk = QCheckBox(t("dash.mkt.live_instant"))
        self.market_live_instant_chk.setChecked(False)
        lc_hdr.addWidget(self.market_live_instant_chk)

        self.market_live_watch_btn = QPushButton(t("dash.mkt.live_watch_btn"))
        self.market_live_watch_btn.setToolTip(t("dash.mkt.live_watch_tip"))
        self.market_live_watch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_live_watch_btn.setFixedHeight(24)
        self.market_live_watch_btn.clicked.connect(self._on_market_live_watch_clicked)
        lc_hdr.addWidget(self.market_live_watch_btn)

        self.market_live_open_btn = QPushButton(t("dash.mkt.live_open_btn"))
        self.market_live_open_btn.setObjectName("GoldOutlineBtn")
        self.market_live_open_btn.setToolTip(t("dash.mkt.live_open_tip"))
        self.market_live_open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_live_open_btn.setFixedHeight(24)
        self.market_live_open_btn.setEnabled(False)
        self.market_live_open_btn.clicked.connect(
            lambda: self.open_trade_url_requested.emit(self._market_live_url) if self._market_live_url else None
        )
        lc_hdr.addWidget(self.market_live_open_btn)
        lc_lay.addLayout(lc_hdr)

        # Unique / İlan Özellikleri (Stat/Roll Taban-Tavan) Filtre Çubuğu
        self.market_roll_bar = QFrame()
        self.market_roll_bar.setObjectName("MarketRollBar")
        self.market_roll_bar.setStyleSheet(
            "#MarketRollBar { background:#0F131C; border:1px solid #2A3142; border-radius:5px; }"
        )
        rb_lay = QVBoxLayout(self.market_roll_bar)
        rb_lay.setContentsMargins(6, 4, 6, 4)
        rb_lay.setSpacing(4)

        rb_top = QHBoxLayout()
        rb_top.setSpacing(6)
        self.market_roll_toggle_btn = QPushButton(f"▸ {t('dash.mkt.roll.toggle')}")
        self.market_roll_toggle_btn.setCheckable(True)
        self.market_roll_toggle_btn.setChecked(False)
        self.market_roll_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_roll_toggle_btn.setFixedHeight(22)
        self.market_roll_toggle_btn.setStyleSheet(
            "QPushButton { background:#181F2E; color:#E8D39B; border:1px solid #3A4358; border-radius:4px;"
            "padding:1px 8px; font-size:10px; font-weight:700; }"
            "QPushButton:checked { background:#272216; border-color:#C9A44D; color:#F5D98A; }"
        )
        self.market_roll_toggle_btn.toggled.connect(self._toggle_market_roll_panel)
        rb_top.addWidget(self.market_roll_toggle_btn)

        self.market_roll_corrupt_toggle = SharedCorruptToggle()
        self.market_roll_corrupt_toggle.state_changed.connect(lambda _s: self._update_market_roll_badge())
        rb_top.addWidget(self.market_roll_corrupt_toggle)

        self.market_roll_sockets_combo = QComboBox()
        self.market_roll_sockets_combo.setFixedHeight(22)
        self.market_roll_sockets_combo.setStyleSheet("font-size:10px;")
        self.market_roll_sockets_combo.addItem(t("dash.mkt.roll.sockets_any"), 0)
        for _sk in (2, 3, 4):
            self.market_roll_sockets_combo.addItem(t("dash.mkt.roll.sockets_min", n=_sk), _sk)
        self.market_roll_sockets_combo.currentIndexChanged.connect(lambda _i: self._update_market_roll_badge())
        rb_top.addWidget(self.market_roll_sockets_combo)

        self.market_roll_active_lbl = QLabel("")
        self.market_roll_active_lbl.setStyleSheet("color:#6EE7A8;font-size:10px;font-weight:700;background:transparent;")
        rb_top.addWidget(self.market_roll_active_lbl)
        rb_top.addStretch(1)

        self.market_roll_clear_btn = QPushButton(t("dash.mkt.roll.clear"))
        self.market_roll_clear_btn.setFixedHeight(22)
        self.market_roll_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_roll_clear_btn.setStyleSheet("font-size:10px;padding:1px 7px;")
        self.market_roll_clear_btn.clicked.connect(self._clear_market_roll_filters)
        rb_top.addWidget(self.market_roll_clear_btn)

        self.market_roll_apply_btn = QPushButton(t("dash.mkt.roll.apply"))
        self.market_roll_apply_btn.setObjectName("GoldBtn")
        self.market_roll_apply_btn.setToolTip(t("dash.mkt.roll.apply_tip"))
        self.market_roll_apply_btn.setFixedHeight(22)
        self.market_roll_apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_roll_apply_btn.setStyleSheet("font-size:10px;padding:1px 9px;font-weight:700;")
        self.market_roll_apply_btn.clicked.connect(self._on_market_live_search_clicked)
        rb_top.addWidget(self.market_roll_apply_btn)
        rb_lay.addLayout(rb_top)

        self.market_roll_scroll = QScrollArea()
        self.market_roll_scroll.setWidgetResizable(True)
        self.market_roll_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.market_roll_scroll.setMaximumHeight(114)
        self.market_roll_scroll.setStyleSheet("QScrollArea { background:transparent; }")
        self.market_roll_rows_host = QWidget()
        self.market_roll_rows_host.setStyleSheet("background:transparent;")
        self.market_roll_rows_lay = QVBoxLayout(self.market_roll_rows_host)
        self.market_roll_rows_lay.setContentsMargins(2, 2, 2, 2)
        self.market_roll_rows_lay.setSpacing(3)
        self.market_roll_scroll.setWidget(self.market_roll_rows_host)
        self.market_roll_scroll.hide()
        rb_lay.addWidget(self.market_roll_scroll)

        self.market_roll_bar.hide()
        lc_lay.addWidget(self.market_roll_bar)

        self.market_live_table = QTableWidget(0, 5)
        self.market_live_table.setHorizontalHeaderLabels([
            t("dash.mkt.live_col.price"),
            t("dash.mkt.live_col.seller"),
            t("dash.mkt.live_col.age"),
            t("dash.mkt.live_col.summary"),
            t("dash.mkt.live_col.actions"),
        ])
        self.market_live_table.setAlternatingRowColors(True)
        self.market_live_table.setWordWrap(False)
        self.market_live_table.verticalHeader().setVisible(False)
        self.market_live_table.verticalHeader().setDefaultSectionSize(34)
        self.market_live_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.market_live_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.market_live_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.market_live_table.setMouseTracking(True)
        self.market_live_table.viewport().setMouseTracking(True)
        self.market_live_table.viewport().installEventFilter(self)
        self._configure_resizable_table("market_live", self.market_live_table)
        lc_lay.addWidget(self.market_live_table, 1)

        self.market_detail_splitter.addWidget(live_card)
        self.market_detail_splitter.setSizes([340, 760])
        self.market_detail_splitter.setStretchFactor(0, 3)
        self.market_detail_splitter.setStretchFactor(1, 7)

        self.market_splitter.addWidget(self.market_detail_splitter)
        self.market_splitter.setSizes([250, 260])
        self.market_splitter.setStretchFactor(0, 5)
        self.market_splitter.setStretchFactor(1, 5)

        m_lay.addWidget(self.market_splitter, 1)

        self.exchange_tab = ExchangeTabWidget()
        self.market_sub_stack.addWidget(market_prices_page)
        self.market_sub_stack.addWidget(self.exchange_tab)
        self.market_sub_group.idClicked.connect(self.market_sub_stack.setCurrentIndex)
        market_outer_lay.addWidget(self.market_sub_stack, 1)

        self.tabs.addTab(market_tab, t("dash.tab.market"))

        # --- Sekme 2: Dükkanım (Satış Takibi & Satış Defteri & Fırsat Takibi) ---
        shop_tab = QWidget()
        self._shop_tab = shop_tab
        shop_outer_lay = QVBoxLayout(shop_tab)
        shop_outer_lay.setContentsMargins(10, 10, 10, 10)
        shop_outer_lay.setSpacing(8)

        # Sub-tab toggle strip: İlanlar / Satış Defteri / Fırsat Takibi
        shop_sub_row = QHBoxLayout()
        shop_sub_row.setSpacing(6)
        self.shop_sub_group = QButtonGroup(self)
        self.shop_sub_group.setExclusive(True)
        self.shop_sub_listings_btn = QPushButton(t("dash.shop.sub.listings"))
        self.shop_sub_listings_btn.setObjectName("ChipButton")
        self.shop_sub_listings_btn.setCheckable(True)
        self.shop_sub_listings_btn.setChecked(True)
        self.shop_sub_ledger_btn = QPushButton(t("dash.shop.sub.ledger"))
        self.shop_sub_ledger_btn.setObjectName("ChipButton")
        self.shop_sub_ledger_btn.setCheckable(True)
        self.shop_sub_watcher_btn = QPushButton(t("dash.shop.sub.watcher"))
        self.shop_sub_watcher_btn.setObjectName("ChipButton")
        self.shop_sub_watcher_btn.setCheckable(True)
        self.shop_sub_group.addButton(self.shop_sub_listings_btn, 0)
        self.shop_sub_group.addButton(self.shop_sub_ledger_btn, 1)
        self.shop_sub_group.addButton(self.shop_sub_watcher_btn, 2)
        shop_sub_row.addWidget(self.shop_sub_listings_btn)
        shop_sub_row.addWidget(self.shop_sub_ledger_btn)
        shop_sub_row.addWidget(self.shop_sub_watcher_btn)
        shop_sub_row.addStretch(1)
        shop_outer_lay.addLayout(shop_sub_row)

        self.shop_sub_stack = QStackedWidget()
        shop_listings_page = QWidget()
        sh_lay = QVBoxLayout(shop_listings_page)
        sh_lay.setContentsMargins(0, 0, 0, 0)
        sh_lay.setSpacing(8)

        shop_ctrl = QHBoxLayout()
        shop_ctrl.setSpacing(8)
        self.shop_acct_lbl = QLabel(t("dash.shop.acct_lbl"))
        self.shop_acct_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        shop_ctrl.addWidget(self.shop_acct_lbl)

        self.shop_account_edit = QLineEdit()
        self.shop_account_edit.setPlaceholderText(t("dash.shop.acct_ph"))
        self.shop_account_edit.setMinimumWidth(220)
        self.shop_account_edit.textChanged.connect(self._sync_shop_to_settings_account)
        shop_ctrl.addWidget(self.shop_account_edit, 1)

        self.shop_scan_btn = QPushButton(t("dash.shop.scan"))
        self.shop_scan_btn.setObjectName("GoldButton")
        self.shop_scan_btn.clicked.connect(self._on_scan_shop_clicked)
        shop_ctrl.addWidget(self.shop_scan_btn)

        self.shop_batch_btn = QPushButton(t("dash.shop.batch"))
        self.shop_batch_btn.setToolTip(t("dash.shop.batch_tip"))
        self.shop_batch_btn.clicked.connect(self._on_batch_audit_clicked)
        shop_ctrl.addWidget(self.shop_batch_btn)

        self.shop_tab_combo = QComboBox()
        self.shop_tab_combo.addItem(t("dash.shop.all_tabs"), "ALL")
        self.shop_tab_combo.currentIndexChanged.connect(self._render_shop_table)
        shop_ctrl.addWidget(self.shop_tab_combo)

        self.shop_site_btn = QPushButton(t("dash.shop.site"))
        self.shop_site_btn.clicked.connect(
            lambda: self.shop_open_site_requested.emit(self.shop_account_edit.text().strip())
        )
        shop_ctrl.addWidget(self.shop_site_btn)
        sh_lay.addLayout(shop_ctrl)

        # KPI Özet Şeridi
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        c1, self.kpi_total_cap, self.kpi_total_val = self._make_kpi_card(
            t("dash.shop.kpi.total_cap"), t("dash.shop.kpi.total_init"), "#F3CA63"
        )
        c2, self.kpi_under_cap, self.kpi_under_val = self._make_kpi_card(
            t("dash.shop.kpi.under_cap"), t("dash.shop.kpi.zero_items"), "#F46060"
        )
        c3, self.kpi_over_cap, self.kpi_over_val = self._make_kpi_card(
            t("dash.shop.kpi.over_cap"), t("dash.shop.kpi.zero_items"), "#D17CF2"
        )
        c4, self.kpi_sold_cap, self.kpi_sold_val = self._make_kpi_card(
            t("dash.shop.kpi.sold_cap"), t("dash.shop.kpi.zero_sales"), "#3DDC84"
        )
        for c in (c1, c2, c3, c4):
            kpi_row.addWidget(c, 1)
        sh_lay.addLayout(kpi_row)

        # Bilgilendirme / Uyarı / Hata şeridi
        self.shop_status_banner = QFrame()
        self.shop_status_banner.setObjectName("WarningBanner")
        ssb_lay = QHBoxLayout(self.shop_status_banner)
        ssb_lay.setContentsMargins(10, 6, 10, 6)
        self.shop_status_lbl = QLabel(t("dash.shop.hint_default"))
        self.shop_status_lbl.setWordWrap(True)
        self.shop_status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.shop_status_lbl.setStyleSheet("color:#F3CA63;background:transparent;font-size:11px;")
        ssb_lay.addWidget(self.shop_status_lbl)
        sh_lay.addWidget(self.shop_status_banner)

        # Ana Dükkan & Son Satılanlar (Dikey Splitter ile Boyutlandırılabilir)
        shop_top = QWidget()
        shop_top.setMinimumHeight(150)
        shop_top_lay = QVBoxLayout(shop_top)
        shop_top_lay.setContentsMargins(0, 0, 0, 0)
        shop_top_lay.setSpacing(8)

        self.shop_table = QTableWidget(0, 8)
        self.shop_table.setHorizontalHeaderLabels([
            t("dash.shop.col.tab"),
            t("dash.shop.col.item"),
            t("dash.shop.col.listed"),
            t("dash.shop.col.market"),
            t("dash.shop.col.diff"),
            t("dash.shop.col.status"),
            t("dash.shop.col.age"),
            t("dash.shop.col.sug"),
        ])
        self.shop_table.setAlternatingRowColors(True)
        self.shop_table.verticalHeader().setVisible(False)
        self.shop_table.verticalHeader().setDefaultSectionSize(38)
        self.shop_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.shop_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configure_resizable_table("shop", self.shop_table)
        self.shop_table.cellDoubleClicked.connect(lambda r, _c: self._open_shop_row_overlay(r))
        self.shop_table.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._on_shop_row_selected(r))
        shop_top_lay.addWidget(self.shop_table, 1)

        # Satır Aksiyon Çubuğu
        shop_act = QHBoxLayout()
        shop_act.setSpacing(6)
        self.shop_compare_row_btn = QPushButton(t("dash.shop.btn.cmp"))
        self.shop_compare_row_btn.clicked.connect(self._compare_selected_shop_row)
        shop_act.addWidget(self.shop_compare_row_btn)

        self.shop_overlay_row_btn = QPushButton(t("dash.shop.btn.ovl"))
        self.shop_overlay_row_btn.clicked.connect(self._open_selected_shop_overlay)
        shop_act.addWidget(self.shop_overlay_row_btn)

        self.shop_copy_bo_btn = QPushButton(t("dash.shop.btn.copy_bo"))
        self.shop_copy_bo_btn.clicked.connect(self._copy_selected_shop_suggested)
        shop_act.addWidget(self.shop_copy_bo_btn)

        self.shop_open_item_trade_btn = QPushButton(t("dash.shop.btn.similar"))
        self.shop_open_item_trade_btn.clicked.connect(self._open_selected_shop_item_trade)
        shop_act.addWidget(self.shop_open_item_trade_btn)

        self.shop_highlight_btn = QPushButton(t("dash.shop.btn.highlight"))
        self.shop_highlight_btn.setCheckable(True)
        self.shop_highlight_btn.setChecked(bool(self.config.stash_highlight_enabled))
        self.shop_highlight_btn.setToolTip(t("dash.shop.btn.highlight_tip"))
        self.shop_highlight_btn.setObjectName("ChipButton")
        self.shop_highlight_btn.toggled.connect(self._on_shop_highlight_toggled)
        shop_act.addWidget(self.shop_highlight_btn)

        self.shop_heatmap_btn = QPushButton(t("dash.shop.btn.heatmap"))
        self.shop_heatmap_btn.setCheckable(True)
        self.shop_heatmap_btn.setChecked(bool(self.config.stash_heatmap_enabled))
        self.shop_heatmap_btn.setToolTip(t("dash.shop.btn.heatmap_tip"))
        self.shop_heatmap_btn.setObjectName("ChipButton")
        self.shop_heatmap_btn.toggled.connect(self._on_shop_heatmap_toggled)
        shop_act.addWidget(self.shop_heatmap_btn)

        self.shop_triage_btn = QPushButton(t("dash.shop.btn.triage"))
        self.shop_triage_btn.setCheckable(True)
        self.shop_triage_btn.setChecked(False)
        self.shop_triage_btn.setToolTip(t("dash.shop.btn.triage_tip"))
        self.shop_triage_btn.setObjectName("ChipButton")
        self.shop_triage_btn.toggled.connect(self._on_shop_triage_toggled)
        shop_act.addWidget(self.shop_triage_btn)

        self.shop_reprice_btn = QPushButton(t("dash.shop.btn.reprice"))
        self.shop_reprice_btn.setToolTip(t("dash.shop.btn.reprice_tip"))
        self.shop_reprice_btn.clicked.connect(self._on_shop_reprice_clicked)
        shop_act.addWidget(self.shop_reprice_btn)

        self.shop_calibrate_btn = QPushButton(t("dash.shop.btn.calibrate"))
        self.shop_calibrate_btn.setToolTip(t("dash.shop.btn.calibrate_tip"))
        self.shop_calibrate_btn.clicked.connect(self.shop_highlight_calibrate_requested.emit)
        shop_act.addWidget(self.shop_calibrate_btn)

        shop_act.addStretch(1)
        self.shop_dbl_hint_lbl = QLabel(t("dash.shop.dbl_hint"))
        self.shop_dbl_hint_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.shop_dbl_hint_lbl.setStyleSheet("color:#8E97AD;font-size:11px;background:transparent;")
        shop_act.addWidget(self.shop_dbl_hint_lbl)
        shop_top_lay.addLayout(shop_act)

        # Satılan / Kalkan Eşyalar Bölümü
        sold_bottom = QWidget()
        sold_bottom.setMinimumHeight(86)
        sold_bottom_lay = QVBoxLayout(sold_bottom)
        sold_bottom_lay.setContentsMargins(0, 4, 0, 0)
        sold_bottom_lay.setSpacing(6)

        self.sold_hdr_lbl = QLabel(t("dash.shop.sold_hdr"))
        self.sold_hdr_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.sold_hdr_lbl.setStyleSheet("color:#CFD6E6;font-size:12px;font-weight:700;background:transparent;padding-top:2px;")
        sold_bottom_lay.addWidget(self.sold_hdr_lbl)

        self.sold_table = QTableWidget(0, 5)
        self.sold_table.setHorizontalHeaderLabels([
            t("dash.shop.sold.col.item"),
            t("dash.shop.sold.col.tab"),
            t("dash.shop.sold.col.price"),
            t("dash.shop.sold.col.dur"),
            t("dash.shop.sold.col.hint"),
        ])
        self.sold_table.setAlternatingRowColors(True)
        self.sold_table.verticalHeader().setVisible(False)
        self.sold_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sold_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configure_resizable_table("sold", self.sold_table)
        self.sold_table.setMinimumHeight(60)
        sold_bottom_lay.addWidget(self.sold_table, 1)

        self.shop_v_splitter = QSplitter(Qt.Orientation.Vertical)
        self.shop_v_splitter.addWidget(shop_top)
        self.shop_v_splitter.addWidget(sold_bottom)
        self._register_splitter("shop_v", self.shop_v_splitter)
        sh_lay.addWidget(self.shop_v_splitter, 1)

        self.ledger_tab = LedgerTabWidget()
        self.watcher_tab = WatcherTabWidget()
        self.shop_sub_stack.addWidget(shop_listings_page)
        self.shop_sub_stack.addWidget(self.ledger_tab)
        self.shop_sub_stack.addWidget(self.watcher_tab)
        self.shop_sub_group.idClicked.connect(self.shop_sub_stack.setCurrentIndex)
        shop_outer_lay.addWidget(self.shop_sub_stack, 1)

        self.tabs.addTab(shop_tab, t("dash.tab.shop"))

        # --- Sekme 3: Yükseltme Bul (Ekipmanım) ---
        upgrade_tab = QWidget()
        up_main = QHBoxLayout(upgrade_tab)
        up_main.setContentsMargins(10, 10, 10, 10)
        up_main.setSpacing(8)

        # Sol Panel: Giydiğim Eşyalarım (PoE 2 Paperdoll + Liste Görünümü)
        left_card = QFrame()
        left_card.setObjectName("SurfaceCard")
        left_card.setMinimumWidth(248)
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(10, 8, 10, 8)
        left_lay.setSpacing(6)

        left_hdr_row = QHBoxLayout()
        left_hdr_row.setSpacing(6)
        self.upg_left_hdr_lbl = QLabel(t("dash.upg.left_hdr"))
        self.upg_left_hdr_lbl.setStyleSheet("color:#F3CA63;font-size:13px;font-weight:700;background:transparent;")
        left_hdr_row.addWidget(self.upg_left_hdr_lbl, 1)

        self.upg_view_doll_btn = QPushButton(t("dash.upg.view.doll"))
        self.upg_view_doll_btn.setObjectName("MiniViewBtn")
        self.upg_view_doll_btn.setCheckable(True)
        self.upg_view_doll_btn.setChecked(True)
        self.upg_view_list_btn = QPushButton(t("dash.upg.view.list"))
        self.upg_view_list_btn.setObjectName("MiniViewBtn")
        self.upg_view_list_btn.setCheckable(True)

        self._upg_view_group = QButtonGroup(self)
        self._upg_view_group.setExclusive(True)
        self._upg_view_group.addButton(self.upg_view_doll_btn, 0)
        self._upg_view_group.addButton(self.upg_view_list_btn, 1)
        self._upg_view_group.idClicked.connect(self._on_view_mode_changed)
        left_hdr_row.addWidget(self.upg_view_doll_btn)
        left_hdr_row.addWidget(self.upg_view_list_btn)
        left_lay.addLayout(left_hdr_row)

        self.upg_left_hint_lbl = QLabel(t("dash.upg.left_hint_doll"))
        self.upg_left_hint_lbl.setWordWrap(True)
        self.upg_left_hint_lbl.setStyleSheet("color:#8E97AD;font-size:11px;background:transparent;")
        left_lay.addWidget(self.upg_left_hint_lbl)

        self.gear_view_stack = QStackedWidget()
        paperdoll_page = QWidget()
        pd_lay = QVBoxLayout(paperdoll_page)
        pd_lay.setContentsMargins(0, 0, 0, 0)
        pd_lay.setSpacing(5)

        self.paperdoll = EquipmentPaperdollWidget()
        self.paperdoll.slot_selected.connect(self._on_paperdoll_slot_selected)
        self.paperdoll.slot_hover_entered.connect(self._on_paperdoll_hover_entered)
        self.paperdoll.slot_hover_left.connect(self._hide_upgrade_preview)
        self.paperdoll.slot_paste_requested.connect(self.upgrade_paste_slot_requested.emit)
        self.paperdoll.slot_remove_requested.connect(self.upgrade_remove_gear_requested.emit)
        self.paperdoll.slot_custom_search_requested.connect(self._on_paperdoll_custom_requested)
        pd_lay.addWidget(self.paperdoll, 1)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        self.upg_chip_jewel = QPushButton(t("dash.upg.chip_jewel"))
        self.upg_chip_jewel.setObjectName("PaperdollExtraChip")
        self.upg_chip_jewel.clicked.connect(lambda: self._on_paperdoll_slot_selected("Mücevher"))
        chips_row.addWidget(self.upg_chip_jewel, 1)

        self.upg_chip_other = QPushButton(t("dash.upg.chip_other"))
        self.upg_chip_other.setObjectName("PaperdollExtraChip")
        self.upg_chip_other.clicked.connect(lambda: self._on_paperdoll_slot_selected("Diğer Ekipman"))
        chips_row.addWidget(self.upg_chip_other, 1)
        pd_lay.addLayout(chips_row)
        self.gear_view_stack.addWidget(paperdoll_page)

        self.gear_list_table = QTableWidget(0, 2)
        self.gear_list_table.setHorizontalHeaderLabels([
            t("dash.upg.gear_col.slot"),
            t("dash.upg.gear_col.item"),
        ])
        self.gear_list_table.setAlternatingRowColors(True)
        self.gear_list_table.verticalHeader().setVisible(False)
        self.gear_list_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.gear_list_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configure_resizable_table("gear_list", self.gear_list_table)
        self.gear_list_table.verticalHeader().setDefaultSectionSize(42)
        self.gear_list_table.cellClicked.connect(self._on_gear_table_clicked)
        self.gear_view_stack.addWidget(self.gear_list_table)
        self.gear_view_stack.setCurrentIndex(0)
        left_lay.addWidget(self.gear_view_stack, 1)

        self.upg_paste_btn = QPushButton(t("dash.upg.paste_btn"))
        self.upg_paste_btn.setObjectName("GoldButton")
        self.upg_paste_btn.clicked.connect(self.upgrade_paste_gear_requested.emit)
        left_lay.addWidget(self.upg_paste_btn)

        left_sub_btns = QHBoxLayout()
        left_sub_btns.setSpacing(5)
        self.upg_paste_slot_btn = QPushButton(t("dash.upg.paste_slot_btn"))
        self.upg_paste_slot_btn.clicked.connect(self._on_paste_to_selected_slot_clicked)
        left_sub_btns.addWidget(self.upg_paste_slot_btn, 1)

        self.upg_sample_btn = QPushButton(t("dash.upg.sample_btn"))
        self.upg_sample_btn.setToolTip(t("dash.upg.sample_tip"))
        self.upg_sample_btn.clicked.connect(self.upgrade_load_sample_requested.emit)
        left_sub_btns.addWidget(self.upg_sample_btn)

        self.upg_remove_btn = QPushButton(t("dash.upg.remove_btn"))
        self.upg_remove_btn.clicked.connect(self._on_remove_gear_clicked)
        left_sub_btns.addWidget(self.upg_remove_btn)
        left_lay.addLayout(left_sub_btns)

        # Sağ Panel: Çift Mod (Mevcut Eşyayı Yükselt & Özel Affix/Mod Ara) + Sonuçlar
        right_panel = QWidget()
        right_panel.setMinimumWidth(420)
        right_col = QVBoxLayout(right_panel)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(7)

        crit_card = QFrame()
        crit_card.setObjectName("GoldCard")
        crit_lay = QVBoxLayout(crit_card)
        crit_lay.setContentsMargins(10, 6, 10, 6)
        crit_lay.setSpacing(4)

        # Üst Mod Değiştirici + Eşya Sınıfı Seçici
        mode_hdr = QHBoxLayout()
        mode_hdr.setSpacing(8)
        mode_frame = QFrame()
        mode_frame.setObjectName("ModeSwitchFrame")
        mf_lay = QHBoxLayout(mode_frame)
        mf_lay.setContentsMargins(2, 2, 2, 2)
        mf_lay.setSpacing(2)

        self.upg_mode_upgrade_btn = QPushButton(t("dash.upg.mode.upgrade"))
        self.upg_mode_upgrade_btn.setObjectName("ModeTabBtn")
        self.upg_mode_upgrade_btn.setCheckable(True)
        self.upg_mode_upgrade_btn.setChecked(True)
        mf_lay.addWidget(self.upg_mode_upgrade_btn)

        self.upg_mode_custom_btn = QPushButton(t("dash.upg.mode.custom"))
        self.upg_mode_custom_btn.setObjectName("ModeTabBtn")
        self.upg_mode_custom_btn.setCheckable(True)
        mf_lay.addWidget(self.upg_mode_custom_btn)

        self._upg_mode_group = QButtonGroup(self)
        self._upg_mode_group.setExclusive(True)
        self._upg_mode_group.addButton(self.upg_mode_upgrade_btn, 0)
        self._upg_mode_group.addButton(self.upg_mode_custom_btn, 1)
        self._upg_mode_group.idClicked.connect(
            lambda btn_id: self.set_upgrade_mode("custom" if btn_id == 1 else "upgrade")
        )
        mode_hdr.addWidget(mode_frame)

        self.upg_class_lbl = QLabel(t("dash.upg.class_lbl"))
        self.upg_class_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        mode_hdr.addWidget(self.upg_class_lbl)

        self.upg_class_combo = QComboBox()
        self.upg_class_combo.setMinimumWidth(148)
        self.upg_class_combo.currentIndexChanged.connect(self._on_custom_class_changed)
        mode_hdr.addWidget(self.upg_class_combo)
        mode_hdr.addStretch(1)
        crit_lay.addLayout(mode_hdr)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        self.upg_budget_lbl = QLabel(t("dash.upg.budget_lbl"))
        self.upg_budget_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row1.addWidget(self.upg_budget_lbl)

        self.upg_budget_spin = DarkDoubleSpinBox()
        self.upg_budget_spin.setRange(0.0, 100000.0)
        self.upg_budget_spin.setDecimals(1)
        self.upg_budget_spin.setValue(20.0)
        self.upg_budget_spin.setFixedWidth(104)
        row1.addWidget(self.upg_budget_spin)

        self.upg_currency_combo = QComboBox()
        self.upg_currency_combo.addItem(t("dash.upg.cur.ex_eq"), "exalted_eq")
        self.upg_currency_combo.addItem(t("dash.upg.cur.ex_only"), "exalted")
        self.upg_currency_combo.addItem(t("dash.upg.cur.div"), "divine")
        self.upg_currency_combo.addItem(t("dash.upg.cur.chaos"), "chaos")
        row1.addWidget(self.upg_currency_combo)

        self.upg_lvl_lbl = QLabel(t("dash.upg.max_lvl_lbl"))
        self.upg_lvl_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row1.addWidget(self.upg_lvl_lbl)

        self.upg_max_lvl_spin = DarkSpinBox()
        self.upg_max_lvl_spin.setRange(0, 100)
        self.upg_max_lvl_spin.setSpecialValueText(t("dash.upg.unlimited"))
        self.upg_max_lvl_spin.setFixedWidth(114)
        self.upg_max_lvl_spin.setToolTip(t("dash.upg.max_lvl_tip"))
        row1.addWidget(self.upg_max_lvl_spin)

        self.upg_gain_lbl = QLabel(t("dash.upg.min_gain_lbl"))
        self.upg_gain_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row1.addWidget(self.upg_gain_lbl)

        self.upg_gain_combo = QComboBox()
        self.upg_gain_combo.addItem("+10%", 10.0)
        self.upg_gain_combo.addItem("+20%", 20.0)
        self.upg_gain_combo.addItem("+35%", 35.0)
        self.upg_gain_combo.addItem(t("dash.upg.gain.ge0"), 0.0)
        self.upg_gain_combo.currentIndexChanged.connect(self._emit_upgrade_criteria_refresh)
        row1.addWidget(self.upg_gain_combo)

        self.upg_rarity_lbl = QLabel(t("dash.upg.rarity_lbl"))
        self.upg_rarity_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row1.addWidget(self.upg_rarity_lbl)

        self.upg_rarity_combo = QComboBox()
        self.upg_rarity_combo.addItem(t("dash.upg.rarity.nonunique"), "nonunique")
        self.upg_rarity_combo.addItem(t("dash.upg.rarity.rare"), "rare")
        self.upg_rarity_combo.addItem(t("dash.upg.rarity.magic"), "magic")
        self.upg_rarity_combo.addItem(t("dash.upg.rarity.normal"), "normal")
        self.upg_rarity_combo.addItem(t("dash.upg.rarity.unique"), "unique")
        self.upg_rarity_combo.addItem(t("dash.upg.rarity.any"), "any")
        self.upg_rarity_combo.currentIndexChanged.connect(self._on_upgrade_rarity_changed)
        row1.addWidget(self.upg_rarity_combo)
        row1.addStretch(1)
        crit_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.upg_metric_lbl = QLabel(t("dash.upg.metric_lbl"))
        self.upg_metric_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row2.addWidget(self.upg_metric_lbl)

        self.upg_metric_combo = QComboBox()
        self.upg_metric_combo.addItem(t("dash.upg.metric.auto"), "auto")
        self.upg_metric_combo.addItem(t("dash.upg.metric.dps"), "dps")
        self.upg_metric_combo.addItem(t("dash.upg.metric.pdps"), "pdps")
        self.upg_metric_combo.addItem(t("dash.upg.metric.edps"), "edps")
        self.upg_metric_combo.addItem(t("dash.upg.metric.defence"), "defence")
        self.upg_metric_combo.addItem(t("dash.upg.metric.life_res"), "life_res")
        self.upg_metric_combo.currentIndexChanged.connect(self._emit_upgrade_criteria_refresh)
        row2.addWidget(self.upg_metric_combo)

        self.upg_match_lbl = QLabel(t("dash.upg.match_lbl"))
        self.upg_match_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row2.addWidget(self.upg_match_lbl)

        self.upg_match_mode_combo = QComboBox()
        self.upg_match_mode_combo.addItem(t("dash.upg.match.and"), True)
        self.upg_match_mode_combo.addItem(t("dash.upg.match.count"), False)
        row2.addWidget(self.upg_match_mode_combo)

        self.upg_sort_lbl = QLabel(t("dash.upg.sort_lbl"))
        self.upg_sort_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row2.addWidget(self.upg_sort_lbl)

        self.upg_sort_combo = QComboBox()
        self.upg_sort_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.upg_sort_combo.setMinimumContentsLength(18)
        self.upg_sort_combo.view().setMinimumWidth(240)
        self.upg_sort_combo.setToolTip(t("dash.upg.sort.tip"))
        self.upg_sort_combo.addItem(t("dash.upg.sort.best"), "best_in_budget")
        self.upg_sort_combo.addItem(t("dash.upg.sort.cheap"), "cheapest_upgrade")
        self.upg_sort_combo.addItem(t("dash.upg.sort.dps"), "dps_desc")
        self.upg_sort_combo.addItem(t("dash.upg.sort.pdps"), "pdps_desc")
        self.upg_sort_combo.addItem(t("dash.upg.sort.newest"), "newest")
        self.upg_sort_combo.currentIndexChanged.connect(self._on_sort_combo_changed)
        row2.addWidget(self.upg_sort_combo)

        self.upg_instant_chk = QCheckBox(t("dash.upg.instant_chk"))
        self.upg_instant_chk.setChecked(True)
        row2.addWidget(self.upg_instant_chk)

        self.upg_uniques_chk = QCheckBox(t("dash.upg.uniques_chk"))
        self.upg_uniques_chk.setChecked(True)
        row2.addWidget(self.upg_uniques_chk)

        self.upg_same_base_chk = QCheckBox(t("dash.upg.same_base_chk"))
        self.upg_same_base_chk.toggled.connect(self._on_same_base_toggled)
        row2.addWidget(self.upg_same_base_chk)
        row2.addStretch(1)
        crit_lay.addLayout(row2)

        row_name = QHBoxLayout()
        row_name.setSpacing(8)
        self.upg_name_lbl = QLabel(t("dash.upg.name_lbl"))
        self.upg_name_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        row_name.addWidget(self.upg_name_lbl)

        self.upg_name_combo = QComboBox()
        self.upg_name_combo.setEditable(True)
        self.upg_name_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.upg_name_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.upg_name_combo.setMinimumWidth(200)
        name_edit = self.upg_name_combo.lineEdit()
        if name_edit is not None:
            name_edit.setPlaceholderText(t("dash.upg.name_ph"))
            name_edit.setClearButtonEnabled(True)
        self._upg_catalog_names: list[str] = []
        self._upg_name_completer = QCompleter([], self)
        self._upg_name_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._upg_name_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._upg_name_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.upg_name_combo.setCompleter(self._upg_name_completer)
        row_name.addWidget(self.upg_name_combo, 1)

        self.upg_fill_base_btn = QPushButton(t("dash.upg.fill_base_btn"))
        self.upg_fill_base_btn.setToolTip(t("dash.upg.fill_base_tip"))
        self.upg_fill_base_btn.clicked.connect(self._on_fill_base_name_clicked)
        row_name.addWidget(self.upg_fill_base_btn)
        crit_lay.addLayout(row_name)

        row3 = QHBoxLayout()
        row3.setSpacing(8)
        self.upg_item_summary_lbl = QLabel(t("dash.upg.summary_empty"))
        self.upg_item_summary_lbl.setWordWrap(True)
        self.upg_item_summary_lbl.setMinimumWidth(120)
        self.upg_item_summary_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.upg_item_summary_lbl.setStyleSheet("color:#F5E8C4;font-size:12px;font-weight:600;background:transparent;")
        row3.addWidget(self.upg_item_summary_lbl, 1)

        self.upg_search_btn = QPushButton(t("dash.upg.search_btn"))
        self.upg_search_btn.setObjectName("GoldButton")
        self.upg_search_btn.clicked.connect(self._on_upgrade_search_clicked)
        row3.addWidget(self.upg_search_btn)

        self.upg_open_site_btn = QPushButton(t("dash.upg.open_site_btn"))
        self.upg_open_site_btn.clicked.connect(self._on_upgrade_open_site_clicked)
        row3.addWidget(self.upg_open_site_btn)

        self.upg_live_search_btn = QPushButton(t("dash.upg.live_search_btn"))
        self.upg_live_search_btn.setObjectName("GoldOutlineBtn")
        self.upg_live_search_btn.setToolTip(t("dash.upg.live_search_tip"))
        self.upg_live_search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upg_live_search_btn.clicked.connect(self._on_upgrade_live_search_clicked)
        row3.addWidget(self.upg_live_search_btn)

        self.upg_to_craft_btn = QPushButton(t("dash.upg.to_craft_btn"))
        self.upg_to_craft_btn.setToolTip(t("dash.upg.to_craft_tip"))
        self.upg_to_craft_btn.clicked.connect(self._on_upgrade_to_craft_clicked)
        row3.addWidget(self.upg_to_craft_btn)
        crit_lay.addLayout(row3)

        right_col.addWidget(crit_card)

        self.upg_status_banner = QFrame()
        self.upg_status_banner.setObjectName("WarningBanner")
        usb_lay = QHBoxLayout(self.upg_status_banner)
        usb_lay.setContentsMargins(10, 5, 10, 5)
        self.upg_status_lbl = QLabel(t("dash.upg.status_default"))
        self.upg_status_lbl.setWordWrap(True)
        self.upg_status_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.upg_status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.upg_status_lbl.setStyleSheet("color:#F3CA63;background:transparent;font-size:11px;")
        usb_lay.addWidget(self.upg_status_lbl)
        right_col.addWidget(self.upg_status_banner)

        # Affix / Stat Filtre Stüdyosu + Bulunan İlanlar (Boyutlandırılabilir Splitter)
        self.upg_filter_studio = QFrame()
        self.upg_filter_studio.setObjectName("FilterStudioCard")
        self.upg_filter_studio.setMinimumHeight(68)
        fs_lay = QVBoxLayout(self.upg_filter_studio)
        fs_lay.setContentsMargins(6, 5, 6, 5)
        fs_lay.setSpacing(5)

        self.upg_builder_bar = QWidget()
        self.upg_builder_bar.setStyleSheet("background:transparent;")
        self.upg_builder_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bb_lay = QVBoxLayout(self.upg_builder_bar)
        bb_lay.setContentsMargins(0, 0, 0, 0)
        bb_lay.setSpacing(6)

        pick_row = QHBoxLayout()
        pick_row.setSpacing(6)
        self.upg_builder_hdr_lbl = QLabel(t("dash.upg.builder_hdr"))
        self.upg_builder_hdr_lbl.setStyleSheet("color:#F3CA63;font-size:11px;font-weight:700;background:transparent;")
        pick_row.addWidget(self.upg_builder_hdr_lbl)

        self.upg_mod_picker_combo = QComboBox()
        self.upg_mod_picker_combo.setEditable(True)
        self.upg_mod_picker_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.upg_mod_picker_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.upg_mod_picker_combo.setMinimumWidth(200)
        self.upg_mod_picker_combo.setFixedHeight(26)
        mod_edit = self.upg_mod_picker_combo.lineEdit()
        if mod_edit is not None:
            mod_edit.setPlaceholderText(t("dash.upg.mod_ph"))
            mod_edit.setClearButtonEnabled(True)
            mod_edit.textEdited.connect(self._on_mod_picker_text_edited)
            mod_edit.returnPressed.connect(self._on_add_custom_mod_clicked)
        self._upg_mod_completer_model = QStringListModel([], self)
        self._upg_mod_completer = QCompleter(self._upg_mod_completer_model, self)
        self._upg_mod_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._upg_mod_completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.upg_mod_picker_combo.setCompleter(self._upg_mod_completer)
        pick_row.addWidget(self.upg_mod_picker_combo, 1)

        self.upg_mod_min_edit = _OptionalFloatEdit(None, placeholder=t("dash.upg.min_ph"))
        self.upg_mod_min_edit.setFixedWidth(56)
        self.upg_mod_min_edit.setFixedHeight(26)
        self.upg_mod_min_edit.returnPressed.connect(self._on_add_custom_mod_clicked)
        pick_row.addWidget(self.upg_mod_min_edit)

        self.upg_mod_max_edit = _OptionalFloatEdit(None, placeholder=t("dash.upg.max_ph"))
        self.upg_mod_max_edit.setFixedWidth(56)
        self.upg_mod_max_edit.setFixedHeight(26)
        self.upg_mod_max_edit.returnPressed.connect(self._on_add_custom_mod_clicked)
        pick_row.addWidget(self.upg_mod_max_edit)

        self.upg_add_mod_btn = QPushButton(t("dash.upg.add_mod_btn"))
        self.upg_add_mod_btn.setObjectName("GoldOutlineBtn")
        self.upg_add_mod_btn.setFixedHeight(26)
        self.upg_add_mod_btn.clicked.connect(self._on_add_custom_mod_clicked)
        pick_row.addWidget(self.upg_add_mod_btn)

        self.upg_clear_mods_btn = QPushButton(t("dash.upg.clear_mods_btn"))
        self.upg_clear_mods_btn.setFixedHeight(26)
        self.upg_clear_mods_btn.clicked.connect(self.clear_custom_filters)
        pick_row.addWidget(self.upg_clear_mods_btn)
        bb_lay.addLayout(pick_row)

        self.upg_anoint_row_widget = QWidget()
        self.upg_anoint_row_widget.setStyleSheet("background:transparent;")
        self.upg_anoint_row_widget.setFixedHeight(28)
        self.upg_anoint_row_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        an_lay = QHBoxLayout(self.upg_anoint_row_widget)
        an_lay.setContentsMargins(0, 0, 0, 0)
        an_lay.setSpacing(6)

        self.upg_anoint_lbl = QLabel(t("dash.upg.anoint_lbl"))
        self.upg_anoint_lbl.setStyleSheet("color:#E2B8FF;font-size:11px;font-weight:700;background:transparent;")
        an_lay.addWidget(self.upg_anoint_lbl)

        self.upg_anoint_combo = QComboBox()
        self.upg_anoint_combo.setEditable(True)
        self.upg_anoint_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.upg_anoint_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.upg_anoint_combo.setMinimumWidth(160)
        self.upg_anoint_combo.setFixedHeight(26)
        an_edit = self.upg_anoint_combo.lineEdit()
        if an_edit is not None:
            an_edit.setPlaceholderText(t("dash.upg.anoint_ph"))
            an_edit.setClearButtonEnabled(True)
            an_edit.textEdited.connect(self._on_anoint_text_edited)
            an_edit.returnPressed.connect(self._on_add_anoint_clicked)
        self._upg_anoint_by_display: dict[str, NotablePassive] = {}
        self._upg_anoint_completer_model = QStringListModel([], self)
        self._upg_anoint_completer = QCompleter(self._upg_anoint_completer_model, self)
        self._upg_anoint_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._upg_anoint_completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._upg_anoint_completer.setMaxVisibleItems(12)
        self.upg_anoint_combo.setCompleter(self._upg_anoint_completer)
        an_lay.addWidget(self.upg_anoint_combo, 1)

        self.upg_anoint_any_btn = QPushButton(t("dash.upg.anoint_any_btn"))
        self.upg_anoint_any_btn.setToolTip(t("dash.upg.anoint_any_tip"))
        self.upg_anoint_any_btn.setFixedHeight(26)
        self.upg_anoint_any_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upg_anoint_any_btn.setStyleSheet(
            "QPushButton { background:#21172E; border:1px solid #8E56B8; border-radius:4px; "
            "color:#D8A8FF; font-size:11px; font-weight:700; padding:0px 8px; }"
            "QPushButton:hover { background:#322145; border-color:#E8C6FF; color:#FFFFFF; }"
        )
        self.upg_anoint_any_btn.clicked.connect(self._add_anoint_any)
        an_lay.addWidget(self.upg_anoint_any_btn)

        self.upg_anoint_tree_btn = QPushButton(t("dash.upg.anoint_tree_btn"))
        self.upg_anoint_tree_btn.setToolTip(t("dash.upg.anoint_tree_tip"))
        self.upg_anoint_tree_btn.setFixedHeight(26)
        self.upg_anoint_tree_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upg_anoint_tree_btn.setStyleSheet(
            "QPushButton { background:#241D13; border:1px solid #C89B3C; border-radius:4px; "
            "color:#F5D47A; font-size:11px; font-weight:700; padding:0px 9px; }"
            "QPushButton:hover { background:#362A18; border-color:#FFE591; color:#FFF6D6; }"
        )
        self.upg_anoint_tree_btn.clicked.connect(self._on_open_passive_tree_clicked)
        an_lay.addWidget(self.upg_anoint_tree_btn)

        self.upg_anoint_paste_btn = QPushButton(t("dash.upg.anoint_paste_btn"))
        self.upg_anoint_paste_btn.setToolTip(t("dash.upg.anoint_paste_tip"))
        self.upg_anoint_paste_btn.setFixedHeight(26)
        self.upg_anoint_paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upg_anoint_paste_btn.setStyleSheet(
            "QPushButton { background:#261A33; border:1px solid #8E56B8; border-radius:4px; "
            "color:#E2B8FF; font-size:11px; font-weight:700; padding:0px 10px; }"
            "QPushButton:hover { background:#352447; border-color:#E8C6FF; color:#FFFFFF; }"
        )
        self.upg_anoint_paste_btn.clicked.connect(self._on_paste_anoint_clicked)
        an_lay.addWidget(self.upg_anoint_paste_btn)

        self.upg_anoint_add_btn = QPushButton(t("dash.upg.anoint_add_btn"))
        self.upg_anoint_add_btn.setObjectName("GoldOutlineBtn")
        self.upg_anoint_add_btn.setFixedHeight(26)
        self.upg_anoint_add_btn.clicked.connect(self._on_add_anoint_clicked)
        an_lay.addWidget(self.upg_anoint_add_btn)

        self.upg_anoint_row_widget.setVisible(False)
        bb_lay.addWidget(self.upg_anoint_row_widget)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(5)
        self.upg_quick_lbl = QLabel(t("dash.upg.quick_lbl"))
        self.upg_quick_lbl.setStyleSheet("color:#8E97AD;font-size:11px;font-weight:600;background:transparent;")
        quick_row.addWidget(self.upg_quick_lbl)

        self.upg_quick_chips_host = QWidget()
        self.upg_quick_chips_host.setStyleSheet("background:transparent;")
        self.upg_quick_chips_host.setFixedHeight(24)
        self.upg_quick_chips_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.upg_quick_chips_layout = QHBoxLayout(self.upg_quick_chips_host)
        self.upg_quick_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.upg_quick_chips_layout.setSpacing(4)
        quick_row.addWidget(self.upg_quick_chips_host, 1)
        bb_lay.addLayout(quick_row)

        self.upg_builder_bar.setVisible(False)
        fs_lay.addWidget(self.upg_builder_bar)

        self.upg_filters_stack = QStackedWidget()
        self.upg_filters_scroll = QScrollArea()
        self.upg_filters_scroll.setObjectName("UpgradeFiltersScroll")
        self.upg_filters_scroll.setWidgetResizable(True)
        self.upg_filters_scroll.setMinimumHeight(48)
        self.upg_filters_scroll.setStyleSheet(
            "QScrollArea#UpgradeFiltersScroll { background-color: #131722; border: 1px solid #232A3B; border-radius: 5px; }"
        )
        self.upg_filters_scroll.viewport().setStyleSheet("background-color: #131722;")
        self.upg_filters_container = QWidget()
        self.upg_filters_container.setStyleSheet("background:transparent;")
        self.upg_filters_layout = QVBoxLayout(self.upg_filters_container)
        self.upg_filters_layout.setContentsMargins(2, 2, 2, 2)
        self.upg_filters_layout.setSpacing(2)
        self.upg_filters_scroll.setWidget(self.upg_filters_container)
        self.upg_filters_stack.addWidget(self.upg_filters_scroll)

        self.upg_custom_filters_scroll = QScrollArea()
        self.upg_custom_filters_scroll.setObjectName("UpgradeFiltersScroll")
        self.upg_custom_filters_scroll.setWidgetResizable(True)
        self.upg_custom_filters_scroll.setMinimumHeight(76)
        self.upg_custom_filters_scroll.setStyleSheet(
            "QScrollArea#UpgradeFiltersScroll { background-color: #131722; border: 1px solid #232A3B; border-radius: 5px; }"
        )
        self.upg_custom_filters_scroll.viewport().setStyleSheet("background-color: #131722;")
        self.upg_custom_filters_container = QWidget()
        self.upg_custom_filters_container.setStyleSheet("background:transparent;")
        self.upg_custom_filters_layout = QVBoxLayout(self.upg_custom_filters_container)
        self.upg_custom_filters_layout.setContentsMargins(4, 4, 4, 4)
        self.upg_custom_filters_layout.setSpacing(3)
        self.upg_custom_empty_lbl = QLabel(t("dash.upg.custom_empty_hint"))
        self.upg_custom_empty_lbl.setWordWrap(True)
        self.upg_custom_empty_lbl.setStyleSheet("color:#7E879E;font-size:11px;font-style:italic;padding:6px;")
        self.upg_custom_filters_layout.addWidget(self.upg_custom_empty_lbl)
        self.upg_custom_filters_layout.addStretch(1)
        self.upg_custom_filters_scroll.setWidget(self.upg_custom_filters_container)
        self.upg_filters_stack.addWidget(self.upg_custom_filters_scroll)

        fs_lay.addWidget(self.upg_filters_stack, 1)

        # Bulunan Yükseltmeler / Özel İlanlar Tablosu
        self.upg_results_table = QTableWidget(0, 8)
        self.upg_results_table.setHorizontalHeaderLabels([
            t("dash.upg.col.price"),
            t("dash.upg.col.gain"),
            t("dash.upg.col.cand"),
            t("dash.upg.col.primary"),
            t("dash.upg.col.diff"),
            t("dash.upg.col.lvl"),
            t("dash.upg.col.seller"),
            t("dash.upg.col.actions"),
        ])
        self.upg_results_table.setAlternatingRowColors(True)
        self.upg_results_table.verticalHeader().setVisible(False)
        self.upg_results_table.verticalHeader().setDefaultSectionSize(40)
        self.upg_results_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.upg_results_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.upg_results_table.setMouseTracking(True)
        self.upg_results_table.viewport().setMouseTracking(True)
        self.upg_results_table.viewport().installEventFilter(self)
        self._configure_resizable_table("upg_results", self.upg_results_table)
        self.upg_results_table.setMinimumHeight(110)
        self.upg_results_table.cellEntered.connect(self._on_upgrade_cell_entered)
        self.upg_results_table.cellClicked.connect(self._on_upgrade_row_clicked)
        self.upg_results_table.cellDoubleClicked.connect(self._on_upgrade_row_double_clicked)

        self.upg_v_splitter = QSplitter(Qt.Orientation.Vertical)
        self.upg_v_splitter.addWidget(self.upg_filter_studio)
        self.upg_v_splitter.addWidget(self.upg_results_table)
        self._register_splitter("upg_v", self.upg_v_splitter)
        right_col.addWidget(self.upg_v_splitter, 1)

        # Alt Kıyaslama Çubuğu
        diff_card = QFrame()
        diff_card.setObjectName("SurfaceCard")
        diff_lay = QHBoxLayout(diff_card)
        diff_lay.setContentsMargins(10, 6, 10, 6)
        diff_lay.setSpacing(8)
        self.upg_diff_lbl = QLabel(t("dash.upg.diff_default"))
        self.upg_diff_lbl.setWordWrap(True)
        self.upg_diff_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.upg_diff_lbl.setStyleSheet("color:#CFD6E6;font-size:11px;background:transparent;")
        diff_lay.addWidget(self.upg_diff_lbl, 1)
        self.upg_hideout_btn = QPushButton(t("dash.upg.hideout_btn"))
        self.upg_hideout_btn.setToolTip(t("dash.upg.hideout_tip"))
        self.upg_hideout_btn.setStyleSheet(
            "QPushButton { background-color: #132C20; border: 1px solid #2F8A5B; border-radius: 5px; "
            "padding: 5px 10px; color: #6EE7A8; font-weight: 700; }"
            "QPushButton:hover { background-color: #1A3B2B; border-color: #3DDC84; color: #B4F8D2; }"
        )
        self.upg_hideout_btn.clicked.connect(self._hideout_selected_upgrade_listing)
        diff_lay.addWidget(self.upg_hideout_btn)
        self.upg_open_listing_btn = QPushButton(t("dash.upg.open_listing_btn"))
        self.upg_open_listing_btn.clicked.connect(self._open_selected_upgrade_listing)
        diff_lay.addWidget(self.upg_open_listing_btn)
        right_col.addWidget(diff_card)

        self.upg_h_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.upg_h_splitter.addWidget(left_card)
        self.upg_h_splitter.addWidget(right_panel)
        self._register_splitter("upg_h", self.upg_h_splitter)
        up_main.addWidget(self.upg_h_splitter, 1)
        self._sync_class_combo_for_slot(self._selected_gear_slot)
        self._apply_mode_visibility()
        self.tabs.addTab(upgrade_tab, t("dash.tab.upgrade"))

        # --- Sekme 4: Craft Önerisi ---
        craft_tab = QWidget()
        cr_main = QVBoxLayout(craft_tab)
        cr_main.setContentsMargins(10, 6, 10, 6)
        cr_main.setSpacing(6)

        cr_ctrl = QFrame()
        cr_ctrl.setObjectName("GoldCard")
        cr_ctrl_lay = QVBoxLayout(cr_ctrl)
        cr_ctrl_lay.setContentsMargins(10, 5, 10, 5)
        cr_ctrl_lay.setSpacing(4)

        cr_r1 = QHBoxLayout()
        cr_r1.setSpacing(8)
        self.craft_paste_btn = QPushButton(t("dash.craft.paste_btn"))
        self.craft_paste_btn.setObjectName("GoldButton")
        self.craft_paste_btn.clicked.connect(self.craft_paste_requested.emit)
        cr_r1.addWidget(self.craft_paste_btn)

        self.craft_gear_combo = QComboBox()
        self.craft_gear_combo.addItem(t("dash.craft.gear_placeholder"), "")
        self.craft_gear_combo.setMinimumWidth(220)
        self.craft_gear_combo.currentIndexChanged.connect(self._on_craft_gear_combo_changed)
        cr_r1.addWidget(self.craft_gear_combo, 1)

        self.craft_sample_btn = QPushButton(t("dash.craft.sample_btn"))
        self.craft_sample_btn.setToolTip(t("dash.craft.sample_tip"))
        self.craft_sample_btn.clicked.connect(self.craft_load_sample_requested.emit)
        cr_r1.addWidget(self.craft_sample_btn)

        self.craft_to_upgrade_btn = QPushButton(t("dash.craft.to_upgrade_btn"))
        self.craft_to_upgrade_btn.setToolTip(t("dash.craft.to_upgrade_tip"))
        self.craft_to_upgrade_btn.clicked.connect(self._on_craft_to_upgrade_clicked)
        cr_r1.addWidget(self.craft_to_upgrade_btn)
        cr_ctrl_lay.addLayout(cr_r1)

        cr_r2 = QHBoxLayout()
        cr_r2.setSpacing(8)
        dir_frame = QFrame()
        dir_frame.setObjectName("ModeSwitchFrame")
        dir_lay = QHBoxLayout(dir_frame)
        dir_lay.setContentsMargins(2, 2, 2, 2)
        dir_lay.setSpacing(2)
        self.craft_dir_group = QButtonGroup(self)
        self.craft_dir_group.setExclusive(True)
        self.craft_dir_build_btn = QPushButton(t("dash.craft.dir.build"))
        self.craft_dir_build_btn.setObjectName("ModeTabBtn")
        self.craft_dir_build_btn.setCheckable(True)
        self.craft_dir_build_btn.setChecked(True)
        self.craft_dir_build_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.craft_dir_build_btn.clicked.connect(lambda _chk=False: self.set_craft_direction_mode("build", emit=True))
        self.craft_dir_group.addButton(self.craft_dir_build_btn)
        dir_lay.addWidget(self.craft_dir_build_btn)

        self.craft_dir_item_btn = QPushButton(t("dash.craft.dir.item"))
        self.craft_dir_item_btn.setObjectName("ModeTabBtn")
        self.craft_dir_item_btn.setCheckable(True)
        self.craft_dir_item_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.craft_dir_item_btn.clicked.connect(lambda _chk=False: self.set_craft_direction_mode("item", emit=True))
        self.craft_dir_group.addButton(self.craft_dir_item_btn)
        dir_lay.addWidget(self.craft_dir_item_btn)
        cr_r2.addWidget(dir_frame)

        self.craft_build_dna_pill = QPushButton(t("build.dna.empty"))
        self.craft_build_dna_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.craft_build_dna_pill.setToolTip(t("dash.craft.dna_pill_tip"))
        self.craft_build_dna_pill.setStyleSheet(
            "QPushButton { background-color: #18202E; border: 1px solid #35415B; border-radius: 4px;"
            " color: #C5E87E; font-size: 11px; font-weight: 600; padding: 3px 9px; }"
            "QPushButton:hover { border-color: #F3CA63; color: #F5E8C4; }"
        )
        self.craft_build_dna_pill.clicked.connect(self.open_build_tab)
        cr_r2.addWidget(self.craft_build_dna_pill)
        cr_r2.addStretch(1)

        self.craft_refresh_btn = QPushButton(t("dash.craft.refresh_btn"))
        self.craft_refresh_btn.clicked.connect(self.craft_refresh_prices_requested.emit)
        cr_r2.addWidget(self.craft_refresh_btn)
        cr_ctrl_lay.addLayout(cr_r2)

        cr_r3 = QHBoxLayout()
        cr_r3.setSpacing(8)
        self.craft_goal_lbl = QLabel(t("dash.craft.goal_lbl"))
        self.craft_goal_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        cr_r3.addWidget(self.craft_goal_lbl)

        self.craft_goal_combo = QComboBox()
        for g_key in (
            "auto",
            "phys_dps",
            "ele_dps",
            "bleed",
            "lightning",
            "fire",
            "cold",
            "chaos",
            "crit",
            "caster",
            "minion",
            "defence",
            "life_res",
        ):
            self.craft_goal_combo.addItem(t(f"dash.craft.goal.{g_key}"), g_key)
        self.craft_goal_combo.currentIndexChanged.connect(self._emit_craft_options_changed)
        cr_r3.addWidget(self.craft_goal_combo)

        self.craft_budget_lbl = QLabel(t("dash.craft.budget_lbl"))
        self.craft_budget_lbl.setStyleSheet("color:#CFD6E6;font-weight:600;background:transparent;")
        cr_r3.addWidget(self.craft_budget_lbl)

        self.craft_budget_combo = QComboBox()
        self.craft_budget_combo.addItem(t("dash.craft.budget.auto"), "auto")
        self.craft_budget_combo.addItem(t("dash.craft.budget.budget"), "budget")
        self.craft_budget_combo.addItem(t("dash.craft.budget.mid"), "mid")
        self.craft_budget_combo.addItem(t("dash.craft.budget.endgame"), "endgame")
        self.craft_budget_combo.currentIndexChanged.connect(self._emit_craft_options_changed)
        cr_r3.addWidget(self.craft_budget_combo)

        self.craft_show_expensive_chk = QCheckBox(t("dash.craft.show_expensive"))
        self.craft_show_expensive_chk.setChecked(True)
        self.craft_show_expensive_chk.setToolTip(t("dash.craft.show_expensive_tip"))
        self.craft_show_expensive_chk.toggled.connect(lambda _chk: self._render_craft_table())
        cr_r3.addWidget(self.craft_show_expensive_chk)
        cr_r3.addStretch(1)
        cr_ctrl_lay.addLayout(cr_r3)

        cr_main.addWidget(cr_ctrl)

        # Sol Özet & Sağ Adımlar (Yatay Splitter ile Boyutlandırılabilir)
        cr_left = QFrame()
        cr_left.setObjectName("SurfaceCard")
        cr_left.setMinimumWidth(230)
        cr_left_lay = QVBoxLayout(cr_left)
        cr_left_lay.setContentsMargins(10, 10, 10, 10)
        cr_left_lay.setSpacing(8)

        self.craft_item_title_lbl = QLabel(t("dash.craft.no_item_title"))
        self.craft_item_title_lbl.setWordWrap(True)
        self.craft_item_title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.craft_item_title_lbl.setStyleSheet("color:#F3CA63;font-size:14px;font-weight:700;background:transparent;")
        cr_left_lay.addWidget(self.craft_item_title_lbl)

        self.craft_item_meta_lbl = QLabel(t("dash.craft.no_item_meta"))
        self.craft_item_meta_lbl.setWordWrap(True)
        self.craft_item_meta_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.craft_item_meta_lbl.setStyleSheet("color:#9DA7BE;font-size:11px;background:transparent;")
        cr_left_lay.addWidget(self.craft_item_meta_lbl)

        cr_kpi_grid = QGridLayout()
        cr_kpi_grid.setSpacing(6)
        k1, self.craft_kpi_slots_cap, self.craft_kpi_slots = self._make_kpi_card(
            t("dash.craft.kpi.slots"), "—", "#7CE8A6"
        )
        k2, self.craft_kpi_quality_cap, self.craft_kpi_quality = self._make_kpi_card(
            t("dash.craft.kpi.quality"), "—", "#6EA8FE"
        )
        k3, self.craft_kpi_sockets_cap, self.craft_kpi_sockets = self._make_kpi_card(
            t("dash.craft.kpi.sockets"), "—", "#F3CA63"
        )
        k4, self.craft_kpi_desecrated_cap, self.craft_kpi_desecrated = self._make_kpi_card(
            t("dash.craft.kpi.abyss"), "—", "#D17CF2"
        )
        cr_kpi_grid.addWidget(k1, 0, 0)
        cr_kpi_grid.addWidget(k2, 0, 1)
        cr_kpi_grid.addWidget(k3, 1, 0)
        cr_kpi_grid.addWidget(k4, 1, 1)
        cr_left_lay.addLayout(cr_kpi_grid)

        self.craft_verdict_card = QFrame()
        self.craft_verdict_card.setObjectName("GoldCard")
        cv_lay = QVBoxLayout(self.craft_verdict_card)
        cv_lay.setContentsMargins(10, 8, 10, 8)
        cv_lay.setSpacing(4)
        self.craft_verdict_cap_lbl = QLabel(t("dash.craft.verdict_cap"))
        self.craft_verdict_cap_lbl.setStyleSheet("color:#9DA7BE;font-size:10px;font-weight:600;background:transparent;")
        cv_lay.addWidget(self.craft_verdict_cap_lbl)
        self.craft_verdict_lbl = QLabel("—")
        self.craft_verdict_lbl.setWordWrap(True)
        self.craft_verdict_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
        self.craft_verdict_lbl.setStyleSheet("color:#F5E8C4;font-size:12px;font-weight:700;background:transparent;")
        cv_lay.addWidget(self.craft_verdict_lbl)
        self.craft_safe_cost_lbl = QLabel(t("dash.craft.safe_cost_init"))
        self.craft_safe_cost_lbl.setStyleSheet("color:#F3CA63;font-size:12px;font-weight:700;background:transparent;")
        cv_lay.addWidget(self.craft_safe_cost_lbl)
        cr_left_lay.addWidget(self.craft_verdict_card)

        self.craft_mods_hdr_lbl = QLabel(t("dash.craft.mods_hdr"))
        self.craft_mods_hdr_lbl.setStyleSheet("color:#CFD6E6;font-size:11px;font-weight:700;background:transparent;")
        cr_left_lay.addWidget(self.craft_mods_hdr_lbl)

        craft_mods_scroll = QScrollArea()
        craft_mods_scroll.setObjectName("CraftModsScroll")
        craft_mods_scroll.setWidgetResizable(True)
        craft_mods_scroll.setStyleSheet(
            "QScrollArea#CraftModsScroll { background-color: #131722; border: 1px solid #232A3B; border-radius: 5px; }"
        )
        craft_mods_scroll.viewport().setStyleSheet("background-color: #131722;")
        self.craft_mods_lbl = QLabel(t("dash.craft.mods_empty"))
        self.craft_mods_lbl.setWordWrap(True)
        self.craft_mods_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.craft_mods_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.craft_mods_lbl.setStyleSheet("color:#CFD6E6;font-size:11px;padding:6px;background:transparent;")
        craft_mods_scroll.setWidget(self.craft_mods_lbl)
        cr_left_lay.addWidget(craft_mods_scroll, 1)

        cr_right = QWidget()
        cr_right.setMinimumWidth(400)
        cr_right_lay = QVBoxLayout(cr_right)
        cr_right_lay.setContentsMargins(0, 0, 0, 0)
        cr_right_lay.setSpacing(6)

        # Sub-tab switcher: Craft Planı | Soketler & Simülatör (N)
        cr_sub_bar = QHBoxLayout()
        cr_sub_bar.setSpacing(6)
        self.craft_sub_group = QButtonGroup(self)
        self.craft_sub_group.setExclusive(True)
        self.craft_sub_plan_btn = QPushButton(t("dash.craft.sub.plan"))
        self.craft_sub_plan_btn.setObjectName("ChipButton")
        self.craft_sub_plan_btn.setCheckable(True)
        self.craft_sub_plan_btn.setChecked(True)
        self.craft_sub_plan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.craft_sub_plan_btn.clicked.connect(lambda _chk=False: self._set_craft_subtab(0))
        self.craft_sub_group.addButton(self.craft_sub_plan_btn)
        cr_sub_bar.addWidget(self.craft_sub_plan_btn)

        self.craft_sub_sockets_btn = QPushButton(t("dash.craft.sub.sockets", count=0).replace("&", "&&"))
        self.craft_sub_sockets_btn.setObjectName("ChipButton")
        self.craft_sub_sockets_btn.setCheckable(True)
        self.craft_sub_sockets_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.craft_sub_sockets_btn.clicked.connect(lambda _chk=False: self._set_craft_subtab(1))
        self.craft_sub_group.addButton(self.craft_sub_sockets_btn)
        cr_sub_bar.addWidget(self.craft_sub_sockets_btn)
        cr_sub_bar.addStretch(1)
        cr_right_lay.addLayout(cr_sub_bar)

        self.craft_right_stack = QStackedWidget()

        # Page 0: Craft Planı
        cr_plan_page = QWidget()
        cr_plan_lay = QVBoxLayout(cr_plan_page)
        cr_plan_lay.setContentsMargins(0, 0, 0, 0)
        cr_plan_lay.setSpacing(6)

        self.craft_mismatch_banner = QFrame()
        self.craft_mismatch_banner.setObjectName("WarningBanner")
        cmb_lay = QHBoxLayout(self.craft_mismatch_banner)
        cmb_lay.setContentsMargins(10, 5, 10, 5)
        cmb_lay.setSpacing(8)
        self.craft_mismatch_lbl = QLabel("")
        self.craft_mismatch_lbl.setWordWrap(True)
        self.craft_mismatch_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.craft_mismatch_lbl.setStyleSheet("color:#F3CA63;background:transparent;font-size:11px;font-weight:600;")
        cmb_lay.addWidget(self.craft_mismatch_lbl, 1)
        self.craft_switch_to_item_btn = QPushButton(t("dash.craft.mismatch.switch_btn"))
        self.craft_switch_to_item_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.craft_switch_to_item_btn.clicked.connect(lambda _chk=False: self.set_craft_direction_mode("item", emit=True))
        cmb_lay.addWidget(self.craft_switch_to_item_btn)
        self.craft_mismatch_banner.hide()
        cr_plan_lay.addWidget(self.craft_mismatch_banner)

        self.craft_warning_banner = QFrame()
        self.craft_warning_banner.setObjectName("WarningBanner")
        cwb_lay = QHBoxLayout(self.craft_warning_banner)
        cwb_lay.setContentsMargins(10, 6, 10, 6)
        self.craft_warning_lbl = QLabel(t("dash.craft.warn_default"))
        self.craft_warning_lbl.setWordWrap(True)
        self.craft_warning_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.craft_warning_lbl.setStyleSheet("color:#F3CA63;background:transparent;font-size:11px;")
        cwb_lay.addWidget(self.craft_warning_lbl)
        cr_plan_lay.addWidget(self.craft_warning_banner)

        self.craft_table = QTableWidget(0, 7)
        self.craft_table.setHorizontalHeaderLabels([
            t("dash.craft.col.num"),
            t("dash.craft.col.phase"),
            t("dash.craft.col.curr"),
            t("dash.craft.col.qty"),
            t("dash.craft.col.price"),
            t("dash.craft.col.risk"),
            t("dash.craft.col.summary"),
        ])
        self.craft_table.setAlternatingRowColors(True)
        self.craft_table.setWordWrap(True)
        self.craft_table.verticalHeader().setVisible(False)
        self.craft_table.verticalHeader().setDefaultSectionSize(44)
        self.craft_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.craft_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configure_resizable_table("craft_steps", self.craft_table)
        self.craft_table.setMinimumHeight(96)
        self.craft_table.cellClicked.connect(self._on_craft_row_clicked)
        self.craft_table.cellDoubleClicked.connect(self._on_craft_row_double_clicked)

        craft_detail_card = QFrame()
        craft_detail_card.setObjectName("SurfaceCard")
        craft_detail_card.setMinimumHeight(82)
        cdc_lay = QVBoxLayout(craft_detail_card)
        cdc_lay.setContentsMargins(10, 6, 10, 6)
        cdc_lay.setSpacing(4)

        cdc_hdr = QHBoxLayout()
        cdc_hdr.setSpacing(8)
        self.craft_detail_title_lbl = QLabel(t("dash.craft.detail_title"))
        self.craft_detail_title_lbl.setWordWrap(True)
        self.craft_detail_title_lbl.setStyleSheet("color:#F3CA63;font-size:12px;font-weight:700;background:transparent;")
        cdc_hdr.addWidget(self.craft_detail_title_lbl, 1)

        self.craft_compare_sockets_btn = QPushButton(t("dash.craft.compare_sockets_btn"))
        self.craft_compare_sockets_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.craft_compare_sockets_btn.clicked.connect(lambda _chk=False: self._set_craft_subtab(1))
        self.craft_compare_sockets_btn.hide()
        cdc_hdr.addWidget(self.craft_compare_sockets_btn)

        self.craft_lookup_market_btn = QPushButton(t("dash.craft.lookup_btn"))
        self.craft_lookup_market_btn.clicked.connect(self._on_craft_lookup_market_clicked)
        cdc_hdr.addWidget(self.craft_lookup_market_btn)
        cdc_lay.addLayout(cdc_hdr)

        self.craft_detail_body_lbl = QLabel(t("dash.craft.detail_body"))
        self.craft_detail_body_lbl.setWordWrap(True)
        self.craft_detail_body_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.craft_detail_body_lbl.setStyleSheet("color:#D4DAE8;font-size:11px;background:transparent;")
        cdc_lay.addWidget(self.craft_detail_body_lbl)

        self.craft_detail_warn_lbl = QLabel("")
        self.craft_detail_warn_lbl.setWordWrap(True)
        self.craft_detail_warn_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.craft_detail_warn_lbl.setStyleSheet("color:#F48B8B;font-size:11px;font-weight:600;background:transparent;")
        self.craft_detail_warn_lbl.hide()
        cdc_lay.addWidget(self.craft_detail_warn_lbl)
        cdc_lay.addStretch(1)

        self.craft_v_splitter = QSplitter(Qt.Orientation.Vertical)
        self.craft_v_splitter.addWidget(self.craft_table)
        self.craft_v_splitter.addWidget(craft_detail_card)
        self._register_splitter("craft_v", self.craft_v_splitter)
        cr_plan_lay.addWidget(self.craft_v_splitter, 1)

        # Page 1: Soketler & Simülatör
        self.socketables_panel = SocketablesPanel()
        self.socketables_panel.lookup_market_requested.connect(self.open_market_search_for)
        self._configure_resizable_table("craft_socketables", self.socketables_panel.table)

        self.craft_right_stack.addWidget(cr_plan_page)
        self.craft_right_stack.addWidget(self.socketables_panel)
        cr_right_lay.addWidget(self.craft_right_stack, 1)

        self.craft_h_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.craft_h_splitter.addWidget(cr_left)
        self.craft_h_splitter.addWidget(cr_right)
        self._register_splitter("craft_h", self.craft_h_splitter)
        cr_main.addWidget(self.craft_h_splitter, 1)

        self.tabs.addTab(craft_tab, t("dash.tab.craft"))

        # --- Sekme 5: Stash / Satıcı RegEx & Güvenli .filter Oluşturucu ---
        regex_outer = QWidget()
        rx_outer_lay = QVBoxLayout(regex_outer)
        rx_outer_lay.setContentsMargins(10, 10, 10, 10)
        rx_outer_lay.setSpacing(8)

        rx_sub_row = QHBoxLayout()
        rx_sub_row.setSpacing(6)
        self.regex_sub_group = QButtonGroup(self)
        self.regex_sub_group.setExclusive(True)
        self.regex_sub_regex_btn = QPushButton(t("dash.regex.sub.regex"))
        self.regex_sub_regex_btn.setObjectName("ChipButton")
        self.regex_sub_regex_btn.setCheckable(True)
        self.regex_sub_regex_btn.setChecked(True)
        self.regex_sub_filter_btn = QPushButton(t("dash.regex.sub.filter"))
        self.regex_sub_filter_btn.setObjectName("ChipButton")
        self.regex_sub_filter_btn.setCheckable(True)
        self.regex_sub_group.addButton(self.regex_sub_regex_btn, 0)
        self.regex_sub_group.addButton(self.regex_sub_filter_btn, 1)
        rx_sub_row.addWidget(self.regex_sub_regex_btn)
        rx_sub_row.addWidget(self.regex_sub_filter_btn)
        rx_sub_row.addStretch(1)
        rx_outer_lay.addLayout(rx_sub_row)

        self.regex_sub_stack = QStackedWidget()
        self.regex_tab = RegexTabWidget()
        self.filter_tab = FilterTabWidget()
        self.regex_sub_stack.addWidget(self.regex_tab)
        self.regex_sub_stack.addWidget(self.filter_tab)
        self.regex_sub_group.idClicked.connect(self.regex_sub_stack.setCurrentIndex)
        rx_outer_lay.addWidget(self.regex_sub_stack, 1)
        self.tabs.addTab(regex_outer, t("dash.tab.regex"))

        # --- Sekme 6: Oturum Takibi (Session) ---
        self.session_tab = SessionTabWidget()
        self.tabs.addTab(self.session_tab, t("dash.tab.session"))

        # --- Sekme 7: Build Profili & PoB2 ---
        self.build_tab = BuildTabWidget()
        self.tabs.addTab(self.build_tab, t("dash.tab.build"))

        # --- Sekme 8: Ascendancy & Trial Bulucu ---
        self.ascendancy_tab = AscendancyTabWidget()
        self.ascendancy_tab.search_requested.connect(self.ascendancy_search_requested.emit)
        self.ascendancy_tab.open_trade_requested.connect(self.ascendancy_open_trade_requested.emit)
        self.ascendancy_tab.live_search_requested.connect(self.ascendancy_live_search_requested.emit)
        self.ascendancy_tab.open_trade_url_requested.connect(self.open_trade_url_requested.emit)
        self.ascendancy_tab.hideout_requested.connect(self.ascendancy_hideout_requested.emit)
        self._configure_resizable_table("ascendancy_results", self.ascendancy_tab.results_table)
        self._register_splitter("ascendancy_main", self.ascendancy_tab.main_splitter)
        self.tabs.addTab(self.ascendancy_tab, t("dash.tab.ascendancy"))

        # --- Sekme 9: Test & Pano Sorgula ---
        test_tab = QWidget()
        t_lay = QVBoxLayout(test_tab)
        t_lay.setContentsMargins(10, 10, 10, 10)
        t_lay.setSpacing(8)

        self.test_sample_info_lbl = QLabel(t("dash.test.info"))
        self.test_sample_info_lbl.setWordWrap(True)
        self.test_sample_info_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.test_sample_info_lbl.setStyleSheet("color:#B5BED4;background:transparent;")
        t_lay.addWidget(self.test_sample_info_lbl)

        btn_grid = QGridLayout()
        btn_grid.setSpacing(6)
        self._sample_btns.clear()
        for i, (label, (slug, text)) in enumerate(SAMPLES.items()):
            b = QPushButton(sample_label(slug, label))
            b.clicked.connect(lambda _chk=False, txt=text: self._load_sample(txt))
            btn_grid.addWidget(b, i // 3, i % 3)
            self._sample_btns.append((slug, b))
        t_lay.addLayout(btn_grid)

        self.item_text_edit = QPlainTextEdit()
        self.item_text_edit.setPlaceholderText(t("dash.test.ph"))
        t_lay.addWidget(self.item_text_edit, 1)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self.test_paste_btn = QPushButton(t("dash.test.paste_btn"))
        self.test_paste_btn.clicked.connect(self._paste_and_check)
        act_row.addWidget(self.test_paste_btn)

        self.test_check_btn = QPushButton(t("dash.test.check_btn"))
        self.test_check_btn.setObjectName("GoldButton")
        self.test_check_btn.clicked.connect(self._check_editor_text)
        act_row.addWidget(self.test_check_btn)
        act_row.addStretch(1)
        t_lay.addLayout(act_row)

        self.tabs.addTab(test_tab, t("dash.tab.test"))

        # --- Sekme 6: Geçmiş ---
        hist_tab = QWidget()
        h_lay = QVBoxLayout(hist_tab)
        h_lay.setContentsMargins(10, 10, 10, 10)
        h_lay.setSpacing(8)

        self.hist_table = QTableWidget(0, 5)
        self.hist_table.setHorizontalHeaderLabels([
            t("dash.hist.col.time"),
            t("dash.hist.col.item"),
            t("dash.hist.col.type"),
            t("dash.hist.col.ex"),
            t("dash.hist.col.league"),
        ])
        self.hist_table.setAlternatingRowColors(True)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configure_resizable_table("history", self.hist_table)
        self.hist_table.cellDoubleClicked.connect(self._on_history_double_click)
        h_lay.addWidget(self.hist_table, 1)

        self.tabs.addTab(hist_tab, t("dash.tab.history"))

        # --- Sekme 7: Ayarlar ---
        settings_tab = QWidget()
        st_outer = QVBoxLayout(settings_tab)
        st_outer.setContentsMargins(0, 0, 0, 0)

        settings_scroll = QScrollArea()
        settings_scroll.setObjectName("SettingsScroll")
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        settings_scroll.viewport().setObjectName("SettingsViewport")
        settings_scroll.setStyleSheet(
            "QScrollArea#SettingsScroll { background: transparent; border: none; } "
            "QWidget#SettingsViewport { background: transparent; } "
            "QWidget#SettingsInner { background: transparent; }"
        )

        settings_inner = QWidget()
        settings_inner.setObjectName("SettingsInner")
        s_lay = QVBoxLayout(settings_inner)
        s_lay.setContentsMargins(12, 8, 12, 8)
        s_lay.setSpacing(6)

        warn_box = QFrame()
        warn_box.setObjectName("WarningBanner")
        wb_lay = QVBoxLayout(warn_box)
        wb_lay.setContentsMargins(10, 6, 10, 6)
        self.settings_win_note_lbl = QLabel(t("dash.set.win_note"))
        self.settings_win_note_lbl.setWordWrap(True)
        self.settings_win_note_lbl.setStyleSheet("color:#F3CA63;background:transparent;")
        wb_lay.addWidget(self.settings_win_note_lbl)
        s_lay.addWidget(warn_box)

        form = QFormLayout()
        form.setSpacing(5)
        self._settings_form_labels.clear()

        def _add_form_row(key: str, field: QWidget | QHBoxLayout | QVBoxLayout) -> None:
            lbl = QLabel(t(key))
            lbl.setStyleSheet("background:transparent;")
            self._settings_form_labels[key] = lbl
            form.addRow(lbl, field)

        self.lang_combo = QComboBox()
        for code, disp in SUPPORTED_LANGUAGES:
            self.lang_combo.addItem(disp, code)
        self.lang_combo.currentIndexChanged.connect(self._on_language_combo_changed)
        _add_form_row("dash.set.lbl.language", self.lang_combo)

        self.league_combo = QComboBox()
        self.league_combo.addItem(t("dash.set.league_auto"), "auto")
        _add_form_row("dash.set.lbl.league", self.league_combo)

        self.hk_check_edit = QLineEdit()
        self.hk_trade_edit = QLineEdit()
        self.hk_quick_edit = QLineEdit()
        self.hk_dashboard_edit = QLineEdit()
        self.hk_hideout_edit = QLineEdit()
        self.hideout_map_chk = QCheckBox(t("dash.set.chk.hideout_map"))
        _add_form_row("dash.set.lbl.hk_check", self.hk_check_edit)
        _add_form_row("dash.set.lbl.hk_trade", self.hk_trade_edit)
        _add_form_row("dash.set.lbl.hk_quick", self.hk_quick_edit)
        _add_form_row("dash.set.lbl.hk_dash", self.hk_dashboard_edit)
        _add_form_row("dash.set.lbl.hk_hideout", self.hk_hideout_edit)
        _add_form_row("dash.set.lbl.hideout_map", self.hideout_map_chk)

        op_row = QHBoxLayout()
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(45, 100)
        self.opacity_val_lbl = QLabel("94%")
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_val_lbl.setText(f"{v}%"))
        op_row.addWidget(self.opacity_slider, 1)
        op_row.addWidget(self.opacity_val_lbl)
        _add_form_row("dash.set.lbl.ovl_opac", op_row)

        self.dash_overlay_chk = QCheckBox(t("dash.set.chk.dash_ovl"))
        _add_form_row("dash.set.lbl.dash_ovl", self.dash_overlay_chk)

        dop_row = QHBoxLayout()
        self.dash_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.dash_opacity_slider.setRange(55, 100)
        self.dash_opacity_val_lbl = QLabel("95%")
        self.dash_opacity_slider.valueChanged.connect(lambda v: self.dash_opacity_val_lbl.setText(f"{v}%"))
        dop_row.addWidget(self.dash_opacity_slider, 1)
        dop_row.addWidget(self.dash_opacity_val_lbl)
        _add_form_row("dash.set.lbl.dash_opac", dop_row)

        self.ingame_dock_chk = QCheckBox(t("dash.set.chk.dock"))
        _add_form_row("dash.set.lbl.dock", self.ingame_dock_chk)

        self.session_hud_chk = QCheckBox(t("dash.set.session_hud_en"))
        form.addRow(QLabel(""), self.session_hud_chk)

        hud_opts_row = QHBoxLayout()
        hud_opts_row.setSpacing(12)
        self.hud_show_chaos_chk = QCheckBox(t("dash.set.hud_chaos"))
        self.hud_show_zone_chk = QCheckBox(t("dash.set.hud_zone"))
        self.hud_show_deaths_chk = QCheckBox(t("dash.set.hud_deaths"))
        self.hud_show_build_chk = QCheckBox(t("dash.set.hud_build"))
        hud_opts_row.addWidget(self.hud_show_chaos_chk)
        hud_opts_row.addWidget(self.hud_show_zone_chk)
        hud_opts_row.addStretch(1)
        form.addRow(QLabel(""), hud_opts_row)

        hud_opts_row2 = QHBoxLayout()
        hud_opts_row2.setSpacing(12)
        hud_opts_row2.addWidget(self.hud_show_deaths_chk)
        hud_opts_row2.addWidget(self.hud_show_build_chk)
        hud_opts_row2.addStretch(1)
        form.addRow(QLabel(""), hud_opts_row2)

        watcher_opts_row = QHBoxLayout()
        watcher_opts_row.setSpacing(10)
        self.watcher_enabled_chk = QCheckBox(t("dash.set.watcher_en"))
        self.watcher_interval_lbl = QLabel(t("dash.set.watcher_int"))
        self.watcher_interval_lbl.setStyleSheet("background:transparent;")
        self.watcher_interval_spin = DarkSpinBox()
        self.watcher_interval_spin.setRange(45, 300)
        self.watcher_interval_spin.setSuffix(" s")
        self.watcher_interval_spin.setMinimumWidth(82)
        watcher_opts_row.addWidget(self.watcher_enabled_chk)
        watcher_opts_row.addWidget(self.watcher_interval_lbl)
        watcher_opts_row.addWidget(self.watcher_interval_spin)
        watcher_opts_row.addStretch(1)
        form.addRow(QLabel(""), watcher_opts_row)

        cl_row = QHBoxLayout()
        cl_row.setSpacing(6)
        self.client_log_edit = QLineEdit()
        self.client_log_edit.setPlaceholderText(t("dash.set.client_log_ph"))
        self.client_log_browse_btn = QPushButton(t("dash.set.client_log_browse"))
        self.client_log_browse_btn.clicked.connect(self._browse_client_log_settings)
        cl_row.addWidget(self.client_log_edit, 1)
        cl_row.addWidget(self.client_log_browse_btn)
        _add_form_row("dash.set.client_log_lbl", cl_row)

        self.instant_only_chk = QCheckBox(t("dash.set.chk.instant"))
        _add_form_row("dash.set.lbl.instant", self.instant_only_chk)

        self.roll_ratio_spin = DarkDoubleSpinBox()
        self.roll_ratio_spin.setRange(50.0, 100.0)
        self.roll_ratio_spin.setSuffix("%")
        self.roll_ratio_spin.setDecimals(0)
        _add_form_row("dash.set.lbl.roll", self.roll_ratio_spin)

        self.char_level_spin = DarkSpinBox()
        self.char_level_spin.setRange(0, 100)
        self.char_level_spin.setSpecialValueText(t("dash.set.char_lvl_zero"))
        self.char_level_spin.valueChanged.connect(self._sync_settings_lvl_to_upg)
        _add_form_row("dash.set.lbl.char_lvl", self.char_level_spin)

        self.account_name_edit = QLineEdit()
        self.account_name_edit.setPlaceholderText(t("dash.set.acct_ph"))
        self.account_name_edit.textChanged.connect(self._sync_settings_to_shop_account)
        _add_form_row("dash.set.lbl.acct", self.account_name_edit)

        poe_col = QVBoxLayout()
        poe_col.setSpacing(6)
        poe_row = QHBoxLayout()
        poe_row.setSpacing(6)
        self.poesessid_edit = QLineEdit()
        self.poesessid_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.poesessid_edit.setPlaceholderText(t("dash.set.poesessid_ph"))
        poe_row.addWidget(self.poesessid_edit, 1)

        self.poesessid_eye_btn = QPushButton("👁")
        self.poesessid_eye_btn.setCheckable(True)
        self.poesessid_eye_btn.setFixedWidth(34)
        self.poesessid_eye_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.poesessid_eye_btn.setToolTip(t("dash.set.poesessid_eye_tip"))
        self.poesessid_eye_btn.toggled.connect(self._on_poesessid_eye_toggled)
        poe_row.addWidget(self.poesessid_eye_btn)

        self.poesessid_help_btn = QPushButton(t("dash.set.poesessid_help_hide"))
        self.poesessid_help_btn.setCheckable(True)
        self.poesessid_help_btn.setChecked(True)
        self.poesessid_help_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.poesessid_help_btn.toggled.connect(self._on_poesessid_guide_toggled)
        poe_row.addWidget(self.poesessid_help_btn)

        self.poesessid_save_btn = QPushButton(t("dash.set.poesessid_save_btn"))
        self.poesessid_save_btn.setObjectName("GoldButton")
        self.poesessid_save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.poesessid_save_btn.clicked.connect(self._on_poesessid_save_clicked)
        poe_row.addWidget(self.poesessid_save_btn)
        poe_col.addLayout(poe_row)

        self.poesessid_status_lbl = QLabel("")
        self.poesessid_status_lbl.setStyleSheet("color:#6EE7A8;font-size:11px;font-weight:600;background:transparent;")
        self.poesessid_status_lbl.hide()
        poe_col.addWidget(self.poesessid_status_lbl)

        self.poesessid_guide_card = QFrame()
        self.poesessid_guide_card.setObjectName("PoeSessIdGuideCard")
        self.poesessid_guide_card.setStyleSheet(
            "QFrame#PoeSessIdGuideCard {"
            "  background-color: #131826;"
            "  border: 1px solid #4E4026;"
            "  border-radius: 6px;"
            "}"
        )
        pg_lay = QVBoxLayout(self.poesessid_guide_card)
        pg_lay.setContentsMargins(12, 10, 12, 10)
        pg_lay.setSpacing(6)

        pg_hdr_row = QHBoxLayout()
        pg_hdr_row.setSpacing(8)
        self.poesessid_guide_title_lbl = QLabel(t("dash.set.poesessid_guide_title"))
        self.poesessid_guide_title_lbl.setStyleSheet(
            "color:#F0CF7F;font-size:12px;font-weight:700;background:transparent;"
        )
        pg_hdr_row.addWidget(self.poesessid_guide_title_lbl, 1)

        self.poesessid_open_site_btn = QPushButton(t("dash.set.poesessid_open_site"))
        self.poesessid_open_site_btn.setObjectName("GoldOutlineBtn")
        self.poesessid_open_site_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.poesessid_open_site_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://pathofexile2.com"))
        )
        pg_hdr_row.addWidget(self.poesessid_open_site_btn)
        pg_lay.addLayout(pg_hdr_row)

        self.poesessid_guide_intro_lbl = QLabel(t("dash.set.poesessid_guide_intro"))
        self.poesessid_guide_intro_lbl.setWordWrap(True)
        self.poesessid_guide_intro_lbl.setStyleSheet(
            "color:#B9C2D4;font-size:11px;background:transparent;"
        )
        pg_lay.addWidget(self.poesessid_guide_intro_lbl)

        self.poesessid_guide_steps_lbl = QLabel(t("dash.set.poesessid_guide_steps"))
        self.poesessid_guide_steps_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.poesessid_guide_steps_lbl.setWordWrap(True)
        self.poesessid_guide_steps_lbl.setStyleSheet(
            "color:#E4E9F4;font-size:11px;line-height:145%;background:transparent;"
        )
        pg_lay.addWidget(self.poesessid_guide_steps_lbl)

        self.poesessid_guide_warn_lbl = QLabel(t("dash.set.poesessid_guide_warn"))
        self.poesessid_guide_warn_lbl.setWordWrap(True)
        self.poesessid_guide_warn_lbl.setStyleSheet(
            "color:#E6B566;font-size:11px;font-weight:600;background:transparent;"
        )
        pg_lay.addWidget(self.poesessid_guide_warn_lbl)

        poe_col.addWidget(self.poesessid_guide_card)
        _add_form_row("dash.set.lbl.poesessid", poe_col)

        self.show_start_chk = QCheckBox(t("dash.set.chk.start"))
        _add_form_row("dash.set.lbl.start", self.show_start_chk)

        news_row = QVBoxLayout()
        news_row.setSpacing(4)
        self.show_news_ticker_chk = QCheckBox(t("dash.set.show_news_ticker"))
        self.show_news_ticker_chk.setChecked(True)
        self.maint_alerts_chk = QCheckBox(t("dash.set.maint_alerts"))
        self.maint_alerts_chk.setChecked(True)
        news_row.addWidget(self.show_news_ticker_chk)
        news_row.addWidget(self.maint_alerts_chk)
        _add_form_row("dash.set.lbl.news", news_row)


        upd_col = QVBoxLayout()
        upd_col.setSpacing(6)
        self.auto_update_chk = QCheckBox(t("dash.set.chk.auto_update"))
        self.auto_update_chk.setChecked(True)
        self.show_whats_new_chk = QCheckBox(t("dash.set.chk.whats_new"))
        self.show_whats_new_chk.setChecked(True)
        upd_col.addWidget(self.auto_update_chk)
        upd_col.addWidget(self.show_whats_new_chk)

        upd_btn_row = QHBoxLayout()
        upd_btn_row.setSpacing(8)
        self.ver_badge_lbl = QLabel(t("dash.set.ver_badge", ver=__version__))
        self.ver_badge_lbl.setObjectName("GoldPill")
        self.check_upd_btn = QPushButton(t("dash.set.check_upd_btn"))
        self.check_upd_btn.clicked.connect(self.check_updates_requested.emit)
        self.whats_new_btn = QPushButton(t("dash.set.whats_new_btn"))
        self.whats_new_btn.clicked.connect(self.whats_new_requested.emit)
        self.upd_status_lbl = QLabel("")
        self.upd_status_lbl.setStyleSheet("color:#9DA7BE;background:transparent;font-size:11px;")
        upd_btn_row.addWidget(self.ver_badge_lbl)
        upd_btn_row.addWidget(self.check_upd_btn)
        upd_btn_row.addWidget(self.whats_new_btn)
        upd_btn_row.addWidget(self.upd_status_lbl, 1)
        upd_col.addLayout(upd_btn_row)

        data_btn_row = QHBoxLayout()
        data_btn_row.setSpacing(8)
        self.data_ver_badge_lbl = QLabel(t("dash.set.data_badge_bundled"))
        self.data_ver_badge_lbl.setObjectName("SubBadge")
        self.check_data_upd_btn = QPushButton(t("dash.set.data_upd_btn"))
        self.check_data_upd_btn.setToolTip(t("dash.set.data_upd_btn_tip"))
        self.check_data_upd_btn.clicked.connect(self.check_data_update_requested.emit)
        self.reset_data_btn = QPushButton(t("dash.set.data_reset_btn"))
        self.reset_data_btn.setObjectName("GhostBtn")
        self.reset_data_btn.setEnabled(False)
        self.reset_data_btn.clicked.connect(self.reset_data_pack_requested.emit)
        self.data_upd_status_lbl = QLabel("")
        self.data_upd_status_lbl.setStyleSheet("color:#9DA7BE;background:transparent;font-size:11px;")
        data_btn_row.addWidget(self.data_ver_badge_lbl)
        data_btn_row.addWidget(self.check_data_upd_btn)
        data_btn_row.addWidget(self.reset_data_btn)
        data_btn_row.addWidget(self.data_upd_status_lbl, 1)
        upd_col.addLayout(data_btn_row)
        _add_form_row("dash.set.lbl.updates", upd_col)

        s_lay.addLayout(form)

        # --- Faz 1: Jackpot Uyarıları ---
        alerts_card = QFrame()
        alerts_card.setObjectName("SurfaceCard")
        al_lay = QVBoxLayout(alerts_card)
        al_lay.setContentsMargins(10, 8, 10, 8)
        al_lay.setSpacing(6)
        self.alerts_hdr_lbl = QLabel(t("dash.set.alerts_hdr"))
        self.alerts_hdr_lbl.setStyleSheet("color:#F3CA63;font-size:12px;font-weight:700;background:transparent;")
        al_lay.addWidget(self.alerts_hdr_lbl)
        self.alerts_enabled_chk = QCheckBox(t("dash.set.alerts_en"))
        al_lay.addWidget(self.alerts_enabled_chk)
        al_thresh = QHBoxLayout()
        al_thresh.setSpacing(10)
        self.alerts_mid_lbl = QLabel(t("dash.set.alerts_mid"))
        self.alerts_mid_lbl.setStyleSheet("background:transparent;")
        self.alerts_mid_spin = DarkDoubleSpinBox()
        self.alerts_mid_spin.setRange(1.0, 10000.0)
        self.alerts_mid_spin.setDecimals(1)
        self.alerts_mid_spin.setSuffix(" Ex")
        self.alerts_high_lbl = QLabel(t("dash.set.alerts_high"))
        self.alerts_high_lbl.setStyleSheet("background:transparent;")
        self.alerts_high_spin = DarkDoubleSpinBox()
        self.alerts_high_spin.setRange(0.1, 500.0)
        self.alerts_high_spin.setDecimals(2)
        self.alerts_high_spin.setSingleStep(0.1)
        self.alerts_high_spin.setSuffix(" Div")
        al_thresh.addWidget(self.alerts_mid_lbl)
        al_thresh.addWidget(self.alerts_mid_spin)
        al_thresh.addWidget(self.alerts_high_lbl)
        al_thresh.addWidget(self.alerts_high_spin)
        al_thresh.addStretch(1)
        al_lay.addLayout(al_thresh)
        s_lay.addWidget(alerts_card)

        # --- Faz 1: Hızlı Sohbet Yanıtları (ToS Onaylı — Varsayılan Kapalı) ---
        macros_card = QFrame()
        macros_card.setObjectName("SurfaceCard")
        mc_lay = QVBoxLayout(macros_card)
        mc_lay.setContentsMargins(10, 8, 10, 8)
        mc_lay.setSpacing(5)
        self.macros_hdr_lbl = QLabel(t("dash.set.macros_hdr"))
        self.macros_hdr_lbl.setStyleSheet("color:#F3CA63;font-size:12px;font-weight:700;background:transparent;")
        mc_lay.addWidget(self.macros_hdr_lbl)
        self.chat_macros_chk = QCheckBox(t("dash.set.macros_en"))
        mc_lay.addWidget(self.chat_macros_chk)
        self.macros_warn_lbl = QLabel(t("dash.set.macros_warn"))
        self.macros_warn_lbl.setWordWrap(True)
        self.macros_warn_lbl.setStyleSheet("color:#E6B84C;font-size:11px;background:transparent;")
        mc_lay.addWidget(self.macros_warn_lbl)
        self.quick_replies_edit = QPlainTextEdit()
        self.quick_replies_edit.setFixedHeight(70)
        self.quick_replies_edit.setPlaceholderText(t("dash.set.macros_ph"))
        mc_lay.addWidget(self.quick_replies_edit)
        s_lay.addWidget(macros_card)

        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        self.save_btn = QPushButton(t("dash.set.save_btn"))
        self.save_btn.setObjectName("GoldButton")
        self.save_btn.clicked.connect(self._save_settings)
        self.settings_reset_layout_btn = QPushButton(t("dash.set.reset_btn"))
        self.settings_reset_layout_btn.setToolTip(t("dash.set.reset_tip"))
        self.settings_reset_layout_btn.clicked.connect(self.reset_ui_layout)
        self.save_status_lbl = QLabel("")
        self.save_status_lbl.setStyleSheet("color:#3DDC84;background:transparent;")
        save_row.addWidget(self.save_btn)
        save_row.addWidget(self.settings_reset_layout_btn)
        save_row.addWidget(self.save_status_lbl)
        save_row.addStretch(1)
        s_lay.addLayout(save_row)
        s_lay.addStretch(1)

        settings_scroll.setWidget(settings_inner)
        st_outer.addWidget(settings_scroll)
        self.tabs.addTab(settings_tab, t("dash.tab.settings"))

    @staticmethod
    def _set_combo_labels(combo: QComboBox, mapping: dict[Any, str]) -> None:
        cur_data = combo.currentData()
        combo.blockSignals(True)
        for i in range(combo.count()):
            data = combo.itemData(i)
            if data in mapping:
                combo.setItemText(i, mapping[data])
        idx = combo.findData(cur_data)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _on_language_combo_changed(self, _idx: int = 0) -> None:
        raw_lang = str(self.lang_combo.currentData() or "tr")
        normalized = set_language(raw_lang)
        if normalized != self.config.language:
            self.config.language = normalized
        self.retranslate_ui()
        self.language_changed.emit(normalized)

    def retranslate_ui(self) -> None:
        self.setWindowTitle(t("dash.title"))
        self.brand_lbl.setText(t("dash.brand"))
        self.overlay_mode_btn.setText(
            t("dash.btn.overlay_on") if self._overlay_mode else t("dash.btn.overlay_off")
        )
        self.overlay_mode_btn.setToolTip(t("dash.tip.overlay_mode"))
        self.hide_to_game_btn.setText(t("dash.btn.hide_to_game"))
        self.hide_to_game_btn.setToolTip(t("dash.tip.hide_to_game"))
        self.refresh_btn.setText(t("dash.btn.refresh"))
        self.reset_layout_btn.setText(t("dash.btn.reset_layout"))
        self.reset_layout_btn.setToolTip(t("dash.tip.reset_layout"))
        if hasattr(self, "btn_cheat"):
            self.btn_cheat.setText(t("dock.btn.cheat"))
            self.btn_cheat.setToolTip(t("cs.open_tip"))

        if self._last_rates is not None:
            self.set_rates_header(self._last_rates)
        else:
            self.ticker_lbl.setText(t("dash.ticker.loading"))
            self.league_badge.setText(t("dash.league_badge", league="—"))
        if hasattr(self, "news_ticker"):
            self.news_ticker.retranslate_ui()

        tab_keys = (
            "dash.tab.market",
            "dash.tab.shop",
            "dash.tab.upgrade",
            "dash.tab.craft",
            "dash.tab.regex",
            "dash.tab.session",
            "dash.tab.build",
            "dash.tab.ascendancy",
            "dash.tab.test",
            "dash.tab.history",
            "dash.tab.settings",
        )
        for idx, key in enumerate(tab_keys):
            if idx < self.tabs.count():
                self.tabs.setTabText(idx, t(key))

        # Market Explorer tab
        if hasattr(self, "market_sub_prices_btn"):
            self.market_sub_prices_btn.setText(t("dash.mkt.sub.prices"))
            self.market_sub_exchange_btn.setText(t("dash.mkt.sub.exchange"))
        if hasattr(self, "exchange_tab"):
            self.exchange_tab.retranslate_ui()
        cat_data = self.cat_combo.currentData() or "ALL"
        self.cat_combo.blockSignals(True)
        self.cat_combo.clear()
        self.cat_combo.addItem(t("cat.ALL"), "ALL")
        for cat in ALL_EXCHANGE_CATEGORIES + ALL_STASH_CATEGORIES:
            self.cat_combo.addItem(category_label(cat), cat)
        cat_idx = self.cat_combo.findData(cat_data)
        if cat_idx >= 0:
            self.cat_combo.setCurrentIndex(cat_idx)
        self.cat_combo.blockSignals(False)

        if hasattr(self, "open_live_market_btn"):
            self._refresh_live_alert_controls()
        self.market_search.setPlaceholderText(t("dash.mkt.ph"))
        self.all_cats_chk.setText(t("dash.mkt.all_cats"))
        self.all_cats_chk.setToolTip(t("dash.mkt.all_cats_tip"))
        if hasattr(self, "market_live_btn"):
            self.market_live_btn.setText(t("dash.mkt.live_btn"))
            self.market_live_btn.setToolTip(t("dash.mkt.live_tip"))
        self.show_overlay_btn.setText(t("dash.mkt.show_overlay"))
        self.market_table.setHorizontalHeaderLabels([
            t("dash.mkt.col.item"),
            t("dash.mkt.col.cat"),
            t("dash.mkt.col.ex"),
            t("dash.mkt.col.div"),
            t("dash.mkt.col.chaos"),
            t("dash.mkt.col.chg"),
            t("dash.mkt.col.vol"),
        ])
        if hasattr(self, "market_live_title_lbl"):
            self.market_live_title_lbl.setText(t("dash.mkt.live_title"))
            self.market_live_instant_chk.setText(t("dash.mkt.live_instant"))
            self.market_live_watch_btn.setText(t("dash.mkt.live_watch_btn"))
            self.market_live_watch_btn.setToolTip(t("dash.mkt.live_watch_tip"))
            self.market_live_open_btn.setText(t("dash.mkt.live_open_btn"))
            self.market_live_open_btn.setToolTip(t("dash.mkt.live_open_tip"))
            if hasattr(self, "market_live_query_badge"):
                self.market_live_query_badge.setToolTip(t("dash.mkt.roll.query_badge_tip"))
            if hasattr(self, "market_roll_clear_btn"):
                self.market_roll_clear_btn.setText(t("dash.mkt.roll.clear"))
                self.market_roll_apply_btn.setText(t("dash.mkt.roll.apply"))
                self.market_roll_apply_btn.setToolTip(t("dash.mkt.roll.apply_tip"))
                cur_sk = int(self.market_roll_sockets_combo.currentData() or 0)
                self.market_roll_sockets_combo.setItemText(0, t("dash.mkt.roll.sockets_any"))
                for idx_sk, val_sk in enumerate((2, 3, 4), start=1):
                    if idx_sk < self.market_roll_sockets_combo.count():
                        self.market_roll_sockets_combo.setItemText(idx_sk, t("dash.mkt.roll.sockets_min", n=val_sk))
                pos_sk = self.market_roll_sockets_combo.findData(cur_sk)
                if pos_sk >= 0:
                    self.market_roll_sockets_combo.setCurrentIndex(pos_sk)
                self.market_roll_corrupt_toggle.retranslate_ui()
                self._update_market_roll_badge()
                self._refresh_market_roll_rows(preserve_values=True)
            self.market_live_table.setHorizontalHeaderLabels([
                t("dash.mkt.live_col.price"),
                t("dash.mkt.live_col.seller"),
                t("dash.mkt.live_col.age"),
                t("dash.mkt.live_col.summary"),
                t("dash.mkt.live_col.actions"),
            ])
            if hasattr(self, "market_detail_hover_box"):
                self.market_detail_hover_box.setToolTip(t("dash.mkt.icon_hover_tip"))
            self._market_detail_cache.clear()
            self._market_detail_failed.clear()
            if self._market_selected_quote is not None:
                self._show_market_quote_detail(self._market_selected_quote)
            else:
                self.market_detail_title.setText(t("dash.mkt.chart_title"))
                self.market_history_chart.update()
        if self._market_rows:
            self.set_market_rows(self._market_rows)

        # Shop Tracker tab
        if hasattr(self, "shop_sub_listings_btn"):
            self.shop_sub_listings_btn.setText(t("dash.shop.sub.listings"))
            self.shop_sub_ledger_btn.setText(t("dash.shop.sub.ledger"))
        if hasattr(self, "shop_sub_watcher_btn"):
            self.shop_sub_watcher_btn.setText(t("dash.shop.sub.watcher"))
        if hasattr(self, "ledger_tab"):
            self.ledger_tab.retranslate_ui()
        if hasattr(self, "watcher_tab"):
            self.watcher_tab.retranslate_ui()
        self.shop_acct_lbl.setText(t("dash.shop.acct_lbl"))
        self.shop_account_edit.setPlaceholderText(t("dash.shop.acct_ph"))
        self.shop_scan_btn.setText(
            t("dash.shop.scan") if self.shop_scan_btn.isEnabled() else t("dash.shop.scanning")
        )
        self.shop_batch_btn.setText(t("dash.shop.stop") if self._shop_batch_running else t("dash.shop.batch"))
        self.shop_batch_btn.setToolTip(t("dash.shop.batch_tip"))
        self.shop_site_btn.setText(t("dash.shop.site"))
        self.kpi_total_cap.setText(t("dash.shop.kpi.total_cap"))
        self.kpi_under_cap.setText(t("dash.shop.kpi.under_cap"))
        self.kpi_over_cap.setText(t("dash.shop.kpi.over_cap"))
        self.kpi_sold_cap.setText(t("dash.shop.kpi.sold_cap"))
        self.shop_table.setHorizontalHeaderLabels([
            t("dash.shop.col.tab"),
            t("dash.shop.col.item"),
            t("dash.shop.col.listed"),
            t("dash.shop.col.market"),
            t("dash.shop.col.diff"),
            t("dash.shop.col.status"),
            t("dash.shop.col.age"),
            t("dash.shop.col.sug"),
        ])
        self.shop_compare_row_btn.setText(t("dash.shop.btn.cmp"))
        self.shop_overlay_row_btn.setText(t("dash.shop.btn.ovl"))
        self.shop_copy_bo_btn.setText(t("dash.shop.btn.copy_bo"))
        self.shop_open_item_trade_btn.setText(t("dash.shop.btn.similar"))
        self.shop_highlight_btn.setText(t("dash.shop.btn.highlight"))
        self.shop_highlight_btn.setToolTip(t("dash.shop.btn.highlight_tip"))
        self.shop_heatmap_btn.setText(t("dash.shop.btn.heatmap"))
        self.shop_heatmap_btn.setToolTip(t("dash.shop.btn.heatmap_tip"))
        if hasattr(self, "shop_triage_btn"):
            self.shop_triage_btn.setText(t("dash.shop.btn.triage"))
            self.shop_triage_btn.setToolTip(t("dash.shop.btn.triage_tip"))
        self.shop_reprice_btn.setText(t("dash.shop.btn.reprice"))
        self.shop_reprice_btn.setToolTip(t("dash.shop.btn.reprice_tip"))
        self.shop_calibrate_btn.setText(t("dash.shop.btn.calibrate"))
        self.shop_calibrate_btn.setToolTip(t("dash.shop.btn.calibrate_tip"))
        self.shop_dbl_hint_lbl.setText(t("dash.shop.dbl_hint"))
        self.sold_hdr_lbl.setText(t("dash.shop.sold_hdr"))
        self.sold_table.setHorizontalHeaderLabels([
            t("dash.shop.sold.col.item"),
            t("dash.shop.sold.col.tab"),
            t("dash.shop.sold.col.price"),
            t("dash.shop.sold.col.dur"),
            t("dash.shop.sold.col.hint"),
        ])
        if self._shop_scan_result is not None:
            self.set_shop_result(self._shop_scan_result)
        else:
            if self.shop_tab_combo.count() > 0:
                self.shop_tab_combo.setItemText(0, t("dash.shop.all_tabs"))
            self.kpi_total_val.setText(t("dash.shop.kpi.total_init"))
            self.kpi_under_val.setText(t("dash.shop.kpi.zero_items"))
            self.kpi_over_val.setText(t("dash.shop.kpi.zero_items"))
            self.kpi_sold_val.setText(t("dash.shop.kpi.zero_sales"))
            if self._shop_status_is_default:
                self.shop_status_lbl.setText(t("dash.shop.hint_default"))

        # Upgrade Finder tab
        self.upg_left_hdr_lbl.setText(t("dash.upg.left_hdr"))
        self.upg_view_doll_btn.setText(t("dash.upg.view.doll"))
        self.upg_view_list_btn.setText(t("dash.upg.view.list"))
        self.upg_left_hint_lbl.setText(t("dash.upg.left_hint_doll"))
        self.upg_chip_jewel.setText(t("dash.upg.chip_jewel"))
        self.upg_chip_other.setText(t("dash.upg.chip_other"))
        self.gear_list_table.setHorizontalHeaderLabels([
            t("dash.upg.gear_col.slot"),
            t("dash.upg.gear_col.item"),
        ])
        self.upg_paste_btn.setText(t("dash.upg.paste_btn"))
        self.upg_paste_slot_btn.setText(t("dash.upg.paste_slot_btn"))
        self.upg_sample_btn.setText(t("dash.upg.sample_btn"))
        self.upg_sample_btn.setToolTip(t("dash.upg.sample_tip"))
        self.upg_remove_btn.setText(t("dash.upg.remove_btn"))

        self.upg_mode_upgrade_btn.setText(t("dash.upg.mode.upgrade"))
        self.upg_mode_custom_btn.setText(t("dash.upg.mode.custom"))
        self.upg_class_lbl.setText(t("dash.upg.class_lbl"))
        cur_cls = self._selected_custom_class()
        self._sync_class_combo_for_slot(self._selected_gear_slot, preferred_class=cur_cls)

        self.upg_budget_lbl.setText(t("dash.upg.budget_lbl"))
        self._set_combo_labels(
            self.upg_currency_combo,
            {
                "exalted_eq": t("dash.upg.cur.ex_eq"),
                "exalted": t("dash.upg.cur.ex_only"),
                "divine": t("dash.upg.cur.div"),
                "chaos": t("dash.upg.cur.chaos"),
            },
        )
        self.upg_lvl_lbl.setText(t("dash.upg.max_lvl_lbl"))
        self.upg_max_lvl_spin.setSpecialValueText(t("dash.upg.unlimited"))
        self.upg_max_lvl_spin.setToolTip(t("dash.upg.max_lvl_tip"))
        self.upg_gain_lbl.setText(t("dash.upg.min_gain_lbl"))
        self._set_combo_labels(self.upg_gain_combo, {0.0: t("dash.upg.gain.ge0")})
        self.upg_rarity_lbl.setText(t("dash.upg.rarity_lbl"))
        self._set_combo_labels(
            self.upg_rarity_combo,
            {
                "nonunique": t("dash.upg.rarity.nonunique"),
                "rare": t("dash.upg.rarity.rare"),
                "magic": t("dash.upg.rarity.magic"),
                "normal": t("dash.upg.rarity.normal"),
                "unique": t("dash.upg.rarity.unique"),
                "any": t("dash.upg.rarity.any"),
            },
        )
        self.upg_metric_lbl.setText(t("dash.upg.metric_lbl"))
        self._set_combo_labels(
            self.upg_metric_combo,
            {
                "auto": t("dash.upg.metric.auto"),
                "dps": t("dash.upg.metric.dps"),
                "pdps": t("dash.upg.metric.pdps"),
                "edps": t("dash.upg.metric.edps"),
                "defence": t("dash.upg.metric.defence"),
                "life_res": t("dash.upg.metric.life_res"),
            },
        )
        self.upg_match_lbl.setText(t("dash.upg.match_lbl"))
        self._set_combo_labels(
            self.upg_match_mode_combo,
            {
                True: t("dash.upg.match.and"),
                False: t("dash.upg.match.count"),
            },
        )
        self.upg_sort_lbl.setText(t("dash.upg.sort_lbl"))
        self._sync_sort_combo(preserve_value=True)
        self.upg_instant_chk.setText(t("dash.upg.instant_chk"))
        self.upg_uniques_chk.setText(t("dash.upg.uniques_chk"))
        self.upg_same_base_chk.setText(t("dash.upg.same_base_chk"))
        self.upg_name_lbl.setText(t("dash.upg.name_lbl"))
        name_edit = self.upg_name_combo.lineEdit()
        if name_edit is not None:
            name_edit.setPlaceholderText(t("dash.upg.name_ph"))
        self.upg_fill_base_btn.setText(t("dash.upg.fill_base_btn"))
        self.upg_fill_base_btn.setToolTip(t("dash.upg.fill_base_tip"))
        if self.upg_search_btn.isEnabled():
            self.upg_search_btn.setText(
                t("dash.upg.custom_search_btn") if self._upgrade_mode == "custom" else t("dash.upg.search_btn")
            )
        else:
            self.upg_search_btn.setText(t("dash.upg.searching_btn"))
        self.upg_open_site_btn.setText(t("dash.upg.open_site_btn"))
        if hasattr(self, "upg_live_search_btn"):
            self.upg_live_search_btn.setText(t("dash.upg.live_search_btn"))
            self.upg_live_search_btn.setToolTip(t("dash.upg.live_search_tip"))
        self.upg_to_craft_btn.setText(t("dash.upg.to_craft_btn"))
        self.upg_to_craft_btn.setToolTip(t("dash.upg.to_craft_tip"))

        self.upg_builder_hdr_lbl.setText(t("dash.upg.builder_hdr"))
        mod_edit = self.upg_mod_picker_combo.lineEdit()
        if mod_edit is not None:
            mod_edit.setPlaceholderText(t("dash.upg.mod_ph"))
        self.upg_mod_min_edit.setPlaceholderText(t("dash.upg.min_ph"))
        self.upg_mod_max_edit.setPlaceholderText(t("dash.upg.max_ph"))
        self.upg_add_mod_btn.setText(t("dash.upg.add_mod_btn"))
        self.upg_clear_mods_btn.setText(t("dash.upg.clear_mods_btn"))
        if hasattr(self, "upg_anoint_lbl"):
            self.upg_anoint_lbl.setText(t("dash.upg.anoint_lbl"))
            an_edit = self.upg_anoint_combo.lineEdit()
            if an_edit is not None:
                an_edit.setPlaceholderText(t("dash.upg.anoint_ph"))
            self.upg_anoint_any_btn.setText(t("dash.upg.anoint_any_btn"))
            self.upg_anoint_any_btn.setToolTip(t("dash.upg.anoint_any_tip"))
            self.upg_anoint_tree_btn.setText(t("dash.upg.anoint_tree_btn"))
            self.upg_anoint_tree_btn.setToolTip(t("dash.upg.anoint_tree_tip"))
            self.upg_anoint_paste_btn.setText(t("dash.upg.anoint_paste_btn"))
            self.upg_anoint_paste_btn.setToolTip(t("dash.upg.anoint_paste_tip"))
            self.upg_anoint_add_btn.setText(t("dash.upg.anoint_add_btn"))
            self._refresh_anoint_bar_visibility()
        self.upg_quick_lbl.setText(t("dash.upg.quick_lbl"))
        self.upg_custom_empty_lbl.setText(t("dash.upg.custom_empty_hint"))
        self.upg_sort_combo.setToolTip(t("dash.upg.sort.tip"))
        self._refresh_quick_chips()

        self._apply_upgrade_result_headers(self._upg_last_result_was_custom)
        self.upg_open_listing_btn.setText(t("dash.upg.open_listing_btn"))
        self.upg_hideout_btn.setText(t("dash.upg.hideout_btn"))
        self.upg_hideout_btn.setToolTip(t("dash.upg.hideout_tip"))
        stat_key_map = {
            "pdps": "dash.upg.stat.pdps",
            "dps": "dash.upg.stat.dps",
            "edps": "dash.upg.stat.edps",
            "ar": "dash.upg.stat.ar",
            "armour": "dash.upg.stat.ar",
            "ev": "dash.upg.stat.ev",
            "evasion": "dash.upg.stat.ev",
            "es": "dash.upg.stat.es",
            "sockets": "dash.upg.stat.sockets",
            "ilvl": "dash.upg.stat.ilvl",
        }
        for fw in (*self._upgrade_filter_widgets, *self._custom_filter_widgets):
            fw.checkbox.setToolTip(
                fw.row.note if fw.row.note and not (fw.row.stat_id or fw.row.filter_kind) else t("dash.upg.flt_tip")
            )
            sk = stat_key_map.get(fw.row.filter_kind) if fw.row.origin_tag == "STAT" else None
            if sk:
                localized_lbl = t(sk)
                fw.row.label = localized_lbl
                fw.text_lbl.setText(localized_lbl)
                fw.text_lbl.setToolTip(localized_lbl)
            else:
                fw.text_lbl.setToolTip(fw.row.label)
            if fw.note_lbl is not None and fw.row.note:
                fw.note_lbl.setText(fw.row.note)
            if fw.min_edit is not None:
                fw.min_edit.setPlaceholderText(t("dash.upg.min_ph"))
            if fw.max_edit is not None:
                fw.max_edit.setPlaceholderText(t("dash.upg.max_ph"))
            if fw.remove_btn is not None:
                fw.remove_btn.setToolTip(t("dash.upg.rm_filter_tip"))

        self.paperdoll.retranslate()
        if self._equipped_gear:
            self.set_equipped_gear(self._equipped_gear, selected_slot=self._selected_gear_slot)
        self._refresh_upgrade_summary_label()
        if self._last_upgrade_result is not None:
            self.set_upgrade_result(self._last_upgrade_result)
        else:
            if self._upg_status_is_default:
                self.upg_status_lbl.setText(t("dash.upg.status_default"))
            self.upg_diff_lbl.setText(t("dash.upg.diff_default"))

        # Craft Advisor tab
        self.craft_paste_btn.setText(t("dash.craft.paste_btn"))
        if not self._equipped_gear and self.craft_gear_combo.count() > 0:
            self.craft_gear_combo.setItemText(0, t("dash.craft.gear_placeholder"))
        self.craft_sample_btn.setText(t("dash.craft.sample_btn"))
        self.craft_sample_btn.setToolTip(t("dash.craft.sample_tip"))
        self.craft_to_upgrade_btn.setText(t("dash.craft.to_upgrade_btn"))
        self.craft_to_upgrade_btn.setToolTip(t("dash.craft.to_upgrade_tip"))
        self.craft_dir_build_btn.setText(t("dash.craft.dir.build"))
        self.craft_dir_item_btn.setText(t("dash.craft.dir.item"))
        self.craft_build_dna_pill.setToolTip(t("dash.craft.dna_pill_tip"))
        self._refresh_craft_dna_pill()
        self.craft_sub_plan_btn.setText(t("dash.craft.sub.plan"))
        sock_n = len(getattr(self._craft_plan, "socketable_options", None) or []) if self._craft_plan is not None else 0
        self.craft_sub_sockets_btn.setText(t("dash.craft.sub.sockets", count=sock_n).replace("&", "&&"))
        self.craft_switch_to_item_btn.setText(t("dash.craft.mismatch.switch_btn"))
        self.craft_compare_sockets_btn.setText(t("dash.craft.compare_sockets_btn"))
        self.craft_goal_lbl.setText(t("dash.craft.goal_lbl"))
        self._set_combo_labels(
            self.craft_goal_combo,
            {
                g_key: t(f"dash.craft.goal.{g_key}")
                for g_key in (
                    "auto",
                    "phys_dps",
                    "ele_dps",
                    "bleed",
                    "lightning",
                    "fire",
                    "cold",
                    "chaos",
                    "crit",
                    "caster",
                    "minion",
                    "defence",
                    "life_res",
                )
            },
        )
        self.craft_budget_lbl.setText(t("dash.craft.budget_lbl"))
        self._set_combo_labels(
            self.craft_budget_combo,
            {
                "auto": t("dash.craft.budget.auto"),
                "budget": t("dash.craft.budget.budget"),
                "mid": t("dash.craft.budget.mid"),
                "endgame": t("dash.craft.budget.endgame"),
            },
        )
        self.craft_show_expensive_chk.setText(t("dash.craft.show_expensive"))
        self.craft_show_expensive_chk.setToolTip(t("dash.craft.show_expensive_tip"))
        self.craft_refresh_btn.setText(t("dash.craft.refresh_btn"))
        self.craft_kpi_slots_cap.setText(t("dash.craft.kpi.slots"))
        self.craft_kpi_quality_cap.setText(t("dash.craft.kpi.quality"))
        self.craft_kpi_sockets_cap.setText(t("dash.craft.kpi.sockets"))
        self.craft_kpi_desecrated_cap.setText(t("dash.craft.kpi.abyss"))
        self.craft_verdict_cap_lbl.setText(t("dash.craft.verdict_cap"))
        self.craft_mods_hdr_lbl.setText(t("dash.craft.mods_hdr"))
        self.craft_table.setHorizontalHeaderLabels([
            t("dash.craft.col.num"),
            t("dash.craft.col.phase"),
            t("dash.craft.col.curr"),
            t("dash.craft.col.qty"),
            t("dash.craft.col.price"),
            t("dash.craft.col.risk"),
            t("dash.craft.col.summary"),
        ])
        self.craft_lookup_market_btn.setText(t("dash.craft.lookup_btn"))
        if hasattr(self, "socketables_panel"):
            self.socketables_panel.retranslate_ui()
        if self._craft_plan is not None:
            self.set_craft_plan(self._craft_plan)
        else:
            self.craft_item_title_lbl.setText(t("dash.craft.no_item_title"))
            self.craft_item_meta_lbl.setText(t("dash.craft.no_item_meta"))
            self.craft_safe_cost_lbl.setText(t("dash.craft.safe_cost_init"))
            self.craft_mods_lbl.setText(t("dash.craft.mods_empty"))
            self.craft_detail_title_lbl.setText(t("dash.craft.detail_title"))
            self.craft_detail_body_lbl.setText(t("dash.craft.detail_body"))
            if self._craft_status_is_default:
                self.craft_warning_lbl.setText(t("dash.craft.warn_default"))

        # RegEx / .filter / Session / Build tabs
        if hasattr(self, "regex_sub_regex_btn"):
            self.regex_sub_regex_btn.setText(t("dash.regex.sub.regex"))
            self.regex_sub_filter_btn.setText(t("dash.regex.sub.filter"))
        if hasattr(self, "regex_tab"):
            self.regex_tab.retranslate_ui()
        if hasattr(self, "filter_tab"):
            self.filter_tab.retranslate_ui()
        if hasattr(self, "session_tab"):
            self.session_tab.retranslate_ui()
        if hasattr(self, "build_tab"):
            self.build_tab.retranslate_ui()
        if hasattr(self, "ascendancy_tab"):
            self.ascendancy_tab.retranslate()

        # Test & History tabs
        self.test_sample_info_lbl.setText(t("dash.test.info"))
        for slug, btn in self._sample_btns:
            btn.setText(sample_label(slug, btn.text()))
        self.item_text_edit.setPlaceholderText(t("dash.test.ph"))
        self.test_paste_btn.setText(t("dash.test.paste_btn"))
        self.test_check_btn.setText(t("dash.test.check_btn"))
        self.hist_table.setHorizontalHeaderLabels([
            t("dash.hist.col.time"),
            t("dash.hist.col.item"),
            t("dash.hist.col.type"),
            t("dash.hist.col.ex"),
            t("dash.hist.col.league"),
        ])

        # Settings tab
        self.settings_win_note_lbl.setText(t("dash.set.win_note"))
        for key, lbl in self._settings_form_labels.items():
            lbl.setText(t(key))
        if self._last_leagues:
            self.set_leagues(self._last_leagues, self._last_active_league)
        elif self.league_combo.count() > 0:
            self.league_combo.setItemText(0, t("dash.set.league_auto"))
        self.dash_overlay_chk.setText(t("dash.set.chk.dash_ovl"))
        if hasattr(self, "hideout_map_chk"):
            self.hideout_map_chk.setText(t("dash.set.chk.hideout_map"))
        self.ingame_dock_chk.setText(t("dash.set.chk.dock"))
        if hasattr(self, "session_hud_chk"):
            self.session_hud_chk.setText(t("dash.set.session_hud_en"))
        if hasattr(self, "hud_show_chaos_chk"):
            self.hud_show_chaos_chk.setText(t("dash.set.hud_chaos"))
            self.hud_show_zone_chk.setText(t("dash.set.hud_zone"))
            self.hud_show_deaths_chk.setText(t("dash.set.hud_deaths"))
            self.hud_show_build_chk.setText(t("dash.set.hud_build"))
        if hasattr(self, "watcher_enabled_chk"):
            self.watcher_enabled_chk.setText(t("dash.set.watcher_en"))
            self.watcher_interval_lbl.setText(t("dash.set.watcher_int"))
        if hasattr(self, "client_log_edit"):
            self.client_log_edit.setPlaceholderText(t("dash.set.client_log_ph"))
            self.client_log_browse_btn.setText(t("dash.set.client_log_browse"))
        self.instant_only_chk.setText(t("dash.set.chk.instant"))
        self.char_level_spin.setSpecialValueText(t("dash.set.char_lvl_zero"))
        self.account_name_edit.setPlaceholderText(t("dash.set.acct_ph"))
        self.poesessid_edit.setPlaceholderText(t("dash.set.poesessid_ph"))
        if hasattr(self, "header_ver_btn"):
            self.header_ver_btn.setText(f"v{__version__}")
            self.header_ver_btn.setToolTip(t("dash.hdr.ver_tip"))
        if hasattr(self, "poesessid_eye_btn"):
            self.poesessid_eye_btn.setToolTip(t("dash.set.poesessid_eye_tip"))
        if hasattr(self, "poesessid_save_btn"):
            self.poesessid_save_btn.setText(t("dash.set.poesessid_save_btn"))
        if hasattr(self, "poesessid_help_btn"):
            is_open = self.poesessid_help_btn.isChecked()
            self.poesessid_help_btn.setText(
                t("dash.set.poesessid_help_hide") if is_open else t("dash.set.poesessid_help_show")
            )
        if hasattr(self, "poesessid_open_site_btn"):
            self.poesessid_open_site_btn.setText(t("dash.set.poesessid_open_site"))
            self.poesessid_guide_title_lbl.setText(t("dash.set.poesessid_guide_title"))
            self.poesessid_guide_intro_lbl.setText(t("dash.set.poesessid_guide_intro"))
            self.poesessid_guide_steps_lbl.setText(t("dash.set.poesessid_guide_steps"))
            self.poesessid_guide_warn_lbl.setText(t("dash.set.poesessid_guide_warn"))
        self.show_start_chk.setText(t("dash.set.chk.start"))
        if hasattr(self, "show_news_ticker_chk"):
            self.show_news_ticker_chk.setText(t("dash.set.show_news_ticker"))
            self.maint_alerts_chk.setText(t("dash.set.maint_alerts"))
        self.auto_update_chk.setText(t("dash.set.chk.auto_update"))
        self.show_whats_new_chk.setText(t("dash.set.chk.whats_new"))
        self.ver_badge_lbl.setText(t("dash.set.ver_badge", ver=__version__))
        self.check_upd_btn.setText(t("dash.set.check_upd_btn"))
        self.whats_new_btn.setText(t("dash.set.whats_new_btn"))
        if hasattr(self, "check_data_upd_btn"):
            self.check_data_upd_btn.setText(t("dash.set.data_upd_btn"))
            self.check_data_upd_btn.setToolTip(t("dash.set.data_upd_btn_tip"))
            self.reset_data_btn.setText(t("dash.set.data_reset_btn"))
            self.set_data_pack_version(getattr(self, "_active_data_pack_ver", ""))
        if hasattr(self, "alerts_hdr_lbl"):
            self.alerts_hdr_lbl.setText(t("dash.set.alerts_hdr"))
            self.alerts_enabled_chk.setText(t("dash.set.alerts_en"))
            self.alerts_mid_lbl.setText(t("dash.set.alerts_mid"))
            self.alerts_high_lbl.setText(t("dash.set.alerts_high"))
            self.macros_hdr_lbl.setText(t("dash.set.macros_hdr"))
            self.chat_macros_chk.setText(t("dash.set.macros_en"))
            self.macros_warn_lbl.setText(t("dash.set.macros_warn"))
            self.quick_replies_edit.setPlaceholderText(t("dash.set.macros_ph"))
        self.save_btn.setText(t("dash.set.save_btn"))
        self.settings_reset_layout_btn.setText(t("dash.set.reset_btn"))
        self.settings_reset_layout_btn.setToolTip(t("dash.set.reset_tip"))
        self.save_status_lbl.setText("")

    def _sync_shop_to_settings_account(self, text: str) -> None:
        if self.account_name_edit.text() != text:
            self.account_name_edit.blockSignals(True)
            self.account_name_edit.setText(text)
            self.account_name_edit.blockSignals(False)

    def _sync_settings_to_shop_account(self, text: str) -> None:
        if self.shop_account_edit.text() != text:
            self.shop_account_edit.blockSignals(True)
            self.shop_account_edit.setText(text)
            self.shop_account_edit.blockSignals(False)

    def _sync_upg_lvl_to_settings(self, val: int) -> None:
        if self.char_level_spin.value() != val:
            self.char_level_spin.blockSignals(True)
            self.char_level_spin.setValue(val)
            self.char_level_spin.blockSignals(False)

    def _sync_settings_lvl_to_upg(self, val: int) -> None:
        if self.upg_max_lvl_spin.value() != val:
            self.upg_max_lvl_spin.blockSignals(True)
            self.upg_max_lvl_spin.setValue(val)
            self.upg_max_lvl_spin.blockSignals(False)

    def open_shop_tab(self) -> None:
        self.tabs.setCurrentIndex(1)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_watcher_tab(self) -> None:
        self.tabs.setCurrentIndex(1)
        if hasattr(self, "shop_sub_watcher_btn"):
            self.shop_sub_watcher_btn.setChecked(True)
        if hasattr(self, "shop_sub_stack"):
            self.shop_sub_stack.setCurrentIndex(2)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_upgrade_tab(self) -> None:
        self.tabs.setCurrentIndex(2)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_craft_tab(self) -> None:
        self.tabs.setCurrentIndex(3)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_regex_tab(self) -> None:
        self.tabs.setCurrentIndex(4)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_session_tab(self) -> None:
        self.tabs.setCurrentIndex(5)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_build_tab(self) -> None:
        self.tabs.setCurrentIndex(6)
        self.show()
        self.raise_()
        self.activateWindow()

    def open_ascendancy_tab(self) -> None:
        if hasattr(self, "ascendancy_tab"):
            idx = self.tabs.indexOf(self.ascendancy_tab)
            if idx >= 0:
                self.tabs.setCurrentIndex(idx)
        self.show()
        self.raise_()
        self.activateWindow()

    def set_ascendancy_busy(self, busy: bool) -> None:
        if hasattr(self, "ascendancy_tab"):
            self.ascendancy_tab.set_busy(busy)

    def set_ascendancy_result(self, result: object) -> None:
        if hasattr(self, "ascendancy_tab"):
            self.ascendancy_tab.set_result(result)

    def set_ascendancy_status(self, text: str, kind: str = "muted") -> None:
        if hasattr(self, "ascendancy_tab"):
            self.ascendancy_tab.set_status(text, kind=kind)

    def _browse_client_log_settings(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("dash.set.client_log_lbl"),
            self.client_log_edit.text().strip() or "",
            "Client Log (Client.txt *.txt);;All Files (*)",
        )
        if path:
            self.client_log_edit.setText(path)

    def open_market_search_for(self, query: str) -> None:
        self.tabs.setCurrentIndex(0)
        if not self.all_cats_chk.isChecked():
            self.all_cats_chk.setChecked(True)
        self.cat_combo.setCurrentIndex(0)
        self.market_search.setText(query)
        self.show()
        self.raise_()
        self.activateWindow()

    def set_leagues(self, leagues: list[dict[str, str]], active_league: str) -> None:
        self._last_leagues = list(leagues)
        self._last_active_league = active_league
        self.league_combo.blockSignals(True)
        self.league_combo.clear()
        self.league_combo.addItem(t("dash.set.league_cur", league=active_league), "auto")
        for lg in leagues:
            self.league_combo.addItem(lg["name"], lg["id"])
        idx = self.league_combo.findData(self.config.league)
        if idx >= 0:
            self.league_combo.setCurrentIndex(idx)
        self.league_combo.blockSignals(False)

    def set_rates_header(self, rates: CurrencyRates) -> None:
        self._last_rates = rates
        self.league_badge.setText(t("dash.league_badge", league=rates.league))
        div_txt = (
            f"1 Div = {rates.exalted_per_divine:.1f} Ex"
            if rates.exalted_per_divine > 0
            else t("dash.ticker.no_div")
        )
        chaos_txt = f"1 Chaos = {rates.exalted_per_chaos:.1f} Ex" if rates.exalted_per_chaos > 0 else ""
        parts = [div_txt]
        if chaos_txt:
            parts.append(chaos_txt)
        src = getattr(rates, "source", "poe.ninja") or "poe.ninja"
        src_label = t("dash.ticker.fallback_tag") if src == "poe2db.tw" else src
        parts.append(f"{src_label} + Trade2")
        self.ticker_lbl.setText(" · ".join(parts))

    @staticmethod
    def _quote_display_name(q: EconomyQuote) -> str:
        name_txt = f"{q.name} ({q.base_type})" if q.base_type and q.base_type != q.name else q.name
        return f"{name_txt} [{q.variant}]" if q.variant else name_txt

    @classmethod
    def _quote_matches_typed(cls, typed: str, q: EconomyQuote | None) -> bool:
        if q is None:
            return False
        t_low = typed.strip().lower()
        if not t_low:
            return True
        base_disp = f"{q.name} ({q.base_type})" if q.base_type and q.base_type != q.name else q.name
        return t_low in (
            (q.name or "").strip().lower(),
            (q.base_type or "").strip().lower(),
            base_disp.strip().lower(),
            cls._quote_display_name(q).strip().lower(),
        )

    def set_market_rows(self, quotes: list[EconomyQuote]) -> None:
        self._market_rows = list(quotes)
        self.market_table.setRowCount(len(quotes))
        for r, q in enumerate(quotes):
            name_txt = self._quote_display_name(q)
            self.market_table.setItem(r, 0, QTableWidgetItem(name_txt))
            self.market_table.setItem(r, 1, QTableWidgetItem(category_label(q.category)))

            ex_item = QTableWidgetItem(format_exalted(q.exalted_value))
            ex_item.setForeground(QColor("#F3CA63"))
            self.market_table.setItem(r, 2, ex_item)

            self.market_table.setItem(r, 3, QTableWidgetItem(format_divine(q.divine_value)))
            self.market_table.setItem(r, 4, QTableWidgetItem(f"{q.chaos_value:.1f} C" if q.chaos_value > 0 else "—"))

            chg_txt = "—" if q.change_7d is None else f"{'+' if q.change_7d > 0 else ''}{q.change_7d:.1f}%"
            chg_item = QTableWidgetItem(chg_txt)
            if q.change_7d is not None:
                chg_item.setForeground(QColor("#3DDC84" if q.change_7d >= 0 else "#F46060"))
            self.market_table.setItem(r, 5, chg_item)

            if q.listing_count is not None:
                vol_txt = t("dash.mkt.listings", n=q.listing_count)
            elif q.volume_exalted is not None:
                vol_txt = t("dash.mkt.volume", vol=f"{q.volume_exalted:,.0f}")
            else:
                vol_txt = "—"
            self.market_table.setItem(r, 6, QTableWidgetItem(vol_txt))

        if hasattr(self, "market_history_chart"):
            if not quotes:
                self._show_market_quote_detail(None, query_fallback=self.market_search.text().strip())
            elif self.market_search.text().strip() or self._market_selected_quote is None:
                self._show_market_quote_detail(quotes[0])
                if self.market_table.currentRow() != 0:
                    self.market_table.blockSignals(True)
                    self.market_table.selectRow(0)
                    self.market_table.blockSignals(False)

    def set_history(self, entries: list[dict]) -> None:
        self._history_entries = list(entries)
        self.hist_table.setRowCount(len(entries))
        for r, h in enumerate(entries):
            self.hist_table.setItem(r, 0, QTableWidgetItem(str(h.get("time", ""))))
            self.hist_table.setItem(r, 1, QTableWidgetItem(str(h.get("title", ""))))
            self.hist_table.setItem(r, 2, QTableWidgetItem(str(h.get("rarity", ""))))
            ex_item = QTableWidgetItem(str(h.get("price", "—")))
            ex_item.setForeground(QColor("#F3CA63"))
            self.hist_table.setItem(r, 3, ex_item)
            self.hist_table.setItem(r, 4, QTableWidgetItem(str(h.get("league", ""))))

    # --- Dükkanım (Satış Takibi) Yardımcıları ---

    def set_shop_status(self, message: str, kind: str = "warning", is_default: bool = False) -> None:
        self._shop_status_is_default = is_default
        if not message:
            self.shop_status_banner.hide()
            return
        obj = "ErrorBanner" if kind == "error" else "WarningBanner"
        self.shop_status_banner.setObjectName(obj)
        self.shop_status_banner.style().unpolish(self.shop_status_banner)
        self.shop_status_banner.style().polish(self.shop_status_banner)
        color = "#F48B8B" if kind == "error" else "#F3CA63"
        self.shop_status_lbl.setStyleSheet(f"color:{color};background:transparent;font-size:11px;")
        self.shop_status_lbl.setText(message)
        self.shop_status_banner.show()

    def set_shop_scan_busy(self, busy: bool, status_msg: str = "") -> None:
        self.shop_scan_btn.setEnabled(not busy)
        self.shop_scan_btn.setText(t("dash.shop.scanning") if busy else t("dash.shop.scan"))
        if status_msg:
            self.set_shop_status(status_msg, kind="warning")

    def set_shop_batch_busy(self, busy: bool, status_msg: str = "") -> None:
        self._shop_batch_running = busy
        self.shop_batch_btn.setText(t("dash.shop.stop") if busy else t("dash.shop.batch"))
        if status_msg:
            self.set_shop_status(status_msg, kind="warning")

    def set_shop_result(self, result: ShopScanResult) -> None:
        self._shop_scan_result = result
        self.set_shop_scan_busy(False)

        if result.error:
            self.set_shop_status(result.error, kind="error")
        elif result.warning:
            self.set_shop_status(result.warning, kind="warning")
        else:
            pending_cnt = sum(1 for a in result.items if a.market_exalted is None)
            if result.items and pending_cnt > 0:
                self.set_shop_status(
                    t(
                        "dash.shop.hint_pending",
                        total=len(result.items),
                        league=result.league,
                        pending=pending_cnt,
                    ),
                    kind="warning",
                )
            elif result.items:
                self.set_shop_status("", kind="warning")

        cur_tab = self.shop_tab_combo.currentData() or "ALL"
        self.shop_tab_combo.blockSignals(True)
        self.shop_tab_combo.clear()
        self.shop_tab_combo.addItem(t("dash.shop.all_tabs"), "ALL")
        for tab_name in result.tabs:
            self.shop_tab_combo.addItem(t("dash.shop.tab_prefix", name=tab_name), tab_name)
        idx = self.shop_tab_combo.findData(cur_tab)
        if idx >= 0:
            self.shop_tab_combo.setCurrentIndex(idx)
        self.shop_tab_combo.blockSignals(False)

        self._refresh_shop_kpis()
        self._render_shop_table()
        self._render_sold_table(result.sold_events)

    def update_shop_audit_row(self, updated: ShopItemAudit) -> None:
        if self._shop_scan_result is None:
            return
        selected_id = self._selected_listing_id()
        for i, item in enumerate(self._shop_scan_result.items):
            if item.listing_id == updated.listing_id:
                self._shop_scan_result.items[i] = updated
                break
        self._refresh_shop_kpis()
        self._render_shop_table(preserve_listing_id=selected_id)

    def _refresh_shop_kpis(self) -> None:
        res = self._shop_scan_result
        if res is None:
            return
        total_val = sum(a.listed_exalted for a in res.items if a.listed_exalted > 0)
        under_cnt = sum(1 for a in res.items if a.verdict in ("very_low", "low"))
        over_stale_cnt = sum(1 for a in res.items if a.verdict in ("high", "very_high") or a.stale)
        sold_cnt = len(res.sold_events)

        val_str = format_exalted(total_val) if total_val > 0 else "0 Ex"
        self.kpi_total_val.setText(f"{t('dash.shop.kpi.items_n', n=len(res.items))} · {val_str}")
        self.kpi_under_val.setText(t("dash.shop.kpi.items_n", n=under_cnt))
        self.kpi_over_val.setText(t("dash.shop.kpi.items_n", n=over_stale_cnt))
        self.kpi_sold_val.setText(t("dash.shop.kpi.sales_n", n=sold_cnt))

    def _selected_listing_id(self) -> str:
        row = self.shop_table.currentRow()
        if 0 <= row < len(self._filtered_shop_items):
            return self._filtered_shop_items[row].listing_id
        return ""

    def _render_shop_table(self, _idx: int = 0, preserve_listing_id: str = "") -> None:
        res = self._shop_scan_result
        if res is None:
            self._filtered_shop_items = []
            self.shop_table.setRowCount(0)
            self.shop_heatmap_audits_changed.emit([])
            self.shop_active_tab_changed.emit("ALL")
            return

        selected_tab = self.shop_tab_combo.currentData() or "ALL"
        filtered = [
            a for a in res.items
            if selected_tab == "ALL" or a.tab_name == selected_tab
        ]
        self._filtered_shop_items = filtered
        self.shop_table.setRowCount(len(filtered))
        self.shop_heatmap_audits_changed.emit(list(res.items))
        self.shop_active_tab_changed.emit(str(selected_tab))

        row_to_select = -1
        for r, a in enumerate(filtered):
            if preserve_listing_id and a.listing_id == preserve_listing_id:
                row_to_select = r

            self.shop_table.setItem(r, 0, QTableWidgetItem(a.tab_name))

            title_item = QTableWidgetItem(a.item.display_title)
            if a.note:
                title_item.setToolTip(a.note)
            self.shop_table.setItem(r, 1, title_item)

            amt = int(a.listed_amount) if a.listed_amount == int(a.listed_amount) else a.listed_amount
            listed_txt = format_exalted(a.listed_exalted) if a.listed_currency == "exalted" else f"{amt} {a.listed_currency} ({format_exalted(a.listed_exalted)})"
            listed_item = QTableWidgetItem(listed_txt)
            listed_item.setForeground(QColor("#F3CA63"))
            self.shop_table.setItem(r, 2, listed_item)

            if a.market_exalted is not None and a.market_exalted > 0:
                mkt_txt = format_exalted(a.market_exalted)
            elif a.market_source == "none":
                mkt_txt = t("dash.shop.no_match")
            else:
                mkt_txt = t("dash.shop.pending")
            mkt_item = QTableWidgetItem(mkt_txt)
            if a.note:
                mkt_item.setToolTip(a.note)
            self.shop_table.setItem(r, 3, mkt_item)

            if a.diff_pct is not None:
                sign = "+" if a.diff_pct > 0 else ""
                diff_item = QTableWidgetItem(f"{sign}{a.diff_pct:.0f}%")
                diff_item.setForeground(QColor(_VERDICT_COLORS.get(a.verdict, "#CFD6E6")))
            else:
                diff_item = QTableWidgetItem("—")
            self.shop_table.setItem(r, 4, diff_item)

            v_lbl = shop_verdict_label(a.verdict) + (
                t("dash.shop.stale_tag") if a.stale and a.verdict != "stale" else ""
            )
            v_item = QTableWidgetItem(v_lbl)
            v_item.setForeground(QColor(_VERDICT_COLORS.get(a.verdict, "#8E97AD")))
            if a.note:
                v_item.setToolTip(a.note)
            self.shop_table.setItem(r, 5, v_item)

            age_item = QTableWidgetItem(a.age_text)
            if a.stale:
                age_item.setForeground(QColor("#E6B84C"))
            self.shop_table.setItem(r, 6, age_item)

            sug_txt = format_exalted(a.suggested_exalted) if a.suggested_exalted else "—"
            sug_item = QTableWidgetItem(sug_txt)
            if a.suggested_exalted:
                sug_item.setForeground(QColor("#3DDC84"))
            self.shop_table.setItem(r, 7, sug_item)

        if row_to_select >= 0:
            self.shop_table.selectRow(row_to_select)
            self.shop_highlight_audit_changed.emit(filtered[row_to_select])
        else:
            self.shop_highlight_audit_changed.emit(None)

    def _render_sold_table(self, events: list[SoldShopEvent]) -> None:
        self.sold_table.setRowCount(len(events))
        for r, ev in enumerate(events):
            self.sold_table.setItem(r, 0, QTableWidgetItem(ev.title))
            self.sold_table.setItem(r, 1, QTableWidgetItem(ev.tab_name))
            price_txt = format_exalted(ev.listed_exalted) if ev.listed_exalted > 0 else ev.listed_raw
            p_item = QTableWidgetItem(price_txt)
            p_item.setForeground(QColor("#F3CA63"))
            self.sold_table.setItem(r, 2, p_item)
            self.sold_table.setItem(r, 3, QTableWidgetItem(ev.duration_text))
            hint_item = QTableWidgetItem(ev.speed_hint)
            if ev.duration_hours is not None and ev.duration_hours < 2.0:
                hint_item.setForeground(QColor("#F39C4F" if ev.duration_hours < 0.25 else "#3DDC84"))
            self.sold_table.setItem(r, 4, hint_item)

    def _selected_shop_audit(self) -> ShopItemAudit | None:
        row = self.shop_table.currentRow()
        if row < 0 and self._filtered_shop_items:
            row = 0
        if 0 <= row < len(self._filtered_shop_items):
            return self._filtered_shop_items[row]
        return None

    def _on_scan_shop_clicked(self) -> None:
        acct = self.shop_account_edit.text().strip()
        self.shop_scan_requested.emit(acct)

    def _on_batch_audit_clicked(self) -> None:
        if self._shop_batch_running:
            self.shop_batch_stop_requested.emit()
            return
        if not self._shop_scan_result:
            self.set_shop_status(t("dash.shop.need_scan"), kind="warning")
            return
        pending = [
            a for a in self._filtered_shop_items
            if a.market_exalted is None and a.market_source != "none"
        ]
        if not pending:
            self.set_shop_status(t("dash.shop.all_audited"), kind="warning")
            return
        self.shop_batch_audit_requested.emit(pending)

    def _compare_selected_shop_row(self) -> None:
        audit = self._selected_shop_audit()
        if audit:
            self.set_shop_status(t("dash.shop.auditing_one", title=audit.item.display_title), kind="warning")
            self.shop_audit_item_requested.emit(audit)

    def _open_selected_shop_overlay(self) -> None:
        audit = self._selected_shop_audit()
        if audit:
            self.shop_open_overlay_requested.emit(audit)

    def _open_shop_row_overlay(self, row: int) -> None:
        if 0 <= row < len(self._filtered_shop_items):
            self.shop_open_overlay_requested.emit(self._filtered_shop_items[row])

    def _copy_selected_shop_suggested(self) -> None:
        audit = self._selected_shop_audit()
        if not audit:
            return
        target_ex = audit.suggested_exalted or audit.market_exalted or audit.listed_exalted
        if target_ex and target_ex > 0:
            bo = format_b_o(target_ex)
            QApplication.clipboard().setText(bo)
            self.shop_copy_bo_btn.setText(t("dash.shop.btn.copied_bo", bo=bo))
            QTimer.singleShot(1400, lambda: self.shop_copy_bo_btn.setText(t("dash.shop.btn.copy_bo")))

    def _open_selected_shop_item_trade(self) -> None:
        audit = self._selected_shop_audit()
        if audit and audit.trade_url:
            self.open_trade_url_requested.emit(audit.trade_url)

    def _on_main_tab_changed(self, _idx: int) -> None:
        self._hide_upgrade_preview()
        self._hide_market_detail_preview()
        is_shop = self.isVisible() and self.tabs.currentWidget() is self._shop_tab
        self.shop_highlight_context_changed.emit(is_shop)

    def _on_shop_row_selected(self, row: int) -> None:
        if 0 <= row < len(self._filtered_shop_items):
            audit = self._filtered_shop_items[row]
            self.shop_highlight_audit_changed.emit(audit)
            if self.shop_highlight_btn.isChecked() and (audit.stash_x is None or audit.stash_y is None):
                self.set_shop_status(t("dash.shop.hl.no_coords"), kind="warning")
        else:
            self.shop_highlight_audit_changed.emit(None)

    def _on_shop_highlight_toggled(self, checked: bool) -> None:
        self.shop_highlight_toggled.emit(bool(checked))
        if checked:
            row = self.shop_table.currentRow()
            if 0 <= row < len(self._filtered_shop_items):
                audit = self._filtered_shop_items[row]
                self.shop_highlight_audit_changed.emit(audit)
                if audit.stash_x is None or audit.stash_y is None:
                    self.set_shop_status(t("dash.shop.hl.no_coords"), kind="warning")
            is_shop = self.isVisible() and self.tabs.currentWidget() is self._shop_tab
            self.shop_highlight_context_changed.emit(is_shop)

    def _on_shop_heatmap_toggled(self, checked: bool) -> None:
        self.shop_heatmap_toggled.emit(bool(checked))
        if checked:
            res = self._shop_scan_result
            self.shop_heatmap_audits_changed.emit(list(res.items) if res is not None else [])
            selected_tab = self.shop_tab_combo.currentData() or "ALL"
            self.shop_active_tab_changed.emit(str(selected_tab))
            is_shop = self.isVisible() and self.tabs.currentWidget() is self._shop_tab
            self.shop_highlight_context_changed.emit(is_shop)

    def _on_shop_triage_toggled(self, checked: bool) -> None:
        self.shop_triage_toggled.emit(bool(checked))
        if checked:
            res = self._shop_scan_result
            self.shop_heatmap_audits_changed.emit(list(res.items) if res is not None else [])
            selected_tab = self.shop_tab_combo.currentData() or "ALL"
            self.shop_active_tab_changed.emit(str(selected_tab))
            is_shop = self.isVisible() and self.tabs.currentWidget() is self._shop_tab
            self.shop_highlight_context_changed.emit(is_shop)

    def _on_shop_reprice_clicked(self) -> None:
        if not self._filtered_shop_items:
            self.set_shop_status(t("dash.shop.need_scan"), kind="warning")
            return
        ladder = build_reprice_ladder(self._filtered_shop_items)
        counts = {"raise": 0, "lower": 0, "recheck": 0, "disenchant": 0, "hold": 0}
        for r, audit in enumerate(self._filtered_shop_items):
            rec = ladder.get(audit.listing_id)
            if rec is None:
                continue
            counts[rec.action] = counts.get(rec.action, 0) + 1
            sug_item = self.shop_table.item(r, 7)
            if sug_item is None:
                continue
            if rec.action == "raise" and rec.recommended_exalted is not None:
                tip = t("dash.shop.reprice.raise", price=format_exalted(rec.recommended_exalted))
                sug_item.setText(format_exalted(rec.recommended_exalted))
                sug_item.setForeground(QColor("#F46060"))
            elif rec.action == "lower" and rec.recommended_exalted is not None:
                tip = t(
                    "dash.shop.reprice.lower",
                    pct=abs(rec.cut_pct),
                    price=format_exalted(rec.recommended_exalted),
                )
                sug_item.setText(format_exalted(rec.recommended_exalted))
                sug_item.setForeground(QColor("#C084FC"))
            elif rec.action == "disenchant":
                tip = t("dash.shop.reprice.disenchant")
                sug_item.setForeground(QColor("#9CA3AF"))
            elif rec.action == "recheck":
                tip = t("dash.shop.reprice.recheck")
                sug_item.setForeground(QColor("#F3CA63"))
            else:
                tip = t("dash.shop.reprice.hold")
            sug_item.setToolTip(tip)

        summary = t(
            "dash.shop.reprice.summary",
            raise_n=counts["raise"],
            lower_n=counts["lower"],
            recheck_n=counts["recheck"],
            disenchant_n=counts["disenchant"],
            hold_n=counts["hold"],
        )
        kind = "warning" if (counts["raise"] or counts["lower"] or counts["recheck"]) else "success"
        self.set_shop_status(summary, kind=kind)

    # --- Yükseltme Bul (Ekipmanım) Yardımcıları ---

    def set_upgrade_status(self, message: str, kind: str = "warning", is_default: bool = False) -> None:
        self._upg_status_is_default = is_default
        if not message:
            self.upg_status_banner.hide()
            return
        if kind == "error":
            obj, color = "ErrorBanner", "#F48B8B"
        elif kind == "success":
            obj, color = "SuccessBanner", "#6EE7A8"
        else:
            obj, color = "WarningBanner", "#F3CA63"
        self.upg_status_banner.setObjectName(obj)
        self.upg_status_banner.style().unpolish(self.upg_status_banner)
        self.upg_status_banner.style().polish(self.upg_status_banner)
        self.upg_status_lbl.setStyleSheet(f"color:{color};background:transparent;font-size:11px;")
        self.upg_status_lbl.setText(message)
        self.upg_status_banner.show()

    def set_upgrade_busy(self, busy: bool, status_msg: str = "") -> None:
        self.upg_search_btn.setEnabled(not busy)
        idle_txt = (
            t("dash.upg.custom_search_btn") if self._upgrade_mode == "custom" else t("dash.upg.search_btn")
        )
        self.upg_search_btn.setText(t("dash.upg.searching_btn") if busy else idle_txt)
        if status_msg:
            self.set_upgrade_status(status_msg, kind="warning")

    def set_item_name_catalog(self, names: list[str]) -> None:
        self._upg_catalog_names = list(names)
        comp = QCompleter(self._upg_catalog_names, self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._upg_name_completer = comp
        if hasattr(self, "upg_name_combo"):
            self.upg_name_combo.setCompleter(comp)

    def set_stat_catalog_provider(self, matcher: Any) -> None:
        self._stat_catalog_provider = matcher
        self._refresh_custom_mod_catalog()
        self._refresh_quick_chips()

    def _item_class_label(self, cls: str) -> str:
        mapping = {
            "All Weapons": "dash.upg.cls.all_weapons",
            "One Hand Weapons": "dash.upg.cls.one_hand",
            "One Hand Melee": "dash.upg.cls.one_melee",
            "Two Hand Melee": "dash.upg.cls.two_melee",
            "All Armour": "dash.upg.cls.all_armour",
            "All Accessories": "dash.upg.cls.all_acc",
            "Body Armours": "dash.upg.cls.body_armours",
            "Helmets": "dash.upg.cls.helmets",
            "Gloves": "dash.upg.cls.gloves",
            "Boots": "dash.upg.cls.boots",
            "Shields": "dash.upg.cls.shields",
            "Bucklers": "dash.upg.cls.bucklers",
            "Targes": "dash.upg.cls.targes",
            "Foci": "dash.upg.cls.foci",
            "Quivers": "dash.upg.cls.quivers",
            "Amulets": "dash.upg.cls.amulets",
            "Rings": "dash.upg.cls.rings",
            "Belts": "dash.upg.cls.belts",
            "Life Flasks": "dash.upg.cls.life_flasks",
            "Mana Flasks": "dash.upg.cls.mana_flasks",
            "Charms": "dash.upg.cls.charms",
            "Jewels": "dash.upg.cls.jewels",
            "Flasks": "dash.upg.cls.flasks",
            "Two Hand Swords": "dash.upg.cls.two_swords",
            "One Hand Swords": "dash.upg.cls.one_swords",
            "Bows": "dash.upg.cls.bows",
            "Crossbows": "dash.upg.cls.crossbows",
            "Spears": "dash.upg.cls.spears",
            "Quarterstaves": "dash.upg.cls.quarterstaves",
            "Two Hand Maces": "dash.upg.cls.two_maces",
            "One Hand Maces": "dash.upg.cls.one_maces",
            "Two Hand Axes": "dash.upg.cls.two_axes",
            "One Hand Axes": "dash.upg.cls.one_axes",
            "Wands": "dash.upg.cls.wands",
            "Sceptres": "dash.upg.cls.sceptres",
            "Staves": "dash.upg.cls.staves",
            "Claws": "dash.upg.cls.claws",
            "Daggers": "dash.upg.cls.daggers",
            "Flails": "dash.upg.cls.flails",
            "Talismans": "dash.upg.cls.talismans",
        }
        key = mapping.get(cls)
        return t(key) if key else cls

    @staticmethod
    def _is_weapon_class(cls: str) -> bool:
        return (not cls) or (cls in WEAPON_CLASSES) or (cls in ("All Weapons", "One Hand Weapons", "One Hand Melee", "Two Hand Melee"))

    def _sync_sort_combo(self, preserve_value: bool = True) -> None:
        if not hasattr(self, "upg_sort_combo"):
            return
        cls = self._selected_custom_class()
        is_caster = cls in ("Wands", "Sceptres", "Staves")
        is_attack_weapon = self._is_weapon_class(cls) and not is_caster
        is_shield = cls in ("Shields", "Targes", "Tower Shields", "Crest Shields", "Bucklers")
        is_focus = cls == "Foci"
        is_quiver = cls == "Quivers"
        is_boots = cls == "Boots"
        is_helm = cls == "Helmets"
        is_body = cls == "Body Armours"
        is_gloves = cls == "Gloves"
        is_amulet = cls == "Amulets"
        is_ring = cls == "Rings"
        is_belt = cls == "Belts"
        is_flask_charm = cls in ("Life Flasks", "Mana Flasks", "Flasks", "Charms")
        is_custom = self._upgrade_mode == "custom"
        prev = str(self.upg_sort_combo.currentData() or "") if preserve_value else ""

        if is_custom:
            items: list[tuple[str, str]] = [
                ("price_asc", t("dash.upg.sort.price_asc")),
                ("price_desc", t("dash.upg.sort.price_desc")),
                ("power_desc", t("dash.upg.sort.power_desc")),
                ("value_ratio", t("dash.upg.sort.value_ratio")),
                ("newest", t("dash.upg.sort.newest")),
            ]
            default_val = "price_asc"
        else:
            items = [
                ("best_in_budget", t("dash.upg.sort.best")),
                ("cheapest_upgrade", t("dash.upg.sort.cheap")),
                ("price_asc", t("dash.upg.sort.price_asc")),
                ("price_desc", t("dash.upg.sort.price_desc")),
                ("value_ratio", t("dash.upg.sort.value_ratio")),
                ("newest", t("dash.upg.sort.newest")),
            ]
            default_val = "best_in_budget"

        if is_attack_weapon:
            items.extend([
                ("dps_desc", t("dash.upg.sort.dps")),
                ("pdps_desc", t("dash.upg.sort.pdps")),
                ("edps_desc", t("dash.upg.sort.edps")),
                ("aps_desc", t("dash.upg.sort.aps")),
                ("crit_desc", t("dash.upg.sort.crit")),
                ("skill_desc", t("dash.upg.sort.skill")),
                ("sockets_desc", t("dash.upg.sort.sockets")),
            ])
        elif is_caster:
            items.extend([
                ("spell_desc", t("dash.upg.sort.spell")),
                ("cast_desc", t("dash.upg.sort.cast")),
                ("skill_desc", t("dash.upg.sort.skill")),
                ("spirit_desc", t("dash.upg.sort.spirit")),
                ("sockets_desc", t("dash.upg.sort.sockets")),
            ])
        elif is_shield:
            items.extend([
                ("def_desc", t("dash.upg.sort.def")),
                ("ar_desc", t("dash.upg.sort.ar")),
                ("ev_desc", t("dash.upg.sort.ev")),
                ("es_desc", t("dash.upg.sort.es")),
                ("block_desc", t("dash.upg.sort.block")),
                ("life_desc", t("dash.upg.sort.life")),
                ("res_desc", t("dash.upg.sort.res")),
                ("chaos_res_desc", t("dash.upg.sort.chaos_res")),
                ("spirit_desc", t("dash.upg.sort.spirit")),
                ("sockets_desc", t("dash.upg.sort.sockets")),
            ])
        elif is_focus:
            items.extend([
                ("es_desc", t("dash.upg.sort.es")),
                ("spell_desc", t("dash.upg.sort.spell")),
                ("cast_desc", t("dash.upg.sort.cast")),
                ("skill_desc", t("dash.upg.sort.skill")),
                ("life_desc", t("dash.upg.sort.life")),
                ("res_desc", t("dash.upg.sort.res")),
                ("chaos_res_desc", t("dash.upg.sort.chaos_res")),
                ("sockets_desc", t("dash.upg.sort.sockets")),
            ])
        elif is_quiver:
            items.extend([
                ("life_desc", t("dash.upg.sort.life")),
                ("aps_desc", t("dash.upg.sort.aps")),
                ("crit_desc", t("dash.upg.sort.crit")),
                ("res_desc", t("dash.upg.sort.res")),
                ("attr_desc", t("dash.upg.sort.attr")),
            ])
        elif is_body or is_helm or is_gloves or is_boots:
            items.extend([
                ("def_desc", t("dash.upg.sort.def")),
                ("ar_desc", t("dash.upg.sort.ar")),
                ("ev_desc", t("dash.upg.sort.ev")),
                ("es_desc", t("dash.upg.sort.es")),
                ("life_desc", t("dash.upg.sort.life")),
                ("res_desc", t("dash.upg.sort.res")),
                ("chaos_res_desc", t("dash.upg.sort.chaos_res")),
                ("attr_desc", t("dash.upg.sort.attr")),
            ])
            if is_boots:
                items.append(("move_desc", t("dash.upg.sort.move")))
            if is_body or is_helm:
                items.append(("spirit_desc", t("dash.upg.sort.spirit")))
            items.append(("sockets_desc", t("dash.upg.sort.sockets")))
        elif is_amulet or is_ring or is_belt:
            items.extend([
                ("life_desc", t("dash.upg.sort.life")),
                ("res_desc", t("dash.upg.sort.res")),
                ("chaos_res_desc", t("dash.upg.sort.chaos_res")),
                ("attr_desc", t("dash.upg.sort.attr")),
                ("es_desc", t("dash.upg.sort.es")),
            ])
            if is_amulet:
                items.append(("spirit_desc", t("dash.upg.sort.spirit")))
                items.append(("skill_desc", t("dash.upg.sort.skill")))
        elif not is_flask_charm:
            items.extend([
                ("life_desc", t("dash.upg.sort.life")),
                ("res_desc", t("dash.upg.sort.res")),
                ("def_desc", t("dash.upg.sort.def")),
            ])

        items.extend([
            ("ilvl_desc", t("dash.upg.sort.ilvl")),
            ("req_lvl_asc", t("dash.upg.sort.req_lvl_asc")),
        ])

        valid_codes = {code for code, _lbl in items}
        chosen = prev if prev in valid_codes else default_val

        self.upg_sort_combo.blockSignals(True)
        self.upg_sort_combo.clear()
        for code, lbl in items:
            self.upg_sort_combo.addItem(lbl, code)
        idx = self.upg_sort_combo.findData(chosen)
        if idx >= 0:
            self.upg_sort_combo.setCurrentIndex(idx)
        self.upg_sort_combo.blockSignals(False)

    def _on_sort_combo_changed(self, _index: int) -> None:
        """Instantly re-sort currently displayed results locally without an extra API call."""
        res = self._last_upgrade_result
        if res is None or not res.candidates:
            return
        sort_mode = str(self.upg_sort_combo.currentData() or "price_asc")
        is_custom = self._upg_last_result_was_custom
        if is_custom:
            from ..upgrade_finder import extract_item_metrics
            metric_labels: dict[str, tuple[str, str]] = {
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
            cm = metric_labels.get(sort_mode)
            for cand in res.candidates:
                m = extract_item_metrics(cand.item)
                if cm and m.get(cm[0], 0.0) > 0:
                    cand.primary_label = cm[1]
                    cand.candidate_primary = round(float(m[cm[0]]), 1)
                elif sort_mode == "ilvl_desc" and (cand.item.item_level or cand.listing.item_level):
                    cand.primary_label = "iLvl"
                    cand.candidate_primary = float(cand.item.item_level or cand.listing.item_level or 0)
                elif sort_mode == "req_lvl_asc" and m["req_level"] > 0:
                    cand.primary_label = "Req Lv"
                    cand.candidate_primary = m["req_level"]
        UpgradeFinder._sort_candidates(res.candidates, sort_mode, is_custom=is_custom)
        self.set_upgrade_result(res)

    def _selected_custom_class(self) -> str:
        if not hasattr(self, "upg_class_combo"):
            return ""
        return str(self.upg_class_combo.currentData() or "")

    def _sync_class_combo_for_slot(self, slot_key: str, preferred_class: str = "") -> None:
        if not hasattr(self, "upg_class_combo"):
            return
        classes = SLOT_ITEM_CLASSES.get(slot_key) or SLOT_ITEM_CLASSES.get("Silah (Ana El)", ("All Weapons",))
        prev = preferred_class or self._selected_custom_class()
        chosen = prev if prev in classes else classes[0]
        self.upg_class_combo.blockSignals(True)
        self.upg_class_combo.clear()
        for cls in classes:
            self.upg_class_combo.addItem(self._item_class_label(cls), cls)
        idx = self.upg_class_combo.findData(chosen)
        if idx >= 0:
            self.upg_class_combo.setCurrentIndex(idx)
        self.upg_class_combo.blockSignals(False)
        self._sync_sort_combo(preserve_value=True)
        self._refresh_custom_mod_catalog()
        self._refresh_quick_chips()

    def _special_stat_entries_for_class(self, cls: str) -> list[dict[str, Any]]:
        is_weapon = self._is_weapon_class(cls)
        is_armour = (not cls) or (cls in ARMOUR_CLASSES) or (cls in ("All Armour", "Shields", "Bucklers", "Targes", "Foci"))
        out: list[dict[str, Any]] = []
        if is_weapon:
            out.extend([
                {
                    "ref": "Physical DPS (pDPS)",
                    "filter_kind": "pdps",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.pdps"),
                    "search_text": "fiziksel dps pdps toplam fiziksel hasar physical dps 物理 dps",
                },
                {
                    "ref": "Total DPS (DPS)",
                    "filter_kind": "dps",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.dps"),
                    "search_text": "toplam dps total dps toplam hasar 总 dps",
                },
                {
                    "ref": "Elemental DPS (eDPS)",
                    "filter_kind": "edps",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.edps"),
                    "search_text": "elemental dps edps 元素 dps",
                },
            ])
        if is_armour:
            out.extend([
                {
                    "ref": "Total Armour",
                    "filter_kind": "ar",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.ar"),
                    "search_text": "armour ar zırh zirh savunma 护甲",
                },
                {
                    "ref": "Total Evasion",
                    "filter_kind": "ev",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.ev"),
                    "search_text": "evasion ev kaçınma kacinma 闪避",
                },
                {
                    "ref": "Total Energy Shield",
                    "filter_kind": "es",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.es"),
                    "search_text": "energy shield es kalkan 能量护盾",
                },
            ])
        if cls not in ("Jewels", "Life Flasks", "Mana Flasks", "Charms"):
            out.extend([
                {
                    "ref": "Rune Sockets",
                    "filter_kind": "sockets",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.sockets"),
                    "search_text": "rune sockets soket delik 符文孔",
                },
                {
                    "ref": "Item Level",
                    "filter_kind": "ilvl",
                    "tag": "STAT",
                    "display": t("dash.upg.stat.ilvl"),
                    "search_text": "item level ilvl eşya seviyesi 物品等级",
                },
            ])
        return out

    def _refresh_custom_mod_catalog(self) -> None:
        cls = self._selected_custom_class()
        entries = list(self._special_stat_entries_for_class(cls))
        if self._stat_catalog_provider is not None:
            entries.extend(self._stat_catalog_provider.catalog_entries_for_class(cls))
        self._custom_catalog_entries = entries
        self._custom_entry_by_display = {e["display"]: e for e in entries}

        if hasattr(self, "upg_mod_picker_combo"):
            cur_txt = self.upg_mod_picker_combo.currentText()
            self.upg_mod_picker_combo.blockSignals(True)
            self.upg_mod_picker_combo.clear()
            for e in entries[:140]:
                self.upg_mod_picker_combo.addItem(e["display"], e)
            self.upg_mod_picker_combo.setCurrentIndex(-1)
            self.upg_mod_picker_combo.setEditText(cur_txt)
            self.upg_mod_picker_combo.blockSignals(False)
            self._upg_mod_completer_model.setStringList([e["display"] for e in entries[:45]])
        self._refresh_anoint_bar_visibility()

    def _refresh_anoint_bar_visibility(self) -> None:
        if not hasattr(self, "upg_anoint_row_widget"):
            return
        cls = self._selected_custom_class()
        show = cls in ("Amulets", "All Accessories", "")
        self.upg_anoint_row_widget.setVisible(show)
        if not show:
            return
        lang = get_language()
        cur_txt = self.upg_anoint_combo.currentText()
        hits = search_notables("", limit=60)
        self._upg_anoint_by_display.clear()
        items: list[str] = [t("dash.upg.anoint_any_opt")]
        for nb in hits:
            disp = format_notable_display(nb, lang)
            self._upg_anoint_by_display[disp] = nb
            items.append(disp)
        self.upg_anoint_combo.blockSignals(True)
        self.upg_anoint_combo.clear()
        self.upg_anoint_combo.addItems(items)
        self.upg_anoint_combo.setCurrentIndex(-1)
        self.upg_anoint_combo.setEditText(cur_txt)
        self.upg_anoint_combo.blockSignals(False)
        self._upg_anoint_completer_model.setStringList(items)

    def _on_anoint_text_edited(self, text: str) -> None:
        lang = get_language()
        hits = search_notables(text, limit=45)
        self._upg_anoint_by_display.clear()
        items: list[str] = []
        low_q = text.strip().lower()
        if not low_q or any(k in low_q for k in ("any", "herhangi", "tümü", "tumu", "任意")):
            items.append(t("dash.upg.anoint_any_opt"))
        for nb in hits:
            disp = format_notable_display(nb, lang)
            self._upg_anoint_by_display[disp] = nb
            items.append(disp)
        self._upg_anoint_completer_model.setStringList(items)
        if text.strip() and items and self.upg_anoint_combo.isVisible():
            self._upg_anoint_completer.complete()

    def _add_anoint_any(self, *, stat_id: str = ANOINTS_ENCHANT_STAT_ID) -> None:
        any_row_lbl = t("dash.upg.anoint_any_row")
        for fw in self._custom_filter_widgets:
            if fw.row.stat_id == stat_id and fw.row.option_id is None:
                fw.checkbox.setChecked(True)
                self.set_upgrade_status(t("dash.upg.anoint_added", name=any_row_lbl), kind="info")
                return
        is_ench = stat_id == ANOINTS_ENCHANT_STAT_ID
        row = TradeFilterRow(
            label=any_row_lbl if is_ench else "Allocates # (Jewel)",
            stat_id=stat_id,
            enabled=True,
            origin_tag="ENC" if is_ench else "EXP",
            tier_tag="ENC" if is_ench else "MOD",
            is_key_mod=True,
            option_id=None,
            option_text="",
        )
        fw = self.add_custom_filter_row(row)
        fw.text_lbl.setToolTip(t("dash.upg.anoint_any_tip"))
        if hasattr(self, "upg_anoint_combo"):
            self.upg_anoint_combo.setEditText("")
        self.set_upgrade_status(t("dash.upg.anoint_added", name=row.label), kind="info")

    def _add_anoint_notable(self, notable: NotablePassive) -> None:
        lang = get_language()
        disp = format_notable_display(notable, lang)
        opt_id = int(notable.option_id)
        for fw in list(self._custom_filter_widgets):
            if fw.row.stat_id == ANOINTS_ENCHANT_STAT_ID and fw.row.option_id is None:
                self._remove_custom_filter_widget(fw)
        for fw in self._custom_filter_widgets:
            if fw.row.stat_id == ANOINTS_ENCHANT_STAT_ID and fw.row.option_id == opt_id:
                fw.checkbox.setChecked(True)
                self.set_upgrade_status(t("dash.upg.anoint_added", name=disp), kind="info")
                return
        note_txt = ""
        if lang == "tr" and notable.tr_name and notable.tr_name.lower() != notable.name.lower():
            note_txt = notable.tr_name
        row = TradeFilterRow(
            label=f"Allocates {notable.name}",
            stat_id=ANOINTS_ENCHANT_STAT_ID,
            enabled=True,
            origin_tag="ENC",
            tier_tag="ENC",
            is_key_mod=True,
            option_id=opt_id,
            option_text=notable.name,
            note=note_txt,
        )
        fw = self.add_custom_filter_row(row)
        tip = format_notable_tooltip(notable, lang)
        if tip:
            fw.text_lbl.setToolTip(tip)
        if hasattr(self, "upg_anoint_combo"):
            self.upg_anoint_combo.setEditText("")
        self.set_upgrade_status(t("dash.upg.anoint_added", name=disp), kind="info")

    def _on_open_passive_tree_clicked(self) -> None:
        active_ids: set[int] = {
            int(fw.row.option_id)
            for fw in self._custom_filter_widgets
            if fw.row.stat_id == ANOINTS_ENCHANT_STAT_ID and fw.row.option_id is not None
        }
        dlg = PassiveTreePickerDialog(self, preselect_ids=active_ids, allow_any=True)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.picked_any:
            self._add_anoint_any()
        elif dlg.selected_notable is not None:
            self._add_anoint_notable(dlg.selected_notable)

    def _on_paste_anoint_clicked(self) -> None:
        cb = QApplication.clipboard()
        raw = cb.text() if cb is not None else ""
        if not (raw or "").strip():
            self.set_upgrade_status(t("dash.upg.anoint_empty_clip"), kind="warning")
            return
        nb = resolve_notable_from_text(raw)
        if nb is None:
            self.set_upgrade_status(t("dash.upg.anoint_not_found"), kind="warning")
            return
        self._add_anoint_notable(nb)

    def _on_add_anoint_clicked(self) -> None:
        raw = self.upg_anoint_combo.currentText().strip()
        if (
            not raw
            or raw == t("dash.upg.anoint_any_opt")
            or raw.lower() in ("any", "herhangi", "herhangi biri", "tümü", "tumu", "allocates #", "任意")
        ):
            self._add_anoint_any()
            return
        nb = self._upg_anoint_by_display.get(raw) or resolve_notable_from_text(raw)
        if nb is None:
            hits = search_notables(raw, limit=1)
            nb = hits[0] if hits else None
        if nb is None:
            self.set_upgrade_status(t("dash.upg.anoint_not_found"), kind="warning")
            return
        self._add_anoint_notable(nb)

    def _on_mod_picker_text_edited(self, text: str) -> None:
        tokens = [tok for tok in text.strip().lower().split() if tok]
        if not tokens:
            matched = self._custom_catalog_entries[:45]
        else:
            matched = [
                e for e in self._custom_catalog_entries
                if all(tok in e.get("search_text", "") for tok in tokens)
            ][:45]
        self._upg_mod_completer_model.setStringList([e["display"] for e in matched])
        if tokens and matched and self.upg_mod_picker_combo.isVisible():
            self._upg_mod_completer.complete()

    def _resolve_custom_entry(self, text: str) -> dict[str, Any] | None:
        clean = text.strip()
        if not clean:
            return None
        if clean in self._custom_entry_by_display:
            return self._custom_entry_by_display[clean]
        low = clean.lower()
        for e in self._custom_catalog_entries:
            if e["display"].lower() == low or e["ref"].lower() == low:
                return e
        idx = self.upg_mod_picker_combo.currentIndex()
        if idx >= 0 and self.upg_mod_picker_combo.itemText(idx).strip() == clean:
            data = self.upg_mod_picker_combo.itemData(idx)
            if isinstance(data, dict):
                return data
        tokens = [tok for tok in low.split() if tok]
        if tokens:
            for e in self._custom_catalog_entries:
                if all(tok in e.get("search_text", "") for tok in tokens):
                    return e
        return None

    def _on_add_custom_mod_clicked(self) -> None:
        raw_txt = self.upg_mod_picker_combo.currentText().strip()
        rec = self._resolve_custom_entry(raw_txt)
        if rec is None:
            if raw_txt:
                nb = resolve_notable_from_text(raw_txt)
                if nb is not None:
                    self._add_anoint_notable(nb)
                    self.upg_mod_picker_combo.setEditText("")
                    return
                self.set_upgrade_status(t("dash.upg.custom_mod_not_found", text=raw_txt), kind="warning")
            return
        if rec.get("has_options"):
            rec_sid = str(rec.get("stat_id") or "")
            if rec_sid.endswith(".stat_2954116742"):
                self._add_anoint_any(stat_id=rec_sid)
                self.upg_mod_picker_combo.setEditText("")
                return
            if hasattr(self, "upg_anoint_row_widget"):
                if not self.upg_anoint_row_widget.isVisible():
                    self.upg_anoint_row_widget.setVisible(True)
                self.upg_anoint_combo.setFocus()
            self.set_upgrade_status(t("dash.upg.anoint_ph"), kind="info")
            return
        lo = self.upg_mod_min_edit.value()
        hi = self.upg_mod_max_edit.value()
        if lo is not None and hi is not None and lo > hi:
            self.set_upgrade_status(
                t("dash.upg.err_min_gt_max", label=rec.get("display") or rec.get("ref") or raw_txt, min=lo, max=hi),
                kind="warning",
            )
            return
        if rec.get("filter_kind"):
            row = TradeFilterRow(
                label=rec["display"],
                value=lo,
                enabled=True,
                filter_kind=str(rec["filter_kind"]),
                origin_tag="STAT",
                tier_tag="STAT",
                is_key_mod=True,
                min_val=lo,
                max_val=hi,
            )
        else:
            row = TradeFilterRow(
                label=str(rec["ref"]),
                value=lo,
                enabled=True,
                stat_id=str(rec["stat_id"]),
                origin_tag=str(rec.get("tag", "MOD")),
                tier_tag=str(rec.get("tag", "MOD")),
                invert=bool(rec.get("invert", False)),
                is_key_mod=True,
                min_val=lo,
                max_val=hi,
            )
        self.add_custom_filter_row(row)
        self.upg_mod_min_edit.set_value(None)
        self.upg_mod_max_edit.set_value(None)
        self.upg_mod_picker_combo.setEditText("")

    def add_custom_filter_row(self, row: TradeFilterRow) -> _UpgradeFilterRowWidget:
        self.upg_custom_empty_lbl.hide()
        count = self.upg_custom_filters_layout.count()
        if count > 0:
            last = self.upg_custom_filters_layout.itemAt(count - 1)
            if last is not None and last.spacerItem() is not None:
                self.upg_custom_filters_layout.takeAt(count - 1)

        fw = _UpgradeFilterRowWidget(row, removable=True, parent=self.upg_custom_filters_container)
        fw.removed.connect(self._remove_custom_filter_widget)
        fw.changed.connect(self._refresh_upgrade_summary_label)
        self._custom_filter_widgets.append(fw)
        self.upg_custom_filters_layout.addWidget(fw)
        self.upg_custom_filters_layout.addStretch(1)
        self._refresh_upgrade_summary_label()
        return fw

    def custom_filter_rows(self) -> list[TradeFilterRow]:
        return [fw.row for fw in self._custom_filter_widgets]

    def _remove_custom_filter_widget(self, fw: _UpgradeFilterRowWidget) -> None:
        if fw in self._custom_filter_widgets:
            self._custom_filter_widgets.remove(fw)
        self.upg_custom_filters_layout.removeWidget(fw)
        fw.hide()
        fw.setParent(None)
        fw.deleteLater()
        if not self._custom_filter_widgets:
            self.upg_custom_empty_lbl.show()
        self._refresh_upgrade_summary_label()

    def clear_custom_filters(self) -> None:
        for fw in list(self._custom_filter_widgets):
            self.upg_custom_filters_layout.removeWidget(fw)
            fw.hide()
            fw.setParent(None)
            fw.deleteLater()
        self._custom_filter_widgets.clear()
        self.upg_custom_empty_lbl.show()
        self._refresh_upgrade_summary_label()

    def _refresh_quick_chips(self) -> None:
        if not hasattr(self, "upg_quick_chips_layout"):
            return
        while self.upg_quick_chips_layout.count():
            item = self.upg_quick_chips_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        cls = self._selected_custom_class()
        rar = str(self.upg_rarity_combo.currentData() or "any").lower() if hasattr(self, "upg_rarity_combo") else "any"
        u_name = self.upg_name_combo.currentText().strip() if hasattr(self, "upg_name_combo") else ""
        is_weapon = self._is_weapon_class(cls)
        is_armour = (cls in ARMOUR_CLASSES) or (cls in ("All Armour", "Shields", "Bucklers", "Targes", "Foci"))

        if is_weapon:
            specs = [
                (t("dash.upg.q_dps"), "dps", "kind"),
                (t("dash.upg.q_pdps"), "pdps", "kind"),
                (t("dash.upg.q_aps"), "#% increased Attack Speed", "ref"),
                (t("dash.upg.q_phys_pct"), "#% increased Physical Damage", "ref"),
                (t("dash.upg.q_crit"), "#% to Critical Hit Chance", "ref"),
            ]
        elif cls == "Boots":
            specs = [
                (t("dash.upg.q_life"), "# to maximum Life", "ref"),
                (t("dash.upg.q_ele_res"), "#% total Elemental Resistance", "ref"),
                (t("dash.upg.q_move"), "#% increased Movement Speed", "ref"),
                (t("dash.upg.q_es"), "es", "kind"),
                (t("dash.upg.q_evasion"), "ev", "kind"),
            ]
        elif is_armour:
            specs = [
                (t("dash.upg.q_life"), "# to maximum Life", "ref"),
                (t("dash.upg.q_ele_res"), "#% total Elemental Resistance", "ref"),
                (t("dash.upg.q_armour"), "ar", "kind"),
                (t("dash.upg.q_evasion"), "ev", "kind"),
                (t("dash.upg.q_es"), "es", "kind"),
            ]
        elif cls in ("Life Flasks", "Mana Flasks", "Charms", "Flasks"):
            specs = []
        elif cls == "Amulets":
            specs = [
                (t("dash.upg.q_spirit"), WEIGHTED_SPIRIT_STAT_ID, "stat_id"),
                (t("dash.upg.q_int"), "pseudo.pseudo_total_intelligence", "stat_id"),
                (t("dash.upg.q_life"), "# to maximum Life", "ref"),
                (t("dash.upg.q_ele_res"), "#% total Elemental Resistance", "ref"),
                (t("dash.upg.q_es"), "# to maximum Energy Shield", "ref"),
            ]
        elif cls == "Jewels":
            specs = [
                (t("dash.upg.q_life"), "# to maximum Life", "ref"),
                (t("dash.upg.q_ele_res"), "#% total Elemental Resistance", "ref"),
                (t("dash.upg.q_crit"), "#% increased Critical Hit Chance", "ref"),
            ]
        else:
            specs = [
                (t("dash.upg.q_life"), "# to maximum Life", "ref"),
                (t("dash.upg.q_ele_res"), "#% total Elemental Resistance", "ref"),
                (t("dash.upg.q_aps"), "#% increased Attack Speed", "ref"),
                (t("dash.upg.q_crit"), "#% increased Critical Hit Chance", "ref"),
                (t("dash.upg.q_es"), "# to maximum Energy Shield", "ref"),
            ]

        if hasattr(self, "upg_quick_lbl"):
            self.upg_quick_lbl.setVisible(bool(specs))
        for label, target, mode in specs:
            btn = QPushButton(label)
            btn.setObjectName("QuickStatChip")
            btn.clicked.connect(lambda _=False, trg=target, md=mode, lbl=label: self._on_quick_chip_clicked(trg, md, lbl))
            self.upg_quick_chips_layout.addWidget(btn)

        # Ortak smart_search_presets.py üzerinden Vaal / Unique / Magic (Craft) kısayolları
        if cls not in ("Life Flasks", "Mana Flasks", "Charms", "Flasks"):
            from ..smart_search_presets import get_smart_presets
            existing_targets = {t_val.lower() for _l, t_val, _m in specs}
            added_any = False
            for chip in get_smart_presets(cls, rar, u_name):
                if chip.kind == "corrupt":
                    continue  # Corrupted filtre kutusu olmayan Upgrade Finder'da sadece uygulanabilir stat/ekipman/soket/ilvl çipleri
                if chip.stat_id:
                    dup_key = chip.label().lower()
                    if dup_key in existing_targets:
                        continue
                elif chip.filter_kind and chip.filter_kind.lower() in existing_targets:
                    continue
                if chip.group_tag in ("VAAL", "UNIQUE", "MAGIC"):
                    s_btn = QPushButton(chip.label())
                    s_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    col_map = {
                        "VAAL": "background:#261829;border:1px solid #9652A3;color:#EDB8F7;",
                        "UNIQUE": "background:#2A2012;border:1px solid #A67B30;color:#F6CF75;",
                        "MAGIC": "background:#152236;border:1px solid #4A78B8;color:#9EC5FF;",
                    }
                    s_btn.setStyleSheet(
                        f"QPushButton {{ {col_map[chip.group_tag]} border-radius:10px; font-size:10px; font-weight:700; padding:2px 8px; }}"
                        "QPushButton:hover { border-color:#FFFFFF; color:#FFFFFF; }"
                    )
                    if chip.tooltip():
                        s_btn.setToolTip(chip.tooltip())
                    s_btn.clicked.connect(lambda _=False, ch=chip: self._on_smart_upgrade_chip_clicked(ch))
                    self.upg_quick_chips_layout.addWidget(s_btn)
                    added_any = True
            if added_any and hasattr(self, "upg_quick_lbl"):
                self.upg_quick_lbl.setVisible(True)
        self.upg_quick_chips_layout.addStretch(1)

    def _on_smart_upgrade_chip_clicked(self, chip: Any) -> None:
        if chip.filter_kind:
            self._on_quick_chip_clicked(chip.filter_kind, "kind", chip.label())
        elif chip.stat_id:
            if chip.stat_id.startswith("pseudo.") or chip.stat_id == WEIGHTED_SPIRIT_STAT_ID:
                orig_tag = "PSD"
            elif chip.stat_id.startswith("enchant."):
                orig_tag = "ENC"
            else:
                orig_tag = "MOD"
            row = TradeFilterRow(
                label=chip.label(),
                enabled=True,
                stat_id=chip.stat_id,
                min_val=chip.min_val,
                origin_tag=orig_tag,
                tier_tag=chip.group_tag,
                is_key_mod=True,
            )
            self.add_custom_filter_row(row)

    def _on_quick_chip_clicked(self, target: str, mode: str, fallback_label: str) -> None:
        for fw in self._custom_filter_widgets:
            if (
                (mode == "kind" and fw.row.filter_kind == target)
                or (mode == "stat_id" and fw.row.stat_id == target)
                or (mode == "ref" and fw.row.label.lower() == target.lower())
            ):
                if fw.min_edit is not None:
                    fw.min_edit.setFocus()
                    fw.min_edit.selectAll()
                return

        matched_rec: dict[str, Any] | None = None
        for rec in self._custom_catalog_entries:
            if mode == "kind" and rec.get("filter_kind") == target:
                matched_rec = rec
                break
            if mode == "stat_id" and rec.get("stat_id") == target:
                matched_rec = rec
                break
            if mode == "ref" and rec.get("ref", "").lower() == target.lower():
                matched_rec = rec
                break

        if matched_rec is not None:
            if matched_rec.get("filter_kind"):
                row = TradeFilterRow(
                    label=matched_rec["display"],
                    enabled=True,
                    filter_kind=str(matched_rec["filter_kind"]),
                    origin_tag="STAT",
                    tier_tag="STAT",
                    is_key_mod=True,
                )
            else:
                row = TradeFilterRow(
                    label=str(matched_rec["ref"]),
                    enabled=True,
                    stat_id=str(matched_rec["stat_id"]),
                    origin_tag=str(matched_rec.get("tag", "MOD")),
                    tier_tag=str(matched_rec.get("tag", "MOD")),
                    invert=bool(matched_rec.get("invert", False)),
                    is_key_mod=True,
                )
        elif mode == "kind":
            row = TradeFilterRow(
                label=fallback_label.lstrip("+ ").strip(),
                enabled=True,
                filter_kind=target,
                origin_tag="STAT",
                tier_tag="STAT",
                is_key_mod=True,
            )
        else:
            self.set_upgrade_status(t("dash.upg.custom_mod_not_found", text=fallback_label.lstrip("+ ").strip()), kind="warning")
            return

        fw = self.add_custom_filter_row(row)
        if fw.min_edit is not None:
            fw.min_edit.setFocus()

    def _refresh_custom_name_suggestions(self) -> None:
        if self._stat_catalog_provider is None or not hasattr(self, "upg_name_combo"):
            return
        if self._upgrade_mode != "custom":
            return
        cls = self._selected_custom_class()
        rarity = str(self.upg_rarity_combo.currentData() or "nonunique") if hasattr(self, "upg_rarity_combo") else "nonunique"
        bases = self._stat_catalog_provider.suggest_base_names_for_class(cls)
        uniques: list[str] = []
        if hasattr(self._stat_catalog_provider, "suggest_unique_names_for_class"):
            uniques = self._stat_catalog_provider.suggest_unique_names_for_class(cls)
        if rarity == "unique":
            items = uniques or bases
        elif rarity == "any":
            items = list(dict.fromkeys([*uniques, *bases]))
        else:
            items = list(dict.fromkeys([*bases, *uniques]))
        if items:
            self.upg_name_combo.blockSignals(True)
            cur_txt = self.upg_name_combo.currentText().strip()
            self.upg_name_combo.clear()
            self.upg_name_combo.addItems(items)
            self.upg_name_combo.setCurrentIndex(-1)
            self.upg_name_combo.setEditText(cur_txt)
            self.upg_name_combo.blockSignals(False)

    def _on_upgrade_rarity_changed(self, _idx: int = 0) -> None:
        self._refresh_custom_name_suggestions()
        self._refresh_quick_chips()
        self._refresh_upgrade_summary_label()

    def _on_custom_class_changed(self, _idx: int = 0) -> None:
        self._sync_sort_combo(preserve_value=True)
        self._refresh_custom_mod_catalog()
        self._refresh_anoint_bar_visibility()
        self._refresh_quick_chips()
        self._refresh_custom_name_suggestions()
        self._refresh_upgrade_summary_label()

    def _on_view_mode_changed(self, view_id: int) -> None:
        if hasattr(self, "gear_view_stack"):
            self.gear_view_stack.setCurrentIndex(1 if view_id == 1 else 0)

    def _sync_extra_chip_styles(self) -> None:
        for btn, slot_name in (
            (getattr(self, "upg_chip_jewel", None), "Mücevher"),
            (getattr(self, "upg_chip_other", None), "Diğer Ekipman"),
        ):
            if btn is not None:
                is_act = self._selected_gear_slot == slot_name
                btn.setProperty("active", "true" if is_act else "false")
                btn.style().unpolish(btn)
                btn.style().polish(btn)

    def _on_paperdoll_slot_selected(self, slot_key: str) -> None:
        self._selected_gear_slot = slot_key
        if hasattr(self, "paperdoll"):
            self.paperdoll.set_selected_slot(slot_key)
        self._sync_extra_chip_styles()

        # Liste tablosunda satırı senkronize et
        for r in range(self.gear_list_table.rowCount()):
            cell = self.gear_list_table.item(r, 0)
            if cell is not None and str(cell.data(Qt.ItemDataRole.UserRole) or "") == slot_key:
                self.gear_list_table.blockSignals(True)
                self.gear_list_table.selectRow(r)
                self.gear_list_table.blockSignals(False)
                break

        equipped = self._equipped_gear.get(slot_key)
        pref_cls = equipped.item_class if equipped is not None else ""
        self._sync_class_combo_for_slot(slot_key, preferred_class=pref_cls)
        if equipped is not None:
            self._emit_upgrade_criteria_refresh()
        else:
            self._upgrade_current_item = None
            self._clear_upgrade_filters()
            if self._upgrade_mode != "custom":
                self.set_upgrade_mode("custom")
            else:
                self._refresh_upgrade_summary_label()

    def _on_paperdoll_custom_requested(self, slot_key: str) -> None:
        self._on_paperdoll_slot_selected(slot_key)
        self.set_upgrade_mode("custom")

    def _on_paperdoll_hover_entered(self, slot_key: str, global_rect: QRect) -> None:
        item = self._equipped_gear.get(slot_key)
        if item is not None and isinstance(global_rect, QRect) and global_rect.isValid():
            self._upg_preview_popup.show_for_item(item, slot_label(slot_key), global_rect)

    def _on_paste_to_selected_slot_clicked(self) -> None:
        target = self._selected_gear_slot or (self.paperdoll.selected_slot() if hasattr(self, "paperdoll") else "Silah (Ana El)")
        self.upgrade_paste_slot_requested.emit(target)

    def set_upgrade_mode(self, mode: str) -> None:
        target = "custom" if mode == "custom" else "upgrade"
        self._upgrade_mode = target
        if hasattr(self, "_upg_mode_group"):
            self._upg_mode_group.blockSignals(True)
            self.upg_mode_upgrade_btn.setChecked(target == "upgrade")
            self.upg_mode_custom_btn.setChecked(target == "custom")
            self._upg_mode_group.blockSignals(False)
        self._apply_mode_visibility()
        self._sync_sort_combo(preserve_value=True)
        self._refresh_upgrade_summary_label()

    def _apply_mode_visibility(self) -> None:
        is_custom = self._upgrade_mode == "custom"
        for w in (
            self.upg_gain_lbl,
            self.upg_gain_combo,
            self.upg_metric_lbl,
            self.upg_metric_combo,
            self.upg_uniques_chk,
            self.upg_same_base_chk,
            self.upg_fill_base_btn,
            self.upg_to_craft_btn,
        ):
            w.setVisible(not is_custom)
        for w in (
            self.upg_rarity_lbl,
            self.upg_rarity_combo,
            self.upg_match_lbl,
            self.upg_match_mode_combo,
            self.upg_builder_bar,
        ):
            w.setVisible(is_custom)
        self.upg_filters_stack.setCurrentIndex(1 if is_custom else 0)
        if self.upg_search_btn.isEnabled():
            self.upg_search_btn.setText(t("dash.upg.custom_search_btn") if is_custom else t("dash.upg.search_btn"))

    def _refresh_upgrade_summary_label(self) -> None:
        if not hasattr(self, "upg_item_summary_lbl"):
            return
        if self._upgrade_mode == "custom":
            slot_txt = slot_label(self._selected_gear_slot) if self._selected_gear_slot else slot_label("Silah (Ana El)")
            cls_txt = self._item_class_label(self._selected_custom_class() or "All Weapons")
            active_cnt = sum(1 for fw in self._custom_filter_widgets if fw.row.enabled)
            self.upg_item_summary_lbl.setText(
                t("dash.upg.summary_custom", slot=slot_txt, cls=cls_txt, count=active_cnt)
            )
        elif self._upgrade_current_item is not None:
            sum_str = summarize_equipped_item(self._upgrade_current_item)
            self.upg_item_summary_lbl.setText(
                t("dash.upg.summary_sel", title=self._upgrade_current_item.display_title, summary=sum_str)
            )
        elif self._selected_gear_slot:
            self.upg_item_summary_lbl.setText(
                t("dash.upg.summary_slot_empty", slot=slot_label(self._selected_gear_slot))
            )
        else:
            self.upg_item_summary_lbl.setText(t("dash.upg.summary_empty"))

    def _on_fill_base_name_clicked(self) -> None:
        if self._upgrade_current_item and self._upgrade_current_item.base_type:
            self.upg_name_combo.setCurrentText(self._upgrade_current_item.base_type)

    def _on_same_base_toggled(self, checked: bool) -> None:
        if not self._upgrade_current_item or not self._upgrade_current_item.base_type:
            return
        cur_txt = self.upg_name_combo.currentText().strip()
        base = self._upgrade_current_item.base_type
        if checked and not cur_txt:
            self.upg_name_combo.setCurrentText(base)
        elif not checked and cur_txt.lower() == base.lower():
            self.upg_name_combo.setCurrentIndex(-1)
            self.upg_name_combo.setEditText("")

    def current_upgrade_options(self) -> UpgradeSearchOptions:
        max_lvl = int(self.upg_max_lvl_spin.value())
        match_val = self.upg_match_mode_combo.currentData()
        match_all = True if match_val is None else bool(match_val)
        return UpgradeSearchOptions(
            max_budget=float(self.upg_budget_spin.value()),
            budget_currency=str(self.upg_currency_combo.currentData() or "exalted_eq"),  # type: ignore[arg-type]
            max_level=max_lvl if max_lvl > 0 else None,
            min_gain_pct=float(self.upg_gain_combo.currentData() if self.upg_gain_combo.currentData() is not None else 10.0),
            primary_metric=str(self.upg_metric_combo.currentData() or "auto"),  # type: ignore[arg-type]
            sort_mode=str(self.upg_sort_combo.currentData() or "best_in_budget"),  # type: ignore[arg-type]
            instant_only=self.upg_instant_chk.isChecked(),
            include_uniques=self.upg_uniques_chk.isChecked(),
            same_base_only=self.upg_same_base_chk.isChecked(),
            name_query=self.upg_name_combo.currentText().strip(),
            search_mode="custom" if self._upgrade_mode == "custom" else "upgrade",  # type: ignore[arg-type]
            item_class_override=self._selected_custom_class(),
            rarity_filter=str(self.upg_rarity_combo.currentData() or "nonunique"),
            match_all_mods=match_all,
        )

    def set_equipped_gear(self, gear_map: dict[str, ParsedItem], selected_slot: str = "") -> None:
        self._equipped_gear = dict(gear_map)
        if hasattr(self, "paperdoll"):
            self.paperdoll.set_equipped_items(gear_map)

        ordered = [s for s in SLOT_ORDER if s in gear_map] + [k for k in gear_map if k not in SLOT_ORDER]
        self.gear_list_table.setRowCount(len(ordered))
        row_to_select = -1
        for r, slot in enumerate(ordered):
            it = gear_map[slot]
            s_item = QTableWidgetItem(slot_label(slot))
            s_item.setData(Qt.ItemDataRole.UserRole, slot)
            s_item.setForeground(QColor("#F3CA63"))
            self.gear_list_table.setItem(r, 0, s_item)

            sum_txt = f"{it.name or it.base_type}\n{summarize_equipped_item(it)}"
            self.gear_list_table.setItem(r, 1, QTableWidgetItem(sum_txt))
            if selected_slot and slot == selected_slot:
                row_to_select = r

        if row_to_select < 0 and ordered and not selected_slot:
            row_to_select = 0
        if row_to_select >= 0:
            self.gear_list_table.selectRow(row_to_select)
            self._selected_gear_slot = ordered[row_to_select]
        elif selected_slot:
            self._selected_gear_slot = selected_slot
            self._upgrade_current_item = None
            self._clear_upgrade_filters()
        else:
            self._selected_gear_slot = "Silah (Ana El)" if not ordered else ordered[0]
            self._upgrade_current_item = None
            self.upg_name_combo.clear()
            self.upg_name_combo.setCurrentIndex(-1)
            self.upg_name_combo.setEditText("")
            self._clear_upgrade_filters()

        if hasattr(self, "paperdoll"):
            self.paperdoll.set_selected_slot(self._selected_gear_slot or "Silah (Ana El)")
        self._sync_extra_chip_styles()
        eq_item = self._equipped_gear.get(self._selected_gear_slot)
        self._sync_class_combo_for_slot(
            self._selected_gear_slot or "Silah (Ana El)",
            preferred_class=eq_item.item_class if eq_item is not None else "",
        )
        self._refresh_upgrade_summary_label()

        if hasattr(self, "craft_gear_combo"):
            prev_slot = str(self.craft_gear_combo.currentData() or "")
            self.craft_gear_combo.blockSignals(True)
            self.craft_gear_combo.clear()
            self.craft_gear_combo.addItem(t("dash.craft.gear_placeholder"), "")
            for slot in ordered:
                it = gear_map[slot]
                self.craft_gear_combo.addItem(f"{slot_label(slot)}: {it.display_title}", slot)
            idx = self.craft_gear_combo.findData(prev_slot)
            if idx >= 0:
                self.craft_gear_combo.setCurrentIndex(idx)
            self.craft_gear_combo.blockSignals(False)

    def set_upgrade_item_context(
        self,
        item: ParsedItem,
        filter_rows: list[TradeFilterRow],
        suggested_names: list[str] | None = None,
    ) -> None:
        prev_item = self._upgrade_current_item
        same_item = (
            prev_item is not None
            and prev_item.base_type == item.base_type
            and prev_item.name == item.name
        )
        self._upgrade_current_item = item
        if self._selected_gear_slot:
            self._sync_class_combo_for_slot(self._selected_gear_slot, preferred_class=item.item_class)
        self._refresh_upgrade_summary_label()

        self.upg_name_combo.blockSignals(True)
        prev_text = self.upg_name_combo.currentText().strip()
        self.upg_name_combo.clear()
        if suggested_names:
            self.upg_name_combo.addItems(suggested_names)
            if not self._upg_catalog_names:
                comp = QCompleter(list(suggested_names), self)
                comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                comp.setFilterMode(Qt.MatchFlag.MatchContains)
                comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
                self._upg_name_completer = comp
                self.upg_name_combo.setCompleter(comp)
        if self.upg_same_base_chk.isChecked() and item.base_type:
            self.upg_name_combo.setCurrentText(item.base_type)
        elif same_item and prev_text:
            self.upg_name_combo.setCurrentText(prev_text)
        else:
            self.upg_name_combo.setCurrentIndex(-1)
            self.upg_name_combo.setEditText("")
        self.upg_name_combo.blockSignals(False)

        self._clear_upgrade_filters()
        for row in filter_rows:
            fw = _UpgradeFilterRowWidget(row, removable=False, parent=self.upg_filters_container)
            self.upg_filters_layout.addWidget(fw)
            self._upgrade_filter_widgets.append(fw)
        self.upg_filters_layout.addStretch(1)

    def _clear_upgrade_filters(self) -> None:
        while self.upg_filters_layout.count():
            child = self.upg_filters_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._upgrade_filter_widgets.clear()

    def _apply_upgrade_result_headers(self, is_custom: bool) -> None:
        self.upg_results_table.setHorizontalHeaderLabels([
            t("dash.upg.col.price"),
            t("dash.upg.col.match_type") if is_custom else t("dash.upg.col.gain"),
            t("dash.upg.col.cand"),
            t("dash.upg.col.primary"),
            t("dash.upg.col.mods_summary") if is_custom else t("dash.upg.col.diff"),
            t("dash.upg.col.lvl"),
            t("dash.upg.col.seller"),
            t("dash.upg.col.actions"),
        ])

    def set_upgrade_result(self, result: UpgradeSearchResult) -> None:
        self._last_upgrade_result = result
        self.set_upgrade_busy(False)
        self._upgrade_candidates = list(result.candidates)
        is_custom = (
            (not result.current_item.raw_text and not result.current_item.base_type)
            or (bool(result.candidates) and result.candidates[0].primary_gain_pct is None)
        )
        self._upg_last_result_was_custom = is_custom
        self._apply_upgrade_result_headers(is_custom)

        if result.error:
            err_msg = result.error
            m_inv = re.search(r"Invalid filter:\s*([a-zA-Z0-9_.\-]+)", err_msg, re.IGNORECASE)
            if m_inv:
                err_msg = f"{err_msg}\n{t('dash.upg.err_invalid_filter_hint', name=m_inv.group(1))}"
            self.set_upgrade_status(err_msg, kind="error")
        elif result.warning:
            self.set_upgrade_status(result.warning, kind="warning")
        elif not result.candidates:
            name_q = self.upg_name_combo.currentText().strip() if hasattr(self, "upg_name_combo") else ""
            if is_custom and name_q:
                msg = t("dash.upg.no_custom_name_results", name=name_q)
            elif is_custom:
                msg = t("dash.upg.no_custom_results")
            else:
                msg = t("dash.upg.no_results")
            self.set_upgrade_status(msg, kind="warning")
        else:
            if is_custom:
                self.set_upgrade_status(
                    t("dash.upg.found_custom", total=result.total, cand=len(result.candidates)),
                    kind="success",
                )
            else:
                better_cnt = sum(1 for c in result.candidates if c.verdict in ("big_upgrade", "upgrade"))
                self.set_upgrade_status(
                    t(
                        "dash.upg.found",
                        total=result.total,
                        cand=len(result.candidates),
                        better=better_cnt,
                    ),
                    kind="success",
                )

        self._upg_row_hideout_buttons.clear()
        self._hide_upgrade_preview()
        self.upg_results_table.setRowCount(len(result.candidates))
        for r, cand in enumerate(result.candidates):
            lst = cand.listing
            amt = int(lst.original_amount) if lst.original_amount == int(lst.original_amount) else lst.original_amount
            p_txt = (
                format_exalted(lst.exalted_value)
                if lst.original_currency == "exalted"
                else f"{amt} {lst.original_currency}\n({format_exalted(lst.exalted_value)})"
            )
            p_item = QTableWidgetItem(p_txt)
            p_item.setForeground(QColor("#F3CA63"))
            self.upg_results_table.setItem(r, 0, p_item)

            if is_custom or cand.primary_gain_pct is None:
                rarity_str = cand.item.rarity or cand.verdict_label or "Rare"
                g_item = QTableWidgetItem(rarity_str)
                r_color = {
                    "Unique": "#D8843B",
                    "Rare": "#F3D37A",
                    "Magic": "#8FA8FF",
                    "Normal": "#C8CFD9",
                }.get(rarity_str, "#9DA7BE")
                g_item.setForeground(QColor(r_color))
            else:
                v_lbl = upgrade_verdict_label(cand.verdict)
                sign = "+" if cand.primary_gain_pct > 0 else ""
                gain_txt = f"{sign}{cand.primary_gain_pct:.0f}% {v_lbl}"
                g_item = QTableWidgetItem(gain_txt)
                g_item.setForeground(QColor(_UPGRADE_VERDICT_COLORS.get(cand.verdict, "#9DA7BE")))
            self.upg_results_table.setItem(r, 1, g_item)

            it_title = cand.item.display_title
            self.upg_results_table.setItem(r, 2, QTableWidgetItem(it_title))

            val_txt = f"{cand.candidate_primary:.1f}" if cand.candidate_primary != int(cand.candidate_primary) else f"{int(cand.candidate_primary)}"
            if is_custom or cand.primary_gain_pct is None:
                prim_cell_txt = f"{cand.primary_label}: {val_txt}" if cand.candidate_primary > 0 else "—"
            else:
                cur_txt = f"{cand.current_primary:.1f}" if cand.current_primary != int(cand.current_primary) else f"{int(cand.current_primary)}"
                old_txt = t("dash.upg.old_val", val=cur_txt)
                prim_cell_txt = f"{cand.primary_label}: {val_txt}\n{old_txt}"
            self.upg_results_table.setItem(r, 3, QTableWidgetItem(prim_cell_txt))

            if is_custom or cand.primary_gain_pct is None:
                diff_summary = " · ".join(cand.pros[:3]) or "—"
            else:
                parts: list[str] = []
                if cand.pros:
                    parts.append("✓ " + ", ".join(cand.pros[:3]))
                if cand.cons:
                    parts.append("✗ " + ", ".join(cand.cons[:2]))
                diff_summary = "  |  ".join(parts) or "—"
            self.upg_results_table.setItem(r, 4, QTableWidgetItem(diff_summary))

            lv_txt = f"Lv{cand.item.req_level}" if cand.item.req_level else (f"iLv{lst.item_level}" if lst.item_level else "—")
            self.upg_results_table.setItem(r, 5, QTableWidgetItem(lv_txt))

            s_item = QTableWidgetItem(f"{lst.seller} ({lst.age_text})")
            self.upg_results_table.setItem(r, 6, s_item)
            self.upg_results_table.setCellWidget(r, 7, self._build_upgrade_actions_widget(r, lst))

        if result.candidates:
            self.upg_results_table.selectRow(0)
            self._on_upgrade_row_clicked(0, 0)
        else:
            self.upg_diff_lbl.setText(t("dash.upg.diff_none"))
            if hasattr(self, "upg_hideout_btn"):
                self.upg_hideout_btn.setText(t("dash.upg.hideout_btn"))

    def _build_upgrade_actions_widget(self, row: int, lst: TradeListing) -> QWidget:
        wrap = QWidget()
        wrap.setStyleSheet("background:transparent;")
        wrap.setProperty("upg_row", row)
        wrap.setMouseTracking(True)
        wrap.installEventFilter(self)

        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(4)

        trade_btn = QPushButton(t("overlay.btn.row_trade"))
        trade_btn.setObjectName("RowTradeBtn")
        trade_btn.setFixedHeight(24)
        trade_btn.setToolTip(t("overlay.tip.row_trade"))
        trade_btn.setProperty("upg_row", row)
        trade_btn.setMouseTracking(True)
        trade_btn.installEventFilter(self)
        trade_btn.clicked.connect(
            lambda _=False, url=lst.seller_url: self.open_trade_url_requested.emit(url) if url else None
        )
        lay.addWidget(trade_btn)

        is_securable = lst.sale_type == "securable" or bool(lst.hideout_token)
        if lst.continue_token:
            ho_txt = t("overlay.btn.row_confirm")
            ho_tip = t("overlay.tip.row_hideout")
            ho_obj = "RowHideoutBtn"
        elif is_securable:
            ho_txt = t("overlay.btn.row_hideout")
            ho_tip = t("overlay.tip.row_hideout")
            ho_obj = "RowHideoutBtn"
        else:
            ho_txt = t("overlay.btn.row_whisper")
            ho_tip = t("overlay.tip.row_whisper")
            ho_obj = "RowWhisperBtn"

        ho_btn = QPushButton(ho_txt)
        ho_btn.setObjectName(ho_obj)
        ho_btn.setFixedHeight(24)
        ho_btn.setToolTip(ho_tip)
        ho_btn.setProperty("upg_row", row)
        ho_btn.setMouseTracking(True)
        ho_btn.installEventFilter(self)
        ho_btn.clicked.connect(lambda _=False, target=lst: self._on_upgrade_hideout_clicked(target))
        lay.addWidget(ho_btn)

        self._upg_row_hideout_buttons.append((lst, ho_btn))
        return wrap

    def _on_upgrade_hideout_clicked(self, listing: TradeListing) -> None:
        self.set_upgrade_status(t("trade.action.sending", seller=listing.seller), kind="warning")
        self.upgrade_hideout_requested.emit(listing)

    def set_upgrade_action_feedback(self, message: str, kind: str = "warning", listing: TradeListing | None = None) -> None:
        self.set_upgrade_status(message, kind=kind)
        if listing is not None:
            for item_lst, btn in self._upg_row_hideout_buttons:
                if item_lst is listing or (listing.listing_id and item_lst.listing_id == listing.listing_id):
                    if item_lst.continue_token:
                        btn.setText(t("overlay.btn.row_confirm"))
                    else:
                        is_sec = item_lst.sale_type == "securable" or bool(item_lst.hideout_token)
                        btn.setText(t("overlay.btn.row_hideout") if is_sec else t("overlay.btn.row_whisper"))
        row = self.upg_results_table.currentRow()
        if 0 <= row < len(self._upgrade_candidates) and hasattr(self, "upg_hideout_btn"):
            sel = self._upgrade_candidates[row].listing
            if sel.continue_token:
                self.upg_hideout_btn.setText(t("overlay.btn.row_confirm"))
            elif sel.sale_type == "securable" or bool(sel.hideout_token):
                self.upg_hideout_btn.setText(t("dash.upg.hideout_btn"))
            else:
                self.upg_hideout_btn.setText(t("overlay.btn.row_whisper"))

    def _on_upgrade_cell_entered(self, row: int, col: int) -> None:
        if col == 7:
            self._hide_upgrade_preview()
            return
        self._show_upgrade_preview(row)

    def _show_upgrade_preview(self, row: int) -> None:
        if not (0 <= row < len(self._upgrade_candidates)):
            self._hide_upgrade_preview()
            return
        if self._upg_preview_row == row and self._upg_preview_popup.isVisible():
            return
        self._upg_preview_row = row
        lst = self._upgrade_candidates[row].listing
        vp = self.upg_results_table.viewport()
        y_pos = self.upg_results_table.rowViewportPosition(row)
        row_h = self.upg_results_table.rowHeight(row) or 40
        g_tl = vp.mapToGlobal(QPoint(0, y_pos))
        screen = QGuiApplication.screenAt(g_tl) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        win_rect = self.frameGeometry()
        if win_rect.right() + 490 <= avail.right() or win_rect.left() - 490 >= avail.left():
            anchor_rect = QRect(win_rect.left(), g_tl.y(), win_rect.width(), row_h)
            prefer_left = False
        else:
            anchor_rect = QRect(g_tl.x(), g_tl.y(), vp.width(), row_h)
            prefer_left = True
        self._upg_preview_popup.show_for_listing(lst, anchor_rect, prefer_left=prefer_left)

    def _hide_upgrade_preview(self) -> None:
        self._upg_preview_row = -1
        if hasattr(self, "_upg_preview_popup"):
            self._upg_preview_popup.hide_preview()

    def eventFilter(self, watched, event) -> bool:
        etype = event.type()
        if hasattr(self, "upg_results_table") and watched is self.upg_results_table.viewport():
            if etype == QEvent.Type.MouseMove:
                idx = self.upg_results_table.indexAt(event.position().toPoint())
                if idx.isValid() and idx.column() != 7:
                    self._show_upgrade_preview(idx.row())
                else:
                    self._hide_upgrade_preview()
            elif etype in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
                vp = self.upg_results_table.viewport()
                if not vp.rect().contains(vp.mapFromGlobal(QCursor.pos())):
                    self._hide_upgrade_preview()
        elif watched is not None and watched.property("upg_row") is not None:
            if etype in (QEvent.Type.Enter, QEvent.Type.MouseMove):
                self._hide_upgrade_preview()
            elif etype == QEvent.Type.Leave:
                vp = self.upg_results_table.viewport()
                if not vp.rect().contains(vp.mapFromGlobal(QCursor.pos())):
                    self._hide_upgrade_preview()
        elif hasattr(self, "market_live_table") and watched is self.market_live_table.viewport():
            if etype == QEvent.Type.MouseMove:
                idx = self.market_live_table.indexAt(event.position().toPoint())
                if idx.isValid() and idx.column() != 4:
                    self._show_market_live_preview(idx.row())
                else:
                    self._hide_market_live_preview()
            elif etype in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
                vp = self.market_live_table.viewport()
                if not vp.rect().contains(vp.mapFromGlobal(QCursor.pos())):
                    self._hide_market_live_preview()
        elif watched is not None and watched.property("market_live_row") is not None:
            if etype in (QEvent.Type.Enter, QEvent.Type.MouseMove):
                self._hide_market_live_preview()
            elif etype == QEvent.Type.Leave:
                vp = self.market_live_table.viewport()
                if not vp.rect().contains(vp.mapFromGlobal(QCursor.pos())):
                    self._hide_market_live_preview()
        elif hasattr(self, "market_detail_hover_box") and watched in (
            self.market_detail_hover_box,
            self.market_detail_icon,
            self.market_detail_title,
            self.market_detail_meta,
        ):
            if etype in (QEvent.Type.Enter, QEvent.Type.HoverEnter, QEvent.Type.MouseMove):
                self._show_market_detail_preview()
            elif etype in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
                hb = self.market_detail_hover_box
                if not hb.rect().contains(hb.mapFromGlobal(QCursor.pos())):
                    self._hide_market_detail_preview()
        return super().eventFilter(watched, event)

    def _on_gear_table_clicked(self, row: int, _col: int) -> None:
        item_cell = self.gear_list_table.item(row, 0)
        if not item_cell:
            return
        slot = str(item_cell.data(Qt.ItemDataRole.UserRole) or item_cell.text())
        self._on_paperdoll_slot_selected(slot)

    def _emit_upgrade_criteria_refresh(self, _idx: int = 0) -> None:
        if not self._selected_gear_slot:
            return
        min_gain = float(self.upg_gain_combo.currentData() if self.upg_gain_combo.currentData() is not None else 10.0)
        metric = str(self.upg_metric_combo.currentData() or "auto")
        self.upgrade_gear_selected.emit(self._selected_gear_slot, min_gain, metric)

    def _on_remove_gear_clicked(self) -> None:
        if self._selected_gear_slot:
            self.upgrade_remove_gear_requested.emit(self._selected_gear_slot)

    def _maybe_auto_switch_unique_rarity(self, opts: UpgradeSearchOptions) -> UpgradeSearchOptions:
        """Bilinen bir Unique eşya adı arandığında UI nadirliğini otomatik 'Sadece Unique' yapar."""
        if not opts.name_query or self._stat_catalog_provider is None:
            return opts
        if not hasattr(self._stat_catalog_provider, "resolve_item_name_query"):
            return opts
        if opts.rarity_filter not in ("nonunique", "rare"):
            return opts
        kind, canonical = self._stat_catalog_provider.resolve_item_name_query(opts.name_query)
        if kind != "unique":
            return opts
        idx = self.upg_rarity_combo.findData("unique")
        if idx >= 0:
            self.upg_rarity_combo.blockSignals(True)
            self.upg_rarity_combo.setCurrentIndex(idx)
            self.upg_rarity_combo.blockSignals(False)
            self._refresh_upgrade_summary_label()
            self.set_upgrade_status(t("dash.upg.auto_unique_switched", name=canonical), kind="info")
        return self.current_upgrade_options()

    def _on_upgrade_search_clicked(self) -> None:
        opts = self.current_upgrade_options()
        if self._upgrade_mode == "custom":
            opts = self._maybe_auto_switch_unique_rarity(opts)
            rows = [fw.row for fw in self._custom_filter_widgets if fw.row.enabled]
            if not rows and not opts.name_query:
                self.set_upgrade_status(t("dash.upg.need_custom_filter"), kind="warning")
                return
            for r in rows:
                if r.min_val is not None and r.max_val is not None and r.min_val > r.max_val:
                    self.set_upgrade_status(
                        t("dash.upg.err_min_gt_max", label=r.label, min=r.min_val, max=r.max_val),
                        kind="warning",
                    )
                    return
            cls = self._selected_custom_class() or "All Weapons"
            self.set_upgrade_busy(True, t("dash.upg.custom_searching_msg"))
            self.upgrade_custom_search_requested.emit(cls, rows, opts)
            return

        if not self._upgrade_current_item:
            self.set_upgrade_status(t("dash.upg.need_gear"), kind="warning")
            return
        rows = [fw.row for fw in self._upgrade_filter_widgets]
        self.set_upgrade_busy(True, t("dash.upg.searching_msg"))
        self.upgrade_search_requested.emit(self._upgrade_current_item, rows, opts)

    def _on_upgrade_open_site_clicked(self) -> None:
        opts = self.current_upgrade_options()
        if self._upgrade_mode == "custom":
            opts = self._maybe_auto_switch_unique_rarity(opts)
            rows = [fw.row for fw in self._custom_filter_widgets if fw.row.enabled]
            cls = self._selected_custom_class() or "All Weapons"
            self.upgrade_custom_open_trade_requested.emit(cls, rows, opts)
            return
        if not self._upgrade_current_item:
            self.set_upgrade_status(t("dash.upg.need_gear"), kind="warning")
            return
        rows = [fw.row for fw in self._upgrade_filter_widgets]
        self.upgrade_open_trade_requested.emit(self._upgrade_current_item, rows, opts)

    def _on_upgrade_live_search_clicked(self) -> None:
        opts = self.current_upgrade_options()
        if self._upgrade_mode == "custom":
            opts = self._maybe_auto_switch_unique_rarity(opts)
            rows = [fw.row for fw in self._custom_filter_widgets if fw.row.enabled]
            cls = self._selected_custom_class() or "All Weapons"
            self.upgrade_custom_live_search_requested.emit(cls, rows, opts)
            return
        if not self._upgrade_current_item:
            self.set_upgrade_status(t("dash.upg.need_gear"), kind="warning")
            return
        rows = [fw.row for fw in self._upgrade_filter_widgets]
        self.upgrade_live_search_requested.emit(self._upgrade_current_item, rows, opts)

    def _on_upgrade_row_clicked(self, row: int, _col: int) -> None:
        if not (0 <= row < len(self._upgrade_candidates)):
            return
        cand = self._upgrade_candidates[row]
        is_custom = self._upg_last_result_was_custom or cand.primary_gain_pct is None
        segs: list[str] = []
        lang = get_language()
        for mod in cand.item.mods:
            txt = mod.clean_text.strip()
            if mod.origin == ModOrigin.ENCHANT and txt.lower().startswith("allocates "):
                nb = resolve_notable_from_text(txt)
                if nb is not None:
                    effs = nb.stats_tr if (lang == "tr" and nb.stats_tr) else nb.stats_en
                    eff_txt = f" — {effs[0]}" if effs else ""
                    segs.append(f"✦ {format_notable_display(nb, lang)}{eff_txt}")
                else:
                    segs.append(f"✦ {txt}")
                break
        for d in cand.deltas[:6]:
            c1 = f"{d.candidate_val:.1f}" if d.candidate_val != int(d.candidate_val) else f"{int(d.candidate_val)}"
            if is_custom:
                segs.append(f"{d.label}: {c1}{d.unit}")
            else:
                sign = "+" if d.delta > 0 else ""
                d_str = f"{sign}{d.delta:.1f}" if d.delta != int(d.delta) else f"{sign}{int(d.delta)}"
                c0 = f"{d.current_val:.1f}" if d.current_val != int(d.current_val) else f"{int(d.current_val)}"
                segs.append(f"{d.label}: {c0}→{c1}{d.unit} ({d_str}{d.unit})")
        is_sec = cand.listing.sale_type == "securable" or bool(cand.listing.hideout_token)
        tip = t("dash.upg.sale_instant") if is_sec else t("dash.upg.sale_whisper")
        fallback_txt = (cand.item.rarity or cand.verdict_label) if is_custom else upgrade_verdict_label(cand.verdict)
        self.upg_diff_lbl.setText(
            f"[{tip}] {cand.item.display_title}:  "
            + ("  |  ".join(segs) or fallback_txt)
        )
        if hasattr(self, "upg_hideout_btn"):
            if cand.listing.continue_token:
                self.upg_hideout_btn.setText(t("overlay.btn.row_confirm"))
            elif cand.listing.sale_type == "securable" or bool(cand.listing.hideout_token):
                self.upg_hideout_btn.setText(t("dash.upg.hideout_btn"))
            else:
                self.upg_hideout_btn.setText(t("overlay.btn.row_whisper"))

    def _on_upgrade_row_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._upgrade_candidates):
            url = self._upgrade_candidates[row].listing.seller_url
            if url:
                self.open_trade_url_requested.emit(url)

    def _open_selected_upgrade_listing(self) -> None:
        row = self.upg_results_table.currentRow()
        if row < 0 and self._upgrade_candidates:
            row = 0
        self._on_upgrade_row_double_clicked(row, 0)

    def _hideout_selected_upgrade_listing(self) -> None:
        row = self.upg_results_table.currentRow()
        if row < 0 and self._upgrade_candidates:
            row = 0
        if 0 <= row < len(self._upgrade_candidates):
            self._on_upgrade_hideout_clicked(self._upgrade_candidates[row].listing)

    def _on_upgrade_to_craft_clicked(self) -> None:
        if not self._upgrade_current_item:
            self.set_upgrade_status(t("dash.upg.need_gear"), kind="warning")
            return
        self.upgrade_send_to_craft_requested.emit(self._upgrade_current_item)

    # --- Craft Önerisi Yardımcıları ---

    def set_craft_status(self, message: str, kind: str = "warning", is_default: bool = False) -> None:
        self._craft_status_is_default = is_default
        if not message:
            self.craft_warning_banner.hide()
            return
        obj = "ErrorBanner" if kind == "error" else "WarningBanner"
        self.craft_warning_banner.setObjectName(obj)
        self.craft_warning_banner.style().unpolish(self.craft_warning_banner)
        self.craft_warning_banner.style().polish(self.craft_warning_banner)
        color = "#F48B8B" if kind == "error" else "#F3CA63"
        self.craft_warning_lbl.setStyleSheet(f"color:{color};background:transparent;font-size:11px;")
        self.craft_warning_lbl.setText(message)
        self.craft_warning_banner.show()

    def current_craft_options(self) -> tuple[str, str]:
        budget = str(self.craft_budget_combo.currentData() or "auto")
        goal = str(self.craft_goal_combo.currentData() or "auto")
        return budget, goal

    def current_craft_direction_mode(self) -> str:
        return self._craft_direction_mode

    def set_craft_direction_mode(self, mode: str, *, emit: bool = False) -> None:
        norm = "item" if str(mode or "build").strip().lower() == "item" else "build"
        self._craft_direction_mode = norm
        self.craft_dir_build_btn.setChecked(norm == "build")
        self.craft_dir_item_btn.setChecked(norm == "item")
        self._refresh_craft_dna_pill()
        if emit:
            self._emit_craft_options_changed()

    def set_craft_build_profile(self, profile: Any | None) -> None:
        self._craft_build_profile = profile
        self._refresh_craft_dna_pill()
        if hasattr(self, "socketables_panel"):
            self.socketables_panel.set_build_profile(profile)

    def _refresh_craft_dna_pill(self) -> None:
        if not hasattr(self, "craft_build_dna_pill"):
            return
        prof = self._craft_build_profile
        summary = prof.dna_summary() if (prof is not None and hasattr(prof, "dna_summary")) else ""
        if self._craft_direction_mode == "item":
            self.craft_build_dna_pill.setText(t("dash.craft.dir.item_pill"))
            self.craft_build_dna_pill.setStyleSheet(
                "QPushButton { background-color: #1D2230; border: 1px solid #353D52; border-radius: 4px;"
                " color: #9DA7BE; font-size: 11px; font-weight: 600; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #F3CA63; color: #F5E8C4; }"
            )
            return
        if summary:
            self.craft_build_dna_pill.setText(f"DNA: {summary}")
            self.craft_build_dna_pill.setStyleSheet(
                "QPushButton { background-color: #1C2719; border: 1px solid #5D7E38; border-radius: 4px;"
                " color: #C5E87E; font-size: 11px; font-weight: 700; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #F3CA63; color: #F5E8C4; }"
            )
        else:
            self.craft_build_dna_pill.setText(t("build.dna.empty"))
            self.craft_build_dna_pill.setStyleSheet(
                "QPushButton { background-color: #18202E; border: 1px solid #35415B; border-radius: 4px;"
                " color: #9DA7BE; font-size: 11px; font-weight: 600; padding: 3px 9px; }"
                "QPushButton:hover { border-color: #F3CA63; color: #F5E8C4; }"
            )

    def _set_craft_subtab(self, index: int) -> None:
        idx = 1 if index == 1 else 0
        self.craft_right_stack.setCurrentIndex(idx)
        self.craft_sub_plan_btn.setChecked(idx == 0)
        self.craft_sub_sockets_btn.setChecked(idx == 1)

    def _on_craft_gear_combo_changed(self, _idx: int = 0) -> None:
        slot = str(self.craft_gear_combo.currentData() or "")
        if slot:
            self.craft_gear_selected.emit(slot)

    def _emit_craft_options_changed(self, _idx: int = 0) -> None:
        if self._craft_current_item is None:
            return
        budget, goal = self.current_craft_options()
        self.craft_options_changed.emit(self._craft_current_item, budget, goal)

    def _on_craft_to_upgrade_clicked(self) -> None:
        if self._craft_current_item is None:
            self.set_craft_status(t("dash.craft.need_item"), kind="warning")
            return
        self.craft_send_to_upgrade_requested.emit(self._craft_current_item)

    def set_craft_plan(self, plan: CraftPlanResult) -> None:
        self._craft_plan = plan
        self._craft_current_item = plan.analysis.item
        an = plan.analysis
        it = an.item

        self.craft_item_title_lbl.setText(it.display_title)
        meta_parts = [it.rarity or "—", it.item_class or t("overlay.item_fallback")]
        if it.req_level:
            meta_parts.append(f"Req Lv {it.req_level}")
        if it.item_level:
            meta_parts.append(f"iLv {it.item_level}")
        if plan.league:
            meta_parts.append(plan.league)
        self.craft_item_meta_lbl.setText(" · ".join(meta_parts))

        if an.max_affixes > 0:
            approx = "" if an.affix_counts_exact else "~"
            slots_txt = t(
                "dash.craft.slots_val",
                approx=approx,
                occ=an.occupied_affixes,
                maxa=an.max_affixes,
                open=an.open_affixes,
            )
        else:
            slots_txt = it.rarity or "—"
        self.craft_kpi_slots.setText(slots_txt)
        self.craft_kpi_slots.setStyleSheet(
            f"color:{'#7CE8A6' if an.open_affixes > 0 else '#F3CA63'};font-size:15px;font-weight:700;background:transparent;"
        )

        q_txt = f"%{an.current_quality} / %{an.max_quality}" if an.max_quality > 0 else t("dash.craft.none")
        self.craft_kpi_quality.setText(q_txt)
        eff_socks = int(getattr(plan, "effective_sockets", 0) or an.max_sockets or 0)
        s_txt = (
            t(
                "dash.craft.sock_val",
                cur=an.current_sockets,
                maxs=eff_socks,
                filled=an.filled_rune_mods,
            )
            if eff_socks > 0
            else t("dash.craft.none")
        )
        self.craft_kpi_sockets.setText(s_txt)

        if an.is_locked:
            st_txt = t("dash.craft.st.locked")
            st_col = "#F46060"
        elif an.unrevealed_desecrated:
            st_txt = t("dash.craft.st.well")
            st_col = "#6FE7D8"
        elif an.has_desecrated:
            st_txt = "Desecrated ✓"
            st_col = "#D17CF2"
        elif an.has_fractured:
            st_txt = "Fractured ✓"
            st_col = "#F3CA63"
        else:
            st_txt = t("dash.craft.st.ready")
            st_col = "#3DDC84"
        self.craft_kpi_desecrated.setText(st_txt)
        self.craft_kpi_desecrated.setStyleSheet(f"color:{st_col};font-size:14px;font-weight:700;background:transparent;")

        self.craft_verdict_lbl.setText(plan.verdict_headline or "—")
        if plan.safe_total_ex > 0:
            self.craft_safe_cost_lbl.setText(
                t("dash.craft.safe_cost_val", cost=format_exalted(plan.safe_total_ex))
            )
        elif an.is_locked:
            self.craft_safe_cost_lbl.setText(t("dash.craft.safe_cost_locked"))
        else:
            self.craft_safe_cost_lbl.setText(t("dash.craft.safe_cost_free"))
        self.craft_verdict_lbl.updateGeometry()
        if self.craft_verdict_card.layout() is not None:
            self.craft_verdict_card.layout().activate()

        # Mod ve öne çıkan stat özeti (RichText)
        html_lines: list[str] = []
        for hl in an.highlights:
            html_lines.append(f"<div style='color:#F3CA63;margin-bottom:3px;'>• {html.escape(hl)}</div>")
        if an.max_affixes > 0:
            side_note = (
                t("dash.craft.affix_dist", pre=an.prefix_count, suf=an.suffix_count)
                + (t("craft.affix_unk", unk=an.unknown_side_count) if an.unknown_side_count else "")
                + (" (Ctrl+Alt+C)" if an.affix_counts_exact else t("dash.craft.affix_est"))
            )
            html_lines.append(f"<div style='color:#9DA7BE;margin-bottom:6px;'>{side_note}</div>")
        origin_badges = {
            ModOrigin.IMPLICIT: ("IMP", "#6FE7D8"),
            ModOrigin.FRACTURED: ("FRAC", "#F3CA63"),
            ModOrigin.DESECRATED: ("DESEC", "#70E69A"),
            ModOrigin.CRAFTED: ("CRAFT", "#7DAFFF"),
            ModOrigin.RUNE: ("RUNE", "#D17CF2"),
            ModOrigin.ENCHANT: ("ENCH", "#E59A35"),
            ModOrigin.EXPLICIT: ("EXP", "#B5BED4"),
        }
        for mod in it.mods:
            tag, col = origin_badges.get(mod.origin, ("EXP", "#B5BED4"))
            tier_txt = f" T{mod.tier}" if mod.tier else ""
            html_lines.append(
                f"<div style='margin-bottom:2px;'><span style='color:{col};font-weight:700;'>[{tag}{tier_txt}]</span> "
                f"<span style='color:#DCE2F0;'>{html.escape(mod.clean_text)}</span></div>"
            )
        if an.unrevealed_desecrated:
            html_lines.append(
                f"<div style='margin-top:4px;color:#70E69A;font-weight:700;'>{html.escape(t('dash.craft.unrev_row'))}</div>"
            )
        self.craft_mods_lbl.setText("".join(html_lines) or t("dash.craft.no_mods"))

        mismatch_txt = str(getattr(plan, "build_mismatch_hint", "") or "")
        if mismatch_txt and self._craft_direction_mode == "build":
            self.craft_mismatch_lbl.setText(t("dash.craft.mismatch.msg", detail=mismatch_txt))
            self.craft_mismatch_banner.show()
        else:
            self.craft_mismatch_banner.hide()

        sock_opts = list(getattr(plan, "socketable_options", None) or [])
        self.craft_sub_sockets_btn.setText(t("dash.craft.sub.sockets", count=len(sock_opts)).replace("&", "&&"))
        if hasattr(self, "socketables_panel"):
            self.socketables_panel.set_plan(plan, rates=plan.rates)

        if plan.warnings:
            self.set_craft_status("  |  ".join(plan.warnings), kind="error" if an.is_locked else "warning")
        else:
            self.craft_warning_banner.hide()

        self._render_craft_table()

    def _render_craft_table(self) -> None:
        plan = self._craft_plan
        if plan is None:
            self._craft_visible_recs = []
            self.craft_table.setRowCount(0)
            return

        show_expensive = self.craft_show_expensive_chk.isChecked()
        filtered = [
            r
            for r in plan.recommendations
            if show_expensive or (r.risk != "high" and r.budget_tier != "endgame" and (r.unit_price_ex is None or r.unit_price_ex <= 50.0))
        ]
        self._craft_visible_recs = filtered
        self.craft_table.setRowCount(len(filtered))

        for row_idx, rec in enumerate(filtered):
            num_item = QTableWidgetItem(str(rec.step_order))
            num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.craft_table.setItem(row_idx, 0, num_item)

            phase_item = QTableWidgetItem(rec.phase_label)
            phase_item.setForeground(QColor(_CRAFT_BUDGET_COLORS.get(rec.budget_tier, "#CFD6E6")))
            self.craft_table.setItem(row_idx, 1, phase_item)

            cur_item = QTableWidgetItem(rec.currency_name)
            cur_item.setForeground(QColor("#F3CA63"))
            self.craft_table.setItem(row_idx, 2, cur_item)

            qty_item = QTableWidgetItem(f"{rec.quantity}x")
            qty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.craft_table.setItem(row_idx, 3, qty_item)

            is_free = rec.unit_price_ex == 0.0 and rec.currency_name == "Well of Souls"
            if is_free:
                cost_txt = t("dash.craft.free")
            elif rec.total_cost_ex is not None:
                if rec.quantity > 1 and rec.unit_price_ex is not None:
                    cost_txt = f"{format_exalted(rec.total_cost_ex)} ({rec.unit_price_ex:.1f} ea)"
                else:
                    cost_txt = format_exalted(rec.total_cost_ex)
            else:
                cost_txt = "—"
            cost_item = QTableWidgetItem(cost_txt)
            cost_item.setForeground(QColor("#3DDC84" if is_free else "#F3CA63"))
            self.craft_table.setItem(row_idx, 4, cost_item)

            risk_item = QTableWidgetItem(
                f"{craft_risk_label(rec.risk)} · {craft_budget_label(rec.budget_tier)}"
            )
            risk_item.setForeground(QColor(_CRAFT_RISK_COLORS.get(rec.risk, "#CFD6E6")))
            self.craft_table.setItem(row_idx, 5, risk_item)

            summary = rec.action_title or rec.why
            if rec.warning:
                summary += f"  ⚠ {rec.warning}"
            sum_item = QTableWidgetItem(summary)
            sum_item.setToolTip(
                rec.why + (t("dash.craft.tip_warn", warn=rec.warning) if rec.warning else "")
            )
            self.craft_table.setItem(row_idx, 6, sum_item)

        if filtered:
            self.craft_table.selectRow(0)
            self._on_craft_row_clicked(0, 0)
        else:
            self.craft_detail_title_lbl.setText(t("dash.craft.no_steps_title"))
            self.craft_detail_body_lbl.setText(t("dash.craft.no_steps_body"))
            self.craft_detail_warn_lbl.hide()
            self.craft_compare_sockets_btn.hide()

    def _on_craft_row_clicked(self, row: int, _col: int) -> None:
        if not (0 <= row < len(self._craft_visible_recs)):
            return
        rec = self._craft_visible_recs[row]
        self.craft_detail_title_lbl.setText(
            t(
                "dash.craft.detail_sel",
                step=rec.step_order,
                curr=rec.currency_name,
                qty=rec.quantity,
                title=rec.action_title,
            )
        )
        body = rec.why
        if rec.synergy_with:
            body += t("dash.craft.detail_syn", syn=rec.synergy_with)
        self.craft_detail_body_lbl.setText(body)
        if rec.warning:
            self.craft_detail_warn_lbl.setText(t("dash.craft.detail_warn", warn=rec.warning))
            self.craft_detail_warn_lbl.show()
        else:
            self.craft_detail_warn_lbl.hide()
        is_sock = rec.phase == "socket_alt" or rec.category_tag in ("Rune", "SoulCore", "Idol", "AbyssalEye", t("craft.tag.rune_core"))
        self.craft_compare_sockets_btn.setVisible(is_sock)

    def _on_craft_row_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._craft_visible_recs):
            rec = self._craft_visible_recs[row]
            if rec.currency_name and rec.currency_name != "Well of Souls":
                self.open_market_search_for(rec.currency_name)

    def _on_craft_lookup_market_clicked(self) -> None:
        row = self.craft_table.currentRow()
        if row < 0 and self._craft_visible_recs:
            row = 0
        self._on_craft_row_double_clicked(row, 0)

    def is_overlay_mode(self) -> bool:
        return bool(self._overlay_mode)

    def set_overlay_mode(self, enabled: bool, opacity: float | None = None) -> None:
        self._overlay_mode = bool(enabled)
        if opacity is not None:
            target_opacity = max(0.55, min(1.0, float(opacity)))
        else:
            target_opacity = max(0.55, min(1.0, float(getattr(self.config, "dashboard_opacity", 0.95))))

        flags = self.windowFlags()
        has_top = bool(flags & Qt.WindowType.WindowStaysOnTopHint)
        if has_top != self._overlay_mode:
            was_visible = self.isVisible()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._overlay_mode)
            if was_visible:
                self.show()

        if IS_WINDOWS and self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
            set_window_topmost(int(self.winId()), self._overlay_mode)

        self.setWindowOpacity(target_opacity if self._overlay_mode else 1.0)
        self.overlay_mode_btn.blockSignals(True)
        self.overlay_mode_btn.setChecked(self._overlay_mode)
        self.overlay_mode_btn.setText(
            t("dash.btn.overlay_on") if self._overlay_mode else t("dash.btn.overlay_off")
        )
        self.overlay_mode_btn.blockSignals(False)
        self.hide_to_game_btn.setVisible(self._overlay_mode)

    def _on_overlay_mode_btn_clicked(self, checked: bool) -> None:
        self.set_overlay_mode(checked)
        self.overlay_mode_toggled.emit(bool(checked))

    def hide_to_game(self) -> None:
        self.flush_ui_layout()
        self.hide()
        self.hidden_to_game_requested.emit()

    def load_config_into_ui(self, cfg: AppConfig) -> None:
        self.config = cfg
        lang_idx = self.lang_combo.findData(cfg.language)
        self.lang_combo.blockSignals(True)
        if lang_idx >= 0:
            self.lang_combo.setCurrentIndex(lang_idx)
        self.lang_combo.blockSignals(False)
        set_language(cfg.language)

        self.hk_check_edit.setText(cfg.hotkey_price_check)
        self.hk_trade_edit.setText(cfg.hotkey_open_trade)
        self.hk_quick_edit.setText(cfg.hotkey_quick_search)
        self.hk_dashboard_edit.setText(cfg.hotkey_toggle_dashboard)
        self.hk_hideout_edit.setText(cfg.hotkey_hideout)
        self.hideout_map_chk.setChecked(cfg.hideout_f5_open_world_map)
        self.opacity_slider.setValue(int(round(cfg.overlay_opacity * 100)))
        self.dash_overlay_chk.setChecked(cfg.dashboard_overlay_mode)
        self.dash_opacity_slider.setValue(int(round(cfg.dashboard_opacity * 100)))
        self.ingame_dock_chk.setChecked(cfg.show_ingame_dock)
        if hasattr(self, "session_hud_chk"):
            self.session_hud_chk.setChecked(bool(cfg.session_hud_enabled))
        if hasattr(self, "hud_show_chaos_chk"):
            self.hud_show_chaos_chk.setChecked(bool(cfg.hud_show_chaos))
            self.hud_show_zone_chk.setChecked(bool(cfg.hud_show_zone))
            self.hud_show_deaths_chk.setChecked(bool(cfg.hud_show_deaths))
            self.hud_show_build_chk.setChecked(bool(cfg.hud_show_build))
        if hasattr(self, "watcher_enabled_chk"):
            self.watcher_enabled_chk.setChecked(bool(cfg.watcher_enabled))
            self.watcher_interval_spin.setValue(max(45, min(300, int(cfg.watcher_interval_s))))
        if hasattr(self, "watcher_tab"):
            self.watcher_tab.set_running(bool(cfg.watcher_enabled))
            self.watcher_tab.set_interval(max(45, min(300, int(cfg.watcher_interval_s))))
        if hasattr(self, "client_log_edit"):
            self.client_log_edit.setText(cfg.client_log_path or "")
        self.instant_only_chk.setChecked(cfg.instant_buyout_only)
        self.roll_ratio_spin.setValue(round(cfg.min_roll_ratio * 100))
        self.char_level_spin.setValue(cfg.character_level)
        self.upg_max_lvl_spin.setValue(cfg.character_level)
        self.upg_budget_spin.setValue(cfg.upgrade_budget)
        cur_idx = self.upg_currency_combo.findData(cfg.upgrade_budget_currency)
        if cur_idx >= 0:
            self.upg_currency_combo.setCurrentIndex(cur_idx)
        self.account_name_edit.setText(cfg.account_name)
        self.shop_account_edit.setText(cfg.account_name)
        if hasattr(self, "shop_highlight_btn"):
            self.shop_highlight_btn.blockSignals(True)
            self.shop_highlight_btn.setChecked(bool(cfg.stash_highlight_enabled))
            self.shop_highlight_btn.blockSignals(False)
        if hasattr(self, "shop_heatmap_btn"):
            self.shop_heatmap_btn.blockSignals(True)
            self.shop_heatmap_btn.setChecked(bool(cfg.stash_heatmap_enabled))
            self.shop_heatmap_btn.blockSignals(False)
        if hasattr(self, "alerts_enabled_chk"):
            self.alerts_enabled_chk.setChecked(bool(cfg.alerts_enabled))
            self.alerts_mid_spin.setValue(float(cfg.alerts_mid_exalted))
            self.alerts_high_spin.setValue(float(cfg.alerts_high_divines))
        if hasattr(self, "chat_macros_chk"):
            self.chat_macros_chk.setChecked(bool(cfg.chat_macros_enabled))
            self.quick_replies_edit.setPlainText("\n".join(cfg.quick_replies or []))
        self.poesessid_edit.setText(cfg.poesessid)
        if hasattr(self, "poesessid_help_btn") and hasattr(self, "poesessid_guide_card"):
            show_guide = not bool((cfg.poesessid or "").strip())
            self.poesessid_help_btn.blockSignals(True)
            self.poesessid_help_btn.setChecked(show_guide)
            self.poesessid_help_btn.setText(
                t("dash.set.poesessid_help_hide") if show_guide else t("dash.set.poesessid_help_show")
            )
            self.poesessid_help_btn.blockSignals(False)
            self.poesessid_guide_card.setVisible(show_guide)
        self.show_start_chk.setChecked(cfg.show_dashboard_on_start)
        if hasattr(self, "show_news_ticker_chk"):
            self.show_news_ticker_chk.setChecked(bool(cfg.show_news_ticker))
            self.maint_alerts_chk.setChecked(bool(cfg.maintenance_alerts_enabled))
        if hasattr(self, "news_ticker"):
            self.news_ticker.set_ticker_enabled(bool(cfg.show_news_ticker))
            self.news_ticker.set_alerts_enabled(bool(cfg.maintenance_alerts_enabled))
        self.auto_update_chk.setChecked(cfg.auto_check_updates)
        self.show_whats_new_chk.setChecked(cfg.show_whats_new)
        self.set_history(cfg.history)
        self.set_overlay_mode(cfg.dashboard_overlay_mode, opacity=cfg.dashboard_opacity)
        self.retranslate_ui()

    def set_update_status(self, message: str, color: str = "#9DA7BE", busy: bool = False) -> None:
        if hasattr(self, "upd_status_lbl"):
            self.upd_status_lbl.setStyleSheet(f"color:{color};background:transparent;font-size:11px;")
            self.upd_status_lbl.setText(message)
        if hasattr(self, "check_upd_btn"):
            self.check_upd_btn.setEnabled(not busy)

    def set_data_pack_version(self, version: str) -> None:
        self._active_data_pack_ver = str(version or "").strip()
        if hasattr(self, "data_ver_badge_lbl"):
            if self._active_data_pack_ver:
                self.data_ver_badge_lbl.setText(t("dash.set.data_badge_ver", ver=self._active_data_pack_ver))
            else:
                self.data_ver_badge_lbl.setText(t("dash.set.data_badge_bundled"))
        if hasattr(self, "reset_data_btn"):
            self.reset_data_btn.setEnabled(bool(self._active_data_pack_ver))

    def set_data_update_status(self, message: str, color: str = "#9DA7BE", busy: bool = False) -> None:
        if hasattr(self, "data_upd_status_lbl"):
            self.data_upd_status_lbl.setStyleSheet(f"color:{color};background:transparent;font-size:11px;")
            self.data_upd_status_lbl.setText(message)
        if hasattr(self, "check_data_upd_btn"):
            self.check_data_upd_btn.setEnabled(not busy)
        if hasattr(self, "reset_data_btn") and busy:
            self.reset_data_btn.setEnabled(False)
        elif hasattr(self, "reset_data_btn"):
            self.reset_data_btn.setEnabled(bool(getattr(self, "_active_data_pack_ver", "")))

    def _emit_market_filter(self) -> None:
        cat = str(self.cat_combo.currentData() or "ALL")
        is_non_core = (
            cat != "ALL"
            and cat not in CORE_EXCHANGE_CATEGORIES
            and cat not in CORE_STASH_CATEGORIES
        )
        self.market_filter_changed.emit(
            self.market_search.text(),
            cat,
            bool(self.all_cats_chk.isChecked() or is_non_core),
        )

    def _open_market_row(self, row: int) -> None:
        if 0 <= row < len(self._market_rows):
            self.open_quote_requested.emit(self._market_rows[row])

    def _open_selected_market_row(self) -> None:
        row = self.market_table.currentRow()
        if row < 0 and self._market_rows:
            row = 0
        self._open_market_row(row)

    def _selected_market_quote_or_none(self) -> EconomyQuote | None:
        row = self.market_table.currentRow()
        if 0 <= row < len(self._market_rows):
            return self._market_rows[row]
        return self._market_selected_quote

    def _on_market_selection_changed(self) -> None:
        row = self.market_table.currentRow()
        if 0 <= row < len(self._market_rows):
            q = self._market_rows[row]
            self._show_market_quote_detail(q)

    def _on_market_row_double_clicked(self, row: int) -> None:
        if 0 <= row < len(self._market_rows):
            q = self._market_rows[row]
            self._show_market_quote_detail(q)
            self.market_live_search_requested.emit(
                q.name,
                q,
                self.market_live_instant_chk.isChecked(),
            )

    def _on_market_live_search_clicked(self) -> None:
        typed = self.market_search.text().strip()
        row = self.market_table.currentRow()
        sel_quote: EconomyQuote | None = None
        if 0 <= row < len(self._market_rows):
            cand = self._market_rows[row]
            if not typed:
                sel_quote = cand
                typed = cand.name
            elif self._quote_matches_typed(typed, cand):
                sel_quote = cand
        if not typed and sel_quote is None:
            self.market_live_status_lbl.setText(t("dash.mkt.live_need_query"))
            self.market_live_status_lbl.setStyleSheet("color:#F3CA63;font-size:10px;background:transparent;")
            return
        self.set_market_live_busy(typed or (sel_quote.name if sel_quote else ""))
        self.market_live_search_requested.emit(
            typed,
            sel_quote,
            self.market_live_instant_chk.isChecked(),
        )

    def _on_market_live_watch_clicked(self) -> None:
        typed = self.market_search.text().strip()
        sel_quote = self._selected_market_quote_or_none()
        if typed and not self._quote_matches_typed(typed, sel_quote):
            sel_quote = None
        if not typed and sel_quote is None:
            self.market_live_status_lbl.setText(t("dash.mkt.live_need_query"))
            self.market_live_status_lbl.setStyleSheet("color:#F3CA63;font-size:10px;background:transparent;")
            return
        self.market_live_watch_requested.emit(
            typed or (sel_quote.name if sel_quote else ""),
            sel_quote,
            self.market_live_instant_chk.isChecked(),
        )

    def _on_market_icon_ready(self, url: str, raw: bytes) -> None:
        if not hasattr(self, "market_detail_icon") or url != self._market_icon_url or not raw:
            return
        pm = QPixmap()
        if pm.loadFromData(raw):
            self.market_detail_icon.setPixmap(
                pm.scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.market_detail_icon.show()

    def set_item_details_client(self, client: ItemDetailsClient | None) -> None:
        self._item_details_client = client

    def _market_detail_cache_key(self, quote_obj: EconomyQuote) -> str:
        return ItemDetailsClient.cache_key(quote_obj, get_language())

    def _lookup_cached_market_detail(self, quote_obj: EconomyQuote) -> tuple[str, ParsedItem | None]:
        key = self._market_detail_cache_key(quote_obj)
        cached = self._market_detail_cache.get(key)
        if cached is not None:
            return key, cached
        if self._item_details_client is not None:
            disk_item = self._item_details_client.get_cached(quote_obj, get_language())
            if disk_item is not None:
                self._market_detail_cache[key] = disk_item
                self._market_detail_failed.discard(key)
                self._market_detail_pending.discard(key)
                return key, disk_item
        return key, None

    def _request_market_item_detail(self, quote_obj: EconomyQuote) -> None:
        if quote_obj is None or not (quote_obj.name or quote_obj.base_type):
            return
        key, cached = self._lookup_cached_market_detail(quote_obj)
        if cached is not None or key in self._market_detail_pending or key in self._market_detail_failed:
            return
        self._market_detail_pending.add(key)
        self.market_item_detail_requested.emit(quote_obj)

    def _show_market_detail_preview(self, *, force_refresh: bool = False) -> None:
        quote_obj = self._market_selected_quote
        if quote_obj is None or not hasattr(self, "market_detail_hover_box"):
            self._hide_market_detail_preview()
            return
        if self._market_detail_hover_active and self._upg_preview_popup.isVisible() and not force_refresh:
            return
        key, cached_item = self._lookup_cached_market_detail(quote_obj)
        if cached_item is None and key not in self._market_detail_failed:
            self._request_market_item_detail(quote_obj)
        known_mods = (
            get_known_unique_mods(quote_obj.name)
            if (quote_obj.category or "").startswith("Unique")
            else None
        )
        parsed_item, source_label = build_market_quote_preview(
            quote_obj,
            cached_item=cached_item,
            live_listings=self._market_live_listings,
            live_subject_key=self._market_live_subject_key,
            known_unique_mods=known_mods,
            category_display=category_label(quote_obj.category),
        )
        loading = cached_item is None and source_label != "Trade2" and key in self._market_detail_pending
        hb = self.market_detail_hover_box
        g_tl = hb.mapToGlobal(QPoint(0, 0))
        anchor_rect = QRect(g_tl.x(), g_tl.y(), max(hb.width(), 40), max(hb.height(), 36))
        self._market_detail_hover_active = True
        self._market_preview_row = -1
        if hasattr(self, "market_detail_icon"):
            self.market_detail_icon.setStyleSheet(
                "background:#0E1118;border:1px solid #C8A24B;border-radius:5px;"
            )
        self._upg_preview_popup.show_for_market_quote(
            quote_obj,
            parsed_item,
            anchor_rect,
            source_label=source_label,
            loading=loading,
            prefer_left=False,
        )

    def _hide_market_detail_preview(self) -> None:
        was_active = self._market_detail_hover_active
        self._market_detail_hover_active = False
        if hasattr(self, "market_detail_icon"):
            self.market_detail_icon.setStyleSheet(
                "background:#0E1118;border:1px solid #2F3647;border-radius:5px;"
            )
        if was_active and hasattr(self, "_upg_preview_popup"):
            self._upg_preview_popup.hide_preview()

    def set_market_item_detail_preview(self, cache_key: str, parsed_item: ParsedItem | None) -> None:
        self._market_detail_pending.discard(cache_key)
        if parsed_item is not None:
            if len(self._market_detail_cache) > 250:
                self._market_detail_cache.clear()
            self._market_detail_cache[cache_key] = parsed_item
            self._market_detail_failed.discard(cache_key)
        else:
            self._market_detail_failed.add(cache_key)
        if self._market_detail_hover_active and self._market_selected_quote is not None:
            if self._market_detail_cache_key(self._market_selected_quote) == cache_key:
                self._show_market_detail_preview(force_refresh=True)

    def _show_market_quote_detail(
        self,
        quote_obj: EconomyQuote | None,
        *,
        query_fallback: str = "",
        live_summary: tuple[float, float, float] | None = None,
        live_count: int = 0,
    ) -> None:
        if not hasattr(self, "market_history_chart"):
            return
        self._market_selected_quote = quote_obj
        ex_per_div = self._last_rates.exalted_per_divine if self._last_rates else 0.0

        if quote_obj is None:
            self._hide_market_detail_preview()
            if hasattr(self, "market_detail_hover_box"):
                self.market_detail_hover_box.setCursor(Qt.CursorShape.ArrowCursor)
            title = query_fallback.strip() or t("dash.mkt.chart_title")
            self.market_detail_title.setText(title)
            self.market_detail_meta.setText("")
            self.market_detail_chg_pill.setText("")
            self.market_detail_icon.clear()
            self.market_detail_icon.hide()
            self._market_icon_url = ""
            if live_summary is not None:
                lo, med, hi = live_summary
                self.market_price_ex_lbl.setText(format_exalted(med))
                self.market_price_div_lbl.setText(
                    format_divine(med / ex_per_div) if ex_per_div > 0 else ""
                )
                self.market_price_chaos_lbl.setText("")
                self.market_chart_src_lbl.setText(t("dash.mkt.chart_src_live", n=live_count))
            else:
                self.market_price_ex_lbl.setText("—")
                self.market_price_div_lbl.setText("")
                self.market_price_chaos_lbl.setText("")
                self.market_chart_src_lbl.setText("")
            self.market_history_chart.set_history(
                [],
                live_summary[1] if live_summary else 0.0,
                None,
                ex_per_div=ex_per_div,
                live_summary=live_summary,
            )
            return

        if hasattr(self, "market_detail_hover_box"):
            self.market_detail_hover_box.setCursor(Qt.CursorShape.PointingHandCursor)

        title = self._quote_display_name(quote_obj)
        self.market_detail_title.setText(title)
        meta_parts = [category_label(quote_obj.category)]
        if quote_obj.listing_count is not None:
            meta_parts.append(t("dash.mkt.listings", n=quote_obj.listing_count))
        elif quote_obj.volume_exalted is not None:
            meta_parts.append(t("dash.mkt.volume", vol=f"{quote_obj.volume_exalted:,.0f}"))
        self.market_detail_meta.setText(" · ".join(meta_parts))

        if quote_obj.change_7d is not None:
            sign = "+" if quote_obj.change_7d > 0 else ""
            col = "#3DDC84" if quote_obj.change_7d >= 0 else "#F46060"
            self.market_detail_chg_pill.setText(f"{sign}{quote_obj.change_7d:.1f}%")
            self.market_detail_chg_pill.setStyleSheet(f"color:{col};font-size:12px;font-weight:700;background:transparent;")
        else:
            self.market_detail_chg_pill.setText("")

        self.market_price_ex_lbl.setText(format_exalted(quote_obj.exalted_value))
        self.market_price_div_lbl.setText(format_divine(quote_obj.divine_value) if quote_obj.divine_value > 0 else "")
        self.market_price_chaos_lbl.setText(f"{quote_obj.chaos_value:.1f} C" if quote_obj.chaos_value > 0 else "")

        icon_url = quote_obj.icon_url or ""
        if not icon_url:
            fake = ParsedItem(
                raw_text="",
                item_class=quote_obj.category,
                rarity="Unique" if quote_obj.category.startswith("Unique") else "Currency",
                name=quote_obj.name,
                base_type=quote_obj.base_type,
            )
            icon_url = get_icon_resolver().resolve(fake)
        if icon_url != self._market_icon_url:
            self.market_detail_icon.clear()
            self.market_detail_icon.hide()
        self._market_icon_url = icon_url
        if icon_url:
            cached = self._market_icon_fetcher.get_cached(icon_url) if hasattr(self._market_icon_fetcher, "get_cached") else None
            if cached:
                pm = QPixmap()
                if pm.loadFromData(cached):
                    self.market_detail_icon.setPixmap(
                        pm.scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                    )
                    self.market_detail_icon.show()
            else:
                self._market_icon_fetcher.fetch_async(icon_url)
        else:
            self.market_detail_icon.clear()
            self.market_detail_icon.hide()

        has_spark = len([v for v in (quote_obj.sparkline or []) if v is not None]) >= 2
        self.market_history_chart.set_history(
            quote_obj.sparkline,
            quote_obj.exalted_value,
            quote_obj.change_7d,
            ex_per_div=ex_per_div,
            live_summary=live_summary if not has_spark else None,
        )
        if has_spark:
            self.market_chart_src_lbl.setText(t("dash.mkt.chart_src_ninja", src=quote_obj.source or "poe.ninja"))
        elif live_summary is not None:
            self.market_chart_src_lbl.setText(t("dash.mkt.chart_src_live", n=live_count))
        else:
            self.market_chart_src_lbl.setText("")

        if hasattr(self, "market_live_query_badge"):
            if quote_obj.base_type and quote_obj.base_type.lower() != quote_obj.name.lower():
                badge_txt = f"{quote_obj.name} · {quote_obj.base_type}"
            else:
                badge_txt = quote_obj.name
            self.market_live_query_badge.setText(badge_txt)
            self.market_live_query_badge.setVisible(bool(badge_txt))
        self._sync_market_roll_context(quote_obj)
        self._request_market_item_detail(quote_obj)
        if self._market_detail_hover_active:
            self._show_market_detail_preview(force_refresh=True)

    def _sync_market_roll_context(self, quote_obj: EconomyQuote | None) -> None:
        if not hasattr(self, "market_roll_bar"):
            return
        if quote_obj is None:
            self.market_roll_bar.hide()
            return
        is_unique = (quote_obj.category or "").startswith("Unique")
        key = (quote_obj.name or "").strip().lower()
        if not is_unique:
            if self._market_roll_key != key:
                self._market_roll_key = key
                self._market_roll_options = []
                self._clear_market_roll_filters(emit_badge=False)
                self._refresh_market_roll_rows(preserve_values=False)
            self.market_roll_bar.hide()
            return

        if key != self._market_roll_key:
            self._market_roll_key = key
            self._market_roll_options = get_known_unique_mods(quote_obj.name)
            self._clear_market_roll_filters(emit_badge=False)
            self._refresh_market_roll_rows(preserve_values=False)
        self.market_roll_bar.show()
        self._update_market_roll_badge()

    def set_market_unique_stat_options(
        self,
        options: list[UniqueStatOption],
        *,
        unique_key: str = "",
    ) -> None:
        """Trade2 ilanlarından çıkarılan doğrulamalı Unique stat listesini ve gözlemlenen aralıkları günceller."""
        if not hasattr(self, "market_roll_bar"):
            return
        k_norm = (unique_key or "").strip().lower()
        if k_norm and self._market_roll_key and k_norm != self._market_roll_key:
            return
        if k_norm:
            self._market_roll_key = k_norm
        self._market_roll_options = list(options or [])
        if self._market_roll_options:
            self.market_roll_bar.show()
        self._refresh_market_roll_rows(preserve_values=True)
        self._update_market_roll_badge()

    def _toggle_market_roll_panel(self, expanded: bool) -> None:
        if hasattr(self, "market_roll_scroll"):
            self.market_roll_scroll.setVisible(bool(expanded))
        self._update_market_roll_badge()

    @staticmethod
    def _parse_optional_roll_float(text: str) -> float | None:
        raw = (text or "").strip().replace(",", ".")
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def _clear_market_roll_filters(self, *, emit_badge: bool = True) -> None:
        for lo_edit, hi_edit in self._market_roll_inputs.values():
            lo_edit.clear()
            hi_edit.clear()
        if hasattr(self, "market_roll_corrupt_toggle"):
            self.market_roll_corrupt_toggle.set_corrupt_state("")
        if hasattr(self, "market_roll_sockets_combo"):
            self.market_roll_sockets_combo.setCurrentIndex(0)
        if emit_badge:
            self._update_market_roll_badge()

    def get_market_extra_filters(self) -> dict[str, Any]:
        """Piyasa Gezgini satır içi Unique stat/roll, Corrupted ve soket filtrelerini döner."""
        stat_filters: list[dict[str, Any]] = []
        if hasattr(self, "market_roll_bar") and self.market_roll_bar.isVisible():
            for sid, (lo_edit, hi_edit) in self._market_roll_inputs.items():
                lo_val = self._parse_optional_roll_float(lo_edit.text())
                hi_val = self._parse_optional_roll_float(hi_edit.text())
                if lo_val is not None or hi_val is not None:
                    stat_filters.append({"stat_id": sid, "min": lo_val, "max": hi_val})
        corr_state = (
            self.market_roll_corrupt_toggle.corrupt_state()
            if hasattr(self, "market_roll_corrupt_toggle") and self.market_roll_bar.isVisible()
            else ""
        )
        min_sockets = (
            int(self.market_roll_sockets_combo.currentData() or 0)
            if hasattr(self, "market_roll_sockets_combo") and self.market_roll_bar.isVisible()
            else 0
        )
        return {
            "stat_filters": stat_filters,
            "corrupt_state": corr_state,
            "min_sockets": min_sockets,
        }

    def _update_market_roll_badge(self) -> None:
        if not hasattr(self, "market_roll_toggle_btn"):
            return
        arrow = "▾" if self.market_roll_toggle_btn.isChecked() else "▸"
        n_opts = len(self._market_roll_options)
        txt = (
            t("dash.mkt.roll.toggle_count", n=n_opts)
            if n_opts > 0
            else t("dash.mkt.roll.toggle")
        )
        self.market_roll_toggle_btn.setText(f"{arrow} {txt}")

        extra = self.get_market_extra_filters()
        active_n = (
            len(extra["stat_filters"])
            + (1 if extra["corrupt_state"] else 0)
            + (1 if extra["min_sockets"] > 0 else 0)
        )
        if active_n > 0:
            self.market_roll_active_lbl.setText(t("dash.mkt.roll.active_count", n=active_n))
        else:
            self.market_roll_active_lbl.setText("")

    @staticmethod
    def _fmt_roll_num(val: float) -> str:
        return f"{int(val)}" if float(val).is_integer() else f"{val:g}"

    def _refresh_market_roll_rows(self, *, preserve_values: bool = True) -> None:
        if not hasattr(self, "market_roll_rows_lay"):
            return
        prev_vals: dict[str, tuple[str, str]] = {}
        if preserve_values:
            for sid, (lo_edit, hi_edit) in self._market_roll_inputs.items():
                if lo_edit.text().strip() or hi_edit.text().strip():
                    prev_vals[sid] = (lo_edit.text(), hi_edit.text())

        self._market_roll_inputs.clear()
        while self.market_roll_rows_lay.count():
            item = self.market_roll_rows_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not self._market_roll_options:
            hint = QLabel(t("dash.mkt.roll.empty_hint"))
            hint.setStyleSheet("color:#8E98AE;font-size:10px;background:transparent;padding:2px;")
            self.market_roll_rows_lay.addWidget(hint)
            return

        validator = QDoubleValidator(-99999.0, 99999.0, 2, self.market_roll_rows_host)
        for opt in self._market_roll_options:
            row_w = QWidget()
            row_w.setStyleSheet("background:transparent;")
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(2, 0, 2, 0)
            rl.setSpacing(6)

            tag_col = "#8BB8FF" if opt.origin == "implicit" else "#D9C386"
            lbl = QLabel(opt.label)
            lbl.setToolTip(f"{opt.label} ({opt.stat_id})")
            lbl.setStyleSheet(f"color:{tag_col};font-size:10px;background:transparent;")
            lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            lbl.setMinimumWidth(140)
            rl.addWidget(lbl, 1)

            if opt.obs_min is not None and opt.obs_max is not None:
                lo_s = self._fmt_roll_num(opt.obs_min)
                hi_s = self._fmt_roll_num(opt.obs_max)
                rng_txt = lo_s if lo_s == hi_s else f"{lo_s}–{hi_s}"
                rng_lbl = QLabel(rng_txt)
                rng_lbl.setToolTip(t("dash.mkt.roll.range_tip", lo=lo_s, hi=hi_s))
                rng_lbl.setStyleSheet(
                    "color:#9DA7BE;background:#161C28;border:1px solid #2A3244;"
                    "border-radius:3px;padding:0px 5px;font-size:9px;"
                )
                rng_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                rng_lbl.setMinimumWidth(54)
                rl.addWidget(rng_lbl)

            lo_edit = QLineEdit()
            lo_edit.setPlaceholderText(t("dash.mkt.roll.min_ph"))
            lo_edit.setFixedWidth(56)
            lo_edit.setFixedHeight(21)
            lo_edit.setValidator(validator)
            lo_edit.setStyleSheet(
                "QLineEdit { background:#121722; color:#F5D98A; border:1px solid #353E52;"
                "border-radius:3px; padding:0px 4px; font-size:10px; }"
                "QLineEdit:focus { border-color:#C9A44D; }"
            )
            hi_edit = QLineEdit()
            hi_edit.setPlaceholderText(t("dash.mkt.roll.max_ph"))
            hi_edit.setFixedWidth(56)
            hi_edit.setFixedHeight(21)
            hi_edit.setValidator(validator)
            hi_edit.setStyleSheet(lo_edit.styleSheet())

            if opt.stat_id in prev_vals:
                lo_edit.setText(prev_vals[opt.stat_id][0])
                hi_edit.setText(prev_vals[opt.stat_id][1])

            lo_edit.textChanged.connect(lambda _t: self._update_market_roll_badge())
            hi_edit.textChanged.connect(lambda _t: self._update_market_roll_badge())
            lo_edit.returnPressed.connect(self._on_market_live_search_clicked)
            hi_edit.returnPressed.connect(self._on_market_live_search_clicked)

            rl.addWidget(lo_edit)
            dash_lbl = QLabel("–")
            dash_lbl.setStyleSheet("color:#6F7A92;font-size:10px;background:transparent;")
            rl.addWidget(dash_lbl)
            rl.addWidget(hi_edit)

            self._market_roll_inputs[opt.stat_id] = (lo_edit, hi_edit)
            self.market_roll_rows_lay.addWidget(row_w)

    def set_market_live_busy(self, query_text: str = "") -> None:
        self._market_last_query = query_text
        if hasattr(self, "market_live_btn"):
            self.market_live_btn.setEnabled(False)
        if hasattr(self, "market_live_status_lbl"):
            self.market_live_status_lbl.setText(t("dash.mkt.live_searching"))
            self.market_live_status_lbl.setStyleSheet("color:#F3CA63;font-size:10px;background:transparent;")

    def _clear_market_live_widgets(self) -> None:
        self._market_live_row_buttons.clear()
        for r in range(self.market_live_table.rowCount()):
            old_w = self.market_live_table.cellWidget(r, 4)
            if old_w is not None:
                self.market_live_table.removeCellWidget(r, 4)
                old_w.hide()
                old_w.setParent(None)
                old_w.deleteLater()

    def set_market_live_result(
        self,
        res: TradeSearchResult,
        *,
        matched_quote: EconomyQuote | None = None,
        query_text: str = "",
    ) -> None:
        self._market_last_result = res
        self._market_live_url = res.trade_url or ""
        if hasattr(self, "market_live_btn"):
            self.market_live_btn.setEnabled(True)
        if hasattr(self, "market_live_open_btn"):
            self.market_live_open_btn.setEnabled(bool(self._market_live_url))

        live_summary: tuple[float, float, float] | None = None
        if res.min_exalted is not None and res.median_exalted is not None and res.max_exalted is not None:
            live_summary = (res.min_exalted, res.median_exalted, res.max_exalted)

        if matched_quote is not None or self._market_selected_quote is None or query_text:
            q_to_show = matched_quote if matched_quote is not None else self._market_selected_quote
            if matched_quote is None and query_text:
                q_to_show = None
            self._show_market_quote_detail(
                q_to_show,
                query_fallback=query_text or self._market_last_query,
                live_summary=live_summary,
                live_count=res.total,
            )

        self._hide_market_live_preview()
        self._clear_market_live_widgets()
        if res.error:
            self._market_live_listings = []
            self._market_live_subject_key = ""
            self.market_live_table.setRowCount(0)
            self.market_live_status_lbl.setText(t("dash.mkt.live_error", err=res.error))
            self.market_live_status_lbl.setStyleSheet("color:#F46060;font-size:10px;background:transparent;")
            if self._market_detail_hover_active:
                self._show_market_detail_preview(force_refresh=True)
            return

        listings = list(res.listings or [])
        self._market_live_listings = listings
        if listings:
            if matched_quote is not None:
                self._market_live_subject_key = matched_quote.name or matched_quote.base_type
            elif query_text:
                self._market_live_subject_key = query_text
            elif listings[0].parsed_item is not None:
                self._market_live_subject_key = listings[0].parsed_item.name or listings[0].parsed_item.base_type
            else:
                self._market_live_subject_key = listings[0].item_name or ""
        else:
            self._market_live_subject_key = ""
        if self._market_detail_hover_active:
            self._show_market_detail_preview(force_refresh=True)
        self.market_live_table.setRowCount(len(listings))

        if not listings:
            active_quote = matched_quote if matched_quote is not None else (None if query_text else self._market_selected_quote)
            if active_quote is not None and active_quote.category == "LineageSupportGems":
                hint_txt = t("trade.no_listings_lineage_gem")
                self.market_live_status_lbl.setText(
                    hint_txt if hint_txt != "trade.no_listings_lineage_gem" else t("dash.mkt.live_empty")
                )
                self.market_live_status_lbl.setStyleSheet("color:#F3CA63;font-size:10px;background:transparent;")
            else:
                self.market_live_status_lbl.setText(t("dash.mkt.live_empty"))
                self.market_live_status_lbl.setStyleSheet("color:#9DA7BE;font-size:10px;background:transparent;")
            return

        if live_summary is not None:
            lo, med, hi = live_summary
            self.market_live_status_lbl.setText(
                t(
                    "dash.mkt.live_summary",
                    total=res.total,
                    min=format_exalted(lo),
                    med=format_exalted(med),
                    max=format_exalted(hi),
                )
            )
        else:
            self.market_live_status_lbl.setText(t("dash.mkt.listings", n=res.total))
        self.market_live_status_lbl.setStyleSheet("color:#6EE7A8;font-size:10px;background:transparent;")

        _short_cur = {
            "divine": "Div",
            "div": "Div",
            "chaos": "C",
            "orb-of-alchemy": "Alch",
            "vaal-orb": "Vaal",
            "regal-orb": "Regal",
            "orb-of-annulment": "Annul",
            "orb-of-chance": "Chance",
        }
        for r, lst in enumerate(listings):
            price_txt = format_exalted(lst.exalted_value)
            cur_low = (lst.original_currency or "").lower()
            if cur_low and cur_low not in ("exalted", "exalt", "exa"):
                amt = f"{lst.original_amount:g}"
                cur_lbl = _short_cur.get(cur_low, lst.original_currency)
                price_txt = f"{amt} {cur_lbl} ({price_txt})"
            p_item = QTableWidgetItem(price_txt)
            p_item.setForeground(QColor("#F3CA63"))
            self.market_live_table.setItem(r, 0, p_item)

            self.market_live_table.setItem(r, 1, QTableWidgetItem(lst.seller or "—"))
            self.market_live_table.setItem(r, 2, QTableWidgetItem(lst.age_text or "—"))
            self.market_live_table.setItem(r, 3, QTableWidgetItem(self._summarize_market_listing(lst)))
            self.market_live_table.setCellWidget(r, 4, self._build_market_live_row_actions(r, lst))

    @staticmethod
    def _summarize_market_listing(lst: TradeListing) -> str:
        parts: list[str] = []
        if lst.item_name:
            parts.append(lst.item_name)
        item = lst.parsed_item
        if item is not None:
            if item.corrupted or lst.corrupted:
                parts.append("[Corrupted]")
            if item.rune_sockets:
                parts.append(f"{item.rune_sockets}S")
            if item.item_level:
                parts.append(f"iLvl {item.item_level}")
            elif lst.item_level:
                parts.append(f"iLvl {lst.item_level}")
        elif lst.corrupted:
            parts.append("[Corrupted]")
        return " · ".join(parts) if parts else "—"

    def _build_market_live_row_actions(self, row: int, lst: TradeListing) -> QWidget:
        wrap = QWidget()
        wrap.setStyleSheet("background:transparent;")
        wrap.setProperty("market_live_row", row)
        wrap.setMouseTracking(True)
        wrap.installEventFilter(self)
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 1, 2, 1)
        lay.setSpacing(4)

        trade_btn = QPushButton(t("overlay.btn.row_trade"))
        trade_btn.setObjectName("RowTradeBtn")
        trade_btn.setFixedHeight(23)
        trade_btn.setToolTip(t("overlay.tip.row_trade"))
        trade_btn.setProperty("market_live_row", row)
        trade_btn.setMouseTracking(True)
        trade_btn.installEventFilter(self)
        trade_btn.clicked.connect(
            lambda _=False, url=lst.seller_url: self.open_trade_url_requested.emit(url) if url else None
        )
        lay.addWidget(trade_btn)

        is_securable = lst.sale_type == "securable" or bool(lst.hideout_token)
        if lst.continue_token:
            ho_txt = t("overlay.btn.row_confirm")
            ho_tip = t("overlay.tip.row_hideout")
            ho_obj = "RowHideoutBtn"
        elif is_securable:
            ho_txt = t("overlay.btn.row_hideout")
            ho_tip = t("overlay.tip.row_hideout")
            ho_obj = "RowHideoutBtn"
        else:
            ho_txt = t("overlay.btn.row_whisper")
            ho_tip = t("overlay.tip.row_whisper")
            ho_obj = "RowWhisperBtn"

        ho_btn = QPushButton(ho_txt)
        ho_btn.setObjectName(ho_obj)
        ho_btn.setFixedHeight(23)
        ho_btn.setToolTip(ho_tip)
        ho_btn.setProperty("market_live_row", row)
        ho_btn.setMouseTracking(True)
        ho_btn.installEventFilter(self)
        ho_btn.clicked.connect(lambda _=False, target=lst: self._on_market_hideout_clicked(target))
        lay.addWidget(ho_btn)

        self._market_live_row_buttons.append((lst, ho_btn))
        return wrap

    def _on_market_hideout_clicked(self, listing: TradeListing) -> None:
        self.market_live_status_lbl.setText(t("trade.action.sending", seller=listing.seller))
        self.market_live_status_lbl.setStyleSheet("color:#F3CA63;font-size:10px;background:transparent;")
        self.market_hideout_requested.emit(listing)

    def set_market_action_feedback(
        self,
        message: str,
        kind: str = "warning",
        listing: TradeListing | None = None,
    ) -> None:
        col = "#6EE7A8" if kind == "success" else ("#F46060" if kind == "error" else "#F3CA63")
        if hasattr(self, "market_live_status_lbl"):
            self.market_live_status_lbl.setText(message)
            self.market_live_status_lbl.setStyleSheet(f"color:{col};font-size:10px;font-weight:600;background:transparent;")
        if listing is not None:
            for item_lst, btn in self._market_live_row_buttons:
                if item_lst is listing or (listing.listing_id and item_lst.listing_id == listing.listing_id):
                    if item_lst.continue_token:
                        btn.setText(t("overlay.btn.row_confirm"))
                    else:
                        is_sec = item_lst.sale_type == "securable" or bool(item_lst.hideout_token)
                        btn.setText(t("overlay.btn.row_hideout") if is_sec else t("overlay.btn.row_whisper"))

    def _show_market_live_preview(self, row: int) -> None:
        if not (0 <= row < len(self._market_live_listings)):
            self._hide_market_live_preview()
            return
        if self._market_preview_row == row and self._upg_preview_popup.isVisible():
            return
        self._market_preview_row = row
        lst = self._market_live_listings[row]
        vp = self.market_live_table.viewport()
        y_pos = self.market_live_table.rowViewportPosition(row)
        row_h = self.market_live_table.rowHeight(row) or 30
        g_tl = vp.mapToGlobal(QPoint(0, y_pos))
        anchor_rect = QRect(g_tl.x(), g_tl.y(), vp.width(), row_h)
        self._upg_preview_popup.show_for_listing(lst, anchor_rect, prefer_left=True)

    def _hide_market_live_preview(self) -> None:
        self._market_preview_row = -1
        if hasattr(self, "_upg_preview_popup"):
            self._upg_preview_popup.hide_preview()

    def _load_sample(self, text: str) -> None:
        self.item_text_edit.setPlainText(text)
        self.check_text_requested.emit(text)

    def _paste_and_check(self) -> None:
        clip = QApplication.clipboard().text()
        if clip.strip():
            self.item_text_edit.setPlainText(clip)
            self.check_text_requested.emit(clip)

    def _check_editor_text(self) -> None:
        txt = self.item_text_edit.toPlainText().strip()
        if txt:
            self.check_text_requested.emit(txt)

    def _on_history_double_click(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._history_entries):
            raw = self._history_entries[row].get("raw_text")
            url = self._history_entries[row].get("trade_url")
            if raw:
                self.check_text_requested.emit(raw)
            elif url:
                self.open_trade_url_requested.emit(url)

    def _on_poesessid_eye_toggled(self, checked: bool) -> None:
        self.poesessid_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _on_poesessid_guide_toggled(self, checked: bool) -> None:
        if hasattr(self, "poesessid_guide_card"):
            self.poesessid_guide_card.setVisible(checked)
        if hasattr(self, "poesessid_help_btn"):
            self.poesessid_help_btn.setText(
                t("dash.set.poesessid_help_hide") if checked else t("dash.set.poesessid_help_show")
            )

    def _on_poesessid_save_clicked(self) -> None:
        self._save_settings()
        val = self.poesessid_edit.text().strip()
        if hasattr(self, "poesessid_status_lbl"):
            msg = t("dash.set.poesessid_saved") if val else t("dash.set.poesessid_cleared")
            self.poesessid_status_lbl.setText(msg)
            self.poesessid_status_lbl.show()

    def _save_settings(self) -> None:
        payload = {
            "language": str(self.lang_combo.currentData() or "tr"),
            "league": self.league_combo.currentData() or "auto",
            "hotkey_price_check": self.hk_check_edit.text().strip() or "Ctrl+D",
            "hotkey_open_trade": self.hk_trade_edit.text().strip() or "Ctrl+Alt+D",
            "hotkey_quick_search": self.hk_quick_edit.text().strip() or "Ctrl+Shift+D",
            "hotkey_toggle_dashboard": self.hk_dashboard_edit.text().strip() or "F9",
            "hotkey_hideout": self.hk_hideout_edit.text().strip() or "F5",
            "hideout_f5_open_world_map": self.hideout_map_chk.isChecked(),
            "overlay_opacity": self.opacity_slider.value() / 100.0,
            "dashboard_overlay_mode": self.dash_overlay_chk.isChecked(),
            "dashboard_opacity": self.dash_opacity_slider.value() / 100.0,
            "show_ingame_dock": self.ingame_dock_chk.isChecked(),
            "session_hud_enabled": self.session_hud_chk.isChecked() if hasattr(self, "session_hud_chk") else True,
            "hud_show_chaos": self.hud_show_chaos_chk.isChecked() if hasattr(self, "hud_show_chaos_chk") else True,
            "hud_show_zone": self.hud_show_zone_chk.isChecked() if hasattr(self, "hud_show_zone_chk") else True,
            "hud_show_deaths": self.hud_show_deaths_chk.isChecked() if hasattr(self, "hud_show_deaths_chk") else True,
            "hud_show_build": self.hud_show_build_chk.isChecked() if hasattr(self, "hud_show_build_chk") else True,
            "watcher_enabled": self.watcher_enabled_chk.isChecked() if hasattr(self, "watcher_enabled_chk") else False,
            "watcher_interval_s": int(self.watcher_interval_spin.value()) if hasattr(self, "watcher_interval_spin") else 60,
            "client_log_path": self.client_log_edit.text().strip() if hasattr(self, "client_log_edit") else "",
            "instant_buyout_only": self.instant_only_chk.isChecked(),
            "min_roll_ratio": self.roll_ratio_spin.value() / 100.0,
            "character_level": int(self.char_level_spin.value()),
            "upgrade_budget": float(self.upg_budget_spin.value()),
            "upgrade_budget_currency": str(self.upg_currency_combo.currentData() or "exalted_eq"),
            "account_name": self.account_name_edit.text().strip(),
            "poesessid": self.poesessid_edit.text().strip(),
            "show_dashboard_on_start": self.show_start_chk.isChecked(),
            "show_news_ticker": self.show_news_ticker_chk.isChecked() if hasattr(self, "show_news_ticker_chk") else True,
            "maintenance_alerts_enabled": self.maint_alerts_chk.isChecked() if hasattr(self, "maint_alerts_chk") else True,
            "auto_check_updates": self.auto_update_chk.isChecked(),
            "show_whats_new": self.show_whats_new_chk.isChecked(),
            "stash_heatmap_enabled": self.shop_heatmap_btn.isChecked() if hasattr(self, "shop_heatmap_btn") else True,
            "alerts_enabled": self.alerts_enabled_chk.isChecked() if hasattr(self, "alerts_enabled_chk") else True,
            "alerts_mid_exalted": float(self.alerts_mid_spin.value()) if hasattr(self, "alerts_mid_spin") else 15.0,
            "alerts_high_divines": float(self.alerts_high_spin.value()) if hasattr(self, "alerts_high_spin") else 1.0,
            "chat_macros_enabled": self.chat_macros_chk.isChecked() if hasattr(self, "chat_macros_chk") else False,
            "quick_replies": [
                line.strip()[:250]
                for line in (self.quick_replies_edit.toPlainText().splitlines() if hasattr(self, "quick_replies_edit") else [])
                if line.strip()
            ][:24],
        }
        self.set_overlay_mode(
            bool(payload["dashboard_overlay_mode"]),
            opacity=float(payload["dashboard_opacity"]),
        )
        if payload["poesessid"] and hasattr(self, "poesessid_help_btn") and self.poesessid_help_btn.isChecked():
            self.poesessid_help_btn.setChecked(False)
        self.settings_saved.emit(payload)
        self.save_status_lbl.setText(t("dash.set.saved_ok"))

    def _configure_resizable_table(self, key: str, table: QTableWidget) -> None:
        header = table.horizontalHeader()
        header.setMinimumSectionSize(36)
        header.setStretchLastSection(False)
        for col in range(table.columnCount()):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        widths = self._DEFAULT_TABLE_WIDTHS.get(key, [])
        for col in range(min(len(widths), table.columnCount())):
            table.setColumnWidth(col, widths[col])
        header.sectionResized.connect(self._on_section_resized)
        self._managed_tables[key] = table

    def _register_splitter(self, key: str, splitter: QSplitter) -> None:
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)
        sizes = self._DEFAULT_SPLITTER_SIZES.get(key)
        if sizes:
            splitter.setSizes(list(sizes))
        splitter.splitterMoved.connect(self._on_splitter_moved)
        self._managed_splitters[key] = splitter

    def _on_section_resized(self, _index: int, _old_size: int, _new_size: int) -> None:
        self._schedule_layout_save()

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        self._schedule_layout_save()

    def _schedule_layout_save(self) -> None:
        if self._restoring_layout:
            return
        self._layout_save_timer.start()

    def _emit_layout_changed(self) -> None:
        payload = self.capture_ui_layout()
        self.config.ui_layout = payload
        self.layout_changed.emit(payload)

    def capture_ui_layout(self) -> dict[str, Any]:
        prev_splitters = dict((self.config.ui_layout or {}).get("splitters") or {})
        splitters_out: dict[str, list[int]] = {}
        for key, sp in self._managed_splitters.items():
            sizes = [int(s) for s in sp.sizes()]
            if len(sizes) == sp.count() and sum(sizes) > 0 and all(s > 0 for s in sizes):
                splitters_out[key] = sizes
            elif isinstance(prev_splitters.get(key), list) and len(prev_splitters[key]) == sp.count():
                splitters_out[key] = [max(40, int(x)) for x in prev_splitters[key]]
        out: dict[str, Any] = {
            "window_size": [max(720, int(self.width())), max(480, int(self.height()))],
            "maximized": bool(self.isMaximized()),
            "splitters": splitters_out,
            "tables": {
                key: [max(36, int(tbl.columnWidth(c))) for c in range(tbl.columnCount())]
                for key, tbl in self._managed_tables.items()
            },
        }
        prev_dock_pos = (self.config.ui_layout or {}).get("dock_pos")
        if isinstance(prev_dock_pos, (list, tuple)) and len(prev_dock_pos) == 2:
            out["dock_pos"] = [int(prev_dock_pos[0]), int(prev_dock_pos[1])]
        prev_overlay = (self.config.ui_layout or {}).get("overlay")
        if isinstance(prev_overlay, dict) and prev_overlay:
            out["overlay"] = dict(prev_overlay)
        return out

    def apply_ui_layout(self, layout: dict[str, Any] | None) -> None:
        data = layout if isinstance(layout, dict) else {}
        prev = self._restoring_layout
        self._restoring_layout = True
        try:
            win_sz = data.get("window_size")
            if isinstance(win_sz, (list, tuple)) and len(win_sz) == 2:
                try:
                    w = max(720, int(win_sz[0]))
                    h = max(480, int(win_sz[1]))
                    self.resize(w, h)
                except (TypeError, ValueError):
                    self.resize(*self._DEFAULT_WINDOW_SIZE)
            else:
                self.resize(*self._DEFAULT_WINDOW_SIZE)

            if data.get("maximized"):
                self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

            splitters_cfg = data.get("splitters") if isinstance(data.get("splitters"), dict) else {}
            for key, sp in self._managed_splitters.items():
                raw_sizes = splitters_cfg.get(key)
                if (
                    isinstance(raw_sizes, (list, tuple))
                    and len(raw_sizes) == sp.count()
                    and all(isinstance(x, (int, float)) and int(x) > 0 for x in raw_sizes)
                ):
                    sp.setSizes([max(40, int(x)) for x in raw_sizes])
                else:
                    default_sizes = self._DEFAULT_SPLITTER_SIZES.get(key)
                    if default_sizes:
                        sp.setSizes(list(default_sizes))

            tables_cfg = data.get("tables") if isinstance(data.get("tables"), dict) else {}
            for key, tbl in self._managed_tables.items():
                header = tbl.horizontalHeader()
                for col in range(tbl.columnCount()):
                    header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
                raw_widths = tables_cfg.get(key)
                widths = (
                    raw_widths
                    if isinstance(raw_widths, (list, tuple)) and len(raw_widths) == tbl.columnCount()
                    else self._DEFAULT_TABLE_WIDTHS.get(key, [])
                )
                for col in range(min(len(widths), tbl.columnCount())):
                    try:
                        tbl.setColumnWidth(col, max(36, int(widths[col])))
                    except (TypeError, ValueError):
                        pass
        finally:
            self._restoring_layout = prev

    def flush_ui_layout(self) -> None:
        if self._layout_save_timer.isActive():
            self._layout_save_timer.stop()
            self._emit_layout_changed()

    def reset_ui_layout(self) -> None:
        self._layout_save_timer.stop()
        prev_cfg = self.config.ui_layout if isinstance(self.config.ui_layout, dict) else {}
        preserved: dict[str, Any] = {}
        prev_dock = prev_cfg.get("dock_pos")
        if isinstance(prev_dock, (list, tuple)) and len(prev_dock) == 2:
            preserved["dock_pos"] = [int(prev_dock[0]), int(prev_dock[1])]
        prev_overlay = prev_cfg.get("overlay")
        if isinstance(prev_overlay, dict) and prev_overlay:
            preserved["overlay"] = dict(prev_overlay)
        prev = self._restoring_layout
        self._restoring_layout = True
        try:
            if self.isMaximized():
                self.showNormal()
            self.config.ui_layout = dict(preserved)
            self.apply_ui_layout({})
        finally:
            self._restoring_layout = prev
        self.layout_changed.emit(preserved)
        self.reset_layout_btn.setText(t("dash.btn.reset_done"))
        QTimer.singleShot(1800, lambda: self.reset_layout_btn.setText(t("dash.btn.reset_layout")))
        self.save_status_lbl.setText(t("dash.save_reset_ok"))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if not self._restoring_layout and self.isVisible():
            self._schedule_layout_save()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.shop_highlight_context_changed.emit(self.tabs.currentWidget() is self._shop_tab)

    def set_news_snapshot(self, snapshot: NewsFeedSnapshot | None) -> None:
        if hasattr(self, "news_ticker"):
            self.news_ticker.set_news_snapshot(snapshot)

    def set_server_notice(self, notice: ServerNotice | None) -> None:
        if hasattr(self, "news_ticker"):
            self.news_ticker.set_server_notice(notice)

    @staticmethod
    def _set_widget_alert_props(widget: QWidget, state: str, pulse: str) -> None:
        changed = False
        if widget.property("alertState") != state:
            widget.setProperty("alertState", state)
            changed = True
        if widget.property("alertPulse") != pulse:
            widget.setProperty("alertPulse", pulse)
            changed = True
        if changed:
            st = widget.style()
            if st is not None:
                st.unpolish(widget)
                st.polish(widget)
            widget.update()

    def _refresh_live_alert_controls(self) -> None:
        active = self._live_active_count
        unread = self._live_unread_count
        pulse = "on" if (unread > 0 and self._live_alert_pulse_on) else "off"
        if hasattr(self, "live_alert_btn"):
            if unread > 0:
                self.live_alert_btn.setText(t("dock.live.unread", count=unread))
                self.live_alert_btn.setToolTip(t("dock.live.tip_unread", count=unread))
                self._set_widget_alert_props(self.live_alert_btn, "unread", pulse)
                self.live_alert_btn.show()
            elif active > 0:
                self.live_alert_btn.setText(t("dock.live.active", count=active))
                self.live_alert_btn.setToolTip(t("dock.live.tip_active", count=active))
                self._set_widget_alert_props(self.live_alert_btn, "active", "off")
                self.live_alert_btn.show()
            else:
                self._set_widget_alert_props(self.live_alert_btn, "none", "off")
                self.live_alert_btn.hide()

        if hasattr(self, "open_live_market_btn"):
            if unread > 0:
                self.open_live_market_btn.setText(
                    f"{t('live.flt.open_studio')} ({unread}!)"
                )
                self.open_live_market_btn.setToolTip(t("dock.live.tip_unread", count=unread))
                self._set_widget_alert_props(self.open_live_market_btn, "unread", pulse)
            else:
                self.open_live_market_btn.setText(t("live.flt.open_studio"))
                self.open_live_market_btn.setToolTip(t("live.flt.open_studio_tip"))
                self._set_widget_alert_props(self.open_live_market_btn, "none", "off")

    def _on_live_alert_pulse_tick(self) -> None:
        if self._live_unread_count <= 0:
            self.stop_live_alert_flash()
            return
        self._live_alert_pulse_on = not self._live_alert_pulse_on
        self._refresh_live_alert_controls()

    def stop_live_alert_flash(self) -> None:
        if self._live_alert_timer.isActive():
            self._live_alert_timer.stop()
        self._live_alert_pulse_on = False
        self._refresh_live_alert_controls()

    def set_live_alert_status(
        self,
        active_count: int,
        unread_count: int,
        latest_listing: object | None = None,
    ) -> None:
        self._live_active_count = max(0, int(active_count or 0))
        self._live_unread_count = max(0, int(unread_count or 0))
        self._live_latest_listing = latest_listing
        if self._live_unread_count > 0:
            if not self._live_alert_timer.isActive():
                self._live_alert_pulse_on = True
                self._live_alert_timer.start()
        else:
            if self._live_alert_timer.isActive():
                self._live_alert_timer.stop()
            self._live_alert_pulse_on = False
        self._refresh_live_alert_controls()

    def hideEvent(self, event) -> None:
        self._hide_upgrade_preview()
        self._hide_market_detail_preview()
        if hasattr(self, "news_ticker"):
            self.news_ticker.stop()
        self.shop_highlight_context_changed.emit(False)
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._hide_upgrade_preview()
        self._hide_market_detail_preview()
        if hasattr(self, "news_ticker"):
            self.news_ticker.stop()
        self.stop_live_alert_flash()
        self.shop_highlight_context_changed.emit(False)
        self.flush_ui_layout()
        super().closeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._overlay_mode:
            event.accept()
            self.hide_to_game()
            return
        super().keyPressEvent(event)

