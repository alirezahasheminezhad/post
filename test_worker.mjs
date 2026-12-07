// Run: node test_worker.mjs (no network; KV, Telegram and GitHub are faked)
import assert from "node:assert/strict";
import worker from "./worker.mjs";

const TOKEN = "123:abc";
const hex = async (s) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map((b) => b.toString(16).padStart(2, "0")).join("");
const store = new Map();
const KV = {
  get: async (k, t) => (store.has(k) ? (t === "json" ? JSON.parse(store.get(k)) : store.get(k)) : null),
  put: async (k, v) => void store.set(k, v),
  delete: async (k) => void store.delete(k),
  list: async ({ prefix }) => ({ keys: [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })) }),
};
const env = { KV, TG_TOKEN: TOKEN, GH_PAT: "pat" };
let calls = [];
globalThis.fetch = async (url, o) => (calls.push({ url, method: url.split("/").pop(), body: JSON.parse(o.body) }), new Response(null, { status: 204 }));

const SECRET = await hex(TOKEN + "webhook");
const API = { authorization: `Bearer ${await hex(TOKEN + "api")}` };
const GROUP = -1004253298178;
const ALI = { id: 7, first_name: "علی" };
async function post(update, secret = SECRET) {
  const pending = [];
  calls = [];
  const res = await worker.fetch(
    new Request("https://w/tg", { method: "POST", headers: { "x-telegram-bot-api-secret-token": secret }, body: JSON.stringify(update) }),
    env,
    { waitUntil: (p) => pending.push(p) },
  );
  await Promise.all(pending);
  return res;
}
const send = (text, chat = GROUP, from = ALI) => post({ message: { message_id: 50, chat: { id: chat }, from, text } });
const press = (data, chat = GROUP, msgId = 60) => post({ callback_query: { id: "q1", from: ALI, data, message: { message_id: msgId, chat: { id: chat }, from: { id: 1 } } } });
const sent = () => calls.find((c) => c.method === "sendMessage")?.body;
const dispatched = () => calls.find((c) => c.url.includes("dispatches"))?.body.inputs.only_new;
const DAY_MS = 864e5;
const CODE = "052640518000333720009111";
const KEY = `p:${GROUP}:${CODE}`;

// GET / tells which version is live
assert.match(await (await worker.fetch(new Request("https://w/"), env)).text(), /post-tracker 2026/);

// wrong webhook secret -> rejected, nothing happens
assert.equal((await post({ message: {} }, "nope")).status, 403);
assert.equal(calls.length, 0);

// stranger chat is ignored, and so is a command meant for another bot
await send("/add " + CODE, 999);
assert.equal(calls.length, 0);
await send("/list@some_other_bot");
assert.equal(calls.length, 0);

// quick add with Persian digits + bot suffix: stored, acknowledged with the menu, GitHub dispatched with only_new=1
await send("/add@posttrackerkalandar_bot ۰۵۲۶۴۰۵۱۸۰۰۰۳۳۳۷۲۰۰۰۹۱۱۱ آقای علی");
assert.match(sent().text, /کدوم شرکت/); // nothing is stored until the carrier is picked
assert.equal(await KV.get(KEY, "json"), null);
assert.deepEqual(sent().reply_markup.inline_keyboard[0].map((b) => b.callback_data), [`car:post:${CODE}`, `car:tipax:${CODE}`]);
await press(`car:post:${CODE}`);
const rec = await KV.get(KEY, "json");
assert.ok(rec.created > 0);
assert.deepEqual({ ...rec, created: 0 }, { chat: GROUP, code: CODE, carrier: "post", note: "آقای علی", created: 0, tags: [], last: 0, done: false, fails: 0 });
assert.match(sent().text, /ثبت شد/);
assert.equal(calls.filter((c) => c.method === "sendMessage").length, 1); // ack is merged into the progress message
assert.deepEqual(calls.find((c) => c.method === "deleteMessages").body, { chat_id: GROUP, message_ids: [60] }); // the carrier question goes away
assert.equal(dispatched(), "1");

// bad / duplicate code
await send("/add 123");
assert.match(sent().text, /۶/);
await send("/add " + CODE);
assert.match(sent().text, /قبلاً/);
assert.equal([...store.keys()].filter((k) => k.startsWith("p:")).length, 1);

// list shows the parcel with a delete button; check; help/menu/start; unknown command is ignored
await send("/list");
assert.match(sent().text, new RegExp(CODE));
assert.equal(sent().reply_markup.inline_keyboard[0][0].callback_data, `v:${CODE}`);
await send("/check");
assert.equal(calls.find((c) => c.url.includes("dispatches")).body.inputs.report, "1");
await send("/help");
assert.match(sent().text, /\/add/);
await send("/menu");
assert.ok(sent().reply_markup.inline_keyboard);
await send("/whatever");
assert.equal(calls.length, 0);

// detail view, rename, per-parcel check, delete asks first then edits the message in place
await press(`v:${CODE}`, GROUP, 62);
assert.match(calls.find((c) => c.method === "editMessageText").body.text, new RegExp(CODE));
await press(`chk:${CODE}`);
assert.deepEqual(calls.find((c) => c.url.includes("dispatches")).body.inputs, { force: "1", code: CODE });
await press(`ren:${CODE}`);
await send("نام جدید");
assert.equal((await KV.get(KEY, "json")).note, "نام جدید");
await send("/ren " + CODE);
await send("آقای علی");
await press(`del:${CODE}`, GROUP, 61);
assert.match(calls.find((c) => c.method === "editMessageText").body.text, /حذف بشه/);
assert.ok(store.has(KEY));
await press(`dly:${CODE}`, GROUP, 61);
const edit = calls.find((c) => c.method === "editMessageText").body;
assert.equal(edit.message_id, 61);
assert.match(edit.text, /حذف شد/);
assert.equal(store.has(KEY), false);
assert.ok(calls.some((c) => c.method === "answerCallbackQuery"));

// guided /add: ask code (force_reply aimed at the asker) -> reject bad code -> ask owner -> saved
await send("/add");
let q = sent();
assert.equal(q.reply_markup.force_reply, true);
assert.equal(q.reply_to_message_id, undefined); // aimed by the mention; the command itself is deleted
assert.deepEqual(calls.find((c) => c.method === "deleteMessages").body, { chat_id: GROUP, message_ids: [50] });
assert.equal(q.entities[0].user.id, 7);
assert.deepEqual(await KV.get(`s:${GROUP}:7`, "json"), { step: "code" });
await send("12ab");
assert.match(sent().text, /معتبر نیست/);
await send("۰۵۲۶۴۰۵۱۸۰۰۰۳۳۳۷۲۰۰۰۹۱۱۱");
assert.match(sent().text, /مال کیه/);
assert.deepEqual(await KV.get(`s:${GROUP}:7`, "json"), { step: "note", code: CODE });
await send("خانم محمدی");
assert.deepEqual(await KV.get(`cs:${GROUP}:${CODE}`, "json"), { text: "خانم محمدی" });
assert.equal(store.has(`s:${GROUP}:7`), false); // the person's own question state is gone, so the next plain text is not taken as an owner name
await press(`car:post:${CODE}`);
assert.equal((await KV.get(KEY, "json")).note, "خانم محمدی");
assert.equal(store.has(`s:${GROUP}:7`), false);
assert.equal(dispatched(), "1");

// someone else's plain text during Ali's flow gets their own question (state is per person); text with no code does nothing
await send("/del " + CODE);
await send("/add");
await post({ message: { message_id: 51, chat: { id: GROUP }, from: { id: 8, first_name: "رضا" }, text: CODE } });
assert.match(sent().text, /پیدا کردم/);
assert.equal((await KV.get(`s:${GROUP}:7`, "json")).step, "code"); // Ali's own flow untouched
await KV.delete(`s:${GROUP}:8`);
await send("/cancel");
assert.equal(store.has(`s:${GROUP}:7`), false);
await send("hello");
assert.equal(calls.length, 0);

// skip the owner step; the button starts the same flow with a mention
await send("/add");
await send(CODE);
await send("/skip");
await press(`car:post:${CODE}`);
assert.equal((await KV.get(KEY, "json")).note, "");
await press("add");
assert.equal(sent().reply_markup.force_reply, true);
assert.equal(sent().reply_to_message_id, undefined);
assert.equal(sent().entities[0].length, "علی".length);

// look: welcome is HTML with a quote + expandable quote and escapes the name; coloured buttons; user text is escaped in lists
await post({ message: { message_id: 52, chat: { id: GROUP }, from: { id: 9, first_name: "<b>رضا&" }, text: "/start" } });
assert.equal(sent().parse_mode, "HTML");
assert.match(sent().text, /<blockquote>/);
assert.match(sent().text, /<blockquote expandable>/);
assert.match(sent().text, /&lt;b&gt;رضا&amp;/);
const menu = sent().reply_markup.inline_keyboard;
assert.equal(menu[0][0].style, "success"); // wide green "new parcel" button on top
assert.equal(menu[2][0].style, "primary");
await send("/report");
assert.deepEqual(calls.find((c) => c.url.includes("dispatches")).body.inputs, { report: "1", to: String(GROUP) });
await send("/export");
assert.deepEqual(calls.find((c) => c.url.includes("dispatches")).body.inputs, { export: "1", to: String(GROUP) });
await KV.put(`p:${GROUP}:1234567890123`, JSON.stringify({ chat: GROUP, code: "1234567890123", note: "<i>x</i> & y", last: 0, done: false, fails: 0 }));
await send("/list");
assert.equal(sent().parse_mode, "HTML");
assert.match(sent().text, /<code>1234567890123<\/code>/);
assert.match(sent().text, /&lt;i&gt;x&lt;\/i&gt; &amp; y/);
assert.equal(sent().reply_markup.inline_keyboard[0][0].callback_data, "v:1234567890123");
await KV.delete(`p:${GROUP}:1234567890123`);

// courier shows in list + detail + history
await KV.put(`p:${GROUP}:1234567890123`, JSON.stringify({ chat: GROUP, code: "1234567890123", note: "x", last: 7, done: false, fails: 0, courier: { name: "پژمان", img: "https://t/i?a=1&b=2" }, events: [{ index: "7", date: "d", time: "t", status: "s", courier: { name: "پژمان" } }] }));
await send("/list");
assert.match(sent().text, /🛵 نامه‌رسان: <b>پژمان<\/b>/);
await press("v:1234567890123");
const dt = calls.find((c) => c.method === "editMessageText").body.text;
assert.match(dt, /a=1&amp;b=2/);
assert.match(dt, /🛵 پژمان/);
await KV.delete(`p:${GROUP}:1234567890123`);

// API: needs auth, returns active parcels, update merges extra fields (and ignores deleted ones)
assert.equal((await worker.fetch(new Request("https://w/api/parcels"), env)).status, 403);
const pc = (init, code = "1".repeat(24)) => worker.fetch(new Request(`https://w/api/postcache?code=${code}`, { headers: API, ...init }), env);
assert.equal((await pc()).status, 404);
assert.equal((await pc({ method: "POST", body: '{"events":[]}' })).status, 400);
assert.equal((await pc({ method: "POST", body: '{"events":[{"index":1}]}' })).status, 200);
assert.equal((await (await pc()).json()).events.length, 1);
assert.equal((await pc({}, "abc")).status, 400);
const parcels = await (await worker.fetch(new Request("https://w/api/parcels", { headers: API }), env)).json();
assert.equal(parcels.length, 1);
const upd = [{ key: parcels[0].key, last: 8, done: true, fails: 0, status: "تحویل شد", at: "d t" }, { key: "p:1:gone", last: 1 }];
await worker.fetch(new Request("https://w/api/update", { method: "POST", headers: API, body: JSON.stringify(upd) }), env);
const cur = await KV.get(parcels[0].key, "json");
assert.equal(cur.last, 8);
assert.equal(cur.status, "تحویل شد");
assert.equal(store.has("p:1:gone"), false);
assert.equal((await (await worker.fetch(new Request("https://w/api/parcels", { headers: API }), env)).json()).length, 0); // done -> no longer checked

// delivered parcel leaves the active list but stays in the history (with its stored timeline)
await worker.fetch(new Request("https://w/api/update", { method: "POST", headers: API, body: JSON.stringify([{ key: parcels[0].key, events: [{ index: "1" }, { index: "8" }] }]) }), env);
assert.equal((await KV.get(parcels[0].key, "json")).events.length, 2);
await send("/list");
assert.match(sent().text, /چیزی در حال پیگیری نیست/);
assert.doesNotMatch(sent().text, new RegExp(CODE));
await send("/history");
assert.match(sent().text, new RegExp(CODE));
assert.match(sent().text, /d t/);
await press("history", GROUP, 70);
assert.equal(calls.find((c) => c.method === "editMessageText").body.message_id, 70);
await send("/add " + CODE); // a delivered code can't be re-added by accident
assert.match(sent().text, /قبلاً/);

// progress: the pressed button posts a progress message and hands its reference + start time to the Action
{
  const f = globalThis.fetch;
  globalThis.fetch = async (url, o) => (calls.push({ url, method: url.split("/").pop(), body: JSON.parse(o.body) }), url.includes("sendMessage") ? Response.json({ result: { message_id: 321 } }) : new Response(null, { status: 204 }));
  await send("/report"); // nothing active (the only parcel is delivered): answers at once instead of staying silent
  assert.match(sent().text, /مرسوله‌ای در حال پیگیری نیست/);
  assert.equal(calls.some((c) => c.url.includes("dispatches")), false);
  await send("/check");
  assert.match(sent().text, /چیزی برای چک/);
  await send("/skip");
  assert.match(sent().text, /سؤالی باز نیست/);
  await KV.put(`p:${GROUP}:1234567890123`, JSON.stringify({ chat: GROUP, code: "1234567890123", note: "x", last: 0, done: false, fails: 0 }));
  await send("/report");
  const inp = calls.find((c) => c.url.includes("dispatches")).body.inputs;
  assert.equal(inp.prog, `tg:${GROUP}:321`);
  assert.ok(Number(inp.t0) > 0);
  assert.match(calls[0].body.text, /▱▱▱▱▱▱▱▱▱▱/);
  await KV.delete(`p:${GROUP}:1234567890123`);
  globalThis.fetch = f;
}

// tags, search, code-in-text, warnings
await KV.delete(`p:${GROUP}:1234567890123`);
await KV.delete(KEY);
await send(`/add ${CODE} احمد مومن #مشتری #فوری`);
await press(`car:post:${CODE}`);
const tagged = await KV.get(KEY, "json");
assert.equal(tagged.note, "احمد مومن");
assert.deepEqual(tagged.tags, ["مشتری", "فوری"]);
await send("/list مشتری");
assert.match(sent().text, /احمد مومن/);
assert.match(sent().text, /🏷 مشتری · فوری/);
assert.ok(sent().reply_markup.inline_keyboard.some((r) => r.some((b) => b.callback_data === "lt:مشتری")));
await send("/list #هیچی");
assert.match(sent().text, /مرسوله‌ای با برچسب/);
await send("/find مومن");
assert.match(sent().text, /۱ نتیجه/);
await send("/find نیست");
assert.match(sent().text, /پیدا نشد/);
await send("/find");
assert.equal(sent().reply_markup.force_reply, true);
await send("مشتری");
assert.match(sent().text, /احمد مومن/);
await KV.delete(KEY);
await send(`سلام این کدمه: ${"۰۵۲۶۴۰۵۱۸۰۰۰۳۳۳۷۲۰۰۰۹۱۱۱"} ممنون`); // code anywhere in a message -> asks whose it is
assert.match(sent().text, /پیدا کردم/);
assert.deepEqual(await KV.get(`s:${GROUP}:7`, "json"), { step: "note", code: CODE });
await send("خانم رضایی #ویژه");
await press(`car:post:${CODE}`);
assert.deepEqual((await KV.get(KEY, "json")).tags, ["ویژه"]);
await send(`کد ${CODE} دوباره`);
assert.match(sent().text, /قبلاً ثبت/);
await send("یه شماره 09123456789 معمولی"); // an 11-digit phone is not a tracking code
assert.equal(calls.length, 0);
const old = Date.now() - 4 * DAY_MS;
await KV.put(KEY, JSON.stringify({ ...(await KV.get(KEY, "json")), loc: "مشهد", locSince: old, created: Date.now() - 11 * DAY_MS }));
await send("/list");
assert.match(sent().text, /۴ روزه توی «مشهد» مونده/);
assert.match(sent().text, /۱۱ روز از ثبت/);
await KV.delete(KEY);

// long lists are packed under Telegram's 4096 limit: whole parcels only, remainder announced, buttons match what's shown
for (let i = 0; i < 20; i++) await KV.put(`p:${GROUP}:${1000000000000 + i}`, JSON.stringify({ chat: GROUP, code: String(1000000000000 + i), note: "اسم طولانی برای تست ".repeat(15), last: 0, done: false, fails: 0, created: i }));
await send("/list");
assert.ok(sent().text.length <= 4096);
assert.match(sent().text, /مورد دیگه هست/);
const openBtns = sent().reply_markup.inline_keyboard.flat().filter((b) => b.callback_data.startsWith("v:"));
assert.ok(openBtns.length > 0 && openBtns.length < 15);
assert.ok(sent().text.includes(openBtns[0].callback_data.slice(2)));
for (let i = 0; i < 20; i++) await KV.delete(`p:${GROUP}:${1000000000000 + i}`);

// a failed GitHub dispatch edits the progress message into an error instead of leaving the bar at 0%
{
  const f = globalThis.fetch;
  globalThis.fetch = async (url, o) => {
    calls.push({ url, method: url.split("/").pop(), body: JSON.parse(o.body) });
    if (url.includes("dispatches")) return new Response("bad token", { status: 401 });
    if (url.includes("sendMessage")) return Response.json({ result: { message_id: 999 } });
    return new Response(null, { status: 204 });
  };
  await KV.put(`p:${GROUP}:1234567890123`, JSON.stringify({ chat: GROUP, code: "1234567890123", note: "x", last: 0, done: false, fails: 0 }));
  await send("/report");
  const ed = calls.find((c) => c.method === "editMessageText").body;
  assert.equal(ed.message_id, 999);
  assert.match(ed.text, /سرویس چک در دسترس نیست/);
  await KV.delete(`p:${GROUP}:1234567890123`);
  globalThis.fetch = f;
}

// quotes in a courier photo URL are escaped so they can't break out of the href attribute
await KV.put(`p:${GROUP}:1234567890123`, JSON.stringify({ chat: GROUP, code: "1234567890123", note: "x", last: 1, done: false, fails: 0, courier: { name: "ع", img: 'https://t/i?a=1"b' } }));
await send("/list");
assert.match(sent().text, /a=1&quot;b/);
await KV.delete(`p:${GROUP}:1234567890123`);

// the Action API can only write parcel records, never session state or the Rubika offset
await worker.fetch(new Request("https://w/api/update", { method: "POST", headers: API, body: JSON.stringify([{ key: "rb:offset", v: 1 }, { key: "s:x:y", step: "code" }]) }), env);
assert.equal(store.has("rb:offset"), false);
assert.equal(store.has("s:x:y"), false);

// Rubika: poll getUpdates, private chat gets text + keypad, unknown chat ignored, offset saved
const RB = "b0GAGGd0BQTF099f2100cec101a368cf";
const rbCalls = [];
const rbEnv = { ...env, RUBIKA_TOKEN: "rk" };
const msgUp = (chat, text, button) => ({ type: "NewMessage", chat_id: chat, new_message: { text, sender_id: "u0x", ...(button && { aux_data: { button_id: button } }) } });
let feed = [msgUp(RB, "/help"), msgUp(RB, "/start", "list"), msgUp("b0stranger", "/list")];
await KV.put(`p:${RB}:1234567890123`, JSON.stringify({ chat: RB, code: "1234567890123", note: "x", last: 1, done: false, fails: 0, courier: { name: "پژمان", img: "https://t/i?a=1&b=2" } }));
globalThis.fetch = async (url, o) => {
  const body = JSON.parse(o.body);
  const method = url.split("/").pop();
  if (method !== "getUpdates") rbCalls.push({ method, body });
  if (method !== "getUpdates") return new Response(null, { status: 204 });
  const u = feed;
  feed = [];
  return Response.json({ data: { updates: u, next_offset_id: "n1" } });
};
const realSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (f) => realSetTimeout(f, 0); // skip the 10s waits between polls
await worker.scheduled({}, rbEnv, { waitUntil() {} });
globalThis.setTimeout = realSetTimeout;
assert.equal(await KV.get("rb:offset"), "n1");
{
  // idle polls (no updates) must not write to KV, even when Rubika hands back a new offset: free plan = 1000 puts/day
  const realPut = KV.put;
  let puts = 0;
  KV.put = async (...a) => (puts++, realPut.apply(KV, a));
  globalThis.fetch = async () => Response.json({ data: { updates: [], next_offset_id: "n2" } });
  globalThis.setTimeout = (f) => realSetTimeout(f, 0);
  await worker.scheduled({}, rbEnv, { waitUntil() {} });
  globalThis.setTimeout = realSetTimeout;
  KV.put = realPut;
  assert.equal(puts, 0);
  assert.equal(await KV.get("rb:offset"), "n1");
}
assert.equal(rbCalls.length, 2); // stranger ignored
assert.equal(rbCalls[0].body.chat_id, RB);
assert.match(rbCalls[0].body.text, /\/add/);
assert.doesNotMatch(rbCalls[0].body.text, /<b>/); // HTML stripped for Rubika
assert.ok(rbCalls[0].body.inline_keypad.rows.length >= 2);
assert.equal(rbCalls[0].body.inline_keypad.rows[0].buttons[0].id, "add");
assert.match(rbCalls[1].body.text, /در حال پیگیری/); // button "list" pressed
assert.match(rbCalls[1].body.text, /📷 عکس: https:\/\/t\/i\?a=1&b=2/); // plain text keeps the photo link
assert.doesNotMatch(rbCalls[1].body.text, /</);
await KV.delete(`p:${RB}:1234567890123`);

// --- hardening regressions ---
// /api/update: unknown fields are dropped (a patch cannot move a parcel to another chat or plant state)
await KV.put(`p:${GROUP}:1234567890123`, JSON.stringify({ chat: GROUP, code: "1234567890123", note: "x", last: 1, done: false, fails: 0 }));
await worker.fetch(new Request("https://w/api/update", { method: "POST", headers: API, body: JSON.stringify([{ key: `p:${GROUP}:1234567890123`, chat: 999, note: "hacked", last: 5, done: "yes" }]) }), env);
const afterPatch = await KV.get(`p:${GROUP}:1234567890123`, "json");
assert.equal(afterPatch.chat, GROUP);
assert.equal(afterPatch.note, "x");
assert.equal(afterPatch.last, 5); // a well-typed known field still applies
assert.equal(afterPatch.done, false); // wrong type ("yes") is rejected, not stored
assert.equal((await worker.fetch(new Request("https://w/api/update", { method: "POST", headers: API, body: "not json" }), env)).status, 400);
assert.equal((await worker.fetch(new Request("https://w/api/update", { method: "POST", headers: API, body: "{}" }), env)).status, 400);
await KV.delete(`p:${GROUP}:1234567890123`);

// a dedicated API_SECRET replaces the token-derived secret (and the derived one stops working)
{
  const env2 = { ...env, API_SECRET: "s3cr3t-value" };
  assert.equal((await worker.fetch(new Request("https://w/api/parcels", { headers: { authorization: "Bearer s3cr3t-value" } }), env2)).status, 200);
  assert.equal((await worker.fetch(new Request("https://w/api/parcels", { headers: API }), env2)).status, 403);
}

// very long parcel names are capped so one parcel can never push a message past Telegram's limit
await send("/add " + CODE + " " + "نام ".repeat(60));
await press(`car:post:${CODE}`);
const capped = await KV.get(KEY, "json");
assert.ok(capped && capped.note.length <= 80, capped?.note.length);
await KV.delete(KEY);

globalThis.fetch = async (url, o) => (calls.push({ url, method: url.split("/").pop(), body: JSON.parse(o.body) }), new Response(null, { status: 204 })); // the Rubika tests above replaced the plain recorder
// carrier choice: Tipax is stored as such (any letters/digits code), shown in the list; post needs a 13/14/24-digit code; a stale button is refused
await send("/add AB123456 بسته تیپاکسی");
await press("car:tipax:AB123456");
const tip = await KV.get(`p:${GROUP}:AB123456`, "json");
assert.equal(tip.carrier, "tipax");
assert.match(sent().text, /تیپاکس/);
await send("/list");
assert.match(sent().text, /🚛 تیپاکس/);
await send("/add 98765432");
await press("car:post:98765432"); // an 8-digit code can't be an Iran Post code
assert.match(sent().text, /۱۳/);
assert.equal(await KV.get(`p:${GROUP}:98765432`, "json"), null);
await press("car:tipax:98765432"); // the question is still open, so the right button still works
assert.equal((await KV.get(`p:${GROUP}:98765432`, "json")).carrier, "tipax");
await press("car:tipax:98765432"); // pressed twice: already registered
assert.match(sent().text, /قبلاً/);
await press("car:tipax:55555555"); // no open question for this code
assert.match(sent().text, /منقضی/);
await KV.delete(`p:${GROUP}:AB123456`);
await KV.delete(`p:${GROUP}:98765432`);

// the real 22-digit Tipax contract number through the button flow: add button -> code -> owner -> Tipax button
const TIP = "5110020261123141926266";
await press("add");
await send(TIP);
assert.match(sent().text, /مال کیه/);
await send("رحیم");
assert.match(sent().text, /کدوم شرکت/);
assert.equal(sent().reply_markup.inline_keyboard[0][1].callback_data, `car:tipax:${TIP}`);
await press(`car:tipax:${TIP}`);
assert.match(sent().text, /ثبت شد/);
assert.equal((await KV.get(`p:${GROUP}:${TIP}`, "json")).carrier, "tipax");
await KV.delete(`p:${GROUP}:${TIP}`);

// KV answering "no question open" (stale cache) must not lose a reply to the bot's own question
const sendReply = (text, quoted) => post({ message: { message_id: 51, chat: { id: GROUP }, from: ALI, text, reply_to_message: { from: { id: 1, is_bot: true }, text: quoted.replace(/<[^>]+>/g, "") } /* Telegram hands back the text without markup */ } });
await send("/cancel"); // clear any state, then ask for the code
await press("add");
const askText = sent().text;
await KV.delete(`s:${GROUP}:7`); // as if the stored question were invisible
await sendReply(TIP, askText);
assert.match(sent().text, /مال کیه/);
const noteText = sent().text;
await KV.delete(`s:${GROUP}:7`);
await sendReply("رحیم", noteText);
assert.match(sent().text, /کدوم شرکت/);
await KV.delete(`s:${GROUP}:7`);
await send(`کدم ${TIP}`); // a bare 22-digit code in a normal message is spotted too
assert.match(sent().text, /پیدا کردم/);

// cleanup: chatter ids are remembered, typed commands / answers / answered questions are deleted, the sweep API hands the ids out once
for (const k of [...store.keys()]) if (k.startsWith("j:") || k.startsWith("s:")) store.delete(k);
let nextId = 900;
globalThis.fetch = async (url, o) => (calls.push({ url, method: url.split("/").pop(), body: JSON.parse(o.body) }), url.endsWith("sendMessage") ? Response.json({ ok: true, result: { message_id: ++nextId } }) : new Response(null, { status: 204 }));
const dels = () => calls.filter((c) => c.method === "deleteMessages").map((c) => c.body.message_ids);
await send("/add");
const prompt1 = calls.find((c) => c.method === "sendMessage");
assert.equal([...store.keys()].filter((k) => k.startsWith(`j:${GROUP}:`)).length, 1); // the question is chatter
assert.deepEqual(dels(), [[50]]);
await sendReply(TIP, "کد رهگیری مرسوله رو بفرست"); // the answer (id 51) and the question it quotes (no id in this fake: only the answer)
assert.deepEqual(dels(), [[51]]);
await KV.delete(`s:${GROUP}:7`); // (the flow above is waiting for an owner name; drop it so this is ordinary talk)
await send("hello everyone"); // normal group talk is none of the bot's business
assert.deepEqual(dels(), []);
await send("/whatever");
assert.deepEqual(dels(), []);
const junkKeys = () => [...store.keys()].filter((k) => k.startsWith("j:"));
assert.ok(junkKeys().length >= 2);
const keepId = junkKeys()[0].split(":")[2];
const swept = await (await worker.fetch(new Request(`https://w/api/junk?chat=${GROUP}&keep=${keepId}`, { headers: API }), env)).json();
assert.ok(swept.length >= 1 && swept.every((r) => r.chat === String(GROUP) && String(r.id) !== keepId));
assert.deepEqual(junkKeys().map((k) => k.split(":")[2]), [keepId]); // the spared one is still remembered
assert.deepEqual(await (await worker.fetch(new Request("https://w/api/junk?chat=999", { headers: API }), env)).json(), []);
assert.equal((await worker.fetch(new Request("https://w/api/junk"), env)).status, 403);
for (const k of junkKeys()) store.delete(k);
await KV.delete(`s:${GROUP}:7`);
console.log("ok");
