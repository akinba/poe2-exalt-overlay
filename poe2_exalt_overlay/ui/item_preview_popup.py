"""Path of Exile 2 Trade-site tarzı zengin eşya önizleme (hover tooltip) penceresi."""

from __future__ import annotations

import hashlib
import html
import re
import threading
from pathlib import Path

import httpx
from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import get_cache_dir
from ..i18n import category_label, t
from ..models import EconomyQuote, ModOrigin, ParsedItem, TradeListing
from .theme import RARITY_COLORS, format_divine, format_exalted

# PoE 2 property value type -> CSS rengi
PROPERTY_VALUE_COLORS: dict[int, str] = {
    0: "#E7EAF2",  # Normal / beyaz
    1: "#8899FF",  # Modifiye / mavi
    4: "#E55B4B",  # Fire
    5: "#56B2F0",  # Cold
    6: "#F2D04B",  # Lightning
    7: "#C864E8",  # Chaos
}

_RARITY_HEADER_BG: dict[str, tuple[str, str]] = {
    "Normal": ("#1B1E26", "#4A5264"),
    "Magic": ("#121B30", "#3D5E99"),
    "Rare": ("#272011", "#8B6C28"),
    "Unique": ("#2A160B", "#9C5123"),
    "Currency": ("#241D11", "#7D6735"),
    "Gem": ("#112423", "#2B7A72"),
}


class _IconFetcher(QObject):
    """Arka planda eşya/rune görsellerini indirip disk/RAM önbelleğine alır.

    QPixmap kesinlikle burada oluşturulmaz; yalnızca ham bytes sinyal ile GUI thread'e aktarılır.
    """

    icon_ready = Signal(str, bytes)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._cache_dir: Path = get_cache_dir() / "icons"
        self._mem_cache: dict[str, bytes] = {}
        self._in_flight: set[str] = set()
        self._lock = threading.Lock()

    def _disk_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        return self._cache_dir / f"{digest}.png"

    def get_cached(self, url: str) -> bytes | None:
        if not url:
            return None
        with self._lock:
            cached = self._mem_cache.get(url)
            if cached:
                return cached
        disk_file = self._disk_path(url)
        if disk_file.exists():
            try:
                data = disk_file.read_bytes()
                if data:
                    with self._lock:
                        if len(self._mem_cache) > 250:
                            self._mem_cache.clear()
                        self._mem_cache[url] = data
                    return data
            except OSError:
                pass
        return None

    def fetch_async(self, url: str) -> None:
        if not url or not url.startswith(("http://", "https://")):
            return
        if self.get_cached(url) is not None:
            return
        with self._lock:
            if url in self._in_flight:
                return
            self._in_flight.add(url)

        def _worker() -> None:
            data: bytes | None = None
            try:
                with httpx.Client(
                    timeout=6.0,
                    follow_redirects=True,
                    headers={"User-Agent": f"PoE2-Exalt-Overlay/{__version__}"},
                ) as client:
                    resp = client.get(url)
                    if resp.status_code == 200 and resp.content:
                        data = resp.content
            except Exception:
                data = None
            finally:
                with self._lock:
                    self._in_flight.discard(url)
                    if data:
                        if len(self._mem_cache) > 250:
                            self._mem_cache.clear()
                        self._mem_cache[url] = data
            if data:
                try:
                    self._cache_dir.mkdir(parents=True, exist_ok=True)
                    self._disk_path(url).write_bytes(data)
                except OSError:
                    pass
                self.icon_ready.emit(url, data)

        threading.Thread(target=_worker, daemon=True, name="poe2-icon-fetch").start()


_SHARED_ICON_FETCHER: _IconFetcher | None = None


def _get_icon_fetcher() -> _IconFetcher:
    global _SHARED_ICON_FETCHER
    if _SHARED_ICON_FETCHER is None:
        _SHARED_ICON_FETCHER = _IconFetcher()
    return _SHARED_ICON_FETCHER


class ItemPreviewPopup(QFrame):
    """Canlı ilan / yükseltme adayı üzerine gelindiğinde PoE 2 tarzı eşya önizlemesi gösterir."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ItemPreviewPopup")
        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setMinimumWidth(470)
        self.setMaximumWidth(610)

        self._current_icon_url: str = ""
        self._current_socket_urls: list[str] = []
        self._fetcher = _get_icon_fetcher()
        self._fetcher.icon_ready.connect(self._on_icon_ready)

        self._build_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            """
            #ItemPreviewPopup {
                background-color: #0B0D12;
                border: 1px solid #6E5828;
                border-radius: 5px;
            }
            #PreviewArtBox {
                background-color: #0F131B;
                border: 1px solid #242B3A;
                border-radius: 4px;
            }
            #PreviewHeader {
                background-color: #231C0F;
                border-bottom: 1px solid #6E5828;
                border-top-right-radius: 4px;
            }
            #PreviewFooter {
                background-color: #11151E;
                border-top: 1px solid #262E40;
                border-bottom-right-radius: 4px;
            }
            """
        )

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        # Sol: Eşya ikonu + soketli rune ikonları
        self.art_box = QFrame()
        self.art_box.setObjectName("PreviewArtBox")
        self.art_box.setFixedWidth(94)
        art_lay = QVBoxLayout(self.art_box)
        art_lay.setContentsMargins(5, 6, 5, 6)
        art_lay.setSpacing(6)
        art_lay.addStretch(1)

        self.art_label = QLabel()
        self.art_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art_label.setMinimumHeight(88)
        self.art_label.setMaximumHeight(168)
        art_lay.addWidget(self.art_label)

        self.sockets_row = QHBoxLayout()
        self.sockets_row.setContentsMargins(0, 2, 0, 0)
        self.sockets_row.setSpacing(4)
        self.sockets_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        art_lay.addLayout(self.sockets_row)
        art_lay.addStretch(1)

        self.art_meta_lbl = QLabel("")
        self.art_meta_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art_meta_lbl.setStyleSheet("color: #7D879E; font-size: 10px;")
        art_lay.addWidget(self.art_meta_lbl)

        root.addWidget(self.art_box)

        # Sağ: Başlık, Properties, Modlar (P#/S#), Footer
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(6)

        self.header_box = QFrame()
        self.header_box.setObjectName("PreviewHeader")
        hdr_lay = QVBoxLayout(self.header_box)
        hdr_lay.setContentsMargins(10, 6, 10, 6)
        hdr_lay.setSpacing(2)

        self.title_lbl = QLabel("")
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setStyleSheet("color: #FFFF77; font-size: 14px; font-weight: 700;")
        hdr_lay.addWidget(self.title_lbl)

        self.base_lbl = QLabel("")
        self.base_lbl.setWordWrap(True)
        self.base_lbl.setStyleSheet("color: #E3C374; font-size: 12px; font-weight: 600;")
        hdr_lay.addWidget(self.base_lbl)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 3, 0, 0)
        meta_row.setSpacing(8)
        self.listed_lbl = QLabel("")
        self.listed_lbl.setStyleSheet("color: #8F98AD; font-size: 10px;")
        meta_row.addWidget(self.listed_lbl)
        meta_row.addStretch(1)
        self.summary_stat_lbl = QLabel("")
        self.summary_stat_lbl.setStyleSheet("color: #D9E0F0; font-size: 10px; font-weight: 600;")
        meta_row.addWidget(self.summary_stat_lbl)
        hdr_lay.addLayout(meta_row)

        right_col.addWidget(self.header_box)

        # Properties + Requirements
        self.props_lbl = QLabel("")
        self.props_lbl.setWordWrap(True)
        self.props_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.props_lbl.setStyleSheet("color: #A3ABB8; font-size: 11px; padding: 0 6px;")
        right_col.addWidget(self.props_lbl)

        self.req_lbl = QLabel("")
        self.req_lbl.setWordWrap(True)
        self.req_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.req_lbl.setStyleSheet("color: #939DB5; font-size: 11px; padding: 0 6px;")
        right_col.addWidget(self.req_lbl)

        self.divider_top = QFrame()
        self.divider_top.setFrameShape(QFrame.Shape.HLine)
        self.divider_top.setStyleSheet("background-color: #262E40; max-height: 1px;")
        right_col.addWidget(self.divider_top)

        # Implicit / Rune / Enchant / Granted Skills
        self.implicits_lbl = QLabel("")
        self.implicits_lbl.setWordWrap(True)
        self.implicits_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.implicits_lbl.setStyleSheet("color: #8899FF; font-size: 11px; padding: 0 6px;")
        right_col.addWidget(self.implicits_lbl)

        self.divider_mid = QFrame()
        self.divider_mid.setFrameShape(QFrame.Shape.HLine)
        self.divider_mid.setStyleSheet("background-color: #262E40; max-height: 1px;")
        right_col.addWidget(self.divider_mid)

        # Secondary description (gem/support mechanics)
        self.sec_descr_lbl = QLabel("")
        self.sec_descr_lbl.setWordWrap(True)
        self.sec_descr_lbl.setStyleSheet("color: #9ED0D6; font-size: 11px; padding: 2px 6px;")
        self.sec_descr_lbl.setVisible(False)
        right_col.addWidget(self.sec_descr_lbl)

        # Explicit / Fractured / Desecrated / Crafted mod tablosu (+ P#/S#)
        self.mods_widget = QWidget()
        self.mods_grid = QGridLayout(self.mods_widget)
        self.mods_grid.setContentsMargins(6, 0, 6, 0)
        self.mods_grid.setHorizontalSpacing(10)
        self.mods_grid.setVerticalSpacing(3)
        self.mods_grid.setColumnStretch(0, 1)
        self.mods_grid.setColumnStretch(1, 0)
        right_col.addWidget(self.mods_widget)

        self.corrupted_lbl = QLabel(t("preview.corrupted"))
        self.corrupted_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.corrupted_lbl.setStyleSheet(
            "color: #E5534B; font-size: 11px; font-weight: 700; padding: 2px 6px;"
        )
        self.corrupted_lbl.setVisible(False)
        right_col.addWidget(self.corrupted_lbl)

        self.divider_bottom = QFrame()
        self.divider_bottom.setFrameShape(QFrame.Shape.HLine)
        self.divider_bottom.setStyleSheet("background-color: #262E40; max-height: 1px;")
        self.divider_bottom.setVisible(False)
        right_col.addWidget(self.divider_bottom)

        self.descr_lbl = QLabel("")
        self.descr_lbl.setWordWrap(True)
        self.descr_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.descr_lbl.setStyleSheet("color: #9BA5BA; font-size: 10px; font-style: italic; padding: 2px 6px;")
        self.descr_lbl.setVisible(False)
        right_col.addWidget(self.descr_lbl)

        self.flavour_lbl = QLabel("")
        self.flavour_lbl.setWordWrap(True)
        self.flavour_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.flavour_lbl.setStyleSheet("color: #AF6025; font-size: 10px; font-style: italic; padding: 2px 6px;")
        self.flavour_lbl.setVisible(False)
        right_col.addWidget(self.flavour_lbl)

        right_col.addStretch(1)

        # Footer: Fiyat, note, fee, satıcı
        self.footer_box = QFrame()
        self.footer_box.setObjectName("PreviewFooter")
        ftr_lay = QHBoxLayout(self.footer_box)
        ftr_lay.setContentsMargins(8, 5, 8, 5)
        ftr_lay.setSpacing(8)

        self.price_lbl = QLabel("")
        self.price_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.price_lbl.setWordWrap(True)
        self.price_lbl.setStyleSheet("color: #F3CA63; font-size: 11px; font-weight: 700;")
        ftr_lay.addWidget(self.price_lbl, 1)

        self.seller_lbl = QLabel("")
        self.seller_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.seller_lbl.setStyleSheet("color: #AEB7CC; font-size: 11px;")
        ftr_lay.addWidget(self.seller_lbl, 0)

        right_col.addWidget(self.footer_box)
        root.addLayout(right_col, 1)

    def _clear_layout(self, layout) -> None:
        while layout.count():
            child = layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

    def _render_pixmap_or_fallback(self, url: str | None, rarity: str, item_class: str) -> None:
        self._current_icon_url = url or ""
        if url:
            cached = self._fetcher.get_cached(url)
            if cached:
                pix = QPixmap()
                if pix.loadFromData(cached) and not pix.isNull():
                    self.art_label.setStyleSheet("")
                    self.art_label.setPixmap(
                        pix.scaled(
                            82,
                            154,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                    )
                    self.art_label.setText("")
                    return
            self._fetcher.fetch_async(url)

        self.art_label.setPixmap(QPixmap())
        r_color = RARITY_COLORS.get(rarity, "#D8DCE6")
        short = (item_class or "PoE2")[:14]
        self.art_label.setText(short)
        self.art_label.setWordWrap(True)
        self.art_label.setStyleSheet(
            f"color: {r_color}; font-size: 11px; font-weight: 700; "
            f"background-color: #141923; border: 1px dashed {r_color}; border-radius: 4px; padding: 6px;"
        )

    def _render_sockets(self, parsed: ParsedItem | None, socket_icons: list[str]) -> None:
        self._clear_layout(self.sockets_row)
        self._current_socket_urls = list(socket_icons)
        total_sockets = (parsed.rune_sockets if parsed else 0)
        is_augment_item = parsed is not None and parsed.rarity == "Currency" and total_sockets == 0
        rune_count = (
            0
            if is_augment_item
            else sum(1 for m in (parsed.mods if parsed else []) if m.origin == ModOrigin.RUNE)
        )
        count = max(len(socket_icons), total_sockets, rune_count)
        for idx in range(min(count, 4)):
            lbl = QLabel()
            lbl.setFixedSize(24, 24)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            s_url = socket_icons[idx] if idx < len(socket_icons) else ""
            if s_url:
                cached = self._fetcher.get_cached(s_url)
                if cached:
                    pix = QPixmap()
                    if pix.loadFromData(cached) and not pix.isNull():
                        lbl.setPixmap(
                            pix.scaled(
                                22,
                                22,
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation,
                            )
                        )
                        lbl.setStyleSheet(
                            "background-color: #151B27; border: 1px solid #6E5828; border-radius: 12px;"
                        )
                        self.sockets_row.addWidget(lbl)
                        continue
                self._fetcher.fetch_async(s_url)
            filled = idx < max(len(socket_icons), rune_count)
            lbl.setText("◆" if filled else "◇")
            lbl.setStyleSheet(
                "color: #E7C067; background-color: #151B27; border: 1px solid #4A5368; border-radius: 12px; font-size: 11px;"
                if filled
                else "color: #5C667D; background-color: #121620; border: 1px solid #2D3548; border-radius: 12px; font-size: 11px;"
            )
            self.sockets_row.addWidget(lbl)

    def _on_icon_ready(self, url: str, data: bytes) -> None:
        try:
            if not self.isVisible() and url != self._current_icon_url and url not in self._current_socket_urls:
                return
            pix = QPixmap()
            if not pix.loadFromData(data) or pix.isNull():
                return
            if url == self._current_icon_url:
                self.art_label.setStyleSheet("")
                self.art_label.setText("")
                self.art_label.setPixmap(
                    pix.scaled(
                        82,
                        154,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            if url in self._current_socket_urls:
                for idx, s_url in enumerate(self._current_socket_urls):
                    if s_url == url and idx < self.sockets_row.count():
                        item = self.sockets_row.itemAt(idx)
                        w = item.widget() if item else None
                        if isinstance(w, QLabel):
                            w.setText("")
                            w.setPixmap(
                                pix.scaled(
                                    22,
                                    22,
                                    Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation,
                                )
                            )
                            w.setStyleSheet(
                                "background-color: #151B27; border: 1px solid #6E5828; border-radius: 12px;"
                            )
        except RuntimeError:
            return

    def _build_properties_html(self, parsed: ParsedItem | None) -> str:
        if parsed is None:
            return ""
        lines: list[str] = []
        if parsed.display_properties:
            for pname, vals in parsed.display_properties:
                esc_name = html.escape(pname)
                if not vals:
                    lines.append(f"<span style='color:#9AA3B5;'>{esc_name}</span>")
                elif re.search(r"\{(\d+)\}", pname):
                    def _sub_arg(m: re.Match[str], _vals: list[tuple[str, int]] = vals) -> str:
                        idx = int(m.group(1))
                        if 0 <= idx < len(_vals):
                            v_str, v_type = _vals[idx]
                            color = PROPERTY_VALUE_COLORS.get(int(v_type), "#E7EAF2")
                            return f"<span style='color:{color};font-weight:600;'>{html.escape(v_str)}</span>"
                        return ""

                    formatted_html = re.sub(r"\{(\d+)\}", _sub_arg, esc_name)
                    lines.append(f"<span style='color:#9AA3B5;'>{formatted_html}</span>")
                else:
                    rendered_vals: list[str] = []
                    for v_str, v_type in vals:
                        color = PROPERTY_VALUE_COLORS.get(int(v_type), "#E7EAF2")
                        rendered_vals.append(f"<span style='color:{color};font-weight:600;'>{html.escape(v_str)}</span>")
                    lines.append(f"<span style='color:#9AA3B5;'>{esc_name}:</span> {', '.join(rendered_vals)}")
        else:
            if parsed.item_class:
                lines.append(f"<span style='color:#9AA3B5;'>{html.escape(parsed.item_class)}</span>")
            if parsed.quality > 0:
                lines.append(
                    f"<span style='color:#9AA3B5;'>Quality:</span> "
                    f"<span style='color:#8899FF;font-weight:600;'>+{parsed.quality}%</span>"
                )
            if parsed.weapon is not None:
                w = parsed.weapon
                if w.phys_dps > 0:
                    lines.append(
                        f"<span style='color:#9AA3B5;'>Physical DPS:</span> "
                        f"<span style='color:#E7EAF2;font-weight:600;'>{w.phys_dps:.1f}</span>"
                    )
                if w.ele_dps > 0:
                    lines.append(
                        f"<span style='color:#9AA3B5;'>Elemental DPS:</span> "
                        f"<span style='color:#F2D04B;font-weight:600;'>{w.ele_dps:.1f}</span>"
                    )
                if w.aps > 0:
                    lines.append(
                        f"<span style='color:#9AA3B5;'>Attacks per Second:</span> "
                        f"<span style='color:#E7EAF2;font-weight:600;'>{w.aps:.2f}</span>"
                    )
                if w.crit_chance > 0:
                    lines.append(
                        f"<span style='color:#9AA3B5;'>Critical Hit Chance:</span> "
                        f"<span style='color:#E7EAF2;font-weight:600;'>{w.crit_chance:.2f}%</span>"
                    )
            if parsed.armour is not None:
                a = parsed.armour
                for label, val in (
                    ("Armour", a.armour),
                    ("Evasion Rating", a.evasion),
                    ("Energy Shield", a.energy_shield),
                    ("Block Chance", a.block_chance),
                    ("Spirit", a.spirit),
                ):
                    if val > 0:
                        suffix = "%" if label == "Block Chance" else ""
                        val_txt = f"{int(val)}{suffix}" if float(val).is_integer() else f"{val:.1f}{suffix}"
                        lines.append(
                            f"<span style='color:#9AA3B5;'>{label}:</span> "
                            f"<span style='color:#E7EAF2;font-weight:600;'>{val_txt}</span>"
                        )
        return "<br>".join(lines)

    def _build_requirements_html(self, parsed: ParsedItem | None, ilvl: int | None) -> str:
        parts: list[str] = []
        lvl_val = parsed.item_level if (parsed and parsed.item_level is not None) else ilvl
        if lvl_val is not None and lvl_val > 0:
            parts.append(
                f"<span style='color:#939DB5;'>{html.escape(t('preview.ilvl'))}:</span> "
                f"<span style='color:#E7EAF2;font-weight:600;'>{lvl_val}</span>"
            )
        if parsed is not None:
            reqs: list[str] = []
            if parsed.req_level and parsed.req_level > 0:
                reqs.append(
                    f"{html.escape(t('preview.req_level'))} "
                    f"<span style='color:#E7EAF2;font-weight:600;'>{parsed.req_level}</span>"
                )
            if parsed.req_str and parsed.req_str > 0:
                reqs.append(f"<span style='color:#E7EAF2;font-weight:600;'>{parsed.req_str}</span> Str")
            if parsed.req_dex and parsed.req_dex > 0:
                reqs.append(f"<span style='color:#E7EAF2;font-weight:600;'>{parsed.req_dex}</span> Dex")
            if parsed.req_int and parsed.req_int > 0:
                reqs.append(f"<span style='color:#E7EAF2;font-weight:600;'>{parsed.req_int}</span> Int")
            if reqs:
                parts.append(f"<span style='color:#939DB5;'>{html.escape(t('preview.requires'))}:</span> {', '.join(reqs)}")
        return "<br>".join(parts)

    def _build_summary_stats(self, parsed: ParsedItem | None) -> str:
        if parsed is None:
            return ""
        if parsed.weapon is not None and parsed.weapon.total_dps > 0:
            w = parsed.weapon
            parts = [f"DPS {w.total_dps:.1f}"]
            if w.phys_dps > 0:
                parts.append(f"pDPS {w.phys_dps:.1f}")
            if w.ele_dps > 0:
                parts.append(f"eDPS {w.ele_dps:.1f}")
            return "  ·  ".join(parts)
        if parsed.armour is not None:
            a = parsed.armour
            parts: list[str] = []
            if a.armour > 0:
                parts.append(f"AR {int(a.armour)}")
            if a.evasion > 0:
                parts.append(f"EV {int(a.evasion)}")
            if a.energy_shield > 0:
                parts.append(f"ES {int(a.energy_shield)}")
            if a.spirit > 0:
                parts.append(f"SP {int(a.spirit)}")
            return "  ·  ".join(parts)
        return ""

    def set_listing(self, listing: TradeListing) -> None:
        parsed = listing.parsed_item
        rarity = parsed.rarity if parsed else "Rare"
        r_color = RARITY_COLORS.get(rarity, "#FFFF77")
        hdr_bg, hdr_border = _RARITY_HEADER_BG.get(rarity, ("#231C0F", "#6E5828"))

        self.setStyleSheet(
            f"""
            #ItemPreviewPopup {{
                background-color: #0B0D12;
                border: 1px solid {hdr_border};
                border-radius: 5px;
            }}
            #PreviewArtBox {{
                background-color: #0F131B;
                border: 1px solid #242B3A;
                border-radius: 4px;
            }}
            #PreviewHeader {{
                background-color: {hdr_bg};
                border-bottom: 1px solid {hdr_border};
                border-top-right-radius: 4px;
            }}
            #PreviewFooter {{
                background-color: #11151E;
                border-top: 1px solid #262E40;
                border-bottom-right-radius: 4px;
            }}
            """
        )

        # İsim & Taban
        if parsed is not None:
            primary_name = parsed.name or parsed.base_type or listing.item_name or t("overlay.item_fallback")
            secondary_base = parsed.base_type if (parsed.name and parsed.base_type and parsed.base_type != parsed.name) else ""
        else:
            primary_name = listing.item_name or t("overlay.item_fallback")
            secondary_base = ""

        self.title_lbl.setText(primary_name)
        self.title_lbl.setStyleSheet(f"color: {r_color}; font-size: 14px; font-weight: 700;")
        if secondary_base:
            self.base_lbl.setText(secondary_base)
            self.base_lbl.setStyleSheet(f"color: {r_color}; font-size: 12px; font-weight: 600;")
            self.base_lbl.setVisible(True)
        else:
            self.base_lbl.setVisible(False)

        age_txt = listing.age_text or "?"
        self.listed_lbl.setText(t("preview.listed_age", age=age_txt))
        self.summary_stat_lbl.setText(self._build_summary_stats(parsed))

        # Sanat görseli & Soket ikonları
        icon_url = listing.icon_url or (parsed.icon_url if parsed else None)
        self._render_pixmap_or_fallback(icon_url, rarity, parsed.item_class if parsed else "")
        socket_icons = parsed.socket_icons if parsed else []
        self._render_sockets(parsed, socket_icons)
        if parsed and parsed.rune_sockets > 0:
            self.art_meta_lbl.setText(t("overlay.sockets_meta", n=parsed.rune_sockets))
            self.art_meta_lbl.setVisible(True)
        else:
            self.art_meta_lbl.setVisible(False)

        # Properties & Requirements
        props_html = self._build_properties_html(parsed)
        self.props_lbl.setText(props_html)
        self.props_lbl.setVisible(bool(props_html))

        req_html = self._build_requirements_html(parsed, listing.item_level)
        self.req_lbl.setText(req_html)
        self.req_lbl.setVisible(bool(req_html))

        # Rune / Enchant / Implicit / Granted Skills
        imp_lines: list[str] = []
        if parsed is not None:
            for mod in parsed.mods:
                low_txt = mod.clean_text.strip().lower()
                if low_txt.startswith("grants skill:"):
                    sk_rest = mod.clean_text.strip()[len("grants skill:"):].strip()
                    imp_lines.append(
                        f"<span style='color:#E7C067;font-weight:700;'>"
                        f"{html.escape(t('preview.grants_skill'))}: {html.escape(sk_rest)}</span>"
                    )
                elif mod.origin == ModOrigin.RUNE:
                    clean_m = mod.clean_text.strip()
                    if clean_m.endswith(":"):
                        imp_lines.append(
                            f"<span style='color:#E7C067;font-weight:700;'>{html.escape(clean_m)}</span>"
                        )
                    else:
                        imp_lines.append(
                            f"<span style='color:#D7BE7A;'>◆</span> "
                            f"<span style='color:#A6D8FF;'>{html.escape(mod.clean_text)}</span>"
                        )
                elif mod.origin == ModOrigin.ENCHANT:
                    clean_m = mod.clean_text.strip()
                    if clean_m.lower().startswith("allocates "):
                        from ..i18n import get_language
                        from ..notable_passives import resolve_notable_from_text

                        nb = resolve_notable_from_text(clean_m)
                        if nb is not None:
                            lang = get_language()
                            hdr = (
                                f"<span style='color:#D8A8FF;font-weight:700;'>"
                                f"✦ Allocates {html.escape(nb.name)}</span>"
                            )
                            if lang == "tr" and nb.tr_name and nb.tr_name.lower() != nb.name.lower():
                                hdr += f" <span style='color:#B494E0;'>({html.escape(nb.tr_name)})</span>"
                            imp_lines.append(hdr)
                            eff_lines = (nb.stats_tr if (lang == "tr" and nb.stats_tr) else nb.stats_en)[:3]
                            for st_ln in eff_lines:
                                if st_ln:
                                    imp_lines.append(
                                        f"<span style='color:#9BB6E8;font-size:10px;'>"
                                        f"&nbsp;&nbsp;↳ {html.escape(st_ln)}</span>"
                                    )
                            continue
                    imp_lines.append(f"<span style='color:#B4C8FF;'>{html.escape(mod.clean_text)}</span>")
                elif mod.origin == ModOrigin.IMPLICIT:
                    imp_lines.append(f"<span style='color:#8899FF;'>{html.escape(mod.clean_text)}</span>")
        imp_html = "<br>".join(imp_lines)
        self.implicits_lbl.setText(imp_html)
        self.implicits_lbl.setVisible(bool(imp_html))
        self.divider_top.setVisible(bool(props_html or req_html))

        sec_descr_txt = (parsed.sec_descr_text.strip() if parsed and parsed.sec_descr_text else "")
        self.sec_descr_lbl.setText(sec_descr_txt)
        self.sec_descr_lbl.setVisible(bool(sec_descr_txt))

        descr_txt = (parsed.descr_text.strip() if parsed and parsed.descr_text else "")
        if descr_txt:
            descr_html = "<br>".join(html.escape(ln) for ln in descr_txt.splitlines() if ln.strip())
            self.descr_lbl.setText(descr_html)
            self.descr_lbl.setVisible(bool(descr_html))
        else:
            descr_html = ""
            self.descr_lbl.setText("")
            self.descr_lbl.setVisible(False)

        flavour_lines = [ln.strip() for ln in (parsed.flavour_text if parsed else []) if ln.strip()]
        if flavour_lines:
            flavour_html = "<br>".join(html.escape(ln) for ln in flavour_lines)
            self.flavour_lbl.setText(flavour_html)
            self.flavour_lbl.setVisible(True)
        else:
            flavour_html = ""
            self.flavour_lbl.setText("")
            self.flavour_lbl.setVisible(False)

        # Explicit / Fractured / Desecrated / Crafted mod tablosu + P#/S#
        self._clear_layout(self.mods_grid)
        main_mods = [
            m
            for m in (parsed.mods if parsed else [])
            if m.origin in (ModOrigin.FRACTURED, ModOrigin.EXPLICIT, ModOrigin.DESECRATED, ModOrigin.CRAFTED)
            and not m.clean_text.strip().lower().startswith("grants skill:")
        ]
        row_idx = 0
        for mod in main_mods:
            if mod.origin == ModOrigin.FRACTURED:
                m_color = "#A8935B"
                prefix_lbl = ""
            elif mod.origin == ModOrigin.DESECRATED:
                m_color = "#5CE09A"
                prefix_lbl = "[DESEC] "
            elif mod.origin == ModOrigin.CRAFTED:
                m_color = "#B8DAF0"
                prefix_lbl = ""
            else:
                m_color = "#8899FF"
                prefix_lbl = ""

            is_t1_explicit = mod.origin == ModOrigin.EXPLICIT and mod.tier == 1
            if is_t1_explicit:
                mod_lbl = QLabel(
                    f"<span style='color:#F8D476;font-weight:700;'>★</span> "
                    f"<span style='color:{m_color};'>{html.escape(prefix_lbl + mod.clean_text)}</span>"
                )
                mod_lbl.setTextFormat(Qt.TextFormat.RichText)
            else:
                mod_lbl = QLabel(f"{prefix_lbl}{mod.clean_text}")
            mod_lbl.setWordWrap(True)
            mod_lbl.setStyleSheet(f"color: {m_color}; font-size: 11px;")
            self.mods_grid.addWidget(mod_lbl, row_idx, 0)

            tier_txt = ""
            tier_color = "#7D879E"
            if mod.affix_type == "prefix" and mod.tier is not None:
                tier_txt = f"P{mod.tier}"
                tier_color = "#E06C75"
            elif mod.affix_type == "suffix" and mod.tier is not None:
                tier_txt = f"S{mod.tier}"
                tier_color = "#61AFEF"
            elif mod.tier is not None:
                tier_txt = f"T{mod.tier}"
                tier_color = "#9DA7BE"

            if tier_txt:
                t_lbl = QLabel(tier_txt)
                t_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                t_lbl.setFixedWidth(34)
                t_lbl.setStyleSheet(f"color: {tier_color}; font-size: 11px; font-weight: 700;")
                self.mods_grid.addWidget(t_lbl, row_idx, 1)

            row_idx += 1

        if parsed and parsed.unrevealed_desecrated:
            unrev_lbl = QLabel(t("dash.craft.unrev_row"))
            unrev_lbl.setWordWrap(True)
            unrev_lbl.setStyleSheet("color: #5CE09A; font-size: 11px; font-style: italic;")
            self.mods_grid.addWidget(unrev_lbl, row_idx, 0)
            row_idx += 1

        has_other_details = bool(imp_html or sec_descr_txt or descr_html or flavour_html)
        if row_idx == 0 and not has_other_details:
            none_lbl = QLabel(t("preview.no_mods"))
            none_lbl.setStyleSheet("color: #6B748A; font-size: 11px; font-style: italic;")
            self.mods_grid.addWidget(none_lbl, 0, 0)
            self.mods_widget.setVisible(True)
        else:
            self.mods_widget.setVisible(row_idx > 0)

        self.divider_mid.setVisible(bool(imp_html) and (self.mods_widget.isVisible() or bool(sec_descr_txt)))

        is_corrupted = listing.corrupted or (parsed.corrupted if parsed else False)
        self.corrupted_lbl.setText(t("preview.corrupted"))
        self.corrupted_lbl.setVisible(is_corrupted)

        self.divider_bottom.setVisible(bool(descr_html or flavour_html))

        # Footer fiyat & satıcı
        orig_amt = (
            int(listing.original_amount)
            if listing.original_amount == int(listing.original_amount)
            else round(listing.original_amount, 2)
        )
        price_token = f"{orig_amt} {listing.original_currency}"
        price_parts = [f"<span style='color:#F3CA63;'>{html.escape(price_token)}</span>"]
        if listing.original_currency.lower() not in ("exalted", "exalt", "ex"):
            price_parts.append(f"<span style='color:#A3ABB8;'>(≈ {html.escape(format_exalted(listing.exalted_value))})</span>")
        note = listing.note or (parsed.note if parsed else None)
        if note and price_token.lower() not in note.lower():
            price_parts.append(f"<span style='color:#C9B57C;'>{html.escape(note)}</span>")
        if listing.gold_fee is not None and listing.gold_fee > 0:
            price_parts.append(
                f"<span style='color:#E6B84D;'>· {html.escape(t('preview.fee', gold=listing.gold_fee))}</span>"
            )
        self.price_lbl.setText(" ".join(price_parts))

        sale_tag = t("overlay.sale.instant") if listing.sale_type == "securable" else t("overlay.sale.whisper")
        self.seller_lbl.setText(f"{t('preview.seller', seller=listing.seller)} · {sale_tag}")
        self.seller_lbl.setStyleSheet("color: #AEB7CC; font-size: 11px;")
        self.adjustSize()

    def _position_near(self, anchor_global_rect: QRect, *, prefer_left: bool = False) -> None:
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor_global_rect.center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        w = max(self.width(), self.sizeHint().width())
        h = max(self.height(), self.sizeHint().height())

        margin = 12
        edge_pad = 8
        right_x = anchor_global_rect.right() + margin
        left_x = anchor_global_rect.left() - w - margin
        fits_right = right_x + w <= avail.right() - edge_pad
        fits_left = left_x >= avail.left() + edge_pad

        if prefer_left:
            if fits_left:
                x = left_x
            elif fits_right:
                x = right_x
            else:
                x = avail.left() + edge_pad
        else:
            if fits_right:
                x = right_x
            elif fits_left:
                x = left_x
            else:
                x = max(avail.left() + edge_pad, min(right_x, avail.right() - w - edge_pad))

        y = anchor_global_rect.top() - 24
        max_y = max(avail.top() + edge_pad, avail.bottom() - h - edge_pad)
        y = max(avail.top() + edge_pad, min(y, max_y))

        self.move(x, y)
        if not self.isVisible():
            self.show()

    def show_for_listing(
        self,
        listing: TradeListing,
        anchor_global_rect: QRect,
        *,
        prefer_left: bool = False,
    ) -> None:
        self.set_listing(listing)
        self._position_near(anchor_global_rect, prefer_left=prefer_left)

    def show_for_item(
        self,
        item: ParsedItem,
        slot_title: str,
        anchor_global_rect: QRect,
        *,
        prefer_left: bool = False,
    ) -> None:
        """Paperdoll üzerinde giyili eşyanın tam PoE 2 önizleme kartını gösterir."""
        pseudo_listing = TradeListing(
            listing_id="equipped",
            seller="",
            indexed="",
            age_text="",
            original_amount=0.0,
            original_currency="exalted",
            exalted_value=0.0,
            divine_value=0.0,
            item_name=item.name or item.base_type,
            item_level=item.item_level or None,
            corrupted=item.corrupted,
            parsed_item=item,
            icon_url=item.icon_url or "",
        )
        self.set_listing(pseudo_listing)
        self.listed_lbl.setText(slot_title)
        self.price_lbl.setText(
            f"<span style='color:#D7BE7A;font-weight:700;'>"
            f"{html.escape(t('preview.equipped_tag'))}</span>"
        )
        self.seller_lbl.setText(
            html.escape(t("preview.equipped_slot", slot=slot_title))
        )
        self._position_near(anchor_global_rect, prefer_left=prefer_left)

    def show_for_market_quote(
        self,
        quote: EconomyQuote,
        item: ParsedItem,
        anchor_global_rect: QRect,
        *,
        source_label: str = "",
        loading: bool = False,
        prefer_left: bool = False,
    ) -> None:
        """Piyasa Gezgini detay ikonu/başlığı üzerinde PoE 2 eşya önizlemesi ve piyasa özeti gösterir."""
        pseudo_listing = TradeListing(
            listing_id="market_quote",
            seller="",
            indexed="",
            age_text="",
            original_amount=0.0,
            original_currency="exalted",
            exalted_value=0.0,
            divine_value=0.0,
            item_name=item.name or quote.name,
            item_level=item.item_level or None,
            corrupted=bool(item.corrupted or quote.corrupted),
            parsed_item=item,
            icon_url=item.icon_url or quote.icon_url or "",
        )
        self.set_listing(pseudo_listing)

        # Header meta: kategori + 7g değişim, hacim / ilan sayısı
        meta_parts = [category_label(quote.category)]
        if quote.change_7d is not None:
            sign = "+" if quote.change_7d > 0 else ""
            meta_parts.append(f"{sign}{quote.change_7d:.1f}%")
        self.listed_lbl.setText(" · ".join(p for p in meta_parts if p))

        if not self.summary_stat_lbl.text():
            if quote.listing_count is not None:
                self.summary_stat_lbl.setText(t("dash.mkt.listings", n=quote.listing_count))
            elif quote.volume_exalted is not None:
                self.summary_stat_lbl.setText(t("dash.mkt.volume", vol=f"{quote.volume_exalted:,.0f}"))

        # Footer: piyasa fiyatı + kaynak / yükleniyor durumu
        price_parts: list[str] = []
        if quote.exalted_value and quote.exalted_value > 0:
            price_parts.append(
                f"<span style='color:#F3CA63;'>{html.escape(format_exalted(quote.exalted_value))}</span>"
            )
        if quote.divine_value and quote.divine_value > 0:
            price_parts.append(
                f"<span style='color:#CFD6E6;'>· {html.escape(format_divine(quote.divine_value))}</span>"
            )
        if quote.chaos_value and quote.chaos_value > 0:
            price_parts.append(
                f"<span style='color:#9DA7BE;'>· {quote.chaos_value:.1f} C</span>"
            )
        self.price_lbl.setText(" ".join(price_parts) if price_parts else "—")

        if loading:
            self.seller_lbl.setText(t("preview.loading_details"))
            self.seller_lbl.setStyleSheet("color: #D7BE7A; font-size: 11px; font-style: italic;")
        else:
            src_txt = source_label or quote.source or "poe.ninja"
            self.seller_lbl.setText(t("preview.market_source", src=src_txt))
            self.seller_lbl.setStyleSheet("color: #AEB7CC; font-size: 11px;")

        self._position_near(anchor_global_rect, prefer_left=prefer_left)

    def hide_preview(self) -> None:
        if self.isVisible():
            self.hide()

    def closeEvent(self, event) -> None:
        try:
            self._fetcher.icon_ready.disconnect(self._on_icon_ready)
        except (RuntimeError, TypeError):
            pass
        super().closeEvent(event)
