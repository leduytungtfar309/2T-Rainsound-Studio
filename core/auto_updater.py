"""
Hệ thống tự động kiểm tra, tải và cập nhật cho 2T Rainsound Studio từ GitHub:
- Chế độ mặc định (git_branch — Hot-Sync Folder/File):
    + Theo dõi trực tiếp nhánh main của kho GitHub.
    + Mỗi khi dev push thư mục / sửa file .py / thêm icon hoặc logic mới lên GitHub,
      máy khách tự phát hiện commit mới (lúc mở app + định kỳ mỗi 15 phút), so SHA-1 từng file
      và CHỈ tải đúng những file thay đổi (thường chỉ vài chục KB – vài MB, xong trong 1–3 giây!).
    + Hoạt động ngay bên trong 2T_Rainsound.exe đóng gói nhờ _LiveCodeMetaPathFinder (live_code/)
      mà máy khách không cần cài Python hay Git.
- Chế độ dự phòng (release_zip):
    + Hỗ trợ nâng cấp trọn bộ binary EXE / PySide6 / FFmpeg từ GitHub Releases (gói nhẹ / Full + SHA-256).
- Bảo toàn 100% dữ liệu người dùng: output/, bin/ffmpeg.exe, config/settings.json, gpu_cache.json,
  storage_cache.json, ui_layout.json và âm thanh/icon người dùng tự thêm.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

from core.runtime_paths import is_frozen_app
from core.version import APP_VERSION, is_newer_version, normalize_version


DEFAULT_UPDATE_CONFIG: Dict[str, object] = {
    "enabled": True,
    "update_mode": "git_branch",  # "git_branch" (Hot-Sync folder/file) hoặc "release_zip"
    "github_repo": "",
    "github_branch": "main",
    "github_token": "",
    "api_base_url": "https://api.github.com",
    "check_on_startup": True,
    "check_interval_minutes": 15,
    "prefer_light_patch": True,
    "skipped_version": "",
    "last_checked_at": "",
}

_USER_AGENT = f"2T-Rainsound-Studio/{APP_VERSION}"

# Quy tắc phân loại file đồng bộ từ kho GitHub (code nạp vào live_code/, tài nguyên nạp thẳng vào assets/config)
_CODE_PREFIXES = ("app/", "core/", "engines/")
_CODE_ROOT_FILES = {"setup_assets.py"}
_RESOURCE_PREFIXES = ("assets/",)
_RESOURCE_EXACT_FILES = {"config/default_settings.json", "config/audio_presets.json"}


class _CrossHostSafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Tự gỡ header Authorization khi GitHub API redirect sang CDN host khác (tránh lỗi 400 cho Private Repo)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is None:
            return None
        old_host = urllib.parse.urlparse(req.full_url).netloc.lower()
        new_host = urllib.parse.urlparse(newurl).netloc.lower()
        if old_host != new_host:
            for hdr in list(new_req.headers.keys()):
                if hdr.lower() == "authorization":
                    del new_req.headers[hdr]
            for hdr in list(new_req.unredirected_hdrs.keys()):
                if hdr.lower() == "authorization":
                    del new_req.unredirected_hdrs[hdr]
        return new_req


_URL_OPENER = urllib.request.build_opener(_CrossHostSafeRedirectHandler)


def git_blob_sha1(data: bytes) -> str:
    """Tính đúng mã SHA-1 Git blob chuẩn (`blob <size>\\0<data>`) để so sánh trực tiếp với GitHub Tree API."""
    header = f"blob {len(data)}\0".encode("utf-8")
    return hashlib.sha1(header + data).hexdigest().lower()


def classify_repo_sync_path(rel_path: str) -> Optional[str]:
    """
    Trả về:
      - 'code'     nếu là file mã Python cần nạp vào live_code/ (hoặc ghi thẳng khi chạy nguồn .venv)
      - 'resource' nếu là tài nguyên assets/ hoặc config mẫu
      - None       nếu là file bỏ qua (README, .venv, dist, secret, output...)
    """
    norm = rel_path.replace("\\", "/").lstrip("/")
    if not norm or "/__pycache__/" in f"/{norm}" or norm.endswith(".pyc") or norm.endswith(".pyo"):
        return None
    if norm in _CODE_ROOT_FILES:
        return "code"
    if any(norm.startswith(p) for p in _CODE_PREFIXES) and norm.endswith(".py"):
        return "code"
    if norm in _RESOURCE_EXACT_FILES:
        return "resource"
    if any(norm.startswith(p) for p in _RESOURCE_PREFIXES):
        return "resource"
    return None


@dataclass
class UpdateConfig:
    enabled: bool = True
    update_mode: str = "git_branch"
    github_repo: str = ""
    github_branch: str = "main"
    github_token: str = ""
    api_base_url: str = "https://api.github.com"
    check_on_startup: bool = True
    check_interval_minutes: int = 15
    prefer_light_patch: bool = True
    skipped_version: str = ""
    last_checked_at: str = ""

    @property
    def is_configured(self) -> bool:
        repo = (self.github_repo or "").strip().strip("/")
        return "/" in repo and len(repo.split("/")) == 2

    def to_dict(self) -> Dict[str, object]:
        mode = (self.update_mode or "git_branch").strip().lower()
        if mode not in ("git_branch", "release_zip"):
            mode = "git_branch"
        return {
            "enabled": bool(self.enabled),
            "update_mode": mode,
            "github_repo": (self.github_repo or "").strip().strip("/"),
            "github_branch": (self.github_branch or "main").strip() or "main",
            "github_token": (self.github_token or "").strip(),
            "api_base_url": (self.api_base_url or "https://api.github.com").strip().rstrip("/"),
            "check_on_startup": bool(self.check_on_startup),
            "check_interval_minutes": max(1, min(1440, int(self.check_interval_minutes or 15))),
            "prefer_light_patch": bool(self.prefer_light_patch),
            "skipped_version": (self.skipped_version or "").strip(),
            "last_checked_at": (self.last_checked_at or "").strip(),
        }


@dataclass
class GitChangedFile:
    path: str
    blob_sha: str
    size_bytes: int
    status: str  # "added" | "modified" | "removed"
    category: str  # "code" | "resource"


@dataclass
class UpdateReleaseInfo:
    tag_name: str
    version: str
    title: str
    release_notes: str
    published_at: str
    html_url: str
    asset_name: str
    asset_api_url: str
    asset_browser_url: str
    asset_size_bytes: int
    is_light_patch: bool = False
    expected_sha256: str = ""
    all_assets: List[Dict[str, object]] = field(default_factory=list)
    # Thông tin riêng cho chế độ Hot-Sync trực tiếp từ GitHub Folder/Branch
    sync_kind: str = "release_zip"  # "git_branch" | "release_zip"
    commit_sha: str = ""
    branch: str = "main"
    changed_files: List[GitChangedFile] = field(default_factory=list)
    remote_file_shas: Dict[str, str] = field(default_factory=dict)

    @property
    def size_mb(self) -> float:
        return round(self.asset_size_bytes / (1024.0 * 1024.0), 2) if self.asset_size_bytes > 0 else 0.0

    @property
    def size_human(self) -> str:
        b = int(self.asset_size_bytes or 0)
        if b < 1024:
            return f"{b} B"
        if b < 1024 * 1024:
            return f"{b / 1024.0:.1f} KB"
        return f"{b / (1024.0 * 1024.0):.1f} MB"

    @property
    def update_identity(self) -> str:
        """Định danh duy nhất bản cập nhật (commit SHA nếu git_branch, hoặc version nếu release_zip)."""
        if self.sync_kind == "git_branch" and self.commit_sha:
            return self.commit_sha[:12]
        return normalize_version(self.version)


def load_update_config(base_dir: Path) -> UpdateConfig:
    cfg_path = base_dir / "config" / "update_config.json"
    data = dict(DEFAULT_UPDATE_CONFIG)
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                data.update(raw)
        except Exception:
            pass
    env_repo = os.environ.get("2T_UPDATE_REPO", "").strip()
    env_api = os.environ.get("2T_UPDATE_API_BASE", "").strip()
    env_tok = os.environ.get("2T_UPDATE_TOKEN", "").strip()
    env_mode = os.environ.get("2T_UPDATE_MODE", "").strip()
    if env_repo:
        data["github_repo"] = env_repo
    if env_api:
        data["api_base_url"] = env_api
    if env_tok:
        data["github_token"] = env_tok
    if env_mode:
        data["update_mode"] = env_mode
    return UpdateConfig(
        enabled=bool(data.get("enabled", True)),
        update_mode=str(data.get("update_mode", "git_branch") or "git_branch").strip().lower(),
        github_repo=str(data.get("github_repo", "") or "").strip().strip("/"),
        github_branch=str(data.get("github_branch", "main") or "main").strip() or "main",
        github_token=str(data.get("github_token", "") or "").strip(),
        api_base_url=str(data.get("api_base_url", "https://api.github.com") or "https://api.github.com").strip().rstrip("/"),
        check_on_startup=bool(data.get("check_on_startup", True)),
        check_interval_minutes=max(1, min(1440, int(data.get("check_interval_minutes", 15) or 15))),
        prefer_light_patch=bool(data.get("prefer_light_patch", True)),
        skipped_version=str(data.get("skipped_version", "") or "").strip(),
        last_checked_at=str(data.get("last_checked_at", "") or "").strip(),
    )


def save_update_config(base_dir: Path, cfg: UpdateConfig) -> Path:
    cfg_dir = base_dir / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "update_config.json"
    cfg_path.write_text(json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return cfg_path


def load_live_sync_state(base_dir: Path) -> Dict[str, object]:
    p = base_dir / "config" / "live_sync_state.json"
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            pass
    return {"commit_sha": "", "file_shas": {}}


def save_live_sync_state(base_dir: Path, state: Dict[str, object]) -> Path:
    cfg_dir = base_dir / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    p = cfg_dir / "live_sync_state.json"
    p.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def consume_post_update_result(base_dir: Path) -> Optional[Dict[str, object]]:
    """Đọc và xóa file kết quả cập nhật sau khi app vừa tự khởi động lại bản mới."""
    runner_ps1 = base_dir / "temp" / "_apply_update_runner.ps1"
    if runner_ps1.is_file():
        runner_ps1.unlink(missing_ok=True)
    res_path = base_dir / "temp" / "_update_result.json"
    if not res_path.is_file():
        return None
    try:
        data = json.loads(res_path.read_text(encoding="utf-8-sig"))
        res_path.unlink(missing_ok=True)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _build_github_headers(token: str = "", accept: str = "application/vnd.github+json") -> Dict[str, str]:
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    tok = (token or "").strip()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    return headers


def _http_get_json(url: str, token: str = "", timeout: float = 15.0) -> Dict[str, object]:
    req = urllib.request.Request(url, headers=_build_github_headers(token=token, accept="application/vnd.github+json"))
    with _URL_OPENER.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _http_get_raw_blob(api_base: str, repo: str, blob_sha: str, token: str = "", timeout: float = 30.0) -> bytes:
    """Tải nội dung nhị phân nguyên bản của 1 file blob từ GitHub Git Data API (hỗ trợ cả Private & Public Repo)."""
    url = f"{api_base}/repos/{repo}/git/blobs/{blob_sha}"
    req = urllib.request.Request(
        url, headers=_build_github_headers(token=token, accept="application/vnd.github.raw+json")
    )
    with _URL_OPENER.open(req, timeout=timeout) as resp:
        return resp.read()


def _resolve_local_file_path(base_dir: Path, rel_path: str, category: str) -> Path:
    """Đường dẫn lưu file trên máy khách: code nạp vào live_code/ (nếu bản EXE) hoặc ghi trực tiếp (nếu chạy .venv)."""
    if category == "code" and is_frozen_app():
        return base_dir / "live_code" / rel_path
    return base_dir / rel_path


def check_latest_git_branch_update(
    base_dir: Path,
    cfg: Optional[UpdateConfig] = None,
    current_version: str = APP_VERSION,
    timeout: float = 15.0,
) -> Tuple[Optional[UpdateReleaseInfo], bool, str]:
    """
    Kiểm tra commit mới nhất trực tiếp trên nhánh GitHub (mặc định main) và tính danh sách file thay đổi (Delta).
    Trả về: (UpdateReleaseInfo | None, has_update, status_message)
    """
    cfg = cfg or load_update_config(base_dir)
    if not cfg.is_configured:
        return None, False, "Chưa cấu hình kho GitHub cập nhật (Cài đặt & Bố cục → Cấu hình nguồn cập nhật GitHub)."

    branch = cfg.github_branch or "main"
    commit_url = f"{cfg.api_base_url}/repos/{cfg.github_repo}/commits/{urllib.parse.quote(branch, safe='')}"
    try:
        commit_data = _http_get_json(commit_url, token=cfg.github_token, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, False, (
                f"Không tìm thấy nhánh '{branch}' tại '{cfg.github_repo}' "
                "(hoặc kho Private chưa nhập Token chỉ-đọc)."
            )
        if e.code in (401, 403):
            return None, False, "Token truy cập GitHub không hợp lệ hoặc bị giới hạn tần suất (401/403)."
        return None, False, f"Lỗi máy chủ GitHub HTTP {e.code}: {e.reason}"
    except urllib.error.URLError as e:
        return None, False, f"Không thể kết nối GitHub (kiểm tra mạng Internet): {e.reason}"
    except Exception as e:
        return None, False, f"Lỗi kiểm tra commit GitHub: {e}"

    remote_sha = str(commit_data.get("sha") or "").strip()
    if not remote_sha:
        return None, False, "Không đọc được mã commit mới nhất từ GitHub."

    commit_obj = commit_data.get("commit") if isinstance(commit_data.get("commit"), dict) else {}
    commit_msg = str(commit_obj.get("message") or "Cập nhật mã nguồn mới").strip()
    committer = commit_obj.get("committer") if isinstance(commit_obj.get("committer"), dict) else {}
    committed_at = str(committer.get("date") or "").strip()
    tree_sha = str((commit_obj.get("tree") or {}).get("sha") or remote_sha)
    html_url = str(commit_data.get("html_url") or f"https://github.com/{cfg.github_repo}/commit/{remote_sha}")

    local_state = load_live_sync_state(base_dir)
    local_sha = str(local_state.get("commit_sha") or "").strip()
    local_file_shas = local_state.get("file_shas") if isinstance(local_state.get("file_shas"), dict) else {}

    short_sha = remote_sha[:7]
    if local_sha and local_sha == remote_sha:
        info = UpdateReleaseInfo(
            tag_name=f"#{short_sha}",
            version=current_version,
            title=f"Đã đồng bộ mới nhất (#{short_sha})",
            release_notes=commit_msg,
            published_at=committed_at,
            html_url=html_url,
            asset_name=f"{branch}@{short_sha}",
            asset_api_url="",
            asset_browser_url="",
            asset_size_bytes=0,
            is_light_patch=True,
            sync_kind="git_branch",
            commit_sha=remote_sha,
            branch=branch,
        )
        return info, False, f"Bạn đang dùng bản cập nhật mới nhất (v{current_version} • #{short_sha})."

    # Lấy cây thư mục đệ quy của commit mới nhất (chỉ 1 request JSON nhẹ ~15 KB)
    tree_url = f"{cfg.api_base_url}/repos/{cfg.github_repo}/git/trees/{tree_sha}?recursive=1"
    try:
        tree_data = _http_get_json(tree_url, token=cfg.github_token, timeout=timeout)
    except Exception as e:
        return None, False, f"Không thể đọc danh sách file từ GitHub Tree API: {e}"

    entries = tree_data.get("tree") if isinstance(tree_data.get("tree"), list) else []
    remote_map: Dict[str, Tuple[str, int, str]] = {}  # path -> (blob_sha, size, category)
    for ent in entries:
        if ent.get("type") != "blob":
            continue
        rel = str(ent.get("path") or "").replace("\\", "/").lstrip("/")
        cat = classify_repo_sync_path(rel)
        if cat is None:
            continue
        remote_map[rel] = (str(ent.get("sha") or "").lower(), int(ent.get("size") or 0), cat)

    if not remote_map:
        return None, False, (
            f"Kho '{cfg.github_repo}' (nhánh {branch}) chưa có thư mục mã nguồn (app/, core/, engines/) được push lên."
        )

    changed: List[GitChangedFile] = []
    total_dl_bytes = 0
    for rel, (blob_sha, sz, cat) in sorted(remote_map.items()):
        known_sha = str(local_file_shas.get(rel) or "").lower()
        # Kiểm tra thêm SHA thực tế trên đĩa (tránh tải lại các file giống hệt đang có sẵn)
        if known_sha == blob_sha:
            dst_p = _resolve_local_file_path(base_dir, rel, cat)
            if dst_p.is_file() or (cat == "code" and is_frozen_app()):
                continue
        dst_check = _resolve_local_file_path(base_dir, rel, cat)
        if not known_sha and dst_check.is_file():
            try:
                if git_blob_sha1(dst_check.read_bytes()) == blob_sha:
                    continue
            except Exception:
                pass
        status = "modified" if (known_sha or dst_check.is_file()) else "added"
        changed.append(GitChangedFile(path=rel, blob_sha=blob_sha, size_bytes=sz, status=status, category=cat))
        total_dl_bytes += sz

    # Các file đã từng đồng bộ nhưng đã bị xóa trong commit mới
    for old_rel in sorted(local_file_shas.keys()):
        if old_rel not in remote_map:
            cat = classify_repo_sync_path(old_rel)
            if cat is not None:
                changed.append(GitChangedFile(path=old_rel, blob_sha="", size_bytes=0, status="removed", category=cat))

    if not changed:
        # Commit chỉ đổi README hoặc file không ảnh hưởng tool -> cập nhật luôn commit_sha hiện tại
        save_live_sync_state(
            base_dir,
            {
                "commit_sha": remote_sha,
                "short_sha": short_sha,
                "commit_message": commit_msg,
                "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "synced_version": current_version,
                "file_shas": {k: v[0] for k, v in remote_map.items()},
            },
        )
        info = UpdateReleaseInfo(
            tag_name=f"#{short_sha}",
            version=current_version,
            title=f"Đã đồng bộ mới nhất (#{short_sha})",
            release_notes=commit_msg,
            published_at=committed_at,
            html_url=html_url,
            asset_name=f"{branch}@{short_sha}",
            asset_api_url="",
            asset_browser_url="",
            asset_size_bytes=0,
            is_light_patch=True,
            sync_kind="git_branch",
            commit_sha=remote_sha,
            branch=branch,
        )
        return info, False, f"Bạn đang dùng bản cập nhật mới nhất (v{current_version} • #{short_sha})."

    # Tạo ghi chú trực quan gồm commit message + danh sách file thay đổi
    n_add = sum(1 for c in changed if c.status == "added")
    n_mod = sum(1 for c in changed if c.status == "modified")
    n_del = sum(1 for c in changed if c.status == "removed")
    summary_line = f"Thay đổi {len(changed)} tệp (+{n_add} thêm, ~{n_mod} sửa, -{n_del} xóa)"
    file_preview_lines = []
    icon_map = {"added": "+", "modified": "~", "removed": "-"}
    for c in changed[:25]:
        sz_txt = f" ({c.size_bytes / 1024.0:.1f} KB)" if c.size_bytes > 0 else ""
        file_preview_lines.append(f"  [{icon_map[c.status]}] {c.path}{sz_txt}")
    if len(changed) > 25:
        file_preview_lines.append(f"  ... và {len(changed) - 25} tệp khác")

    notes_full = f"{commit_msg}\n\n{summary_line}:\n" + "\n".join(file_preview_lines)
    display_ver = f"{current_version} (#{short_sha})"

    info = UpdateReleaseInfo(
        tag_name=f"#{short_sha}",
        version=display_ver,
        title=f"Cập nhật mới từ GitHub ({len(changed)} tệp • #{short_sha})",
        release_notes=notes_full,
        published_at=committed_at,
        html_url=html_url,
        asset_name=f"Delta Sync ({len(changed)} tệp)",
        asset_api_url="",
        asset_browser_url="",
        asset_size_bytes=total_dl_bytes,
        is_light_patch=True,
        sync_kind="git_branch",
        commit_sha=remote_sha,
        branch=branch,
        changed_files=changed,
        remote_file_shas={k: v[0] for k, v in remote_map.items()},
    )
    return info, True, f"Có bản cập nhật mới #{short_sha} ({len(changed)} tệp • {info.size_human})!"


def apply_git_branch_delta_update(
    base_dir: Path,
    release: UpdateReleaseInfo,
    cfg: Optional[UpdateConfig] = None,
    current_version: str = APP_VERSION,
    progress_cb: Optional[Callable[[int, int, float, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """
    Tải song song CHỈ những file thay đổi từ GitHub Git Blobs API, xác thực SHA-1 từng file,
    áp dụng nguyên tử vào live_code/ + assets/ và lưu trạng thái live_sync_state.json.
    """
    cfg = cfg or load_update_config(base_dir)
    to_download = [c for c in release.changed_files if c.status in ("added", "modified")]
    to_remove = [c for c in release.changed_files if c.status == "removed"]
    total_bytes = max(1, sum(max(1, c.size_bytes) for c in to_download))

    stage_dir = base_dir / "temp" / "_pending_git_sync"
    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
    stage_dir.mkdir(parents=True, exist_ok=True)

    downloaded_bytes = 0
    done_files = 0
    total_files = len(to_download)
    t0 = time.perf_counter()

    def _download_one(item: GitChangedFile) -> Tuple[GitChangedFile, bytes]:
        if cancel_check and cancel_check():
            raise InterruptedError("Đã hủy cập nhật.")
        raw = _http_get_raw_blob(cfg.api_base_url, cfg.github_repo, item.blob_sha, token=cfg.github_token)
        actual_sha = git_blob_sha1(raw)
        if actual_sha != item.blob_sha.lower():
            raise ValueError(f"Xác thực SHA-1 thất bại cho '{item.path}' (tải về bị lỗi mạng).")
        return item, raw

    staged_items: List[Tuple[GitChangedFile, Path]] = []
    try:
        if to_download:
            with ThreadPoolExecutor(max_workers=min(6, max(1, total_files))) as pool:
                futs = [pool.submit(_download_one, item) for item in to_download]
                for fut in as_completed(futs):
                    if cancel_check and cancel_check():
                        return False, "Đã hủy tải bản cập nhật."
                    item, raw = fut.result()
                    tmp_out = stage_dir / item.path
                    tmp_out.parent.mkdir(parents=True, exist_ok=True)
                    tmp_out.write_bytes(raw)
                    staged_items.append((item, tmp_out))
                    done_files += 1
                    downloaded_bytes += len(raw)
                    if progress_cb:
                        elapsed = max(0.05, time.perf_counter() - t0)
                        speed = (downloaded_bytes / (1024.0 * 1024.0)) / elapsed
                        progress_cb(
                            downloaded_bytes,
                            total_bytes,
                            speed,
                            f"Đang tải {done_files}/{total_files} tệp: {Path(item.path).name}",
                        )

        if progress_cb:
            progress_cb(total_bytes, total_bytes, 0.0, "Đang áp dụng các tệp mới & bảo toàn dữ liệu cá nhân...")

        # Áp dụng vào thư mục đích (code -> live_code/ nếu EXE, resource -> assets/config)
        for item, staged_file in staged_items:
            dst = _resolve_local_file_path(base_dir, item.path, item.category)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staged_file, dst)

        for item in to_remove:
            dst = _resolve_local_file_path(base_dir, item.path, item.category)
            if dst.is_file():
                try:
                    dst.unlink()
                except Exception:
                    pass

        # Cập nhật trạng thái đồng bộ & xóa skipped_version
        short_sha = (release.commit_sha or "")[:7]
        save_live_sync_state(
            base_dir,
            {
                "commit_sha": release.commit_sha,
                "short_sha": short_sha,
                "commit_message": release.release_notes.splitlines()[0] if release.release_notes else "",
                "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "synced_version": release.version,
                "file_shas": release.remote_file_shas,
            },
        )
        cfg.skipped_version = ""
        save_update_config(base_dir, cfg)

        res_file = base_dir / "temp" / "_update_result.json"
        res_file.parent.mkdir(parents=True, exist_ok=True)
        res_file.write_text(
            json.dumps(
                {
                    "ok": True,
                    "sync_kind": "git_branch",
                    "updated_from": current_version,
                    "updated_to": f"#{short_sha} ({len(release.changed_files)} tệp)",
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return True, ""
    except InterruptedError as e:
        return False, str(e)
    except Exception as e:
        return False, f"Lỗi áp dụng bản cập nhật GitHub: {e}"
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)


def launch_self_restart(base_dir: Path, parent_pid: Optional[int] = None) -> None:
    """Khởi chạy tiến trình phụ nhẹ đợi app hiện tại thoát xong rồi tự mở lại ngay lập tức (áp dụng mã mới)."""
    pid_to_wait = int(parent_pid if parent_pid is not None else os.getpid())
    if is_frozen_app():
        exe = str(base_dir / "2T_Rainsound.exe")
        args_ps = ""
    else:
        exe = str(Path(sys.executable).resolve())
        args_ps = f"-ArgumentList @('{str(base_dir / 'app.py').replace(chr(39), chr(39)*2)}')"

    def _q(s: str) -> str:
        return "'" + str(s).replace("'", "''") + "'"

    ps_cmd = (
        f"for ($i=0; $i -lt 60; $i++) {{ if (-not (Get-Process -Id {pid_to_wait} -ErrorAction SilentlyContinue)) {{ break }}; Start-Sleep -Milliseconds 200 }}; "
        f"Start-Sleep -Milliseconds 250; "
        f"Start-Process -FilePath {_q(exe)} {args_ps} -WorkingDirectory {_q(str(base_dir))}"
    )
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        )
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-Command", ps_cmd],
        close_fds=True,
        creationflags=creationflags,
    )


# ==============================================================================
# PHẦN 2: HỖ TRỢ NÂNG CẤP TỪ GITHUB RELEASES ZIP (DỰ PHÒNG KHI NÂNG CẤP BINARY)
# ==============================================================================

def _fetch_checksum_map(assets: List[Dict[str, object]], token: str = "", timeout: float = 15.0) -> Dict[str, str]:
    for asset in assets:
        name = str(asset.get("name", "") or "").lower()
        if name == "sha256sums.json":
            url = str(asset.get("url") or asset.get("browser_download_url") or "")
            if not url:
                continue
            try:
                accept = "application/octet-stream" if "/releases/assets/" in url else "application/json"
                req = urllib.request.Request(url, headers=_build_github_headers(token=token, accept=accept))
                with _URL_OPENER.open(req, timeout=timeout) as resp:
                    parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(parsed, dict):
                    files_map = parsed.get("files") if isinstance(parsed.get("files"), dict) else parsed
                    out: Dict[str, str] = {}
                    for k, v in files_map.items():
                        if isinstance(v, dict) and v.get("sha256"):
                            out[str(k)] = str(v["sha256"]).lower().strip()
                        elif isinstance(v, str) and len(v.strip()) == 64:
                            out[str(k)] = v.strip().lower()
                    return out
            except Exception:
                return {}
    return {}


def select_best_release_asset(
    assets: List[Dict[str, object]],
    base_dir: Path,
    prefer_light_patch: bool = True,
) -> Tuple[Optional[Dict[str, object]], bool]:
    zip_assets = [a for a in assets if str(a.get("name", "")).lower().endswith(".zip")]
    if not zip_assets:
        return None, False

    has_ffmpeg = (base_dir / "bin" / "ffmpeg.exe").is_file()
    light_candidates = [
        a for a in zip_assets
        if "update" in str(a.get("name", "")).lower() or "patch" in str(a.get("name", "")).lower()
    ]
    full_candidates = [
        a for a in zip_assets
        if "portable" in str(a.get("name", "")).lower() or "full" in str(a.get("name", "")).lower()
    ]

    if prefer_light_patch and has_ffmpeg and light_candidates:
        return light_candidates[0], True
    if full_candidates:
        return full_candidates[0], False
    if light_candidates:
        return light_candidates[0], True
    return zip_assets[0], False


def check_latest_github_release(
    base_dir: Path,
    cfg: Optional[UpdateConfig] = None,
    current_version: str = APP_VERSION,
    timeout: float = 15.0,
) -> Tuple[Optional[UpdateReleaseInfo], bool, str]:
    """Kiểm tra bản phát hành ZIP mới nhất trên GitHub Releases."""
    cfg = cfg or load_update_config(base_dir)
    if not cfg.is_configured:
        return None, False, "Chưa cấu hình kho GitHub cập nhật (Cài đặt & Bố cục → Cấu hình nguồn cập nhật GitHub)."

    api_url = f"{cfg.api_base_url}/repos/{cfg.github_repo}/releases/latest"
    try:
        data = _http_get_json(api_url, token=cfg.github_token, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, False, (
                f"Không tìm thấy bản phát hành tại '{cfg.github_repo}' "
                "(hoặc kho Private chưa có Token chỉ-đọc hợp lệ)."
            )
        if e.code in (401, 403):
            return None, False, "Token truy cập GitHub không hợp lệ hoặc đã hết hạn / bị giới hạn tần suất (401/403)."
        return None, False, f"Lỗi máy chủ GitHub HTTP {e.code}: {e.reason}"
    except urllib.error.URLError as e:
        return None, False, f"Không thể kết nối GitHub (kiểm tra mạng Internet): {e.reason}"
    except Exception as e:
        return None, False, f"Lỗi kiểm tra cập nhật: {e}"

    tag_name = str(data.get("tag_name") or "").strip()
    remote_ver = normalize_version(tag_name or str(data.get("name") or ""))
    assets = data.get("assets") if isinstance(data.get("assets"), list) else []
    selected, is_light = select_best_release_asset(
        assets, base_dir=base_dir, prefer_light_patch=cfg.prefer_light_patch
    )
    if selected is None:
        return None, False, f"Bản phát hành {tag_name or remote_ver} chưa đính kèm gói ZIP cập nhật."

    checksums = _fetch_checksum_map(assets, token=cfg.github_token, timeout=timeout)
    asset_name = str(selected.get("name") or "")
    expected_sha = checksums.get(asset_name, "")

    info = UpdateReleaseInfo(
        tag_name=tag_name or f"v{remote_ver}",
        version=remote_ver,
        title=str(data.get("name") or f"2T Rainsound Studio v{remote_ver}").strip(),
        release_notes=str(data.get("body") or "Cải thiện hiệu năng và sửa lỗi ổn định.").strip(),
        published_at=str(data.get("published_at") or "").strip(),
        html_url=str(data.get("html_url") or "").strip(),
        asset_name=asset_name,
        asset_api_url=str(selected.get("url") or "").strip(),
        asset_browser_url=str(selected.get("browser_download_url") or "").strip(),
        asset_size_bytes=int(selected.get("size") or 0),
        is_light_patch=is_light,
        expected_sha256=expected_sha,
        all_assets=assets,
        sync_kind="release_zip",
    )

    has_update = is_newer_version(remote_ver, current_version)
    if has_update:
        pkg_txt = "gói nhẹ" if is_light else "gói đầy đủ"
        return info, True, f"Có bản mới v{remote_ver} ({pkg_txt} {info.size_mb:.1f} MB)!"
    return info, False, f"Bạn đang dùng phiên bản mới nhất (v{normalize_version(current_version)})."


def check_for_update_smart(
    base_dir: Path,
    cfg: Optional[UpdateConfig] = None,
    current_version: str = APP_VERSION,
    timeout: float = 15.0,
) -> Tuple[Optional[UpdateReleaseInfo], bool, str]:
    """Bộ kiểm tra thông minh: mặc định ưu tiên Git Branch Delta Sync; hỗ trợ chế độ Release ZIP."""
    cfg = cfg or load_update_config(base_dir)
    if cfg.update_mode == "release_zip":
        return check_latest_github_release(base_dir, cfg=cfg, current_version=current_version, timeout=timeout)
    return check_latest_git_branch_update(base_dir, cfg=cfg, current_version=current_version, timeout=timeout)


def download_release_asset(
    release: UpdateReleaseInfo,
    dest_zip: Path,
    token: str = "",
    progress_cb: Optional[Callable[[int, int, float], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    timeout: float = 45.0,
) -> Tuple[bool, str, str]:
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    use_api_url = bool((token or "").strip() and release.asset_api_url)
    download_url = release.asset_api_url if use_api_url else (release.asset_browser_url or release.asset_api_url)
    if not download_url:
        return False, "", "Không tìm thấy đường dẫn tải gói cập nhật."

    accept = "application/octet-stream" if "/releases/assets/" in download_url else "*/*"
    req = urllib.request.Request(download_url, headers=_build_github_headers(token=token, accept=accept))

    tmp_part = dest_zip.with_suffix(".zip.part")
    sha = hashlib.sha256()
    downloaded = 0
    total = int(release.asset_size_bytes or 0)
    t_start = time.perf_counter()
    last_emit = 0.0

    try:
        with _URL_OPENER.open(req, timeout=timeout) as resp:
            hdr_len = resp.headers.get("Content-Length")
            if hdr_len and str(hdr_len).isdigit():
                total = int(hdr_len)
            with open(tmp_part, "wb") as out_f:
                while True:
                    if cancel_check and cancel_check():
                        out_f.close()
                        tmp_part.unlink(missing_ok=True)
                        return False, "", "Đã hủy tải bản cập nhật."
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    sha.update(chunk)
                    downloaded += len(chunk)
                    now = time.perf_counter()
                    if progress_cb and (now - last_emit >= 0.12 or (total > 0 and downloaded >= total)):
                        elapsed = max(0.05, now - t_start)
                        speed_mbps = (downloaded / (1024.0 * 1024.0)) / elapsed
                        progress_cb(downloaded, total, speed_mbps)
                        last_emit = now
    except urllib.error.HTTPError as e:
        tmp_part.unlink(missing_ok=True)
        return False, "", f"Lỗi tải gói cập nhật HTTP {e.code}: {e.reason}"
    except Exception as e:
        tmp_part.unlink(missing_ok=True)
        return False, "", f"Lỗi kết nối khi tải bản cập nhật: {e}"

    actual_sha = sha.hexdigest().lower()
    if release.expected_sha256 and actual_sha != release.expected_sha256.lower():
        tmp_part.unlink(missing_ok=True)
        return (
            False,
            actual_sha,
            f"Kiểm tra SHA-256 thất bại. Mong đợi {release.expected_sha256[:12]}..., thực tế {actual_sha[:12]}...",
        )

    try:
        with zipfile.ZipFile(tmp_part, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                tmp_part.unlink(missing_ok=True)
                return False, actual_sha, f"Gói ZIP bị hỏng tại tệp: {bad}"
    except Exception as e:
        tmp_part.unlink(missing_ok=True)
        return False, actual_sha, f"Gói tải về không phải tệp ZIP hợp lệ: {e}"

    if dest_zip.exists():
        dest_zip.unlink(missing_ok=True)
    tmp_part.replace(dest_zip)
    return True, actual_sha, ""


def _resolve_extracted_root(payload_dir: Path) -> Path:
    if (payload_dir / "2T_Rainsound.exe").is_file() or (payload_dir / "_internal").is_dir():
        return payload_dir
    entries = [p for p in payload_dir.iterdir() if not p.name.startswith("__MACOSX")]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return payload_dir


def stage_update_and_build_installer(
    base_dir: Path,
    downloaded_zip: Path,
    release: UpdateReleaseInfo,
    current_version: str = APP_VERSION,
    parent_pid: Optional[int] = None,
    relaunch_after: bool = True,
) -> Path:
    stage_root = base_dir / "temp" / "_pending_update"
    payload_dir = stage_root / "payload"
    if payload_dir.exists():
        shutil.rmtree(payload_dir, ignore_errors=True)
    payload_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(downloaded_zip, "r") as zf:
        zf.extractall(payload_dir)

    src_root = _resolve_extracted_root(payload_dir)
    pid_to_wait = int(parent_pid if parent_pid is not None else os.getpid())
    exe_path = base_dir / "2T_Rainsound.exe"
    result_json = base_dir / "temp" / "_update_result.json"

    def _ps_quote(val: str) -> str:
        return "'" + str(val).replace("'", "''") + "'"

    ps_script = base_dir / "temp" / "_apply_update_runner.ps1"
    ps_body = f"""$ErrorActionPreference = 'Stop'
$targetDir = {_ps_quote(str(base_dir))}
$srcDir = {_ps_quote(str(src_root))}
$stageRoot = {_ps_quote(str(stage_root))}
$parentPid = {pid_to_wait}
$exePath = {_ps_quote(str(exe_path))}
$resultJson = {_ps_quote(str(result_json))}
$relaunch = ${"true" if relaunch_after else "false"}
$fromVer = {_ps_quote(str(current_version))}
$toVer = {_ps_quote(str(release.version))}
$isLightPatch = ${"true" if release.is_light_patch else "false"}

for ($i = 0; $i -lt 80; $i++) {{
    $proc = Get-Process -Id $parentPid -ErrorAction SilentlyContinue
    if (-not $proc) {{ break }}
    Start-Sleep -Milliseconds 250
}}
Start-Sleep -Milliseconds 350

$preserveRootDirs = @('output', 'temp')
$preserveConfigFiles = @(
    'settings.json',
    'gpu_cache.json',
    'storage_cache.json',
    'ui_layout.json',
    'github_publisher.secret.json',
    'batch_state_black_screen.json',
    'batch_state_motion.json',
    'last_batch.json'
)

function Copy-WithRetry([string]$from, [string]$to) {{
    $parent = Split-Path -Parent $to
    if ($parent -and -not (Test-Path $parent)) {{
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }}
    for ($try = 1; $try -le 8; $try++) {{
        try {{
            Copy-Item -LiteralPath $from -Destination $to -Force
            return
        }} catch {{
            if ($try -eq 8) {{ throw }}
            Start-Sleep -Milliseconds (250 * $try)
        }}
    }}
}}

try {{
    $newInternal = Join-Path $srcDir '_internal'
    $dstInternal = Join-Path $targetDir '_internal'
    if (Test-Path $newInternal) {{
        $bakInternal = Join-Path $stageRoot '_internal_old_bak'
        if (Test-Path $bakInternal) {{ Remove-Item $bakInternal -Recurse -Force -ErrorAction SilentlyContinue }}
        if (Test-Path $dstInternal) {{
            for ($try = 1; $try -le 8; $try++) {{
                try {{
                    Move-Item -LiteralPath $dstInternal -Destination $bakInternal -Force
                    break
                }} catch {{
                    if ($try -eq 8) {{ throw }}
                    Start-Sleep -Milliseconds (300 * $try)
                }}
            }}
        }}
        Move-Item -LiteralPath $newInternal -Destination $dstInternal -Force
    }}

    $allFiles = Get-ChildItem -LiteralPath $srcDir -Recurse -File
    foreach ($f in $allFiles) {{
        $rel = $f.FullName.Substring($srcDir.Length).TrimStart('\\', '/')
        $parts = $rel -split '[\\\\/]'
        $top = $parts[0].ToLowerInvariant()

        if ($preserveRootDirs -contains $top) {{ continue }}
        if ($isLightPatch -and $top -eq 'bin') {{ continue }}
        if ($top -eq 'config' -and $parts.Length -ge 2) {{
            $cfgName = $parts[$parts.Length - 1].ToLowerInvariant()
            if ($preserveConfigFiles -contains $cfgName) {{ continue }}
            if ($cfgName -eq 'update_config.json' -and (Test-Path (Join-Path $targetDir $rel))) {{
                try {{
                    $curCfg = Get-Content -LiteralPath (Join-Path $targetDir $rel) -Raw -Encoding UTF8 | ConvertFrom-Json
                    $curCfg.skipped_version = ''
                    $curCfg | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $targetDir $rel) -Encoding UTF8
                }} catch {{}}
                continue
            }}
        }}
        Copy-WithRetry -from $f.FullName -to (Join-Path $targetDir $rel)
    }}

    # Xóa live_code cũ khi nâng cấp bản binary đầy đủ
    $liveDir = Join-Path $targetDir 'live_code'
    if (Test-Path $liveDir) {{ Remove-Item -LiteralPath $liveDir -Recurse -Force -ErrorAction SilentlyContinue }}

    $resParent = Split-Path -Parent $resultJson
    if (-not (Test-Path $resParent)) {{ New-Item -ItemType Directory -Path $resParent -Force | Out-Null }}
    @{{
        ok = $true
        updated_from = $fromVer
        updated_to = $toVer
        timestamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    }} | ConvertTo-Json | Set-Content -LiteralPath $resultJson -Encoding UTF8

    if ($relaunch -and (Test-Path $exePath)) {{
        Start-Process -FilePath $exePath -WorkingDirectory $targetDir
    }}
}}
catch {{
    $errMsg = $_.Exception.Message
    try {{
        $bakInternal = Join-Path $stageRoot '_internal_old_bak'
        $dstInternal = Join-Path $targetDir '_internal'
        if ((Test-Path $bakInternal) -and -not (Test-Path $dstInternal)) {{
            Move-Item -LiteralPath $bakInternal -Destination $dstInternal -Force -ErrorAction SilentlyContinue
        }}
        $resParent = Split-Path -Parent $resultJson
        if (-not (Test-Path $resParent)) {{ New-Item -ItemType Directory -Path $resParent -Force | Out-Null }}
        @{{
            ok = $false
            updated_from = $fromVer
            updated_to = $toVer
            error = $errMsg
            timestamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
        }} | ConvertTo-Json | Set-Content -LiteralPath $resultJson -Encoding UTF8
    }} catch {{}}
    exit 1
}}
finally {{
    Start-Sleep -Milliseconds 600
    Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue
}}
"""
    ps_script.write_text(ps_body, encoding="utf-8-sig")
    return ps_script


def launch_staged_installer(ps_script: Path) -> None:
    creationflags = 0
    if os.name == "nt":
        creationflags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        )
    subprocess.Popen(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(ps_script),
        ],
        close_fds=True,
        creationflags=creationflags,
    )


def can_self_update_in_place(base_dir: Path, release: Optional[UpdateReleaseInfo] = None) -> bool:
    """Chế độ git_branch hỗ trợ tự cập nhật cho CẢ bản EXE đóng gói lẫn bản chạy mã nguồn .venv."""
    if release is not None and release.sync_kind == "git_branch":
        return True
    return is_frozen_app() or (base_dir / "2T_Rainsound.exe").is_file()


class UpdateCheckWorkerThread(QThread):
    """Kiểm tra commit/bản cập nhật mới nhất trên GitHub hoàn toàn trên luồng nền."""

    check_completed = Signal(object, bool, str, bool)  # (UpdateReleaseInfo|None, has_update, message, is_manual)

    def __init__(
        self,
        base_dir: Path,
        manual: bool = False,
        current_version: str = APP_VERSION,
        parent=None,
    ):
        super().__init__(parent)
        self.base_dir = base_dir
        self.manual = bool(manual)
        self.current_version = current_version

    def run(self):
        cfg = load_update_config(self.base_dir)
        if not self.manual and not cfg.enabled:
            return
        if not self.manual and not cfg.is_configured:
            return
        info, has_update, msg = check_for_update_smart(
            self.base_dir, cfg=cfg, current_version=self.current_version
        )
        if cfg.is_configured:
            try:
                cfg.last_checked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                save_update_config(self.base_dir, cfg)
            except Exception:
                pass
        if not self.manual and has_update and info is not None:
            if cfg.skipped_version and cfg.skipped_version.strip() == info.update_identity:
                has_update = False
                msg = f"Đã bỏ qua bản cập nhật {info.tag_name} theo tùy chọn trước đó."
        self.check_completed.emit(info, has_update, msg, self.manual)


class UpdateDownloadWorkerThread(QThread):
    """Thực thi tải & cài đặt cập nhật (tự động xử lý cả Git Folder Delta Sync lẫn Release ZIP)."""

    progress_changed = Signal(int, int, float, str)  # (done_bytes, total_bytes, speed_mbps, phase_text)
    download_finished = Signal(bool, str, str)  # (ok, action_token_or_ps1, error_msg)

    def __init__(
        self,
        base_dir: Path,
        release: UpdateReleaseInfo,
        token: str = "",
        current_version: str = APP_VERSION,
        parent=None,
    ):
        super().__init__(parent)
        self.base_dir = base_dir
        self.release = release
        self.token = token
        self.current_version = current_version
        self._cancel_requested = False

    def request_cancel(self):
        self._cancel_requested = True

    def run(self):
        if self.release.sync_kind == "git_branch":
            cfg = load_update_config(self.base_dir)
            if self.token:
                cfg.github_token = self.token
            self.progress_changed.emit(0, max(1, self.release.asset_size_bytes), 0.0, "Đang đồng bộ các tệp mới từ GitHub...")
            ok, err = apply_git_branch_delta_update(
                base_dir=self.base_dir,
                release=self.release,
                cfg=cfg,
                current_version=self.current_version,
                progress_cb=lambda d, t, sp, ph: self.progress_changed.emit(d, t, sp, ph),
                cancel_check=lambda: self._cancel_requested,
            )
            if not ok:
                self.download_finished.emit(False, "", err)
                return
            self.download_finished.emit(True, "__GIT_RESTART__", "")
            return

        # Luồng Release ZIP dự phòng
        stage_dir = self.base_dir / "temp" / "_pending_update"
        stage_dir.mkdir(parents=True, exist_ok=True)
        dest_zip = stage_dir / (self.release.asset_name or f"update_v{self.release.version}.zip")

        self.progress_changed.emit(0, self.release.asset_size_bytes, 0.0, "Đang kết nối GitHub...")

        def _on_prog(done: int, total: int, mbps: float):
            self.progress_changed.emit(done, total, mbps, "Đang tải gói cập nhật...")

        ok, _sha, err = download_release_asset(
            release=self.release,
            dest_zip=dest_zip,
            token=self.token,
            progress_cb=_on_prog,
            cancel_check=lambda: self._cancel_requested,
        )
        if not ok:
            self.download_finished.emit(False, "", err)
            return

        self.progress_changed.emit(
            self.release.asset_size_bytes,
            self.release.asset_size_bytes,
            0.0,
            "Đã xác thực SHA-256 • Đang giải nén bản mới...",
        )
        try:
            ps_script = stage_update_and_build_installer(
                base_dir=self.base_dir,
                downloaded_zip=dest_zip,
                release=self.release,
                current_version=self.current_version,
                parent_pid=os.getpid(),
                relaunch_after=True,
            )
        except Exception as e:
            self.download_finished.emit(False, "", f"Không thể giải nén gói cập nhật: {e}")
            return

        self.download_finished.emit(True, str(ps_script), "")
