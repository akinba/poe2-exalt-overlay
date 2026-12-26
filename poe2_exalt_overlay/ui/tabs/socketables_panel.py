"""PoE 2 soketlenebilir öğeler (Runes, Soul Cores, Idols, Abyssal Eyes) karşılaştırma ve simülatör paneli."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...i18n import t
from ...models import CraftPlanResult, CurrencyRates, EconomyQuote, ParsedItem
from ...socketables import (
    SocketableOption,
    _norm_key,
    simulate_socket_loadout,
)
from ..theme import format_exalted

_FAM_COLORS: dict[str, str] = {
    "Rune": "#7DAFFF",
    "SoulCore": "#F3CA63",
    "Idol": "#6EE7A8",
    "AbyssalEye": "#D17CF2",
}

_FAMILY_CHIPS: tuple[str, ...] = ("all", "Rune", "SoulCore", "Idol", "AbyssalEye", "endgame")


class SocketablesPanel(QWidget):
    """Canlı fiyatlı Soketlenebilir karşılaştırma tablosu + interaktif Slot Simülatörü."""

    lookup_market_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._item: ParsedItem | None = None
        self._rates: CurrencyRates | None = None
        self._build_profile: Any | None = None
        self._base_sockets: int = 1
        self._options: list[SocketableOption] = []
        self._visible_options: list[SocketableOption] = []
        self._quotes_by_name: dict[str, EconomyQuote] = {}
        self._slot_choices: dict[int, SocketableOption | None] = {}
        self._active_slot: int = 0
        self._family_filter: str = "all"
        self._slot_buttons: list[QPushButton] = []
        self._family_buttons: dict[str, QPushButton] = {}
        self._updating_ui = False

        self._build_ui()
        self.retranslate_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        # 1) Interactive Simulator GoldCard
        sim_card = QFrame()
        sim_card.setObjectName("GoldCard")
        sim_lay = QVBoxLayout(sim_card)
        sim_lay.setContentsMargins(10, 6, 10, 6)
        sim_lay.setSpacing(4)

        slot_row = QHBoxLayout()
        slot_row.setSpacing(6)
        self.sim_slots_lbl = QLabel()
        self.sim_slots_lbl.setStyleSheet("color:#F3CA63;font-size:11px;font-weight:700;background:transparent;")
        slot_row.addWidget(self.sim_slots_lbl)

        self.slot_container = QHBoxLayout()
        self.slot_container.setSpacing(5)
        slot_row.addLayout(self.slot_container)

        slot_row.addStretch(1)

        self.plus_one_chk = QCheckBox()
        self.plus_one_chk.toggled.connect(self._on_sim_option_changed)
        slot_row.addWidget(self.plus_one_chk)

        self.q20_chk = QCheckBox()
        self.q20_chk.toggled.connect(self._on_sim_option_changed)
        slot_row.addWidget(self.q20_chk)

        self.shaman_chk = QCheckBox()
        self.shaman_chk.toggled.connect(self._on_sim_option_changed)
        slot_row.addWidget(self.shaman_chk)

        self.reset_btn = QPushButton()
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self._on_reset_slots)
        slot_row.addWidget(self.reset_btn)
        sim_lay.addLayout(slot_row)

        hero_row = QHBoxLayout()
        hero_row.setSpacing(8)
        self.before_lbl = QLabel("—")
        self.before_lbl.setStyleSheet("color:#B5BED4;font-size:12px;font-weight:600;background:transparent;")
        hero_row.addWidget(self.before_lbl)

        self.arrow_lbl = QLabel("→")
        self.arrow_lbl.setStyleSheet("color:#F3CA63;font-size:13px;font-weight:700;background:transparent;")
        hero_row.addWidget(self.arrow_lbl)

        self.after_lbl = QLabel("—")
        self.after_lbl.setStyleSheet("color:#F5E8C4;font-size:12px;font-weight:700;background:transparent;")
        hero_row.addWidget(self.after_lbl, 1)

        self.delta_pill = QLabel("—")
        self.delta_pill.setStyleSheet(
            "background-color:#152A20;border:1px solid #2E8B57;border-radius:4px;"
            "padding:2px 8px;color:#6EE7A8;font-size:11px;font-weight:700;"
        )
        hero_row.addWidget(self.delta_pill)

        self.cost_pill = QLabel("—")
        self.cost_pill.setStyleSheet(
            "background-color:#262115;border:1px solid #6E5827;border-radius:4px;"
            "padding:2px 8px;color:#F3CA63;font-size:11px;font-weight:700;"
        )
        hero_row.addWidget(self.cost_pill)
        sim_lay.addLayout(hero_row)

        self.extra_lbl = QLabel("")
        self.extra_lbl.setWordWrap(True)
        self.extra_lbl.setStyleSheet("color:#9DA7BE;font-size:10px;background:transparent;")
        self.extra_lbl.hide()
        sim_lay.addWidget(self.extra_lbl)

        self.warn_lbl = QLabel("")
        self.warn_lbl.setWordWrap(True)
        self.warn_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.warn_lbl.setStyleSheet("color:#F48B8B;font-size:11px;font-weight:600;background:transparent;")
        self.warn_lbl.hide()
        sim_lay.addWidget(self.warn_lbl)
        root.addWidget(sim_card)

        # 2) Filter & Sort bar
        flt_row = QHBoxLayout()
        flt_row.setSpacing(4)
        self.fam_group = QButtonGroup(self)
        self.fam_group.setExclusive(True)
        for fk in _FAMILY_CHIPS:
            btn = QPushButton()
            btn.setObjectName("ChipButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("padding: 3px 9px;")
            if fk == "all":
                btn.setChecked(True)
            btn.clicked.connect(lambda _chk=False, k=fk: self._on_family_clicked(k))
            self.fam_group.addButton(btn)
            self._family_buttons[fk] = btn
            flt_row.addWidget(btn)

        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(85)
        self.search_edit.textChanged.connect(self._render_table)
        flt_row.addWidget(self.search_edit, 1)

        self.sort_combo = QComboBox()
        self.sort_combo.addItem("", "score")
        self.sort_combo.addItem("", "delta")
        self.sort_combo.addItem("", "fp")
        self.sort_combo.addItem("", "price_asc")
        self.sort_combo.addItem("", "price_desc")
        self.sort_combo.currentIndexChanged.connect(self._render_table)
        flt_row.addWidget(self.sort_combo)

        self.budget_chk = QCheckBox()
        self.budget_chk.toggled.connect(self._render_table)
        flt_row.addWidget(self.budget_chk)
        root.addLayout(flt_row)

        # 3) Comparison Table (7 cols)
        self.table = QTableWidget(0, 7)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setMinimumHeight(96)
        self.table.cellClicked.connect(self._on_row_clicked)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)
        root.addWidget(self.table, 1)

        # 4) Compact Inspector SurfaceCard
        insp = QFrame()
        insp.setObjectName("SurfaceCard")
        insp_lay = QVBoxLayout(insp)
        insp_lay.setContentsMargins(10, 5, 10, 5)
        insp_lay.setSpacing(3)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.insp_title_lbl = QLabel()
        self.insp_title_lbl.setStyleSheet("color:#F3CA63;font-size:12px;font-weight:700;background:transparent;")
        hdr.addWidget(self.insp_title_lbl, 1)

        self.equip_btn = QPushButton()
        self.equip_btn.setObjectName("GoldButton")
        self.equip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.equip_btn.clicked.connect(self._on_equip_selected)
        hdr.addWidget(self.equip_btn)

        self.equip_all_btn = QPushButton()
        self.equip_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.equip_all_btn.clicked.connect(self._on_equip_all)
        hdr.addWidget(self.equip_all_btn)

        self.market_btn = QPushButton()
        self.market_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.market_btn.clicked.connect(self._on_lookup_market)
        hdr.addWidget(self.market_btn)
        insp_lay.addLayout(hdr)

        self.insp_mods_lbl = QLabel()
        self.insp_mods_lbl.setWordWrap(True)
        self.insp_mods_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.insp_mods_lbl.setStyleSheet("color:#D4DAE8;font-size:11px;background:transparent;")
        insp_lay.addWidget(self.insp_mods_lbl)

        self.insp_warn_lbl = QLabel("")
        self.insp_warn_lbl.setWordWrap(True)
        self.insp_warn_lbl.setStyleSheet("color:#F48B8B;font-size:10px;font-weight:600;background:transparent;")
        self.insp_warn_lbl.hide()
        insp_lay.addWidget(self.insp_warn_lbl)
        root.addWidget(insp)

        self._rebuild_slot_buttons()

    def _effective_slot_count(self) -> int:
        base = max(1, int(self._base_sockets or 1))
        extra = 1 if self.plus_one_chk.isChecked() else 0
        return min(3, base + extra)

    def _rebuild_slot_buttons(self) -> None:
        while self.slot_container.count():
            child = self.slot_container.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._slot_buttons.clear()

        count = self._effective_slot_count()
        if self._active_slot >= count:
            self._active_slot = max(0, count - 1)

        for idx in range(count):
            opt = self._slot_choices.get(idx)
            short_name = opt.item.name.replace("Greater ", "Gr. ").replace("Perfect ", "Perf. ").replace("Soul Core of ", "SC: ") if opt else t("sock.slot_empty")
            if len(short_name) > 18:
                short_name = short_name[:17] + "…"
            btn = QPushButton(f"#{idx + 1}: {short_name}")
            btn.setObjectName("ChipButton")
            btn.setCheckable(True)
            btn.setChecked(idx == self._active_slot)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(opt.item.name if opt else t("sock.slot_tip"))
            btn.clicked.connect(lambda _chk=False, s=idx: self._on_slot_clicked(s))
            self.slot_container.addWidget(btn)
            self._slot_buttons.append(btn)

    def _on_slot_clicked(self, idx: int) -> None:
        self._active_slot = idx
        for i, b in enumerate(self._slot_buttons):
            b.setChecked(i == idx)

    def _on_sim_option_changed(self, _checked: bool = False) -> None:
        if self._updating_ui:
            return
        self._rebuild_slot_buttons()
        self._update_simulation()
        self._render_table()

    def _on_reset_slots(self) -> None:
        self._slot_choices.clear()
        self._active_slot = 0
        self._rebuild_slot_buttons()
        self._update_simulation()

    def _on_family_clicked(self, key: str) -> None:
        self._family_filter = key
        self._render_table()

    def set_build_profile(self, profile: Any | None) -> None:
        self._build_profile = profile
        if profile is not None and hasattr(profile, "is_shaman_bonded"):
            prev = self._updating_ui
            self._updating_ui = True
            try:
                self.shaman_chk.setChecked(bool(profile.is_shaman_bonded()))
            finally:
                self._updating_ui = prev
            self._update_simulation()

    def set_plan(self, plan: CraftPlanResult, rates: CurrencyRates | None = None) -> None:
        self._item = plan.analysis.item
        self._rates = rates or plan.rates
        self._options = list(getattr(plan, "socketable_options", None) or [])
        self._base_sockets = max(1, int(getattr(plan, "effective_sockets", 0) or plan.analysis.max_sockets or 1))

        self._quotes_by_name = {}
        for opt in self._options:
            if opt.unit_price_ex is not None:
                self._quotes_by_name[_norm_key(opt.item.name)] = EconomyQuote(
                    name=opt.item.name,
                    base_type=opt.item.name,
                    category=opt.item.family,
                    exalted_value=float(opt.unit_price_ex),
                    divine_value=float(opt.divine_unit or 0.0),
                    chaos_value=0.0,
                    change_7d=opt.change_7d,
                    volume_exalted=opt.volume_ex,
                    icon_url=opt.icon_url,
                )

        prev = self._updating_ui
        self._updating_ui = True
        try:
            self.plus_one_chk.setChecked(False)
            self.q20_chk.setChecked((self._item.quality or 0) < 20 and plan.analysis.can_quality_socket)
            self.shaman_chk.setChecked(bool(getattr(plan, "is_shaman_bonded", False)))
        finally:
            self._updating_ui = prev

        # Keep existing choices only if still valid for this item
        valid_names = {o.item.name: o for o in self._options}
        new_choices: dict[int, SocketableOption | None] = {}
        for idx, prev_opt in self._slot_choices.items():
            if idx < self._effective_slot_count() and prev_opt is not None and prev_opt.item.name in valid_names:
                new_choices[idx] = valid_names[prev_opt.item.name]
        self._slot_choices = new_choices

        # Auto-preview top recommendation if nothing equipped yet
        if not self._slot_choices and self._options:
            top = self._options[0]
            fill_n = 1 if top.effect.limit == 1 else min(self._effective_slot_count(), max(1, top.max_copies))
            for i in range(fill_n):
                self._slot_choices[i] = top

        self._rebuild_slot_buttons()
        self._update_simulation()
        self._render_table()

    def _update_simulation(self) -> None:
        if self._item is None:
            self.before_lbl.setText("—")
            self.after_lbl.setText("—")
            self.delta_pill.setText("—")
            self.cost_pill.setText("—")
            self.extra_lbl.hide()
            self.warn_lbl.hide()
            return

        slot_count = self._effective_slot_count()
        chosen = [
            (opt.item, opt.effect)
            for idx in range(slot_count)
            if (opt := self._slot_choices.get(idx)) is not None
        ]
        char_lv = int(getattr(self._build_profile, "level", 0) or 0) if self._build_profile is not None else 0
        res = simulate_socket_loadout(
            self._item,
            chosen,
            quotes_by_name=self._quotes_by_name,
            rates=self._rates,
            assume_q20=self.q20_chk.isChecked(),
            replace_existing=True,
            is_shaman=self.shaman_chk.isChecked(),
            char_level=char_lv,
        )

        self.before_lbl.setText(res.before_summary)
        self.after_lbl.setText(res.after_summary)
        self.delta_pill.setText(res.delta_summary)
        if res.delta_pct > 0:
            self.delta_pill.setStyleSheet(
                "background-color:#152A20;border:1px solid #2E8B57;border-radius:4px;"
                "padding:2px 8px;color:#6EE7A8;font-size:11px;font-weight:700;"
            )
        elif res.delta_pct < 0:
            self.delta_pill.setStyleSheet(
                "background-color:#2A1518;border:1px solid #8A353D;border-radius:4px;"
                "padding:2px 8px;color:#F79A9E;font-size:11px;font-weight:700;"
            )
        else:
            self.delta_pill.setStyleSheet(
                "background-color:#1D2230;border:1px solid #353D52;border-radius:4px;"
                "padding:2px 8px;color:#CFD6E6;font-size:11px;font-weight:600;"
            )

        if res.total_cost_ex is None:
            self.cost_pill.setText(t("sock.cost_na"))
        elif res.total_cost_div is not None and res.total_cost_div >= 0.5:
            self.cost_pill.setText(f"{format_exalted(res.total_cost_ex)} ({res.total_cost_div:.2f} Div)")
        else:
            self.cost_pill.setText(format_exalted(res.total_cost_ex))

        extras = list(res.global_bonuses[:4]) + list(res.bonded_bonuses[:2])
        if extras:
            self.extra_lbl.setText("  ·  ".join(extras))
            self.extra_lbl.show()
        else:
            self.extra_lbl.hide()

        if res.warnings:
            self.warn_lbl.setText("  |  ".join(res.warnings))
            self.warn_lbl.show()
        else:
            self.warn_lbl.hide()

    def _render_table(self) -> None:
        q = self.search_edit.text().strip().lower()
        fam = self._family_filter
        budget_only = self.budget_chk.isChecked()
        sort_key = str(self.sort_combo.currentData() or "score")
        slot_count = self._effective_slot_count()

        filtered: list[SocketableOption] = []
        for opt in self._options:
            if fam == "endgame":
                if opt.item.tier not in ("endgame", "ancient", "perfect") and not opt.is_meta:
                    continue
            elif fam != "all" and opt.item.family != fam:
                continue
            if budget_only and opt.unit_price_ex is not None and opt.unit_price_ex > 50.0:
                continue
            if q:
                blob = " ".join((opt.item.name, opt.item.family, " ".join(opt.effect.mods), " ".join(opt.effect.bonded), opt.fixes_build_gap)).lower()
                if q not in blob:
                    continue
            filtered.append(opt)

        if sort_key == "delta":
            filtered.sort(key=lambda o: (-o.delta_pct, -o.score))
        elif sort_key == "fp":
            filtered.sort(key=lambda o: (-o.value_score, -o.score))
        elif sort_key == "price_asc":
            filtered.sort(key=lambda o: (o.unit_price_ex if o.unit_price_ex is not None else 1e9, -o.score))
        elif sort_key == "price_desc":
            filtered.sort(key=lambda o: (-(o.unit_price_ex if o.unit_price_ex is not None else -1.0), -o.score))
        else:
            filtered.sort(key=lambda o: (-o.score, o.unit_price_ex if o.unit_price_ex is not None else 1e9))

        self._visible_options = filtered
        self.table.setRowCount(len(filtered))

        is_shaman = self.shaman_chk.isChecked()
        for r, opt in enumerate(filtered):
            name_txt = opt.item.name
            if opt.is_meta:
                name_txt = f"★ {name_txt}"
            it_name = QTableWidgetItem(name_txt)
            it_name.setForeground(QColor("#F3CA63" if opt.is_meta else "#E7EAF2"))
            if opt.warnings:
                it_name.setToolTip(" · ".join(opt.warnings))
            self.table.setItem(r, 0, it_name)

            fam_lbl = opt.item.family
            if opt.item.family == "AbyssalEye":
                fam_lbl = "Abyss Eye"
            elif opt.item.family == "SoulCore":
                fam_lbl = "Soul Core"
            it_fam = QTableWidgetItem(fam_lbl)
            it_fam.setForeground(QColor(_FAM_COLORS.get(opt.item.family, "#CFD6E6")))
            it_fam.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r, 1, it_fam)

            mod_txt = " / ".join(opt.effect.mods[:2])
            if opt.effect.bonded and is_shaman:
                mod_txt += f"  [Bonded: {opt.effect.bonded[0]}]"
            it_mod = QTableWidgetItem(mod_txt)
            it_mod.setToolTip("\n".join(list(opt.effect.mods) + [f"[Bonded] {b}" for b in opt.effect.bonded]))
            self.table.setItem(r, 2, it_mod)

            d_txt = opt.delta_summary
            if opt.fixes_build_gap:
                d_txt = f"{d_txt} ★"
            it_delta = QTableWidgetItem(d_txt)
            it_delta.setForeground(QColor("#6EE7A8" if opt.delta_pct > 0 or opt.fixes_build_gap else "#CFD6E6"))
            if opt.fixes_build_gap:
                it_delta.setToolTip(opt.fixes_build_gap)
            self.table.setItem(r, 3, it_delta)

            fp_txt = f"{opt.value_score:.2f}" if opt.value_score > 0 else "—"
            it_fp = QTableWidgetItem(fp_txt)
            it_fp.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 4, it_fp)

            copies = 1 if opt.effect.limit == 1 else min(opt.max_copies, slot_count)
            if opt.unit_price_ex is not None:
                p_total = opt.unit_price_ex * copies
                p_txt = format_exalted(p_total) if copies == 1 else f"{format_exalted(p_total)} ({copies}x)"
                it_price = QTableWidgetItem(p_txt)
                it_price.setForeground(QColor("#F3CA63"))
                if opt.divine_unit and opt.divine_unit >= 0.5:
                    it_price.setToolTip(f"~{opt.divine_unit:.2f} Div / ea")
            else:
                it_price = QTableWidgetItem("—")
                it_price.setForeground(QColor("#8A93A6"))
            it_price.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 5, it_price)

            if opt.change_7d is not None:
                ch_txt = f"{opt.change_7d:+.1f}%"
                it_ch = QTableWidgetItem(ch_txt)
                it_ch.setForeground(QColor("#6EE7A8" if opt.change_7d >= 0 else "#F48B8B"))
            else:
                it_ch = QTableWidgetItem("—")
                it_ch.setForeground(QColor("#8A93A6"))
            it_ch.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 6, it_ch)

        if filtered:
            self.table.selectRow(0)
            self._show_inspector(filtered[0])
        else:
            self.insp_title_lbl.setText(t("sock.empty_title"))
            self.insp_mods_lbl.setText(t("sock.empty_body"))
            self.insp_warn_lbl.hide()

    def _selected_option(self) -> SocketableOption | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._visible_options):
            return self._visible_options[row]
        return None

    def _show_inspector(self, opt: SocketableOption) -> None:
        meta = [opt.item.family, opt.item.tier.title()]
        if opt.unit_price_ex is not None:
            meta.append(f"{format_exalted(opt.unit_price_ex)} / ea")
        self.insp_title_lbl.setText(f"{opt.item.name}  —  {' · '.join(meta)}")
        lines = list(opt.effect.mods)
        if opt.effect.bonded:
            prefix = "[Bonded ON]" if self.shaman_chk.isChecked() else "[Bonded — Shaman]"
            lines.extend(f"{prefix} {b}" for b in opt.effect.bonded)
        if opt.fixes_build_gap:
            lines.append(f"★ {t('sock.fixes_gap')}: {opt.fixes_build_gap}")
        self.insp_mods_lbl.setText("  ·  ".join(lines) or "—")
        if opt.warnings:
            self.insp_warn_lbl.setText("⚠ " + "  ·  ".join(opt.warnings))
            self.insp_warn_lbl.show()
        else:
            self.insp_warn_lbl.hide()

    def _on_row_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._visible_options):
            self._show_inspector(self._visible_options[row])

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._visible_options):
            self._equip_option_into_slot(self._visible_options[row], self._active_slot)

    def _equip_option_into_slot(self, opt: SocketableOption, slot_idx: int) -> None:
        self._slot_choices[slot_idx] = opt
        self._rebuild_slot_buttons()
        self._update_simulation()

    def _on_equip_selected(self) -> None:
        opt = self._selected_option()
        if opt is not None:
            self._equip_option_into_slot(opt, self._active_slot)

    def _on_equip_all(self) -> None:
        opt = self._selected_option()
        if opt is None:
            return
        count = self._effective_slot_count()
        for idx in range(count):
            self._slot_choices[idx] = opt
        self._rebuild_slot_buttons()
        self._update_simulation()

    def _on_lookup_market(self) -> None:
        opt = self._selected_option()
        if opt is not None and opt.item.name:
            self.lookup_market_requested.emit(opt.item.name)

    def retranslate_ui(self) -> None:
        self.sim_slots_lbl.setText(t("sock.sim_slots"))
        self.plus_one_chk.setText(t("sock.plus_one"))
        self.q20_chk.setText(t("sock.q20"))
        self.shaman_chk.setText(t("sock.shaman"))
        self.reset_btn.setText(t("sock.reset"))
        for fk, btn in self._family_buttons.items():
            btn.setText(t(f"sock.fam.{fk}"))
        self.search_edit.setPlaceholderText(t("sock.search_ph"))
        for i, key in enumerate(("score", "delta", "fp", "price_asc", "price_desc")):
            self.sort_combo.setItemText(i, t(f"sock.sort.{key}"))
        self.budget_chk.setText(t("sock.budget_50"))
        self.table.setHorizontalHeaderLabels([
            t("sock.col.name"),
            t("sock.col.family"),
            t("sock.col.effect"),
            t("sock.col.delta"),
            t("sock.col.fp"),
            t("sock.col.price"),
            t("sock.col.change"),
        ])
        self.equip_btn.setText(t("sock.btn.equip_slot"))
        self.equip_all_btn.setText(t("sock.btn.equip_all"))
        self.market_btn.setText(t("sock.btn.market"))
        self._rebuild_slot_buttons()
        self._update_simulation()
        opt = self._selected_option()
        if opt is not None:
            self._show_inspector(opt)
        else:
            self.insp_title_lbl.setText(t("sock.empty_title"))
            self.insp_mods_lbl.setText(t("sock.empty_body"))
