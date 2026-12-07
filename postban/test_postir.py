from postir import parse
page = '''<div id="pnlResult"><div class="newtdheader col-lg-6">شنبه</div>
<div class="row newrowdata"><div class="newtddata a">2</div><div class="newtddata">ب</div><div class="newtddata">تهران</div><div class="newtddata">10:00</div></div>
<div class="row newrowdata"><div class="newtddata a">1</div><div class="newtddata">الف</div><div class="newtddata">قم</div><div class="newtddata">09:00</div></div></div>'''
e = parse(page)
assert [x["index"] for x in e] == [1, 2] and e[1]["status"] == "ب" and e[0]["date"] == "شنبه", e
assert parse("<html></html>") == []
print("ok")

from direct import answer_ip
reply = bytes.fromhex("000181800001000100000000" "016102697200" "00010001" "c00c000100010000003c0004" "05060708")
assert answer_ip(reply) == "5.6.7.8"
print("dns ok")
