"""CoAgent for Windows. Run with the selected base or private pythonw.exe."""
import os
from pathlib import Path
import sys

app = Path(__file__).resolve().parent
sys.path.insert(0, str(app))
if (app / "deps").is_dir():
    sys.path.insert(1, str(app / "deps"))

from workbench.desktop.embedded import activate, self_check

activate()

if __name__ == "__main__":
    if sys.argv[1:] == ["--check-install"]:
        for key in list(os.environ):
            if key.startswith(("WEBVIEW2_", "PYWEBVIEW_", "PYTHONNET_")):
                del os.environ[key]
        self_check()
        sys.exit(0)
    from workbench.desktop.shell import launch
    sys.exit(launch())
