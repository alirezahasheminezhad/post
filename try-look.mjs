// Runs the real Worker code against the real Telegram API (KV faked) so we see exactly what Telegram accepts or rejects.
// Sends /start and /list to the owner's private chat. Needs env TG (bot token).
import worker from "./worker.mjs";

const TOKEN = process.env.TG;
const CHAT = 6560822534;
const real = globalThis.fetch;
globalThis.fetch = async (url, o) => {
  const r = await real(url, o);
  if (String(url).includes("api.telegram.org")) console.log("telegram", String(url).split("/").pop(), r.status, (await r.clone().text()).slice(0, 400));
  return r;
};
const hex = async (s) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map((b) => b.toString(16).padStart(2, "0")).join("");
const store = new Map([[`p:${CHAT}:1234567890123`, JSON.stringify({ chat: CHAT, code: "1234567890123", note: "نمونه (رنگ دکمه)", last: 1, done: false, fails: 0, status: "مرسوله جهت توزیع تحویل نامه رسان شده است", at: "دوشنبه ۳۰ شهریور ۱۴۰۵ 08:51" })]]);
const KV = {
  get: async (k, t) => (store.has(k) ? (t === "json" ? JSON.parse(store.get(k)) : store.get(k)) : null),
  put: async (k, v) => void store.set(k, v),
  delete: async (k) => void store.delete(k),
  list: async ({ prefix }) => ({ keys: [...store.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name })) }),
};
const secret = await hex(TOKEN + "webhook");
for (const text of ["/start", "/list", "/history"]) {
  const pending = [];
  const body = { message: { message_id: 1, chat: { id: CHAT }, from: { id: CHAT, first_name: "تست" }, text } };
  const res = await worker.fetch(new Request("https://w/tg", { method: "POST", headers: { "x-telegram-bot-api-secret-token": secret }, body: JSON.stringify(body) }), { KV, TG_TOKEN: TOKEN, GH_PAT: "" }, { waitUntil: (p) => pending.push(p) });
  await Promise.all(pending);
  console.log(text, "->", res.status);
}
