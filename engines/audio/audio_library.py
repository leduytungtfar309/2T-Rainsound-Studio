"""Audio asset library manager for user and bundled recordings."""
import json
import os
import re
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import soundfile as sf

CATEGORIES = ["rain", "wind", "thunder", "droplets", "ambience"]
SUPPORTED_EXTENSIONS = {".wav", ".flac", ".mp3", ".ogg", ".m4a"}
_INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


def _norm_path_key(path_like) -> str:
    try:
        return os.path.normcase(str(Path(path_like).resolve()))
    except Exception:
        return os.path.normcase(str(path_like))


@dataclass
class AudioAssetInfo:
    path: str
    name: str
    category: str
    duration_sec: float = 0.0
    sample_rate: int = 48000
    channels: int = 2

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AudioAssetInfo":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class AudioLibraryManager:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.assets_dir = base_dir / "assets"
        self.library_json = base_dir / "config" / "audio_library.json"
        self.assets: List[AudioAssetInfo] = []
        self.reload()

    def reload(self):
        loaded: List[AudioAssetInfo] = []
        if self.library_json.exists():
            try:
                raw = json.loads(self.library_json.read_text(encoding="utf-8"))
                for item in raw.get("assets", []):
                    info = AudioAssetInfo.from_dict(item)
                    if Path(info.path).exists():
                        loaded.append(info)
            except Exception:
                pass

        known_paths = {_norm_path_key(a.path) for a in loaded}
        for cat in CATEGORIES:
            cat_dir = self.assets_dir / cat
            cat_dir.mkdir(parents=True, exist_ok=True)
            for p in sorted(cat_dir.iterdir()):
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
                    rp_key = _norm_path_key(p)
                    if rp_key not in known_paths:
                        info = self.probe_audio_file(p, cat)
                        if info:
                            loaded.append(info)
                            known_paths.add(rp_key)

        self.assets = loaded
        self.save()

    def save(self):
        self.library_json.parent.mkdir(parents=True, exist_ok=True)
        payload = {"assets": [a.to_dict() for a in self.assets]}
        self.library_json.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def probe_audio_file(self, path: Path, category: str) -> Optional[AudioAssetInfo]:
        if not path.exists():
            return None
        try:
            info = sf.info(str(path))
            return AudioAssetInfo(
                path=str(path.resolve()),
                name=path.name,
                category=category,
                duration_sec=round(float(info.duration), 2),
                sample_rate=int(info.samplerate),
                channels=int(info.channels),
            )
        except Exception:
            # Fallback to ffprobe for m4a/mp3 if libsndfile doesn't decode directly
            try:
                cmd = [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "a:0",
                    "-show_entries",
                    "stream=sample_rate,channels,duration:format=duration",
                    "-of",
                    "json",
                    str(path),
                ]
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=8,
                    creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
                )
                data = json.loads(res.stdout or "{}")
                streams = data.get("streams", [{}])
                s0 = streams[0] if streams else {}
                dur = float(
                    s0.get("duration")
                    or data.get("format", {}).get("duration")
                    or 0.0
                )
                sr = int(s0.get("sample_rate") or 48000)
                ch = int(s0.get("channels") or 2)
                return AudioAssetInfo(
                    path=str(path.resolve()),
                    name=path.name,
                    category=category,
                    duration_sec=round(dur, 2),
                    sample_rate=sr,
                    channels=ch,
                )
            except Exception:
                return None

    def add_file(self, file_path: Path, category: str) -> Optional[AudioAssetInfo]:
        if category not in CATEGORIES:
            category = "rain"
        rp_key = _norm_path_key(file_path)
        for existing in self.assets:
            if _norm_path_key(existing.path) == rp_key:
                existing.category = category
                self.save()
                return existing
        info = self.probe_audio_file(file_path, category)
        if info:
            self.assets.append(info)
            self.save()
        return info

    def add_folder(self, folder_path: Path, category: str) -> int:
        count = 0
        if not folder_path.exists():
            return 0
        for p in sorted(folder_path.rglob("*")):
            if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
                if self.add_file(p, category):
                    count += 1
        return count

    def remove_asset(self, file_path: str):
        """Removes an asset from the library index without deleting the disk file."""
        target_key = _norm_path_key(file_path)
        self.assets = [a for a in self.assets if _norm_path_key(a.path) != target_key]
        self.save()

    def rename_asset(
        self, file_path: str, new_name: str
    ) -> Tuple[bool, str, Optional[AudioAssetInfo]]:
        """
        Renames an audio file on disk and updates the library index.
        Preserves the original audio extension if omitted by the user.
        Returns (success, message, updated_asset).
        """
        target_key = _norm_path_key(file_path)
        matched = [a for a in self.assets if _norm_path_key(a.path) == target_key]
        if not matched:
            return False, "Không tìm thấy file trong thư viện âm thanh.", None

        primary = matched[0]
        old_path = Path(primary.path)
        if not old_path.exists():
            return False, f"File không còn tồn tại trên ổ cứng:\n{old_path}", None

        raw_name = (new_name or "").strip()
        if not raw_name:
            return False, "Tên file không được để trống.", None

        if _INVALID_FILENAME_RE.search(raw_name):
            return (
                False,
                'Tên file không được chứa ký tự đặc biệt: \\ / : * ? " < > |',
                None,
            )

        orig_ext = old_path.suffix
        if orig_ext:
            if raw_name.lower().endswith(orig_ext.lower()):
                stem = raw_name[: -len(orig_ext)]
            else:
                stem = raw_name
            stem = stem.strip().rstrip(" .")
            if not stem:
                return False, "Vui lòng nhập tên hợp lệ trước phần mở rộng file.", None
            if stem.upper() in _WINDOWS_RESERVED_NAMES:
                return (
                    False,
                    f"Tên '{stem}' là tên hệ thống Windows, vui lòng chọn tên khác.",
                    None,
                )
            final_name = f"{stem}{orig_ext}"
        else:
            cleaned = raw_name.rstrip(" .")
            if not cleaned:
                return False, "Tên file không hợp lệ.", None
            if cleaned.upper() in _WINDOWS_RESERVED_NAMES:
                return (
                    False,
                    f"Tên '{cleaned}' là tên hệ thống Windows, vui lòng chọn tên khác.",
                    None,
                )
            final_name = cleaned

        if final_name == old_path.name:
            return True, "", primary

        new_path = old_path.parent / final_name
        is_case_only = final_name.lower() == old_path.name.lower()

        if not is_case_only:
            if new_path.exists():
                return (
                    False,
                    f"Đã tồn tại file tên '{final_name}' trong cùng thư mục:\n{old_path.parent}",
                    None,
                )
            new_key = _norm_path_key(new_path)
            for other in self.assets:
                if other not in matched and _norm_path_key(other.path) == new_key:
                    return (
                        False,
                        f"Tên file '{final_name}' bị trùng với một file khác trong thư viện.",
                        None,
                    )

        try:
            old_path.rename(new_path)
        except PermissionError:
            return (
                False,
                "Không thể đổi tên vì file đang được chương trình khác sử dụng hoặc không đủ quyền truy cập.",
                None,
            )
        except OSError as exc:
            return False, f"Không thể đổi tên file trên ổ cứng:\n{exc}", None

        new_full_path = str(new_path.parent.resolve() / final_name)
        for item in matched:
            item.path = new_full_path
            item.name = final_name
        self.save()
        return True, f"Đã đổi tên thành '{final_name}'.", primary

    def get_by_category(self, category: str) -> List[AudioAssetInfo]:
        return [a for a in self.assets if a.category == category and Path(a.path).exists()]
