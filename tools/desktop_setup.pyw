"""Local package entry. Run only a trusted, independently verified build."""
import sys


def main():
    import hashlib
    import json
    import os
    from pathlib import Path
    import stat
    import subprocess

    package = Path(__file__).resolve().parent
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        return subprocess.call([sys.executable, "-I", "-B", "-X", "utf8", str(__file__)])
    raw = (package / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != "__COAGENT_MANIFEST_SHA256__":
        raise ValueError("清单不匹配")
    expected = json.loads(raw)["files"]
    app = package / "app"
    seen = set()

    def check_tree(folder):
        if folder.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("不支持链接")
        for path in folder.iterdir():
            info = path.lstat()
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("不支持链接")
            if stat.S_ISDIR(info.st_mode):
                check_tree(path)
            else:
                name = path.relative_to(app).as_posix()
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or name not in expected or
                        hashlib.sha256(path.read_bytes()).hexdigest() != expected[name]):
                    raise ValueError("程序文件不匹配")
                seen.add(name)

    check_tree(app)
    if seen != set(expected):
        raise ValueError("程序文件不完整")
    for key in list(os.environ):
        if key.startswith(("WEBVIEW2_", "PYWEBVIEW_", "PYTHONNET_")):
            del os.environ[key]
    sys.path.insert(0, str(app))
    from workbench.desktop.maintenance import manage
    return manage(package)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, "无法核对离线包或基础组件，请确认已完整解压并使用 Windows x64 Python 3.13、"
                  "pywin32 与原工作台依赖。请从可信来源重新获取完整包。", "CoAgent", 0x30)
        sys.exit(1)
