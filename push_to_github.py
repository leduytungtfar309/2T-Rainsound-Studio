"""
Công cụ Push trực tiếp thư mục & file thay đổi lên GitHub (nhánh main) bằng GitHub Git Data API.
- KHÔNG cần cài Git hay GitHub CLI trên máy.
- Tự tính mã Git blob SHA-1 cho từng file cục bộ và so với cây thư mục trên GitHub:
    + Chỉ upload đúng những file mới thêm hoặc vừa chỉnh sửa (tốc độ chỉ 1–3 giây mỗi lần sửa!).
    + Tự tạo commit thật trên GitHub kèm thông điệp thay đổi.
    + Tự động loại bỏ tuyệt đối: .venv/, dist/, build/, output/, temp/, bin/, __pycache__/,
      và toàn bộ file bí mật/cá nhân (github_publisher.secret.json, settings.json, gpu_cache.json...).
- Ngay sau khi push xong, toàn bộ máy khách chạy 2T_Rainsound.exe sẽ tự phát hiện commit mới
  và tải đúng những file vừa sửa trong 1–3 giây (Hot-Sync).
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.auto_updater import classify_repo_sync_path, git_blob_sha1, save_live_sync_state
from core.version import APP_VERSION
from publish_release import load_publisher_secret


# Danh sách file dự án gốc được push thêm ngoài các file Hot-Sync (chỉ code/hướng dẫn sạch, không bí mật)
_EXTRA_REPO_ROOT_FILES = {
    "app.py",
    "requirements.txt",
    "build_exe.bat",
    "publish_release.py",
    "push_to_github.py",
    "Phat_Hanh_Len_GitHub.bat",
    "Push_Folder_Len_GitHub.bat",
    "HUONG_DAN_CAI_DAT_VA_FIX_LOI.md",
}


def _gh_api(
    method: str,
    url: str,
    token: str,
    body: Optional[dict] = None,
    timeout: float = 45.0,
) -> Tuple[int, dict]:
    headers = {
        "User-Agent": f"2T-Rainsound-GitPush/{APP_VERSION}",
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    raw_body = None
    if body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=raw_body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(txt) if txt.strip() else {})
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", errors="replace")
        try:
            err_d = json.loads(txt) if txt.strip() else {"message": e.reason}
        except Exception:
            err_d = {"message": txt or str(e.reason)}
        return e.code, err_d


def collect_local_project_files(base_dir: Path = BASE_DIR, include_dev_scripts: bool = True) -> Dict[str, Tuple[Path, str, int]]:
    """
    Quét toàn bộ thư mục mã nguồn & tài nguyên sạch cần đồng bộ lên GitHub.
    Trả về dict: rel_posix_path -> (abs_path, git_blob_sha1, size_bytes)
    """
    out: Dict[str, Tuple[Path, str, int]] = {}
    scan_dirs = ("app", "core", "engines", "assets", "config")

    for sub in scan_dirs:
        root_sub = base_dir / sub
        if not root_sub.is_dir():
            continue
        for p in sorted(root_sub.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(base_dir).as_posix()
            if classify_repo_sync_path(rel) is None:
                continue
            data = p.read_bytes()
            out[rel] = (p, git_blob_sha1(data), len(data))

    root_files = {"setup_assets.py"}
    if include_dev_scripts:
        root_files |= _EXTRA_REPO_ROOT_FILES
    for fname in sorted(root_files):
        p = base_dir / fname
        if p.is_file():
            data = p.read_bytes()
            out[fname] = (p, git_blob_sha1(data), len(data))

    return out


def push_folder_to_github(
    repo: str,
    token: str,
    branch: str = "main",
    message: str = "",
    dry_run: bool = False,
    allow_public: bool = False,
) -> Dict[str, object]:
    """Đẩy toàn bộ thay đổi trong thư mục dự án lên nhánh branch của GitHub bằng Git Data API."""
    api_base = f"https://api.github.com/repos/{repo}"

    st_r, repo_info = _gh_api("GET", api_base, token=token)
    if st_r != 200:
        raise RuntimeError(f"Không truy cập được kho '{repo}' (HTTP {st_r}): {repo_info.get('message')}")

    is_private = bool(repo_info.get("private", False))
    if not is_private and not allow_public:
        raise RuntimeError(
            f"CẢNH BÁO BẢO MẬT: Kho '{repo}' hiện đang là PUBLIC! "
            "Hãy chuyển kho sang Private trên GitHub (Settings -> Change visibility -> Make private) "
            "hoặc chạy kèm --allow-public nếu bạn chủ đích công khai mã nguồn."
        )

    # 1. Lấy commit HEAD hiện tại của nhánh
    st_ref, ref_data = _gh_api("GET", f"{api_base}/git/ref/heads/{urllib.parse.quote(branch, safe='')}", token=token)
    if st_ref != 200:
        raise RuntimeError(f"Không tìm thấy nhánh '{branch}' trên '{repo}' (HTTP {st_ref}): {ref_data.get('message')}")

    head_sha = str(ref_data["object"]["sha"])
    st_c, head_commit = _gh_api("GET", f"{api_base}/git/commits/{head_sha}", token=token)
    if st_c != 200:
        raise RuntimeError(f"Không đọc được commit HEAD {head_sha}: {head_commit}")
    base_tree_sha = str(head_commit["tree"]["sha"])

    # 2. Lấy toàn bộ cây file hiện tại trên GitHub để chỉ upload file khác SHA-1 (Delta Push)
    st_t, remote_tree = _gh_api("GET", f"{api_base}/git/trees/{base_tree_sha}?recursive=1", token=token)
    if st_t != 200:
        raise RuntimeError(f"Không đọc được cây thư mục GitHub: {remote_tree}")

    remote_blobs: Dict[str, str] = {}
    for ent in remote_tree.get("tree", []):
        if ent.get("type") == "blob":
            remote_blobs[str(ent["path"])] = str(ent["sha"]).lower()

    # 3. So sánh với thư mục dự án cục bộ
    local_files = collect_local_project_files(BASE_DIR)
    to_upload: List[Tuple[str, Path, str, int]] = []
    to_delete: List[str] = []

    for rel, (abs_p, sha, sz) in sorted(local_files.items()):
        if remote_blobs.get(rel) != sha:
            to_upload.append((rel, abs_p, sha, sz))

    # Xóa các file code/asset trên GitHub đã bị xóa ở máy cục bộ (giữ nguyên README.md/.gitignore)
    for rem_rel in sorted(remote_blobs.keys()):
        if rem_rel not in local_files and (classify_repo_sync_path(rem_rel) is not None or rem_rel in _EXTRA_REPO_ROOT_FILES):
            to_delete.append(rem_rel)

    print(f"[GitHub] Kho: {repo} ({'Private' if is_private else 'Public'}) | Nhanh: {branch} | HEAD: {head_sha[:7]}")
    print(f"[Diff]   Tong file du an: {len(local_files)} | Can upload: {len(to_upload)} | Can xoa: {len(to_delete)}")

    if not to_upload and not to_delete:
        print("[OK] Ma nguon tren GitHub da trung khop 100% voi may cuc bo (khong co thay doi moi).")
        return {"changed": False, "commit_sha": head_sha, "uploaded": 0, "deleted": 0}

    for rel, _p, _sha, sz in to_upload[:20]:
        tag = "SUA" if rel in remote_blobs else "THEM"
        print(f"   [{tag}] {rel} ({sz / 1024.0:.1f} KB)")
    if len(to_upload) > 20:
        print(f"   ... va {len(to_upload) - 20} tep khac")
    for rel in to_delete[:15]:
        print(f"   [XOA] {rel}")

    if dry_run:
        print("[DRY-RUN] Da kiem tra xong, chua day len GitHub.")
        return {"changed": True, "dry_run": True, "uploaded": len(to_upload), "deleted": len(to_delete)}

    # 4. Upload song song CHỈ các blob thay đổi
    t0 = time.perf_counter()
    uploaded_shas: Dict[str, str] = {}

    def _create_blob(item: Tuple[str, Path, str, int]) -> Tuple[str, str]:
        rel, abs_p, _expected, _sz = item
        b64 = base64.b64encode(abs_p.read_bytes()).decode("ascii")
        st_b, b_res = _gh_api(
            "POST",
            f"{api_base}/git/blobs",
            token=token,
            body={"content": b64, "encoding": "base64"},
            timeout=90.0,
        )
        if st_b not in (200, 201) or not b_res.get("sha"):
            raise RuntimeError(f"Upload blob thất bại cho '{rel}' (HTTP {st_b}): {b_res.get('message', b_res)}")
        return rel, str(b_res["sha"]).lower()

    done = 0
    total_up = len(to_upload)
    if total_up > 0:
        with ThreadPoolExecutor(max_workers=min(6, total_up)) as pool:
            futs = [pool.submit(_create_blob, it) for it in to_upload]
            for fut in as_completed(futs):
                rel, blob_sha = fut.result()
                uploaded_shas[rel] = blob_sha
                done += 1
                print(f"\r   -> Da upload {done}/{total_up} tep...", end="", flush=True)
        print()

    # 5. Tạo Git Tree mới (dựa trên base_tree_sha để giữ nguyên README.md và các file không đổi)
    tree_entries = []
    for rel, blob_sha in uploaded_shas.items():
        tree_entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob_sha})
    for rel in to_delete:
        tree_entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": None})

    st_nt, new_tree = _gh_api(
        "POST",
        f"{api_base}/git/trees",
        token=token,
        body={"base_tree": base_tree_sha, "tree": tree_entries},
    )
    if st_nt not in (200, 201) or not new_tree.get("sha"):
        raise RuntimeError(f"Tạo Git Tree mới thất bại (HTTP {st_nt}): {new_tree}")

    # 6. Tạo Commit mới & cập nhật HEAD nhánh main
    commit_msg = (message or "").strip() or (
        f"Cap nhat 2T Rainsound Studio v{APP_VERSION} ({len(to_upload)} tep thay doi, {len(to_delete)} tep xoa)"
    )
    st_nc, new_commit = _gh_api(
        "POST",
        f"{api_base}/git/commits",
        token=token,
        body={"message": commit_msg, "tree": new_tree["sha"], "parents": [head_sha]},
    )
    if st_nc not in (200, 201) or not new_commit.get("sha"):
        raise RuntimeError(f"Tạo Commit mới thất bại (HTTP {st_nc}): {new_commit}")

    new_sha = str(new_commit["sha"])
    st_upd, upd_ref = _gh_api(
        "PATCH",
        f"{api_base}/git/refs/heads/{urllib.parse.quote(branch, safe='')}",
        token=token,
        body={"sha": new_sha, "force": False},
    )
    if st_upd != 200:
        raise RuntimeError(f"Cập nhật nhánh '{branch}' thất bại (HTTP {st_upd}): {upd_ref}")

    elapsed = time.perf_counter() - t0

    # Lưu trạng thái đồng bộ chuẩn để nếu build EXE mới thì máy khách biết sẵn commit hiện tại
    sync_file_shas = {
        rel: sha for rel, (_p, sha, _sz) in local_files.items() if classify_repo_sync_path(rel) is not None
    }
    save_live_sync_state(
        BASE_DIR,
        {
            "commit_sha": new_sha,
            "short_sha": new_sha[:7],
            "commit_message": commit_msg,
            "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "synced_version": APP_VERSION,
            "file_shas": sync_file_shas,
        },
    )

    commit_url = f"https://github.com/{repo}/commit/{new_sha}"
    print("\n========================================================================")
    print(f"  PUSH THANH CONG LEN GITHUB TRONG {elapsed:.2f}s!")
    print(f"  Commit:   #{new_sha[:7]} -> {commit_url}")
    print(f"  Noi dung: {commit_msg}")
    print(f"  Thay doi: {len(to_upload)} tep upload | {len(to_delete)} tep xoa")
    print("  May khach se tu dong nhan thong bao & tai dung cac file vua sua!")
    print("========================================================================")
    return {
        "changed": True,
        "commit_sha": new_sha,
        "commit_url": commit_url,
        "uploaded": len(to_upload),
        "deleted": len(to_delete),
        "elapsed_sec": round(elapsed, 2),
    }


def main():
    parser = argparse.ArgumentParser(description="Push trực tiếp thư mục & file thay đổi lên GitHub (Hot-Sync)")
    parser.add_argument("-m", "--message", default="", help="Nội dung mô tả bản sửa / commit")
    parser.add_argument("--branch", default="main", help="Nhánh GitHub (mặc định: main)")
    parser.add_argument("--repo", default="", help="Kho GitHub dạng owner/repo")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ xem danh sách file thay đổi, chưa push")
    parser.add_argument("--allow-public", action="store_true", help="Cho phép push kể cả khi kho đang ở chế độ Public")
    args = parser.parse_args()

    sec = load_publisher_secret()
    repo = (args.repo or sec.get("github_repo") or "").strip().strip("/")
    token = (sec.get("publish_token") or "").strip()
    if not repo or not token:
        print("[LOI] Chua cau hinh repo/token tai config/github_publisher.secret.json")
        sys.exit(1)

    try:
        push_folder_to_github(
            repo=repo,
            token=token,
            branch=args.branch,
            message=args.message,
            dry_run=args.dry_run,
            allow_public=args.allow_public,
        )
    except Exception as e:
        print(f"[LOI] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
