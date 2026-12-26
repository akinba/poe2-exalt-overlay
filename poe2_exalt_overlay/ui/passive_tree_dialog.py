"""PoE 2 etkileşimli görsel Pasif Yetenek Ağacı Anoint (Allocates #) seçici penceresi."""

from __future__ import annotations

import math
from typing import Iterable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..i18n import get_language, t
from ..notable_passives import (
    NotablePassive,
    all_notables,
    format_notable_tooltip,
    get_notable_by_id,
)
from ..passive_tree_map import (
    PassiveTreeMap,
    TreeClassRegion,
    TreeNode,
    classify_notable_categories,
    find_nearest_node,
    load_passive_tree_map,
    region_for_point,
)
from .theme import DARK_QSS

# 13 Liquid Emotion (Distilled) yağı için koyu tema uyumlu renk paleti
_OIL_COLORS: dict[str, tuple[str, str, str]] = {
    "Ire": ("#F5A3A3", "#36191D", "#8F3B45"),
    "Guilt": ("#BFC7D9", "#202533", "#58637E"),
    "Greed": ("#F5D276", "#332712", "#9A742B"),
    "Paranoia": ("#D2B8FF", "#271C3B", "#6B4DA3"),
    "Envy": ("#7CE8A8", "#122E21", "#2F8058"),
    "Disgust": ("#C7E27B", "#263013", "#6D8A2F"),
    "Despair": ("#93B6FF", "#16233D", "#3B62A8"),
    "Fear": ("#F2B3D5", "#351A2A", "#8C426D"),
    "Suffering": ("#FF9B7A", "#381D16", "#9C4A33"),
    "Isolation": ("#8EEBFF", "#112D36", "#2E7B8F"),
    "Contempt": ("#FFD180", "#352613", "#9C6E2E"),
    "Melancholy": ("#B5C4FF", "#1D2440", "#5568B0"),
    "Ferocity": ("#FF8C94", "#3B171B", "#A63743"),
}

_ATTR_REGION_SHORT: dict[str, str] = {
    "int": "INT",
    "dex_int": "DEX/INT",
    "dex": "DEX",
    "str_dex": "STR/DEX",
    "str": "STR",
    "str_int": "STR/INT",
}

_CATEGORY_KEYS: tuple[str, ...] = ("all", "spirit", "elem", "crit", "def", "util")


def _oil_style(oil_name: str) -> tuple[str, str, str]:
    return _OIL_COLORS.get(oil_name, ("#E2B8FF", "#261A33", "#8E56B8"))


def _tr_lower(text: str) -> str:
    return (
        str(text or "")
        .replace("İ", "i")
        .replace("I", "ı")
        .lower()
    )


def _display_notable_name(nb: NotablePassive, lang: str) -> str:
    if lang == "tr" and nb.tr_name and nb.tr_name.lower() != nb.name.lower():
        return f"{nb.name} ({nb.tr_name})"
    return nb.name


def _region_label_text(reg: TreeClassRegion) -> str:
    attr_short = _ATTR_REGION_SHORT.get(reg.attr, reg.attr.upper())
    cls_str = " / ".join(reg.classes[:2]) if reg.classes else attr_short
    return f"{attr_short} · {cls_str}"


class PassiveTreeCanvas(QWidget):
    """QPainterPath önbellekli, pan/zoom destekli PoE 2 pasif ağaç çizim tuvali."""

    notable_selected = Signal(int)
    notable_activated = Signal(int)
    node_hovered = Signal(object)  # int | None
    zoom_changed = Signal(float)

    MIN_ZOOM = 0.022
    MAX_ZOOM = 0.55

    def __init__(
        self,
        tree_map: PassiveTreeMap,
        notables_by_id: dict[int, NotablePassive],
        *,
        preselect_ids: set[int] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._map = tree_map
        self._notables_by_id = notables_by_id
        self._preselect_ids: set[int] = set(preselect_ids or ())
        self._matched_ids: set[int] = set(tree_map.anointable_ids)
        self._filter_active = False
        self._selected_id: int | None = None
        self._hovered_id: int | None = None

        self._cam_x = 0.0
        self._cam_y = 0.0
        self._zoom = 0.032
        self._panning = False
        self._did_drag = False
        self._press_pos = QPointF()
        self._last_pos = QPointF()
        self._fitted_once = False

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.WheelFocus)
        self.setMinimumSize(460, 420)
        self.setStyleSheet("background-color: #090C13;")

        # Statik geometri katmanlarını ağaç koordinatlarında tek seferde oluştur.
        self._edges_path = QPainterPath()
        self._small_path = QPainterPath()
        self._non_anoint_path = QPainterPath()
        self._sockets_path = QPainterPath()
        self._keystones_path = QPainterPath()
        self._anoint_nodes: list[TreeNode] = []
        self._class_nodes: list[TreeNode] = []
        self._build_cached_paths()

    def _build_cached_paths(self) -> None:
        nodes = self._map.nodes
        radii = self._map.orbit_radii

        for edge in self._map.edges:
            n1 = nodes.get(edge.src_id)
            n2 = nodes.get(edge.dst_id)
            if n1 is None or n2 is None:
                continue
            x1, y1 = float(n1.x), float(n1.y)
            x2, y2 = float(n2.x), float(n2.y)
            c_orb = edge.orbit
            abs_orb = abs(c_orb)
            if c_orb != 0 and 0 < abs_orb < len(radii) and radii[abs_orb] > 0:
                r = float(radii[abs_orb])
                dx = x2 - x1
                dy = y2 - y1
                dist = math.hypot(dx, dy)
                if 1e-3 < dist < 2.0 * r - 1e-3:
                    perp = math.sqrt(max(0.0, r * r - (dist * dist) / 4.0))
                    if c_orb < 0:
                        perp = -perp
                    cx = x1 + dx / 2.0 + perp * (dy / dist)
                    cy = y1 + dy / 2.0 - perp * (dx / dist)
                    a1 = math.degrees(math.atan2(-(y1 - cy), x1 - cx))
                    a2 = math.degrees(math.atan2(-(y2 - cy), x2 - cx))
                    span = (a2 - a1) % 360.0
                    if span > 180.0:
                        span -= 360.0
                    self._edges_path.moveTo(x1, y1)
                    self._edges_path.arcTo(QRectF(cx - r, cy - r, 2.0 * r, 2.0 * r), a1, span)
                    continue
            self._edges_path.moveTo(x1, y1)
            self._edges_path.lineTo(x2, y2)

        for nd in nodes.values():
            fx, fy = float(nd.x), float(nd.y)
            if nd.kind == "a":
                self._anoint_nodes.append(nd)
            elif nd.kind == "c":
                self._class_nodes.append(nd)
            elif nd.kind == "k":
                # Sekizgen keystone silueti
                r = 62.0
                poly = QPainterPath()
                for i in range(8):
                    ang = math.radians(22.5 + i * 45.0)
                    px = fx + r * math.cos(ang)
                    py = fy + r * math.sin(ang)
                    if i == 0:
                        poly.moveTo(px, py)
                    else:
                        poly.lineTo(px, py)
                poly.closeSubpath()
                self._keystones_path.addPath(poly)
            elif nd.kind == "j":
                r = 42.0
                poly = QPainterPath()
                poly.moveTo(fx, fy - r)
                poly.lineTo(fx + r, fy)
                poly.lineTo(fx, fy + r)
                poly.lineTo(fx - r, fy)
                poly.closeSubpath()
                self._sockets_path.addPath(poly)
            elif nd.kind == "n":
                self._non_anoint_path.addEllipse(QPointF(fx, fy), 32.0, 32.0)
            else:
                self._small_path.addEllipse(QPointF(fx, fy), 18.0, 18.0)

    # --- Kamera / Durum ---

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def camera_pos(self) -> tuple[float, float]:
        return (self._cam_x, self._cam_y)

    @property
    def selected_node_id(self) -> int | None:
        return self._selected_id

    @property
    def hovered_node_id(self) -> int | None:
        return self._hovered_id

    def set_filter_state(self, matched_ids: Iterable[int], *, filter_active: bool) -> None:
        self._matched_ids = set(matched_ids)
        self._filter_active = bool(filter_active)
        self.update()

    def set_selected_node(self, node_id: int | None) -> None:
        self._selected_id = node_id
        self.update()

    def set_preselect_ids(self, preselect_ids: Iterable[int]) -> None:
        self._preselect_ids = set(preselect_ids)
        self.update()

    def fit_all(self) -> None:
        min_x, min_y, max_x, max_y = self._map.bounds
        span_x = max(1000.0, float(max_x - min_x)) * 1.10
        span_y = max(1000.0, float(max_y - min_y)) * 1.10
        w = max(200.0, float(self.width()))
        h = max(200.0, float(self.height()))
        self._cam_x = (min_x + max_x) / 2.0
        self._cam_y = (min_y + max_y) / 2.0
        self._zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, min(w / span_x, h / span_y)))
        self._fitted_once = True
        self.zoom_changed.emit(self._zoom)
        self.update()

    def zoom_by(self, factor: float) -> None:
        new_zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, self._zoom * factor))
        if abs(new_zoom - self._zoom) > 1e-6:
            self._zoom = new_zoom
            self.zoom_changed.emit(self._zoom)
            self.update()

    def focus_point(self, x: float, y: float, zoom: float | None = None) -> None:
        self._cam_x = float(x)
        self._cam_y = float(y)
        if zoom is not None:
            self._zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, float(zoom)))
            self.zoom_changed.emit(self._zoom)
        self._fitted_once = True
        self.update()

    def focus_node(self, node_id: int, target_zoom: float = 0.17) -> bool:
        nd = self._map.nodes.get(node_id)
        if nd is None:
            return False
        self.focus_point(nd.x, nd.y, zoom=max(self._zoom, target_zoom))
        return True

    def screen_to_world(self, sx: float, sy: float) -> tuple[float, float]:
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        return (
            self._cam_x + (sx - cx) / self._zoom,
            self._cam_y + (sy - cy) / self._zoom,
        )

    def world_to_screen(self, wx: float, wy: float) -> QPointF:
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        return QPointF(
            cx + (wx - self._cam_x) * self._zoom,
            cy + (wy - self._cam_y) * self._zoom,
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._fitted_once:
            self.fit_all()

    # --- Fare / Klavye ---

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        pos = event.position()
        wx_before, wy_before = self.screen_to_world(pos.x(), pos.y())
        steps = delta / 120.0
        factor = 1.18 ** steps
        new_zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, self._zoom * factor))
        self._zoom = new_zoom
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        self._cam_x = wx_before - (pos.x() - cx) / self._zoom
        self._cam_y = wy_before - (pos.y() - cy) / self._zoom
        self.zoom_changed.emit(self._zoom)
        self.update()
        event.accept()

    def _hit_test(self, sx: float, sy: float) -> TreeNode | None:
        wx, wy = self.screen_to_world(sx, sy)
        hit_r = max(14.0 / self._zoom, 65.0)
        return find_nearest_node(self._map, wx, wy, max_dist=hit_r, allowed_kinds=("a", "k"))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self._panning = True
            self._did_drag = False
            self._press_pos = event.position()
            self._last_pos = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._panning:
            dx = pos.x() - self._last_pos.x()
            dy = pos.y() - self._last_pos.y()
            if math.hypot(pos.x() - self._press_pos.x(), pos.y() - self._press_pos.y()) >= 5.0:
                self._did_drag = True
            self._cam_x -= dx / self._zoom
            self._cam_y -= dy / self._zoom
            self._last_pos = pos
            self.update()
            event.accept()
            return

        hit = self._hit_test(pos.x(), pos.y())
        new_hover = hit.node_id if hit is not None else None
        if new_hover != self._hovered_id:
            self._hovered_id = new_hover
            self.node_hovered.emit(new_hover)
            self.update()
        if hit is not None and hit.kind == "a":
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning and event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self._panning = False
            was_drag = self._did_drag
            self._did_drag = False
            pos = event.position()
            hit = self._hit_test(pos.x(), pos.y())
            if not was_drag and event.button() == Qt.MouseButton.LeftButton and hit is not None and hit.kind == "a":
                self._selected_id = hit.node_id
                self.notable_selected.emit(hit.node_id)
                self.update()
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if hit is not None and hit.kind == "a"
                else Qt.CursorShape.OpenHandCursor
            )
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit_test(event.position().x(), event.position().y())
            if hit is not None and hit.kind == "a":
                self._selected_id = hit.node_id
                self.notable_selected.emit(hit.node_id)
                self.notable_activated.emit(hit.node_id)
                self.update()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    # --- Çizim ---

    def paintEvent(self, _event) -> None:
        w = float(self.width())
        h = float(self.height())
        if w <= 1 or h <= 1:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 1) Koyu kozmik radyal arka plan
        grad = QRadialGradient(w * 0.5, h * 0.5, max(w, h) * 0.65)
        grad.setColorAt(0.0, QColor("#141B2B"))
        grad.setColorAt(0.55, QColor("#0C101A"))
        grad.setColorAt(1.0, QColor("#070A10"))
        painter.fillRect(self.rect(), QBrush(grad))

        # 2) Dünya koordinatları katmanı
        painter.save()
        painter.translate(w / 2.0, h / 2.0)
        painter.scale(self._zoom, self._zoom)
        painter.translate(-self._cam_x, -self._cam_y)

        # Pusula halkaları ve 6 sınıf sektör çizgisi
        ring_pen = QPen(QColor(92, 110, 152, 26), 1.0)
        ring_pen.setCosmetic(True)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for rr in (1500.0, 4200.0, 7600.0, 11200.0):
            painter.drawEllipse(QPointF(0.0, 0.0), rr, rr)

        sector_pen = QPen(QColor(112, 128, 168, 22), 1.0, Qt.PenStyle.DashLine)
        sector_pen.setCosmetic(True)
        painter.setPen(sector_pen)
        for deg in (30.0, 90.0, 150.0, 210.0, 270.0, 330.0):
            rad = math.radians(deg)
            painter.drawLine(
                QPointF(1400.0 * math.sin(rad), -1400.0 * math.cos(rad)),
                QPointF(12900.0 * math.sin(rad), -12900.0 * math.cos(rad)),
            )

        # Bağlantı eğrileri (5,199 PoB2 orbit arc)
        edge_alpha = 135 if not self._filter_active else 88
        edge_pen = QPen(QColor(68, 86, 124, edge_alpha), 1.05 if self._zoom < 0.07 else 1.45)
        edge_pen.setCosmetic(True)
        edge_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(edge_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self._edges_path)

        # Küçük düğümler, soketler, diğer notables, keystones
        small_pen = QPen(QColor(64, 78, 108, 165), 1.0)
        small_pen.setCosmetic(True)
        painter.setPen(small_pen)
        painter.setBrush(QColor("#1A2233"))
        painter.drawPath(self._small_path)

        sock_pen = QPen(QColor("#69B8FF"), 1.2)
        sock_pen.setCosmetic(True)
        painter.setPen(sock_pen)
        painter.setBrush(QColor("#0F1D2E"))
        painter.drawPath(self._sockets_path)

        na_pen = QPen(QColor(132, 146, 178, 150), 1.1)
        na_pen.setCosmetic(True)
        painter.setPen(na_pen)
        painter.setBrush(QColor("#1F2638"))
        painter.drawPath(self._non_anoint_path)

        ks_pen = QPen(QColor("#B6C4E2"), 1.5)
        ks_pen.setCosmetic(True)
        painter.setPen(ks_pen)
        painter.setBrush(QColor("#202638"))
        painter.drawPath(self._keystones_path)

        # Sınıf başlangıç amblemleri
        for cnd in self._class_nodes:
            reg = region_for_point(self._map, cnd.x, cnd.y)
            ccol = QColor(reg.color if reg else "#C89B3C")
            halo = QColor(ccol)
            halo.setAlpha(65)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(cnd.x, cnd.y), 255.0, 255.0)
            cpen = QPen(ccol, 2.0)
            cpen.setCosmetic(True)
            painter.setPen(cpen)
            painter.setBrush(QColor("#111622"))
            painter.drawEllipse(QPointF(cnd.x, cnd.y), 145.0, 145.0)

        # 960 Anointable Notable (görsel ana katman)
        min_r_world = max(44.0, 3.3 / self._zoom)
        matched_r_world = max(56.0, 4.9 / self._zoom)
        dim_pen = QPen(QColor(148, 120, 74, 80), 0.9)
        dim_pen.setCosmetic(True)
        dim_brush = QBrush(QColor(34, 28, 22, 95))

        base_pen = QPen(QColor("#C89B3C"), 1.25)
        base_pen.setCosmetic(True)
        base_brush = QBrush(QColor("#2E2314"))

        match_pen = QPen(QColor("#FFE591"), 1.8)
        match_pen.setCosmetic(True)
        match_brush = QBrush(QColor("#E6B341"))

        # 1. geçiş: eşleşmeyen / normal düğümler
        for nd in self._anoint_nodes:
            nid = nd.node_id
            if nid in self._preselect_ids or nid == self._selected_id or nid == self._hovered_id:
                continue
            if self._filter_active and nid in self._matched_ids:
                continue
            if self._filter_active:
                painter.setPen(dim_pen)
                painter.setBrush(dim_brush)
                r = min_r_world * 0.85
            else:
                painter.setPen(base_pen)
                painter.setBrush(base_brush)
                r = min_r_world
            painter.drawEllipse(QPointF(nd.x, nd.y), r, r)

        # 2. geçiş: arama / kategori eşleşen düğümler (altın parıltı halkası)
        if self._filter_active:
            halo_col = QColor(243, 202, 99, 78)
            halo_outer = QColor(243, 202, 99, 36)
            for nd in self._anoint_nodes:
                if nd.node_id not in self._matched_ids:
                    continue
                if nd.node_id == self._selected_id or nd.node_id == self._hovered_id:
                    continue
                pt = QPointF(nd.x, nd.y)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(halo_outer)
                painter.drawEllipse(pt, matched_r_world * 2.5, matched_r_world * 2.5)
                painter.setBrush(halo_col)
                painter.drawEllipse(pt, matched_r_world * 1.55, matched_r_world * 1.55)
                painter.setPen(match_pen)
                painter.setBrush(match_brush)
                painter.drawEllipse(pt, matched_r_world, matched_r_world)

        # 3. geçiş: mevcut filtrede zaten ekli olan anoint'ler
        pre_pen = QPen(QColor("#C084FC"), 2.0)
        pre_pen.setCosmetic(True)
        for pid in self._preselect_ids:
            nd = self._map.nodes.get(pid)
            if nd is None or pid == self._selected_id:
                continue
            pt = QPointF(nd.x, nd.y)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(192, 132, 252, 68))
            painter.drawEllipse(pt, matched_r_world * 2.2, matched_r_world * 2.2)
            painter.setPen(pre_pen)
            painter.setBrush(QColor("#2E1945"))
            painter.drawEllipse(pt, matched_r_world * 1.15, matched_r_world * 1.15)

        # 4. geçiş: seçili düğüm (çift halkalı altın-eflatun işaret ışığı)
        if self._selected_id is not None:
            nd = self._map.nodes.get(self._selected_id)
            if nd is not None:
                pt = QPointF(nd.x, nd.y)
                sr = max(66.0, 6.4 / self._zoom)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(226, 184, 255, 58))
                painter.drawEllipse(pt, sr * 2.8, sr * 2.8)
                painter.setBrush(QColor(243, 202, 99, 98))
                painter.drawEllipse(pt, sr * 1.75, sr * 1.75)
                spen = QPen(QColor("#FFFFFF"), 2.2)
                spen.setCosmetic(True)
                painter.setPen(spen)
                painter.setBrush(QColor("#F3CA63"))
                painter.drawEllipse(pt, sr, sr)

        # 5. geçiş: hover halkası
        if self._hovered_id is not None:
            nd = self._map.nodes.get(self._hovered_id)
            if nd is not None:
                pt = QPointF(nd.x, nd.y)
                hr = max(68.0, 6.8 / self._zoom)
                hpen = QPen(QColor("#FFF3C4" if nd.kind == "a" else "#9DB2DB"), 2.2)
                hpen.setCosmetic(True)
                painter.setPen(hpen)
                painter.setBrush(QColor(255, 243, 196, 42))
                painter.drawEllipse(pt, hr * 1.65, hr * 1.65)

        painter.restore()

        # 3) Ekran uzayı etiketleri ve HUD
        self._paint_region_watermarks(painter, w, h)
        self._paint_node_labels(painter, w, h)
        self._paint_hud_overlay(painter, w, h)

    def _paint_region_watermarks(self, painter: QPainter, w: float, h: float) -> None:
        font = QFont(self.font())
        font.setPointSize(9 if self._zoom < 0.06 else 10)
        font.setBold(True)
        painter.setFont(font)
        fm = QFontMetrics(font)
        for reg in self._map.class_regions:
            dist = math.hypot(reg.x, reg.y)
            if dist < 1.0:
                continue
            label_r = 11200.0 if self._zoom < 0.055 else 4600.0
            wx = (reg.x / dist) * label_r
            wy = (reg.y / dist) * label_r
            sp = self.world_to_screen(wx, wy)
            if sp.x() < -80 or sp.x() > w + 80 or sp.y() < -30 or sp.y() > h + 30:
                continue
            txt = " / ".join(c.upper() for c in reg.classes[:2])
            tw = fm.horizontalAdvance(txt) + 14
            th = fm.height() + 4
            rect = QRectF(sp.x() - tw / 2.0, sp.y() - th / 2.0, tw, th)
            col = QColor(reg.color)
            bg = QColor(10, 14, 22, 130)
            painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 60), 1.0))
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 4.0, 4.0)
            col.setAlpha(170)
            painter.setPen(col)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)

    def _draw_callout_pill(
        self,
        painter: QPainter,
        pt: QPointF,
        text: str,
        w: float,
        h: float,
        *,
        accent: str = "#F3CA63",
        bg_hex: str = "#121726",
        emphasized: bool = False,
    ) -> None:
        font = QFont(self.font())
        font.setPointSize(9 if emphasized else 8)
        font.setBold(emphasized)
        painter.setFont(font)
        fm = QFontMetrics(font)
        pad_x = 8 if emphasized else 5
        tw = fm.horizontalAdvance(text) + pad_x * 2
        th = fm.height() + (6 if emphasized else 3)
        rx = pt.x() - tw / 2.0
        ry = pt.y() - th - (14.0 if emphasized else 9.0)
        if ry < 8.0:
            ry = pt.y() + (14.0 if emphasized else 9.0)
        rx = max(6.0, min(w - tw - 6.0, rx))
        ry = max(6.0, min(h - th - 26.0, ry))
        rect = QRectF(rx, ry, tw, th)
        bg = QColor(bg_hex)
        bg.setAlpha(238 if emphasized else 210)
        painter.setPen(QPen(QColor(accent), 1.4 if emphasized else 0.9))
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 4.0, 4.0)
        painter.setPen(QColor("#FFF6DC" if emphasized else "#E5E9F2"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_node_labels(self, painter: QPainter, w: float, h: float) -> None:
        lang = get_language()
        # Görünür etiketler: yakınlaştırıldığında veya eşleşen sonuç sayısı <= 30 olduğunda
        show_matched = self._filter_active and 1 <= len(self._matched_ids) <= 30
        show_zoomed = self._zoom >= 0.14
        drawn = 0
        max_labels = 36

        if show_matched or show_zoomed:
            candidates = self._matched_ids if show_matched else self._map.anointable_ids
            for nid in candidates:
                if drawn >= max_labels:
                    break
                if nid == self._hovered_id or nid == self._selected_id:
                    continue
                nd = self._map.nodes.get(nid)
                nb = self._notables_by_id.get(nid)
                if nd is None or nb is None:
                    continue
                sp = self.world_to_screen(nd.x, nd.y)
                if sp.x() < 20 or sp.x() > w - 20 or sp.y() < 20 or sp.y() > h - 30:
                    continue
                lbl = nb.tr_name if (lang == "tr" and nb.tr_name) else nb.name
                self._draw_callout_pill(painter, sp, lbl, w, h, accent="#C89B3C", emphasized=False)
                drawn += 1

        # Seçili node ve hovered node etiketleri her zaman üstte ve belirgin
        if self._selected_id is not None and self._selected_id != self._hovered_id:
            nd = self._map.nodes.get(self._selected_id)
            nb = self._notables_by_id.get(self._selected_id)
            if nd is not None and nb is not None:
                sp = self.world_to_screen(nd.x, nd.y)
                lbl = _display_notable_name(nb, lang)
                self._draw_callout_pill(
                    painter, sp, lbl, w, h, accent="#F3CA63", bg_hex="#1E182B", emphasized=True
                )

        if self._hovered_id is not None:
            nd = self._map.nodes.get(self._hovered_id)
            if nd is not None:
                sp = self.world_to_screen(nd.x, nd.y)
                if nd.kind == "a":
                    nb = self._notables_by_id.get(self._hovered_id)
                    lbl = _display_notable_name(nb, lang) if nb else f"Node #{nd.node_id}"
                    self._draw_callout_pill(
                        painter, sp, lbl, w, h, accent="#FFE8A3", bg_hex="#1A1F30", emphasized=True
                    )
                else:
                    ks = self._map.keystones.get(self._hovered_id)
                    if ks is not None:
                        self._draw_callout_pill(
                            painter,
                            sp,
                            f"{ks.name} (Keystone)",
                            w,
                            h,
                            accent="#8A9AC0",
                            bg_hex="#171C28",
                            emphasized=True,
                        )

    def _paint_hud_overlay(self, painter: QPainter, w: float, h: float) -> None:
        font = QFont(self.font())
        font.setPointSize(8)
        painter.setFont(font)
        hint = t("tree.dlg.hint_bar")
        zoom_txt = f"{int(round(self._zoom * 1000))}%"
        fm = QFontMetrics(font)

        hw = fm.horizontalAdvance(hint) + 16
        hrect = QRectF(10.0, h - 26.0, min(w - 92.0, hw), 20.0)
        painter.setPen(QPen(QColor("#2A3348"), 1.0))
        painter.setBrush(QColor(10, 14, 22, 200))
        painter.drawRoundedRect(hrect, 4.0, 4.0)
        painter.setPen(QColor("#99A5BE"))
        painter.drawText(hrect.adjusted(8, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, hint)

        zw = max(56.0, fm.horizontalAdvance(zoom_txt) + 16)
        zrect = QRectF(w - zw - 10.0, h - 26.0, zw, 20.0)
        painter.setPen(QPen(QColor("#3B4763"), 1.0))
        painter.setBrush(QColor(14, 19, 30, 210))
        painter.drawRoundedRect(zrect, 4.0, 4.0)
        painter.setPen(QColor("#F3CA63"))
        painter.drawText(zrect, Qt.AlignmentFlag.AlignCenter, zoom_txt)


class PassiveTreePickerDialog(QDialog):
    """Görsel PoE 2 Pasif Yetenek Ağacından Anoint (Allocates #) seçme diyalogu."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        preselect_ids: set[int] | None = None,
        initial_notable_id: int | None = None,
        allow_any: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("tree.dlg.title"))
        self.setModal(True)
        self.resize(1140, 740)
        self.setMinimumSize(900, 600)
        self.setStyleSheet(
            DARK_QSS + "\nQDialog { background-color: #0E1118; color: #E7EAF2; }"
        )

        self.selected_notable: NotablePassive | None = None
        self.picked_any: bool = False

        self._allow_any = bool(allow_any)
        self._preselect_ids: set[int] = set(preselect_ids or ())
        self._tree_map = load_passive_tree_map()
        self._all_notables: list[NotablePassive] = all_notables()
        self._notables_by_id: dict[int, NotablePassive] = {
            int(nb.option_id): nb for nb in self._all_notables
        }
        # Kategori ve arama metni önbelleği
        self._cat_cache: dict[int, frozenset[str]] = {
            int(nb.option_id): classify_notable_categories(nb)
            for nb in self._all_notables
        }
        self._search_blob: dict[int, str] = {
            int(nb.option_id): _tr_lower(
                " ".join(
                    (
                        str(nb.option_id),
                        nb.name,
                        nb.tr_name,
                        *nb.oils,
                        *nb.stats_en,
                        *nb.stats_tr,
                    )
                )
            )
            for nb in self._all_notables
        }
        self._active_category = "all"
        self._selected_id: int | None = None
        self._inspected_node_id: int | None = None
        self._list_items_by_id: dict[int, QListWidgetItem] = {}

        self._build_ui()
        self._apply_filters()

        start_id: int | None = None
        if initial_notable_id is not None and initial_notable_id in self._notables_by_id:
            start_id = int(initial_notable_id)
            self._select_notable(start_id, focus_canvas=True)
        elif len(self._preselect_ids) == 1:
            only_id = next(iter(self._preselect_ids))
            if only_id in self._notables_by_id:
                start_id = only_id
                self._select_notable(start_id, focus_canvas=False)
                self.canvas.fit_all()
        else:
            self._update_inspector(None)
            self.canvas.fit_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Üst arama ve zoom çubuğu
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(t("tree.dlg.search_ph"))
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFixedHeight(32)
        self.search_edit.setStyleSheet(
            "QLineEdit { background:#141A26; border:1px solid #35415C; border-radius:6px; "
            "padding:4px 10px; color:#F2F5FC; font-size:12px; }"
            "QLineEdit:focus { border-color:#C89B3C; }"
        )
        self.search_edit.textChanged.connect(self._apply_filters)
        top_bar.addWidget(self.search_edit, 1)

        self.match_badge = QLabel()
        self.match_badge.setObjectName("GoldPill")
        self.match_badge.setFixedHeight(28)
        self.match_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.match_badge.setMinimumWidth(86)
        top_bar.addWidget(self.match_badge)

        self.zoom_out_btn = QPushButton(t("tree.dlg.zoom_out"))
        self.zoom_out_btn.setFixedSize(32, 30)
        self.zoom_out_btn.setToolTip(t("tree.dlg.zoom_out"))
        self.zoom_out_btn.setStyleSheet("QPushButton { padding:0px; font-size:15px; font-weight:700; }")
        self.zoom_out_btn.clicked.connect(lambda: self.canvas.zoom_by(1.0 / 1.28))
        top_bar.addWidget(self.zoom_out_btn)

        self.zoom_in_btn = QPushButton(t("tree.dlg.zoom_in"))
        self.zoom_in_btn.setFixedSize(32, 30)
        self.zoom_in_btn.setToolTip(t("tree.dlg.zoom_in"))
        self.zoom_in_btn.setStyleSheet("QPushButton { padding:0px; font-size:15px; font-weight:700; }")
        self.zoom_in_btn.clicked.connect(lambda: self.canvas.zoom_by(1.28))
        top_bar.addWidget(self.zoom_in_btn)

        self.zoom_fit_btn = QPushButton(t("tree.dlg.zoom_fit"))
        self.zoom_fit_btn.setFixedHeight(30)
        self.zoom_fit_btn.clicked.connect(self._on_fit_all_clicked)
        top_bar.addWidget(self.zoom_fit_btn)

        root.addLayout(top_bar)

        # Kategori filtre çipleri
        cat_row = QHBoxLayout()
        cat_row.setSpacing(6)
        self._cat_group = QButtonGroup(self)
        self._cat_group.setExclusive(True)
        self.category_buttons: dict[str, QPushButton] = {}
        for idx, cat_key in enumerate(_CATEGORY_KEYS):
            btn = QPushButton(t(f"tree.dlg.cat.{cat_key}"))
            btn.setObjectName("ChipButton")
            btn.setCheckable(True)
            btn.setChecked(cat_key == "all")
            btn.setFixedHeight(26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked, k=cat_key: self._set_category(k))
            self._cat_group.addButton(btn, idx)
            self.category_buttons[cat_key] = btn
            cat_row.addWidget(btn)
        cat_row.addStretch(1)
        root.addLayout(cat_row)

        # 6 Sınıf bölgesi hızlı atlama çubuğu
        reg_row = QHBoxLayout()
        reg_row.setSpacing(6)
        self.region_buttons: dict[str, QPushButton] = {}
        for reg in self._tree_map.class_regions:
            btn = QPushButton(_region_label_text(reg))
            btn.setFixedHeight(24)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            c = QColor(reg.color)
            btn.setStyleSheet(
                f"QPushButton {{ background:#121722; border:1px solid rgba({c.red()},{c.green()},{c.blue()},110); "
                f"border-radius:4px; color:{reg.color}; font-size:10px; font-weight:700; padding:0px 8px; }}"
                f"QPushButton:hover {{ background:rgba({c.red()},{c.green()},{c.blue()},38); "
                f"border-color:{reg.color}; color:#FFFFFF; }}"
            )
            btn.clicked.connect(lambda _checked, r=reg: self._jump_to_region(r))
            self.region_buttons[reg.key] = btn
            reg_row.addWidget(btn)
        reg_row.addStretch(1)
        root.addLayout(reg_row)

        # Ana alan: Sol İnteraktif Tuval + Sağ Inspector & Eşleşen Listesi
        body = QHBoxLayout()
        body.setSpacing(10)

        canvas_frame = QFrame()
        canvas_frame.setStyleSheet(
            "QFrame { background:#090C13; border:1px solid #2A3348; border-radius:6px; }"
        )
        cf_lay = QVBoxLayout(canvas_frame)
        cf_lay.setContentsMargins(1, 1, 1, 1)
        self.canvas = PassiveTreeCanvas(
            self._tree_map,
            self._notables_by_id,
            preselect_ids=self._preselect_ids,
            parent=canvas_frame,
        )
        self.canvas.notable_selected.connect(lambda nid: self._select_notable(nid, focus_canvas=False))
        self.canvas.notable_activated.connect(self._on_notable_activated)
        self.canvas.node_hovered.connect(self._on_canvas_hover)
        cf_lay.addWidget(self.canvas)
        body.addWidget(canvas_frame, 1)

        # Sağ panel (356px)
        right_panel = QWidget()
        right_panel.setFixedWidth(356)
        rp_lay = QVBoxLayout(right_panel)
        rp_lay.setContentsMargins(0, 0, 0, 0)
        rp_lay.setSpacing(8)

        # Inspector Kartı
        self.inspector_card = QFrame()
        self.inspector_card.setObjectName("GoldCard")
        self.inspector_card.setStyleSheet(
            "QFrame#GoldCard { background:#131824; border:1px solid #6E5829; border-radius:6px; }"
        )
        ic_lay = QVBoxLayout(self.inspector_card)
        ic_lay.setContentsMargins(10, 8, 10, 8)
        ic_lay.setSpacing(5)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self.insp_kind_badge = QLabel("ENC · ANOINT")
        self.insp_kind_badge.setStyleSheet(
            "background:#261A33; border:1px solid #8E56B8; border-radius:4px; "
            "color:#E2B8FF; font-size:9px; font-weight:800; padding:2px 6px;"
        )
        meta_row.addWidget(self.insp_kind_badge)

        self.insp_region_badge = QLabel("")
        self.insp_region_badge.setStyleSheet(
            "background:#1A2233; border:1px solid #35415C; border-radius:4px; "
            "color:#9FB4DA; font-size:9px; font-weight:700; padding:2px 6px;"
        )
        meta_row.addWidget(self.insp_region_badge)
        meta_row.addStretch(1)

        self.insp_id_lbl = QLabel("")
        self.insp_id_lbl.setStyleSheet("color:#8E97AD; font-size:10px; font-weight:600; background:transparent;")
        meta_row.addWidget(self.insp_id_lbl)
        ic_lay.addLayout(meta_row)

        self.insp_title_lbl = QLabel("")
        self.insp_title_lbl.setWordWrap(True)
        self.insp_title_lbl.setStyleSheet("color:#F5D47A; font-size:14px; font-weight:800; background:transparent;")
        ic_lay.addWidget(self.insp_title_lbl)

        self.insp_sub_lbl = QLabel("")
        self.insp_sub_lbl.setWordWrap(True)
        self.insp_sub_lbl.setStyleSheet("color:#D2B8FF; font-size:11px; font-weight:600; background:transparent;")
        ic_lay.addWidget(self.insp_sub_lbl)

        # Yağ rozetleri satırı
        self.insp_oils_host = QWidget()
        self.insp_oils_host.setStyleSheet("background:transparent;")
        self.insp_oils_lay = QHBoxLayout(self.insp_oils_host)
        self.insp_oils_lay.setContentsMargins(0, 2, 0, 2)
        self.insp_oils_lay.setSpacing(4)
        ic_lay.addWidget(self.insp_oils_host)

        # Efektler alanı (kaydırılabilir)
        effects_scroll = QScrollArea()
        effects_scroll.setWidgetResizable(True)
        effects_scroll.setFixedHeight(112)
        effects_scroll.setFrameShape(QFrame.Shape.NoFrame)
        effects_scroll.setStyleSheet("background:#0D111A; border:1px solid #263046; border-radius:4px;")
        self.insp_effects_lbl = QLabel("")
        self.insp_effects_lbl.setWordWrap(True)
        self.insp_effects_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.insp_effects_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.insp_effects_lbl.setStyleSheet(
            "color:#DFE6F4; font-size:11px; padding:6px 8px; background:transparent;"
        )
        effects_scroll.setWidget(self.insp_effects_lbl)
        ic_lay.addWidget(effects_scroll)

        self.insp_status_lbl = QLabel("")
        self.insp_status_lbl.setStyleSheet("color:#6EE7A8; font-size:10px; font-weight:700; background:transparent;")
        self.insp_status_lbl.hide()
        ic_lay.addWidget(self.insp_status_lbl)

        rp_lay.addWidget(self.inspector_card)

        # Eşleşen Notable listesi
        self.notables_list = QListWidget()
        self.notables_list.setWordWrap(False)
        self.notables_list.setUniformItemSizes(False)
        self.notables_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.notables_list.setStyleSheet(
            "QListWidget { background:#101521; border:1px solid #2A3348; border-radius:6px; "
            "color:#E4E8F2; font-size:11px; padding:3px; outline:none; }"
            "QListWidget::item { padding:4px 8px; border-bottom:1px solid #1A2131; border-radius:3px; }"
            "QListWidget::item:hover { background:#1B2233; }"
            "QListWidget::item:selected { background:#2A2135; border:1px solid #C89B3C; color:#FFE9A8; }"
        )
        self.notables_list.itemClicked.connect(self._on_list_item_clicked)
        self.notables_list.itemDoubleClicked.connect(self._on_list_item_double_clicked)
        rp_lay.addWidget(self.notables_list, 1)

        body.addWidget(right_panel)
        root.addLayout(body, 1)

        # Alt eylem çubuğu
        footer = QHBoxLayout()
        footer.setSpacing(8)

        self.any_btn: QPushButton | None = None
        if self._allow_any:
            self.any_btn = QPushButton(t("tree.dlg.btn_any"))
            self.any_btn.setFixedHeight(32)
            self.any_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.any_btn.setStyleSheet(
                "QPushButton { background:#261A33; border:1px solid #8E56B8; border-radius:6px; "
                "color:#E2B8FF; font-size:11px; font-weight:700; padding:0px 12px; }"
                "QPushButton:hover { background:#352447; border-color:#E8C6FF; color:#FFFFFF; }"
            )
            self.any_btn.clicked.connect(self._on_pick_any_clicked)
            footer.addWidget(self.any_btn)

        footer.addStretch(1)

        self.cancel_btn = QPushButton(t("tree.dlg.btn_cancel"))
        self.cancel_btn.setFixedHeight(32)
        self.cancel_btn.clicked.connect(self.reject)
        footer.addWidget(self.cancel_btn)

        self.confirm_btn = QPushButton(t("tree.dlg.btn_select"))
        self.confirm_btn.setObjectName("GoldButton")
        self.confirm_btn.setFixedHeight(32)
        self.confirm_btn.setEnabled(False)
        self.confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_btn.clicked.connect(self._on_confirm_clicked)
        footer.addWidget(self.confirm_btn)

        root.addLayout(footer)

    # --- Filtreleme ve Etkileşim ---

    def _set_category(self, category_key: str) -> None:
        self._active_category = category_key
        self._apply_filters()

    def _jump_to_region(self, reg: TreeClassRegion) -> None:
        self.canvas.focus_point(reg.focus_x, reg.focus_y, zoom=0.088)

    def _on_fit_all_clicked(self) -> None:
        self.canvas.fit_all()

    def _apply_filters(self) -> None:
        raw_q = _tr_lower(self.search_edit.text().strip())
        tokens = [tok for tok in raw_q.split() if tok]
        cat = self._active_category
        filter_active = bool(tokens) or cat != "all"
        lang = get_language()

        matched: list[NotablePassive] = []
        matched_ids: list[int] = []
        for nb in self._all_notables:
            nid = int(nb.option_id)
            if cat != "all" and cat not in self._cat_cache.get(nid, frozenset()):
                continue
            if tokens:
                blob = self._search_blob.get(nid, "")
                if not all(tok in blob for tok in tokens):
                    continue
            matched.append(nb)
            matched_ids.append(nid)

        self.canvas.set_filter_state(matched_ids, filter_active=filter_active)
        self.match_badge.setText(
            t("tree.dlg.match_count", shown=len(matched), total=len(self._all_notables))
        )

        self.notables_list.blockSignals(True)
        self.notables_list.clear()
        self._list_items_by_id.clear()
        for nb in matched:
            nid = int(nb.option_id)
            disp = _display_notable_name(nb, lang)
            oils_txt = " + ".join(nb.oils) if nb.oils else ""
            prefix = "✓ " if nid in self._preselect_ids else ""
            row_text = f"{prefix}{disp}\n    {oils_txt}" if oils_txt else f"{prefix}{disp}"
            item = QListWidgetItem(row_text)
            item.setData(Qt.ItemDataRole.UserRole, nid)
            item.setSizeHint(QSize(0, 46 if oils_txt else 30))
            tip = format_notable_tooltip(nb, lang)
            if tip:
                item.setToolTip(tip)
            self.notables_list.addItem(item)
            self._list_items_by_id[nid] = item
        self.notables_list.blockSignals(False)

        if self._selected_id is not None and self._selected_id in self._list_items_by_id:
            self.notables_list.setCurrentItem(self._list_items_by_id[self._selected_id])

    def _clear_oil_pills(self) -> None:
        while self.insp_oils_lay.count():
            child = self.insp_oils_lay.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

    def _update_inspector(self, node_id: int | None) -> None:
        self._inspected_node_id = node_id
        self._clear_oil_pills()
        self.insp_status_lbl.hide()

        if node_id is None:
            self.insp_kind_badge.setText("ENC · ANOINT")
            self.insp_region_badge.setText("")
            self.insp_region_badge.hide()
            self.insp_id_lbl.setText("")
            self.insp_title_lbl.setText(t("tree.dlg.title"))
            self.insp_sub_lbl.hide()
            self.insp_effects_lbl.setText(t("tree.dlg.inspector_empty"))
            self.insp_oils_host.hide()
            return

        nd = self._tree_map.nodes.get(node_id)
        if nd is not None:
            reg = region_for_point(self._tree_map, nd.x, nd.y)
            if reg is not None:
                attr_short = _ATTR_REGION_SHORT.get(reg.attr, reg.attr.upper())
                self.insp_region_badge.setText(attr_short)
                c = QColor(reg.color)
                self.insp_region_badge.setStyleSheet(
                    f"background:#171E2E; border:1px solid rgba({c.red()},{c.green()},{c.blue()},130); "
                    f"border-radius:4px; color:{reg.color}; font-size:9px; font-weight:700; padding:2px 6px;"
                )
                self.insp_region_badge.show()
            else:
                self.insp_region_badge.hide()
        else:
            self.insp_region_badge.hide()

        self.insp_id_lbl.setText(t("tree.dlg.node_id", id=node_id))

        nb = self._notables_by_id.get(node_id)
        if nb is not None:
            lang = get_language()
            self.insp_kind_badge.setText("ENC · ANOINT")
            self.insp_kind_badge.setStyleSheet(
                "background:#261A33; border:1px solid #8E56B8; border-radius:4px; "
                "color:#E2B8FF; font-size:9px; font-weight:800; padding:2px 6px;"
            )
            self.insp_title_lbl.setText(nb.name)
            if lang == "tr" and nb.tr_name and nb.tr_name.lower() != nb.name.lower():
                self.insp_sub_lbl.setText(nb.tr_name)
                self.insp_sub_lbl.show()
            else:
                self.insp_sub_lbl.hide()

            if nb.oils:
                lbl_o = QLabel(t("tree.dlg.oils_lbl"))
                lbl_o.setStyleSheet("color:#9DA7BE; font-size:10px; font-weight:600; background:transparent;")
                self.insp_oils_lay.addWidget(lbl_o)
                for oil in nb.oils:
                    fg, bg, bdr = _oil_style(oil)
                    pill = QLabel(oil)
                    pill.setStyleSheet(
                        f"background:{bg}; border:1px solid {bdr}; border-radius:4px; "
                        f"color:{fg}; font-size:10px; font-weight:700; padding:2px 6px;"
                    )
                    self.insp_oils_lay.addWidget(pill)
                self.insp_oils_lay.addStretch(1)
                self.insp_oils_host.show()
            else:
                self.insp_oils_host.hide()

            lines = nb.stats_tr if (lang == "tr" and nb.stats_tr) else nb.stats_en
            if lines:
                self.insp_effects_lbl.setText("\n".join(f"• {ln}" for ln in lines))
            else:
                self.insp_effects_lbl.setText("—")

            if node_id in self._preselect_ids:
                self.insp_status_lbl.setText(t("tree.dlg.already_active"))
                self.insp_status_lbl.show()
            return

        # Keystone hover durumu
        ks = self._tree_map.keystones.get(node_id)
        if ks is not None:
            self.insp_kind_badge.setText("KEYSTONE")
            self.insp_kind_badge.setStyleSheet(
                "background:#1E2433; border:1px solid #596785; border-radius:4px; "
                "color:#CBD5E1; font-size:9px; font-weight:800; padding:2px 6px;"
            )
            self.insp_title_lbl.setText(ks.name)
            self.insp_sub_lbl.setText(t("tree.dlg.keystone_note"))
            self.insp_sub_lbl.show()
            self.insp_oils_host.hide()
            self.insp_effects_lbl.setText(
                "\n".join(f"• {ln}" for ln in ks.stats) if ks.stats else "—"
            )

    def _on_canvas_hover(self, node_id: object) -> None:
        if isinstance(node_id, int):
            self._update_inspector(node_id)
        else:
            self._update_inspector(self._selected_id)

    def _select_notable(self, node_id: int, *, focus_canvas: bool) -> None:
        nb = self._notables_by_id.get(node_id)
        if nb is None:
            return
        self._selected_id = node_id
        self.selected_notable = nb
        self.picked_any = False
        self.canvas.set_selected_node(node_id)
        if focus_canvas:
            self.canvas.focus_node(node_id, target_zoom=0.17)
        item = self._list_items_by_id.get(node_id)
        if item is not None:
            self.notables_list.blockSignals(True)
            self.notables_list.setCurrentItem(item)
            self.notables_list.scrollToItem(item)
            self.notables_list.blockSignals(False)
        self._update_inspector(node_id)
        self.confirm_btn.setEnabled(True)

    def _on_list_item_clicked(self, item: QListWidgetItem) -> None:
        nid = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(nid, int):
            self._select_notable(nid, focus_canvas=True)

    def _on_list_item_double_clicked(self, item: QListWidgetItem) -> None:
        nid = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(nid, int):
            self._on_notable_activated(nid)

    def _on_notable_activated(self, node_id: int) -> None:
        nb = self._notables_by_id.get(node_id)
        if nb is None:
            return
        self._selected_id = node_id
        self.selected_notable = nb
        self.picked_any = False
        self.accept()

    def _on_pick_any_clicked(self) -> None:
        self.selected_notable = None
        self.picked_any = True
        self.accept()

    def _on_confirm_clicked(self) -> None:
        if self.selected_notable is not None:
            self.picked_any = False
            self.accept()
