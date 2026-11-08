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
assert lines[0].endswith("📦 آقای علی") and lines[1].endswith("🔢 0526"), lines
assert "✅ مرسوله تحویل گیرنده گردیده است" in msg and "📍 مشهد" in msg
assert "مراحل قبلی:" in msg and "تولید بارکد" in msg and msg.endswith("پیگیری متوقف شد.")
assert check.fmt({"code": "1", "note": "", "done": False}, [evs[0]]).count("مراحل قبلی") == 0

# an upstream failure must surface its real reason, not be masked
import track


class Down:
    ok, status_code, text = False, 500, '{"error":"Read timed out"}'


track.requests.Session.get = lambda self, *a, **k: Down()
track.time.sleep = lambda s: None
try:
    track.track("x", tries=2)
    raise SystemExit("should have failed")
except RuntimeError as e:
    assert "500" in str(e) and "Read timed out" in str(e), e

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

# daily summary
s = check.summary([{"code": "1", "note": "احمد", "done": False, "status": "در راه", "at": "d t"}, {"code": "2", "note": "", "done": True, "status": "تحویل"}], [{}])
assert "در راه: 1" in s and "احمد: در راه (d t)" in s and "✅ 2: تحویل" in s
assert "نیست" in check.summary([], [])

# excel export: two sheets, timeline rows
import os, tempfile
import openpyxl

f = check.export([{"code": "1", "note": "n", "done": True, "created": 1000, "doneAt": 2000, "events": [{"index": "1", "date": "d", "time": "t", "status": "s"}]}], os.path.join(tempfile.mkdtemp(), "h.xlsx"))
wb = openpyxl.load_workbook(f)
assert wb["مرسوله‌ها"].max_row == 2 and wb["مراحل"].max_row == 2 and wb["مرسوله‌ها"]["C2"].value == "تحویل شد"
print("ok")
