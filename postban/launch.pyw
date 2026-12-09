"""پست‌بان با API محلی برای داشبورد وب: اول سرور کوچک محلی را بالا می‌آورد، بعد همان پنجره‌ی همیشگی."""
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
runpy.run_path(str(here / "postban.pyw"), run_name="__main__")
