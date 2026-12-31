"""Build one offline x64 installer from pinned upstream archives, outside the source tree."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools import build_desktop as legacy
from workbench.desktop.package_layout import category, validate

VERSION = "0.4.21"
NOTICES_HASH = "9713ad4a067bb6dd4ae1df4ca9ae854c66e13601b93437aeeb4e460acab8b1f0"
LOCK_HASH = "0926a87dafef470cd4f432c430cce4ec461c5fa1d385edfc95990bda7be53530"
PYTHON = "python-3.13.7-embed-amd64.zip"
PTH = b"python313.zip\n.\n..\n../deps\n../deps/win32\n../deps/win32/lib\n../deps/pywin32_system32\n"


def _wheel_file(filename, name):
    parts = name.split("/")
    if parts[0].endswith(".dist-info"):
        return (parts[1].startswith(("METADATA", "LICENSE"))
                or parts[1] == "licenses" and parts[-1].startswith(("LICENSE", "COPYING", "AUTHORS")))
    if parts[0].endswith(".data") or any(s.lower() in {"tests", "test", "demos"} for s in parts):
        return False
    if filename.startswith("pywin32-") and not name.startswith(
            ("win32/", "win32com/", "win32comext/shell/", "pythoncom.py", "pywin32_system32/")):
        return False
    return (Path(name).suffix in {".py", ".dll", ".pyd", ".cfg", ".pem", ".js", ".json", ".h"}
            or parts[-1].lower() == "license.txt"
            or name.startswith("jsonschema_specifications/schemas/"))


# The standalone build uses PEP 562 for the five module properties, following
# pywebview #1872. Keep 6.2.1's existing getters, including warnings and lazy GUI.
_WEBVIEW_TAIL = b"""

_coagent_getters = {
    'OPEN_DIALOG': _get_OPEN_DIALOG,
    'FOLDER_DIALOG': _get_FOLDER_DIALOG,
    'SAVE_DIALOG': _get_SAVE_DIALOG,
    'DRAG_REGION_SELECTOR': _get_DRAG_REGION_SELECTOR,
    'screens': _get_screens,
}


def __getattr__(name):
    getter = _coagent_getters.get(name)
    if getter is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getter()


def __dir__():
    return sorted(globals().keys() | _coagent_getters.keys())
"""


def _webview_file(name, data):
    """Pin the two *outputs* as well as the upstream wheel in the input lock."""
    if name == "webview/__init__.py":
        data = data.replace(b"from proxy_tools import module_property\n",
                            b"# CoAgent standalone: native module attributes (see THIRD_PARTY_NOTICES.txt).\n")
        data = data.replace(b"@module_property\ndef ", b"def _get_") + _WEBVIEW_TAIL
        digest = "0bc65ecac3d1781cadeb8883f02519e27884de980d9e91de6ff0162b1deda665"
    elif name == "pywebview-6.2.1.dist-info/METADATA":
        data = data.replace(b"Requires-Dist: proxy_tools\n", b"")
        digest = "ab1b5943e6a6eba06937df3fb317fa7f664df63ef493a2f564715de85b83a19d"
    else:
        return data
    if legacy._digest(data) != digest:
        raise ValueError("独立版窗口组件适配结果与审核记录不符：" + name)
    return data


def dependencies(archives):
    raw = legacy._read(ROOT, "tools/standalone-lock.json").replace(b"\r\n", b"\n")
    if legacy._digest(raw) != LOCK_HASH:
        raise ValueError("独立版依赖清单与审核记录不符。")
    yield "runtime/components.json", raw
    for filename, expected in json.loads(raw).items():
        content = legacy._read(archives, filename)
        if legacy._digest(content) != expected:
            raise ValueError("原始依赖包不匹配：" + filename)
        with zipfile.ZipFile(BytesIO(content)) as archive:
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                name = entry.filename
                if filename == PYTHON:
                    yield "runtime/" + name, PTH if name == "python313._pth" else archive.read(entry)
                elif _wheel_file(filename, name):
                    yield "deps/" + name, _webview_file(name, archive.read(entry))


def contents(archives):
    name = "THIRD_PARTY_NOTICES.txt"
    notices = legacy._read(ROOT, name).replace(b"\r\n", b"\n")
    if hashlib.sha256(notices).hexdigest() != NOTICES_HASH:
        raise ValueError("随包声明与已核对原件不符")
    yield name, notices
    yield from dependencies(archives)
    for name in legacy.program_files():
        yield name, legacy._read(ROOT, name)


def _check_source(name, data):
    """Include deferred screens, adapters and dependencies without importing or writing caches."""
    if name.endswith((".py", ".pyw")):
        try:
            compile(data, name, "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as error:
            raise ValueError(f"程序文件无法编译：{name} 第 {getattr(error, 'lineno', '?')} 行") from error


def package(archives, payload, version=VERSION):
    files = {}
    with zipfile.ZipFile(payload, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as archive:
        for name, data in contents(archives):
            if name in files:
                raise ValueError("重复组件：" + name)
            _check_source(name, data)
            files[name] = dict(category=category(name), size=len(data), sha256=legacy._digest(data))
            archive.writestr("app/" + name, data)
        validate(files)
        raw = (json.dumps(dict(format=2, version=version, files=files), sort_keys=True) + "\n").encode()
        archive.writestr("manifest.json", raw)
        entry = legacy._read(ROOT, "tools/desktop_setup.pyw")
        if entry.count(legacy.STAMP) != 1:
            raise ValueError("安装入口缺少清单校验。")
        setup = entry.replace(legacy.STAMP, legacy._digest(raw).encode())
        _check_source("setup.pyw", setup)
        archive.writestr("setup.pyw", setup)
    return dict(version=version, files=len(files), bytes=sum(f["size"] for f in files.values()),
                manifest=legacy._digest(raw))


def _hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(archives, output):
    archives, output = (Path(os.path.abspath(path)) for path in (archives, output))
    legacy._folder(ROOT)
    legacy._folder(archives)
    parent = legacy._folder(output.parent)
    if output.suffix.lower() != ".exe" or os.path.lexists(output) or output.is_relative_to(ROOT):
        raise ValueError("请使用源码目录外尚不存在的 .exe 名称。")
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".standalone-") as tmp:
        temp = Path(tmp)
        payload = temp / "app.zip"
        summary = package(archives, payload)
        code = legacy._read(ROOT, "tools/StandaloneSetup.cs")
        if code.count(b"__PAYLOAD_SHA256__") != 1:
            raise ValueError("安装器缺少内容校验。")
        legacy._write(temp, "setup.cs", code.replace(b"__PAYLOAD_SHA256__", _hash(payload).upper().encode()))
        subprocess.run([str(compiler), "/target:winexe", "/nologo", "/platform:x64", "/codepage:65001",
                        "/r:System.IO.Compression.dll", "/r:System.Windows.Forms.dll", "/resource:app.zip,app.zip",
                        "/out:setup.exe", "/win32icon:" + str(ROOT / "workbench/desktop/coagent.ico"),
                        "setup.cs"], cwd=temp, check=True, env={**os.environ, "TMP": tmp, "TEMP": tmp})
        candidate = temp / "setup.exe"
        summary.update(bytes_exe=candidate.stat().st_size, sha256=_hash(candidate))
        if not os.path.samestat(parent, legacy._folder(output.parent)) or os.path.lexists(output):
            raise ValueError("输出位置已变化。")
        candidate.rename(output)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从已核对的本地原始依赖包生成 Windows x64 离线安装程序。")
    parser.add_argument("--archives", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    options = parser.parse_args()
    print(json.dumps(build(options.archives, options.output)))
