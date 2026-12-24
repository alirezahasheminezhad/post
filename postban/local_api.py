"""API محلی پست‌بان (127.0.0.1:47614): داشبورد وب از اینجا با آی‌پی خودِ تو از post.ir استعلام می‌گیرد.
فقط صفحه‌های محلی (file://) اجازه دارند صدا بزنند؛ سایت‌های اینترنتی رد می‌شوند."""
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import requests

PORT, H = 47614, 3600
APPDATA = Path(os.environ.get("APPDATA", Path.home()))
CFG, SCHED = APPDATA / "postban.json", APPDATA / "postban-sched.json"
state = {"busy": False, "phase": "", "done": 0, "total": 0, "skipped": 0, "last_sync": 0, "results": {}}
mu = threading.Lock()
try:
    sched = json.loads(SCHED.read_text("utf-8"))
except (OSError, ValueError):
    sched = {}

def cfg():
    try:
        return json.loads(CFG.read_text("utf-8"))
    except (OSError, ValueError):
        return {}

def interval(s, now):
    """چند ثانیه تا استعلام بعدیِ یک مرسوله: بعد از خطا پس‌رو (۲،۴،۸... ساعت تا ۲۴)، وگرنه هرچه مدتِ بی‌تغییری بیشتر، فاصله بیشتر."""
    if s.get("fails"):
        return min(24 * H, H * 2 ** s["fails"])
    quiet = now - s.get("chg", now)
    return 4 * H if quiet < 2 * 86400 else 8 * H if quiet < 7 * 86400 else 24 * H

def due(code, now):
    s = sched.get(code)
    return not s or now - s.get("ft" if s.get("fails") else "t", 0) >= interval(s, now)

def record(code, ok, events=None):
    now, s = time.time(), sched.setdefault(code, {})
    if ok:
        sig = json.dumps(events[-1:], sort_keys=True, ensure_ascii=False)
        if s.get("sig") != sig:
            s.update(sig=sig, chg=now)
        s.update(t=now, fails=0)
    else:
        s.update(ft=now, fails=s.get("fails", 0) + 1)
    try:
        SCHED.write_text(json.dumps(sched), "utf-8")
    except OSError:
        pass

def lookup(code):
    from postir import track  # lazy import
    c, res = cfg(), {"t": time.time()}
    try:
        data = track(code)
        record(code, True, data["events"])
        res.update(ok=True, events=data["events"], uploaded=False)
        if c.get("secret"):
            r = requests.post(c["url"].rstrip("/") + "/api/postcache", params={"code": code}, json=data,
                              headers={"Authorization": "Bearer " + c["secret"]}, timeout=30)
            r.raise_for_status()
            res["uploaded"] = True
    except Exception as e:
        record(code, False)
        res.update(ok=False, err=str(e)[:200])
    state["results"][code] = res
    state["done"] += 1

def active_post_codes():
    c = cfg()
    r = requests.get(c["url"].rstrip("/") + "/api/all", headers={"Authorization": "Bearer " + c["secret"]}, timeout=30)
    r.raise_for_status()
    return [p["code"] for p in r.json() if p.get("carrier") != "tipax" and not p.get("done")]

def work(codes, force):
    try:
        state.update(phase="گرفتن لیست از ربات…", done=0, total=0, skipped=0)
        if codes is None:
            codes = active_post_codes()
        now = time.time()
        todo = [c for c in codes if force or due(c, now)]
        state.update(total=len(todo), skipped=len(codes) - len(todo))
        for i, code in enumerate(todo, 1):
            state["phase"] = f"استعلام {i} از {len(todo)}"
            lookup(code)
        state["last_sync"] = time.time()
        state["phase"] = "تمام شد" if todo else "همه‌چیز تازه است؛ نیازی به استعلام نبود"
    except Exception as e:
        state["phase"] = "خطا: " + str(e)[:150]
    finally:
        state["busy"] = False

def start(codes=None, force=False):
    with mu:
        if state["busy"]:
            return "busy"
        if codes and len(codes) == 1 and time.time() - sched.get(codes[0], {}).get("t", 0) < 60:
            return "cooldown"
        state["busy"] = True
    threading.Thread(target=work, args=(codes, force), daemon=True).start()
    return "started"

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def head(self, code):
        self.send_response(code)
        for k, v in (("Access-Control-Allow-Origin", "*"), ("Access-Control-Allow-Headers", "content-type"),
                     ("Access-Control-Allow-Methods", "GET,POST,OPTIONS"), ("Access-Control-Allow-Private-Network", "true")):
            self.send_header(k, v)
    def send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.head(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def local(self):
        # the Host check blocks DNS rebinding (a web page pointing its own domain at 127.0.0.1)
        if self.headers.get("Origin") in (None, "null") and self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return True
        self.send(403, {"error": "forbidden"})
        return False
    def do_OPTIONS(self):
        if self.local():
            self.head(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
    def do_GET(self):
        if not self.local():
            return
        if self.path.startswith("/ping"):
            return self.send(200, {"ok": True, "v": 1, "has_secret": bool(cfg().get("secret"))})
        if self.path.startswith("/state"):
            return self.send(200, dict(state, now=time.time()))
        self.send(404, {"error": "not found"})
    def do_POST(self):
        if not self.local():
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.send(400, {"error": "bad json"})
        if self.path.startswith("/sync"):
            return self.send(200, {"status": start(None, bool(body.get("force")))})
        if self.path.startswith("/check"):
            code = str(body.get("code", "")).strip()
            if not (code.isdigit() and len(code) in (13, 14, 24)):
                return self.send(400, {"error": "کد پست ۱۳، ۱۴ یا ۲۴ رقم است"})
            return self.send(200, {"status": start([code], True)})
        self.send(404, {"error": "not found"})

def start_server():
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        return False  # another instance already serves it
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return True
