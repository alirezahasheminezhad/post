// Cloudflare Worker: Telegram webhook for the Iran Post tracker. Paste this whole file into the Worker editor.
// Bindings: KV (namespace). Secrets: TG_TOKEN (bot token), GH_PAT (GitHub token, Actions: read+write on the repo).
// The webhook secret and the Actions<->Worker API secret are derived from TG_TOKEN, so there is nothing else to configure.
const ALLOWED = [-1004253298178, 6560822534]; // group "postban" + owner's private chat
const REPO = "alirezahasheminezhad/post";
const BOT = "posttrackerkalandar_bot";

// `style` colours a button (success = green, primary = blue, danger = red); older Telegram apps just ignore it.
const BTN = {
  add: { text: "📦 ثبت مرسوله جدید", callback_data: "add", style: "success" },
  list: { text: "📋 در حال پیگیری", callback_data: "list" },
  history: { text: "📜 تاریخچه", callback_data: "history" },
  check: { text: "🔄 چک فوری", callback_data: "check", style: "primary" },
  help: { text: "ℹ️ راهنما", callback_data: "help" },
};
const MENU = { inline_keyboard: [[BTN.add], [BTN.list, BTN.history], [BTN.check, BTN.help]] };
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const HTML = { parse_mode: "HTML" };
const welcome = (name) =>
  [
    `👋 سلام <b>${esc(name || "دوست")}</b> عزیز، به ربات <b>رهگیر پست</b> خوش آمدی!`,
    "",
    "<blockquote>📦 مرسوله‌های پستی‌ت رو ثبت کن؛ هر ۲۴ ساعت خودکار چک می‌کنم و فقط وقتی تغییری باشه خبر می‌دم.</blockquote>",
    "",
    "<blockquote expandable>💡 راهنمای سریع (کلیک کن)",
    "📦 ثبت مرسوله: کد رهگیری و اسم صاحبش رو می‌پرسم",
    "📋 در حال پیگیری: وضعیت هر مرسوله، با دکمه‌ی حذف",
    "📜 تاریخچه: تحویل‌شده‌ها؛ دیگه چک نمی‌شن ولی نگه داشته می‌شن",
    "🔄 چک فوری: همه رو همین الان بررسی می‌کنم",
    "⚡ ثبت سریع: /add کد اسم</blockquote>",
    "",
    "یکی از بخش‌ها رو انتخاب کن 👇",
  ].join("\n");
// Commands start each line so Telegram lays them out left-to-right instead of mangling the Persian text.
const HELP = [
  "📦 رهگیر پست",
  "",
  "/add — ثبت مرسوله (کد و صاحبش رو می‌پرسم)",
  "/list — مرسوله‌های در حال پیگیری، با دکمه‌ی حذف",
  "/history — تحویل‌شده‌ها (دیگه چک نمی‌شن ولی نگه داشته می‌شن)",
  "/check — چک فوری همه",
  "/cancel — انصراف از ثبت",
  "",
  "ثبت سریع با یک پیام:",
  "/add 052640518000333720009111 آقای فلانی",
  "",
  "هر ۲۴ ساعت خودکار چک می‌کنم و فقط وقتی چیزی تغییر کنه خبر می‌دم.",
].join("\n");

const hex = async (s) =>
  [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
const norm = (t) => t.replace(/[۰-۹]/g, (c) => c.charCodeAt(0) - 0x6f0).replace(/[٠-٩]/g, (c) => c.charCodeAt(0) - 0x660).trim();
const valid = (c) => /^\d+$/.test(c) && [13, 14, 24].includes(c.length);

const VERSION = "post-tracker 2026-11-07 buttons+history"; // shown at GET / so we can tell which code is live
const tg = async (env, method, body) => {
  const r = await fetch(`https://api.telegram.org/bot${env.TG_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) console.log("telegram error", method, r.status, await r.clone().text()); // visible in the Worker's logs
  return r;
};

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

// Active parcels (still checked daily) or, with history=true, the delivered ones (kept, no longer checked).
async function renderList(env, chat, history = false) {
  const { keys } = await env.KV.list({ prefix: `p:${chat}:` });
  const all = await Promise.all(keys.map((k) => env.KV.get(k.name, "json")));
  const ps = all.filter((p) => !!p.done === history);
  // HTML text: the tracking code is <code> (tap to copy), each parcel sits in a quote block; user text is escaped
  const item = (p) =>
    `<blockquote>${p.done ? "✅" : "⏳"} <b>${esc(p.note || "مرسوله")}</b>\n🔢 <code>${p.code}</code>\n${p.status ? `📍 ${esc(p.status)}` : "هنوز استعلام نشده"}${p.at ? `\n🕒 ${esc(p.at)}` : ""}</blockquote>`;
  if (history)
    return {
      text: ps.length ? `📜 <b>تاریخچه‌ی تحویل‌شده‌ها</b>\n\n${ps.map(item).join("\n")}` : "تاریخچه خالیه؛ هنوز مرسوله‌ای تحویل داده نشده.",
      markup: { inline_keyboard: [[BTN.list, BTN.add]] },
    };
  const rows = ps.map((p) => [{ text: `🗑 ${p.note || p.code.slice(-8)}`, callback_data: `del:${p.code}`, style: "danger" }]);
  return {
    text: ps.length ? `📋 <b>در حال پیگیری</b>\n\n${ps.map(item).join("\n")}\n\nبرای حذف روی 🗑 بزن.` : "چیزی در حال پیگیری نیست.",
    markup: { inline_keyboard: [...rows, [BTN.add, BTN.history]] },
  };
}

// One entry point for typed commands, plain-text answers of the guided /add, and button presses.
async function act(env, ctx, a) {
  const { chat, user, cmd, args } = a;
  const send = (text, markup, extra) => tg(env, "sendMessage", { chat_id: chat, text, reply_markup: markup, ...extra });
  const stateKey = `s:${chat}:${user}`;
  // force_reply + selective makes the asked person's client open a reply to this message, which is also
  // what lets the bot see the answer in a group while Telegram's privacy mode is on.
  const ask = async (text, state, placeholder) => {
    await env.KV.put(stateKey, JSON.stringify(state), { expirationTtl: 600 });
    const name = a.name || "شما";
    return send(`${name}، ${text}`, { force_reply: true, selective: true, input_field_placeholder: placeholder }, {
      entities: [{ type: "text_mention", offset: 0, length: name.length, user: { id: user } }],
      reply_to_message_id: a.replyTo,
    });
  };
  const add = async (code, note) => {
    await env.KV.delete(stateKey);
    const key = `p:${chat}:${code}`;
    if (await env.KV.get(key)) return send("این کد قبلاً ثبت شده.", MENU);
    await env.KV.put(key, JSON.stringify({ chat, code, note, last: 0, done: false, fails: 0 }));
    ctx.waitUntil(dispatch(env, "1"));
    return send(`✅ <b>ثبت شد</b>\n👤 ${esc(note || "—")}\n🔢 <code>${code}</code>\n\n⏳ در حال استعلام؛ نتیجه تا حدود یک دقیقه دیگه می‌رسه.`, MENU, HTML);
  };

  if (a.text !== undefined) { // plain text: continue a guided /add, otherwise ignore
    const st = await env.KV.get(stateKey, "json");
    if (!st) return;
    if (st.step === "note") return add(st.code, a.text.trim());
    const code = norm(a.text);
    return valid(code)
      ? ask("این مرسوله مال کیه؟ اسم یا توضیح بنویس (یا /skip).", { step: "note", code }, "مثلاً آقای فلانی")
      : ask("کد معتبر نیست؛ فقط عدد و ۱۳، ۱۴ یا ۲۴ رقم. دوباره بفرست.", st, "کد رهگیری");
  }
  if (cmd === "skip") {
    const st = await env.KV.get(stateKey, "json");
    return st?.step === "note" ? add(st.code, "") : undefined;
  }
  await env.KV.delete(stateKey); // any other command abandons a half-finished /add

  switch (cmd) {
    case "add": {
      if (!args[0]) return ask("کد رهگیری مرسوله رو بفرست (۱۳، ۱۴ یا ۲۴ رقم) 🔢", { step: "code" }, "کد رهگیری");
      const code = norm(args[0]);
      return valid(code) ? add(code, args.slice(1).join(" ")) : send("کد باید فقط عدد و ۱۳، ۱۴ یا ۲۴ رقم باشد.");
    }
    case "list":
    case "history":
    case "del": { // /del without a code just shows the list, whose buttons delete
      let note = "";
      if (cmd === "del" && args[0]) {
        const key = `p:${chat}:${norm(args[0])}`;
        if (!(await env.KV.get(key))) return send("این کد پیدا نشد.");
        await env.KV.delete(key);
        note = "🗑 حذف شد.\n\n";
      }
      const { text, markup } = await renderList(env, chat, cmd === "history");
      return a.msgId
        ? tg(env, "editMessageText", { chat_id: chat, message_id: a.msgId, text: note + text, reply_markup: markup, ...HTML })
        : send(note + text, markup, HTML);
    }
    case "check":
      ctx.waitUntil(dispatch(env, "0"));
      return send("🔄 چک شروع شد؛ نتیجه تا حدود یک دقیقه دیگه می‌رسه.");
    case "cancel":
      return send("انصراف داده شد.", MENU);
    case "help":
      return send(HELP, MENU);
    case "start":
    case "menu":
      return send(welcome(a.name), MENU, HTML);
  }
}

async function onUpdate(u, env, ctx) {
  const q = u.callback_query;
  const m = q ? q.message : u.message;
  if (!m || !m.from || !ALLOWED.includes(m.chat.id)) return;
  if (q) {
    ctx.waitUntil(tg(env, "answerCallbackQuery", { callback_query_id: q.id })); // stops the button's spinner
    const [cmd, ...args] = (q.data || "").split(":");
    return act(env, ctx, { chat: m.chat.id, user: q.from.id, name: q.from.first_name, msgId: m.message_id, cmd, args });
  }
  const text = m.text || "";
  const a = { chat: m.chat.id, user: m.from.id, name: m.from.first_name, replyTo: m.message_id };
  if (!text.startsWith("/")) return act(env, ctx, { ...a, text });
  const [head, ...args] = text.trim().split(/\s+/);
  const [cmd, at] = head.slice(1).split("@");
  if (at && at.toLowerCase() !== BOT) return; // a command meant for another bot in the group
  return act(env, ctx, { ...a, cmd: cmd.toLowerCase(), args });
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
        await onUpdate(await req.json(), env, ctx);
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
        for (const { key, ...patch } of await req.json()) {
          const cur = await env.KV.get(key, "json");
          if (cur) await env.KV.put(key, JSON.stringify({ ...cur, ...patch })); // skip if deleted meanwhile
        }
        return new Response("ok");
      }
    }
    return new Response(VERSION);
  },
};
