"""Root entry point for 2T Rainsound Studio (hỗ trợ nạp nóng mã .py từ live_code/ ngay trong bản EXE)."""
import importlib.abc
import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path


_LIVE_TOP_PREFIXES = ("app", "core", "engines", "setup_assets")


class _LiveCodeMetaPathFinder(importlib.abc.MetaPathFinder):
    """
    Ưu tiên nạp các file .py được đồng bộ từ GitHub trong <BASE_DIR>/live_code/
    TRƯỚC bản đóng gói bên trong 2T_Rainsound.exe (PyInstaller FrozenImporter).
    Nhờ đó chỉ cần push file/folder .py lên GitHub (1–2s), máy khách tải đúng file thay đổi
    và chạy logic mới ngay lập tức mà không cần đóng gói lại file ZIP 300 MB.
    """

    def __init__(self, live_root: Path):
        self.live_root = live_root

    def find_spec(self, fullname: str, path=None, target=None):
        top = fullname.split(".", 1)[0]
        if top not in _LIVE_TOP_PREFIXES:
            return None
        parts = fullname.split(".")
        pkg_dir = self.live_root.joinpath(*parts)
        init_py = pkg_dir / "__init__.py"
        if init_py.is_file():
            loader = importlib.machinery.SourceFileLoader(fullname, str(init_py))
            return importlib.util.spec_from_file_location(
                fullname,
                str(init_py),
                loader=loader,
                submodule_search_locations=[str(pkg_dir)],
            )
        mod_py = self.live_root.joinpath(*parts[:-1], f"{parts[-1]}.py")
        if mod_py.is_file():
            loader = importlib.machinery.SourceFileLoader(fullname, str(mod_py))
            return importlib.util.spec_from_file_location(fullname, str(mod_py), loader=loader)
        return None


def _install_live_code_override():
    if not getattr(sys, "frozen", False):
        return None
    if "--no-live-code" in sys.argv:
        return None
    base_dir = Path(sys.executable).resolve().parent
    live_root = base_dir / "live_code"
    if not live_root.is_dir():
        return None
    if str(live_root) not in sys.path:
        sys.path.insert(0, str(live_root))
    finder = _LiveCodeMetaPathFinder(live_root)
    sys.meta_path.insert(0, finder)
    os.environ["2T_LIVE_CODE_ACTIVE"] = "1"
    return finder


_LIVE_FINDER = _install_live_code_override()

try:
    from app.main import main
except Exception as _live_err:
    if _LIVE_FINDER is not None:
        # Tự hồi phục an toàn về bản gốc trong EXE nếu file hot-patch có lỗi cú pháp
        try:
            if _LIVE_FINDER in sys.meta_path:
                sys.meta_path.remove(_LIVE_FINDER)
            for _k in list(sys.modules.keys()):
                if _k.split(".", 1)[0] in _LIVE_TOP_PREFIXES:
                    sys.modules.pop(_k, None)
            _log_dir = Path(sys.executable).resolve().parent / "temp"
            _log_dir.mkdir(parents=True, exist_ok=True)
            (_log_dir / "_live_code_fallback.log").write_text(
                f"Live code import fallback triggered: {_live_err!r}\n", encoding="utf-8"
            )
            os.environ["2T_LIVE_CODE_ACTIVE"] = "0"
        except Exception:
            pass
        from app.main import main
    else:
        raise


if __name__ == "__main__":
    main()
