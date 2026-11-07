"""Telegram bot for Iran Post tracking. Run every 30 min by .github/workflows/bot.yml.
State lives in data/state.json, which the workflow commits back."""
import json
import os
import time

import requests

from track import track

TOKEN = os.environ.get("TG", "")
ALLOWED = {int(x) for x in os.environ.get("ALLOWED_CHATS", "").split(",") if x}
STATE = "data/state.json"
CHECK_EVERY = 12 * 3600
DELIVERED = "تحویل گیرنده"
HELP = (
    "/add کد توضیح  ← ثبت مرسوله (مثلاً: /add 052640518000333720009111 آقای فلانی)\n"
    "/list  ← مرسوله‌های ثبت‌شده\n"
    "/del کد  ← حذف مرسوله\n"
    "/check  ← چک فوری (در اجرای بعدی، حداکثر ~۳۰ دقیقه)\n"
    "هر ۱۲ ساعت وضعیت‌ها چک می‌شه و فقط در صورت تغییر پیام می‌دم."
)


def api(method, **kw):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=kw, timeout=30)
    r.raise_for_status()
    return r.json()["result"]


def say(chat, text):
    api("sendMessage", chat_id=chat, text=text[:4000])


def norm(text):
    for i, (p, a) in enumerate(zip("۰۱۲۳۴۵۶۷۸۹", "٠١٢٣٤٥٦٧٨٩")):
        text = text.replace(p, str(i)).replace(a, str(i))
    return text.strip()


def parse(text):
    """'/add@bot 0526 note' -> ('add', '0526 note')"""
    cmd, _, rest = text.strip().partition(" ")
    return cmd.split("@")[0].lstrip("/").lower(), rest.strip()


def valid(code):
    return code.isdigit() and len(code) in (13, 14, 24)


def fmt(ev):
    return f"{ev['index']}) {ev['date']} {ev['time']}\n{ev['status']}"


def refresh(p):
    """Fetch the parcel, return events newer than p['last'] and update p."""
    new = sorted(
        (e for e in track(p["code"])["events"] if int(e["index"]) > p["last"]),
        key=lambda e: int(e["index"]),
    )
    if new:
        p["last"] = int(new[-1]["index"])
        p["done"] = DELIVERED in new[-1]["status"]
    p["fails"] = 0
    return new


def handle(st, chat, text):
    cmd, rest = parse(text)
    mine = [p for p in st["parcels"] if p["chat"] == chat]
    if cmd == "add":
        code, _, note = norm(rest).partition(" ")
        if not valid(code):
            return say(chat, "کد باید فقط عدد و ۱۳، ۱۴ یا ۲۴ رقم باشد.")
        if any(p["code"] == code for p in mine):
            return say(chat, "این کد قبلاً ثبت شده.")
        p = {"code": code, "note": note.strip(), "chat": chat, "last": 0, "fails": 0, "done": False}
        st["parcels"].append(p)
        try:
            new = refresh(p)
            tail = fmt(new[-1]) if new else "هنوز رویدادی ثبت نشده."
            say(chat, f"✅ ثبت شد: {code} {p['note']}\nآخرین وضعیت:\n{tail}")
        except Exception as e:
            say(chat, f"✅ ثبت شد ولی استعلام اولیه ناموفق بود ({e}). در چک بعدی دوباره تلاش می‌شه.")
    elif cmd == "list":
        say(chat, "\n".join(f"{'✅' if p['done'] else '⏳'} {p['code']} {p['note']}" for p in mine) or "چیزی ثبت نشده.")
    elif cmd == "del":
        code = norm(rest)
        before = len(st["parcels"])
        st["parcels"] = [p for p in st["parcels"] if not (p["chat"] == chat and p["code"] == code)]
        say(chat, "حذف شد." if len(st["parcels"]) < before else "این کد پیدا نشد.")
    elif cmd == "check":
        st["checked"] = 0
        say(chat, "چک در همین اجرا انجام می‌شه.")
    else:
        say(chat, HELP)


def check_all(st):
    for p in st["parcels"]:
        if p["done"]:
            continue
        try:
            new = refresh(p)
        except Exception as e:
            p["fails"] += 1
            if p["fails"] == 3:  # tell once, not every run
                say(p["chat"], f"⚠️ استعلام {p['code']} سه بار ناموفق بود ({e})")
            continue
        if new:
            end = "\n✅ تحویل شد؛ پیگیری متوقف شد." if p["done"] else ""
            say(p["chat"], f"📦 {p['code']} {p['note']}\n" + "\n\n".join(fmt(e) for e in new) + end)
    st["checked"] = time.time()


def save(st):
    os.makedirs("data", exist_ok=True)
    json.dump(st, open(STATE, "w"), ensure_ascii=False, indent=1)


def main():
    st = json.load(open(STATE)) if os.path.exists(STATE) else {"offset": 0, "checked": 0, "parcels": []}
    for u in api("getUpdates", offset=st["offset"], timeout=0):
        st["offset"] = u["update_id"] + 1
        m = u.get("message") or {}
        chat, text = m.get("chat", {}).get("id"), m.get("text", "")
        if chat in ALLOWED and text.startswith("/"):
            try:
                handle(st, chat, text)
            except Exception as e:
                say(chat, f"خطا: {e}")
    save(st)  # keep the offset even if the check below dies
    if time.time() - st["checked"] >= CHECK_EVERY:
        check_all(st)
        save(st)


if __name__ == "__main__":
    main()
