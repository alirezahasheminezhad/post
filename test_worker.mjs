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
globalThis.fetch = async (url, o) => (calls.push({ url, body: JSON.parse(o.body) }), new Response(null, { status: 204 }));

const SECRET = await hex(TOKEN + "webhook");
const API = { authorization: `Bearer ${await hex(TOKEN + "api")}` };
const GROUP = -1004253298178;
async function send(text, chat = GROUP, secret = SECRET) {
  const pending = [];
  calls = [];
  const res = await worker.fetch(
    new Request("https://w/tg", { method: "POST", headers: { "x-telegram-bot-api-secret-token": secret }, body: JSON.stringify({ message: { chat: { id: chat }, text } }) }),
    env,
    { waitUntil: (p) => pending.push(p) },
  );
  await Promise.all(pending);
  return res;
}
const reply = () => calls.find((c) => c.url.includes("sendMessage"))?.body.text;

// wrong webhook secret -> rejected, nothing happens
assert.equal((await send("/add 0526405180003", GROUP, "nope")).status, 403);
assert.equal(calls.length, 0);

// stranger chat is ignored
await send("/add 0526405180003", 999);
assert.equal(calls.length, 0);

// add with Persian digits + bot suffix: stored, acknowledged, GitHub dispatched with only_new=1
await send("/add@posttrackerkalandar_bot ۰۵۲۶۴۰۵۱۸۰۰۰۳۳۳۷۲۰۰۰۹۱۱۱ آقای علی");
assert.deepEqual(await KV.get(`p:${GROUP}:052640518000333720009111`, "json"), { chat: GROUP, code: "052640518000333720009111", note: "آقای علی", last: 0, done: false, fails: 0 });
assert.match(reply(), /ثبت شد/);
assert.equal(calls.find((c) => c.url.includes("dispatches")).body.inputs.only_new, "1");

// bad / duplicate code
await send("/add 123");
assert.match(reply(), /۱۳/);
await send("/add 052640518000333720009111");
assert.match(reply(), /قبلاً/);
assert.equal(store.size, 1);

// list, check, help
await send("/list");
assert.match(reply(), /052640518000333720009111 آقای علی/);
await send("/check");
assert.equal(calls.find((c) => c.url.includes("dispatches")).body.inputs.only_new, "0");
await send("/whatever");
assert.match(reply(), /\/add/);

// API: needs auth, returns active parcels, update is applied (and ignored for deleted ones)
assert.equal((await worker.fetch(new Request("https://w/api/parcels"), env)).status, 403);
const parcels = await (await worker.fetch(new Request("https://w/api/parcels", { headers: API }), env)).json();
assert.equal(parcels.length, 1);
const upd = [{ key: parcels[0].key, last: 8, done: true, fails: 0 }, { key: "p:1:gone", last: 1, done: false, fails: 0 }];
await worker.fetch(new Request("https://w/api/update", { method: "POST", headers: API, body: JSON.stringify(upd) }), env);
assert.equal((await KV.get(parcels[0].key, "json")).last, 8);
assert.equal(store.has("p:1:gone"), false);
assert.equal((await (await worker.fetch(new Request("https://w/api/parcels", { headers: API }), env)).json()).length, 0); // done -> no longer checked

// del
await send("/del 052640518000333720009111");
assert.match(reply(), /حذف شد/);
assert.equal(store.size, 0);
console.log("ok");
