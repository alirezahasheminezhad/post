"""پست‌بان با API محلی برای داشبورد. با --hidden پنجره باز نمی‌شود و فقط در سینی ویندوز می‌ماند."""
import os, runpy, sys
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
os.chdir(here)
try:
    import local_api
    local_api.start_server()
except Exception:
    pass  # the desktop app must start even if the helper can't
if "--hidden" in sys.argv:
    import tkinter as tk
    _main = tk.Tk.mainloop
    def _hidden(self, n=0):
        self.withdraw()
        return _main(self, n)
    tk.Tk.mainloop = _hidden
runpy.run_path(str(here / "postban.pyw"), run_name="__main__")
