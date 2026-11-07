"""Run: python test_bot.py (no network)."""
import bot

assert bot.parse("/add@posttrackerkalandar_bot 0526 آقای علی") == ("add", "0526 آقای علی")
assert bot.parse("/LIST") == ("list", "")
assert bot.norm("۰۵۲۶٠١") == "052601"
assert bot.valid("052640518000333720009111") and not bot.valid("123") and not bot.valid("12345678901ab")

evs = [
    {"index": "1", "date": "d", "time": "t", "status": "تولید بارکد"},
    {"index": "2", "date": "d", "time": "t", "status": "مرسوله تحویل گیرنده گردیده است"},
]
bot.track = lambda code: {"events": evs}
p = {"code": "x", "note": "", "chat": 1, "last": 0, "fails": 2, "done": False}
assert [e["index"] for e in bot.refresh(p)] == ["1", "2"] and p["last"] == 2 and p["done"] and p["fails"] == 0
assert bot.refresh(p) == []  # nothing new on the next check
print("ok")
