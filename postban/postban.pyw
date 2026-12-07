"""پست‌بان: desktop agent. Closing the window hides it to the tray; it keeps syncing."""
import hashlib, json, os, queue, re, socket, sys, threading, time, tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
import pystray, requests
from PIL import Image, ImageDraw
from postir import track

CFG = Path(os.environ.get("APPDATA", Path.home())) / "postban.json"
EVERY = 2 * 3600  # keeps well inside the free KV write quota
ui, wake, jobs = queue.Queue(), threading.Event(), queue.Queue()

lock = socket.socket()
try:
    lock.bind(("127.0.0.1", 47613))  # one instance only
except OSError:
    sys.exit()
try:
    cfg = json.loads(CFG.read_text("utf-8"))
except (OSError, ValueError):
    cfg = {"url": "https://post-tracker.ezaccess14ea188.workers.dev", "secret": ""}

def row(code, name, status):
    ui.put((code, name, status, time.strftime("%H:%M")))

def check(code, name):
    row(code, name, "در حال استعلام…")
    try:
        data = track(code)
        row(code, name, data["events"][-1]["status"])
        return data
    except Exception as e:
        row(code, name, f"خطا: {e}")

def sync():
    if not cfg["secret"]:
        return ui.put("توکن بات را وارد و ذخیره کن (کد دستی بدون رمز هم کار می‌کند)")
    base, auth = cfg["url"].rstrip("/"), {"Authorization": "Bearer " + cfg["secret"]}
    try:
        r = requests.get(base + "/api/parcels", headers=auth, timeout=30)
        r.raise_for_status()
        parcels = [p for p in r.json() if p.get("carrier") != "tipax"]
        for p in parcels:
            data = check(p["code"], p.get("note", ""))
            if data:
                requests.post(f"{base}/api/postcache?code={p['code']}", json=data, headers=auth, timeout=30).raise_for_status()
        ui.put(f"آخرین همگام‌سازی {time.strftime('%H:%M')} — {len(parcels)} مرسوله‌ی پست")
    except Exception as e:
        ui.put(f"ارتباط با Worker ناموفق: {type(e).__name__} {getattr(getattr(e, 'response', None), 'status_code', '')}")

def loop():
    due = 0
    while True:
        while not jobs.empty():
            check(jobs.get(), "دستی")
        if wake.is_set() or time.time() >= due:
            wake.clear()
            sync()
            due = time.time() + EVERY
        wake.wait(2)

root = tk.Tk()
root.title("پست‌بان")
root.geometry("760x420")
top = ttk.Frame(root, padding=8)
top.pack(fill="x")
url, secret, code = tk.StringVar(value=cfg["url"]), tk.StringVar(value=cfg["secret"]), tk.StringVar()

def save():
    cfg.update(url=url.get().strip(), secret=secret.get().strip())
    if re.fullmatch(r"\d+:[\w-]{30,}", cfg["secret"]):  # bot token pasted: keep only the API key derived from it
        cfg["secret"] = hashlib.sha256((cfg["secret"] + "api").encode()).hexdigest()
        secret.set(cfg["secret"])
    if not cfg["url"].startswith("https://"):
        return messagebox.showerror("پست‌بان", "آدرس باید با https:// شروع شود")
    CFG.write_text(json.dumps(cfg), "utf-8")
    wake.set()

def manual():
    c = code.get().strip()
    if c.isdigit() and len(c) in (13, 14, 24):
        jobs.put(c)
    else:
        messagebox.showerror("پست‌بان", "کد پست ۱۳، ۱۴ یا ۲۴ رقم است")

for i, (label, var, text, cmd, hide) in enumerate((
        ("آدرس Worker", url, "", None, ""), ("توکن بات تلگرام", secret, "ذخیره", save, "•"), ("کد رهگیری", code, "استعلام", manual, ""))):
    ttk.Label(top, text=label).grid(row=i, column=2, sticky="e", pady=2)
    ttk.Entry(top, textvariable=var, show=hide, justify="left").grid(row=i, column=1, sticky="ew", padx=6)
    if cmd:
        ttk.Button(top, text=text, command=cmd).grid(row=i, column=0)
top.columnconfigure(1, weight=1)

table = ttk.Treeview(root, columns=("t", "s", "n", "c"), show="headings")
for col, title, width in (("t", "ساعت", 60), ("s", "وضعیت", 380), ("n", "صاحب", 100), ("c", "کد", 200)):
    table.heading(col, text=title)
    table.column(col, width=width, anchor="e")
table.pack(fill="both", expand=True, padx=8)
bar = ttk.Frame(root, padding=8)
bar.pack(fill="x")
info = ttk.Label(bar, text="آماده")
info.pack(side="right")
ttk.Button(bar, text="همگام‌سازی الان", command=wake.set).pack(side="left")

def drain():
    while not ui.empty():
        m = ui.get()
        if isinstance(m, str):
            info.config(text=m)
            continue
        c, name, status, at = m
        if table.exists(c):
            table.item(c, values=(at, status, name, c))
        else:
            table.insert("", "end", iid=c, values=(at, status, name, c))
    root.after(300, drain)

icon_img = Image.new("RGB", (64, 64), "#0b6b4f")
ImageDraw.Draw(icon_img).rectangle((12, 20, 52, 46), outline="white", width=4)
tray = pystray.Icon("postban", icon_img, "پست‌بان", pystray.Menu(
    pystray.MenuItem("باز کردن", lambda: root.after(0, root.deiconify), default=True),
    pystray.MenuItem("همگام‌سازی الان", lambda: wake.set()),
    pystray.MenuItem("خروج کامل", lambda: root.after(0, quit_app))))

def quit_app():
    tray.stop()
    root.destroy()

root.protocol("WM_DELETE_WINDOW", root.withdraw)  # X = hide to tray
tray.run_detached()
threading.Thread(target=loop, daemon=True).start()
drain()
root.mainloop()
