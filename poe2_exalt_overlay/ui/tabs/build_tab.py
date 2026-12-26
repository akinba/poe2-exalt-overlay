"""PoE 2 Build Profile, Starter Presets, Cap Tracker & PoB2/.build Import tab widget."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...build_profile import (
    BUILD_PRESETS,
    DAMAGE_TYPE_KEYS,
    DEFENCE_LAYER_KEYS,
    PLAYSTYLE_TAG_KEYS,
    PRESET_ORDER,
    BuildProfile,
    import_build_file,
    import_pob2_code,
)
from ...i18n import t
from ..theme import DarkSpinBox

_RES_ACCENTS: dict[str, str] = {
    "fire": "#F47C48",
    "cold": "#60A5FA",
    "lightning": "#F3CA63",
    "chaos": "#C084FC",
}


class _StatusCard(QFrame):
    """Compact live resistance/spirit cap status card."""

    def __init__(self, title: str, accent: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SurfaceCard")
        self._accent = accent
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(3)

        self.title_lbl = QLabel(title)
        self.title_lbl.setStyleSheet(
            f"background: transparent; color: {accent}; font-size: 11px; font-weight: 700;"
        )
        lay.addWidget(self.title_lbl)

        self.value_lbl = QLabel("0%")
        val_font = QFont(self.value_lbl.font())
        val_font.setPointSize(max(13, val_font.pointSize() + 4))
        val_font.setBold(True)
        self.value_lbl.setFont(val_font)
        self.value_lbl.setStyleSheet("background: transparent; color: #E7EAF2;")
        lay.addWidget(self.value_lbl)

        self.badge_lbl = QLabel("OK")
        self.badge_lbl.setStyleSheet(
            "background: transparent; color: #3DDC84; font-size: 10px; font-weight: 700;"
        )
        lay.addWidget(self.badge_lbl)

    def update_state(self, title: str, value_text: str, badge_text: str, ok: bool) -> None:
        self.title_lbl.setText(title)
        self.value_lbl.setText(value_text)
        self.badge_lbl.setText(badge_text)
        if ok:
            self.setStyleSheet(
                "QFrame#SurfaceCard { background-color: #13211A; border: 1px solid #2A5C41; border-radius: 8px; }"
            )
            self.badge_lbl.setStyleSheet(
                "background: transparent; color: #6EE7A8; font-size: 10px; font-weight: 700;"
            )
        else:
            self.setStyleSheet(
                "QFrame#SurfaceCard { background-color: #241418; border: 1px solid #8A353D; border-radius: 8px; }"
            )
            self.badge_lbl.setStyleSheet(
                "background: transparent; color: #F79A9E; font-size: 10px; font-weight: 700;"
            )


class BuildTabWidget(QWidget):
    """Build Profile & Cap Tracker tab with PoB2/.build import and Starter Presets."""

    preset_applied = Signal(str)
    sync_equipped_requested = Signal()
    profile_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profile = BuildProfile()
        self._updating_ui = False
        self._preset_buttons: dict[str, QPushButton] = {}
        self._wset_buttons: dict[int, QPushButton] = {}
        self._dna_dmg_btns: dict[str, QPushButton] = {}
        self._dna_tag_btns: dict[str, QPushButton] = {}
        self._dna_def_btns: dict[str, QPushButton] = {}

        self._build_ui()
        self.retranslate_ui()
        self.set_profile(self._profile, emit_signal=False)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(8)

        # Header bar with overall cap verdict pill + Sync button
        hdr_card = QFrame()
        hdr_card.setObjectName("SurfaceCard")
        hdr_lay = QHBoxLayout(hdr_card)
        hdr_lay.setContentsMargins(12, 8, 12, 8)
        hdr_lay.setSpacing(8)

        self.title_lbl = QLabel()
        title_font = QFont(self.title_lbl.font())
        title_font.setPointSize(max(10, title_font.pointSize() + 1))
        title_font.setBold(True)
        self.title_lbl.setFont(title_font)
        self.title_lbl.setStyleSheet("background: transparent; color: #F3CA63;")
        hdr_lay.addWidget(self.title_lbl)

        self.source_pill = QLabel("MANUAL")
        self.source_pill.setObjectName("BadgePill")
        hdr_lay.addWidget(self.source_pill)

        hdr_lay.addStretch(1)

        self.overall_status_pill = QLabel()
        self.overall_status_pill.setObjectName("BadgePill")
        hdr_lay.addWidget(self.overall_status_pill)

        self.sync_btn = QPushButton()
        self.sync_btn.setObjectName("GoldOutlineBtn")
        self.sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sync_btn.clicked.connect(self.sync_equipped_requested.emit)
        hdr_lay.addWidget(self.sync_btn)
        outer.addWidget(hdr_card)

        # Scrollable body for laptop-friendly height
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("BuildScrollBody")
        body.setStyleSheet("QWidget#BuildScrollBody { background: transparent; }")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 2, 0)
        body_lay.setSpacing(8)

        # 1) Live Cap Status Summary Cards (5 cards)
        cards_row = QHBoxLayout()
        cards_row.setSpacing(8)
        self.fire_card = _StatusCard("Fire", _RES_ACCENTS["fire"])
        self.cold_card = _StatusCard("Cold", _RES_ACCENTS["cold"])
        self.light_card = _StatusCard("Light", _RES_ACCENTS["lightning"])
        self.chaos_card = _StatusCard("Chaos", _RES_ACCENTS["chaos"])
        self.spirit_card = _StatusCard("Spirit", "#28C7B7")
        for card in (self.fire_card, self.cold_card, self.light_card, self.chaos_card, self.spirit_card):
            cards_row.addWidget(card, 1)
        body_lay.addLayout(cards_row)

        # 2) Starter Presets card
        preset_card = QFrame()
        preset_card.setObjectName("GoldCard")
        preset_lay = QVBoxLayout(preset_card)
        preset_lay.setContentsMargins(12, 10, 12, 10)
        preset_lay.setSpacing(6)

        preset_hdr_row = QHBoxLayout()
        preset_hdr_row.setSpacing(8)
        self.presets_hdr_lbl = QLabel()
        self.presets_hdr_lbl.setStyleSheet(
            "background: transparent; color: #F3CA63; font-size: 11px; font-weight: 700;"
        )
        preset_hdr_row.addWidget(self.presets_hdr_lbl)
        preset_hdr_row.addStretch(1)

        self.apply_preset_btn = QPushButton()
        self.apply_preset_btn.setObjectName("GoldButton")
        self.apply_preset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_preset_btn.clicked.connect(self._on_apply_preset_clicked)
        preset_hdr_row.addWidget(self.apply_preset_btn)
        preset_lay.addLayout(preset_hdr_row)

        pills_grid = QGridLayout()
        pills_grid.setContentsMargins(0, 0, 0, 0)
        pills_grid.setHorizontalSpacing(6)
        pills_grid.setVerticalSpacing(6)
        self.preset_group = QButtonGroup(self)
        self.preset_group.setExclusive(True)
        for idx, key in enumerate(PRESET_ORDER):
            btn = QPushButton()
            btn.setObjectName("ChipButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, k=key: self._on_preset_selected(k))
            self.preset_group.addButton(btn)
            self._preset_buttons[key] = btn
            r, c = divmod(idx, 3)
            pills_grid.addWidget(btn, r, c)
        for c in range(3):
            pills_grid.setColumnStretch(c, 1)
        preset_lay.addLayout(pills_grid)

        self.preset_hint_lbl = QLabel("")
        self.preset_hint_lbl.setObjectName("MutedLabel")
        self.preset_hint_lbl.setWordWrap(True)
        preset_lay.addWidget(self.preset_hint_lbl)
        body_lay.addWidget(preset_card)

        # 2.5) Build DNA (Craft & Soket Yönü) card
        dna_card = QFrame()
        dna_card.setObjectName("GoldCard")
        dna_lay = QVBoxLayout(dna_card)
        dna_lay.setContentsMargins(12, 9, 12, 9)
        dna_lay.setSpacing(6)

        dna_hdr_row = QHBoxLayout()
        dna_hdr_row.setSpacing(8)
        self.dna_hdr_lbl = QLabel()
        self.dna_hdr_lbl.setStyleSheet(
            "background: transparent; color: #F3CA63; font-size: 11px; font-weight: 700;"
        )
        dna_hdr_row.addWidget(self.dna_hdr_lbl)
        dna_hdr_row.addStretch(1)
        self.dna_summary_lbl = QLabel("")
        self.dna_summary_lbl.setObjectName("BadgePill")
        dna_hdr_row.addWidget(self.dna_summary_lbl)
        dna_lay.addLayout(dna_hdr_row)

        dna_grid = QGridLayout()
        dna_grid.setContentsMargins(0, 0, 0, 0)
        dna_grid.setHorizontalSpacing(8)
        dna_grid.setVerticalSpacing(5)

        self.dna_dmg_lbl = QLabel()
        self.dna_dmg_lbl.setObjectName("MutedLabel")
        dna_grid.addWidget(self.dna_dmg_lbl, 0, 0, Qt.AlignmentFlag.AlignTop)
        dmg_row = QHBoxLayout()
        dmg_row.setSpacing(5)
        for key in DAMAGE_TYPE_KEYS:
            cb = QPushButton()
            cb.setObjectName("ChipButton")
            cb.setCheckable(True)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.toggled.connect(self._on_dna_toggled)
            self._dna_dmg_btns[key] = cb
            dmg_row.addWidget(cb)
        dmg_row.addStretch(1)
        dna_grid.addLayout(dmg_row, 0, 1)

        self.dna_tag_lbl = QLabel()
        self.dna_tag_lbl.setObjectName("MutedLabel")
        dna_grid.addWidget(self.dna_tag_lbl, 1, 0, Qt.AlignmentFlag.AlignTop)
        tag_grid = QGridLayout()
        tag_grid.setContentsMargins(0, 0, 0, 0)
        tag_grid.setHorizontalSpacing(5)
        tag_grid.setVerticalSpacing(4)
        for idx, key in enumerate(PLAYSTYLE_TAG_KEYS):
            cb = QPushButton()
            cb.setObjectName("ChipButton")
            cb.setCheckable(True)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.toggled.connect(self._on_dna_toggled)
            self._dna_tag_btns[key] = cb
            r, c = divmod(idx, 6)
            tag_grid.addWidget(cb, r, c)
        dna_grid.addLayout(tag_grid, 1, 1)

        self.dna_def_lbl = QLabel()
        self.dna_def_lbl.setObjectName("MutedLabel")
        dna_grid.addWidget(self.dna_def_lbl, 2, 0, Qt.AlignmentFlag.AlignTop)
        def_row = QHBoxLayout()
        def_row.setSpacing(5)
        for key in DEFENCE_LAYER_KEYS:
            cb = QPushButton()
            cb.setObjectName("ChipButton")
            cb.setCheckable(True)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.toggled.connect(self._on_dna_toggled)
            self._dna_def_btns[key] = cb
            def_row.addWidget(cb)
        def_row.addStretch(1)
        dna_grid.addLayout(def_row, 2, 1)
        dna_grid.setColumnStretch(1, 1)
        dna_lay.addLayout(dna_grid)
        body_lay.addWidget(dna_card)

        # 3) PoB2 / .build Import card
        imp_card = QFrame()
        imp_card.setObjectName("SurfaceCard")
        imp_lay = QVBoxLayout(imp_card)
        imp_lay.setContentsMargins(12, 10, 12, 10)
        imp_lay.setSpacing(6)

        self.import_hdr_lbl = QLabel()
        self.import_hdr_lbl.setStyleSheet(
            "background: transparent; color: #CFD6E6; font-size: 11px; font-weight: 700;"
        )
        imp_lay.addWidget(self.import_hdr_lbl)

        imp_row = QHBoxLayout()
        imp_row.setSpacing(6)
        self.import_edit = QLineEdit()
        self.import_edit.setClearButtonEnabled(True)
        self.import_edit.setMinimumWidth(120)
        imp_row.addWidget(self.import_edit, 1)

        self.import_btn = QPushButton()
        self.import_btn.setObjectName("GoldButton")
        self.import_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_btn.clicked.connect(self._on_import_code_clicked)
        imp_row.addWidget(self.import_btn)

        self.browse_btn = QPushButton()
        self.browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_btn.clicked.connect(self._on_browse_file_clicked)
        imp_row.addWidget(self.browse_btn)
        imp_lay.addLayout(imp_row)

        self.import_banner = QFrame()
        self.import_banner.setObjectName("SuccessBanner")
        imp_b_lay = QHBoxLayout(self.import_banner)
        imp_b_lay.setContentsMargins(8, 4, 8, 4)
        self.import_status_lbl = QLabel("")
        self.import_status_lbl.setWordWrap(True)
        imp_b_lay.addWidget(self.import_status_lbl)
        self.import_banner.setVisible(False)
        imp_lay.addWidget(self.import_banner)
        body_lay.addWidget(imp_card)

        # 4) Manual / Synced Build Editor card
        edit_card = QFrame()
        edit_card.setObjectName("SurfaceCard")
        edit_lay = QVBoxLayout(edit_card)
        edit_lay.setContentsMargins(12, 10, 12, 10)
        edit_lay.setSpacing(8)

        # Meta Row 1: Name, Class, Level
        meta_row1 = QHBoxLayout()
        meta_row1.setSpacing(8)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Build Name")
        self.name_edit.setMinimumWidth(100)
        self.name_edit.textChanged.connect(self._on_field_edited)
        meta_row1.addWidget(self.name_edit, 2)

        self.class_edit = QLineEdit()
        self.class_edit.setPlaceholderText("Class / Ascendancy")
        self.class_edit.setMinimumWidth(90)
        self.class_edit.textChanged.connect(self._on_field_edited)
        meta_row1.addWidget(self.class_edit, 1)

        lv_lbl = QLabel("Lv")
        lv_lbl.setObjectName("MutedLabel")
        meta_row1.addWidget(lv_lbl)
        self.level_spin = DarkSpinBox()
        self.level_spin.setRange(1, 100)
        self.level_spin.setValue(1)
        self.level_spin.setMinimumWidth(84)
        self.level_spin.valueChanged.connect(self._on_field_edited)
        meta_row1.addWidget(self.level_spin)
        edit_lay.addLayout(meta_row1)

        # Meta Row 2: Weapon Set (1/2/3), Map Penalty
        meta_row2 = QHBoxLayout()
        meta_row2.setSpacing(8)

        self.wset_lbl = QLabel()
        self.wset_lbl.setObjectName("MutedLabel")
        meta_row2.addWidget(self.wset_lbl)

        self.wset_group = QButtonGroup(self)
        self.wset_group.setExclusive(True)
        for ws in (1, 2, 3):
            wb = QPushButton(str(ws))
            wb.setObjectName("ChipButton")
            wb.setCheckable(True)
            wb.setFixedWidth(40)
            wb.setCursor(Qt.CursorShape.PointingHandCursor)
            wb.clicked.connect(lambda checked=False, n=ws: self._on_wset_clicked(n))
            self.wset_group.addButton(wb)
            self._wset_buttons[ws] = wb
            meta_row2.addWidget(wb)

        meta_row2.addStretch(1)

        self.penalty_lbl = QLabel()
        self.penalty_lbl.setObjectName("MutedLabel")
        meta_row2.addWidget(self.penalty_lbl)

        self.penalty_spin = DarkSpinBox()
        self.penalty_spin.setRange(-120, 0)
        self.penalty_spin.setValue(-60)
        self.penalty_spin.setSuffix("%")
        self.penalty_spin.setMinimumWidth(98)
        self.penalty_spin.setToolTip("PoE 2: -60% Elemental Res in maps; Chaos Res has NO penalty.")
        self.penalty_spin.valueChanged.connect(self._on_field_edited)
        meta_row2.addWidget(self.penalty_spin)
        edit_lay.addLayout(meta_row2)

        # Resistance 2x2 grid (ample width for stepper spinboxes)
        res_grid = QGridLayout()
        res_grid.setHorizontalSpacing(14)
        res_grid.setVerticalSpacing(6)

        self.res_spins: dict[str, DarkSpinBox] = {}
        self.target_spins: dict[str, DarkSpinBox] = {}
        res_specs = (
            ("fire", "Fire Res (Current / Cap)", 75),
            ("cold", "Cold Res (Current / Cap)", 75),
            ("lightning", "Light Res (Current / Cap)", 75),
            ("chaos", "Chaos Res — 0% penalty (Current / Cap)", 0),
        )
        for idx, (key, lbl_text, default_tgt) in enumerate(res_specs):
            row, col = divmod(idx, 2)
            cell = QVBoxLayout()
            cell.setSpacing(3)
            lbl = QLabel(lbl_text)
            lbl.setStyleSheet(
                f"background: transparent; color: {_RES_ACCENTS[key]}; font-size: 11px; font-weight: 700;"
            )
            cell.addWidget(lbl)

            sp_row = QHBoxLayout()
            sp_row.setSpacing(6)
            cur_sp = DarkSpinBox()
            cur_sp.setRange(-200, 400)
            cur_sp.setSuffix("%")
            cur_sp.valueChanged.connect(self._on_field_edited)
            self.res_spins[key] = cur_sp
            sp_row.addWidget(cur_sp, 1)

            slash = QLabel("/")
            slash.setObjectName("MutedLabel")
            sp_row.addWidget(slash)

            tgt_sp = DarkSpinBox()
            tgt_sp.setRange(-60, 90)
            tgt_sp.setValue(default_tgt)
            tgt_sp.setSuffix("%")
            tgt_sp.valueChanged.connect(self._on_field_edited)
            self.target_spins[key] = tgt_sp
            sp_row.addWidget(tgt_sp, 1)

            cell.addLayout(sp_row)
            res_grid.addLayout(cell, row, col)
            res_grid.setColumnStretch(col, 1)

        edit_lay.addLayout(res_grid)

        # Attributes + Spirit 2-column row
        attr_grid = QGridLayout()
        attr_grid.setHorizontalSpacing(10)
        attr_grid.setVerticalSpacing(6)

        self.attr_spins: dict[str, DarkSpinBox] = {}
        for col, (key, lbl_text, color) in enumerate((
            ("str", "STR", "#F47C48"),
            ("dex", "DEX", "#6EE7A8"),
            ("int", "INT", "#60A5FA"),
        )):
            box = QHBoxLayout()
            box.setSpacing(6)
            al = QLabel(lbl_text)
            al.setStyleSheet(
                f"background: transparent; color: {color}; font-size: 11px; font-weight: 700;"
            )
            box.addWidget(al)
            sp = DarkSpinBox()
            sp.setRange(0, 5000)
            sp.valueChanged.connect(self._on_field_edited)
            self.attr_spins[key] = sp
            box.addWidget(sp, 1)
            attr_grid.addLayout(box, 0, col)
            attr_grid.setColumnStretch(col, 1)

        spirit_box = QHBoxLayout()
        spirit_box.setSpacing(6)
        self.spirit_lbl = QLabel()
        self.spirit_lbl.setStyleSheet(
            "background: transparent; color: #28C7B7; font-size: 11px; font-weight: 700;"
        )
        spirit_box.addWidget(self.spirit_lbl)

        self.spirit_total_spin = DarkSpinBox()
        self.spirit_total_spin.setRange(0, 5000)
        self.spirit_total_spin.valueChanged.connect(self._on_field_edited)
        spirit_box.addWidget(self.spirit_total_spin, 1)

        sp_slash = QLabel("/")
        sp_slash.setObjectName("MutedLabel")
        spirit_box.addWidget(sp_slash)

        self.spirit_reserved_spin = DarkSpinBox()
        self.spirit_reserved_spin.setRange(0, 5000)
        self.spirit_reserved_spin.setToolTip("Reserved Spirit")
        self.spirit_reserved_spin.valueChanged.connect(self._on_field_edited)
        spirit_box.addWidget(self.spirit_reserved_spin, 1)

        attr_grid.addLayout(spirit_box, 1, 0, 1, 2)
        attr_grid.setColumnStretch(2, 1)
        edit_lay.addLayout(attr_grid)

        body_lay.addWidget(edit_card)
        body_lay.addStretch(1)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

    def _on_preset_selected(self, key: str) -> None:
        if self._updating_ui:
            return
        pk = key if key in BUILD_PRESETS else "custom"
        self._profile.preset_key = pk
        preset = BUILD_PRESETS[pk]
        if pk != "custom":
            self._profile.damage_types = list(preset.damage_types)
            self._profile.playstyle_tags = list(preset.playstyle_tags)
            self._profile.defence_layers = list(preset.defence_layers)
            self._apply_dna_to_widgets()
        self._refresh_preset_hints()
        self._refresh_dna_summary()
        self.profile_changed.emit(self.profile())

    def _on_dna_toggled(self, _checked: bool = False) -> None:
        if self._updating_ui:
            return
        self._profile.damage_types = [k for k, b in self._dna_dmg_btns.items() if b.isChecked()]
        self._profile.playstyle_tags = [k for k, b in self._dna_tag_btns.items() if b.isChecked()]
        self._profile.defence_layers = [k for k, b in self._dna_def_btns.items() if b.isChecked()]
        self._refresh_dna_summary()
        self.profile_changed.emit(self.profile())

    def _apply_dna_to_widgets(self) -> None:
        prev = self._updating_ui
        self._updating_ui = True
        try:
            dmgs = set(self._profile.damage_types)
            tags = set(self._profile.playstyle_tags)
            defs = set(self._profile.defence_layers)
            for k, b in self._dna_dmg_btns.items():
                b.setChecked(k in dmgs)
            for k, b in self._dna_tag_btns.items():
                b.setChecked(k in tags)
            for k, b in self._dna_def_btns.items():
                b.setChecked(k in defs)
        finally:
            self._updating_ui = prev

    def _refresh_dna_summary(self) -> None:
        summary = self._profile.dna_summary()
        if summary:
            self.dna_summary_lbl.setText(summary)
            self.dna_summary_lbl.setStyleSheet(
                "background-color: #1F2A1A; border: 1px solid #6E8F3E; border-radius: 4px;"
                " padding: 2px 8px; color: #C5E87E; font-size: 10px; font-weight: 700;"
            )
        else:
            self.dna_summary_lbl.setText(t("build.dna.empty"))
            self.dna_summary_lbl.setStyleSheet(
                "background-color: #1E2330; border: 1px solid #353D52; border-radius: 4px;"
                " padding: 2px 8px; color: #8A93A6; font-size: 10px; font-weight: 600;"
            )

    def _on_apply_preset_clicked(self) -> None:
        key = self._profile.preset_key if self._profile.preset_key in BUILD_PRESETS else "custom"
        self.preset_applied.emit(key)

    def _on_wset_clicked(self, n: int) -> None:
        if self._updating_ui:
            return
        self._profile.weapon_set = n
        self.profile_changed.emit(self.profile())

    def _on_field_edited(self) -> None:
        if self._updating_ui:
            return
        self._sync_profile_from_widgets()
        self._refresh_dna_summary()
        self._refresh_status_cards()
        self.profile_changed.emit(self.profile())

    def _show_import_feedback(self, message: str, *, ok: bool) -> None:
        self.import_banner.setObjectName("SuccessBanner" if ok else "ErrorBanner")
        self.import_banner.style().unpolish(self.import_banner)
        self.import_banner.style().polish(self.import_banner)
        self.import_status_lbl.setText(message)
        self.import_banner.setVisible(True)

    def _on_import_code_clicked(self) -> None:
        code = self.import_edit.text().strip()
        prof, err = import_pob2_code(code)
        if err or prof is None:
            self._show_import_feedback(err or "Import failed.", ok=False)
            return
        self.set_profile(prof, emit_signal=True)
        self._show_import_feedback(
            f"Imported PoB2: {prof.name} (Lv{prof.level}, Set {prof.weapon_set})",
            ok=True,
        )

    def _on_browse_file_clicked(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            t("dash.build.import_file"),
            "",
            "Build Files (*.build *.xml *.json *.txt);;All Files (*)",
        )
        if not path_str:
            return
        try:
            content = Path(path_str).read_text(encoding="utf-8")
        except OSError as exc:
            self._show_import_feedback(str(exc), ok=False)
            return
        prof, err = import_build_file(content)
        if err or prof is None:
            self._show_import_feedback(err or "Import failed.", ok=False)
            return
        self.set_profile(prof, emit_signal=True)
        self._show_import_feedback(
            f"Imported {Path(path_str).name}: {prof.name} (Lv{prof.level})",
            ok=True,
        )

    def _sync_profile_from_widgets(self) -> None:
        self._profile = BuildProfile(
            name=self.name_edit.text().strip(),
            preset_key=self._profile.preset_key if self._profile.preset_key in BUILD_PRESETS else "custom",
            char_class=self.class_edit.text().strip(),
            level=int(self.level_spin.value()),
            weapon_set=int(self._profile.weapon_set if self._profile.weapon_set in (1, 2, 3) else 1),
            map_ele_penalty=int(self.penalty_spin.value()),
            target_fire_res=int(self.target_spins["fire"].value()),
            target_cold_res=int(self.target_spins["cold"].value()),
            target_lightning_res=int(self.target_spins["lightning"].value()),
            target_chaos_res=int(self.target_spins["chaos"].value()),
            fire_res=int(self.res_spins["fire"].value()),
            cold_res=int(self.res_spins["cold"].value()),
            lightning_res=int(self.res_spins["lightning"].value()),
            chaos_res=int(self.res_spins["chaos"].value()),
            req_str=int(self.attr_spins["str"].value()),
            req_dex=int(self.attr_spins["dex"].value()),
            req_int=int(self.attr_spins["int"].value()),
            spirit_total=int(self.spirit_total_spin.value()),
            spirit_reserved=int(self.spirit_reserved_spin.value()),
            source=self._profile.source,
            damage_types=[k for k, b in self._dna_dmg_btns.items() if b.isChecked()],
            playstyle_tags=[k for k, b in self._dna_tag_btns.items() if b.isChecked()],
            defence_layers=[k for k, b in self._dna_def_btns.items() if b.isChecked()],
        )

    def _refresh_preset_hints(self) -> None:
        preset = BUILD_PRESETS.get(self._profile.preset_key, BUILD_PRESETS["custom"])
        if preset.hero_hints:
            self.preset_hint_lbl.setText(" · ".join(preset.hero_hints))
            self.preset_hint_lbl.setVisible(True)
        else:
            self.preset_hint_lbl.setText("")
            self.preset_hint_lbl.setVisible(False)

    def _refresh_status_cards(self) -> None:
        p = self._profile
        all_ok = True
        specs = (
            (self.fire_card, "Fire", p.fire_res, p.target_fire_res),
            (self.cold_card, "Cold", p.cold_res, p.target_cold_res),
            (self.light_card, "Light", p.lightning_res, p.target_lightning_res),
            (self.chaos_card, "Chaos", p.chaos_res, p.target_chaos_res),
        )
        for card, name, cur, tgt in specs:
            diff = cur - tgt
            ok = diff >= 0
            if not ok:
                all_ok = False
            badge = f"+{diff}% {t('dash.build.cap_ok')}" if ok else f"{diff}% {t('dash.build.cap_break')}"
            card.update_state(f"{name} ({tgt}%)", f"{cur}%", badge, ok)

        sp_diff = p.spirit_total - p.spirit_reserved
        sp_ok = sp_diff >= 0
        if not sp_ok:
            all_ok = False
        sp_badge = (
            f"+{sp_diff} {t('dash.build.cap_ok')}"
            if sp_ok
            else f"{sp_diff} {t('dash.build.spirit_short')}"
        )
        self.spirit_card.update_state(
            t("dash.build.spirit_lbl"),
            f"{p.spirit_total}/{p.spirit_reserved}",
            sp_badge,
            sp_ok,
        )

        self.source_pill.setText((p.source or "manual").upper())
        if all_ok:
            self.overall_status_pill.setText(f"✔ {t('dash.build.status_ok')}")
            self.overall_status_pill.setStyleSheet(
                "background-color: #12281D; border: 1px solid #2E8B57; border-radius: 4px;"
                " padding: 3px 8px; color: #6EE7A8; font-size: 11px; font-weight: 700;"
            )
        else:
            self.overall_status_pill.setText(f"✖ {t('dash.build.status_break')}")
            self.overall_status_pill.setStyleSheet(
                "background-color: #2A1518; border: 1px solid #8A353D; border-radius: 4px;"
                " padding: 3px 8px; color: #F79A9E; font-size: 11px; font-weight: 700;"
            )

    def profile(self) -> BuildProfile:
        return BuildProfile.from_dict(self._profile.to_dict())

    def set_profile(self, profile: BuildProfile, *, emit_signal: bool = False) -> None:
        self._updating_ui = True
        try:
            self._profile = BuildProfile.from_dict(profile.to_dict())
            p = self._profile
            self.name_edit.setText(p.name)
            self.class_edit.setText(p.char_class)
            self.level_spin.setValue(p.level)
            self.penalty_spin.setValue(p.map_ele_penalty)

            if p.preset_key in self._preset_buttons:
                self._preset_buttons[p.preset_key].setChecked(True)
            if p.weapon_set in self._wset_buttons:
                self._wset_buttons[p.weapon_set].setChecked(True)

            self._apply_dna_to_widgets()

            self.res_spins["fire"].setValue(p.fire_res)
            self.res_spins["cold"].setValue(p.cold_res)
            self.res_spins["lightning"].setValue(p.lightning_res)
            self.res_spins["chaos"].setValue(p.chaos_res)

            self.target_spins["fire"].setValue(p.target_fire_res)
            self.target_spins["cold"].setValue(p.target_cold_res)
            self.target_spins["lightning"].setValue(p.target_lightning_res)
            self.target_spins["chaos"].setValue(p.target_chaos_res)

            self.attr_spins["str"].setValue(p.req_str)
            self.attr_spins["dex"].setValue(p.req_dex)
            self.attr_spins["int"].setValue(p.req_int)

            self.spirit_total_spin.setValue(p.spirit_total)
            self.spirit_reserved_spin.setValue(p.spirit_reserved)

            self._refresh_preset_hints()
            self._refresh_dna_summary()
            self._refresh_status_cards()
        finally:
            self._updating_ui = False

        if emit_signal:
            self.profile_changed.emit(self.profile())

    def retranslate_ui(self) -> None:
        self.title_lbl.setText(t("dash.tab.build"))
        self.sync_btn.setText(t("dash.build.sync_gear"))
        self.presets_hdr_lbl.setText(t("dash.build.presets_hdr"))
        self.apply_preset_btn.setText(t("dash.build.apply_preset").replace("&", "&&"))
        for key, btn in self._preset_buttons.items():
            btn.setText(t(f"dash.build.preset.{key}"))
        self.dna_hdr_lbl.setText(t("build.dna.hdr"))
        self.dna_dmg_lbl.setText(t("build.dna.damage"))
        self.dna_tag_lbl.setText(t("build.dna.playstyle"))
        self.dna_def_lbl.setText(t("build.dna.defence"))
        for k, b in self._dna_dmg_btns.items():
            b.setText(t(f"build.dna.dmg.{k}"))
        for k, b in self._dna_tag_btns.items():
            b.setText(t(f"build.dna.tag.{k}"))
        for k, b in self._dna_def_btns.items():
            b.setText(t(f"build.dna.def.{k}"))
        self.import_hdr_lbl.setText(t("dash.build.import_hdr"))
        self.import_edit.setPlaceholderText(t("dash.build.import_ph"))
        self.import_btn.setText(t("dash.build.import_btn"))
        self.browse_btn.setText(t("dash.build.import_file"))
        self.wset_lbl.setText(t("dash.build.weapon_set"))
        self.penalty_lbl.setText(t("dash.build.penalty_lbl"))
        self.spirit_lbl.setText(t("dash.build.spirit_lbl"))
        self._refresh_preset_hints()
        self._refresh_dna_summary()
        self._refresh_status_cards()
