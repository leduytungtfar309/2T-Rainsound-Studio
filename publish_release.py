"""
Công cụ đóng gói & phát hành tự động lên GitHub Releases cho 2T Rainsound Studio.
- Không cần cài git hay gh CLI: gọi trực tiếp GitHub Releases REST API bằng Python.
- Tự động tạo cả 2 gói:
    1) 2T_Rainsound_Update_v{VER}_Win64.zip     (~110 MB, bỏ qua bin/ffmpeg.exe cho máy đã cài -> update nhanh gấp 3x)
    2) 2T_Rainsound_Studio_v{VER}_Portable_Win64.zip (~307 MB, đầy đủ FFmpeg cho máy mới)
    3) SHA256SUMS.json                          (mã kiểm tra toàn vẹn tự động trên máy khách)
- Bảo mật tuyệt đối: publish_token (quyền ghi) CHỈ lưu tại config/github_publisher.secret.json trên máy dev
  và KHÔNG BAO GIỜ được đóng gói vào file gửi máy khách.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple


BASE_DIR = Path(__file__).resolve().parent
VERSION_FILE = BASE_DIR / "core" / "version.py"
SECRET_FILE = BASE_DIR / "config" / "github_publisher.secret.json"
CLIENT_UPDATE_CFG = BASE_DIR / "config" / "update_config.json"
DIST_DIR = BASE_DIR / "dist"
DIST_APP_DIR = DIST_DIR / "2T_Rainsound"


def read_app_version() -> str:
    text = VERSION_FILE.read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', text)
    return m.group(1).strip() if m else "3.4"


def write_app_version(new_version: str) -> str:
    clean = new_version.strip().lstrip("vV")
    text = VERSION_FILE.read_text(encoding="utf-8")
    updated, count = re.subn(
        r'(APP_VERSION\s*=\s*["\'])([^"\']+)(["\'])',
        rf"\g<1>{clean}\g<3>",
        text,
        count=1,
    )
    if count != 1:
        raise RuntimeError(f"Không thể cập nhật APP_VERSION trong {VERSION_FILE}")
    VERSION_FILE.write_text(updated, encoding="utf-8")
    return clean


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def build_release_archives(version: Optional[str] = None) -> Tuple[Path, Path, Path]:
    """
    Từ dist/2T_Rainsound/ tạo:
      - 2T_Rainsound_Update_v{ver}_Win64.zip      (gói nhẹ, bỏ qua bin/ffmpeg.exe & ffprobe.exe)
      - 2T_Rainsound_Studio_v{ver}_Portable_Win64.zip (gói đầy đủ cho máy mới)
      - SHA256SUMS.json
    """
    ver = (version or read_app_version()).strip().lstrip("vV")
    if not DIST_APP_DIR.is_dir() or not (DIST_APP_DIR / "2T_Rainsound.exe").is_file():
        raise FileNotFoundError(f"Chưa tìm thấy bản build tại {DIST_APP_DIR}. Hãy chạy build_exe.bat trước!")

    light_zip = DIST_DIR / f"2T_Rainsound_Update_v{ver}_Win64.zip"
    full_zip = DIST_DIR / f"2T_Rainsound_Studio_v{ver}_Portable_Win64.zip"
    sums_json = DIST_DIR / "SHA256SUMS.json"

    for old in (light_zip, full_zip, sums_json):
        if old.exists():
            old.unlink()

    all_files = sorted(p for p in DIST_APP_DIR.rglob("*") if p.is_file())
    # Bảo đảm tuyệt đối không bao giờ đóng gói secret token máy dev
    safe_files = [p for p in all_files if p.name.lower() != "github_publisher.secret.json"]

    print(f"[ZIP 1/2] Dang nen goi Update nhe (~110 MB, bo qua bin/ffmpeg.exe): {light_zip.name} ...")
    t0 = time.perf_counter()
    with zipfile.ZipFile(light_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in safe_files:
            rel = f.relative_to(DIST_APP_DIR)
            if rel.parts and rel.parts[0].lower() == "bin" and rel.name.lower() in ("ffmpeg.exe", "ffprobe.exe"):
                continue
            zf.write(f, arcname=str(rel))
    light_mb = light_zip.stat().st_size / (1024.0 * 1024.0)
    print(f"          [OK] {light_zip.name} = {light_mb:.2f} MB ({time.perf_counter() - t0:.1f}s)")

    print(f"[ZIP 2/2] Dang nen goi Full Portable (~307 MB, kem FFmpeg): {full_zip.name} ...")
    t1 = time.perf_counter()
    with zipfile.ZipFile(full_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in safe_files:
            rel = f.relative_to(DIST_APP_DIR)
            zf.write(f, arcname=str(rel))
    full_mb = full_zip.stat().st_size / (1024.0 * 1024.0)
    print(f"          [OK] {full_zip.name} = {full_mb:.2f} MB ({time.perf_counter() - t1:.1f}s)")

    manifest = {
        "version": ver,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "files": {
            light_zip.name: {
                "sha256": compute_sha256(light_zip),
                "size_bytes": light_zip.stat().st_size,
                "kind": "light_update",
            },
            full_zip.name: {
                "sha256": compute_sha256(full_zip),
                "size_bytes": full_zip.stat().st_size,
                "kind": "full_portable",
            },
        },
    }
    sums_json.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[SHA-256] Da tao file xac thuc toan ven: {sums_json.name}")
    return light_zip, full_zip, sums_json


def load_publisher_secret() -> Dict[str, str]:
    if SECRET_FILE.is_file():
        try:
            data = json.loads(SECRET_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v or "").strip() for k, v in data.items()}
        except Exception:
            pass
    return {}


def save_publisher_secret(repo: str, publish_token: str, client_readonly_token: str = "") -> None:
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "github_repo": repo.strip().strip("/"),
        "publish_token": publish_token.strip(),
        "client_readonly_token": client_readonly_token.strip(),
    }
    SECRET_FILE.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def sync_client_update_config(repo: str, client_readonly_token: str = "") -> None:
    """Cập nhật repo + token chỉ-đọc (nếu kho Private) vào config/update_config.json dành cho máy khách."""
    cfg = {
        "enabled": True,
        "github_repo": "",
        "github_token": "",
        "api_base_url": "https://api.github.com",
        "check_on_startup": True,
        "check_interval_minutes": 30,
        "prefer_light_patch": True,
        "skipped_version": "",
        "last_checked_at": "",
    }
    if CLIENT_UPDATE_CFG.is_file():
        try:
            raw = json.loads(CLIENT_UPDATE_CFG.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except Exception:
            pass
    cfg["github_repo"] = repo.strip().strip("/")
    cfg["github_token"] = client_readonly_token.strip()
    CLIENT_UPDATE_CFG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def _gh_request(
    method: str,
    url: str,
    token: str,
    json_body: Optional[dict] = None,
    timeout: float = 30.0,
) -> Tuple[int, dict]:
    headers = {
        "User-Agent": "2T-Rainsound-Publisher/1.0",
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data_bytes = None
    if json_body is not None:
        data_bytes = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(raw) if raw.strip() else {"message": e.reason}
        except Exception:
            err_json = {"message": raw or str(e.reason)}
        return e.code, err_json


def _upload_asset_streaming(upload_url_template: str, asset_path: Path, token: str) -> dict:
    """Upload file lớn (100–350 MB) lên GitHub Releases bằng streaming HTTP + hiển thị tiến độ MB/s."""
    base_upload = upload_url_template.split("{", 1)[0]
    url = f"{base_upload}?name={urllib.parse.quote(asset_path.name)}"
    size = asset_path.stat().st_size
    content_type = "application/json" if asset_path.suffix.lower() == ".json" else "application/zip"

    parsed = urllib.parse.urlparse(url)
    import http.client
    import ssl

    conn = http.client.HTTPSConnection(parsed.netloc, timeout=600, context=ssl.create_default_context())
    path_and_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    conn.putrequest("POST", path_and_query)
    conn.putheader("User-Agent", "2T-Rainsound-Publisher/1.0")
    conn.putheader("Accept", "application/vnd.github+json")
    conn.putheader("Authorization", f"Bearer {token}")
    conn.putheader("X-GitHub-Api-Version", "2022-11-28")
    conn.putheader("Content-Type", content_type)
    conn.putheader("Content-Length", str(size))
    conn.endheaders()

    sent = 0
    t0 = time.perf_counter()
    last_print = 0.0
    size_mb = size / (1024.0 * 1024.0)
    with open(asset_path, "rb") as f:
        while True:
            chunk = f.read(512 * 1024)
            if not chunk:
                break
            conn.send(chunk)
            sent += len(chunk)
            now = time.perf_counter()
            if now - last_print >= 0.5 or sent >= size:
                pct = (sent * 100.0 / size) if size else 100.0
                mbps = (sent / (1024.0 * 1024.0)) / max(0.05, now - t0)
                print(
                    f"\r    -> Upload {asset_path.name}: {pct:5.1f}% ({sent / (1024.0 * 1024.0):.1f}/{size_mb:.1f} MB • {mbps:.1f} MB/s)",
                    end="",
                    flush=True,
                )
                last_print = now
    print()

    resp = conn.getresponse()
    body = resp.read().decode("utf-8", errors="replace")
    conn.close()
    if resp.status not in (200, 201):
        raise RuntimeError(f"Upload {asset_path.name} thất bại HTTP {resp.status}: {body[:400]}")
    return json.loads(body) if body.strip() else {}


def ensure_github_repo(repo: str, token: str, create_private_if_missing: bool = False) -> None:
    status, data = _gh_request("GET", f"https://api.github.com/repos/{repo}", token=token)
    if status == 200:
        vis = "Private" if data.get("private") else "Public"
        print(f"[GitHub] Da ket noi kho: {repo} ({vis})")
        return
    if status == 404 and create_private_if_missing:
        repo_name = repo.split("/", 1)[1]
        st_c, data_c = _gh_request(
            "POST",
            "https://api.github.com/user/repos",
            token=token,
            json_body={
                "name": repo_name,
                "private": True,
                "description": "Kho phat hanh cap nhat noi bo 2T Rainsound Studio",
                "auto_init": True,
            },
        )
        if st_c in (200, 201):
            print(f"[GitHub] Da tu dong tao kho Private moi: {data_c.get('full_name', repo)}")
            return
        raise RuntimeError(f"Không thể tạo kho GitHub {repo} (HTTP {st_c}): {data_c.get('message')}")
    raise RuntimeError(f"Không thể truy cập kho GitHub {repo} (HTTP {status}): {data.get('message')}")


def publish_to_github_release(
    repo: str,
    token: str,
    version: str,
    notes: str,
    assets: List[Path],
    create_private_if_missing: bool = False,
) -> str:
    ensure_github_repo(repo, token, create_private_if_missing=create_private_if_missing)
    tag = f"v{version.lstrip('vV')}"
    rel_title = f"2T Rainsound Studio {tag}"

    # Kiểm tra nếu tag đã tồn tại thì cập nhật luôn (xóa asset cũ trùng tên rồi up lại)
    st, existing = _gh_request("GET", f"https://api.github.com/repos/{repo}/releases/tags/{tag}", token=token)
    if st == 200 and existing.get("id"):
        rel_id = existing["id"]
        print(f"[GitHub] Tag {tag} da ton tai -> dang cap nhat Release #{rel_id}...")
        st_u, rel = _gh_request(
            "PATCH",
            f"https://api.github.com/repos/{repo}/releases/{rel_id}",
            token=token,
            json_body={"name": rel_title, "body": notes, "draft": False, "prerelease": False},
        )
        if st_u != 200:
            raise RuntimeError(f"Không thể cập nhật Release {tag}: {rel}")
        old_names = {p.name for p in assets}
        for old_a in existing.get("assets", []):
            if old_a.get("name") in old_names and old_a.get("id"):
                _gh_request("DELETE", f"https://api.github.com/repos/{repo}/releases/assets/{old_a['id']}", token=token)
    else:
        print(f"[GitHub] Dang tao Release moi {tag} tren {repo}...")
        st_c, rel = _gh_request(
            "POST",
            f"https://api.github.com/repos/{repo}/releases",
            token=token,
            json_body={
                "tag_name": tag,
                "name": rel_title,
                "body": notes,
                "draft": False,
                "prerelease": False,
                "make_latest": "true",
            },
        )
        if st_c not in (200, 201):
            raise RuntimeError(f"Không thể tạo Release {tag} (HTTP {st_c}): {rel.get('message', rel)}")

    upload_tpl = rel["upload_url"]
    for asset_p in assets:
        _upload_asset_streaming(upload_tpl, asset_p, token=token)

    return str(rel.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}")


def main():
    parser = argparse.ArgumentParser(description="Đóng gói & phát hành 2T Rainsound Studio lên GitHub Releases")
    parser.add_argument("--archives-only", action="store_true", help="Chỉ tạo gói Update nhẹ + Full Portable + SHA256SUMS.json trong dist/")
    parser.add_argument("--version", default="", help="Đặt phiên bản mới (vd: 3.5 hoặc 3.4.1)")
    parser.add_argument("--notes", default="", help="Ghi chú thay đổi của bản phát hành")
    parser.add_argument("--repo", default="", help="Kho GitHub dạng owner/repo")
    parser.add_argument("--token", default="", help="GitHub Publish Token (Contents: Read & Write)")
    parser.add_argument("--client-token", default="", help="GitHub Read-Only Token cho máy khách (nếu kho Private)")
    parser.add_argument("--create-private", action="store_true", help="Tự tạo kho Private mới nếu chưa tồn tại")
    parser.add_argument("--skip-build", action="store_true", help="Bỏ qua bước chạy build_exe.bat (dùng dist hiện có)")
    parser.add_argument("--setup", action="store_true", help="Chỉ lưu cấu hình repo/token cho máy phát hành & máy khách")
    args = parser.parse_args()

    if args.archives_only:
        build_release_archives(args.version or read_app_version())
        return

    secret = load_publisher_secret()
    repo = (args.repo or secret.get("github_repo") or "").strip().strip("/")
    if "github.com/" in repo.lower():
        repo = repo.split("github.com/", 1)[1].strip("/").removesuffix(".git")
    pub_token = (args.token or os.environ.get("GITHUB_TOKEN", "") or secret.get("publish_token") or "").strip()
    client_token = (args.client_token or secret.get("client_readonly_token") or "").strip()

    if args.setup:
        if not repo:
            repo = input("Nhap kho GitHub (vd: ten-tk/2T-Rainsound-Studio): ").strip().strip("/")
        if not pub_token:
            pub_token = input("Nhap GitHub Publish Token (quyen Contents Read & Write): ").strip()
        if not client_token:
            client_token = input("Nhap Client Read-Only Token (bo trong neu dung kho Public): ").strip()
        save_publisher_secret(repo, pub_token, client_token)
        sync_client_update_config(repo, client_token)
        print(f"[OK] Da luu cau hinh phat hanh cho '{repo}' (token ghi duoc bao mat rieng, khong dong goi vao app).")
        return

    if not repo or not pub_token:
        print("[LOI] Chua co thong tin kho GitHub hoac Publish Token.")
        print("      Chay truoc: .venv\\Scripts\\python.exe publish_release.py --setup")
        sys.exit(1)

    save_publisher_secret(repo, pub_token, client_token)
    sync_client_update_config(repo, client_token)

    ver = write_app_version(args.version) if args.version else read_app_version()
    notes = args.notes.strip() or (
        f"Phiên bản 2T Rainsound Studio v{ver}\n"
        "- Tối ưu hiệu năng xuất song song Đa GPU & Đa Ổ đĩa.\n"
        "- Hỗ trợ tự động cập nhật gói nhẹ (~110 MB) giữ nguyên FFmpeg & dữ liệu máy khách."
    )

    if not args.skip_build:
        print(f"\n[BUILD] Dang dong goi phien ban v{ver} (build_exe.bat --no-pause)...")
        r = subprocess.run(["cmd", "/c", str(BASE_DIR / "build_exe.bat"), "--no-pause"], cwd=str(BASE_DIR))
        if r.returncode != 0:
            sys.exit(r.returncode)

    light_zip = DIST_DIR / f"2T_Rainsound_Update_v{ver}_Win64.zip"
    full_zip = DIST_DIR / f"2T_Rainsound_Studio_v{ver}_Portable_Win64.zip"
    sums_json = DIST_DIR / "SHA256SUMS.json"
    if not (light_zip.is_file() and full_zip.is_file() and sums_json.is_file()):
        light_zip, full_zip, sums_json = build_release_archives(ver)

    url = publish_to_github_release(
        repo=repo,
        token=pub_token,
        version=ver,
        notes=notes,
        assets=[light_zip, full_zip, sums_json],
        create_private_if_missing=args.create_private,
    )
    print("\n========================================================================")
    print(f"  PHAT HANH THANH CONG 2T RAINSOUND STUDIO v{ver} LEN GITHUB!")
    print(f"  Link Release: {url}")
    print("  May khach se tu dong nhan thong bao cap nhat khi mo app hoac sau <=30 phut.")
    print("========================================================================")


if __name__ == "__main__":
    main()
