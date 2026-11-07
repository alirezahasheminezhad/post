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
print("ok")
