from postir import parse, solve

def item(title, clock, extra="", btn=""):
    return (f'<div class="event-item"><div class="event-body"><div class="event-title">{title} {btn}</div>'
            f'<div class="event-meta"><span><i class="fas fa-clock" aria-hidden="true"></i> {clock}</span>{extra}</div></div></div>')

loc = '<span><i class="fas fa-location-dot" aria-hidden="true"></i> &#x62A;&#x647;&#x631;&#x627;&#x646;</span>'
btn = '<button type="button" class="link-action show-postman" data-user-id="1" data-postnode-id="2" data-fullname="ali">x</button>'
page = (item("الف", "شنبه 30 آبان ماه 1405 - 09:00") + item("ج", "دوشنبه 2 آذر ماه 1405 - 10:00", loc, btn)
        + item("ب", "یکشنبه 1 آذر ماه 1405 - 08:00") + '<div id="listView">' + item("تکراری", "شنبه 30 آبان ماه 1405 - 09:00"))
e = parse(page)
assert [(x["index"], x["status"]) for x in e] == [(1, "الف"), (2, "ب"), (3, "ج")], e
assert e[2]["location"] == "تهران" and e[2]["courier"]["images"][0].endswith("uid=1&pid=2"), e
assert parse("<html></html>") == []
assert solve("<svg><text x='42' y='1'>8</text><text x='18' y='1'>2</text></svg>") == "28"
print("ok")

from direct import answer_ip
reply = bytes.fromhex("000181800001000100000000" "016102697200" "00010001" "c00c000100010000003c0004" "05060708")
assert answer_ip(reply) == "5.6.7.8"
print("dns ok")
