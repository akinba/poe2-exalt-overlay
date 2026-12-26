"""Etkileşimli PoE 2 Pasif Yetenek Ağacı Anoint Seçici testleri ve görsel önizlemeler."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QDialog

from poe2_exalt_overlay.config import AppConfig
from poe2_exalt_overlay.i18n import set_language
from poe2_exalt_overlay.models import ParsedItem
from poe2_exalt_overlay.notable_passives import (
    ANOINTS_ENCHANT_STAT_ID,
    all_notables,
    get_notable_by_id,
)
from poe2_exalt_overlay.passive_tree_map import (
    classify_notable_categories,
    find_nearest_node,
    load_passive_tree_map,
    region_for_point,
    reset_passive_tree_map_cache,
)
from poe2_exalt_overlay.stat_matcher import StatMatcher
from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow
from poe2_exalt_overlay.ui.passive_tree_dialog import PassiveTreePickerDialog
from poe2_exalt_overlay.ui.search_studio import SharedStatFilterRow

STORMCHARGED_ID = 38535
ARTIFACT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/"
    "jetski_remote_agents_3p_devbox/ca523889-718d-48fe-929e-f06a9b1f1e25"
)
PREVIEW_OVERVIEW = ARTIFACT_DIR / "passive_tree_picker_preview.png"
PREVIEW_ZOOMED = ARTIFACT_DIR / "passive_tree_picker_zoomed_preview.png"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_passive_tree_map_pure_python_no_qt_import():
    code = (
        "import sys; "
        "import poe2_exalt_overlay.passive_tree_map as m; "
        "tm = m.load_passive_tree_map(); "
        "assert len(tm.nodes) >= 4000; "
        "assert 'PySide6' not in sys.modules"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_passive_tree_map_dataset_integrity_and_parity():
    reset_passive_tree_map_cache()
    tree_map = load_passive_tree_map()
    assert len(tree_map.nodes) >= 4000
    assert len(tree_map.edges) >= 4500
    assert len(tree_map.class_regions) == 6

    min_x, min_y, max_x, max_y = tree_map.bounds
    assert min_x < 0 < max_x
    assert min_y < 0 < max_y

    # notable_passives.json içindeki 960/960 ID'nin ağaçta kind='a' olarak bulunduğunu doğrula
    notables_path = Path("poe2_exalt_overlay/data/notable_passives.json")
    doc = json.loads(notables_path.read_text(encoding="utf-8"))
    expected_ids = {int(ent["id"]) for ent in doc["notables"]}
    assert len(expected_ids) == 960
    missing = [nid for nid in expected_ids if nid not in tree_map.nodes or tree_map.nodes[nid].kind != "a"]
    assert not missing, f"Missing anointable nodes: {missing[:10]}"

    # Stormcharged konum doğrulaması
    sc = tree_map.nodes[STORMCHARGED_ID]
    hit = find_nearest_node(tree_map, sc.x + 10, sc.y - 10, max_dist=100.0, allowed_kinds=("a",))
    assert hit is not None and hit.node_id == STORMCHARGED_ID

    # Her sınıf başlangıcı kendi bölgesine eşleşmeli
    for reg in tree_map.class_regions:
        got = region_for_point(tree_map, reg.x, reg.y)
        assert got is not None and got.key == reg.key


def test_classify_notable_categories():
    sc = get_notable_by_id(STORMCHARGED_ID)
    assert sc is not None
    sc_cats = classify_notable_categories(sc)
    assert "elem" in sc_cats or "crit" in sc_cats

    spirit_hits = [nb for nb in all_notables() if "spirit" in classify_notable_categories(nb)]
    assert len(spirit_hits) > 10


def test_hot_data_permission_error_and_catalog_reload():
    reset_passive_tree_map_cache()
    with patch("poe2_exalt_overlay.passive_tree_map.resolve_data_file", side_effect=PermissionError("denied")):
        # resolve_data_file PermissionError atarsa bile uygulama çökmemeli (boş harita döner)
        tm = load_passive_tree_map()
        assert tm.nodes == {}

    # StatMatcher.reload_data_catalogs cache'i sıfırlayıp gerçek veriyi yeniden yüklemeli
    matcher = StatMatcher()
    matcher.reload_data_catalogs()
    tm2 = load_passive_tree_map()
    assert len(tm2.nodes) >= 4000
    assert STORMCHARGED_ID in tm2.nodes


def test_passive_tree_dialog_search_categories_regions_and_selection(qapp):
    set_language("tr")
    dlg = PassiveTreePickerDialog(preselect_ids={STORMCHARGED_ID}, allow_any=True)
    dlg.resize(1140, 740)
    dlg.show()
    qapp.processEvents()

    assert dlg.notables_list.count() == 960
    assert dlg.confirm_btn.isEnabled()
    assert dlg.selected_notable is not None and dlg.selected_notable.option_id == STORMCHARGED_ID

    # Türkçe / İngilizce arama
    dlg.search_edit.setText("Stormcharged")
    qapp.processEvents()
    assert 1 <= dlg.notables_list.count() <= 10
    assert "Stormcharged" in dlg.insp_title_lbl.text()

    sc_nb = get_notable_by_id(STORMCHARGED_ID)
    assert sc_nb is not None
    if sc_nb.tr_name and sc_nb.tr_name.lower() != sc_nb.name.lower():
        dlg.search_edit.setText(sc_nb.tr_name)
        qapp.processEvents()
        assert dlg.notables_list.count() >= 1

    # Kategori filtresi: Spirit / Mana
    dlg.search_edit.setText("")
    dlg.category_buttons["spirit"].click()
    qapp.processEvents()
    spirit_count = dlg.notables_list.count()
    assert 0 < spirit_count < 960

    # Genel bakış önizlemesi (Spirit vurgulu + Stormcharged seçili)
    dlg.category_buttons["all"].click()
    dlg.search_edit.setText("Spirit")
    qapp.processEvents()
    dlg.canvas.fit_all()
    qapp.processEvents()
    if PREVIEW_OVERVIEW.parent.is_dir():
        assert dlg.grab().save(str(PREVIEW_OVERVIEW))

    # Sınıf bölgesine atlama
    dlg.search_edit.setText("")
    dlg.region_buttons["int"].click()
    qapp.processEvents()
    cam_x, cam_y = dlg.canvas.camera_pos
    assert cam_y < -1000.0
    assert dlg.canvas.zoom > 0.05

    # Stormcharged'a odaklan ve zoom'lu önizleme al
    dlg.search_edit.setText("Stormcharged")
    qapp.processEvents()
    dlg.canvas.focus_node(STORMCHARGED_ID, target_zoom=0.19)
    qapp.processEvents()
    if PREVIEW_ZOOMED.parent.is_dir():
        assert dlg.grab().save(str(PREVIEW_ZOOMED))

    # Wheel zoom testi
    z_before = dlg.canvas.zoom
    wheel = QWheelEvent(
        QPointF(240.0, 240.0),
        QPointF(240.0, 240.0),
        QPointF(0, 0).toPoint(),
        QPointF(0, 120).toPoint(),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    dlg.canvas.wheelEvent(wheel)
    assert dlg.canvas.zoom > z_before

    # Canvas click ve double-click testi
    sp = dlg.canvas.world_to_screen(
        dlg._tree_map.nodes[STORMCHARGED_ID].x,
        dlg._tree_map.nodes[STORMCHARGED_ID].y,
    )
    move_ev = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        sp,
        sp,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dlg.canvas.mouseMoveEvent(move_ev)
    assert dlg.canvas.hovered_node_id == STORMCHARGED_ID

    dbl_ev = QMouseEvent(
        QMouseEvent.Type.MouseButtonDblClick,
        sp,
        sp,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dlg.canvas.mouseDoubleClickEvent(dbl_ev)
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg.selected_notable is not None and dlg.selected_notable.option_id == STORMCHARGED_ID
    assert not dlg.picked_any
    dlg.close()


def test_passive_tree_dialog_any_button(qapp):
    dlg = PassiveTreePickerDialog(allow_any=True)
    assert dlg.any_btn is not None
    dlg.any_btn.click()
    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg.picked_any is True
    assert dlg.selected_notable is None
    dlg.close()


def test_dashboard_and_search_studio_tree_button_wiring(qapp):
    set_language("tr")
    cfg = AppConfig()
    win = DashboardWindow(config=cfg)
    win.set_upgrade_mode("custom")
    idx = win.upg_class_combo.findData("Amulets")
    if idx >= 0:
        win.upg_class_combo.setCurrentIndex(idx)
    win._refresh_anoint_bar_visibility()
    qapp.processEvents()

    assert hasattr(win, "upg_anoint_tree_btn")
    assert not win.upg_anoint_tree_btn.isHidden()
    assert "Ağaçtan Seç" in win.upg_anoint_tree_btn.text()

    sc = get_notable_by_id(STORMCHARGED_ID)
    assert sc is not None

    # Mock dialog returning Stormcharged
    def _fake_exec_sc(self):
        self.selected_notable = sc
        self.picked_any = False
        return QDialog.DialogCode.Accepted

    with patch.object(PassiveTreePickerDialog, "exec", _fake_exec_sc):
        win._on_open_passive_tree_clicked()

    anoint_rows = [fw.row for fw in win._custom_filter_widgets if fw.row.stat_id == ANOINTS_ENCHANT_STAT_ID]
    assert len(anoint_rows) == 1
    assert anoint_rows[0].option_id == STORMCHARGED_ID

    # Mock dialog returning picked_any=True
    win.clear_custom_filters()

    def _fake_exec_any(self):
        self.selected_notable = None
        self.picked_any = True
        return QDialog.DialogCode.Accepted

    with patch.object(PassiveTreePickerDialog, "exec", _fake_exec_any):
        win._on_open_passive_tree_clicked()

    anoint_rows = [fw.row for fw in win._custom_filter_widgets if fw.row.stat_id == ANOINTS_ENCHANT_STAT_ID]
    assert len(anoint_rows) == 1
    assert anoint_rows[0].option_id is None
    win.close()

    # SharedStatFilterRow (Live Search Studio)
    entries = [
        {"display": "Allocates #", "stat_id": ANOINTS_ENCHANT_STAT_ID, "has_options": True},
        {"display": "+# to Spirit", "stat_id": "explicit.stat_3981240776"},
    ]
    num_row = SharedStatFilterRow(entries, stat_id="explicit.stat_3981240776", min_val=30.0)
    assert num_row.option_tree_btn.isHidden()

    an_row = SharedStatFilterRow(entries, stat_id=ANOINTS_ENCHANT_STAT_ID, option_id=None)
    assert not an_row.option_tree_btn.isHidden()

    with patch.object(PassiveTreePickerDialog, "exec", _fake_exec_sc):
        an_row._on_pick_option_tree_clicked()
    spec = an_row.to_unified_spec()
    assert spec is not None and spec.option_id == STORMCHARGED_ID

    with patch.object(PassiveTreePickerDialog, "exec", _fake_exec_any):
        an_row._on_pick_option_tree_clicked()
    spec2 = an_row.to_unified_spec()
    assert spec2 is not None and spec2.option_id is None
    num_row.close()
    an_row.close()
