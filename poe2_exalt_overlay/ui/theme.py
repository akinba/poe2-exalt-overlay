"""Koyu obsidian ve Exalted altın PoE 2 arayüz teması ve biçimlendiriciler."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDoubleSpinBox,
    QSpinBox,
    QStyle,
    QStyleOptionSpinBox,
    QWidget,
)

from ..models import CurrencyRates

RARITY_COLORS: dict[str, str] = {
    "Normal": "#D2D4DA",
    "Magic": "#7E8CFF",
    "Rare": "#FCE66D",
    "Unique": "#E57A35",
    "Currency": "#E6B84C",
    "Gem": "#28C7B7",
}


def rarity_color(rarity: str) -> str:
    return RARITY_COLORS.get(rarity, "#E6B84C")


def format_exalted(value: float | None) -> str:
    if value is None or value <= 0:
        return "—"
    if value >= 1000:
        return f"{value:,.0f} Ex"
    if value >= 100:
        return f"{value:.1f} Ex"
    if value >= 10:
        return f"{value:.1f} Ex"
    if value >= 1:
        return f"{value:.2f} Ex"
    return f"{value:.3f} Ex"


def format_exalted_full(value: float | None) -> str:
    if value is None or value <= 0:
        return "—"
    if value >= 1000:
        return f"{value:,.0f} Exalted"
    if value >= 10:
        return f"{value:.1f} Exalted"
    if value >= 1:
        return f"{value:.2f} Exalted"
    return f"{value:.3f} Exalted"


def format_divine(value: float | None) -> str:
    if value is None or value <= 0:
        return "—"
    if value >= 10:
        return f"{value:.1f} Div"
    if value >= 0.1:
        return f"{value:.2f} Div"
    return f"{value:.3f} Div"


def format_b_o(exalted_val: float, rates: CurrencyRates | None = None) -> str:
    if exalted_val <= 0:
        return "~b/o 1 exalted"
    if exalted_val >= 10:
        rounded = int(round(exalted_val))
        return f"~b/o {rounded} exalted"
    if exalted_val >= 1:
        rounded = round(exalted_val, 1)
        if rounded == int(rounded):
            return f"~b/o {int(rounded)} exalted"
        return f"~b/o {rounded} exalted"
    return "~b/o 1 exalted"


def create_exalt_icon(size: int = 64) -> QIcon:
    """Harici görsel dosyası gerektirmeyen altın Exalted amblemi üretir."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Dış koyu madalyon
    bg_grad = QLinearGradient(0, 0, size, size)
    bg_grad.setColorAt(0.0, QColor("#1E2331"))
    bg_grad.setColorAt(1.0, QColor("#0C0E14"))
    painter.setBrush(bg_grad)
    painter.setPen(QPen(QColor("#E6B84C"), max(2.0, size * 0.05)))
    pad = size * 0.08
    painter.drawEllipse(int(pad), int(pad), int(size - 2 * pad), int(size - 2 * pad))

    # İç altın elmas / Exalted yüzü motifi
    c = size / 2.0
    r = size * 0.28
    gold_grad = QLinearGradient(c - r, c - r, c + r, c + r)
    gold_grad.setColorAt(0.0, QColor("#FFE394"))
    gold_grad.setColorAt(0.55, QColor("#E6B84C"))
    gold_grad.setColorAt(1.0, QColor("#9C7221"))
    painter.setBrush(gold_grad)
    painter.setPen(QPen(QColor("#FFF0BF"), max(1.0, size * 0.02)))

    poly = QPolygonF([
        QPointF(c, c - r),
        QPointF(c + r * 0.88, c),
        QPointF(c, c + r),
        QPointF(c - r * 0.88, c),
    ])
    painter.drawPolygon(poly)

    # Merkez vurgu noktası
    painter.setBrush(QColor("#141822"))
    painter.setPen(Qt.PenStyle.NoPen)
    ir = r * 0.28
    painter.drawEllipse(QPointF(c, c), ir, ir)

    painter.end()
    return QIcon(pm)


def _paint_stepper_buttons(widget: QAbstractSpinBox) -> None:
    """SpinBox sağında PoE 2 tarzı net eksi (−) ve artı (+) butonlarını çizer."""
    if widget.buttonSymbols() == QAbstractSpinBox.ButtonSymbols.NoButtons:
        return
    opt = QStyleOptionSpinBox()
    widget.initStyleOption(opt)
    style = widget.style()
    down_rect = style.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, QStyle.SubControl.SC_SpinBoxDown, widget)
    up_rect = style.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt, QStyle.SubControl.SC_SpinBoxUp, widget)

    painter = QPainter(widget)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        specs = (
            (down_rect, QStyle.SubControl.SC_SpinBoxDown, QAbstractSpinBox.StepEnabledFlag.StepDownEnabled, False),
            (up_rect, QStyle.SubControl.SC_SpinBoxUp, QAbstractSpinBox.StepEnabledFlag.StepUpEnabled, True),
        )
        for rect, subctrl, step_flag, is_plus in specs:
            if not rect.isValid() or rect.width() < 6 or rect.height() < 6:
                continue
            enabled = widget.isEnabled() and bool(opt.stepEnabled & step_flag)
            is_active = bool(opt.activeSubControls & subctrl)
            sunken = enabled and is_active and bool(opt.state & QStyle.StateFlag.State_Sunken)
            hovered = enabled and is_active and bool(opt.state & QStyle.StateFlag.State_MouseOver)

            if not enabled:
                fill_hex, border_hex, glyph_hex = "#121620", "#242B3C", "#4D566C"
            elif sunken:
                fill_hex, border_hex, glyph_hex = "#141822", "#F3CA63", "#FFF2C2"
            elif hovered:
                fill_hex, border_hex, glyph_hex = "#2D2516", "#D4A43C", "#FFE69A"
            else:
                fill_hex, border_hex, glyph_hex = "#1D2333", "#384460", "#E8C872"

            box = QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setBrush(QColor(fill_hex))
            painter.setPen(QPen(QColor(border_hex), 1.0))
            painter.drawRoundedRect(box, 3.5, 3.5)

            cx = box.center().x()
            cy = box.center().y()
            half = max(2.8, min(box.width(), box.height()) * 0.24)
            glyph_pen = QPen(QColor(glyph_hex), 1.8)
            glyph_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(glyph_pen)
            painter.drawLine(QPointF(cx - half, cy), QPointF(cx + half, cy))
            if is_plus:
                painter.drawLine(QPointF(cx, cy - half), QPointF(cx, cy + half))
    finally:
        painter.end()


class DarkSpinBox(QSpinBox):
    """Koyu temada net görünür side-by-side (− / +) butonlu QSpinBox."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StepperSpin")
        self.setMouseTracking(True)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        _paint_stepper_buttons(self)


class DarkDoubleSpinBox(QDoubleSpinBox):
    """Koyu temada net görünür side-by-side (− / +) butonlu QDoubleSpinBox."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("StepperSpin")
        self.setMouseTracking(True)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        _paint_stepper_buttons(self)


DARK_QSS = """
QWidget {
    background-color: #0E1016;
    color: #E7EAF2;
    font-family: "Segoe UI", "Microsoft YaHei UI", "Noto Sans CJK SC", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 12px;
}

QFrame#OverlayRoot {
    background-color: #10131B;
    border: 1px solid #5F4A20;
    border-radius: 10px;
}

QFrame#HeroCard, QFrame#SurfaceCard {
    background-color: #161B26;
    border: 1px solid #2A3142;
    border-radius: 8px;
}

QFrame#GoldCard {
    background-color: #181D29;
    border: 1px solid #6E5623;
    border-radius: 8px;
}

QFrame#WarningBanner {
    background-color: #2A2013;
    border: 1px solid #916A28;
    border-radius: 6px;
}

QFrame#WarningBanner QLabel {
    color: #F3CA63;
    background: transparent;
}

QFrame#ErrorBanner {
    background-color: #2A1518;
    border: 1px solid #8A353D;
    border-radius: 6px;
}

QFrame#ErrorBanner QLabel {
    color: #F48B8B;
    background: transparent;
}

QLabel#MutedLabel {
    color: #8E97AD;
    background: transparent;
}

QLabel#GoldHeroValue {
    color: #F3CA63;
    font-size: 24px;
    font-weight: 700;
    background: transparent;
}

QLabel#BadgePill {
    background-color: #202636;
    border: 1px solid #303950;
    border-radius: 4px;
    padding: 3px 8px;
    color: #CFD6E6;
    font-size: 11px;
}

QLabel#GoldPill {
    background-color: #2A2313;
    border: 1px solid #755B24;
    border-radius: 4px;
    padding: 3px 8px;
    color: #F3CA63;
    font-weight: 600;
    font-size: 11px;
}

QPushButton {
    background-color: #1E2433;
    border: 1px solid #323B52;
    border-radius: 6px;
    padding: 6px 12px;
    color: #E7EAF2;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #272F42;
    border-color: #556386;
}

QPushButton:pressed {
    background-color: #171C28;
}

QPushButton#GoldButton {
    background-color: #B98B2E;
    border: 1px solid #E6B84C;
    color: #0C0E14;
    font-weight: 700;
}

QPushButton#GoldButton:hover {
    background-color: #D4A43C;
}

QPushButton#GoldButton:disabled {
    background-color: #4A3B1E;
    border-color: #5B4824;
    color: #8E846C;
}

QPushButton#ChipButton {
    background-color: #191F2C;
    border: 1px solid #2F384E;
    border-radius: 12px;
    padding: 4px 14px;
    font-size: 11px;
    font-weight: 600;
    color: #AEB7CC;
}

QPushButton#ChipButton:focus {
    border-color: #C89B3C;
}

QPushButton#ChipButton:checked {
    background-color: #2E2514;
    border-color: #C89B3C;
    color: #F5CF76;
    font-weight: 600;
}

QPushButton#IconCloseBtn {
    background-color: transparent;
    border: none;
    color: #8E97AD;
    font-size: 14px;
    font-weight: 700;
    padding: 2px 6px;
}

QPushButton#IconCloseBtn:hover {
    color: #F46060;
    background-color: #251B21;
    border-radius: 4px;
}

QPushButton#IconActionBtn {
    background-color: transparent;
    border: 1px solid transparent;
    color: #8E97AD;
    font-size: 13px;
    font-weight: 700;
    padding: 1px 5px;
    border-radius: 4px;
}

QPushButton#IconActionBtn:hover {
    color: #F3CA63;
    background-color: #222838;
    border-color: #5F4A20;
}

QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QPlainTextEdit {
    background-color: #141822;
    border: 1px solid #2D3548;
    border-radius: 5px;
    padding: 4px 7px;
    color: #E7EAF2;
    selection-background-color: #C89B3C;
    selection-color: #0E1016;
}

QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #C89B3C;
}

QSpinBox#StepperSpin, QDoubleSpinBox#StepperSpin {
    padding: 4px 46px 4px 7px;
}

QSpinBox#StepperSpin::down-button, QDoubleSpinBox#StepperSpin::down-button {
    subcontrol-origin: border;
    subcontrol-position: center right;
    right: 23px;
    width: 20px;
    height: 22px;
    border: none;
    background: transparent;
}

QSpinBox#StepperSpin::up-button, QDoubleSpinBox#StepperSpin::up-button {
    subcontrol-origin: border;
    subcontrol-position: center right;
    right: 2px;
    width: 20px;
    height: 22px;
    border: none;
    background: transparent;
}

QSpinBox#StepperSpin::up-arrow, QSpinBox#StepperSpin::down-arrow,
QDoubleSpinBox#StepperSpin::up-arrow, QDoubleSpinBox#StepperSpin::down-arrow {
    image: none;
    width: 0px;
    height: 0px;
}

QCheckBox {
    spacing: 6px;
    background: transparent;
}

QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid #485370;
    background-color: #131721;
}

QCheckBox::indicator:hover {
    border-color: #C89B3C;
}

QCheckBox::indicator:checked {
    background-color: #D4A43C;
    border-color: #F3CA63;
}

QCheckBox::indicator:disabled {
    background-color: #10131B;
    border-color: #252C3D;
}

QScrollArea {
    border: none;
    background: transparent;
}

QScrollBar:vertical {
    background: #11151E;
    width: 8px;
    border-radius: 4px;
}

QScrollBar::handle:vertical {
    background: #303950;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    background: #11151E;
    height: 8px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal {
    background: #303950;
    border-radius: 4px;
    min-width: 24px;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

QTableWidget {
    background-color: #121620;
    alternate-background-color: #161B27;
    border: 1px solid #272E40;
    border-radius: 6px;
    gridline-color: #202636;
    selection-background-color: #2D2618;
    selection-color: #F5CF76;
}

QHeaderView::section {
    background-color: #191E2B;
    color: #9DA7BE;
    border: none;
    border-right: 1px solid #262E42;
    border-bottom: 1px solid #2D3548;
    padding: 5px 8px;
    font-weight: 600;
    font-size: 11px;
}

QSplitter::handle {
    background-color: #1C2232;
    border-radius: 2px;
}

QSplitter::handle:horizontal {
    width: 6px;
    margin: 2px 1px;
}

QSplitter::handle:vertical {
    height: 6px;
    margin: 1px 2px;
}

QSplitter::handle:hover {
    background-color: #C89B3C;
}

QSplitter#OverlaySplitter::handle:vertical {
    height: 8px;
    margin: 2px 36px;
    background-color: #252C3E;
    border: 1px solid #35405A;
    border-radius: 4px;
}

QSplitter#OverlaySplitter::handle:vertical:hover {
    background-color: #C89B3C;
    border-color: #F3CA63;
}

QTabWidget::pane {
    border: 1px solid #262D3E;
    border-radius: 6px;
    background-color: #10131B;
}

QTabBar::tab {
    background-color: #161B26;
    color: #939DB5;
    border: 1px solid #262D3E;
    border-bottom: none;
    padding: 7px 14px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 3px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #1E2434;
    color: #F3CA63;
    border-color: #6E5623;
}

QFrame#SuccessBanner {
    background-color: #12281D;
    border: 1px solid #2E8B57;
    border-radius: 6px;
}

QFrame#SuccessBanner QLabel {
    color: #6EE7A8;
    background: transparent;
}

QPushButton#RowTradeBtn {
    background-color: #1C2333;
    border: 1px solid #35425E;
    border-radius: 4px;
    padding: 2px 6px;
    color: #C7D4EE;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#RowTradeBtn:hover {
    background-color: #252E42;
    border-color: #C89B3C;
    color: #F5CF76;
}

QPushButton#RowHideoutBtn {
    background-color: #132C20;
    border: 1px solid #2F8A5B;
    border-radius: 4px;
    padding: 2px 6px;
    color: #6EE7A8;
    font-size: 11px;
    font-weight: 700;
}

QPushButton#RowHideoutBtn:hover {
    background-color: #1A3B2B;
    border-color: #3DDC84;
    color: #B4F8D2;
}

QPushButton#RowHideoutBtn:disabled {
    background-color: #151C1B;
    border-color: #283532;
    color: #5E736D;
}

QPushButton#RowWhisperBtn {
    background-color: #262113;
    border: 1px solid #7A5F26;
    border-radius: 4px;
    padding: 2px 6px;
    color: #F3CA63;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#RowWhisperBtn:hover {
    background-color: #332B18;
    border-color: #C89B3C;
    color: #FFE49E;
}

/* === 4. Ekipman Paperdoll & Çift Mod Affix Arama Stüdyosu === */
QFrame#ModeSwitchFrame {
    background-color: #090C12;
    border: 1px solid #2A3244;
    border-radius: 5px;
}

QPushButton#ModeTabBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 4px 14px;
    color: #8D96A8;
    font-size: 12px;
    font-weight: 700;
}

QPushButton#ModeTabBtn:hover {
    color: #E2E7F0;
    background-color: #161C28;
}

QPushButton#ModeTabBtn:checked {
    background-color: #2B2314;
    border: 1px solid #C89B3C;
    color: #F6DC93;
    font-weight: 700;
}

QPushButton#MiniViewBtn {
    background-color: #101520;
    border: 1px solid #283145;
    border-radius: 4px;
    padding: 2px 8px;
    color: #8D96A8;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#MiniViewBtn:checked {
    background-color: #262014;
    border-color: #B88D38;
    color: #F2D37D;
}

QPushButton#PaperdollExtraChip {
    background-color: #0E131D;
    border: 1px solid #283145;
    border-radius: 4px;
    padding: 4px 8px;
    color: #B8C2D4;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#PaperdollExtraChip:hover {
    border-color: #7082A8;
    background-color: #151C2A;
    color: #ECEFF5;
}

QPushButton#PaperdollExtraChip[active="true"] {
    background-color: #282012;
    border-color: #D7BE7A;
    color: #F5DF98;
}

QFrame#FilterStudioCard {
    background-color: #0D111A;
    border: 1px solid #232B3B;
    border-radius: 5px;
}

QPushButton#QuickStatChip {
    background-color: #121723;
    border: 1px solid #2A344B;
    border-radius: 4px;
    padding: 2px 8px;
    color: #B6C2D9;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#QuickStatChip:hover {
    background-color: #252014;
    border-color: #C89B3C;
    color: #F5DC92;
}

QPushButton#GoldOutlineBtn {
    background-color: #181D29;
    border: 1px solid #967736;
    border-radius: 4px;
    padding: 4px 10px;
    color: #EBD18A;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#GoldOutlineBtn:hover {
    background-color: #2A2315;
    border-color: #DFBA5C;
    color: #FFF0BE;
}

QLineEdit#FilterBoundEdit {
    background-color: #090C12;
    border: 1px solid #2A3244;
    border-radius: 4px;
    padding: 2px 5px;
    color: #ECE6D8;
    font-size: 11px;
    font-weight: 600;
}

QLineEdit#FilterBoundEdit:focus {
    border-color: #C89B3C;
}

/* === Faz 1: Grade Pills, Verdict Pills, Jackpot Glow, Waystone Badges & Quick Replies === */
QLabel#GradePillS {
    background-color: #2E2410;
    border: 1px solid #F3CA63;
    border-radius: 4px;
    padding: 2px 7px;
    color: #FBE18D;
    font-size: 11px;
    font-weight: 700;
}

QLabel#GradePillA {
    background-color: #112A20;
    border: 1px solid #3DDC84;
    border-radius: 4px;
    padding: 2px 7px;
    color: #7CF0B0;
    font-size: 11px;
    font-weight: 700;
}

QLabel#GradePillB {
    background-color: #132136;
    border: 1px solid #60A5FA;
    border-radius: 4px;
    padding: 2px 7px;
    color: #93C5FD;
    font-size: 11px;
    font-weight: 700;
}

QLabel#GradePillC {
    background-color: #1E2433;
    border: 1px solid #475569;
    border-radius: 4px;
    padding: 2px 7px;
    color: #CBD5E1;
    font-size: 11px;
    font-weight: 600;
}

QLabel#GradePillTrash {
    background-color: #191B22;
    border: 1px solid #374151;
    border-radius: 4px;
    padding: 2px 7px;
    color: #9CA3AF;
    font-size: 11px;
    font-weight: 600;
}

QLabel#VerdictPillKeep {
    background-color: #112A20;
    border: 1px solid #2E8B57;
    border-radius: 4px;
    padding: 2px 7px;
    color: #7CF0B0;
    font-size: 11px;
    font-weight: 700;
}

QLabel#VerdictPillSell {
    background-color: #2C2311;
    border: 1px solid #C89B3C;
    border-radius: 4px;
    padding: 2px 7px;
    color: #FBE18D;
    font-size: 11px;
    font-weight: 700;
}

QLabel#VerdictPillCraft {
    background-color: #1A1A36;
    border: 1px solid #818CF8;
    border-radius: 4px;
    padding: 2px 7px;
    color: #C7D2FE;
    font-size: 11px;
    font-weight: 700;
}

QLabel#VerdictPillDisenchant {
    background-color: #29181A;
    border: 1px solid #914149;
    border-radius: 4px;
    padding: 2px 7px;
    color: #FCA5A5;
    font-size: 11px;
    font-weight: 600;
}

QFrame#HeroCard[jackpotTier="1"] {
    border: 1px solid #C89B3C;
    background-color: #1D1B17;
}

QFrame#HeroCard[jackpotTier="2"] {
    border: 2px solid #F3CA63;
    background-color: #262012;
}

QLabel#WsBadgeCritical {
    background-color: #2E1518;
    border: 1px solid #F46060;
    border-radius: 4px;
    padding: 1px 6px;
    color: #FCA5A5;
    font-size: 10px;
    font-weight: 700;
}

QLabel#WsBadgeDanger {
    background-color: #2C1C10;
    border: 1px solid #F39C4F;
    border-radius: 4px;
    padding: 1px 6px;
    color: #FDBA74;
    font-size: 10px;
    font-weight: 700;
}

QLabel#WsBadgeWarn {
    background-color: #2B2510;
    border: 1px solid #C89B3C;
    border-radius: 4px;
    padding: 1px 6px;
    color: #FDE047;
    font-size: 10px;
    font-weight: 600;
}

QLabel#WsBadgeGood {
    background-color: #10281E;
    border: 1px solid #3DDC84;
    border-radius: 4px;
    padding: 1px 6px;
    color: #7CF0B0;
    font-size: 10px;
    font-weight: 700;
}

QPushButton#QuickReplyChip {
    background-color: #182030;
    border: 1px solid #35425E;
    border-radius: 4px;
    padding: 2px 7px;
    color: #DCE5F5;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#QuickReplyChip:hover {
    background-color: #282315;
    border-color: #E6B84C;
    color: #FBE18D;
}

QPushButton#DashLiveAlertBtn[alertState="active"] {
    background-color: #10241B;
    border: 1px solid #2D6E52;
    border-radius: 5px;
    color: #6EE7A8;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 9px;
}

QPushButton#DashLiveAlertBtn[alertState="unread"],
QPushButton#GoldOutlineBtn[alertState="unread"] {
    background-color: #7A2E0E;
    border: 1px solid #FF9F1C;
    border-radius: 5px;
    color: #FFE9A8;
    font-size: 11px;
    font-weight: 800;
    padding: 2px 10px;
}

QPushButton#DashLiveAlertBtn[alertState="unread"][alertPulse="on"],
QPushButton#GoldOutlineBtn[alertState="unread"][alertPulse="on"] {
    background-color: #FF8C1A;
    border: 1px solid #FFF5C0;
    color: #140A02;
    font-weight: 800;
}

QPushButton#DashLiveAlertBtn[alertState="unread"]:hover,
QPushButton#GoldOutlineBtn[alertState="unread"]:hover {
    background-color: #C75214;
    border-color: #FFFFFF;
    color: #FFFFFF;
}
"""
