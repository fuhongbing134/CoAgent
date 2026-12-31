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
    with (package / "manifest.json").open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("清单过大")
    if hashlib.sha256(raw).hexdigest() != "__COAGENT_MANIFEST_SHA256__":
        raise ValueError("清单不匹配")
    doc = json.loads(raw)
    expected = doc["files"]
    if doc["format"] == 2:
        expected = {name: meta["sha256"] for name, meta in expected.items()}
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
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or name not in expected:
                    raise ValueError("程序文件不匹配")
                with path.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != expected[name]:
                        raise ValueError("程序文件不匹配")
                seen.add(name)

    check_tree(app)
    if seen != set(expected):
        raise ValueError("程序文件不完整")
    for key in list(os.environ):
        if key.startswith(("WEBVIEW2_", "PYWEBVIEW_", "PYTHONNET_")):
            del os.environ[key]
    sys.path.insert(0, str(app))
    if doc["format"] == 2:
        from workbench.desktop.embedded import activate, self_check
        from workbench.desktop.package_layout import validate
        if not activate():
            raise ValueError("安装环境不匹配")
        validate(doc["files"])
        if sys.argv[1:] == ["--check-package"]:
            self_check()
            return 0
    if len(sys.argv) != 1:
        raise ValueError("安装参数不受支持")
    from workbench.desktop.maintenance import manage
    return manage(package)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        if sys.argv[1:] == ["--check-package"]:
            sys.exit(1)
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, "无法核对安装文件或基础组件。请从可信来源重新获取完整的 Windows x64 安装包。", "CoAgent", 0x30)
        sys.exit(1)
