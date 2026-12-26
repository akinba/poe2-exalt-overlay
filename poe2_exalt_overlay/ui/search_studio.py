"""Uygulama genelinde ortak kullanılan PoE 2 arama, stat satırı ve akıllı Vaal/Unique/Magic/Rare çip bileşenleri."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCompleter,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

from ..i18n import get_language, t
from ..notable_passives import (
    ANOINTS_ENCHANT_STAT_ID,
    NotablePassive,
    format_notable_display,
    format_notable_tooltip,
    get_notable_by_id,
    resolve_notable_from_text,
    search_notables,
)
from ..smart_search_presets import (
    ItemCatalogSuggester,
    ItemSuggestion,
    SmartPresetChip,
    get_smart_presets,
    load_item_catalog_suggester,
    strip_suggestion_suffix,
)
from ..stat_matcher import WEIGHTED_SPIRIT_STAT_ID
from .passive_tree_dialog import PassiveTreePickerDialog
from .theme import DarkDoubleSpinBox


def _tr(key: str, fallback: str, **kwargs: Any) -> str:
    val = t(key, **kwargs)
    if val == key:
        try:
            return fallback.format(**kwargs) if kwargs else fallback
        except Exception:
            return fallback
    return val


class _OptionalBoundSpinBox(DarkDoubleSpinBox):
    """Boş ('Min'/'Maks') değerindeyken + butonuna basıldığında -99994 yerine 0'dan başlatan spinbox."""

    def stepBy(self, steps: int) -> None:  # noqa: N802
        if self.value() <= -99998.5:
            if steps > 0:
                self.setValue(0.0)
            return
        super().stepBy(steps)


@dataclass
class UnifiedStatSpec:
    stat_id: str = ""
    filter_kind: str = ""
    min_val: float | None = None
    max_val: float | None = None
    display: str = ""
    option_id: int | None = None
    option_text: str = ""
    invert: bool = False


class _ItemNameCompleter(QCompleter):
    """Tamamlama seçildiğinde '[Base · ...]' / '[Unique · ...]' etiketini metne yazmadan temiz eşya adını döndürür."""

    def __init__(self, display_map: dict[str, ItemSuggestion], model: QStringListModel, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self._display_map = display_map

    def pathFromIndex(self, index) -> str:  # noqa: N802
        disp = super().pathFromIndex(index)
        sug = self._display_map.get(disp)
        if sug is not None:
            return sug.query_text
        return strip_suggestion_suffix(disp)


class SharedItemNameEdit(QLineEdit):
    """525 Unique + 2.516 taban eşya için bulanık (typo-toleranslı) otomatik tamamlamalı arama kutusu."""

    item_picked = Signal(object)  # ItemSuggestion

    def __init__(
        self,
        suggester: ItemCatalogSuggester | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._suggester = suggester or load_item_catalog_suggester()
        self._item_class = ""
        self._rarity = "any"
        self._display_map: dict[str, ItemSuggestion] = {}

        self._model = QStringListModel(self)
        self._completer = _ItemNameCompleter(self._display_map, self._model, self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._completer.setMaxVisibleItems(14)
        self.setCompleter(self._completer)

        self._completer.activated.connect(self._on_completer_activated)
        self.textEdited.connect(self._on_text_edited)

    def set_scope(self, item_class: str = "", rarity: str = "any") -> None:
        self._item_class = (item_class or "").strip()
        self._rarity = (rarity or "any").strip().lower()

    def is_known_name(self, text: str | None = None) -> bool:
        val = self.text() if text is None else text
        return self._suggester.is_known_name(strip_suggestion_suffix(val))

    def lookup(self, text: str | None = None) -> ItemSuggestion | None:
        val = self.text() if text is None else text
        return self._suggester.lookup(strip_suggestion_suffix(val))

    def best_typo_match(self, text: str | None = None) -> ItemSuggestion | None:
        val = self.text() if text is None else text
        return self._suggester.best_typo_match(
            strip_suggestion_suffix(val), item_class=self._item_class, rarity=self._rarity
        )

    def _on_text_edited(self, text: str) -> None:
        q = strip_suggestion_suffix(text)
        if not q:
            self._display_map.clear()
            self._model.setStringList([])
            return
        hits = self._suggester.suggest(
            q, item_class=self._item_class, rarity=self._rarity, limit=18
        )
        self._display_map.clear()
        self._display_map.update({h.display: h for h in hits})
        self._model.setStringList([h.display for h in hits])
        if hits:
            self._completer.complete()

    def _on_completer_activated(self, display_text: str) -> None:
        sug = self._display_map.get(display_text)
        clean_text = sug.query_text if sug is not None else strip_suggestion_suffix(display_text)
        self.blockSignals(True)
        self.setText(clean_text)
        self.blockSignals(False)
        if sug is not None:
            self.item_picked.emit(sug)
        else:
            self.textChanged.emit(clean_text)


class SharedCorruptToggle(QPushButton):
    """3 durumlu Vaal/Corrupted anahtarı: '' (Farketmez) -> 'true' (Corrupted) -> 'false' (Temiz/Vaal Adayı)."""

    state_changed = Signal(str)

    _STATES = ("", "true", "false")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = ""
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._cycle)
        self.retranslate_ui()

    def corrupt_state(self) -> str:
        return self._state

    def set_corrupt_state(self, state: str, *, emit_signal: bool = False) -> None:
        s = (state or "").strip().lower()
        if s not in self._STATES:
            s = ""
        self._state = s
        self.retranslate_ui()
        if emit_signal:
            self.state_changed.emit(self._state)

    def _cycle(self) -> None:
        idx = self._STATES.index(self._state)
        self._state = self._STATES[(idx + 1) % len(self._STATES)]
        self.retranslate_ui()
        self.state_changed.emit(self._state)

    def retranslate_ui(self) -> None:
        if self._state == "true":
            self.setText(f"● {_tr('studio.corrupt.yes', 'Corrupted (Vaal)')}")
            self.setToolTip(_tr("studio.corrupt.yes_tip", "Sadece Vaal Orb atılmış Corrupted eşyaları getir (değiştirmek için tıkla)"))
            self.setStyleSheet(
                "QPushButton { background: #311B2E; border: 1.5px solid #D97BE3; border-radius: 5px; "
                "color: #F5C2FA; font-size: 11px; font-weight: 700; padding: 0 9px; }"
                "QPushButton:hover { background: #3F223B; border-color: #F5C2FA; }"
            )
        elif self._state == "false":
            self.setText(f"● {_tr('studio.corrupt.no', 'Temiz (Vaal Adayı)')}")
            self.setToolTip(_tr("studio.corrupt.no_tip", "Sadece Corrupted olmayan temiz eşyaları getir (Vaal/craft için)"))
            self.setStyleSheet(
                "QPushButton { background: #123326; border: 1.5px solid #6EE7A8; border-radius: 5px; "
                "color: #A7F3D0; font-size: 11px; font-weight: 700; padding: 0 9px; }"
                "QPushButton:hover { background: #174232; border-color: #BBF7D0; }"
            )
        else:
            self.setText(f"○ {_tr('studio.corrupt.any', 'Corrupt: Tümü')}")
            self.setToolTip(_tr("studio.corrupt.any_tip", "Tıkla: Corrupted (Vaal) → Temiz (Vaal Adayı) → Tümü"))
            self.setStyleSheet(
                "QPushButton { background: #141821; border: 1px solid #30384A; border-radius: 5px; "
                "color: #8E97AD; font-size: 11px; font-weight: 500; padding: 0 9px; }"
                "QPushButton:hover { border-color: #D97BE3; color: #E2D5E8; }"
            )


class SharedStatChipsBar(QWidget):
    """(Kategori, Nadirlik, Unique Adı) bağlamına göre anlık güncellenen tek tık akıllı stat & Vaal çipleri."""

    chip_clicked = Signal(object)  # SmartPresetChip

    _GROUP_STYLE: dict[str, str] = {
        "VAAL": (
            "QPushButton { background: #261829; border: 1px solid #9652A3; border-radius: 10px; "
            "color: #EDB8F7; font-size: 10px; font-weight: 700; padding: 2px 9px; }"
            "QPushButton:hover { background: #37223B; border-color: #E3A0F2; color: #FFFFFF; }"
        ),
        "UNIQUE": (
            "QPushButton { background: #2A2012; border: 1px solid #A67B30; border-radius: 10px; "
            "color: #F6CF75; font-size: 10px; font-weight: 700; padding: 2px 9px; }"
            "QPushButton:hover { background: #3B2D18; border-color: #FFE08A; color: #FFFFFF; }"
        ),
        "MAGIC": (
            "QPushButton { background: #152236; border: 1px solid #4A78B8; border-radius: 10px; "
            "color: #9EC5FF; font-size: 10px; font-weight: 700; padding: 2px 9px; }"
            "QPushButton:hover { background: #1D304D; border-color: #A8CCFF; color: #FFFFFF; }"
        ),
        "RARE": (
            "QPushButton { background: #1B2230; border: 1px solid #43506B; border-radius: 10px; "
            "color: #DCE5F5; font-size: 10px; font-weight: 600; padding: 2px 9px; }"
            "QPushButton:hover { background: #263046; border-color: #F3CA63; color: #FFE394; }"
        ),
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._item_class = ""
        self._rarity = "any"
        self._unique_name = ""

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self.prefix_lbl = QLabel(_tr("studio.chips.label", "Hızlı:"))
        self.prefix_lbl.setStyleSheet("color:#8E97AD;font-size:10px;font-weight:700;background:transparent;")
        outer.addWidget(self.prefix_lbl)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFixedHeight(28)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._inner = QWidget()
        self._inner.setStyleSheet("background: transparent;")
        self._lay = QHBoxLayout(self._inner)
        self._lay.setContentsMargins(0, 1, 0, 1)
        self._lay.setSpacing(5)
        self._scroll.setWidget(self._inner)
        outer.addWidget(self._scroll, 1)

        self.update_context("", "any", "")

    def update_context(self, item_class: str = "", rarity: str = "any", unique_name: str = "") -> None:
        self._item_class = (item_class or "").strip()
        self._rarity = (rarity or "any").strip().lower()
        self._unique_name = (unique_name or "").strip()
        self.prefix_lbl.setText(_tr("studio.chips.label", "Hızlı:"))

        while self._lay.count():
            it = self._lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        chips = get_smart_presets(self._item_class, self._rarity, self._unique_name)
        for ch in chips:
            btn = QPushButton(ch.label())
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(22)
            btn.setStyleSheet(self._GROUP_STYLE.get(ch.group_tag, self._GROUP_STYLE["RARE"]))
            tip = ch.tooltip()
            if tip:
                btn.setToolTip(tip)
            btn.clicked.connect(lambda _c=False, chip=ch: self.chip_clicked.emit(chip))
            self._lay.addWidget(btn)
        self._lay.addStretch(1)

    def retranslate_ui(self) -> None:
        self.update_context(self._item_class, self._rarity, self._unique_name)


class SharedStatFilterRow(QWidget):
    """Tüm sekmelerde ortak kullanılabilen TR/EN/ZH stat arama + DarkDoubleSpinBox Min/Maks satırı."""

    removed = Signal(object)
    changed = Signal()

    _MANUAL_PREFIXES = (
        "explicit.", "implicit.", "pseudo.", "enchant.", "crafted.",
        "fractured.", "skill.", "rune.", "desecrated.", "sanctum.",
        "ultimatum.", "veiled.", "delve.",
    )

    def __init__(
        self,
        entries: list[dict[str, Any]],
        *,
        stat_id: str = "",
        filter_kind: str = "",
        min_val: float | None = None,
        max_val: float | None = None,
        option_id: int | None = None,
        option_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._entries = entries
        self._display_to_entry: dict[str, dict[str, Any]] = {}
        self._sid_to_display: dict[str, str] = {}
        self._kind_to_display: dict[str, str] = {}
        self._selected_sid = ""
        self._selected_kind = ""
        self._invert = False
        self._option_id: int | None = int(option_id) if option_id is not None else None
        self._option_text = (option_text or "").strip()
        self._option_mode = False
        self._notable_by_display: dict[str, NotablePassive] = {}

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 1, 0, 1)
        lay.setSpacing(6)

        self.tag_lbl = QLabel("STAT")
        self.tag_lbl.setFixedWidth(56)
        self.tag_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tag_lbl.setStyleSheet(
            "background:#1A2030;border:1px solid #30394E;border-radius:4px;"
            "color:#9DA7BE;font-size:9px;font-weight:700;padding:2px 4px;"
        )
        lay.addWidget(self.tag_lbl)

        self.stat_edit = QLineEdit()
        self.stat_edit.setPlaceholderText(t("live.flt.stat_ph"))
        self.stat_edit.setFixedHeight(26)
        self._completer_model = QStringListModel(self)
        self._completer = QCompleter(self._completer_model, self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._completer.setMaxVisibleItems(12)
        self.stat_edit.setCompleter(self._completer)
        self._completer.activated.connect(self._on_completer_pick)
        self.stat_edit.textEdited.connect(self._update_suggestions)
        lay.addWidget(self.stat_edit, 1)

        self.min_spin = _OptionalBoundSpinBox()
        self.min_spin.setRange(-99999.0, 99999.0)
        self.min_spin.setDecimals(1)
        self.min_spin.setSingleStep(5.0)
        self.min_spin.setSpecialValueText(t("live.flt.min_ph"))
        self.min_spin.setFixedSize(96, 26)
        self.min_spin.setToolTip(_tr("studio.stat.min_tip", "Alt sınır (min). Boş bırakmak için minimuma çek veya 'Min'"))
        self.min_spin.setValue(float(min_val) if min_val is not None else -99999.0)
        self.min_spin.valueChanged.connect(lambda _v: self.changed.emit())
        lay.addWidget(self.min_spin)

        # Geriye dönük uyumluluk: eski testlerin min_edit / max_edit erişimini de destekle
        self.min_edit = self.min_spin.lineEdit()
        self.max_spin = _OptionalBoundSpinBox()
        self.max_spin.setRange(-99999.0, 99999.0)
        self.max_spin.setDecimals(1)
        self.max_spin.setSingleStep(5.0)
        self.max_spin.setSpecialValueText(t("live.flt.max_ph"))
        self.max_spin.setFixedSize(96, 26)
        self.max_spin.setToolTip(_tr("studio.stat.max_tip", "Üst sınır (maks)."))
        self.max_spin.setValue(float(max_val) if max_val is not None else -99999.0)
        self.max_spin.valueChanged.connect(lambda _v: self.changed.emit())
        lay.addWidget(self.max_spin)
        self.max_edit = self.max_spin.lineEdit()

        self.option_edit = QLineEdit()
        self.option_edit.setPlaceholderText(t("live.flt.anoint_ph"))
        self.option_edit.setFixedHeight(26)
        self.option_edit.setMinimumWidth(164)
        self.option_edit.setClearButtonEnabled(True)
        self._opt_model = QStringListModel(self)
        self._opt_completer = QCompleter(self._opt_model, self)
        self._opt_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._opt_completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._opt_completer.setMaxVisibleItems(12)
        self.option_edit.setCompleter(self._opt_completer)
        self._opt_completer.activated.connect(self._on_option_picked)
        self.option_edit.textEdited.connect(self._update_option_suggestions)
        self.option_edit.hide()
        lay.addWidget(self.option_edit, 1)

        self.option_tree_btn = QPushButton("🌳")
        self.option_tree_btn.setFixedSize(26, 26)
        self.option_tree_btn.setToolTip(t("dash.upg.anoint_tree_tip"))
        self.option_tree_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.option_tree_btn.setStyleSheet(
            "QPushButton { padding: 0px; font-size: 12px; color: #F5D47A; "
            "background: #241D13; border: 1px solid #C89B3C; border-radius: 4px; }"
            "QPushButton:hover { border-color: #FFE591; background: #362A18; }"
        )
        self.option_tree_btn.clicked.connect(self._on_pick_option_tree_clicked)
        self.option_tree_btn.hide()
        lay.addWidget(self.option_tree_btn)

        self.option_paste_btn = QPushButton("📋")
        self.option_paste_btn.setFixedSize(26, 26)
        self.option_paste_btn.setToolTip(t("dash.upg.anoint_paste_tip"))
        self.option_paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.option_paste_btn.setStyleSheet(
            "QPushButton { padding: 0px; font-size: 12px; color: #E2B8FF; "
            "background: #261A33; border: 1px solid #8E56B8; border-radius: 4px; }"
            "QPushButton:hover { border-color: #E2B8FF; background: #332245; }"
        )
        self.option_paste_btn.clicked.connect(self._on_paste_option_clicked)
        self.option_paste_btn.hide()
        lay.addWidget(self.option_paste_btn)

        self.rm_btn = QPushButton("×")
        self.rm_btn.setFixedSize(26, 26)
        self.rm_btn.setToolTip(_tr("studio.stat.remove_tip", "Bu stat koşulunu kaldır"))
        self.rm_btn.setStyleSheet(
            "QPushButton { padding: 0px; font-size: 14px; font-weight: 700; color: #F48B8B; "
            "background: #231920; border: 1px solid #59333A; border-radius: 4px; }"
            "QPushButton:hover { border-color: #F46060; color: #FFD0D0; }"
        )
        self.rm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rm_btn.clicked.connect(lambda: self.removed.emit(self))
        lay.addWidget(self.rm_btn)

        self.set_entries(entries)
        if filter_kind:
            self._selected_kind = filter_kind
            self.stat_edit.setText(self._kind_to_display.get(filter_kind, filter_kind.upper()))
            self._update_badge(filter_kind=filter_kind)
        elif stat_id:
            self._selected_sid = stat_id
            matched_ent = self._display_to_entry.get(self._sid_to_display.get(stat_id, ""))
            if matched_ent is not None:
                self._invert = bool(matched_ent.get("invert", False))
            self.stat_edit.setText(self._sid_to_display.get(stat_id, stat_id))
            self._update_badge(stat_id=stat_id)
            if self._is_option_stat(stat_id, matched_ent) or self._option_id is not None:
                self._set_option_mode(True)
                if self._option_id is not None:
                    nb = get_notable_by_id(self._option_id)
                    if nb is not None:
                        lang = get_language()
                        disp = format_notable_display(nb, lang)
                        self._option_text = nb.name
                        self.option_edit.setText(disp)
                        self.option_edit.setToolTip(format_notable_tooltip(nb, lang))
                    elif self._option_text:
                        self.option_edit.setText(self._option_text)
                elif self._option_text:
                    self.option_edit.setText(self._option_text)

    @staticmethod
    def _is_option_stat(stat_id: str, entry: dict[str, Any] | None = None) -> bool:
        if entry is not None and bool(entry.get("has_options")):
            return True
        return (stat_id or "").endswith(".stat_2954116742")

    def _set_option_mode(self, enabled: bool) -> None:
        self._option_mode = bool(enabled)
        self.min_spin.setVisible(not self._option_mode)
        self.max_spin.setVisible(not self._option_mode)
        self.option_edit.setVisible(self._option_mode)
        self.option_tree_btn.setVisible(self._option_mode)
        self.option_paste_btn.setVisible(self._option_mode)
        if self._option_mode and not self._notable_by_display:
            self._update_option_suggestions("", preserve_selection=True)

    def _update_option_suggestions(self, typed: str, *, preserve_selection: bool = False) -> None:
        raw_q = typed.strip()
        if not preserve_selection and not raw_q:
            self._option_id = None
            self._option_text = ""
        lang = get_language()
        hits = search_notables(typed, limit=40)
        self._notable_by_display.clear()
        items: list[str] = []
        any_lbl = t("dash.upg.anoint_any_opt")
        low_q = raw_q.lower()
        if not low_q or any(k in low_q for k in ("any", "herhangi", "tümü", "tumu", "任意")):
            items.append(any_lbl)
        for nb in hits:
            disp = format_notable_display(nb, lang)
            self._notable_by_display[disp] = nb
            items.append(disp)
        self._opt_model.setStringList(items)
        if raw_q and items and self.option_edit.isVisible():
            self._opt_completer.complete()

    def _apply_notable(self, nb: NotablePassive) -> None:
        lang = get_language()
        disp = format_notable_display(nb, lang)
        self._option_id = int(nb.option_id)
        self._option_text = nb.name
        self.option_edit.blockSignals(True)
        self.option_edit.setText(disp)
        self.option_edit.blockSignals(False)
        self.option_edit.setToolTip(format_notable_tooltip(nb, lang))
        self.changed.emit()

    def _on_option_picked(self, text: str) -> None:
        if text == t("dash.upg.anoint_any_opt"):
            self._option_id = None
            self._option_text = ""
            self.option_edit.blockSignals(True)
            self.option_edit.clear()
            self.option_edit.blockSignals(False)
            self.option_edit.setToolTip(t("dash.upg.anoint_any_tip"))
            self.changed.emit()
            return
        nb = self._notable_by_display.get(text)
        if nb is None:
            nb = resolve_notable_from_text(text)
        if nb is not None:
            self._apply_notable(nb)

    def _on_pick_option_tree_clicked(self) -> None:
        dlg = PassiveTreePickerDialog(
            self,
            initial_notable_id=self._option_id,
            allow_any=True,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.picked_any:
            self._option_id = None
            self._option_text = ""
            self.option_edit.blockSignals(True)
            self.option_edit.clear()
            self.option_edit.blockSignals(False)
            self.option_edit.setToolTip(t("dash.upg.anoint_any_tip"))
            self.changed.emit()
        elif dlg.selected_notable is not None:
            self._apply_notable(dlg.selected_notable)

    def _on_paste_option_clicked(self) -> None:
        cb = QApplication.clipboard()
        raw = cb.text() if cb is not None else ""
        if not (raw or "").strip():
            self.option_edit.setToolTip(t("dash.upg.anoint_empty_clip"))
            return
        nb = resolve_notable_from_text(raw)
        if nb is None:
            self.option_edit.setToolTip(t("dash.upg.anoint_not_found"))
            return
        self._apply_notable(nb)

    def set_entries(self, entries: list[dict[str, Any]]) -> None:
        self._entries = entries
        self._display_to_entry.clear()
        self._sid_to_display.clear()
        self._kind_to_display.clear()
        for e in entries:
            disp = str(e.get("display") or e.get("ref") or "")
            sid = str(e.get("stat_id") or "")
            fk = str(e.get("filter_kind") or "")
            if disp:
                self._display_to_entry[disp] = e
                if sid:
                    self._sid_to_display.setdefault(sid, disp)
                if fk:
                    self._kind_to_display.setdefault(fk, disp)
        self._completer_model.setStringList(list(self._display_to_entry.keys())[:140])

    def _update_badge(self, *, stat_id: str = "", filter_kind: str = "") -> None:
        if filter_kind:
            lbl = filter_kind.upper()[:6]
            col, bg, bdr = "#F3CA63", "#2A2213", "#7D6226"
        elif stat_id == WEIGHTED_SPIRIT_STAT_ID or stat_id.startswith("pseudo."):
            lbl, col, bg, bdr = "PSEUDO", "#8AB4F8", "#17243A", "#3B629E"
        elif stat_id == ANOINTS_ENCHANT_STAT_ID:
            lbl, col, bg, bdr = "ENC", "#E2B8FF", "#261A33", "#8E56B8"
        elif stat_id.startswith("rune."):
            lbl, col, bg, bdr = "RUNE", "#6EE7A8", "#112E22", "#2C7D5A"
        elif stat_id.startswith("enchant."):
            lbl, col, bg, bdr = "VAAL", "#EDB8F7", "#2A182D", "#8F4D9C"
        elif stat_id.startswith("implicit."):
            lbl, col, bg, bdr = "IMPL", "#D0B8FF", "#211C33", "#6B57A6"
        else:
            lbl, col, bg, bdr = "MOD", "#9DA7BE", "#1A2030", "#30394E"
        self.tag_lbl.setText(lbl)
        self.tag_lbl.setStyleSheet(
            f"background:{bg};border:1px solid {bdr};border-radius:4px;"
            f"color:{col};font-size:9px;font-weight:800;padding:2px 4px;"
        )

    def _update_suggestions(self, typed: str) -> None:
        q = (typed or "").strip().lower()
        if not q:
            self._selected_sid = ""
            self._selected_kind = ""
            self._invert = False
            self._set_option_mode(False)
            self._completer_model.setStringList(list(self._display_to_entry.keys())[:100])
            return
        toks = [tok for tok in q.split() if tok]
        hits: list[str] = []
        for e in self._entries:
            hay = str(e.get("search_text") or e.get("display") or "").lower()
            if all(tok in hay for tok in toks):
                disp = str(e.get("display") or e.get("ref") or "")
                if disp:
                    hits.append(disp)
                if len(hits) >= 40:
                    break
        self._completer_model.setStringList(hits)
        if hits:
            self._completer.complete()

    def _on_completer_pick(self, text: str) -> None:
        ent = self._display_to_entry.get(text)
        if ent is not None:
            self._selected_sid = str(ent.get("stat_id") or "")
            self._selected_kind = str(ent.get("filter_kind") or "")
            self._invert = bool(ent.get("invert", False))
            self._update_badge(stat_id=self._selected_sid, filter_kind=self._selected_kind)
            is_opt = self._is_option_stat(self._selected_sid, ent)
            if is_opt != self._option_mode:
                self._option_id = None
                self._option_text = ""
                self.option_edit.clear()
            self._set_option_mode(is_opt)
            self.changed.emit()

    def min_value(self) -> float | None:
        v = float(self.min_spin.value())
        return None if v <= -99998.5 else v

    def max_value(self) -> float | None:
        v = float(self.max_spin.value())
        return None if v <= -99998.5 else v

    def to_unified_spec(self) -> UnifiedStatSpec | None:
        txt = self.stat_edit.text().strip()
        ent = self._display_to_entry.get(txt)
        sid = (str(ent.get("stat_id") or "") if ent else "") or self._selected_sid
        fk = (str(ent.get("filter_kind") or "") if ent else "") or self._selected_kind
        inv = bool(ent.get("invert", False)) if ent is not None else self._invert
        if not sid and not fk and txt.startswith(self._MANUAL_PREFIXES):
            sid = txt
        if not sid and not fk and txt:
            q = txt.lower()
            for e in self._entries:
                if q in str(e.get("search_text") or "").lower():
                    sid = str(e.get("stat_id") or "")
                    fk = str(e.get("filter_kind") or "")
                    inv = bool(e.get("invert", False))
                    break
        if not sid and not fk:
            return None
        opt_id: int | None = None
        opt_txt = ""
        if self._option_mode or self._is_option_stat(sid, ent):
            opt_id = self._option_id
            opt_txt = self._option_text
            raw_opt = self.option_edit.text().strip()
            if raw_opt == t("dash.upg.anoint_any_opt"):
                opt_id = None
                opt_txt = ""
            elif opt_id is None and raw_opt:
                nb = self._notable_by_display.get(raw_opt) or resolve_notable_from_text(raw_opt)
                if nb is not None:
                    opt_id = int(nb.option_id)
                    opt_txt = nb.name
            elif raw_opt and raw_opt in self._notable_by_display:
                nb = self._notable_by_display[raw_opt]
                opt_id = int(nb.option_id)
                opt_txt = nb.name
            return UnifiedStatSpec(
                stat_id=sid,
                filter_kind=fk,
                min_val=None,
                max_val=None,
                display=txt,
                option_id=opt_id,
                option_text=opt_txt,
                invert=inv,
            )
        return UnifiedStatSpec(
            stat_id=sid,
            filter_kind=fk,
            min_val=self.min_value(),
            max_val=self.max_value(),
            display=txt,
            invert=inv,
        )

    def retranslate(self) -> None:
        self.stat_edit.setPlaceholderText(t("live.flt.stat_ph"))
        self.min_spin.setSpecialValueText(t("live.flt.min_ph"))
        self.max_spin.setSpecialValueText(t("live.flt.max_ph"))
        self.option_edit.setPlaceholderText(t("live.flt.anoint_ph"))
        self.option_tree_btn.setToolTip(t("dash.upg.anoint_tree_tip"))
        self.option_paste_btn.setToolTip(t("dash.upg.anoint_paste_tip"))


class SharedQueryPreviewPill(QLabel):
    """Trade2'ye gönderilecek gerçek sorguyu tek satırda gösteren doğrulama şeridi."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWordWrap(True)
        self.setMinimumHeight(26)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setStyleSheet(
            "background:#101520;border:1px solid #2B364C;border-radius:5px;"
            "color:#CFD6E6;font-size:10px;font-weight:600;padding:3px 9px;"
        )

    def set_summary(self, text: str, *, warn: bool = False) -> None:
        if warn:
            self.setStyleSheet(
                "background:#2A1F12;border:1px solid #B5812A;border-radius:5px;"
                "color:#F8D378;font-size:10px;font-weight:700;padding:3px 9px;"
            )
        else:
            self.setStyleSheet(
                "background:#101520;border:1px solid #2B364C;border-radius:5px;"
                "color:#CFD6E6;font-size:10px;font-weight:600;padding:3px 9px;"
            )
        self.setText(text)
