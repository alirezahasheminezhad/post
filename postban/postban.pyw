"""پست‌بان: desktop agent. Closing the window hides it to the tray; it keeps syncing."""
import hashlib, json, logging, os, queue, re, socket, sys, threading, time, tkinter as tk
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tkinter import messagebox, ttk
import pystray, requests
from PIL import Image, ImageDraw
from postir import log, track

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

LOGFILE = CFG.with_name("postban.log")
parcels, live, errors = {}, {}, {}

class ToUI(logging.Handler):
    def emit(self, record):
        ui.put(("log", record.levelname, self.format(record)))

log.setLevel(logging.INFO)
for h in (RotatingFileHandler(LOGFILE, maxBytes=500_000, backupCount=2, encoding="utf-8"), ToUI()):
    h.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%m/%d %H:%M:%S"))
    log.addHandler(h)

def say(text):
    ui.put(("status", text))

def api(path, **kw):
    r = requests.request("POST" if "json" in kw else "GET", cfg["url"].rstrip("/") + path,
                         headers={"Authorization": "Bearer " + cfg["secret"]}, timeout=30, **kw)
    r.raise_for_status()
    return r

def check(code):
    errors[code] = "در حال استعلام…"
    ui.put(("draw",))
    try:
        live[code] = track(code)
        errors.pop(code, None)
    except Exception as e:
        errors[code] = str(e)
        log.error("%s | ناموفق: %s", code, e)
    ui.put(("draw",))
    return live.get(code) if code not in errors else None

def sync():
    if not cfg["secret"]:
        return say("توکن بات را در تنظیمات بالا وارد و ذخیره کن")
    try:
        say("در حال گرفتن لیست از ربات…")
        rows = api("/api/all").json()
        parcels.clear()
        parcels.update({p["code"]: p for p in rows})
        ui.put(("draw",))
        todo = [p["code"] for p in rows if p.get("carrier") != "tipax" and not p.get("done")]
        log.info("از ربات: %d مرسوله، %d مرسوله‌ی پستِ فعال", len(rows), len(todo))
        ok = 0
        for i, code in enumerate(todo, 1):
            say(f"استعلام {i} از {len(todo)}…")
            data = check(code)
            if data:
                try:  # one failed upload must not stop the remaining parcels
                    api(f"/api/postcache?code={code}", json=data)
                    log.info("%s | به ربات فرستاده شد", code)
                    ok += 1
                except requests.RequestException as e:
                    log.error("%s | ارسال به ربات ناموفق: %s", code, type(e).__name__)
        say(f"آخرین همگام‌سازی {time.strftime('%H:%M')} — موفق {ok} از {len(todo)}")
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", "")
        msg = "توکن بات اشتباه است" if status == 403 else f"ارتباط با Worker ناموفق ({type(e).__name__} {status})"
        log.error(msg)
        say(msg)

def loop():
    due = 0
    while True:
        while not jobs.empty():
            check(jobs.get())
        if wake.is_set() or time.time() >= due:
            wake.clear()
            sync()
            due = time.time() + EVERY
        wake.wait(2)

GREEN, FONT = "#0b6b4f", ("Segoe UI", 10)
root = tk.Tk()
root.title("پست‌بان")
root.geometry("920x560")
root.option_add("*Font", FONT)
st = ttk.Style()
st.theme_use("clam")
st.configure(".", font=FONT, background="#f4f6f5")
st.configure("Treeview", rowheight=30, background="white", fieldbackground="white")
st.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"), padding=6)
st.configure("TButton", padding=(12, 4))
st.map("Treeview", background=[("selected", GREEN)], foreground=[("selected", "white")])

head = tk.Frame(root, bg=GREEN, padx=14, pady=10)
head.pack(fill="x")
tk.Label(head, text="📦 پست‌بان", bg=GREEN, fg="white", font=("Segoe UI", 16, "bold")).pack(side="right")
stats = tk.Label(head, bg=GREEN, fg="white")
stats.pack(side="right", padx=24)
ttk.Button(head, text="همگام‌سازی الان", command=wake.set).pack(side="left")

top = ttk.Frame(root, padding=10)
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
        log.info("%s | در صف استعلام دستی", c)
    else:
        messagebox.showerror("پست‌بان", "کد پست ۱۳، ۱۴ یا ۲۴ رقم است")

for i, (label, var, text, cmd, hide) in enumerate((
        ("آدرس Worker", url, "", None, ""), ("توکن بات", secret, "ذخیره", save, "•"), ("استعلام دستی", code, "استعلام", manual, ""))):
    ttk.Label(top, text=label).grid(row=i, column=2, sticky="e", pady=2)
    ttk.Entry(top, textvariable=var, show=hide).grid(row=i, column=1, sticky="ew", padx=8)
    if cmd:
        ttk.Button(top, text=text, command=cmd).grid(row=i, column=0)
top.columnconfigure(1, weight=1)

info = ttk.Label(root, text="آماده", padding=(12, 6), anchor="e")
info.pack(side="bottom", fill="x")
tabs = ttk.Notebook(root)
tabs.pack(fill="both", expand=True, padx=10)
table = ttk.Treeview(tabs, columns=("at", "status", "carrier", "name", "code"), show="headings")
for col, title, width in (("at", "آخرین تغییر", 120), ("status", "وضعیت (دوبار کلیک: مراحل)", 330), ("carrier", "حامل", 60), ("name", "صاحب", 150), ("code", "کد رهگیری", 210)):
    table.heading(col, text=title)
    table.column(col, width=width, anchor="e")
table.tag_configure("done", foreground=GREEN)
table.tag_configure("error", foreground="#b3261e")
logbox = tk.Text(tabs, state="disabled", wrap="word", font=("Consolas", 10), relief="flat")
logbox.tag_configure("rtl", justify="right")
logbox.tag_configure("WARNING", foreground="#9a6700")
logbox.tag_configure("ERROR", foreground="#b3261e")
tabs.add(table, text="مرسوله‌ها")
tabs.add(logbox, text="گزارش کار (لاگ)")

def events_of(c):
    return (live.get(c) or {}).get("events") or parcels.get(c, {}).get("events") or []

def draw():
    selected = table.selection()
    table.delete(*table.get_children())
    codes = list(parcels) + [c for c in {**live, **errors} if c not in parcels]
    for c in sorted(codes, key=lambda c: bool(parcels.get(c, {}).get("done"))):
        p, ev = parcels.get(c, {}), events_of(c)
        last = ev[-1] if ev else {}
        status = errors.get(c) or last.get("status") or p.get("status") or "هنوز استعلام نشده"
        at = f"{last.get('date', '')} {last.get('time', '')}" if last else p.get("at", "")
        tag = "error" if c in errors else "done" if p.get("done") else ""
        table.insert("", "end", iid=c, tags=(tag,), values=(
            at, status, "تیپاکس" if p.get("carrier") == "tipax" else "پست", p.get("note", "دستی"), c))
    table.selection_set([c for c in selected if table.exists(c)])
    done = sum(bool(p.get("done")) for p in parcels.values())
    stats.config(text=f"فعال: {len(parcels) - done}   |   پایان‌یافته: {done}   |   خطا: {len(errors)}")

def details(_):
    if not table.selection():
        return
    c = table.selection()[0]
    win = tk.Toplevel(root)
    win.title(c)
    win.geometry("620x420")
    t = tk.Text(win, wrap="word", padx=12, pady=12)
    t.pack(fill="both", expand=True)
    lines = [f"{e.get('date', '')}  {e.get('time', '')}\n{e.get('status', '')}  {e.get('location', '')}" for e in reversed(events_of(c))]
    t.tag_configure("rtl", justify="right")
    t.insert("end", "\n\n".join(lines) or errors.get(c, "مرحله‌ای ثبت نشده"), "rtl")
    t.config(state="disabled")

table.bind("<Double-1>", details)

def drain():
    redraw = False
    while not ui.empty():
        kind, *args = ui.get()
        if kind == "status":
            info.config(text=args[0])
        elif kind == "draw":
            redraw = True
        else:
            logbox.config(state="normal")
            logbox.insert("end", args[1] + "\n", ("rtl", args[0]))
            if int(logbox.index("end").split(".")[0]) > 1000:
                logbox.delete("1.0", "200.0")
            logbox.see("end")
            logbox.config(state="disabled")
    if redraw:
        draw()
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
log.info("برنامه شروع شد | فایل لاگ: %s", LOGFILE)
drain()
root.mainloop()
