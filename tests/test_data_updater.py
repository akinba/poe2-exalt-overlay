"""Sıcak veri (hot-data) paketi üretimi, güvenlik doğrulaması ve atomik kurulum testleri."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
import zipfile
from pathlib import Path

import httpx
import pytest

from poe2_exalt_overlay import data_updater as du
from poe2_exalt_overlay.data_updater import (
    DATA_BUNDLE_ASSET,
    DATA_MANIFEST_ASSET,
    MANIFEST_FILENAME,
    DataUpdateInfo,
    HotDataUpdater,
    get_hot_data_dir,
    resolve_data_file,
    validate_zip_member,
)
from scripts.build_data_bundle import build_data_bundle

REPO_DATA_DIR = Path(__file__).resolve().parents[1] / "poe2_exalt_overlay" / "data"


def _make_zip_bytes(entries: list[tuple[str | zipfile.ZipInfo, bytes]]) -> bytes:
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name_or_info, data in entries:
            zf.writestr(name_or_info, data)
    return buf.getvalue()


def _make_mock_release_client(
    bundle_bytes: bytes,
    manifest_payload: dict,
    *,
    tag: str = "v1.24.0",
    as_list: bool = False,
    content_length_override: str | None = None,
) -> httpx.Client:
    release_obj = {
        "tag_name": tag,
        "draft": False,
        "assets": [
            {
                "name": DATA_MANIFEST_ASSET,
                "browser_download_url": f"https://example.com/dl/{DATA_MANIFEST_ASSET}",
                "size": len(json.dumps(manifest_payload)),
            },
            {
                "name": DATA_BUNDLE_ASSET,
                "browser_download_url": f"https://example.com/dl/{DATA_BUNDLE_ASSET}",
                "size": len(bundle_bytes),
            },
        ],
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/releases/latest") or url.endswith("/releases"):
            if as_list:
                return httpx.Response(
                    200,
                    json=[
                        {"tag_name": "v9.9.9-draft", "draft": True, "assets": release_obj["assets"]},
                        {"tag_name": "v1.24.1", "draft": False, "assets": []},
                        release_obj,
                    ],
                )
            return httpx.Response(200, json=release_obj)
        if url.endswith(f"/{DATA_MANIFEST_ASSET}"):
            return httpx.Response(200, json=manifest_payload)
        if url.endswith(f"/{DATA_BUNDLE_ASSET}"):
            headers = {
                "content-length": content_length_override
                if content_length_override is not None
                else str(len(bundle_bytes))
            }
            return httpx.Response(200, content=bundle_bytes, headers=headers)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(_handler))


def _make_info_for_zip(
    bundle_bytes: bytes,
    *,
    data_version: str = "2026.12.20",
    file_count: int = 1,
    files: dict[str, str] | None = None,
    sha256_override: str | None = None,
    bundle_size_override: int | None = None,
) -> DataUpdateInfo:
    return DataUpdateInfo(
        data_version=data_version,
        bundle_url=f"https://example.com/dl/{DATA_BUNDLE_ASSET}",
        bundle_size=len(bundle_bytes) if bundle_size_override is None else bundle_size_override,
        bundle_sha256=hashlib.sha256(bundle_bytes).hexdigest()
        if sha256_override is None
        else sha256_override,
        manifest_url=f"https://example.com/dl/{DATA_MANIFEST_ASSET}",
        file_count=file_count,
        release_tag="v1.24.0",
        files=files or {},
    )


def test_build_data_bundle_real_repo_roundtrip_and_determinism(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out1 = tmp_path / "dist1"
    out2 = tmp_path / "dist2"
    bundle1, manifest1_path, manifest1 = build_data_bundle(
        data_dir=REPO_DATA_DIR,
        output_dir=out1,
        version="2026.12.20",
        min_app_version="1.23.0",
    )
    bundle2, _manifest2_path, manifest2 = build_data_bundle(
        data_dir=REPO_DATA_DIR,
        output_dir=out2,
        version="2026.12.20",
        min_app_version="1.23.0",
    )

    assert bundle1.name == DATA_BUNDLE_ASSET
    assert manifest1_path.name == DATA_MANIFEST_ASSET
    assert manifest1["data_version"] == "2026.12.20"
    assert manifest1["min_app_version"] == "1.23.0"
    assert manifest1["bundle_name"] == DATA_BUNDLE_ASSET
    assert manifest1["bundle_size"] == bundle1.stat().st_size
    assert manifest1["bundle_sha256"] == manifest2["bundle_sha256"]
    assert manifest1["file_count"] == len(manifest1["files"])
    assert manifest1["file_count"] >= 16
    assert "data/core_stats.json" in manifest1["files"]
    assert "data/item_names.json" in manifest1["files"]
    assert "data/base_icons.json" in manifest1["files"]
    assert "data/cheatsheets.json" in manifest1["files"]
    assert "data/craft_pools.json" in manifest1["files"]
    assert "data/tr_client_map.json" in manifest1["files"]
    assert "data/client_maps/tr.json" in manifest1["files"]
    assert bundle1.read_bytes() == bundle2.read_bytes()

    # Check ZIP entries all live under data/
    with zipfile.ZipFile(bundle1, "r") as zf:
        names = zf.namelist()
        assert len(names) == manifest1["file_count"]
        assert all(n.startswith("data/") and n.endswith(".json") for n in names)

    # Roundtrip check + download + install + resolve_data_file + rollback
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(du, "get_cache_dir", lambda: cache_dir)
    assert get_hot_data_dir() == cache_dir / "hot_data"
    assert resolve_data_file("core_stats.json") is None

    bundle_bytes = bundle1.read_bytes()
    client = _make_mock_release_client(bundle_bytes, manifest1)
    updater = HotDataUpdater(
        http_client=client,
        hot_data_dir=cache_dir / "hot_data",
        cache_dir=cache_dir,
    )
    try:
        assert updater.local_data_version() == ""
        info = updater.check_for_data_update(current_app_version="1.23.0")
        assert info is not None
        assert info.data_version == "2026.12.20"
        assert info.file_count == manifest1["file_count"]
        assert info.release_tag == "v1.24.0"

        progress: list[tuple[int, int]] = []
        ok, msg = updater.download_and_install(info, progress_cb=lambda d, t: progress.append((d, t)))
        assert ok, msg
        assert progress and progress[-1][0] == len(bundle_bytes)
        assert updater.local_data_version() == "2026.12.20"

        # Hit via both short relative path and data/-prefixed path
        resolved_short = resolve_data_file("core_stats.json")
        resolved_prefixed = resolve_data_file("data/core_stats.json")
        resolved_nested = resolve_data_file("client_maps/tr.json")
        assert resolved_short is not None and resolved_short.is_file()
        assert resolved_short == resolved_prefixed
        assert resolved_nested is not None and resolved_nested.is_file()
        assert resolved_nested.read_bytes() == (REPO_DATA_DIR / "client_maps" / "tr.json").read_bytes()

        # Fallback cases
        assert resolve_data_file("does_not_exist.json") is None
        assert resolve_data_file("../core_stats.json") is None
        assert resolve_data_file("/etc/passwd.json") is None
        assert resolve_data_file("data/notes.txt") is None

        # Same version skipped unless force=True
        assert updater.check_for_data_update(current_app_version="1.23.0") is None
        forced = updater.check_for_data_update(current_app_version="1.23.0", force=True)
        assert forced is not None and forced.data_version == "2026.12.20"

        # No leftover temp files in cache_dir
        assert not list(cache_dir.glob(".hot_data_*"))

        # Rollback clears everything cleanly
        updater.rollback_or_clear()
        assert not (cache_dir / "hot_data").exists()
        assert updater.local_data_version() == ""
        assert resolve_data_file("core_stats.json") is None
    finally:
        updater.close()
        client.close()


def test_min_app_version_gate_and_release_list_selection(tmp_path: Path) -> None:
    sample_data = tmp_path / "src_data"
    sample_data.mkdir()
    (sample_data / "core_stats.json").write_text('{"ok": true}', encoding="utf-8")

    bundle_path, _manifest_path, manifest = build_data_bundle(
        data_dir=sample_data,
        output_dir=tmp_path / "dist",
        version="2026.12.25",
        min_app_version="1.25.0",
    )
    client = _make_mock_release_client(
        bundle_path.read_bytes(),
        manifest,
        tag="v1.25.0",
        as_list=True,
    )
    updater = HotDataUpdater(
        http_client=client,
        hot_data_dir=tmp_path / "hot_data",
        api_url="https://api.github.com/repos/akinba/poe2-exalt-overlay/releases",
    )
    try:
        # Older app version rejected
        assert updater.check_for_data_update(current_app_version="1.24.9") is None
        # Exact min_app_version accepted (and draft/empty releases skipped)
        info = updater.check_for_data_update(current_app_version="1.25.0")
        assert info is not None
        assert info.release_tag == "v1.25.0"
        assert info.data_version == "2026.12.25"
    finally:
        updater.close()
        client.close()


def test_sha256_mismatch_and_per_file_sha256_mismatch_rejected(tmp_path: Path) -> None:
    payload = b'{"stats": []}'
    bundle = _make_zip_bytes([("data/core_stats.json", payload)])
    client = _make_mock_release_client(bundle, {})
    hot_dir = tmp_path / "hot_data"
    updater = HotDataUpdater(http_client=client, hot_data_dir=hot_dir)
    try:
        # Whole-bundle SHA mismatch
        bad_info = _make_info_for_zip(bundle, sha256_override="0" * 64)
        ok, err = updater.download_and_install(bad_info)
        assert not ok
        assert "SHA-256" in err
        assert not hot_dir.exists()
        assert not list(tmp_path.glob(".hot_data_*"))

        # Missing SHA-256 fails closed
        empty_sha_info = _make_info_for_zip(bundle, sha256_override="")
        ok, err = updater.download_and_install(empty_sha_info)
        assert not ok
        assert "SHA-256" in err

        # Per-file SHA-256 mismatch (even with valid bundle SHA-256)
        bad_file_info = _make_info_for_zip(bundle, files={"data/core_stats.json": "f" * 64})
        ok, err = updater.download_and_install(bad_file_info)
        assert not ok
        assert "SHA-256" in err
        assert not hot_dir.exists()
    finally:
        updater.close()
        client.close()


@pytest.mark.parametrize(
    "bad_entry",
    [
        "../evil.json",
        "data/../../evil.json",
        "/etc/passwd.json",
        "C:/evil.json",
        "data\\evil.json",
        "data\\..\\..\\evil.json",
        "other/core_stats.json",
        "core_stats.json",
    ],
)
def test_zip_slip_entries_rejected(tmp_path: Path, bad_entry: str) -> None:
    if "\\" in bad_entry:
        # Directly verify validate_zip_member rejects raw backslashes on every OS.
        raw_info = zipfile.ZipInfo("data/placeholder.json")
        raw_info.filename = bad_entry
        rejected_name, rejected_err = validate_zip_member(raw_info)
        assert rejected_name is None and rejected_err
        # On Windows, CPython's ZipFile._RealGetContents passes archive filenames
        # through ZipInfo.__init__, which normalizes os.sep ('\\') to '/' on read.
        # Thus 'data\\evil.json' becomes the safe path 'data/evil.json', while
        # traversal paths like 'data\\..\\..\\evil.json' are still rejected E2E.
        if os.sep == "\\" and ".." not in bad_entry:
            return
    bundle = _make_zip_bytes([(bad_entry, b'{"evil": true}')])
    client = _make_mock_release_client(bundle, {})
    hot_dir = tmp_path / "hot_data"
    updater = HotDataUpdater(http_client=client, hot_data_dir=hot_dir)
    try:
        info = _make_info_for_zip(bundle)
        ok, err = updater.download_and_install(info)
        assert not ok, f"Expected rejection for {bad_entry!r}"
        assert err
        assert not hot_dir.exists()
        assert not (tmp_path / "evil.json").exists()
    finally:
        updater.close()
        client.close()


def test_symlink_and_non_json_entries_rejected(tmp_path: Path) -> None:
    # Symlink entry
    sym_info = zipfile.ZipInfo("data/link.json")
    sym_info.external_attr = (stat.S_IFLNK | 0o777) << 16
    normalized, err = validate_zip_member(sym_info)
    assert normalized is None
    assert "Symlink" in err

    # Special file (FIFO) entry
    fifo_info = zipfile.ZipInfo("data/pipe.json")
    fifo_info.external_attr = (stat.S_IFIFO | 0o644) << 16
    normalized, err = validate_zip_member(fifo_info)
    assert normalized is None
    assert "special file" in err

    sym_bundle = _make_zip_bytes([(sym_info, b"../outside.json")])
    non_json_bundle = _make_zip_bytes([("data/payload.exe", b"MZ")])

    for label, bundle, expected_err in [
        ("symlink", sym_bundle, "Symlink"),
        ("non-json", non_json_bundle, "Non-JSON"),
    ]:
        client = _make_mock_release_client(bundle, {})
        hot_dir = tmp_path / f"hot_{label}"
        updater = HotDataUpdater(http_client=client, hot_data_dir=hot_dir)
        try:
            ok, err = updater.download_and_install(_make_info_for_zip(bundle))
            assert not ok
            assert expected_err in err
            assert not hot_dir.exists()
        finally:
            updater.close()
            client.close()


def test_corrupt_json_rejected_and_existing_hot_data_preserved(tmp_path: Path) -> None:
    good_bundle = _make_zip_bytes([("data/core_stats.json", b'{"ver": 1}')])
    bad_json_bundle = _make_zip_bytes([("data/core_stats.json", b'{"ver": broken')])
    bad_utf8_bundle = _make_zip_bytes([("data/core_stats.json", b"\xff\xfe\x00")])

    hot_dir = tmp_path / "hot_data"
    good_client = _make_mock_release_client(good_bundle, {})
    updater = HotDataUpdater(http_client=good_client, hot_data_dir=hot_dir)
    try:
        ok, msg = updater.download_and_install(_make_info_for_zip(good_bundle, data_version="2026.12.19"))
        assert ok, msg
    finally:
        updater.close()
        good_client.close()

    for bad_bundle in (bad_json_bundle, bad_utf8_bundle):
        bad_client = _make_mock_release_client(bad_bundle, {})
        bad_updater = HotDataUpdater(http_client=bad_client, hot_data_dir=hot_dir)
        try:
            ok, err = bad_updater.download_and_install(
                _make_info_for_zip(bad_bundle, data_version="2026.12.20")
            )
            assert not ok
            assert "Corrupt JSON" in err
            # Previous version must stay intact!
            assert bad_updater.local_data_version() == "2026.12.19"
            resolved = resolve_data_file("core_stats.json", hot_data_dir=hot_dir)
            assert resolved is not None
            assert json.loads(resolved.read_text(encoding="utf-8")) == {"ver": 1}
        finally:
            bad_updater.close()
            bad_client.close()


def test_oversized_bundle_and_cancel_event_rejected(tmp_path: Path) -> None:
    bundle = _make_zip_bytes([("data/core_stats.json", b'{"ok": true}')])
    client = _make_mock_release_client(
        bundle,
        {},
        content_length_override=str(du.MAX_BUNDLE_SIZE_BYTES + 1),
    )
    updater = HotDataUpdater(http_client=client, hot_data_dir=tmp_path / "hot_data")
    try:
        ok, err = updater.download_and_install(_make_info_for_zip(bundle))
        assert not ok
        assert "size" in err.lower()
    finally:
        updater.close()
        client.close()

    # Cancel event stops download cleanly
    cancel = threading.Event()
    cancel.set()
    normal_client = _make_mock_release_client(bundle, {})
    updater2 = HotDataUpdater(http_client=normal_client, hot_data_dir=tmp_path / "hot_data2")
    try:
        ok, err = updater2.download_and_install(_make_info_for_zip(bundle), cancel_event=cancel)
        assert not ok
        assert "cancelled" in err.lower()
    finally:
        updater2.close()
        normal_client.close()


def test_resolve_data_file_rejects_unverified_or_corrupt_manifest(tmp_path: Path) -> None:
    hot_dir = tmp_path / "hot_data"
    data_dir = hot_dir / "data"
    data_dir.mkdir(parents=True)
    good_file = data_dir / "core_stats.json"
    good_file.write_text('{"ok": true}', encoding="utf-8")

    # Missing .manifest.json
    assert resolve_data_file("core_stats.json", hot_data_dir=hot_dir) is None

    # Corrupt .manifest.json
    manifest_path = hot_dir / MANIFEST_FILENAME
    manifest_path.write_text("{broken", encoding="utf-8")
    assert resolve_data_file("core_stats.json", hot_data_dir=hot_dir) is None

    # Valid manifest listing only core_stats.json rejects stray unlisted file
    stray_file = data_dir / "stray.json"
    stray_file.write_text('{"stray": true}', encoding="utf-8")
    digest = hashlib.sha256(good_file.read_bytes()).hexdigest()
    manifest_path.write_text(
        json.dumps(
            {
                "data_version": "2026.12.20",
                "files": {"data/core_stats.json": {"sha256": digest, "size": good_file.stat().st_size}},
            }
        ),
        encoding="utf-8",
    )
    assert resolve_data_file("core_stats.json", hot_data_dir=hot_dir) == good_file
    assert resolve_data_file("stray.json", hot_data_dir=hot_dir) is None

    # Symlinked data file rejected even if listed in manifest
    outside = tmp_path / "outside.json"
    outside.write_text('{"evil": true}', encoding="utf-8")
    sym_file = data_dir / "linked.json"
    sym_file.symlink_to(outside)
    manifest_path.write_text(
        json.dumps(
            {
                "data_version": "2026.12.20",
                "files": {
                    "data/linked.json": {
                        "sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
                        "size": outside.stat().st_size,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    assert resolve_data_file("linked.json", hot_data_dir=hot_dir) is None


def test_loaders_pick_up_hot_data_override_and_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hot data overrides are picked up across loaders after cache clear/reload."""
    from poe2_exalt_overlay import craft_advisor, client_normalizer, item_parser, stat_matcher
    from poe2_exalt_overlay.data_updater import _invalidate_manifest_cache
    from poe2_exalt_overlay.icon_resolver import BaseIconResolver
    from poe2_exalt_overlay.ui import cheatsheet_overlay

    hot_dir = tmp_path / "hot_data"
    data_dir = hot_dir / "data"
    (data_dir / "client_maps").mkdir(parents=True)

    files: dict[str, dict[str, object]] = {}

    def _write(rel: str, payload: object) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        dest = data_dir / rel
        dest.write_bytes(raw)
        files[f"data/{rel}"] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size": len(raw),
        }

    _write(
        "item_names.json",
        {"bases": {"HotDataBlade": "Two Hand Sword"}, "uniques": {"HotDataUnique": "Two Hand Sword"}},
    )
    _write("core_stats.json", [])
    _write(
        "base_icons.json",
        {"bases": {"HotDataBlade": "https://cdn.poe2db.tw/image/Art/2DItems/Weapons/TwoHandWeapons/TwoHandSwords/Hot.webp"}, "uniques": {}},
    )
    _write("craft_pools.json", {"schema_version": 99, "item_pools": {"test": {"prefixes": []}}})
    _write("client_maps/tr.json", {"headers": {"ÖzelBaşlık": "Item Class"}})
    _write("cheatsheets.json", {"_hot_marker": True, "sections": {}})

    manifest_path = hot_dir / MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps({"data_version": "2026.12.20.9", "files": files}),
        encoding="utf-8",
    )

    monkeypatch.setattr("poe2_exalt_overlay.data_updater.get_hot_data_dir", lambda: hot_dir)
    _invalidate_manifest_cache(manifest_path)

    # Clear module caches before asserting hot overrides
    item_parser.reset_base_item_class_cache()
    craft_advisor.load_craft_pools.cache_clear()
    client_normalizer.load_client_lang_map.cache_clear()

    try:
        matcher = stat_matcher.StatMatcher(cache_dir=tmp_path / "matcher_cache")
        assert "HotDataBlade" in matcher.all_item_names()
        assert "HotDataUnique" in matcher.all_item_names()
        assert item_parser._get_base_item_class_map().get("hotdatablade") == "Two Hand Swords"

        from poe2_exalt_overlay.models import ParsedItem

        resolver = BaseIconResolver(cache_path=tmp_path / "icon_cache.json", load_bundled=True)
        resolver.reload_bundled()
        assert "Hot.webp" in resolver.resolve(
            ParsedItem(raw_text="", base_type="HotDataBlade", item_class="Two Hand Swords")
        )

        assert craft_advisor.load_craft_pools().get("schema_version") == 99
        assert "ÖzelBaşlık" in client_normalizer.load_client_lang_map("tr").get("headers", {})
        assert cheatsheet_overlay.load_cheatsheets().get("_hot_marker") is True

        # Removing hot override and reloading restores bundled catalog
        manifest_path.unlink()
        _invalidate_manifest_cache(manifest_path)
        matcher.reload_data_catalogs()
        item_parser.reset_base_item_class_cache()
        craft_advisor.load_craft_pools.cache_clear()
        client_normalizer.load_client_lang_map.cache_clear()
        assert "HotDataBlade" not in matcher.all_item_names()
        assert craft_advisor.load_craft_pools().get("schema_version") != 99
        assert cheatsheet_overlay.load_cheatsheets().get("_hot_marker") is not True
    finally:
        _invalidate_manifest_cache(manifest_path)
        item_parser.reset_base_item_class_cache()
        craft_advisor.load_craft_pools.cache_clear()
        client_normalizer.load_client_lang_map.cache_clear()


def test_dashboard_settings_data_update_controls_and_height() -> None:
    """DashboardWindow exposes hot-data controls and stays within compact min height."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from poe2_exalt_overlay.config import AppConfig
    from poe2_exalt_overlay.ui.dashboard_window import DashboardWindow

    app = QApplication.instance() or QApplication([])
    assert app is not None
    win = DashboardWindow(AppConfig())
    try:
        assert hasattr(win, "check_data_update_requested")
        assert hasattr(win, "reset_data_pack_requested")
        assert not win.reset_data_btn.isEnabled()
        win.set_data_pack_version("2026.12.20")
        assert win.reset_data_btn.isEnabled()
        assert "2026.12.20" in win.data_ver_badge_lbl.text()
        win.set_data_update_status("Test status", color="#6EE7A8", busy=True)
        assert not win.check_data_upd_btn.isEnabled()
        assert not win.reset_data_btn.isEnabled()
        win.set_data_update_status("Done", color="#6EE7A8", busy=False)
        assert win.check_data_upd_btn.isEnabled()
        assert win.reset_data_btn.isEnabled()
        win.set_data_pack_version("")
        assert not win.reset_data_btn.isEnabled()
        assert win.minimumSizeHint().height() <= 660
    finally:
        win.close()
        win.deleteLater()


def test_atomic_swap_retries_transient_winerror5_on_rename(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from poe2_exalt_overlay import data_updater

    hot_dir = tmp_path / "hot_data"
    hot_dir.mkdir()
    (hot_dir / "data").mkdir()
    (hot_dir / "data" / "core_stats.json").write_text('{"ver": 1}', encoding="utf-8")

    stage_dir = tmp_path / ".hot_data_stage_test"
    stage_dir.mkdir()
    (stage_dir / "data").mkdir()
    (stage_dir / "data" / "core_stats.json").write_text('{"ver": 2}', encoding="utf-8")
    (stage_dir / data_updater.MANIFEST_FILENAME).write_text('{"data_version": "2.0"}', encoding="utf-8")

    real_rename = os.rename
    calls = {"n": 0}

    def _flaky_rename(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(5, "Access is denied")
        return real_rename(src, dst)

    monkeypatch.setattr(data_updater.os, "rename", _flaky_rename)
    monkeypatch.setattr(data_updater.time, "sleep", lambda _s: None)

    data_updater._atomic_swap_directory(stage_dir, hot_dir, tmp_path)
    assert calls["n"] >= 3
    assert json.loads((hot_dir / "data" / "core_stats.json").read_text(encoding="utf-8")) == {"ver": 2}
    assert not stage_dir.exists()


def test_atomic_swap_falls_back_to_in_place_sync_when_dir_locked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from poe2_exalt_overlay import data_updater

    hot_dir = tmp_path / "hot_data"
    hot_dir.mkdir()
    (hot_dir / "data").mkdir()
    (hot_dir / "data" / "core_stats.json").write_text('{"ver": 1}', encoding="utf-8")
    (hot_dir / "data" / "obsolete.json").write_text('{"old": true}', encoding="utf-8")
    (hot_dir / data_updater.MANIFEST_FILENAME).write_text('{"data_version": "1.0"}', encoding="utf-8")

    # Orphaned scratch dir from a previous failed Windows update
    stale_old = tmp_path / ".hot_data_old_1234_deadbeef"
    stale_old.mkdir()
    (stale_old / "leftover.txt").write_text("x", encoding="utf-8")

    stage_dir = tmp_path / ".hot_data_stage_test2"
    stage_dir.mkdir()
    (stage_dir / "data").mkdir()
    (stage_dir / "data" / "core_stats.json").write_text('{"ver": 2}', encoding="utf-8")
    (stage_dir / "data" / "new_file.json").write_text('{"fresh": true}', encoding="utf-8")
    (stage_dir / data_updater.MANIFEST_FILENAME).write_text('{"data_version": "2.0"}', encoding="utf-8")

    replace_order: list[str] = []
    real_replace = os.replace

    def _always_denied_rename(_src, _dst):
        raise PermissionError(5, "Erişim engellendi")

    def _tracking_replace(src, dst):
        replace_order.append(Path(dst).name)
        return real_replace(src, dst)

    monkeypatch.setattr(data_updater.os, "rename", _always_denied_rename)
    monkeypatch.setattr(data_updater.os, "replace", _tracking_replace)
    monkeypatch.setattr(data_updater.time, "sleep", lambda _s: None)

    data_updater._atomic_swap_directory(stage_dir, hot_dir, tmp_path)

    # Updated files present, obsolete file removed, stage & stale scratch removed
    assert json.loads((hot_dir / "data" / "core_stats.json").read_text(encoding="utf-8")) == {"ver": 2}
    assert json.loads((hot_dir / "data" / "new_file.json").read_text(encoding="utf-8")) == {"fresh": True}
    assert not (hot_dir / "data" / "obsolete.json").exists()
    assert not stage_dir.exists()
    assert not stale_old.exists()
    # Manifest must be replaced LAST so partial sync never looks valid
    assert replace_order[-1] == data_updater.MANIFEST_FILENAME


def test_rollback_or_clear_handles_readonly_file(tmp_path: Path) -> None:
    hot_dir = tmp_path / "hot_data"
    hot_dir.mkdir()
    (hot_dir / "data").mkdir()
    ro_file = hot_dir / "data" / "core_stats.json"
    ro_file.write_text('{"ver": 1}', encoding="utf-8")
    os.chmod(ro_file, stat.S_IREAD)
    manifest = hot_dir / ".manifest.json"
    manifest.write_text('{"data_version": "1.0"}', encoding="utf-8")

    updater = HotDataUpdater(hot_data_dir=hot_dir)
    try:
        updater.rollback_or_clear()
        assert updater.local_data_version() == ""
        assert not manifest.exists()
        assert not hot_dir.exists()
    finally:
        updater.close()


def test_permission_error_on_manifest_and_startup_loaders_falls_back_safely(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulates Python 3.12 WinError 5 / PermissionError on Path.is_file/is_symlink/is_dir/exists."""
    from poe2_exalt_overlay import data_updater
    from poe2_exalt_overlay.build_profile import BuildProfile, load_build_profile
    from poe2_exalt_overlay.config import AppConfig
    from poe2_exalt_overlay.live_watcher import LiveSearchWatcher
    from poe2_exalt_overlay.live_watches_store import LiveWatchStore
    from poe2_exalt_overlay.session_tracker import load_snapshot
    from poe2_exalt_overlay.upgrade_finder import EquippedGearStore

    locked_dir = tmp_path / "locked"
    locked_dir.mkdir()
    hot_dir = locked_dir / "hot_data"
    hot_dir.mkdir()
    locked_manifest = hot_dir / ".manifest.json"
    locked_config = locked_dir / "config.json"
    locked_watches = locked_dir / "live_watches.json"
    locked_watcher = locked_dir / "live_watcher.json"
    locked_gear = locked_dir / "equipped_gear.json"
    locked_profile = locked_dir / "build_profile.json"
    locked_session = locked_dir / "session_state.json"

    denied_paths = {
        str(hot_dir),
        str(locked_manifest),
        str(locked_config),
        str(locked_watches),
        str(locked_watcher),
        str(locked_gear),
        str(locked_profile),
        str(locked_session),
        str(hot_dir / "data" / "core_stats.json"),
    }

    orig_is_file = Path.is_file
    orig_is_symlink = Path.is_symlink
    orig_is_dir = Path.is_dir
    orig_exists = Path.exists

    def _deny_err(p: Path) -> PermissionError:
        err = PermissionError(13, "Access is denied", str(p))
        err.winerror = 5  # type: ignore[attr-defined]
        return err

    def _fake_is_file(self: Path) -> bool:
        if str(self) in denied_paths:
            raise _deny_err(self)
        return orig_is_file(self)

    def _fake_is_symlink(self: Path) -> bool:
        if str(self) in denied_paths:
            raise _deny_err(self)
        return orig_is_symlink(self)

    def _fake_is_dir(self: Path) -> bool:
        if str(self) in denied_paths:
            raise _deny_err(self)
        return orig_is_dir(self)

    def _fake_exists(self: Path, *, follow_symlinks: bool = True) -> bool:
        if str(self) in denied_paths:
            raise _deny_err(self)
        return orig_exists(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "is_file", _fake_is_file)
    monkeypatch.setattr(Path, "is_symlink", _fake_is_symlink)
    monkeypatch.setattr(Path, "is_dir", _fake_is_dir)
    monkeypatch.setattr(Path, "exists", _fake_exists)

    updater = HotDataUpdater(hot_data_dir=hot_dir)
    try:
        assert updater.local_manifest() is None
        assert updater.local_data_version() == ""
        assert data_updater.resolve_data_file("core_stats.json", hot_data_dir=hot_dir) is None
        updater.rollback_or_clear()
    finally:
        updater.close()

    assert AppConfig.load(locked_config) == AppConfig()
    assert LiveWatchStore(locked_watches).load() == []
    watcher = LiveSearchWatcher(locked_watcher)
    watcher.load()
    assert watcher.rules == []
    assert EquippedGearStore(locked_gear)._read_raw() == {}
    assert load_build_profile(locked_profile) == BuildProfile()
    assert load_snapshot(locked_session) is None

