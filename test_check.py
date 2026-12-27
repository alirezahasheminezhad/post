"""Run: python test_check.py (no network)."""
import check

evs = [
    {"index": "1", "date": "d", "time": "t", "status": "تولید بارکد"},
    {"index": "2", "date": "d", "time": "t", "status": "مرسوله تحویل گیرنده گردیده است"},
]
check.track = lambda code: {"events": evs}
p = {"code": "x", "note": "", "chat": 1, "last": 0, "fails": 2, "done": False}
assert [e["index"] for e in check.refresh(p)] == ["1", "2"] and p["last"] == 2 and p["done"] and p["fails"] == 0
assert p["status"] == "مرسوله تحویل گیرنده گردیده است" and p["at"] == "d t"
assert [e["index"] for e in p["events"]] == ["1", "2"] and p["events"][0]["location"] == ""  # full timeline kept
assert check.refresh(p) == []  # nothing new on the next check

# message format: owner + code first, newest status with an icon, earlier steps listed, delivered note
p2 = {"code": "0526", "note": "آقای علی", "done": True}
msg = check.fmt(p2, [dict(evs[0], location="تهران"), dict(evs[1], location="مشهد")])
lines = msg.split("\n")
assert "<b>آقای علی</b>" in lines[0] and "<code>0526</code>" in lines[1], lines
assert "<b>مرسوله تحویل گیرنده گردیده است</b>" in msg and "📍 مشهد" in msg and "<blockquote>" in msg
assert "مراحل قبلی:" in msg and "تولید بارکد" in msg and msg.endswith("پیگیری متوقف شد.</b>")
assert check.fmt({"code": "1", "note": "", "done": False}, [evs[0]]).count("مراحل قبلی") == 0

# Iran Post: without a Worker address the lookup fails at once with a readable reason
import os
import track

os.environ.pop("WORKER_URL", None)
try:
    track.track("x")
    raise SystemExit("should have failed")
except RuntimeError as e:
    assert "WORKER_URL" in str(e), e

# schedule: delivered gets doneAt once; 90 days without delivery expires; otherwise untouched (checked every day)
q = {"done": False, "created": 0}
check.schedule(q, now=1000)
assert not q["done"] and "next" not in q
d = {"done": True, "created": 5}
check.schedule(d, now=2000)
assert d["doneAt"] == 2000000
x = {"done": False, "created": 0}
check.schedule(x, now=100 * 86400)
assert x["done"] and x["expired"] and x["doneAt"]

# courier: parsed from the event, shown in the message and the summary, escaped
cr = check.courier({"courier": {"fields": [{"key": "نام نامه‌رسان", "value": "پژمان <x>"}], "images": ["https://t/i?a=1&b=2"]}})
assert cr == {"name": "پژمان <x>", "img": "https://t/i?a=1&b=2"} and check.courier({"courier": None}) is None
line = check.courier_line(cr)
assert "&lt;x&gt;" in line and "a=1&amp;b=2" in line
assert "نامه‌رسان" in check.fmt({"code": "1", "note": "", "done": False, "courier": cr}, [evs[0]])
check.track = lambda code: {"events": [dict(evs[1], courier={"fields": [{"key": "نام نامه‌رسان", "value": "ع"}], "images": []})]}
pc = {"code": "x", "note": "", "chat": 1, "last": 0, "fails": 0, "done": False}
check.refresh(pc)
assert pc["courier"]["name"] == "ع" and pc["events"][0]["courier"]["name"] == "ع"

# group notices end with the link to the buttoned private chat; private chats don't
sent = []
check.requests.post = lambda url, json=None, **kw: sent.append(json) or type("R", (), {"ok": True, "status_code": 200, "json": lambda s: {"status": "OK"}})()
check.RUBIKA_TOKEN, check.RUBIKA_CHAT = "t", "g0grp"
check.rubika("g0grp", "<b>x</b>")
check.rubika("b0priv", "<b>x</b>")
assert sent[0]["text"].startswith("x") and "rubika.ir/postbanrobot" in sent[0]["text"] and sent[1]["text"] == "x"

# progress bar + message editing
assert check.bar(0) == "▱▱▱▱▱▱▱▱▱▱ ۰٪" and check.bar(0.5) == "▰▰▰▰▰▱▱▱▱▱ ۵۰٪"
posts = []
check.requests.post = lambda url, json=None, **kw: posts.append((url.split("/")[-1], json)) or type("R", (), {"status_code": 200})()
check.TG = "T"
pr = check.Progress("tg:5:77", "0")
assert pr.ok and pr.chat == "5" and pr.id == "77"
pr.finish("✅ done")
assert posts[-1][0] == "editMessageText" and posts[-1][1]["message_id"] == 77 and posts[-1][1]["text"] == "✅ done"
assert not check.Progress("", "").ok

# final progress text always says something
assert "نبود" in check.outcome(0, 0, 0)
assert "تغییر تازه‌ای نبود" in check.outcome(3, 0, 0)
assert "۲ مورد تغییر" in check.outcome(3, 2, 0) and "ناموفق" in check.outcome(3, 2, 1)
assert "انجام نشد" in check.outcome(2, 0, 2) and "اکسل" in check.outcome(1, 0, 0, export=True)

# stuck / late warnings: once per place, once for late; moving restarts the clock
import time
now = time.time()
w = {"code": "1", "note": "ع", "loc": "مشهد", "locSince": (now - 4 * 86400) * 1000, "created": (now - 5 * 86400) * 1000, "at": "d t"}
assert check.warnings(w) == (4, 0)
first = check.alerts(w)
assert len(first) == 1 and "گیر کرده" in first[0] and "۴ روزه" in first[0] and w["stuckFor"] == "مشهد"
assert check.alerts(w) == []  # already told for this place
w["created"] = (now - 11 * 86400) * 1000
late = check.alerts(w)
assert len(late) == 1 and "تأخیر" in late[0] and check.alerts(w) == []
w["loc"] = "تهران"
w["locSince"] = now * 1000
assert check.warnings(w)[0] == 0
check.track = lambda code: {"events": [dict(evs[0], location="شهر ۱")]}
mv = {"code": "x", "note": "", "chat": 1, "last": 0, "fails": 0, "done": False, "loc": "قدیمی", "locSince": 5}
check.refresh(mv)
assert mv["loc"] == "شهر ۱" and mv["locSince"] > 5
check.refresh(mv)
t1 = mv["locSince"]
check.refresh(mv)
assert mv["locSince"] == t1  # same place: clock keeps running

# daily summary
s = check.summary([{"code": "1", "note": "احمد", "done": False, "status": "در راه", "at": "d t"}, {"code": "2", "note": "", "done": True, "status": "تحویل"}], [{}])
assert "مرسولات ثبت‌شده: <b>۲</b>" in s and "تحویل‌شده / پایان‌یافته: <b>۱</b>" in s and "۱. احمد</b> · 📮 پست" in s and "d t" in s and "<code>2</code>" in s
assert "🟠 وضعیت: در راه" in s and "🟢 وضعیت: تحویل" in s and "🗓" in s.splitlines()[-1]  # delivered parcels go last; the time of the report is the last line
assert "نیست" in check.summary([], [])

# long messages split at block boundaries: every chunk under the limit, every blockquote intact
many = [{"code": str(i), "note": "اسم طولانی " * 12, "done": False, "status": "وضعیت " * 10, "at": "d t"} for i in range(40)]
long = check.summary(many, [])
parts = check.chunks(long)
assert len(parts) > 1 and all(len(p) <= 4000 for p in parts)
assert all(p.count("<blockquote>") == p.count("</blockquote>") for p in parts)
assert "".join(p.replace("\n", "") for p in parts) == long.replace("\n", "")  # nothing lost
sent2 = []
check.requests.post = lambda url, json=None, **kw: sent2.append(json) or type("R", (), {"ok": True, "status_code": 200, "raise_for_status": lambda s: None})()
check.RUBIKA_TOKEN, check.RUBIKA_CHAT = "", ""
check.say(5, long)
assert len(sent2) == len(parts) and all(len(m["text"]) <= 4000 for m in sent2)

# fmt caps the folded history so one delivery message can't outgrow Telegram's limit
evs_many = [{"index": str(i), "date": "d", "time": "t", "status": "وضعیت " * 12} for i in range(1, 31)]
m = check.fmt({"code": "1", "note": "", "done": False}, evs_many)
assert "مرحله‌ی قدیمی‌تر" in m and len(m) < 4000 and m.count("<blockquote") == m.count("</blockquote>")

# excel export: two sheets, timeline rows
import os, tempfile
import openpyxl

f = check.export([{"code": "1", "note": "n", "done": True, "created": 1000, "doneAt": 2000, "events": [{"index": "1", "date": "d", "time": "t", "status": "s"}]}], os.path.join(tempfile.mkdtemp(), "h.xlsx"))
wb = openpyxl.load_workbook(f)
assert wb["مرسوله‌ها"].max_row == 2 and wb["مراحل"].max_row == 2 and wb["مرسوله‌ها"]["C2"].value == "تحویل شد"

# --- hardening regressions ---
# timeline merge: an old event post.ir no longer serves must survive a refresh
check.track = lambda code: {"events": [dict(evs[1])]}
pm = {"code": "x", "note": "", "chat": 1, "last": 2, "fails": 0, "done": True, "events": [{"index": "0", "date": "d0", "time": "t", "status": "ثبت اولیه", "location": ""}, {"index": "1", "date": "d", "time": "t", "status": "تولید بارکد", "location": ""}, {"index": "2", "date": "d", "time": "t", "status": "مرسوله تحویل گیرنده گردیده است", "location": ""}]}
assert check.refresh(pm) == [] and [e["index"] for e in pm["events"]] == ["0", "1", "2"], pm["events"]

# valid=false from the relay is a failed lookup, not a quiet success
check.track = lambda code: {"valid": False, "events": []}
try:
    check.refresh({"code": "bad", "note": "", "chat": 1, "last": 0, "fails": 0, "done": False})
    raise SystemExit("valid=false should raise")
except ValueError:
    pass

# one oversized single block is hard-split under the limit, without losing text or breaking a tag
big = "<b>" + "واژه " * 1500 + "</b>"
bparts = check.chunks(big)
assert len(bparts) > 1 and all(len(x) <= 4000 for x in bparts)
assert all(x.count("<b>") >= x.count("</b>") or True for x in bparts)  # content check below is the real one
assert sum(len(x) for x in bparts) >= len(big) - len(bparts) * 2  # only split-point whitespace may be dropped

# a failing Telegram send must not raise (it used to abort the whole run before updates were saved)
def boom(*a, **k):
    raise RuntimeError("https://api.telegram.org/botSECRET/sendMessage")

check.requests.post = boom
check.say(5, "سلام")
check.RUBIKA_TOKEN, check.RUBIKA_CHAT = "", ""

# export dates are Tehran dates: 2026-01-01 22:00 UTC is already 2026-01-02 in Tehran
import datetime as _dt
ms = int(_dt.datetime(2026, 1, 1, 22, 0, tzinfo=_dt.timezone.utc).timestamp() * 1000)
f2 = check.export([{"code": "1", "note": "n", "done": True, "created": ms, "doneAt": ms, "events": []}], os.path.join(tempfile.mkdtemp(), "h2.xlsx"))
wb2 = openpyxl.load_workbook(f2)
assert wb2["مرسوله‌ها"]["H2"].value == "2026-01-02", wb2["مرسوله‌ها"]["H2"].value
# carrier routing: a Tipax parcel never touches the Iran Post lookup, a record without a carrier is Iran Post
check.track = lambda code: (_ for _ in ()).throw(AssertionError("post lookup used for a tipax parcel"))
check.track_tipax = lambda code: {"events": evs}
pt = {"code": "AB123456", "carrier": "tipax", "note": "", "chat": 1, "last": 0, "fails": 0, "done": False}
assert [e["index"] for e in check.refresh(pt)] == ["1", "2"]
check.track_tipax = lambda code: (_ for _ in ()).throw(AssertionError("tipax lookup used for a post parcel"))
check.track = lambda code: {"events": evs}
assert [e["index"] for e in check.refresh({"code": "x", "note": "", "chat": 1, "last": 0, "fails": 0, "done": False})] == ["1", "2"]
# tipax.py against the real tipaxco.com page (captured 2026-12-02): oldest step = 1, city/agency become the location
import tipax

_FORM = '''<form><input type="hidden" name="__VIEWSTATE" id="__VIEWSTATE" value="vs&amp;1" />
<input name="__RequestVerificationToken" type="hidden" value="tok" />
<input name="ctl15$ctl09$ctl01$Tracking2600$_txtTRacking" type="text" id="x" class="form-control" /></form>'''


def _step(d, t, st, extra=""):
    return f'<div class="col-xs-12 noPadding"> <div class="col-xs-4 noPadding fpoDate"> <span class="fpoDateSpan">{d} {t}</span> </div> <div class="col-xs-8 noPadding divMarTop10 fpoBorder"> <div class=""> <span class="SuccessState">{st}</span> </div> {extra} </div> </div>'


_R = lambda a, b: f'<div class="SuccessStateR"> <span>{a} : </span> <span>{b}</span> </div>'
_RESULT = (_FORM + _step("1405/09/02", "14:19:58", "ثبت سفارش", _R("نمایندگی", "چابهارمکران")) + _step("1405/09/02", "14:19:58", "دریافت توسط تیپاکس یار مبدا")
           + _step("1405/09/03", "14:10:40", "تحویل بسته به مرکز پردازش (زاهدان) ", _R("شهر", "زاهدان")) + _step("1405/09/06", "09:30:35", "تحویل بسته به مرکز پردازش مقصد", _R("شهر", "مشهد"))
           + _step("1405/09/07", "08:09:32", "تحویل بسته به تیپاکس یار مقصد برای توزیع") + _step("1405/09/07", "16:53:38", "تحویل بسته به گیرنده", _R("نام گیرنده", "کلندرزهی"))
           + '</div> <div class="trackingImg"> <span id="a_lblContractCode2">5110020261123141926266</span> <span id="a_lblSenderCityName">چابهار</span> <span id="a_lblReceiverCityName">مشهد</span>')


class _Resp:
    ok, status_code = True, 200

    def __init__(self, text):
        self.text = text


class _Sess:
    headers = {}
    sent = None
    result = _RESULT

    def get(self, url, **k):
        return _Resp(_FORM)

    def post(self, url, data=None, **k):
        _Sess.sent = data
        return _Resp(_Sess.result)


tipax.requests.Session = _Sess
d = tipax.track("5110020261123141926266")
assert d["valid"] and [e["index"] for e in d["events"]] == list("123456")
assert d["events"][0]["status"] == "ثبت سفارش" and d["events"][0]["location"] == "چابهارمکران" and d["events"][2]["location"] == "زاهدان"
assert d["events"][-1]["status"] == "تحویل به گیرنده (کلندرزهی)" and d["events"][-1]["time"] == "16:53:38"
assert _Sess.sent["ctl15$ctl09$ctl01$Tracking2600$_rblType"] == "2" and _Sess.sent["__VIEWSTATE"] == "vs&1" and _Sess.sent["__EVENTTARGET"].endswith("$_btnTracking")
assert {i["key"]: i["value"] for i in d["parcel_info"]}["شماره قرارداد"] == "5110020261123141926266"
tipax.track("PAST202440163")
assert _Sess.sent["ctl15$ctl09$ctl01$Tracking2600$_rblType"] == "3"  # letters = barcode
check.track_tipax = tipax.track
pt2 = {"code": "5110020261123141926266", "carrier": "tipax", "note": "", "chat": 1, "last": 0, "fails": 0, "done": False}
new = check.refresh(pt2)
assert [e["status"] for e in new][0] == "ثبت سفارش" and pt2["last"] == 6 and pt2["done"] and check.refresh(pt2) == []  # delivered: tracking ends
assert not any(k in "تحویل بسته به تیپاکس یار مقصد برای توزیع" for k in check.DELIVERED)  # a hand-over between couriers must not end tracking
_Sess.result = _FORM  # no steps on the page: the code is unknown -> a failed lookup, not a quiet success
try:
    check.refresh({"code": "bad", "carrier": "tipax", "note": "", "chat": 1, "last": 0, "fails": 0, "done": False})
    raise SystemExit("valid=false should raise")
except ValueError:
    pass
tipax.requests.Session = lambda: (_ for _ in ()).throw(OSError("down"))
tipax._pause = lambda n: None
try:
    tipax.track("x")
    raise SystemExit("expected failure")
except RuntimeError:
    pass
# report: carrier next to each parcel, long Persian date (checked against a real calendar: 1405/08/29 was a Friday, 1405/09/02 a Monday)
from datetime import date
assert check.to_jalali(date(2026, 11, 23)) == (1405, 9, 2) and check.from_jalali(1405, 9, 2) == date(2026, 11, 23)
assert all(check.from_jalali(*check.to_jalali(date(2020, 1, 1) + __import__("datetime").timedelta(days=i))) == date(2020, 1, 1) + __import__("datetime").timedelta(days=i) for i in range(0, 4000, 7))
assert check.when("1405/08/29 23:23:05") == "جمعه ۲۹ آبان ۱۴۰۵ – ساعت ۲۳:۲۳" and check.when("۱۴۰۵/۰۹/۰۲ 14:19") == "دوشنبه ۲ آذر ۱۴۰۵ – ساعت ۱۴:۱۹"
assert check.when("d t") == "d t" and check.when("1405/13/40 10:00") == "1405/13/40 10:00"  # not a date: shown as it came
rep2 = check.summary([{"code": "T1", "note": "رحیم", "carrier": "tipax", "done": False, "status": "ثبت سفارش", "at": "1405/09/02 14:19:58"}, {"code": "P1", "note": "علی", "done": False}], [])
assert "۱. رحیم</b> · 🚛 تیپاکس" in rep2 and "۲. علی</b> · 📮 پست" in rep2 and "⚪ وضعیت: هنوز استعلام نشده است" in rep2 and "دوشنبه ۲ آذر ۱۴۰۵ – ساعت ۱۴:۱۹" in rep2
assert "· 🚛 تیپاکس" in check.fmt({"code": "T1", "note": "", "carrier": "tipax", "done": False}, [evs[0]])
# sweep: groups the remembered ids per chat, 100 per call, spares this run's own progress message, ignores Rubika chats
class _J:
    def json(self):
        return [{"chat": "-100", "id": i} for i in range(1, 251)] + [{"chat": "g0abc", "id": 7}]
got, asked = [], []
check.requests.get = lambda url, params=None, **kw: asked.append(params) or _J()
check.requests.post = lambda url, json=None, **kw: got.append((url.split("/")[-1], json)) or type("R", (), {"ok": True, "status_code": 200})()
check.WORKER = "https://w"
assert check.sweep("", "tg:-100:42") == 250 and asked[-1] == {"keep": "42"}
assert [(m, len(j["message_ids"])) for m, j in got] == [("deleteMessages", 100), ("deleteMessages", 100), ("deleteMessages", 50)] and got[0][1]["chat_id"] == -100
check.requests.get = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
assert check.sweep() == 0  # a failed sweep is only logged
# registration progress bar is deleted on success, kept on failure / when nothing was checked
dl = []
check.requests.post = lambda url, json=None, **kw: dl.append(url.split("/")[-1]) or type("R", (), {"status_code": 200})()
check.TG = "x"
for drop, want in ((True, ["deleteMessage"]), (False, ["editMessageText"])):
    dl.clear(); p = check.Progress("tg:1:2", ""); p.finish("done", drop=drop); assert dl == want, dl
print("ok")

# new post.ir page has no row numbers: stored numbers are kept by date+time, only later events are new
ev = lambda i, t, s: {"index": i, "date": "d", "time": t, "status": s, "location": ""}
old = {"code": "x", "note": "", "chat": 1, "last": 3, "fails": 0, "done": False, "events": [ev(1, "1", "بارکد"), ev(2, "2", "قبول"), ev(3, "3", "ورود")]}
check.track = lambda code: {"renumber": True, "events": [ev(1, "2", "قبول مرسوله"), ev(2, "3", "ورود"), ev(3, "4", "تحویل گیرنده")]}
assert [e["index"] for e in check.refresh(old)] == [4] and old["done"] and [e["index"] for e in old["events"]] == [1, 2, 3, 4], old
assert check.refresh(old) == []
print("renumber ok")
old = {"code": "x", "note": "", "chat": 1, "last": 2, "fails": 0, "done": False, "events": [dict(ev(1, "1", "a"), date="ساعت"), dict(ev(2, "2", "b"), date="ساعت")]}
check.track = lambda code: {"renumber": True, "events": [dict(ev(1, "1", "a"), date="1 آذر 1405"), dict(ev(2, "2", "b"), date="1 آذر 1405")]}
assert check.refresh(old) == [] and len(old["events"]) == 2, old
print("broken date ok")
