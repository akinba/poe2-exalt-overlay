"""Oyun içi sürüklenebilir, yarı saydam Exalted fiyat overlay penceresi."""

from __future__ import annotations

import html
from typing import Any, Callable

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QKeyEvent, QPainter, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDoubleSpinBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import category_label, t
from ..item_grader import (
    ItemGradeResult,
    grade_badge_text,
    grade_color,
    grade_item,
    verdict_badge_text,
    verdict_color,
)
from ..models import (
    CurrencyRates,
    EconomyQuote,
    ParsedItem,
    PriceCheckContext,
    TradeFilterRow,
    TradeListing,
    TradeSearchResult,
)
from ..shop_tracker import evaluate_pricing_verdict
from ..trade_client import convert_to_exalted
from .item_preview_popup import ItemPreviewPopup
from .sparkline import SparklineWidget
from .theme import (
    format_b_o,
    format_divine,
    format_exalted,
    format_exalted_full,
    rarity_color,
)


def compute_comparison_bounds(
    val: float,
    use_lt: bool,
    use_eq: bool,
    use_gt: bool,
    is_float: bool = False,
) -> tuple[float | None, float | None, str]:
    """(<, =, >) düğme durumuna göre (min_val, max_val, prefix) üçlüsünü hesaplar.

    PoE Trade2 API min/max sınırları dahil (inclusive) olduğundan:
    - '<' tek başına:  max = val - step  (tam sayı için 10 -> 9)
    - '<' + '=':       max = val         (10 ve altı)
    - '=' tek başına:  min = max = val   (tam 10)
    - '>' + '=':       min = val         (10 ve üstü)
    - '>' tek başına:  min = val + step  (tam sayı için 10 -> 11)
    - hiçbiri:         min = max = None  (her değer)
    """
    step = 0.1 if is_float else 1.0
    digits = 1 if is_float else 0
    v = round(float(val), digits)
    if digits == 0:
        v = float(int(round(v)))

    if use_lt and use_eq:
        return None, v, "≤"
    if use_lt:
        hi = round(v - step, digits)
        return None, float(int(round(hi))) if digits == 0 else hi, "<"
    if use_gt and use_eq:
        return v, None, "≥"
    if use_gt:
        lo = round(v + step, digits)
        return float(int(round(lo))) if digits == 0 else lo, None, ">"
    if use_eq:
        return v, v, "="
    return None, None, ""


class _ComparisonToggle(QFrame):
    """'<' | '=' | '>' düğme grubu: '=' bağımsız aç/kapa, '<' ve '>' birbirini dışlar (tekrar basınca ikisi de pasif)."""

    changed = Signal()

    _BTN_ACTIVE = (
        "QPushButton { background:#3B2E14; border:1px solid #D4AF37; border-radius:2px; "
        "color:#F8D476; font-size:11px; font-weight:700; padding:0px; }"
        "QPushButton:hover { background:#4D3C19; border-color:#F3CA63; }"
    )
    _BTN_INACTIVE = (
        "QPushButton { background:#141822; border:1px solid #283044; border-radius:2px; "
        "color:#8C97B0; font-size:11px; font-weight:600; padding:0px; }"
        "QPushButton:hover { background:#202738; border-color:#445170; color:#D4DCEB; }"
    )

    def __init__(
        self,
        op_dir: str = "gt",
        use_eq: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._op_dir = op_dir if op_dir in ("lt", "gt") else ""
        self._use_eq = bool(use_eq)

        self.setObjectName("cmpToggleGroup")
        self.setStyleSheet(
            "QFrame#cmpToggleGroup { background:#0F131C; border:1px solid #262E40; border-radius:4px; }"
        )
        self.setFixedHeight(22)

        row_lay = QHBoxLayout(self)
        row_lay.setContentsMargins(2, 1, 2, 1)
        row_lay.setSpacing(2)

        self.btn_lt = QPushButton("<")
        self.btn_lt.setFixedSize(20, 18)
        self.btn_lt.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_lt.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_lt.setToolTip(t("overlay.cmp.tip_lt"))
        self.btn_lt.clicked.connect(self._toggle_lt)

        self.btn_eq = QPushButton("=")
        self.btn_eq.setFixedSize(20, 18)
        self.btn_eq.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_eq.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eq.setToolTip(t("overlay.cmp.tip_eq"))
        self.btn_eq.clicked.connect(self._toggle_eq)

        self.btn_gt = QPushButton(">")
        self.btn_gt.setFixedSize(20, 18)
        self.btn_gt.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_gt.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_gt.setToolTip(t("overlay.cmp.tip_gt"))
        self.btn_gt.clicked.connect(self._toggle_gt)

        row_lay.addWidget(self.btn_lt)
        row_lay.addWidget(self.btn_eq)
        row_lay.addWidget(self.btn_gt)
        self._refresh_styles()

    @property
    def use_lt(self) -> bool:
        return self._op_dir == "lt"

    @property
    def use_gt(self) -> bool:
        return self._op_dir == "gt"

    @property
    def use_eq(self) -> bool:
        return self._use_eq

    def _toggle_lt(self) -> None:
        self._op_dir = "" if self._op_dir == "lt" else "lt"
        self._refresh_styles()
        self.changed.emit()

    def _toggle_gt(self) -> None:
        self._op_dir = "" if self._op_dir == "gt" else "gt"
        self._refresh_styles()
        self.changed.emit()

    def _toggle_eq(self) -> None:
        self._use_eq = not self._use_eq
        self._refresh_styles()
        self.changed.emit()

    def _refresh_styles(self) -> None:
        self.btn_lt.setStyleSheet(self._BTN_ACTIVE if self._op_dir == "lt" else self._BTN_INACTIVE)
        self.btn_eq.setStyleSheet(self._BTN_ACTIVE if self._use_eq else self._BTN_INACTIVE)
        self.btn_gt.setStyleSheet(self._BTN_ACTIVE if self._op_dir == "gt" else self._BTN_INACTIVE)


class _FilterRowWidget(QWidget):
    """Tek bir mod/istatistik filtre satırı."""

    changed = Signal()

    def __init__(self, row: TradeFilterRow, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.row = row
        self.setMinimumHeight(26)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)

        self.checkbox = QCheckBox()
        self.checkbox.setChecked(row.enabled)
        self.checkbox.setEnabled(bool(row.stat_id or row.filter_kind))
        self.checkbox.toggled.connect(self._on_changed)
        layout.addWidget(self.checkbox)

        tag_text = row.tier_tag or row.origin_tag
        self.tag_lbl = QLabel(tag_text)
        self.tag_lbl.setFixedWidth(46)
        self.tag_lbl.setFixedHeight(20)
        self.tag_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if row.origin_tag == "RUNE":
            self.tag_lbl.setStyleSheet(
                "background:#242E3D;border:1px solid #486B99;border-radius:3px;color:#7CC4FF;font-size:10px;font-weight:700;"
            )
        elif row.origin_tag == "TIER":
            self.tag_lbl.setStyleSheet(
                "background:#2E2118;border:1px solid #9B6B2E;border-radius:3px;color:#F8C165;font-size:10px;font-weight:700;"
            )
        elif row.origin_tag == "MAP":
            self.tag_lbl.setStyleSheet(
                "background:#192B29;border:1px solid #356E66;border-radius:3px;color:#7CE0D2;font-size:10px;font-weight:700;"
            )
        elif row.origin_tag == "ENC":
            self.tag_lbl.setStyleSheet(
                "background:#261A33;border:1px solid #8E56B8;border-radius:3px;color:#E2B8FF;font-size:10px;font-weight:700;"
            )
        elif row.origin_tag == "SKILL" or row.label.startswith("Grants Skill:"):
            self.tag_lbl.setStyleSheet(
                "background:#261D36;border:1px solid #6E4A9E;border-radius:3px;color:#D0B2FF;font-size:10px;font-weight:700;"
            )
        elif row.origin_tag == "PSD":
            self.tag_lbl.setStyleSheet(
                "background:#2E2514;border:1px solid #8A6B29;border-radius:3px;color:#F3CA63;font-size:10px;font-weight:700;"
            )
        elif row.is_key_mod:
            self.tag_lbl.setStyleSheet(
                "background:#2B2314;border:1px solid #7A6024;border-radius:3px;color:#F3CA63;font-size:10px;font-weight:700;"
            )
        else:
            self.tag_lbl.setStyleSheet(
                "background:#1D2230;border:1px solid #2F384E;border-radius:3px;color:#9DA7BE;font-size:10px;font-weight:600;"
            )
        layout.addWidget(self.tag_lbl)

        is_t1_row = "T1" in (row.tier_tag or "").upper()
        is_star_row = (is_t1_row or row.is_key_mod) and not row.is_low_value
        disp_label = f"★ {row.label}" if is_star_row else row.label
        self.text_lbl = QLabel(disp_label)
        self.text_lbl.setToolTip(row.label)
        self.text_lbl.setWordWrap(False)
        muted_notes = {
            t("stat.note.in_dps"),
            t("stat.note.in_defence"),
            "DPS içinde",
            "Savunma içinde",
        }
        if row.is_low_value:
            self.text_lbl.setStyleSheet("color:#747D94;background:transparent;")
        elif is_t1_row and row.note in muted_notes:
            self.text_lbl.setStyleSheet("color:#D8BC72;font-weight:600;background:transparent;")
        elif row.note in muted_notes:
            self.text_lbl.setStyleSheet("color:#747D94;background:transparent;")
        elif is_t1_row:
            self.text_lbl.setStyleSheet("color:#F8D476;font-weight:600;background:transparent;")
        elif row.is_key_mod:
            self.text_lbl.setStyleSheet("color:#F5E8C4;font-weight:500;background:transparent;")
        else:
            self.text_lbl.setStyleSheet("color:#D4DAE8;background:transparent;")
        layout.addWidget(self.text_lbl, 1)

        if row.is_low_value:
            op = QGraphicsOpacityEffect(self)
            op.setOpacity(0.55)
            self.setGraphicsEffect(op)

        if row.note:
            note_lbl = QLabel(row.note)
            note_lbl.setStyleSheet("color:#7F89A3;font-size:10px;background:transparent;")
            layout.addWidget(note_lbl)

        self.cmp_toggle: _ComparisonToggle | None = None
        self.min_spin: QDoubleSpinBox | None = None
        self._is_float = False
        if (
            row.value is not None
            and row.option_id is None
            and not (row.stat_id and row.stat_id.endswith(".stat_2954116742"))
            and row.filter_kind != "corrupted"
        ):
            # Mevcut min/max sınırlarından başlangıç düğme durumunu türet
            if row.min_val is not None and row.max_val is not None and row.min_val == row.max_val:
                init_dir, init_eq, init_val = "", True, row.min_val
            elif row.min_val is None and row.max_val is not None:
                init_dir, init_eq, init_val = "lt", True, row.max_val
            elif row.min_val is None and row.max_val is None:
                init_dir, init_eq, init_val = "", False, row.value
            else:
                init_dir, init_eq, init_val = "gt", True, row.min_val if row.min_val is not None else row.value

            toggle = _ComparisonToggle(op_dir=init_dir, use_eq=init_eq)
            toggle.changed.connect(self._on_changed)
            layout.addWidget(toggle)
            self.cmp_toggle = toggle

            self._is_float = (
                row.filter_kind in ("crit", "aps", "dps", "pdps", "edps")
                or (abs(row.value) < 100 and row.value != int(row.value))
            )
            spin = QDoubleSpinBox()
            if row.filter_kind == "map_tier":
                spin.setRange(1.0, 20.0)
                spin.setPrefix("T")
            else:
                spin.setRange(-99999.0, 99999.0)
                spin.setPrefix("≥")
            spin.setDecimals(1 if self._is_float else 0)
            spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
            spin.setFixedWidth(62)
            spin.setFixedHeight(22)
            spin.setValue(init_val)
            spin.valueChanged.connect(self._on_changed)
            layout.addWidget(spin)
            self.min_spin = spin
            self._sync_spin_bounds(emit=False)

    def _sync_spin_bounds(self, emit: bool = True) -> None:
        if self.min_spin is None or self.cmp_toggle is None:
            return
        val = float(self.min_spin.value())
        lo, hi, prefix = compute_comparison_bounds(
            val,
            use_lt=self.cmp_toggle.use_lt,
            use_eq=self.cmp_toggle.use_eq,
            use_gt=self.cmp_toggle.use_gt,
            is_float=self._is_float,
        )
        self.row.min_val = lo
        self.row.max_val = hi
        unbounded = lo is None and hi is None
        if self.row.filter_kind == "map_tier":
            self.min_spin.setPrefix(f"{prefix}T" if prefix else "T")
        else:
            self.min_spin.setPrefix(prefix)
        if unbounded:
            self.min_spin.setToolTip(t("overlay.cmp.tip_any"))
            self.min_spin.setStyleSheet("color:#8C97B0;")
        else:
            self.min_spin.setToolTip("")
            self.min_spin.setStyleSheet("")
        if emit:
            self.changed.emit()

    def _on_changed(self) -> None:
        self.row.enabled = self.checkbox.isChecked()
        if self.min_spin is not None and self.cmp_toggle is not None:
            self._sync_spin_bounds(emit=False)
        self.changed.emit()


class _CornerResizeGrip(QWidget):
    """Overlay kartının sağ alt köşesinde tutamak ve imleç geri bildirimi sağlar."""

    def __init__(self, owner: "OverlayWindow", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._owner = owner
        self._hovered = False
        self.setFixedSize(16, 16)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = QColor("#F3CA63") if self._hovered else QColor("#7A6228")
        pen = QPen(color, 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        w = self.width()
        h = self.height()
        for offset in (4, 8, 12):
            painter.drawLine(w - offset, h - 2, w - 2, h - offset)
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._owner._begin_edge_resize(
                OverlayWindow._EDGE_RIGHT | OverlayWindow._EDGE_BOTTOM,
                event.globalPosition().toPoint(),
            )
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._owner._resize_edges and (event.buttons() & Qt.MouseButton.LeftButton):
            self._owner._update_edge_resize(event.globalPosition().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._owner._resize_edges:
            self._owner._end_edge_resize()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class OverlayWindow(QWidget):
    """Path of Exile 2 üzerinde açılan frameless fiyat sorgulama overlay penceresi."""

    trade_search_requested = Signal(object, list, bool, bool, bool)
    open_trade_url_requested = Signal(str)
    live_search_requested = Signal(str)
    quick_search_query_changed = Signal(str)
    quick_item_selected = Signal(object)
    find_upgrade_requested = Signal(object)
    craft_advice_requested = Signal(object)
    hideout_travel_requested = Signal(object)
    closed_requested = Signal()
    layout_changed = Signal(dict)
    cheatsheet_requested = Signal()

    _EDGE_LEFT = 1
    _EDGE_RIGHT = 2
    _EDGE_TOP = 4
    _EDGE_BOTTOM = 8
    _RESIZE_MARGIN = 10

    _MIN_WIDTH = 480
    _MAX_WIDTH = 1280
    _MIN_HEIGHT = 220
    _MAX_HEIGHT = 1100
    _DEFAULT_WIDTH = 680
    _DEFAULT_FILTER_HEIGHT = 235
    _DEFAULT_LISTINGS_HEIGHT = 195
    _DEFAULT_UNID_HEIGHT = 185
    _DEFAULT_QUICK_HEIGHT = 360

    _DEFAULT_TABLE_WIDTHS: dict[str, list[int]] = {
        "listings": [78, 76, 86, 52, 170, 154],
        "quick": [270, 160, 105, 75],
        "unid": [360, 135, 115],
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("PoE2 Exalt Overlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setMinimumSize(self._MIN_WIDTH, self._MIN_HEIGHT)
        self.setMaximumSize(self._MAX_WIDTH, self._MAX_HEIGHT)

        self._ctx: PriceCheckContext | None = None
        self._last_trade_result: TradeSearchResult | None = None
        self._last_instant_default: bool = True
        self._last_shop_hint: tuple[float | None, int] | None = None
        self._filter_widgets: list[_FilterRowWidget] = []
        self._current_listings: list[TradeListing] = []
        self._row_hideout_buttons: list[tuple[TradeListing, QPushButton]] = []
        self._preview_row: int = -1
        self._preview_popup = ItemPreviewPopup()
        self._quick_results: list[EconomyQuote] = []
        self._last_bo_text: str = "~b/o 1 exalted"
        self._drag_offset: QPoint | None = None
        self.url_builder = None

        self._pref_width = self._DEFAULT_WIDTH
        self._pref_filter_h = self._DEFAULT_FILTER_HEIGHT
        self._pref_listings_h = self._DEFAULT_LISTINGS_HEIGHT
        self._pref_unid_h = self._DEFAULT_UNID_HEIGHT
        self._pref_quick_h = self._DEFAULT_QUICK_HEIGHT
        self._pref_pos: tuple[int, int] | None = None
        self._managed_tables: dict[str, QTableWidget] = {}
        self._restoring_layout = False
        self._syncing_geometry = False
        self._resize_edges = 0
        self._is_user_resizing = False
        self._resize_start_global = QPoint()
        self._resize_start_geom = QRect()

        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.setInterval(250)
        self._layout_save_timer.timeout.connect(self._emit_layout_changed)

        # Faz 1: Grading / D4 Compare / Jackpot Alerts
        self._equipped_provider: Callable[[ParsedItem], tuple[str, ParsedItem] | None] | None = None
        self._equipped_override: tuple[str, ParsedItem] | None = None
        self._build_profile: Any = None
        self._alerts_enabled: bool = True
        self._alerts_mid_ex: float = 15.0
        self._alerts_high_div: float = 1.0
        self._mute_retranslate_chime: bool = False
        self._last_grade: ItemGradeResult | None = None
        self._jackpot_tier: int = 0
        self._jackpot_pulse_step: int = 0
        self._jackpot_pulse_timer = QTimer(self)
        self._jackpot_pulse_timer.setInterval(260)
        self._jackpot_pulse_timer.timeout.connect(self._tick_jackpot_pulse)

        self._build_ui()
        self.retranslate_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self.root = QFrame()
        self.root.setObjectName("OverlayRoot")
        self.root.setMouseTracking(True)
        self.root.installEventFilter(self)
        outer.addWidget(self.root)

        root_lay = QVBoxLayout(self.root)
        root_lay.setContentsMargins(14, 10, 14, 12)
        root_lay.setSpacing(8)

        # 1. Üst başlık çubuğu (sürüklenebilir)
        self.header_bar = QWidget()
        self.header_bar.setStyleSheet("background:transparent;")
        self.header_bar.setCursor(Qt.CursorShape.SizeAllCursor)
        self.header_bar.setToolTip(t("overlay.tip.drag_header"))
        self.header_bar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        hdr_lay = QHBoxLayout(self.header_bar)
        hdr_lay.setContentsMargins(0, 0, 0, 2)
        hdr_lay.setSpacing(8)

        self.rarity_stripe = QFrame()
        self.rarity_stripe.setFixedWidth(4)
        self.rarity_stripe.setFixedHeight(44)
        self.rarity_stripe.setStyleSheet("background:#E6B84C;border-radius:2px;")
        hdr_lay.addWidget(self.rarity_stripe)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self.title_lbl = QLabel("PoE2 Exalt Overlay")
        self.title_lbl.setStyleSheet("font-size:15px;font-weight:700;color:#F3CA63;background:transparent;")
        top_row.addWidget(self.title_lbl, 1)

        self.tab_price_btn = QPushButton("Fiyat")
        self.tab_price_btn.setObjectName("ChipButton")
        self.tab_price_btn.setCheckable(True)
        self.tab_price_btn.setChecked(True)
        self.tab_price_btn.setMinimumHeight(24)
        self.tab_price_btn.clicked.connect(lambda: self._switch_page(0))
        top_row.addWidget(self.tab_price_btn)

        self.tab_quick_btn = QPushButton("Hızlı Ara")
        self.tab_quick_btn.setObjectName("ChipButton")
        self.tab_quick_btn.setCheckable(True)
        self.tab_quick_btn.setMinimumHeight(24)
        self.tab_quick_btn.clicked.connect(lambda: self._switch_page(1))
        top_row.addWidget(self.tab_quick_btn)

        self.btn_cheat = QPushButton(t("dock.btn.cheat"))
        self.btn_cheat.setObjectName("IconActionBtn")
        self.btn_cheat.setFixedSize(24, 24)
        self.btn_cheat.setToolTip(t("cs.open_tip"))
        self.btn_cheat.clicked.connect(self.cheatsheet_requested.emit)
        top_row.addWidget(self.btn_cheat)

        self.reset_layout_btn = QPushButton("↺")
        self.reset_layout_btn.setObjectName("IconActionBtn")
        self.reset_layout_btn.setFixedSize(24, 24)
        self.reset_layout_btn.setToolTip(t("overlay.tip.reset_layout"))
        self.reset_layout_btn.clicked.connect(lambda: self.reset_ui_layout(emit_signal=True))
        top_row.addWidget(self.reset_layout_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("IconCloseBtn")
        self.close_btn.setToolTip("Kapat (Esc)")
        self.close_btn.clicked.connect(self._handle_close)
        top_row.addWidget(self.close_btn)
        title_col.addLayout(top_row)

        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(8)
        self.subtitle_lbl = QLabel("Eşya üzerinde Ctrl+D ile fiyat sorgulayın")
        self.subtitle_lbl.setObjectName("MutedLabel")
        self.subtitle_lbl.setStyleSheet("font-size:11px;color:#8E97AD;background:transparent;")
        sub_row.addWidget(self.subtitle_lbl)
        sub_row.addStretch(1)

        self.league_pill = QLabel("Lig")
        self.league_pill.setObjectName("GoldPill")
        self.league_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        sub_row.addWidget(self.league_pill)
        title_col.addLayout(sub_row)
        hdr_lay.addLayout(title_col, 1)

        root_lay.addWidget(self.header_bar)

        # 2. Görünümler: price_page ve quick_page
        self.root_lay = root_lay

        # --- SAYFA 0: Fiyat ---
        price_page = QWidget()
        price_page.setStyleSheet("background:transparent;")
        price_lay = QVBoxLayout(price_page)
        price_lay.setContentsMargins(0, 0, 0, 0)
        price_lay.setSpacing(8)

        # Hero Kartı
        self.hero_card = QFrame()
        self.hero_card.setObjectName("GoldCard")
        self.hero_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        hero_lay = QVBoxLayout(self.hero_card)
        hero_lay.setContentsMargins(12, 10, 12, 10)
        hero_lay.setSpacing(8)

        hero_top = QHBoxLayout()
        hero_top.setSpacing(10)

        hero_left = QVBoxLayout()
        hero_left.setSpacing(6)

        hero_cap_row = QHBoxLayout()
        hero_cap_row.setContentsMargins(0, 0, 0, 0)
        hero_cap_row.setSpacing(6)
        self.hero_caption_lbl = QLabel("Piyasa Değeri (Exalted Orb)")
        self.hero_caption_lbl.setStyleSheet("color:#9DA7BE;font-size:11px;background:transparent;")
        self.hero_caption_lbl.setMinimumHeight(18)
        hero_cap_row.addWidget(self.hero_caption_lbl, 1)

        self.grade_badge_lbl = QLabel("")
        self.grade_badge_lbl.setObjectName("GradePill")
        self.grade_badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.grade_badge_lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.grade_badge_lbl.setMinimumHeight(20)
        self.grade_badge_lbl.hide()
        hero_cap_row.addWidget(self.grade_badge_lbl)

        self.verdict_badge_lbl = QLabel("")
        self.verdict_badge_lbl.setObjectName("VerdictPill")
        self.verdict_badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.verdict_badge_lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.verdict_badge_lbl.setMinimumHeight(20)
        self.verdict_badge_lbl.hide()
        hero_cap_row.addWidget(self.verdict_badge_lbl)
        hero_left.addLayout(hero_cap_row)

        self.spotlight_lbl = QLabel("")
        self.spotlight_lbl.setWordWrap(True)
        self.spotlight_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.spotlight_lbl.setStyleSheet(
            "background:#231D10;border:1px solid #6E5623;border-radius:4px;"
            "padding:2px 7px;color:#F8D476;font-size:10px;font-weight:600;"
        )
        self.spotlight_lbl.hide()
        hero_left.addWidget(self.spotlight_lbl)

        self.hero_value_lbl = QLabel("—")
        self.hero_value_lbl.setObjectName("GoldHeroValue")
        self.hero_value_lbl.setMinimumHeight(38)
        hero_left.addWidget(self.hero_value_lbl)

        pills_row = QHBoxLayout()
        pills_row.setSpacing(6)
        self.stack_pill = QLabel("")
        self.stack_pill.setObjectName("GoldPill")
        self.stack_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.stack_pill.setMinimumHeight(26)
        self.stack_pill.hide()
        pills_row.addWidget(self.stack_pill)

        self.cross_pill = QLabel("")
        self.cross_pill.setObjectName("BadgePill")
        self.cross_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.cross_pill.setMinimumHeight(26)
        pills_row.addWidget(self.cross_pill)
        pills_row.addStretch(1)
        hero_left.addLayout(pills_row)
        hero_top.addLayout(hero_left, 1)

        spark_col = QVBoxLayout()
        spark_col.setSpacing(2)
        self.sparkline = SparklineWidget()
        spark_col.addWidget(self.sparkline)
        self.trend_lbl = QLabel("")
        self.trend_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.trend_lbl.setStyleSheet("font-size:11px;font-weight:600;background:transparent;")
        spark_col.addWidget(self.trend_lbl)
        self.spark_container = QWidget()
        self.spark_container.setStyleSheet("background:transparent;")
        self.spark_container.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.spark_container.setLayout(spark_col)
        hero_top.addWidget(self.spark_container)

        hero_lay.addLayout(hero_top)

        self.divine_roi_lbl = QLabel("")
        self.divine_roi_lbl.setWordWrap(True)
        self.divine_roi_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.divine_roi_lbl.setStyleSheet(
            "background:#161C29;border:1px solid #35476B;border-radius:4px;"
            "padding:3px 7px;color:#B8D4FF;font-size:10px;font-weight:600;"
        )
        self.divine_roi_lbl.hide()
        hero_lay.addWidget(self.divine_roi_lbl)

        # Silah DPS / Zırh / Waystone Özet şeridi
        self.gear_summary_lbl = QLabel("")
        self.gear_summary_lbl.setWordWrap(True)
        self.gear_summary_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.gear_summary_lbl.setStyleSheet(
            "background:#121620;border:1px solid #262E40;border-radius:5px;padding:6px 8px;color:#CFD6E6;font-size:11px;"
        )
        self.gear_summary_lbl.hide()
        hero_lay.addWidget(self.gear_summary_lbl)

        # Waystone Tehlike / Nexus Rozetleri
        self.waystone_badges_lbl = QLabel("")
        self.waystone_badges_lbl.setWordWrap(True)
        self.waystone_badges_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.waystone_badges_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.waystone_badges_lbl.setStyleSheet(
            "background:#111520;border:1px solid #252E42;border-radius:5px;padding:4px 7px;font-size:10px;"
        )
        self.waystone_badges_lbl.hide()
        hero_lay.addWidget(self.waystone_badges_lbl)

        # D4-tarzı ▲ / ▼ / ● Giyili Ekipman Kıyas Şeridi
        self.delta_strip_lbl = QLabel("")
        self.delta_strip_lbl.setWordWrap(True)
        self.delta_strip_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.delta_strip_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.delta_strip_lbl.setStyleSheet(
            "background:#121723;border:1px solid #2A354D;border-radius:5px;padding:4px 8px;font-size:11px;"
        )
        self.delta_strip_lbl.hide()
        hero_lay.addWidget(self.delta_strip_lbl)

        # Faz 2: 1-Satır Build Cap / Req Kontrol Çipi
        self.build_verdict_lbl = QLabel("")
        self.build_verdict_lbl.setWordWrap(True)
        self.build_verdict_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.build_verdict_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.build_verdict_lbl.setStyleSheet(
            "background:#111722;border:1px solid #2A354D;border-radius:5px;padding:3px 8px;font-size:10px;font-weight:700;"
        )
        self.build_verdict_lbl.hide()
        hero_lay.addWidget(self.build_verdict_lbl)

        # Aksiyon Butonları (b/o kopyala + trade aç + upgrade + craft)
        hero_btns = QHBoxLayout()
        hero_btns.setSpacing(4)
        hero_btn_qss = "QPushButton { padding: 3px 7px; font-size: 11px; }"
        self.copy_bo_btn = QPushButton("~b/o Kopyala")
        self.copy_bo_btn.setFixedHeight(28)
        self.copy_bo_btn.setStyleSheet(hero_btn_qss)
        self.copy_bo_btn.clicked.connect(self._copy_bo_note)
        hero_btns.addWidget(self.copy_bo_btn)

        self.open_trade_hero_btn = QPushButton("Trade ↗")
        self.open_trade_hero_btn.setFixedHeight(28)
        self.open_trade_hero_btn.setStyleSheet(hero_btn_qss)
        self.open_trade_hero_btn.setToolTip("Trade2'de ilanları tarayıcıda aç")
        self.open_trade_hero_btn.clicked.connect(self._emit_open_trade_url)
        hero_btns.addWidget(self.open_trade_hero_btn)

        self.find_upgrade_btn = QPushButton("Daha İyisini Bul")
        self.find_upgrade_btn.setFixedHeight(28)
        self.find_upgrade_btn.setStyleSheet(hero_btn_qss)
        self.find_upgrade_btn.setToolTip("Bu eşyadan bütçenize göre daha iyisini Trade2'de ara")
        self.find_upgrade_btn.clicked.connect(self._emit_find_upgrade)
        self.find_upgrade_btn.hide()
        hero_btns.addWidget(self.find_upgrade_btn)

        self.craft_advice_btn = QPushButton("Craft Önerisi")
        self.craft_advice_btn.setFixedHeight(28)
        self.craft_advice_btn.setStyleSheet(hero_btn_qss)
        self.craft_advice_btn.setToolTip("Bu eşyaya hangi currency / omen / rune uygulanacağını analiz et")
        self.craft_advice_btn.clicked.connect(self._emit_craft_advice)
        self.craft_advice_btn.hide()
        hero_btns.addWidget(self.craft_advice_btn)
        hero_btns.addStretch(1)
        hero_lay.addLayout(hero_btns)

        price_lay.addWidget(self.hero_card)

        # Dükkan Kendi Fiyat Kıyaslama Bannerı (Note: ~price / ~b/o varsa)
        self.my_price_banner = QFrame()
        self.my_price_banner.setObjectName("MyPriceBanner")
        self.my_price_banner.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        mp_lay = QHBoxLayout(self.my_price_banner)
        mp_lay.setContentsMargins(10, 7, 10, 7)
        mp_lay.setSpacing(8)
        self.my_price_lbl = QLabel("")
        self.my_price_lbl.setWordWrap(True)
        self.my_price_lbl.setStyleSheet("background:transparent;font-size:12px;font-weight:600;color:#E7EAF2;")
        mp_lay.addWidget(self.my_price_lbl, 1)
        self.my_verdict_pill = QLabel("")
        self.my_verdict_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.my_verdict_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.my_verdict_pill.setMinimumHeight(24)
        mp_lay.addWidget(self.my_verdict_pill)
        self.my_price_banner.hide()
        price_lay.addWidget(self.my_price_banner)

        # Uyarı / Hata Bannerı (splitter üstünde sabit şerit)
        self.status_banner = QFrame()
        self.status_banner.setObjectName("WarningBanner")
        self.status_banner.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        sb_lay = QHBoxLayout(self.status_banner)
        sb_lay.setContentsMargins(10, 6, 10, 6)
        self.status_banner_lbl = QLabel("")
        self.status_banner_lbl.setWordWrap(True)
        self.status_banner_lbl.setStyleSheet("background:transparent;font-size:11px;")
        sb_lay.addWidget(self.status_banner_lbl)
        self.status_banner.hide()
        price_lay.addWidget(self.status_banner)

        # Tanımsız Unique Adayları Kartı
        self.unid_card = QFrame()
        self.unid_card.setObjectName("SurfaceCard")
        self.unid_card.setMinimumHeight(120)
        self.unid_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        unid_lay = QVBoxLayout(self.unid_card)
        unid_lay.setContentsMargins(10, 8, 10, 8)
        unid_lay.setSpacing(4)
        self.unid_hdr_lbl = QLabel(t("overlay.unid.hdr"))
        self.unid_hdr_lbl.setStyleSheet("color:#E57A35;font-weight:700;background:transparent;")
        unid_lay.addWidget(self.unid_hdr_lbl)
        self.unid_table = QTableWidget(0, 3)
        self.unid_table.setHorizontalHeaderLabels(["Unique Adı", "Exalted", "Divine"])
        self.unid_table.verticalHeader().setVisible(False)
        self.unid_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.unid_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.unid_table.setMinimumHeight(90)
        self.unid_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._configure_resizable_table("unid", self.unid_table)
        unid_lay.addWidget(self.unid_table, 1)
        self.unid_card.hide()
        price_lay.addWidget(self.unid_card, 1)

        # İç Alan Bölücü (Mod Filtresi ↔ Canlı İlanlar)
        self.content_splitter = QSplitter(Qt.Orientation.Vertical)
        self.content_splitter.setObjectName("OverlaySplitter")
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.setHandleWidth(8)
        self.content_splitter.splitterMoved.connect(self._on_splitter_moved)

        # Filtre & Mod Paneli (Rare / Unique için)
        self.filter_card = QFrame()
        self.filter_card.setObjectName("SurfaceCard")
        self.filter_card.setMinimumHeight(140)
        self.filter_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        flt_lay = QVBoxLayout(self.filter_card)
        flt_lay.setContentsMargins(10, 8, 10, 8)
        flt_lay.setSpacing(6)

        chips_row = QHBoxLayout()
        chips_row.setSpacing(5)
        self.chip_base = QPushButton("Taban Eşya")
        self.chip_base.setObjectName("ChipButton")
        self.chip_base.setCheckable(True)
        self.chip_base.setFixedHeight(24)
        self.chip_base.toggled.connect(self._refresh_trade_url_preview)
        chips_row.addWidget(self.chip_base)

        self.chip_instant = QPushButton("Anında Alım")
        self.chip_instant.setObjectName("ChipButton")
        self.chip_instant.setCheckable(True)
        self.chip_instant.setChecked(True)
        self.chip_instant.setFixedHeight(24)
        self.chip_instant.toggled.connect(self._refresh_trade_url_preview)
        chips_row.addWidget(self.chip_instant)

        self.chip_match_all = QPushButton("Tüm Modlar")
        self.chip_match_all.setObjectName("ChipButton")
        self.chip_match_all.setCheckable(True)
        self.chip_match_all.setFixedHeight(24)
        self.chip_match_all.toggled.connect(self._refresh_trade_url_preview)
        chips_row.addWidget(self.chip_match_all)
        chips_row.addStretch(1)
        flt_lay.addLayout(chips_row)

        self.mods_scroll = QScrollArea()
        self.mods_scroll.setObjectName("ModsScroll")
        self.mods_scroll.setWidgetResizable(True)
        self.mods_scroll.setMinimumHeight(70)
        self.mods_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.mods_scroll.setStyleSheet(
            "QScrollArea#ModsScroll { background-color: #131722; border: 1px solid #232A3B; border-radius: 5px; }"
        )
        self.mods_scroll.viewport().setStyleSheet("background-color: #131722;")
        self.mods_container = QWidget()
        self.mods_container.setStyleSheet("background:transparent;")
        self.mods_layout = QVBoxLayout(self.mods_container)
        self.mods_layout.setContentsMargins(0, 0, 0, 0)
        self.mods_layout.setSpacing(3)
        self.mods_scroll.setWidget(self.mods_container)
        flt_lay.addWidget(self.mods_scroll, 1)

        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        self.search_live_btn = QPushButton("Canlı Exalted İlanlarını Ara")
        self.search_live_btn.setObjectName("GoldButton")
        self.search_live_btn.setFixedHeight(30)
        self.search_live_btn.setStyleSheet(
            "QPushButton { background-color: #B98B2E; border: 1px solid #E6B84C; color: #0C0E14; font-weight: 700; border-radius: 6px; }"
            "QPushButton:hover { background-color: #D4A43C; }"
            "QPushButton:disabled { background-color: #4A3B1E; border-color: #5B4824; color: #8E846C; }"
        )
        self.search_live_btn.clicked.connect(self._on_search_clicked)
        search_row.addWidget(self.search_live_btn, 1)

        self.open_trade_flt_btn = QPushButton("Trade Sitesi ↗")
        self.open_trade_flt_btn.setFixedHeight(30)
        self.open_trade_flt_btn.clicked.connect(self._emit_open_trade_url)
        search_row.addWidget(self.open_trade_flt_btn)

        self.live_search_flt_btn = QPushButton(t("overlay.btn.live_search"))
        self.live_search_flt_btn.setToolTip(t("overlay.tip.live_search"))
        self.live_search_flt_btn.setFixedHeight(30)
        self.live_search_flt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.live_search_flt_btn.clicked.connect(self._emit_live_search)
        search_row.addWidget(self.live_search_flt_btn)
        flt_lay.addLayout(search_row)

        self.content_splitter.addWidget(self.filter_card)

        # Canlı İlanlar Tablosu
        self.listings_card = QFrame()
        self.listings_card.setObjectName("SurfaceCard")
        self.listings_card.setMinimumHeight(125)
        self.listings_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lst_lay = QVBoxLayout(self.listings_card)
        lst_lay.setContentsMargins(8, 6, 8, 8)
        lst_lay.setSpacing(4)

        self.listings_hdr_lbl = QLabel("Canlı İlanlar (Satıcıya tıklayarak sitede açın)")
        self.listings_hdr_lbl.setStyleSheet("color:#9DA7BE;font-size:11px;font-weight:600;background:transparent;")
        lst_lay.addWidget(self.listings_hdr_lbl)

        self.listings_table = QTableWidget(0, 6)
        self.listings_table.setHorizontalHeaderLabels(
            ["Exalted", "Orijinal", "Tip", "Süre", "Satıcı", "İşlem"]
        )
        self.listings_table.setAlternatingRowColors(True)
        self.listings_table.verticalHeader().setVisible(False)
        self.listings_table.verticalHeader().setDefaultSectionSize(30)
        self.listings_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.listings_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.listings_table.setMouseTracking(True)
        self.listings_table.viewport().setMouseTracking(True)
        self.listings_table.viewport().installEventFilter(self)
        self.listings_table.setMinimumHeight(82)
        self.listings_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._configure_resizable_table("listings", self.listings_table)
        self.listings_table.cellEntered.connect(self._on_listing_cell_entered)
        self.listings_table.cellDoubleClicked.connect(self._on_listing_clicked)
        lst_lay.addWidget(self.listings_table, 1)
        self.listings_card.hide()
        self.content_splitter.addWidget(self.listings_card)

        self.content_splitter.setStretchFactor(0, 1)
        self.content_splitter.setStretchFactor(1, 1)
        handle = self.content_splitter.handle(1)
        if handle is not None:
            handle.setToolTip(t("overlay.tip.splitter_handle"))
        price_lay.addWidget(self.content_splitter, 1)

        self.price_page = price_page
        self.root_lay.addWidget(price_page, 1)

        # --- SAYFA 1: Hızlı Arama ---
        quick_page = QWidget()
        quick_page.setStyleSheet("background:transparent;")
        quick_page.setMinimumHeight(220)
        quick_page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        q_lay = QVBoxLayout(quick_page)
        q_lay.setContentsMargins(0, 0, 0, 0)
        q_lay.setSpacing(8)

        self.quick_info_lbl = QLabel(t("overlay.quick.info"))
        self.quick_info_lbl.setStyleSheet("color:#9DA7BE;font-size:11px;background:transparent;")
        q_lay.addWidget(self.quick_info_lbl)

        self.quick_input = QLineEdit()
        self.quick_input.setPlaceholderText(t("overlay.quick.ph"))
        self.quick_input.textChanged.connect(self.quick_search_query_changed.emit)
        q_lay.addWidget(self.quick_input)

        self.quick_table = QTableWidget(0, 4)
        self.quick_table.setHorizontalHeaderLabels(
            [
                t("overlay.quick.col.item"),
                t("overlay.quick.col.cat"),
                t("overlay.quick.col.ex"),
                t("overlay.quick.col.chg"),
            ]
        )
        self.quick_table.setAlternatingRowColors(True)
        self.quick_table.verticalHeader().setVisible(False)
        self.quick_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.quick_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._configure_resizable_table("quick", self.quick_table)
        self.quick_table.cellClicked.connect(self._on_quick_row_clicked)
        q_lay.addWidget(self.quick_table, 1)

        quick_page.hide()
        self.quick_page = quick_page
        self.root_lay.addWidget(quick_page, 1)

        # Sağ-alt köşe boyutlandırma tutamacı
        self._corner_grip = _CornerResizeGrip(self, self.root)
        self._corner_grip.setToolTip(t("overlay.tip.resize_grip"))
        self._position_corner_grip()

    def _configure_resizable_table(self, key: str, table: QTableWidget) -> None:
        header = table.horizontalHeader()
        header.setMinimumSectionSize(40)
        header.setStretchLastSection(False)
        for col in range(table.columnCount()):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        widths = self._DEFAULT_TABLE_WIDTHS.get(key, [])
        for col in range(min(len(widths), table.columnCount())):
            table.setColumnWidth(col, widths[col])
        header.sectionResized.connect(self._on_table_resized)
        self._managed_tables[key] = table

    def _position_corner_grip(self) -> None:
        if hasattr(self, "_corner_grip") and hasattr(self, "root"):
            rx = max(0, self.root.width() - self._corner_grip.width() - 3)
            ry = max(0, self.root.height() - self._corner_grip.height() - 3)
            self._corner_grip.move(rx, ry)
            self._corner_grip.raise_()

    def _on_table_resized(self, _index: int, _old_size: int, _new_size: int) -> None:
        self._schedule_layout_save()

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        self._hide_item_preview()
        if self._restoring_layout or self._syncing_geometry:
            return
        sizes = self.content_splitter.sizes()
        if len(sizes) == 2 and sizes[0] > 0 and sizes[1] > 0:
            self._pref_filter_h = max(140, min(680, int(sizes[0])))
            self._pref_listings_h = max(125, min(680, int(sizes[1])))
        self._schedule_layout_save()

    def _schedule_layout_save(self) -> None:
        if self._restoring_layout or self._syncing_geometry:
            return
        self._layout_save_timer.start()

    def _emit_layout_changed(self) -> None:
        payload = self.capture_ui_layout()
        self.layout_changed.emit(payload)

    def _record_current_section_prefs(self) -> None:
        self._pref_width = max(self._MIN_WIDTH, min(self._MAX_WIDTH, int(self.width())))
        if not self.quick_page.isHidden() and self.quick_page.height() > 0:
            self._pref_quick_h = max(220, min(760, int(self.quick_page.height())))
            return
        if not self.unid_card.isHidden() and self.unid_card.height() > 0:
            self._pref_unid_h = max(120, min(600, int(self.unid_card.height())))
            return
        has_flt = not self.filter_card.isHidden()
        has_lst = not self.listings_card.isHidden()
        if has_flt and has_lst:
            sizes = self.content_splitter.sizes()
            if len(sizes) == 2 and sizes[0] > 0 and sizes[1] > 0:
                self._pref_filter_h = max(140, min(680, int(sizes[0])))
                self._pref_listings_h = max(125, min(680, int(sizes[1])))
        elif has_flt and self.filter_card.height() > 0:
            self._pref_filter_h = max(140, min(680, int(self.filter_card.height())))
        elif has_lst and self.listings_card.height() > 0:
            self._pref_listings_h = max(125, min(680, int(self.listings_card.height())))

    def capture_ui_layout(self) -> dict[str, Any]:
        filter_h = self._pref_filter_h
        listings_h = self._pref_listings_h
        unid_h = self._pref_unid_h
        quick_h = self._pref_quick_h

        if not self.quick_page.isHidden() and self.quick_page.height() > 0:
            quick_h = max(220, min(760, int(self.quick_page.height())))
        else:
            if not self.unid_card.isHidden() and self.unid_card.height() > 0:
                unid_h = max(120, min(600, int(self.unid_card.height())))
            has_flt = not self.filter_card.isHidden()
            has_lst = not self.listings_card.isHidden()
            if has_flt and has_lst:
                sizes = self.content_splitter.sizes()
                if len(sizes) == 2 and sizes[0] > 0 and sizes[1] > 0:
                    filter_h = max(140, min(680, int(sizes[0])))
                    listings_h = max(125, min(680, int(sizes[1])))
            elif has_flt and self.filter_card.height() > 0:
                filter_h = max(140, min(680, int(self.filter_card.height())))
            elif has_lst and self.listings_card.height() > 0:
                listings_h = max(125, min(680, int(self.listings_card.height())))

        payload: dict[str, Any] = {
            "width": max(self._MIN_WIDTH, min(self._MAX_WIDTH, int(self._pref_width))),
            "filter_height": int(filter_h),
            "listings_height": int(listings_h),
            "unid_height": int(unid_h),
            "quick_height": int(quick_h),
            "tables": {
                key: [max(40, int(tbl.columnWidth(c))) for c in range(tbl.columnCount())]
                for key, tbl in self._managed_tables.items()
            },
        }
        if self._pref_pos is not None:
            payload["pos"] = [int(self._pref_pos[0]), int(self._pref_pos[1])]
        return payload

    def apply_ui_layout(self, layout: dict[str, Any] | None) -> None:
        data = layout if isinstance(layout, dict) else {}
        prev = self._restoring_layout
        self._restoring_layout = True
        try:
            def _clamp_int(key: str, default: int, lo: int, hi: int) -> int:
                raw = data.get(key)
                try:
                    return max(lo, min(hi, int(raw))) if raw is not None else default
                except (TypeError, ValueError):
                    return default

            self._pref_width = _clamp_int("width", self._DEFAULT_WIDTH, self._MIN_WIDTH, self._MAX_WIDTH)
            self._pref_filter_h = _clamp_int("filter_height", self._DEFAULT_FILTER_HEIGHT, 140, 680)
            self._pref_listings_h = _clamp_int("listings_height", self._DEFAULT_LISTINGS_HEIGHT, 125, 680)
            self._pref_unid_h = _clamp_int("unid_height", self._DEFAULT_UNID_HEIGHT, 120, 600)
            self._pref_quick_h = _clamp_int("quick_height", self._DEFAULT_QUICK_HEIGHT, 220, 760)
            raw_pos = data.get("pos")
            if isinstance(raw_pos, (list, tuple)) and len(raw_pos) == 2:
                try:
                    self._pref_pos = (int(raw_pos[0]), int(raw_pos[1]))
                except (TypeError, ValueError):
                    self._pref_pos = None
            else:
                self._pref_pos = None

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
                        tbl.setColumnWidth(col, max(40, int(widths[col])))
                    except (TypeError, ValueError):
                        pass

            self._resize_to_content()
        finally:
            self._restoring_layout = prev

    def flush_ui_layout(self) -> None:
        if self._layout_save_timer.isActive():
            self._layout_save_timer.stop()
            self._emit_layout_changed()

    def reset_ui_layout(self, emit_signal: bool = True) -> None:
        self._layout_save_timer.stop()
        self.apply_ui_layout({})
        if self.isVisible():
            self._recenter_on_screen()
        if emit_signal:
            self.layout_changed.emit({})
        if hasattr(self, "reset_layout_btn"):
            self.reset_layout_btn.setText("✓")
            QTimer.singleShot(1400, lambda: self.reset_layout_btn.setText("↺"))

    def _recenter_on_screen(self) -> None:
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, avail.center().x() - self.width() // 2)
            y = max(avail.top() + 8, avail.center().y() - self.height() // 2)
            self.move(x, y)

    def retranslate_ui(self) -> None:
        was_quick = self.quick_page.isVisible()
        base_chk = self.chip_base.isChecked()
        inst_chk = self.chip_instant.isChecked()
        all_chk = self.chip_match_all.isChecked()
        last_tr = self._last_trade_result
        last_shop = self._last_shop_hint

        self.header_bar.setToolTip(t("overlay.tip.drag_header"))
        self.tab_price_btn.setText(t("overlay.tab.price"))
        self.tab_quick_btn.setText(t("overlay.tab.quick"))
        self.btn_cheat.setText(t("dock.btn.cheat"))
        self.btn_cheat.setToolTip(t("cs.open_tip"))
        self.reset_layout_btn.setToolTip(t("overlay.tip.reset_layout"))
        self.close_btn.setToolTip(t("overlay.close_tip"))
        self._corner_grip.setToolTip(t("overlay.tip.resize_grip"))
        handle = self.content_splitter.handle(1)
        if handle is not None:
            handle.setToolTip(t("overlay.tip.splitter_handle"))

        self.open_trade_hero_btn.setText(t("overlay.btn.open_trade"))
        self.open_trade_hero_btn.setToolTip(t("overlay.tip.open_trade"))
        self.find_upgrade_btn.setText(t("overlay.btn.find_upgrade"))
        self.find_upgrade_btn.setToolTip(t("overlay.tip.find_upgrade"))
        self.craft_advice_btn.setText(t("overlay.btn.craft_advice"))
        self.craft_advice_btn.setToolTip(t("overlay.tip.craft_advice"))

        self.unid_hdr_lbl.setText(t("overlay.unid.hdr"))
        self.unid_table.setHorizontalHeaderLabels(
            [t("overlay.unid.col.name"), t("overlay.unid.col.ex"), t("overlay.unid.col.div")]
        )
        self.chip_base.setText(t("overlay.chip.base"))
        self.chip_instant.setText(t("overlay.chip.instant"))
        self.chip_match_all.setText(t("overlay.chip.match_all"))
        self.search_live_btn.setText(
            t("overlay.btn.search_live") if self.search_live_btn.isEnabled() else t("overlay.btn.searching")
        )
        self.open_trade_flt_btn.setText(t("overlay.btn.trade_site"))
        if hasattr(self, "live_search_flt_btn"):
            self.live_search_flt_btn.setText(t("overlay.btn.live_search"))
            self.live_search_flt_btn.setToolTip(t("overlay.tip.live_search"))
        self.listings_hdr_lbl.setText(t("overlay.listings.hdr"))
        self.listings_table.setHorizontalHeaderLabels(
            [
                t("overlay.listings.col.ex"),
                t("overlay.listings.col.orig"),
                t("overlay.listings.col.type"),
                t("overlay.listings.col.age"),
                t("overlay.listings.col.seller"),
                t("overlay.listings.col.actions"),
            ]
        )
        self.quick_info_lbl.setText(t("overlay.quick.info"))
        self.quick_input.setPlaceholderText(t("overlay.quick.ph"))
        self.quick_table.setHorizontalHeaderLabels(
            [
                t("overlay.quick.col.item"),
                t("overlay.quick.col.cat"),
                t("overlay.quick.col.ex"),
                t("overlay.quick.col.chg"),
            ]
        )

        if self._ctx is not None:
            saved_filter_state: list[tuple[str, bool, str, bool, float | None]] = [
                (
                    fw.row.filter_kind or fw.row.stat_id or fw.row.label,
                    fw.row.enabled,
                    fw.cmp_toggle._op_dir if fw.cmp_toggle is not None else "",
                    fw.cmp_toggle._use_eq if fw.cmp_toggle is not None else False,
                    fw.min_spin.value() if fw.min_spin is not None else None,
                )
                for fw in self._filter_widgets
            ]
            prev_mute = self._mute_retranslate_chime
            self._mute_retranslate_chime = True
            try:
                self.set_context(self._ctx, instant_buyout_default=self._last_instant_default)
                if len(saved_filter_state) == len(self._filter_widgets):
                    for fw, (key, en, op_dir, use_eq, spin_val) in zip(self._filter_widgets, saved_filter_state):
                        cur_key = fw.row.filter_kind or fw.row.stat_id or fw.row.label
                        if cur_key != key:
                            continue
                        fw.checkbox.blockSignals(True)
                        fw.checkbox.setChecked(en)
                        fw.checkbox.blockSignals(False)
                        fw.row.enabled = en
                        if fw.min_spin is not None and fw.cmp_toggle is not None and spin_val is not None:
                            fw.cmp_toggle._op_dir = op_dir
                            fw.cmp_toggle._use_eq = use_eq
                            fw.cmp_toggle._refresh_styles()
                            fw.min_spin.blockSignals(True)
                            fw.min_spin.setValue(spin_val)
                            fw.min_spin.blockSignals(False)
                            fw._sync_spin_bounds(emit=False)
                for chip, state in (
                    (self.chip_base, base_chk),
                    (self.chip_instant, inst_chk),
                    (self.chip_match_all, all_chk),
                ):
                    chip.blockSignals(True)
                    chip.setChecked(state)
                    chip.blockSignals(False)
                if last_shop is not None:
                    self.show_shop_market_hint(*last_shop)
                if last_tr is not None:
                    self.set_trade_result(last_tr)
            finally:
                self._mute_retranslate_chime = prev_mute
        else:
            self.subtitle_lbl.setText(t("overlay.sub.default"))
            self.league_pill.setText(t("overlay.pill.league"))
            self.hero_caption_lbl.setText(t("overlay.hero.caption"))
            self.copy_bo_btn.setText(t("overlay.btn.copy_bo_default"))
            self._clear_grade_widgets()
            self.waystone_badges_lbl.hide()

        if self._quick_results:
            self.set_quick_results(self._quick_results)
        if was_quick:
            self._switch_page(1)
        else:
            self._resize_to_content()

    def _screen_bounds(self, global_pos: QPoint | None = None) -> tuple[int, int]:
        screen = None
        if global_pos is not None:
            screen = QGuiApplication.screenAt(global_pos)
        if screen is None and self.isVisible():
            screen = QGuiApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            return (
                min(self._MAX_WIDTH, max(self._MIN_WIDTH, avail.width() - 24)),
                min(self._MAX_HEIGHT, max(self._MIN_HEIGHT, avail.height() - 24)),
            )
        return self._MAX_WIDTH, self._MAX_HEIGHT

    def _resize_to_content(self) -> None:
        self._syncing_geometry = True
        try:
            max_w, max_h = self._screen_bounds()
            self.setMinimumSize(self._MIN_WIDTH, self._MIN_HEIGHT)
            self.setMaximumSize(max_w, max_h)

            is_quick = not self.quick_page.isHidden()
            has_unid = (not is_quick) and (not self.unid_card.isHidden())
            has_flt = (not is_quick) and (not self.filter_card.isHidden())
            has_lst = (not is_quick) and (not self.listings_card.isHidden())
            self.content_splitter.setVisible((not is_quick) and (has_flt or has_lst))

            target_w = max(self._MIN_WIDTH, min(max_w, int(self._pref_width)))
            if self.width() != target_w:
                self.resize(target_w, max(self._MIN_HEIGHT, self.height()))

            for w in (
                self.hero_card,
                self.my_price_banner,
                self.status_banner,
                self.unid_card,
                self.filter_card,
                self.listings_card,
                self.content_splitter,
                self.price_page,
                self.quick_page,
                self.root,
                self,
            ):
                lay = w.layout()
                if lay is not None:
                    lay.invalidate()
                    lay.activate()

            outer_m = self.layout().contentsMargins()
            root_m = self.root_lay.contentsMargins()
            inner_w = max(240, target_w - outer_m.left() - outer_m.right() - root_m.left() - root_m.right())

            base_chrome = (
                outer_m.top()
                + outer_m.bottom()
                + root_m.top()
                + root_m.bottom()
                + self.header_bar.sizeHint().height()
                + self.root_lay.spacing()
                + 6
            )

            price_chrome = base_chrome
            if is_quick:
                target_h = base_chrome + self._pref_quick_h
            else:
                price_lay = self.price_page.layout()
                sp = price_lay.spacing() if price_lay is not None else 8
                for w in (self.hero_card, self.my_price_banner, self.status_banner):
                    if not w.isHidden():
                        h_w = w.heightForWidth(inner_w) if w.hasHeightForWidth() else 0
                        w_h = max(w.sizeHint().height(), w.minimumSizeHint().height(), h_w)
                        price_chrome += w_h + sp

                if has_unid:
                    target_h = price_chrome + self._pref_unid_h
                elif has_flt and has_lst:
                    handle_h = max(6, self.content_splitter.handleWidth())
                    target_h = price_chrome + self._pref_filter_h + self._pref_listings_h + handle_h
                elif has_flt:
                    target_h = price_chrome + self._pref_filter_h
                elif has_lst:
                    target_h = price_chrome + self._pref_listings_h
                else:
                    target_h = price_chrome - sp

            min_allowed = max(190, self.minimumSizeHint().height())
            target_h = max(min_allowed, min(max_h, int(target_h)))
            self.resize(target_w, target_h)

            if (not is_quick) and has_flt and has_lst:
                handle_h = max(6, self.content_splitter.handleWidth())
                avail_sp = max(265, target_h - price_chrome - handle_h)
                pref_sum = self._pref_filter_h + self._pref_listings_h
                if pref_sum > avail_sp:
                    f_h = max(140, int(round(avail_sp * (self._pref_filter_h / pref_sum))))
                    l_h = max(125, avail_sp - f_h)
                    if l_h < 125:
                        l_h = 125
                        f_h = max(140, avail_sp - l_h)
                else:
                    f_h = self._pref_filter_h
                    l_h = max(125, avail_sp - f_h)
                self.content_splitter.setSizes([f_h, l_h])

            for w in (self.content_splitter, self.price_page, self.quick_page, self.root, self):
                lay = w.layout()
                if lay is not None:
                    lay.activate()
            self._position_corner_grip()
        finally:
            self._syncing_geometry = False

    def _switch_page(self, idx: int) -> None:
        self.price_page.setVisible(idx == 0)
        self.quick_page.setVisible(idx == 1)
        self.tab_price_btn.setChecked(idx == 0)
        self.tab_quick_btn.setChecked(idx == 1)
        if idx == 1:
            self.quick_input.setFocus()
            self.quick_search_query_changed.emit(self.quick_input.text())
        self._resize_to_content()

    def open_quick_search(self) -> None:
        self._switch_page(1)
        self.show_near_cursor(None)

    def _update_my_price_banner(self, market_exalted: float | None) -> None:
        if not self._ctx or self._ctx.item.listed_price is None or self._ctx.item.listed_price <= 0:
            self.my_price_banner.hide()
            return

        item = self._ctx.item
        listed_cur = item.listed_currency or "exalted"
        listed_ex = convert_to_exalted(item.listed_price, listed_cur, self._ctx.rates)
        if listed_ex > 0:
            listed_str = format_exalted(listed_ex)
        else:
            amt = int(item.listed_price) if item.listed_price == int(item.listed_price) else item.listed_price
            listed_str = f"{amt} {listed_cur}"

        if market_exalted is None or market_exalted <= 0 or listed_ex <= 0:
            self.my_price_banner.setStyleSheet(
                "QFrame#MyPriceBanner { background-color: #181E2B; border: 1px solid #4E5D7E; border-radius: 6px; }"
            )
            self.my_price_lbl.setText(t("overlay.mp.waiting", listed=listed_str))
            self.my_verdict_pill.setText(t("overlay.mp.waiting_badge"))
            self.my_verdict_pill.setStyleSheet(
                "background-color:#263147;color:#CFD6E6;border-radius:4px;padding:3px 9px;font-size:11px;font-weight:700;"
            )
            self.my_price_banner.show()
            return

        verdict, _lbl, diff_pct, suggested, _stale = evaluate_pricing_verdict(listed_ex, market_exalted)
        styles = {
            "very_low": (
                "#35161A",
                "#E05252",
                "#E05252",
                "#FFFFFF",
                t("overlay.mp.badge.very_low"),
                t("overlay.mp.suggested", price=format_exalted(suggested)),
            ),
            "low": (
                "#322212",
                "#E59A35",
                "#E59A35",
                "#111111",
                t("overlay.mp.badge.low"),
                t("overlay.mp.suggested", price=format_exalted(suggested)),
            ),
            "fair": (
                "#13291E",
                "#3DDC84",
                "#3DDC84",
                "#0C1510",
                t("overlay.mp.badge.fair"),
                t("overlay.mp.fair_hint"),
            ),
            "high": (
                "#182336",
                "#6EA8FE",
                "#6EA8FE",
                "#0C121D",
                t("overlay.mp.badge.high"),
                t("overlay.mp.suggested", price=format_exalted(suggested)),
            ),
            "very_high": (
                "#2C1930",
                "#D17CF2",
                "#D17CF2",
                "#140B17",
                t("overlay.mp.badge.very_high"),
                t("overlay.mp.suggested", price=format_exalted(suggested)),
            ),
        }
        bg, brd, p_bg, p_fg, badge_txt, hint = styles.get(
            verdict,
            ("#181E2B", "#4E5D7E", "#4E5D7E", "#FFFFFF", t("overlay.mp.badge.info"), ""),
        )
        sign = "+" if diff_pct is not None and diff_pct > 0 else ""
        diff_txt = f"({sign}{diff_pct:.0f}%)" if diff_pct is not None else ""
        self.my_price_banner.setStyleSheet(
            f"QFrame#MyPriceBanner {{ background-color: {bg}; border: 1px solid {brd}; border-radius: 6px; }}"
        )
        self.my_price_lbl.setText(
            t(
                "overlay.mp.line",
                listed=listed_str,
                market=format_exalted(market_exalted),
                diff=diff_txt,
                hint=hint,
            )
        )
        self.my_verdict_pill.setText(badge_txt)
        self.my_verdict_pill.setStyleSheet(
            f"background-color:{p_bg};color:{p_fg};border-radius:4px;padding:3px 9px;font-size:11px;font-weight:700;"
        )
        self.my_price_banner.show()

    def show_shop_market_hint(self, market_exalted: float | None, sample_size: int = 0) -> None:
        """Dükkanım sekmesinden açılan eşyada bilinen Trade2 piyasa medyanını gösterir."""
        if not self._ctx:
            return
        self._last_shop_hint = (market_exalted, sample_size)
        if market_exalted and market_exalted > 0 and not self._ctx.economy_quote:
            self.hero_caption_lbl.setText(
                t("overlay.shop_cap_n", n=sample_size) if sample_size > 0 else t("overlay.shop_cap")
            )
            self.hero_value_lbl.setText(f"~{format_exalted_full(market_exalted)}")
            self._last_bo_text = format_b_o(market_exalted, self._ctx.rates)
            self.copy_bo_btn.setText(self._compact_bo_btn_text())
            self.copy_bo_btn.show()
        self._update_my_price_banner(market_exalted)
        self._resize_to_content()

    def set_equipped_provider(
        self,
        fn: Callable[[ParsedItem], tuple[str, ParsedItem] | None] | None,
    ) -> None:
        """Eşya ile aynı slotta giyili eşyayı döndüren callback'i bağlar."""
        self._equipped_provider = fn

    def set_equipped_comparison(self, slot: str, item: ParsedItem | None) -> None:
        """Doğrudan belirli bir giyili eşyayı kıyaslama hedefi olarak ayarlar."""
        self._equipped_override = (slot, item) if item is not None else None
        if self._ctx is not None:
            median = (
                self._last_trade_result.median_exalted
                if self._last_trade_result is not None
                else (self._ctx.economy_quote.exalted_value if self._ctx.economy_quote else None)
            )
            self._refresh_grade_and_spotlight(median_exalted=median)
            self._resize_to_content()

    def set_build_profile(self, profile: Any) -> None:
        """Aktif BuildProfile nesnesini bağlar ve cap/req çipini günceller."""
        self._build_profile = profile
        if self._ctx is not None:
            median = (
                self._last_trade_result.median_exalted
                if self._last_trade_result is not None
                else (self._ctx.economy_quote.exalted_value if self._ctx.economy_quote else None)
            )
            self._refresh_grade_and_spotlight(median_exalted=median)
            self._resize_to_content()

    def set_alert_settings(self, enabled: bool, mid_ex: float, high_div: float) -> None:
        """Jackpot sesli/görsel uyarı eşiklerini günceller."""
        self._alerts_enabled = bool(enabled)
        self._alerts_mid_ex = max(0.0, float(mid_ex))
        self._alerts_high_div = max(0.0, float(high_div))

    def _clear_grade_widgets(self) -> None:
        self._last_grade = None
        self.grade_badge_lbl.hide()
        self.verdict_badge_lbl.hide()
        self.spotlight_lbl.hide()
        self.divine_roi_lbl.hide()
        self.delta_strip_lbl.hide()
        self.build_verdict_lbl.hide()

    def _resolve_equipped_pair(self, item: ParsedItem) -> tuple[str, ParsedItem] | None:
        if self._equipped_override is not None:
            return self._equipped_override
        if self._equipped_provider is not None:
            try:
                return self._equipped_provider(item)
            except Exception:
                return None
        return None

    def _refresh_build_verdict(self, item: ParsedItem, equipped_item: ParsedItem | None) -> None:
        profile = self._build_profile
        if profile is None:
            self.build_verdict_lbl.hide()
            return
        if (
            item.waystone_tier is not None
            or item.rarity in ("Currency", "Gem")
            or any(tok in (item.item_class or "") for tok in ("Socketable", "Gem", "Rune", "Soul Core", "Waystone", "Tablet"))
        ):
            self.build_verdict_lbl.hide()
            return
        try:
            from ..build_profile import evaluate_item_against_build
        except ImportError:
            self.build_verdict_lbl.hide()
            return
        try:
            check = evaluate_item_against_build(item, profile, replaced_item=equipped_item)
        except Exception:
            self.build_verdict_lbl.hide()
            return

        if check.chips:
            parts: list[str] = []
            for sym, lbl, col in check.chips:
                parts.append(
                    f"<span style='color:{html.escape(col)};font-weight:700;'>"
                    f"{html.escape(sym)} {html.escape(lbl)}</span>"
                )
            border_col = "#2A6B47" if check.ok else "#8F2F3B"
            bg_col = "#102119" if check.ok else "#261216"
            self.build_verdict_lbl.setStyleSheet(
                f"background:{bg_col};border:1px solid {border_col};border-radius:5px;"
                "padding:3px 8px;font-size:10px;font-weight:700;"
            )
            self.build_verdict_lbl.setText(" &nbsp;|&nbsp; ".join(parts))
            tips = list(check.cap_breaks) + list(check.req_fails)
            self.build_verdict_lbl.setToolTip("\n".join(tips) if tips else t("overlay.build.ok"))
            self.build_verdict_lbl.show()
        else:
            self.build_verdict_lbl.hide()

    def _refresh_grade_and_spotlight(self, median_exalted: float | None = None) -> None:
        ctx = self._ctx
        if ctx is None:
            self._clear_grade_widgets()
            return
        item = ctx.item
        non_gear_classes = {
            "Waystones",
            "Maps",
            "Precursor Tablets",
            "Tablets",
            "Tablet",
            "Map Fragments",
            "Pinnacle Keys",
            "Relics",
            "Sanctum Relics",
        }
        is_gradeable = (
            ctx.mode in ("trade_rare", "unique")
            and item.waystone_tier is None
            and item.item_class not in non_gear_classes
            and item.rarity not in ("Currency", "Gem")
            and "Gem" not in item.item_class
        )
        if not is_gradeable:
            self._clear_grade_widgets()
            return

        eq_pair = self._resolve_equipped_pair(item)
        eq_slot, eq_item = eq_pair if eq_pair is not None else ("", None)
        res = grade_item(
            item,
            ctx.filter_rows,
            ctx.rates,
            median_exalted=median_exalted,
            equipped_item=eq_item,
            equipped_slot=eq_slot,
        )
        self._last_grade = res

        g_col = grade_color(res.grade)
        g_bg = {
            "S": "#3A2D12",
            "A": "#142B20",
            "B": "#14243A",
            "C": "#1D2230",
            "TRASH": "#1B1E28",
        }.get(res.grade, "#1D2230")
        self.grade_badge_lbl.setText(grade_badge_text(res.grade))
        self.grade_badge_lbl.setToolTip(f"Score: {res.score}/100")
        self.grade_badge_lbl.setStyleSheet(
            f"background:{g_bg};border:1px solid {g_col};border-radius:4px;"
            f"color:{g_col};padding:1px 7px;font-size:10px;font-weight:800;"
        )
        self.grade_badge_lbl.show()

        v_col = verdict_color(res.verdict)
        v_fg = "#0C0E14" if res.verdict in ("keep", "sell") else "#E7EAF2"
        v_bg = v_col if res.verdict in ("keep", "sell") else "#22304A"
        if res.verdict == "disenchant":
            v_bg = "#262B38"
            v_fg = "#B8C0D2"
        self.verdict_badge_lbl.setText(verdict_badge_text(res.verdict))
        self.verdict_badge_lbl.setStyleSheet(
            f"background:{v_bg};border:1px solid {v_col};border-radius:4px;"
            f"color:{v_fg};padding:1px 7px;font-size:10px;font-weight:800;"
        )
        self.verdict_badge_lbl.show()

        if res.hero_mods:
            mods_txt = "  ·  ".join(res.hero_mods[:2])
            self.spotlight_lbl.setText(t("overlay.grade.spotlight", mods=mods_txt))
            self.spotlight_lbl.setToolTip("\n".join(res.hero_mods))
            self.spotlight_lbl.show()
        else:
            self.spotlight_lbl.hide()

        if res.divine_roi_note and not item.corrupted and not item.sanctified:
            self.divine_roi_lbl.setText(res.divine_roi_note)
            self.divine_roi_lbl.show()
        else:
            self.divine_roi_lbl.hide()

        if res.equipped_deltas:
            vs_txt = html.escape(t("overlay.grade.vs_equipped", slot=res.equipped_slot or "Equipped"))
            chip_parts = [f"<span style='color:#9DA7BE;font-weight:600;'>{vs_txt}:</span>"]
            for sym, lbl, col in res.equipped_deltas:
                chip_parts.append(
                    f"<span style='color:{col};font-weight:700;'>{html.escape(sym)} {html.escape(lbl)}</span>"
                )
            self.delta_strip_lbl.setText(" &nbsp;·&nbsp; ".join(chip_parts[1:]) if len(chip_parts) == 1 else f"{chip_parts[0]} &nbsp; " + " &nbsp;&nbsp; ".join(chip_parts[1:]))
            self.delta_strip_lbl.setToolTip(res.equipped_title or "")
            self.delta_strip_lbl.show()
        else:
            self.delta_strip_lbl.hide()

        self._refresh_build_verdict(item, eq_item)

    def _refresh_waystone_badges(self, item: ParsedItem) -> None:
        try:
            from ..regex_builder import BADGE_COLORS, analyze_waystone_mods
        except ImportError:
            self.waystone_badges_lbl.hide()
            return
        try:
            badges = analyze_waystone_mods(item)
        except Exception:
            self.waystone_badges_lbl.hide()
            return
        if not badges:
            self.waystone_badges_lbl.hide()
            return

        parts: list[str] = []
        tips: list[str] = []
        for b in badges:
            col = BADGE_COLORS.get(b.level, "#9DA7BE")
            if b.level == "critical":
                text = t("overlay.grade.ws_critical", detail=b.label)
                bg = "#35161A"
            elif b.level == "danger":
                text = t("overlay.grade.ws_danger", detail=b.label)
                bg = "#342014"
            elif b.level == "warn":
                text = t("overlay.grade.ws_warn", detail=b.label)
                bg = "#2E2612"
            else:
                text = t("overlay.grade.ws_nexus_ready") if b.code == "nexus_ready" else b.label
                bg = "#13291E"
            parts.append(
                f"<span style='background-color:{bg};color:{col};font-weight:700;'>"
                f"&nbsp;{html.escape(text)}&nbsp;</span>"
            )
            if b.detail:
                tips.append(f"{b.label}: {b.detail}")
        self.waystone_badges_lbl.setText(" &nbsp; ".join(parts))
        self.waystone_badges_lbl.setToolTip("\n".join(tips))
        self.waystone_badges_lbl.show()

    def _stop_jackpot_pulse(self) -> None:
        self._jackpot_pulse_timer.stop()
        self._jackpot_tier = 0
        self._jackpot_pulse_step = 0
        self.hero_card.setStyleSheet("")

    def _start_jackpot_pulse(self, tier: int) -> None:
        if tier <= 0:
            self._stop_jackpot_pulse()
            return
        self._jackpot_tier = tier
        self._jackpot_pulse_step = 0
        self._tick_jackpot_pulse()
        self._jackpot_pulse_timer.start()

    def _tick_jackpot_pulse(self) -> None:
        if self._jackpot_pulse_step >= 6:
            self._jackpot_pulse_timer.stop()
            # Son sabit vurgu kenarlığı (tier 2 = altın, tier 1 = hafif yeşil/altın)
            final_brd = "#F8D476" if self._jackpot_tier >= 2 else "#3DDC84"
            self.hero_card.setStyleSheet(
                f"QFrame#GoldCard {{ background-color: #181D29; border: 2px solid {final_brd}; border-radius: 8px; }}"
            )
            return
        bright = (self._jackpot_pulse_step % 2) == 0
        if self._jackpot_tier >= 2:
            brd = "#FFE98A" if bright else "#B98B2E"
        else:
            brd = "#6EE7A8" if bright else "#2B7A54"
        self.hero_card.setStyleSheet(
            f"QFrame#GoldCard {{ background-color: #181D29; border: 2px solid {brd}; border-radius: 8px; }}"
        )
        self._jackpot_pulse_step += 1

    def set_context(self, ctx: PriceCheckContext, instant_buyout_default: bool = True) -> None:
        self._ctx = ctx
        self._last_instant_default = instant_buyout_default
        self._last_trade_result = None
        self._last_shop_hint = None
        self._stop_jackpot_pulse()
        self._current_listings.clear()
        self.listings_table.setRowCount(0)
        self.listings_card.hide()
        self.status_banner.hide()
        self.unid_card.hide()
        self.my_price_banner.hide()
        self.waystone_badges_lbl.hide()
        self.search_live_btn.setEnabled(True)
        self.search_live_btn.setText(t("overlay.btn.search_live"))
        self._switch_page(0)

        item = ctx.item
        col = rarity_color(item.rarity)
        self.rarity_stripe.setStyleSheet(f"background:{col};border-radius:2px;")
        full_title = item.name or item.base_type or t("overlay.item_fallback")
        self.title_lbl.setText(full_title)
        self.title_lbl.setToolTip(full_title)
        self.title_lbl.setStyleSheet(f"font-size:15px;font-weight:700;color:{col};background:transparent;")

        meta_parts: list[str] = []
        if item.base_type and item.base_type != (item.name or ""):
            meta_parts.append(item.base_type)
        elif item.item_class:
            meta_parts.append(item.item_class)
        if item.item_level is not None:
            meta_parts.append(f"iLvl {item.item_level}")
        if item.quality > 0:
            meta_parts.append(f"Q+{item.quality}%")
        if item.rune_sockets > 0:
            meta_parts.append(t("overlay.sockets_meta", n=item.rune_sockets))
        if item.corrupted:
            meta_parts.append("Corrupted")
        self.subtitle_lbl.setText(" · ".join(meta_parts) or item.rarity)
        self.league_pill.setText(ctx.league)

        # Silah veya zırh özet çubuğu
        if item.weapon:
            w = item.weapon
            parts = [t("overlay.wpn.total", val=w.total_dps)]
            if item.quality < 20:
                parts.append(f"Q20: {w.total_dps_q20:.1f}")
            if w.phys_dps > 0:
                parts.append(f"pDPS: {w.phys_dps:.1f}")
            if w.ele_dps > 0:
                parts.append(f"eDPS: {w.ele_dps:.1f}")
            if w.crit_chance > 0:
                parts.append(f"Crit: {w.crit_chance:.2f}%")
            parts.append(f"APS: {w.aps:.2f}")
            self.gear_summary_lbl.setText("  |  ".join(parts))
            self.gear_summary_lbl.show()
        elif item.armour:
            a = item.armour
            parts = []
            if a.armour > 0:
                parts.append(f"Armour: {int(a.armour)}")
            if a.evasion > 0:
                parts.append(f"Evasion: {int(a.evasion)}")
            if a.energy_shield > 0:
                parts.append(f"Energy Shield: {int(a.energy_shield)}")
            if a.block_chance > 0:
                parts.append(f"Block: {a.block_chance:.0f}%")
            if a.spirit > 0:
                parts.append(f"Spirit: {int(a.spirit)}")
            if parts:
                self.gear_summary_lbl.setText("  |  ".join(parts))
                self.gear_summary_lbl.show()
            else:
                self.gear_summary_lbl.hide()
        elif item.waystone_tier is not None or "Waystone" in item.item_class or "Tablet" in item.item_class:
            w_parts: list[str] = []
            if item.waystone_tier is not None:
                w_parts.append(f"Tier {item.waystone_tier}")
            if item.monster_level is not None:
                w_parts.append(f"Monster Lv {item.monster_level}")
            if item.waystone_revives is not None:
                w_parts.append(t("overlay.map.revives", n=item.waystone_revives))
            if item.waystone_pack_size:
                w_parts.append(f"Pack +{item.waystone_pack_size}%")
            if item.waystone_drop_chance:
                w_parts.append(f"Drop +{item.waystone_drop_chance}%")
            if item.waystone_rarity:
                w_parts.append(f"Rarity +{item.waystone_rarity}%")
            if w_parts:
                self.gear_summary_lbl.setText(t("overlay.map.summary") + "  •  ".join(w_parts))
                self.gear_summary_lbl.show()
            else:
                self.gear_summary_lbl.hide()
            self._refresh_waystone_badges(item)
        else:
            self.gear_summary_lbl.hide()

        # Hero değerleri
        self.stack_pill.hide()
        if ctx.mode == "economy" and ctx.economy_quote:
            q = ctx.economy_quote
            self.hero_caption_lbl.setText(t("overlay.eco.cap", src=q.source or "poe.ninja", cat=category_label(q.category)))
            self.hero_value_lbl.setText(format_exalted_full(q.exalted_value))
            if item.stack_size > 1:
                tot = q.exalted_value * item.stack_size
                self.stack_pill.setText(t("overlay.eco.stack", n=item.stack_size, tot=format_exalted(tot)))
                self.stack_pill.show()
                self._last_bo_text = format_b_o(tot, ctx.rates)
            else:
                self._last_bo_text = format_b_o(q.exalted_value, ctx.rates)
            self.cross_pill.setText(f"≈ {format_divine(q.divine_value)}  ·  ≈ {q.chaos_value:.1f} Chaos")
            self._set_sparkline(q.sparkline, q.change_7d)
            self.spark_container.show()
            self.copy_bo_btn.setText(self._compact_bo_btn_text())
            self.copy_bo_btn.show()
            self.filter_card.hide()
        elif ctx.mode == "unidentified_unique":
            self.hero_caption_lbl.setText(t("overlay.unid.cap"))
            cands = ctx.unidentified_candidates
            if cands:
                lo = min(c.exalted_value for c in cands)
                hi = max(c.exalted_value for c in cands)
                if abs(hi - lo) < 0.01:
                    self.hero_value_lbl.setText(format_exalted_full(hi))
                else:
                    self.hero_value_lbl.setText(f"{format_exalted(lo)} – {format_exalted(hi)}")
                self.unid_table.setRowCount(len(cands))
                for r, c in enumerate(cands):
                    self.unid_table.setItem(r, 0, QTableWidgetItem(c.name))
                    ex_item = QTableWidgetItem(format_exalted(c.exalted_value))
                    ex_item.setForeground(QColor("#F3CA63"))
                    self.unid_table.setItem(r, 1, ex_item)
                    self.unid_table.setItem(r, 2, QTableWidgetItem(format_divine(c.divine_value)))
                self.unid_card.show()
            else:
                self.hero_value_lbl.setText(t("overlay.unid.not_found"))
            self.cross_pill.setText(f"1 Divine = {ctx.rates.exalted_per_divine:.1f} Ex")
            self.spark_container.hide()
            self.copy_bo_btn.hide()
            self.filter_card.hide()
        elif ctx.mode == "unique":
            q = ctx.economy_quote
            if q:
                self.hero_caption_lbl.setText(t("overlay.uniq.avg_cap"))
                self.hero_value_lbl.setText(format_exalted_full(q.exalted_value))
                self.cross_pill.setText(
                    t(
                        "overlay.uniq.avg_cross",
                        div=format_divine(q.divine_value),
                        cnt=q.listing_count or "?",
                    )
                )
                self._set_sparkline(q.sparkline, q.change_7d)
                self.spark_container.show()
                self._last_bo_text = format_b_o(q.exalted_value, ctx.rates)
                self.copy_bo_btn.setText(self._compact_bo_btn_text())
                self.copy_bo_btn.show()
            else:
                self.hero_caption_lbl.setText(t("overlay.uniq.roll_cap"))
                self.hero_value_lbl.setText(t("overlay.uniq.roll_val"))
                self.cross_pill.setText(f"1 Divine = {ctx.rates.exalted_per_divine:.1f} Ex")
                self.spark_container.hide()
                self.copy_bo_btn.hide()
            self.filter_card.show()
            self._populate_filters(ctx.filter_rows, use_base=True, instant_only=instant_buyout_default)
            self.chip_base.setEnabled(False)
        else:
            # Rare / Magic / Normal / Cut Gem
            self.hero_caption_lbl.setText(t("overlay.rare.cap"))
            self.hero_value_lbl.setText(t("overlay.rare.val"))
            self.cross_pill.setText(
                f"1 Divine = {ctx.rates.exalted_per_divine:.1f} Ex  ·  1 Chaos = {ctx.rates.exalted_per_chaos:.1f} Ex"
            )
            self.spark_container.hide()
            self.copy_bo_btn.hide()
            self.filter_card.show()
            self.chip_base.setEnabled(True)
            self._populate_filters(
                ctx.filter_rows,
                use_base=(item.rarity == "Normal"),
                instant_only=instant_buyout_default,
            )

        non_gear_classes = {
            "Waystones",
            "Maps",
            "Precursor Tablets",
            "Tablets",
            "Tablet",
            "Map Fragments",
            "Pinnacle Keys",
            "Relics",
            "Sanctum Relics",
        }
        is_equippable_gear = (
            ctx.mode in ("trade_rare", "unique")
            and item.waystone_tier is None
            and item.item_class not in non_gear_classes
            and item.rarity not in ("Gem", "Currency")
            and "Gem" not in item.item_class
        )
        self.find_upgrade_btn.setVisible(is_equippable_gear)
        is_craftable_item = (
            is_equippable_gear
            or (
                ctx.mode == "trade_rare"
                and item.rarity not in ("Currency", "Gem")
                and "Gem" not in item.item_class
            )
        )
        self.craft_advice_btn.setVisible(is_craftable_item)
        initial_market = ctx.economy_quote.exalted_value if ctx.economy_quote else None
        self._refresh_grade_and_spotlight(median_exalted=initial_market)
        self._update_my_price_banner(initial_market)
        self._resize_to_content()

    def set_economy_quote_preview(self, quote_obj: EconomyQuote, rates: CurrencyRates) -> None:
        """Hızlı arama veya Piyasa Gezgininden seçilen eşyayı overlay'de gösterir."""
        from ..models import ParsedItem

        fake_item = ParsedItem(
            raw_text=quote_obj.name,
            item_class=quote_obj.category,
            rarity="Unique" if quote_obj.category.startswith("Unique") else "Currency",
            name=quote_obj.name,
            base_type=quote_obj.base_type,
            corrupted=quote_obj.corrupted,
        )
        ctx = PriceCheckContext(
            item=fake_item,
            league=rates.league,
            rates=rates,
            economy_quote=quote_obj,
            trade_url=f"https://pathofexile2.com/trade/search/poe2/{rates.league}",
            mode="economy",
        )
        self.set_context(ctx)

    def _set_sparkline(self, points: list[float | None], change_pct: float | None) -> None:
        self.sparkline.set_data(points, change_pct)
        if change_pct is None:
            self.trend_lbl.setText("")
        else:
            sign = "+" if change_pct > 0 else ""
            col = "#3DDC84" if change_pct >= 0 else "#F46060"
            self.trend_lbl.setText(t("overlay.trend_7d", sign=sign, pct=change_pct))
            self.trend_lbl.setStyleSheet(f"color:{col};font-size:11px;font-weight:700;background:transparent;")

    def _populate_filters(
        self,
        rows: list[TradeFilterRow],
        use_base: bool,
        instant_only: bool,
    ) -> None:
        while self.mods_layout.count():
            child = self.mods_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._filter_widgets.clear()

        self.chip_base.blockSignals(True)
        self.chip_instant.blockSignals(True)
        self.chip_match_all.blockSignals(True)
        self.chip_base.setChecked(use_base)
        self.chip_instant.setChecked(instant_only)
        self.chip_match_all.setChecked(False)
        self.chip_base.blockSignals(False)
        self.chip_instant.blockSignals(False)
        self.chip_match_all.blockSignals(False)

        for row in rows:
            fw = _FilterRowWidget(row, self.mods_container)
            fw.changed.connect(self._refresh_trade_url_preview)
            self.mods_layout.addWidget(fw)
            self._filter_widgets.append(fw)
        self.mods_layout.addStretch(1)

    def _refresh_trade_url_preview(self) -> None:
        if self._ctx and self.url_builder is not None:
            rows = [fw.row for fw in self._filter_widgets]
            self._ctx.trade_url = self.url_builder(
                self._ctx,
                rows,
                self.chip_base.isChecked(),
                self.chip_match_all.isChecked(),
                self.chip_instant.isChecked(),
            )

    def _on_search_clicked(self) -> None:
        if not self._ctx:
            return
        self.search_live_btn.setEnabled(False)
        self.search_live_btn.setText(t("overlay.btn.searching"))
        self.status_banner.hide()
        rows = [fw.row for fw in self._filter_widgets]
        self.trade_search_requested.emit(
            self._ctx,
            rows,
            self.chip_base.isChecked(),
            self.chip_match_all.isChecked(),
            self.chip_instant.isChecked(),
        )

    def set_trade_result(self, result: TradeSearchResult) -> None:
        self._last_trade_result = result
        self.search_live_btn.setEnabled(True)
        self.search_live_btn.setText(t("overlay.btn.search_live"))
        if self._ctx:
            self._ctx.trade_url = result.trade_url

        if result.error:
            self._apply_status_banner_style("error")
            self.status_banner_lbl.setText(result.error)
            self.status_banner.show()
            self.listings_card.hide()
            self._resize_to_content()
            return

        if result.warning:
            self._apply_status_banner_style("warning")
            self.status_banner_lbl.setText(result.warning)
            self.status_banner.show()
        else:
            self.status_banner.hide()

        self._current_listings = list(result.listings)
        if result.median_exalted is not None:
            self.hero_caption_lbl.setText(
                t("overlay.live.cap", total=result.total, sellers=result.unique_seller_count)
            )
            self.hero_value_lbl.setText(f"~{format_exalted_full(result.median_exalted)}")
            min_txt = format_exalted(result.min_exalted)
            max_txt = format_exalted(result.max_exalted)
            div_txt = (
                format_divine(result.median_exalted / self._ctx.rates.exalted_per_divine)
                if (self._ctx and self._ctx.rates.exalted_per_divine > 0)
                else "—"
            )
            self.cross_pill.setText(
                t("overlay.live.cross", min=min_txt, div=div_txt, max=max_txt)
            )
            self._last_bo_text = format_b_o(result.suggested_exalted or result.median_exalted)
            self.copy_bo_btn.setText(self._compact_bo_btn_text())
            self.copy_bo_btn.show()

        self._row_hideout_buttons.clear()
        self._hide_item_preview()
        self.listings_table.setRowCount(len(result.listings))
        for r, lst in enumerate(result.listings):
            ex_item = QTableWidgetItem(format_exalted(lst.exalted_value))
            ex_item.setForeground(QColor("#F3CA63"))
            self.listings_table.setItem(r, 0, ex_item)

            orig_amt = int(lst.original_amount) if lst.original_amount == int(lst.original_amount) else lst.original_amount
            self.listings_table.setItem(r, 1, QTableWidgetItem(f"{orig_amt} {lst.original_currency}"))

            is_securable = lst.sale_type == "securable" or bool(lst.hideout_token)
            tip_txt = t("overlay.sale.instant") if is_securable else t("overlay.sale.whisper")
            tip_item = QTableWidgetItem(tip_txt)
            tip_item.setForeground(QColor("#3DDC84" if is_securable else "#AEB7CC"))
            self.listings_table.setItem(r, 2, tip_item)

            self.listings_table.setItem(r, 3, QTableWidgetItem(lst.age_text))
            self.listings_table.setItem(r, 4, QTableWidgetItem(lst.seller))
            self.listings_table.setCellWidget(r, 5, self._build_listing_actions_widget(r, lst))

        if result.listings:
            self.listings_card.show()
        else:
            self.listings_card.hide()

        self._refresh_grade_and_spotlight(median_exalted=result.median_exalted)
        if result.median_exalted is not None and result.median_exalted > 0 and self._ctx is not None:
            try:
                from ..alerts import classify_value_tier, play_value_chime

                tier = classify_value_tier(
                    result.median_exalted,
                    self._ctx.rates,
                    mid_ex=self._alerts_mid_ex,
                    high_div=self._alerts_high_div,
                )
            except ImportError:
                tier = 0
            if tier > 0:
                self._start_jackpot_pulse(tier)
                if not self._mute_retranslate_chime:
                    play_value_chime(tier, enabled=self._alerts_enabled)
            else:
                self._stop_jackpot_pulse()
        self._update_my_price_banner(result.median_exalted)
        self._resize_to_content()

    def _build_listing_actions_widget(self, row: int, lst: TradeListing) -> QWidget:
        wrap = QWidget()
        wrap.setStyleSheet("background:transparent;")
        wrap.setProperty("listing_row", row)
        wrap.setMouseTracking(True)
        wrap.installEventFilter(self)

        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(4)

        trade_btn = QPushButton(t("overlay.btn.row_trade"))
        trade_btn.setObjectName("RowTradeBtn")
        trade_btn.setFixedHeight(22)
        trade_btn.setToolTip(t("overlay.tip.row_trade"))
        trade_btn.setProperty("listing_row", row)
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
        ho_btn.setFixedHeight(22)
        ho_btn.setToolTip(ho_tip)
        ho_btn.setProperty("listing_row", row)
        ho_btn.setMouseTracking(True)
        ho_btn.installEventFilter(self)
        ho_btn.clicked.connect(lambda _=False, target=lst, b=ho_btn: self._on_listing_hideout_clicked(target, b))
        lay.addWidget(ho_btn)

        self._row_hideout_buttons.append((lst, ho_btn))
        return wrap

    def _apply_status_banner_style(self, kind: str) -> None:
        if kind == "success":
            obj, color = "SuccessBanner", "#6EE7A8"
        elif kind == "error":
            obj, color = "ErrorBanner", "#F48B8B"
        else:
            obj, color = "WarningBanner", "#F3CA63"
        self.status_banner.setObjectName(obj)
        self.status_banner.style().unpolish(self.status_banner)
        self.status_banner.style().polish(self.status_banner)
        self.status_banner_lbl.setStyleSheet(f"color:{color};background:transparent;font-size:11px;")

    def _on_listing_hideout_clicked(self, listing: TradeListing, _btn: QPushButton) -> None:
        self._apply_status_banner_style("warning")
        self.status_banner_lbl.setText(t("trade.action.sending", seller=listing.seller))
        self.status_banner.show()
        self._resize_to_content()
        self.hideout_travel_requested.emit(listing)

    def show_action_feedback(self, message: str, kind: str = "warning", listing: TradeListing | None = None) -> None:
        self._apply_status_banner_style(kind)
        self.status_banner_lbl.setText(message)
        self.status_banner.show()
        if listing is not None:
            for item_lst, btn in self._row_hideout_buttons:
                if item_lst is listing or (listing.listing_id and item_lst.listing_id == listing.listing_id):
                    if item_lst.continue_token:
                        btn.setText(t("overlay.btn.row_confirm"))
                    else:
                        is_sec = item_lst.sale_type == "securable" or bool(item_lst.hideout_token)
                        btn.setText(t("overlay.btn.row_hideout") if is_sec else t("overlay.btn.row_whisper"))
        self._resize_to_content()

    def _on_listing_cell_entered(self, row: int, _col: int) -> None:
        self._show_listing_preview(row)

    def _show_listing_preview(self, row: int) -> None:
        if not (0 <= row < len(self._current_listings)):
            self._hide_item_preview()
            return
        if self._preview_row == row and self._preview_popup.isVisible():
            return
        self._preview_row = row
        lst = self._current_listings[row]
        vp = self.listings_table.viewport()
        y_pos = self.listings_table.rowViewportPosition(row)
        row_h = self.listings_table.rowHeight(row) or 30
        global_y = vp.mapToGlobal(QPoint(0, y_pos)).y()
        anchor_rect = QRect(self.frameGeometry().left(), global_y, self.frameGeometry().width(), row_h)
        self._preview_popup.show_for_listing(lst, anchor_rect)

    def _hide_item_preview(self) -> None:
        self._preview_row = -1
        if hasattr(self, "_preview_popup"):
            self._preview_popup.hide_preview()

    def _hit_test_edges(self, pos: QPoint) -> int:
        r = self.rect()
        m = self._RESIZE_MARGIN
        edges = 0
        if pos.x() <= r.left() + m:
            edges |= self._EDGE_LEFT
        elif pos.x() >= r.right() - m:
            edges |= self._EDGE_RIGHT
        if pos.y() <= r.top() + m:
            edges |= self._EDGE_TOP
        elif pos.y() >= r.bottom() - m:
            edges |= self._EDGE_BOTTOM
        return edges

    def _cursor_for_edges(self, edges: int) -> Qt.CursorShape | None:
        if edges in (self._EDGE_LEFT | self._EDGE_TOP, self._EDGE_RIGHT | self._EDGE_BOTTOM):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in (self._EDGE_RIGHT | self._EDGE_TOP, self._EDGE_LEFT | self._EDGE_BOTTOM):
            return Qt.CursorShape.SizeBDiagCursor
        if edges in (self._EDGE_LEFT, self._EDGE_RIGHT):
            return Qt.CursorShape.SizeHorCursor
        if edges in (self._EDGE_TOP, self._EDGE_BOTTOM):
            return Qt.CursorShape.SizeVerCursor
        return None

    def _is_in_header_drag_zone(self, pos: QPoint) -> bool:
        if hasattr(self, "header_bar") and self.header_bar.isVisible():
            hdr_tl = self.header_bar.mapTo(self, QPoint(0, 0))
            hdr_rect = QRect(hdr_tl, self.header_bar.size()).adjusted(-2, -10, 2, 4)
            return hdr_rect.contains(pos)
        return pos.y() <= 72

    def _update_hover_cursor(self, pos: QPoint) -> None:
        shape = self._cursor_for_edges(self._hit_test_edges(pos))
        if shape is not None:
            self.setCursor(shape)
        elif self._is_in_header_drag_zone(pos):
            self.setCursor(Qt.CursorShape.SizeAllCursor)
        else:
            self.unsetCursor()

    def _begin_edge_resize(self, edges: int, global_pos: QPoint) -> None:
        self._hide_item_preview()
        self._resize_edges = edges
        self._is_user_resizing = True
        self._drag_offset = None
        self._resize_start_global = global_pos
        self._resize_start_geom = QRect(self.geometry())
        shape = self._cursor_for_edges(edges)
        if shape is not None:
            self.setCursor(shape)

    def _update_edge_resize(self, global_pos: QPoint) -> None:
        if not self._resize_edges:
            return
        max_w, max_h = self._screen_bounds(global_pos)
        g = self._resize_start_geom
        dx = global_pos.x() - self._resize_start_global.x()
        dy = global_pos.y() - self._resize_start_global.y()

        left = g.left()
        right = g.right()
        top = g.top()
        bottom = g.bottom()

        if self._resize_edges & self._EDGE_RIGHT:
            new_w = max(self._MIN_WIDTH, min(max_w, g.width() + dx))
            right = left + new_w - 1
        elif self._resize_edges & self._EDGE_LEFT:
            new_w = max(self._MIN_WIDTH, min(max_w, g.width() - dx))
            left = right - new_w + 1

        min_h = max(self._MIN_HEIGHT, self.minimumSizeHint().height())
        if self._resize_edges & self._EDGE_BOTTOM:
            new_h = max(min_h, min(max_h, g.height() + dy))
            bottom = top + new_h - 1
        elif self._resize_edges & self._EDGE_TOP:
            new_h = max(min_h, min(max_h, g.height() - dy))
            top = bottom - new_h + 1

        self.setGeometry(QRect(QPoint(left, top), QPoint(right, bottom)))

    def _end_edge_resize(self) -> None:
        if not self._resize_edges:
            return
        moved_origin = bool(self._resize_edges & (self._EDGE_LEFT | self._EDGE_TOP))
        self._resize_edges = 0
        self._record_current_section_prefs()
        if moved_origin:
            self._pref_pos = (int(self.x()), int(self.y()))
        self._is_user_resizing = False
        self._schedule_layout_save()
        self.unsetCursor()

    def event(self, event) -> bool:
        etype = event.type()
        if etype == QEvent.Type.HoverMove and self._resize_edges == 0 and self._drag_offset is None:
            self._update_hover_cursor(event.position().toPoint())
        elif etype == QEvent.Type.HoverLeave and self._resize_edges == 0:
            self.unsetCursor()
        return super().event(event)

    def eventFilter(self, watched, event) -> bool:
        etype = event.type()
        if watched is self.root:
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                win_pos = self.root.mapTo(self, event.position().toPoint())
                edges = self._hit_test_edges(win_pos)
                if edges != 0:
                    self._begin_edge_resize(edges, event.globalPosition().toPoint())
                    return True
            elif etype == QEvent.Type.MouseMove:
                if self._resize_edges != 0 and (event.buttons() & Qt.MouseButton.LeftButton):
                    self._update_edge_resize(event.globalPosition().toPoint())
                    return True
                if not (event.buttons() & Qt.MouseButton.LeftButton) and self._drag_offset is None:
                    win_pos = self.root.mapTo(self, event.position().toPoint())
                    self._update_hover_cursor(win_pos)
            elif etype == QEvent.Type.MouseButtonRelease and self._resize_edges != 0:
                self._end_edge_resize()
                return True
        elif watched is self.listings_table.viewport():
            if etype == QEvent.Type.MouseMove:
                idx = self.listings_table.indexAt(event.position().toPoint())
                if idx.isValid():
                    self._show_listing_preview(idx.row())
                else:
                    self._hide_item_preview()
            elif etype in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
                vp = self.listings_table.viewport()
                if not vp.rect().contains(vp.mapFromGlobal(QCursor.pos())):
                    self._hide_item_preview()
        elif watched is not None and watched.property("listing_row") is not None:
            if etype in (QEvent.Type.Enter, QEvent.Type.MouseMove):
                row_val = watched.property("listing_row")
                if isinstance(row_val, int):
                    self._show_listing_preview(row_val)
            elif etype == QEvent.Type.Leave:
                vp = self.listings_table.viewport()
                if not vp.rect().contains(vp.mapFromGlobal(QCursor.pos())):
                    self._hide_item_preview()
        return super().eventFilter(watched, event)

    def set_quick_results(self, quotes: list[EconomyQuote]) -> None:
        self._quick_results = list(quotes[:25])
        self.quick_table.setRowCount(len(self._quick_results))
        for r, q in enumerate(self._quick_results):
            self.quick_table.setItem(r, 0, QTableWidgetItem(q.name))
            self.quick_table.setItem(r, 1, QTableWidgetItem(category_label(q.category)))
            ex_item = QTableWidgetItem(format_exalted(q.exalted_value))
            ex_item.setForeground(QColor("#F3CA63"))
            self.quick_table.setItem(r, 2, ex_item)
            chg_txt = "—" if q.change_7d is None else f"{'+' if q.change_7d > 0 else ''}{q.change_7d:.1f}%"
            chg_item = QTableWidgetItem(chg_txt)
            if q.change_7d is not None:
                chg_item.setForeground(QColor("#3DDC84" if q.change_7d >= 0 else "#F46060"))
            self.quick_table.setItem(r, 3, chg_item)

    def _on_quick_row_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._quick_results):
            self.quick_item_selected.emit(self._quick_results[row])

    def _on_listing_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._current_listings):
            url = self._current_listings[row].seller_url
            if url:
                self.open_trade_url_requested.emit(url)

    def _compact_bo_btn_text(self) -> str:
        short = (
            self._last_bo_text
            .replace("~b/o ", "~")
            .replace(" exalted", " ex")
            .replace(" divine", " div")
            .replace(" chaos", " c")
        )
        self.copy_bo_btn.setToolTip(t("overlay.bo.tip", bo=self._last_bo_text))
        return t("overlay.bo.btn", short=short)

    def _copy_bo_note(self) -> None:
        QApplication.clipboard().setText(self._last_bo_text)
        self.copy_bo_btn.setText(t("overlay.bo.copied"))
        QTimer.singleShot(1400, lambda: self.copy_bo_btn.setText(self._compact_bo_btn_text()))

    def _emit_open_trade_url(self) -> None:
        if self._ctx and self._ctx.trade_url:
            self.open_trade_url_requested.emit(self._ctx.trade_url)

    def _emit_live_search(self) -> None:
        if self._ctx and self._ctx.trade_url:
            self.live_search_requested.emit(self._ctx.trade_url)

    def _emit_find_upgrade(self) -> None:
        if self._ctx and self._ctx.item:
            self.find_upgrade_requested.emit(self._ctx.item)

    def _emit_craft_advice(self) -> None:
        if self._ctx and self._ctx.item:
            self.craft_advice_requested.emit(self._ctx.item)

    def _handle_close(self) -> None:
        self._hide_item_preview()
        self.hide()
        self.closed_requested.emit()

    def show_near_cursor(self, cursor_pos: tuple[int, int] | None) -> None:
        self._hide_item_preview()
        self._resize_to_content()
        screen = QGuiApplication.primaryScreen()
        if self._pref_pos is not None:
            pt = QPoint(self._pref_pos[0], self._pref_pos[1])
            target_screen = QGuiApplication.screenAt(pt)
            if target_screen:
                screen = target_screen
        elif cursor_pos is not None:
            pt = QPoint(cursor_pos[0] + 18, cursor_pos[1] - 30)
            target_screen = QGuiApplication.screenAt(QPoint(cursor_pos[0], cursor_pos[1]))
            if target_screen:
                screen = target_screen
        else:
            geom = screen.availableGeometry() if screen else None
            pt = QPoint(
                (geom.center().x() - self.width() // 2) if geom else 200,
                (geom.center().y() - self.height() // 2) if geom else 120,
            )

        if screen:
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(pt.x(), avail.right() - self.width() - 8))
            y = max(avail.top() + 8, min(pt.y(), avail.bottom() - self.height() - 8))
            self.move(x, y)

        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._resize_to_content()

    def hideEvent(self, event) -> None:
        self._hide_item_preview()
        self._jackpot_pulse_timer.stop()
        self.flush_ui_layout()
        super().hideEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._position_corner_grip()
        if not self._restoring_layout and not self._syncing_geometry and (self.isVisible() or self._is_user_resizing):
            self._record_current_section_prefs()
            self._schedule_layout_save()

    def leaveEvent(self, event) -> None:
        self._hide_item_preview()
        if self._resize_edges == 0:
            self.unsetCursor()
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._handle_close()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            edges = self._hit_test_edges(pos)
            if edges != 0:
                self._begin_edge_resize(edges, event.globalPosition().toPoint())
                event.accept()
                return
            if self._is_in_header_drag_zone(pos):
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resize_edges != 0 and (event.buttons() & Qt.MouseButton.LeftButton):
            self._update_edge_resize(event.globalPosition().toPoint())
            event.accept()
            return
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        self._update_hover_cursor(event.position().toPoint())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._resize_edges != 0:
            self._end_edge_resize()
            event.accept()
            return
        if self._drag_offset is not None:
            self._drag_offset = None
            self._pref_pos = (int(self.x()), int(self.y()))
            self._schedule_layout_save()
        super().mouseReleaseEvent(event)
