"""CoAgent for Windows. Run with the selected base pythonw.exe."""
import os
import sys
from pathlib import Path

app = Path(__file__).resolve().parent
sys.path.insert(0, str(app))
if (app / "deps").is_dir():
    sys.path.insert(1, str(app / "deps"))

from workbench.desktop.shell import launch

if __name__ == "__main__":
    if sys.argv[1:] == ["--check-install"]:
        for key in list(os.environ):
            if key.startswith(("WEBVIEW2_", "PYWEBVIEW_", "PYTHONNET_")):
                del os.environ[key]
        import mcp
        import win32com.shell.shell
        import web_chat
        from webview.guilib import initialize
        sys.exit(0 if initialize("edgechromium").renderer == "edgechromium" else 1)
    sys.exit(launch())
