"""Yeniden kurulum gerektirmeyen (hot-data) veri paketi güncelleyicisi.

GitHub Releases üzerinden ``data-manifest.json`` ve ``poe2-data-bundle.zip``
dosyalarını indirir, SHA-256 ve zip-slip güvenlik doğrulamalarından geçirir ve
``get_cache_dir() / "hot_data"`` dizinine atomik olarak kurar. Kurulu ``.exe``
dizinine hiçbir zaman dokunmaz.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable

import httpx

from . import __version__
from .config import get_cache_dir
from .updater import (
    LATEST_RELEASE_API,
    compute_file_sha256,
    is_newer_version,
)

DATA_BUNDLE_ASSET = "poe2-data-bundle.zip"
DATA_MANIFEST_ASSET = "data-manifest.json"
MANIFEST_FILENAME = ".manifest.json"

MAX_BUNDLE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_EXTRACTED_SIZE_BYTES = 150 * 1024 * 1024  # 150 MB (zip-bomb koruması)
MAX_FILE_COUNT = 500
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
_DRIVE_RE = re.compile(r"^[a-zA-Z]:")

# (manifest_path_str, mtime_ns, size) -> frozenset[rel_posix_path]
_MANIFEST_CACHE_LOCK = threading.Lock()
_MANIFEST_CACHE: dict[str, tuple[int, int, frozenset[str]]] = {}


def get_hot_data_dir() -> Path:
    """Sıcak veri (hot-data) geçersiz kılma dizinini döndürür."""
    return get_cache_dir() / "hot_data"


def _is_valid_sha256(value: str) -> bool:
    return bool(_SHA256_RE.fullmatch(value))


def _is_safe_http_url(url: str) -> bool:
    return url.startswith(("https://", "http://"))


def _normalize_zip_entry_name(name: str) -> tuple[str | None, str]:
    """ZIP üye adını doğrular ve güvenli POSIX göreceli yola çevirir."""
    if not name:
        return None, "Empty archive entry name."
    if "\x00" in name:
        return None, f"Null byte in archive entry: {name!r}"
    if "\\" in name:
        return None, f"Backslash not allowed in archive entry: {name!r}"
    if name.startswith("/") or _DRIVE_RE.match(name):
        return None, f"Absolute path not allowed in archive entry: {name!r}"

    # Dizin girişleri için sondaki '/' temizlenir
    trimmed = name.rstrip("/")
    if not trimmed:
        return None, f"Invalid root entry in archive: {name!r}"

    parts = trimmed.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            return None, f"Unsafe path segment in archive entry: {name!r}"

    normalized = "/".join(parts)
    if parts[0] != "data":
        return None, f"Archive entry must reside under 'data/': {name!r}"
    return normalized, ""


def validate_zip_member(info: zipfile.ZipInfo) -> tuple[str | None, str]:
    """Tek bir ZIP girişini zip-slip, symlink, özel dosya ve uzantı açısından denetler."""
    file_type = stat.S_IFMT(info.external_attr >> 16)
    if file_type != 0:
        if file_type == stat.S_IFLNK:
            return None, f"Symlink not allowed in archive: {info.filename!r}"
        if file_type not in (stat.S_IFREG, stat.S_IFDIR):
            return None, f"Unsupported special file type in archive: {info.filename!r}"

    normalized, err = _normalize_zip_entry_name(info.filename)
    if err or normalized is None:
        return None, err

    if info.is_dir():
        return normalized, ""

    parts = normalized.split("/")
    if len(parts) < 2:
        return None, f"Archive file entry must be inside 'data/': {info.filename!r}"
    if not normalized.lower().endswith(".json"):
        return None, f"Non-JSON file not allowed in archive: {info.filename!r}"
    if info.file_size < 0 or info.file_size > MAX_EXTRACTED_SIZE_BYTES:
        return None, f"Archive entry exceeds size limit: {info.filename!r}"
    return normalized, ""


def _normalize_lookup_path(rel_path: str) -> str | None:
    """``resolve_data_file`` için çağrıcı yolunu ``data/...`` biçimine normalize eder."""
    if not rel_path or not isinstance(rel_path, str):
        return None
    if "\x00" in rel_path or _DRIVE_RE.match(rel_path):
        return None
    cleaned = rel_path.replace("\\", "/")
    if cleaned.startswith("/"):
        return None
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned:
        return None
    parts = cleaned.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    if parts[0] != "data":
        parts = ["data", *parts]
    normalized = "/".join(parts)
    if not normalized.lower().endswith(".json"):
        return None
    return normalized


def _invalidate_manifest_cache(manifest_path: Path | None = None) -> None:
    with _MANIFEST_CACHE_LOCK:
        if manifest_path is None:
            _MANIFEST_CACHE.clear()
        else:
            _MANIFEST_CACHE.pop(str(manifest_path), None)


def _extract_manifest_files(raw_files: Any) -> tuple[dict[str, str] | None, str]:
    """Manifest ``files`` alanını doğrular ve ``{rel_posix: sha256}`` sözlüğüne çevirir."""
    if raw_files is None:
        return {}, ""
    if not isinstance(raw_files, dict):
        return None, "Manifest 'files' field must be an object."
    if len(raw_files) > MAX_FILE_COUNT:
        return None, "Manifest contains too many files."

    result: dict[str, str] = {}
    for raw_key, raw_val in raw_files.items():
        if not isinstance(raw_key, str):
            return None, "Manifest file key must be a string."
        normalized, err = _normalize_zip_entry_name(raw_key)
        if err or normalized is None or len(normalized.split("/")) < 2:
            return None, f"Invalid manifest file path: {raw_key!r}"
        if not normalized.lower().endswith(".json"):
            return None, f"Non-JSON file listed in manifest: {raw_key!r}"
        if isinstance(raw_val, dict):
            digest = str(raw_val.get("sha256") or "").strip().lower()
        elif isinstance(raw_val, str):
            digest = raw_val.strip().lower()
        else:
            return None, f"Invalid manifest entry for {raw_key!r}."
        if not _is_valid_sha256(digest):
            return None, f"Invalid SHA-256 in manifest for {raw_key!r}."
        result[normalized] = digest
    return result, ""


def _read_manifest_file_set(manifest_path: Path) -> frozenset[str] | None:
    """Tamamlanmış ``.manifest.json`` içindeki izinli dosya yollarını önbellekli okur."""
    key = str(manifest_path)
    try:
        st = manifest_path.stat()
    except OSError:
        _invalidate_manifest_cache(manifest_path)
        return None

    with _MANIFEST_CACHE_LOCK:
        cached = _MANIFEST_CACHE.get(key)
        if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]

    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        _invalidate_manifest_cache(manifest_path)
        return None

    if not isinstance(payload, dict) or not str(payload.get("data_version") or "").strip():
        _invalidate_manifest_cache(manifest_path)
        return None

    files_map, err = _extract_manifest_files(payload.get("files"))
    if err or files_map is None:
        _invalidate_manifest_cache(manifest_path)
        return None

    file_set = frozenset(files_map.keys())
    with _MANIFEST_CACHE_LOCK:
        _MANIFEST_CACHE[key] = (st.st_mtime_ns, st.st_size, file_set)
    return file_set


def resolve_data_file(rel_path: str, hot_data_dir: Path | None = None) -> Path | None:
    """Doğrulanmış sıcak veri dosyası varsa yolunu döndürür, yoksa ``None``.

    Hem ``"core_stats.json"`` / ``"client_maps/tr.json"`` hem de
    ``"data/core_stats.json"`` biçimindeki yolları destekler. Kurulum yarım
    kalmışsa veya ``.manifest.json`` geçersizse güvenle ``None`` döner.
    """
    normalized = _normalize_lookup_path(rel_path)
    if normalized is None:
        return None

    base_dir = hot_data_dir if hot_data_dir is not None else get_hot_data_dir()
    try:
        if not base_dir.is_dir():
            return None

        manifest_path = base_dir / MANIFEST_FILENAME
        allowed_files = _read_manifest_file_set(manifest_path)
        if allowed_files is None or (allowed_files and normalized not in allowed_files):
            return None

        candidate = base_dir / Path(*PurePosixPath(normalized).parts)
        if candidate.is_symlink() or not candidate.is_file():
            return None

        base_resolved = base_dir.resolve()
        candidate_resolved = candidate.resolve()
        if not candidate_resolved.is_relative_to(base_resolved):
            return None
    except OSError:
        return None

    return candidate


@dataclass(frozen=True)
class DataUpdateInfo:
    """Uygulanabilir sıcak veri paketi bilgisi."""

    data_version: str
    bundle_url: str
    bundle_size: int
    bundle_sha256: str
    manifest_url: str
    file_count: int
    release_tag: str
    min_app_version: str = ""
    files: dict[str, str] = field(default_factory=dict)


def _find_release_data_assets(
    assets: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    manifest_asset: dict[str, Any] | None = None
    bundle_asset: dict[str, Any] | None = None
    for asset in assets:
        name = str(asset.get("name") or "").strip().lower()
        if name == DATA_MANIFEST_ASSET.lower():
            manifest_asset = asset
        elif name == DATA_BUNDLE_ASSET.lower():
            bundle_asset = asset
    return manifest_asset, bundle_asset


def _safe_non_negative_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


_TRANSIENT_WINERRORS = (5, 32)  # ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION


def _is_transient_lock_error(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    winerr = getattr(exc, "winerror", None)
    return winerr in _TRANSIENT_WINERRORS


def _retry_fs(
    fn: Callable[[], Any],
    *,
    retries: int = 5,
    base_delay: float = 0.08,
) -> Any:
    """Windows antivirüs/dizinleyici kilitlerine karşı kısa üstel geri çekilmeli yeniden deneme."""
    delay = base_delay
    for attempt in range(retries + 1):
        try:
            return fn()
        except OSError as exc:
            if not _is_transient_lock_error(exc) or attempt >= retries:
                raise
            time.sleep(delay)
            delay = min(delay * 2.0, 0.5)


def _clear_file_attributes(path: Path | str) -> None:
    """Best-effort clear Windows READONLY/HIDDEN attributes and grant write permission."""
    p_str = str(path)
    if sys.platform == "win32":
        try:
            import ctypes

            # FILE_ATTRIBUTE_NORMAL (0x80) clears READONLY/HIDDEN/SYSTEM flags
            ctypes.windll.kernel32.SetFileAttributesW(p_str, 0x80)
        except Exception:
            pass
    try:
        os.chmod(p_str, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def _clear_readonly_and_retry(func: Callable[[str], Any], path: str, _exc: Any) -> None:
    try:
        _clear_file_attributes(path)
        func(path)
    except OSError:
        pass


def _rmtree_force(path: Path, *, ignore_errors: bool = True) -> None:
    try:
        if not path.exists() and not path.is_symlink():
            return
    except OSError:
        if ignore_errors:
            return
        raise
    if sys.version_info >= (3, 12):
        def _onexc(func: Callable[[str], Any], p: str, exc: BaseException) -> None:
            if ignore_errors:
                _clear_readonly_and_retry(func, p, exc)
            else:
                _clear_file_attributes(p)
                func(p)

        try:
            shutil.rmtree(path, onexc=_onexc)
        except OSError:
            if not ignore_errors:
                raise
    else:
        def _onerror(func: Callable[[str], Any], p: str, exc_info: Any) -> None:
            if ignore_errors:
                _clear_readonly_and_retry(func, p, exc_info)
            else:
                _clear_file_attributes(p)
                func(p)

        try:
            shutil.rmtree(path, onerror=_onerror)
        except OSError:
            if not ignore_errors:
                raise


def _cleanup_stale_hot_data_scratch(scratch_parent: Path, *, skip: Path | None = None) -> None:
    """Önceki kesintili Windows güncellemelerinden kalan geçici klasörleri sessizce temizler."""
    try:
        if not scratch_parent.is_dir():
            return
        skip_resolved = skip.resolve() if skip is not None and skip.exists() else None
        entries = list(scratch_parent.iterdir())
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith((".hot_data_old_", ".hot_data_stage_")):
            continue
        if skip_resolved is not None:
            try:
                if entry.resolve() == skip_resolved:
                    continue
            except OSError:
                continue
        try:
            if entry.is_dir() and not entry.is_symlink():
                _rmtree_force(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_write_copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as dst_f, open(src, "rb") as src_f:
            shutil.copyfileobj(src_f, dst_f)
        try:
            if dest.exists():
                _clear_file_attributes(dest)
        except OSError:
            pass
        _retry_fs(lambda: os.replace(tmp_path, dest))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _sync_directory_in_place(stage_dir: Path, target_dir: Path) -> None:
    """Windows klasör yeniden adlandırmayı engellediğinde dosyaları yerinde atomik günceller.

    ``MANIFEST_FILENAME`` en son yazılır; böylece kısmi durum asla geçerli sayılmaz.
    """
    target_dir.mkdir(parents=True, exist_ok=True)
    staged_rel_files: list[Path] = []
    manifest_rel: Path | None = None

    for src in stage_dir.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(stage_dir)
        if rel == Path(MANIFEST_FILENAME):
            manifest_rel = rel
        else:
            staged_rel_files.append(rel)

    staged_rel_files.sort()
    for rel in staged_rel_files:
        _atomic_write_copy(stage_dir / rel, target_dir / rel)

    if manifest_rel is not None:
        _atomic_write_copy(stage_dir / manifest_rel, target_dir / manifest_rel)

    expected_set = set(staged_rel_files)
    if manifest_rel is not None:
        expected_set.add(manifest_rel)

    # Yeni pakette olmayan eski dosyaları en iyi çabayla temizle
    for existing in list(target_dir.rglob("*")):
        if existing.is_file() or existing.is_symlink():
            try:
                rel = existing.relative_to(target_dir)
            except ValueError:
                continue
            if rel not in expected_set:
                try:
                    os.chmod(existing, stat.S_IWRITE | stat.S_IREAD)
                    existing.unlink(missing_ok=True)
                except OSError:
                    pass

    # Boş kalan alt klasörleri temizle (en derinlerden başlayarak)
    dirs = [p for p in target_dir.rglob("*") if p.is_dir() and not p.is_symlink()]
    dirs.sort(key=lambda p: len(p.parts), reverse=True)
    for d in dirs:
        try:
            d.rmdir()
        except OSError:
            pass

    _rmtree_force(stage_dir, ignore_errors=True)


def _atomic_swap_directory(stage_dir: Path, target_dir: Path, scratch_parent: Path) -> None:
    """``stage_dir`` dizinini ``target_dir`` ile atomik ve Windows-dayanıklı biçimde değiştirir."""
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    _cleanup_stale_hot_data_scratch(scratch_parent, skip=stage_dir)

    backup_dir = scratch_parent / f".hot_data_old_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    had_existing = target_dir.exists() or target_dir.is_symlink()
    target_is_real_dir = target_dir.is_dir() and not target_dir.is_symlink()

    if had_existing:
        try:
            _retry_fs(lambda: os.rename(target_dir, backup_dir))
        except OSError as exc:
            if target_is_real_dir and _is_transient_lock_error(exc):
                _sync_directory_in_place(stage_dir, target_dir)
                return
            raise

    try:
        _retry_fs(lambda: os.rename(stage_dir, target_dir))
    except OSError as exc:
        if had_existing and backup_dir.exists() and not target_dir.exists():
            try:
                _retry_fs(lambda: os.rename(backup_dir, target_dir))
            except OSError:
                pass
        if _is_transient_lock_error(exc) and (not target_dir.exists() or (target_dir.is_dir() and not target_dir.is_symlink())):
            _sync_directory_in_place(stage_dir, target_dir)
            return
        raise
    except Exception:
        if had_existing and backup_dir.exists() and not target_dir.exists():
            try:
                _retry_fs(lambda: os.rename(backup_dir, target_dir))
            except OSError:
                pass
        raise

    if backup_dir.exists() or backup_dir.is_symlink():
        if backup_dir.is_dir() and not backup_dir.is_symlink():
            _rmtree_force(backup_dir, ignore_errors=True)
        else:
            try:
                backup_dir.unlink(missing_ok=True)
            except OSError:
                pass


class HotDataUpdater:
    """GitHub Releases üzerinden sıcak veri (JSON) paketlerini denetler ve kurar."""

    def __init__(
        self,
        http_client: httpx.Client | None = None,
        hot_data_dir: Path | None = None,
        cache_dir: Path | None = None,
        api_url: str = LATEST_RELEASE_API,
    ) -> None:
        self._owns_client = http_client is None
        self.api_url = api_url
        self.hot_data_dir = hot_data_dir if hot_data_dir is not None else get_hot_data_dir()
        if cache_dir is not None:
            self.cache_dir = cache_dir
        elif hot_data_dir is not None:
            self.cache_dir = hot_data_dir.parent
        else:
            self.cache_dir = get_cache_dir()
        self._swap_lock = threading.Lock()
        self.http = http_client or httpx.Client(
            timeout=httpx.Timeout(connect=8.0, read=60.0, write=15.0, pool=8.0),
            follow_redirects=True,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"PoE2-Exalt-Overlay/{__version__}",
            },
        )

    def close(self) -> None:
        if self._owns_client:
            self.http.close()

    def local_manifest(self) -> dict[str, Any] | None:
        """Kurulu ``.manifest.json`` dosyasını güvenle okur."""
        manifest_path = self.hot_data_dir / MANIFEST_FILENAME
        try:
            if not manifest_path.is_file() or manifest_path.is_symlink():
                return None
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        return data if isinstance(data, dict) else None

    def local_data_version(self) -> str:
        """Kurulu sıcak veri sürümünü döndürür; kurulu değilse boş dizge."""
        manifest = self.local_manifest()
        if not manifest:
            return ""
        return str(manifest.get("data_version") or "").strip()

    def _select_release_payload(self, payload: Any) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
        candidates: list[dict[str, Any]]
        if isinstance(payload, dict):
            candidates = [payload]
        elif isinstance(payload, list):
            candidates = [
                item for item in payload
                if isinstance(item, dict) and not item.get("draft", False)
            ]
        else:
            return None

        for release in candidates:
            raw_assets = release.get("assets")
            if not isinstance(raw_assets, list):
                continue
            assets = [a for a in raw_assets if isinstance(a, dict)]
            manifest_asset, bundle_asset = _find_release_data_assets(assets)
            if manifest_asset is not None and bundle_asset is not None:
                tag = str(release.get("tag_name") or "").strip()
                return tag, manifest_asset, bundle_asset
        return None

    def check_for_data_update(
        self,
        current_app_version: str = __version__,
        force: bool = False,
    ) -> DataUpdateInfo | None:
        """GitHub Releases'te uyumlu ve daha yeni bir sıcak veri paketi arar.

        Sürüm karşılaştırması ``updater.is_newer_version`` ile yapılır.
        Tarih tabanlı sürümler (ör. ``2026.12.20`` veya ``2026.12.20.1``) ve
        semver sürümler (ör. ``1.24.0``) desteklenir.
        """
        try:
            resp = self.http.get(self.api_url, timeout=10.0)
        except Exception:
            return None

        if resp.status_code != 200:
            return None

        try:
            payload = resp.json()
        except Exception:
            return None

        selected = self._select_release_payload(payload)
        if selected is None:
            return None
        release_tag, manifest_asset, bundle_asset = selected

        manifest_url = str(manifest_asset.get("browser_download_url") or "").strip()
        bundle_url = str(bundle_asset.get("browser_download_url") or "").strip()
        if not (_is_safe_http_url(manifest_url) and _is_safe_http_url(bundle_url)):
            return None

        try:
            manifest_resp = self.http.get(manifest_url, timeout=10.0)
        except Exception:
            return None

        if manifest_resp.status_code != 200:
            return None

        try:
            manifest = manifest_resp.json()
        except Exception:
            return None

        if not isinstance(manifest, dict):
            return None

        data_version = str(manifest.get("data_version") or "").strip()
        if not data_version:
            return None

        min_app_version = str(manifest.get("min_app_version") or "").strip()
        if min_app_version and is_newer_version(min_app_version, current_app_version):
            return None

        bundle_sha256 = str(manifest.get("bundle_sha256") or "").strip().lower()
        if not _is_valid_sha256(bundle_sha256):
            return None

        raw_bundle_name = str(manifest.get("bundle_name") or DATA_BUNDLE_ASSET).strip()
        if raw_bundle_name.lower() != DATA_BUNDLE_ASSET.lower():
            return None

        bundle_size = _safe_non_negative_int(manifest.get("bundle_size"))
        if bundle_size is None:
            bundle_size = _safe_non_negative_int(bundle_asset.get("size")) or 0
        if bundle_size > MAX_BUNDLE_SIZE_BYTES:
            return None

        file_count = _safe_non_negative_int(manifest.get("file_count"))
        if file_count is None or file_count > MAX_FILE_COUNT:
            return None

        files_map, files_err = _extract_manifest_files(manifest.get("files"))
        if files_err or files_map is None:
            return None

        if not force:
            local_ver = self.local_data_version()
            if local_ver and not is_newer_version(data_version, local_ver):
                return None

        return DataUpdateInfo(
            data_version=data_version,
            bundle_url=bundle_url,
            bundle_size=bundle_size,
            bundle_sha256=bundle_sha256,
            manifest_url=manifest_url,
            file_count=file_count,
            release_tag=release_tag,
            min_app_version=min_app_version,
            files=files_map,
        )

    def _stream_download_to_temp(
        self,
        info: DataUpdateInfo,
        progress_cb: Callable[[int, int], None] | None,
        cancel_event: threading.Event | None,
    ) -> Path:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        fd, raw_path = tempfile.mkstemp(
            prefix=".hot_data_",
            suffix=".zip.part",
            dir=str(self.cache_dir),
        )
        os.close(fd)
        tmp_path = Path(raw_path)

        total = int(info.bundle_size or 0)
        downloaded = 0
        try:
            with self.http.stream("GET", info.bundle_url, timeout=120.0) as resp:
                resp.raise_for_status()
                cl = resp.headers.get("content-length")
                if cl and cl.isdigit():
                    header_total = int(cl)
                    if header_total > MAX_BUNDLE_SIZE_BYTES:
                        raise ValueError(
                            f"Bundle exceeds max allowed size ({MAX_BUNDLE_SIZE_BYTES} bytes)."
                        )
                    total = header_total
                with tmp_path.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=128 * 1024):
                        if cancel_event is not None and cancel_event.is_set():
                            raise InterruptedError("Download cancelled.")
                        if not chunk:
                            continue
                        downloaded += len(chunk)
                        if downloaded > MAX_BUNDLE_SIZE_BYTES:
                            raise ValueError(
                                f"Bundle exceeds max allowed size ({MAX_BUNDLE_SIZE_BYTES} bytes)."
                            )
                        fh.write(chunk)
                        if progress_cb is not None:
                            progress_cb(downloaded, total)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return tmp_path

    def _extract_and_verify_bundle(
        self,
        zip_path: Path,
        stage_dir: Path,
        info: DataUpdateInfo,
    ) -> dict[str, dict[str, Any]]:
        stage_resolved = stage_dir.resolve()
        extracted: dict[str, dict[str, Any]] = {}
        total_extracted = 0

        with zipfile.ZipFile(zip_path, "r") as zf:
            members = zf.infolist()
            if len(members) > MAX_FILE_COUNT * 2:
                raise ValueError("Archive contains too many entries.")

            seen_files: set[str] = set()
            for member in members:
                normalized, err = validate_zip_member(member)
                if err or normalized is None:
                    raise ValueError(err or "Invalid archive entry.")

                target_path = stage_dir / Path(*PurePosixPath(normalized).parts)
                if member.is_dir():
                    target_path.mkdir(parents=True, exist_ok=True)
                    if not target_path.resolve().is_relative_to(stage_resolved):
                        raise ValueError(f"Path traversal detected: {member.filename!r}")
                    continue

                if normalized in seen_files:
                    raise ValueError(f"Duplicate archive entry: {normalized!r}")
                seen_files.add(normalized)

                if len(seen_files) > MAX_FILE_COUNT:
                    raise ValueError("Archive contains too many JSON files.")

                target_path.parent.mkdir(parents=True, exist_ok=True)
                if not target_path.parent.resolve().is_relative_to(stage_resolved):
                    raise ValueError(f"Path traversal detected: {member.filename!r}")

                h = hashlib.sha256()
                file_bytes = 0
                raw_chunks: list[bytes] = []
                with zf.open(member, "r") as src:
                    while True:
                        chunk = src.read(64 * 1024)
                        if not chunk:
                            break
                        file_bytes += len(chunk)
                        total_extracted += len(chunk)
                        if total_extracted > MAX_EXTRACTED_SIZE_BYTES:
                            raise ValueError("Extracted bundle exceeds maximum size limit.")
                        h.update(chunk)
                        raw_chunks.append(chunk)

                content = b"".join(raw_chunks)
                try:
                    json.loads(content.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as exc:
                    raise ValueError(f"Corrupt JSON file in bundle ({normalized}): {exc}") from exc

                digest = h.hexdigest().lower()
                if info.files:
                    expected_file_sha = info.files.get(normalized)
                    if expected_file_sha is None:
                        raise ValueError(f"Unexpected file not listed in manifest: {normalized}")
                    if not hmac.compare_digest(digest, expected_file_sha):
                        raise ValueError(f"Per-file SHA-256 mismatch for {normalized}.")

                target_path.write_bytes(content)
                if not target_path.resolve().is_relative_to(stage_resolved):
                    raise ValueError(f"Path traversal detected after write: {member.filename!r}")

                extracted[normalized] = {"sha256": digest, "size": file_bytes}

        if not extracted:
            raise ValueError("Data bundle contains no JSON files.")

        if info.file_count > 0 and len(extracted) != info.file_count:
            raise ValueError(
                f"File count mismatch: expected {info.file_count}, got {len(extracted)}."
            )

        if info.files:
            missing = set(info.files.keys()) - set(extracted.keys())
            if missing:
                raise ValueError(f"Bundle missing manifest files: {sorted(missing)[0]}")

        return extracted

    def download_and_install(
        self,
        info: DataUpdateInfo,
        progress_cb: Callable[[int, int], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, str]:
        """Veri paketini indirir, doğrular ve atomik olarak ``hot_data_dir`` içine kurar."""
        if not info.data_version or not info.data_version.strip():
            return False, "Missing data version."
        if not _is_safe_http_url(info.bundle_url):
            return False, "Invalid bundle URL."
        expected_sha = (info.bundle_sha256 or "").strip().lower()
        if not _is_valid_sha256(expected_sha):
            return False, "Missing or invalid expected SHA-256 checksum."
        if info.bundle_size < 0 or info.bundle_size > MAX_BUNDLE_SIZE_BYTES:
            return False, f"Bundle size exceeds limit ({MAX_BUNDLE_SIZE_BYTES} bytes)."

        tmp_zip: Path | None = None
        stage_dir: Path | None = None
        try:
            tmp_zip = self._stream_download_to_temp(info, progress_cb, cancel_event)

            actual_sha = compute_file_sha256(tmp_zip)
            if not hmac.compare_digest(actual_sha, expected_sha):
                return (
                    False,
                    f"SHA-256 mismatch: expected {expected_sha[:12]}..., got {actual_sha[:12]}...",
                )

            actual_size = tmp_zip.stat().st_size
            stage_dir = Path(
                tempfile.mkdtemp(prefix=".hot_data_stage_", dir=str(self.cache_dir))
            )

            extracted_files = self._extract_and_verify_bundle(tmp_zip, stage_dir, info)

            manifest_payload = {
                "schema_version": 1,
                "data_version": info.data_version,
                "min_app_version": info.min_app_version,
                "bundle_name": DATA_BUNDLE_ASSET,
                "bundle_size": actual_size,
                "bundle_sha256": actual_sha,
                "file_count": len(extracted_files),
                "release_tag": info.release_tag,
                "files": extracted_files,
            }
            manifest_path = stage_dir / MANIFEST_FILENAME
            manifest_path.write_text(
                json.dumps(manifest_payload, ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )

            with self._swap_lock:
                _atomic_swap_directory(stage_dir, self.hot_data_dir, self.cache_dir)
                stage_dir = None  # artık target_dir oldu
                _invalidate_manifest_cache(self.hot_data_dir / MANIFEST_FILENAME)

            return True, f"Installed data bundle v{info.data_version} ({len(extracted_files)} files)."
        except Exception as exc:
            return False, str(exc)
        finally:
            if tmp_zip is not None:
                try:
                    tmp_zip.unlink(missing_ok=True)
                except OSError:
                    pass
            if stage_dir is not None and stage_dir.exists():
                _rmtree_force(stage_dir, ignore_errors=True)

    def rollback_or_clear(self) -> None:
        """Kurulu sıcak veriyi silerek gömülü paket verisine geri döner."""
        with self._swap_lock:
            target = self.hot_data_dir
            manifest_path = target / MANIFEST_FILENAME
            try:
                if target.is_symlink() or target.is_file():
                    _clear_file_attributes(target)
                    target.unlink(missing_ok=True)
                elif target.exists():
                    try:
                        if manifest_path.exists():
                            _clear_file_attributes(manifest_path)
                            _retry_fs(lambda: manifest_path.unlink(missing_ok=True))
                    except OSError:
                        pass
                    _rmtree_force(target, ignore_errors=True)
            except OSError:
                pass
            _invalidate_manifest_cache(manifest_path)
