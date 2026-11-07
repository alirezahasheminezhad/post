// Cloudflare Worker: Telegram webhook for the Iran Post tracker. Paste this whole file into the Worker editor.
// Bindings: KV (namespace post-tracker). Secrets: TG_TOKEN (bot token), GH_PAT (GitHub token, Actions: read+write on the repo).
// The webhook secret and the Actions<->Worker API secret are derived from TG_TOKEN, so there is nothing else to configure.
const ALLOWED = [-1004253298178, 6560822534]; // group "postban" + owner's private chat
const REPO = "alirezahasheminezhad/post";
const HELP =
  "/add کد توضیح  ← ثبت مرسوله (مثلاً: /add 052640518000333720009111 آقای فلانی)\n" +
  "/list  ← مرسوله‌های ثبت‌شده\n" +
  "/del کد  ← حذف مرسوله\n" +
  "/check  ← چک فوری همه\n" +
  "هر ۲۴ ساعت وضعیت‌ها چک می‌شه و فقط در صورت تغییر پیام می‌دم.";

const hex = async (s) =>
  [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
const norm = (t) => t.replace(/[۰-۹]/g, (c) => c.charCodeAt(0) - 0x6f0).replace(/[٠-٩]/g, (c) => c.charCodeAt(0) - 0x660).trim();
const valid = (c) => /^\d+$/.test(c) && [13, 14, 24].includes(c.length);

const tg = (env, method, body) =>
  fetch(`https://api.telegram.org/bot${env.TG_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });

// Starts the GitHub Action that does the real lookup (OCR can't run in a Worker).
const dispatch = (env, onlyNew) =>
  fetch(`https://api.github.com/repos/${REPO}/actions/workflows/check.yml/dispatches`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${env.GH_PAT}`,
      accept: "application/vnd.github+json",
      "user-agent": "post-tracker-worker",
      "x-github-api-version": "2022-11-28",
    },
    body: JSON.stringify({ ref: "main", inputs: { only_new: onlyNew } }),
  });

async function onMessage(m, env, ctx) {
  const chat = m.chat.id;
  const text = m.text || "";
  if (!ALLOWED.includes(chat) || !text.startsWith("/")) return;
  const [head, ...rest] = text.trim().split(/\s+/);
  const cmd = head.split("@")[0].slice(1).toLowerCase();
  const say = (t) => tg(env, "sendMessage", { chat_id: chat, text: t });
  const key = (code) => `p:${chat}:${code}`;

  if (cmd === "add") {
    const code = norm(rest[0] || "");
    if (!valid(code)) return say("کد باید فقط عدد و ۱۳، ۱۴ یا ۲۴ رقم باشد.");
    if (await env.KV.get(key(code))) return say("این کد قبلاً ثبت شده.");
    const note = rest.slice(1).join(" ");
    await env.KV.put(key(code), JSON.stringify({ chat, code, note, last: 0, done: false, fails: 0 }));
    ctx.waitUntil(dispatch(env, "1"));
    return say(`✅ ثبت شد: ${code} ${note}\nدر حال استعلام؛ وضعیت تا حدود یک دقیقه دیگه می‌رسه.`);
  }
  if (cmd === "list") {
    const { keys } = await env.KV.list({ prefix: `p:${chat}:` });
    const ps = await Promise.all(keys.map((k) => env.KV.get(k.name, "json")));
    return say(ps.map((p) => `${p.done ? "✅" : "⏳"} ${p.code} ${p.note}`).join("\n") || "چیزی ثبت نشده.");
  }
  if (cmd === "del") {
    const code = norm(rest[0] || "");
    if (!(await env.KV.get(key(code)))) return say("این کد پیدا نشد.");
    await env.KV.delete(key(code));
    return say("حذف شد.");
  }
  if (cmd === "check") {
    ctx.waitUntil(dispatch(env, "0"));
    return say("چک شروع شد؛ نتیجه تا حدود یک دقیقه دیگه می‌رسه.");
  }
  return say(HELP);
}

async function listParcels(env) {
  const { keys } = await env.KV.list({ prefix: "p:" });
  const all = await Promise.all(keys.map(async (k) => ({ key: k.name, ...(await env.KV.get(k.name, "json")) })));
  return all.filter((p) => !p.done);
}

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    if (url.pathname === "/tg" && req.method === "POST") {
      if (req.headers.get("x-telegram-bot-api-secret-token") !== (await hex(env.TG_TOKEN + "webhook")))
        return new Response("forbidden", { status: 403 });
      try {
        const u = await req.json();
        if (u.message) await onMessage(u.message, env, ctx);
      } catch (e) {
        console.log("handler error", e); // still answer 200 so Telegram doesn't retry the same update forever
      }
      return new Response("ok");
    }
    if (url.pathname.startsWith("/api/")) {
      if (req.headers.get("authorization") !== `Bearer ${await hex(env.TG_TOKEN + "api")}`)
        return new Response("forbidden", { status: 403 });
      if (url.pathname === "/api/parcels") return Response.json(await listParcels(env));
      if (url.pathname === "/api/update" && req.method === "POST") {
        for (const u of await req.json()) {
          const cur = await env.KV.get(u.key, "json");
          if (cur) await env.KV.put(u.key, JSON.stringify({ ...cur, last: u.last, done: u.done, fails: u.fails })); // skip if deleted meanwhile
        }
        return new Response("ok");
      }
    }
    return new Response("ok");
  },
};
