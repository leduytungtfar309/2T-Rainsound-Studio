"""Nguồn phiên bản duy nhất cho 2T Rainsound Studio (đồng bộ UI, EXE, ZIP & GitHub Releases)."""
import re
from typing import Tuple

APP_VERSION = "3.4"
APP_NAME = "2T Rainsound Studio"


def normalize_version(version_str: str) -> str:
    """Chuẩn hóa chuỗi phiên bản (ví dụ 'v3.4.1' -> '3.4.1')."""
    text = (version_str or "").strip()
    if text.lower().startswith("v"):
        text = text[1:].strip()
    return text or "0.0"


def parse_version(version_str: str) -> Tuple[int, ...]:
    """Tách phiên bản thành tuple số nguyên để so sánh chính xác (vd 'v3.4' == (3, 4, 0) < 'v3.4.1' == (3, 4, 1))."""
    cleaned = normalize_version(version_str)
    nums = [int(p) for p in re.findall(r"\d+", cleaned)]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_newer_version(remote_version: str, current_version: str = APP_VERSION) -> bool:
    """Trả về True nếu phiên bản trên GitHub mới hơn phiên bản hiện tại."""
    r = parse_version(remote_version)
    c = parse_version(current_version)
    max_len = max(len(r), len(c))
    r_pad = r + (0,) * (max_len - len(r))
    c_pad = c + (0,) * (max_len - len(c))
    return r_pad > c_pad
