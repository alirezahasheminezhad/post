"""Run: python test_check.py (no network)."""
import check

evs = [
    {"index": "1", "date": "d", "time": "t", "status": "تولید بارکد"},
    {"index": "2", "date": "d", "time": "t", "status": "مرسوله تحویل گیرنده گردیده است"},
]
check.track = lambda code: {"events": evs}
p = {"code": "x", "note": "", "chat": 1, "last": 0, "fails": 2, "done": False}
assert [e["index"] for e in check.refresh(p)] == ["1", "2"] and p["last"] == 2 and p["done"] and p["fails"] == 0
assert check.refresh(p) == []  # nothing new on the next check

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
print("ok")
