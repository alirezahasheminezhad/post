// Cloudflare Worker: Telegram webhook + Rubika poller for the Iran Post tracker. Paste this whole file into the Worker editor.
// Bindings: KV. Secrets: TG_TOKEN (Telegram bot token), GH_PAT (GitHub token, Actions read+write), RUBIKA_TOKEN (Rubika bot token).
// Optional secrets: WEBHOOK_SECRET / API_SECRET — when set they replace the TG_TOKEN-derived
// secrets, so each one can be rotated on its own; the derived values stay as a fallback.
// Cron trigger (every minute) polls Rubika.
// Allowed chats can also be set with the TG_ALLOWED / RB_ALLOWED Worker vars (comma-separated);
// the literals below stay as a fallback so an existing deployment keeps working.
const TG_ALLOWED = [-1004253298178, 6560822534]; // Telegram group "postban" + owner's private chat
const RB_ALLOWED = ["b0GAGGd0BQTF099f2100cec101a368cf"]; // Rubika private chats (b0…) that may control the bot. Rubika groups can't get buttons, so they only receive notices.
const tgAllowed = (env) => (env.TG_ALLOWED ? String(env.TG_ALLOWED).split(",").map((x) => Number(x.trim())).filter(Boolean) : TG_ALLOWED);
const rbAllowed = (env) => (env.RB_ALLOWED ? String(env.RB_ALLOWED).split(",").map((x) => x.trim()).filter(Boolean) : RB_ALLOWED);
const REPO = "alirezahasheminezhad/post";
const BOT = "posttrackerkalandar_bot";
const DAY = 864e5;
const STUCK = 3, LATE = 10; // days: same place / not delivered yet (same limits as check.py)
const NOTE_MAX = 80; // a parcel name longer than this can push a whole message past Telegram's 4096 cap
const VERSION = "post-tracker 2026-11-18 kv-idle-free"; // shown at GET / so we can tell which code is live

// ---------- small helpers ----------
const hex = async (s) =>
  [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map((b) => b.toString(16).padStart(2, "0")).join("");
// dedicated secrets win; the token-derived value is only a fallback for existing deployments
const webhookSecret = async (env) => env.WEBHOOK_SECRET || (await hex(env.TG_TOKEN + "webhook"));
const apiSecret = async (env) => env.API_SECRET || (await hex(env.TG_TOKEN + "api"));
// constant-time string compare for secrets
const eq = (a, b) => {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
};
const norm = (t) => t.replace(/[۰-۹]/g, (c) => c.charCodeAt(0) - 0x6f0).replace(/[٠-٩]/g, (c) => c.charCodeAt(0) - 0x660).trim();
const valid = (c) => /^\d+$/.test(c) && [13, 14, 24].includes(c.length); // Iran Post code
// shortcut: Tipax code format is unverified, so any 6-30 letters/digits passes; tighten once a real code is seen
const validAny = (c) => valid(c) || /^[A-Za-z0-9]{6,30}$/.test(c);
const CARRIER = { post: "📮 پست", tipax: "🚛 تیپاکس" };
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const fa = (n) => String(n).replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[d]);
const ago = (ms) => { const d = Math.floor((Date.now() - ms) / DAY); return d < 1 ? "امروز" : `${fa(d)} روز پیش`; };
// Rubika has no HTML: keep the text and link targets, drop the tags
const courierLine = (c) => (c && (c.name || c.img) ? `🛵 نامه‌رسان: <b>${esc(String(c.name || "—").slice(0, 60))}</b>${c.img ? ` · <a href="${esc(c.img)}">📷 عکس</a>` : ""}` : null);
// shortcut: 22 digits is the one Tipax contract-number length seen so far; other lengths still need /add
// the question a quoted bot message was asking, rebuilt from its text (see the guided prompts in act)
const stateFromPrompt = (t) => {
  if (t.includes("کد رهگیری مرسوله رو بفرست")) return { step: "code" };
  const code = t.match(/🔢\s*([A-Za-z0-9]{6,30})/)?.[1] || t.match(/کد\s+([A-Za-z0-9]{6,30})\s+رو پیدا/)?.[1];
  return code && t.includes("مال کیه") ? { step: "note", code } : null;
};
const codeIn = (t) => norm(t).match(/(?<!\d)(\d{24}|\d{22}|\d{14}|\d{13})(?!\d)/)?.[1]; // a tracking code anywhere in a message
const parseNote = (t) => ({ tags: [...new Set([...t.matchAll(/#(\S+)/g)].map((x) => x[1].slice(0, 12)))].slice(0, 5), note: t.replace(/#\S+/g, "").replace(/\s+/g, " ").trim().slice(0, NOTE_MAX) });
const plain = (s) =>
  s.replace(/<\/blockquote>/g, "\n").replace(/<a href="([^"]*)">([^<]*)<\/a>/g, "$2: $1").replace(/<[^>]+>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
// Telegram caps a message at 4096 chars: pack whole blocks until the budget runs out, never cut mid-block
const fit = (items, render, budget = 3600) => {
  const out = [];
  let n = 0;
  for (const it of items) {
    const s = render(it);
    if (out.length && n + s.length + 1 > budget) break;
    out.push(s);
    n += s.length + 1;
  }
  return out;
};
const listAll = async (env, prefix) => {
  const keys = [];
  let cursor;
  do {
    const r = await env.KV.list({ prefix, ...(cursor && { cursor }) });
    keys.push(...r.keys);
    cursor = r.list_complete === false ? r.cursor : undefined;
  } while (cursor);
  return keys;
};

// ---------- buttons: one neutral model, rendered per platform ----------
// style: success = green, primary = blue, danger = red (Telegram only; other apps ignore it)
const B = (text, data, style) => ({ text, data, ...(style && { style }) });
const BTN = {
  add: B("📦 ثبت مرسوله جدید", "add", "success"),
  list: B("📋 در حال پیگیری", "list"),
  history: B("📜 تاریخچه", "history"),
  find: B("🔎 جستجو", "find"),
  report: B("📊 گزارش امروز", "report", "primary"),
  export: B("📥 خروجی اکسل", "export"),
  help: B("ℹ️ راهنما", "help"),
};
const NONE = "📭 الان مرسوله‌ای در حال پیگیری نیست؛ چیزی برای چک کردن ندارم.\nبرای شروع یک مرسوله ثبت کن 👇";
const MENU = [[BTN.add], [BTN.list, BTN.history], [BTN.report, BTN.find], [BTN.export, BTN.help]];
const tgKeyboard = (rows) => ({ inline_keyboard: rows.map((r) => r.map(({ text, data, style }) => ({ text, callback_data: data, ...(style && { style }) }))) });
const rbKeypad = (rows) => ({ rows: rows.map((r) => ({ buttons: r.map(({ text, data }) => ({ id: data, type: "Simple", button_text: text })) })) });

const HELP = [
  "📦 <b>رهگیر پست — راهنما</b>",
  "━━━━━━━━━━━━━━━",
  "📦 /add — ثبت مرسوله (کد و صاحبش رو می‌پرسم)",
  "📋 /list — در حال پیگیری",
  "📜 /history — تحویل‌شده‌ها",
  "📊 /report — چک همه + گزارش خلاصه",
  "🔎 /find — جستجو (اسم، کد، برچسب، وضعیت)",
  "📥 /export — فایل اکسل",
  "✖️ /cancel — انصراف",
  "",
  "💡 <b>نکته‌ها</b>",
  "🏷 برچسب: توی اسم بنویس #مشتری — بعداً /list مشتری فقط همون‌ها رو نشون می‌ده.",
  "🔢 کد رهگیری رو هرجا توی یه پیام بفرستی پیداش می‌کنم و ثبتش رو پیشنهاد می‌دم.",
  "",
  "⚡ <b>ثبت سریع با یک پیام:</b>",
  "<code>/add 052640518000333720009111 آقای فلانی #مشتری</code>",
  "",
  "🕣 هر روز ساعت ۸:۳۰ همه‌ی مرسوله‌های در راه چک می‌شن و یه گزارش خلاصه می‌رسه.",
  "✅ تحویل‌شده‌ها یک بار خبر داده می‌شن و بعد فقط توی تاریخچه می‌مونن.",
  "⚠️ اگه مرسوله‌ای ۳ روز توی یه شهر بمونه یا ۱۰ روز از ثبتش بگذره بدون تحویل، هشدار می‌دم.",
  "⌛ بعد از ۹۰ روز بدون تحویل، پیگیری متوقف می‌شه.",
].join("\n");
const welcome = (name) =>
  [
    `👋 سلام <b>${esc(name || "دوست")}</b> عزیز!`,
    "به 📦 <b>رهگیر پست</b> خوش آمدی",
    "",
    "<blockquote>🚚 مرسوله‌هات رو ثبت کن؛ من هر روز ساعت ۸:۳۰ همه رو چک می‌کنم و هر تغییری باشه، همون لحظه خبرت می‌کنم.</blockquote>",
    "",
    "<blockquote expandable>💡 راهنمای سریع — بزن تا باز بشه",
    "📦 <b>ثبت مرسوله</b> · کد رهگیری و اسم صاحبش رو می‌پرسم",
    "📊 <b>گزارش امروز</b> · چک همه + خلاصه‌ی وضعیت",
    "📋 <b>در حال پیگیری</b> · روی هر مرسوله بزنی، جزئیات و همه‌ی مراحلش میاد",
    "📜 <b>تاریخچه</b> · تحویل‌شده‌ها؛ دیگه چک نمی‌شن ولی نگه داشته می‌شن",
    "🔎 <b>جستجو</b> · بین همه‌ی مرسوله‌ها: اسم، کد، برچسب یا وضعیت",
    "🏷 <b>برچسب</b> · توی اسم بنویس #مشتری تا بعداً راحت فیلتر کنی",
    "📥 <b>خروجی اکسل</b> · فایل کامل مرسوله‌ها و ریز مراحل",
    "⚡ <b>ثبت سریع</b> · /add کد اسم</blockquote>",
    "",
    "👇 از منوی زیر شروع کن",
  ].join("\n");

// ---------- platform APIs ----------
const tg = async (env, method, body) => {
  const r = await fetch(`https://api.telegram.org/bot${env.TG_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) console.log("telegram error", method, r.status, await r.clone().text()); // visible in the Worker's logs
  return r;
};
// Every message the bot sends while talking to someone (menus, questions, confirmations, progress bars) is chatter: its id is
// remembered so the next report can sweep it away. The report, status changes and alerts come from the Action and are never tracked.
// Costs one KV put per chatter message (ids expire by themselves after 2 days, Telegram's own deletion limit).
const track = async (env, chat, r) => {
  try {
    const id = (await r.clone().json()).result?.message_id;
    if (id) await env.KV.put(`j:${chat}:${id}`, "1", { expirationTtl: 172800 });
  } catch {} // a tracking miss only leaves one message behind
  return r;
};
const rb = async (env, method, body) => {
  const r = await fetch(`https://botapi.rubika.ir/v3/${env.RUBIKA_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) console.log("rubika error", method, r.status);
  return r;
};
// Starts the GitHub Action that does the real lookup (OCR can't run in a Worker).
const dispatch = (env, inputs) =>
  fetch(`https://api.github.com/repos/${REPO}/actions/workflows/check.yml/dispatches`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${env.GH_PAT}`,
      accept: "application/vnd.github+json",
      "user-agent": "post-tracker-worker",
      "x-github-api-version": "2022-11-28",
    },
    body: JSON.stringify({ ref: "main", inputs }),
  });

// io = what a platform can do: send a message, edit the one a button was pressed on, ask a question
function telegramIO(env, chat, a) {
  const msg = (text, rows) => ({ text, parse_mode: "HTML", ...(rows && { reply_markup: tgKeyboard(rows) }) });
  return {
    send: async (text, rows) => track(env, chat, await tg(env, "sendMessage", { chat_id: chat, ...msg(text, rows) })),
    // progress message: returns a reference the Action uses to keep editing it ("" if Telegram gave no id)
    start: async (text) => {
      const r = await track(env, chat, await tg(env, "sendMessage", { chat_id: chat, ...msg(text) }));
      const id = await r.json().then((j) => j.result?.message_id, () => 0);
      return id ? `tg:${chat}:${id}` : "";
    },
    edit: async (text, rows) =>
      a.msgId ? tg(env, "editMessageText", { chat_id: chat, message_id: a.msgId, ...msg(text, rows) }) : track(env, chat, await tg(env, "sendMessage", { chat_id: chat, ...msg(text, rows) })),
    // force_reply + selective opens a reply to this message on the asked person's client; in a group that's also what lets
    // the bot see the answer while Telegram's privacy mode is on.
    // (no reply_to: the person's command is deleted right after, and the mention alone makes the reply selective)
    ask: async (text, placeholder) => {
      const name = a.name || "شما";
      return track(env, chat, await tg(env, "sendMessage", {
        chat_id: chat,
        text: `${name}، ${text}`,
        reply_markup: { force_reply: true, selective: true, input_field_placeholder: placeholder },
        entities: [{ type: "text_mention", offset: 0, length: name.length, user: { id: a.user } }],
      }));
    },
  };
}
function rubikaIO(env, chat) {
  // Rubika only accepts buttons in a private chat with the user; Rubika can't edit text+keypad in one call, so edit = send anew
  const send = (text, rows) => rb(env, "sendMessage", { chat_id: chat, text: plain(text).slice(0, 4000), ...(rows && !chat.startsWith("g") && { inline_keypad: rbKeypad(rows) }) });
  const start = async (text) => {
    const id = await (await send(text)).json().then((j) => j.data?.message_id, () => 0);
    return id ? `rb:${chat}:${id}` : "";
  };
  return { send, edit: send, start, ask: (text) => send(text) };
}

// edit a message by the "tg:chat:id" / "rb:chat:id" reference the progress flow uses
const editRef = (env, ref, text) => {
  const [kind, chat, id] = ref.split(":");
  return kind === "tg"
    ? tg(env, "editMessageText", { chat_id: Number(chat), message_id: Number(id), text, parse_mode: "HTML" })
    : rb(env, "editMessageText", { chat_id: chat, message_id: id, text: plain(text) });
};

// ---------- the bot: same flows on both platforms ----------
const KNOWN = new Set(["add", "skip", "car", "list", "lt", "find", "history", "v", "del", "dly", "ren", "chk", "check", "report", "export", "cancel", "help", "start", "menu"]);
async function act(env, ctx, a, io) {
  const { chat, user, cmd, args } = a;
  const sk = `s:${chat}:${user}`;
  const key = (c) => `p:${chat}:${c}`;
  const get = (c) => env.KV.get(key(c), "json");
  const mine = async () => {
    const keys = await listAll(env, `p:${chat}:`);
    return (await Promise.all(keys.map((k) => env.KV.get(k.name, "json")))).filter(Boolean);
  };
  // slow job: show a progress message first; the Action animates it from t0 and turns it into the final status
  const BAR0 = "▱▱▱▱▱▱▱▱▱▱ ۰٪";
  const active = async () => (await mine()).filter((p) => !p.done).length;
  const go = async (inputs, text) => {
    const prog = await io.start(`${text}\n\n${BAR0}`);
    const r = await dispatch(env, { ...inputs, ...(prog && { prog, t0: String(Date.now()) }) });
    if (!r.ok) { // dispatch rejected (bad token, GitHub down): don't leave the bar hanging at 0%
      console.log("dispatch failed", r.status, await r.clone().text());
      const err = "⚠️ <b>سرویس چک در دسترس نیست</b>؛ چند دقیقه بعد دوباره امتحان کن.";
      await (prog ? editRef(env, prog, err) : io.send(err));
    }
  };
  const show = (v) => (a.cb ? io.edit(v.text, v.rows) : io.send(v.text, v.rows)); // pressed button: update that message in place
  const ask = async (text, state, placeholder) => {
    await env.KV.put(sk, JSON.stringify(state), { expirationTtl: 600 });
    return io.ask(text, placeholder);
  };
  const icon = (p) => (p.expired ? "⌛" : p.done ? "✅" : "⏳");
  const title = (p) => p.note || "مرسوله";
  const days = (p) => (p.created && p.doneAt ? `⏱ مدت پیگیری: ${fa(Math.max(1, Math.round((p.doneAt - p.created) / DAY)))} روز` : null);

  // HTML text: tracking code is <code> (tap to copy), each parcel sits in a quote block; user text is escaped
  const tagLine = (p) => (p.tags?.length ? `🏷 ${p.tags.map(esc).join(" · ")}` : null);
  const warns = (p) => {
    if (p.done) return [];
    const stuck = p.loc && p.locSince ? Math.floor((Date.now() - p.locSince) / DAY) : 0;
    const late = p.created ? Math.floor((Date.now() - p.created) / DAY) : 0;
    return [stuck >= STUCK ? `⚠️ ${fa(stuck)} روزه توی «${esc(p.loc)}» مونده` : null, late >= LATE ? `⏰ ${fa(late)} روز از ثبت گذشته، هنوز تحویل نشده` : null].filter(Boolean);
  };
  const brief = (p) =>
    `<blockquote>${icon(p)} <b>${esc(title(p))}</b>\n🔢 <code>${p.code}</code> · ${CARRIER[p.carrier] || CARRIER.post}\n${p.status ? `📍 ${esc(p.status)}` : "هنوز استعلام نشده"}` +
    `${p.at ? `\n🕒 ${esc(p.at)}` : ""}${courierLine(p.courier) ? `\n${courierLine(p.courier)}` : ""}${[tagLine(p), ...warns(p)].filter(Boolean).map((l) => `\n${l}`).join("")}${p.done && days(p) ? `\n${days(p)}` : ""}</blockquote>`;
  const open = (p) => [{ text: `🔍 ${p.note || p.code.slice(-8)}`, data: `v:${p.code}` }];

  const listView = async (prefix = "", tag = "") => {
    const act0 = (await mine()).filter((p) => !p.done);
    const ps = act0.filter((p) => !tag || p.tags?.includes(tag)).sort((x, y) => (x.created || 0) - (y.created || 0)).slice(0, 15);
    const texts = fit(ps, brief);
    const tags = [...new Set(act0.flatMap((p) => p.tags || []))].slice(0, 6).map((t) => ({ text: `🏷 ${t}`, data: `lt:${t}` }));
    const chips = [];
    for (let i = 0; i < tags.length; i += 3) chips.push(tags.slice(i, i + 3));
    const head = tag ? `📋 <b>${esc(tag)}# (${fa(act0.filter((p) => p.tags?.includes(tag)).length)})</b>` : `📋 <b>در حال پیگیری (${fa(act0.length)})</b>`;
    const more = ps.length > texts.length ? `\n\nو ${fa(ps.length - texts.length)} مورد دیگه هست؛ با جستجو یا برچسب پیداشون کن.` : "";
    return {
      text: ps.length ? `${prefix}${head}\n\n${texts.join("\n")}${more}\n\nروی هر مرسوله بزن تا جزئیاتش رو ببینی.` : `${prefix}${tag ? `مرسوله‌ای با برچسب «${esc(tag)}» نیست.` : "چیزی در حال پیگیری نیست."}`,
      rows: [...texts.map((_, i) => open(ps[i])), ...chips, tag ? [BTN.list, BTN.add] : [BTN.add, BTN.history]],
    };
  };
  const findView = async (q) => {
    const s = norm(q).toLowerCase();
    const hit = (await mine()).filter((p) => [p.note, p.code, p.status, p.loc, p.courier?.name, ...(p.tags || [])].join(" ").toLowerCase().includes(s));
    const ps = hit.slice(0, 10);
    const texts = fit(ps, brief);
    return {
      text: ps.length ? `🔎 <b>«${esc(q)}» — ${fa(hit.length)} نتیجه</b>\n\n${texts.join("\n")}${hit.length > texts.length ? `\n\nو ${fa(hit.length - texts.length)} مورد دیگه؛ عبارت رو دقیق‌تر کن.` : ""}` : `🔎 چیزی برای «${esc(q)}» پیدا نشد.\nاسم، بخشی از کد، برچسب یا وضعیت رو امتحان کن.`,
      rows: [...texts.map((_, i) => open(ps[i])), [BTN.find, BTN.list]],
    };
  };
  const historyView = async () => {
    const all = (await mine()).filter((p) => p.done).sort((x, y) => (y.doneAt || 0) - (x.doneAt || 0));
    const ps = all.slice(0, 10);
    const texts = fit(ps, brief);
    return {
      text: ps.length
        ? `📜 <b>تاریخچه (${fa(all.length)})</b>\n\n${texts.join("\n")}${all.length > texts.length ? `\n\nو ${fa(all.length - texts.length)} مورد دیگه؛ همه‌ش توی فایل اکسل هست.` : ""}`
        : "تاریخچه خالیه؛ هنوز مرسوله‌ای تحویل داده نشده.",
      rows: [...texts.map((_, i) => open(ps[i])), [BTN.export, BTN.list]],
    };
  };
  const detailView = (p, prefix = "") => {
    const all = p.events || [];
    const evs = fit(all.slice(-12).reverse(), (e) => `${fa(e.index)}) ${esc(e.date)} ${esc(e.time)}\n${esc(String(e.status || "").slice(0, 200))}${e.courier?.name ? `\n🛵 ${esc(String(e.courier.name).slice(0, 60))}` : ""}`, 3000);
    const lines = [
      `${prefix}${icon(p)} <b>${esc(title(p))}</b>`,
      `🔢 <code>${p.code}</code> · ${CARRIER[p.carrier] || CARRIER.post}`,
      "━━━━━━━━━━━━━━━",
      p.expired ? "⌛ منقضی شد (۹۰ روز بدون تحویل)" : p.done ? "✅ تحویل شد" : "⏳ در حال پیگیری",
      p.status ? `📍 ${esc(p.status)}` : "هنوز استعلام نشده",
      p.at ? `🕒 ${esc(p.at)}` : null,
      courierLine(p.courier),
      tagLine(p),
      ...warns(p),
      p.created ? `📅 ثبت: ${ago(p.created)}` : null,
      p.done ? days(p) : null,
      evs.length ? "" : null,
      evs.length ? `<blockquote expandable>🧭 مراحل (${fa(all.length)}، تازه‌ترین بالا)\n${evs.join("\n\n")}${all.length > evs.length ? `\n\n… ${fa(all.length - evs.length)} مرحله‌ی قدیمی‌تر توی فایل اکسل هست.` : ""}</blockquote>` : null,
    ].filter((x) => x !== null);
    const edit = { text: "✏️ ویرایش اسم", data: `ren:${p.code}` };
    return {
      text: lines.join("\n"),
      rows: [
        p.done ? [edit] : [{ text: "🔄 چک الان", data: `chk:${p.code}`, style: "primary" }, edit],
        [{ text: "🗑 حذف", data: `del:${p.code}`, style: "danger" }],
        [{ text: "🔙 بازگشت", data: p.done ? "history" : "list" }],
      ],
    };
  };
  // last step of registering: which carrier is it? The owner text waits under its own key "cs:chat:code" and the code rides in the
  // button data: reading the per-person state key back here returned a stale cached value from the previous step (KV caches reads ~60s)
  const pickCarrier = async (code, text) => {
    await env.KV.delete(sk);
    if (await get(code)) return io.send("این کد قبلاً ثبت شده.", MENU);
    await env.KV.put(`cs:${chat}:${code}`, JSON.stringify({ text }), { expirationTtl: 600 });
    return io.send(`🔢 <code>${code}</code>\nاین مرسوله با کدوم شرکته؟`, [[{ text: CARRIER.post, data: `car:post:${code}`, style: "primary" }, { text: CARRIER.tipax, data: `car:tipax:${code}`, style: "primary" }]]);
  };
  const add = async (code, text, carrier) => {
    await env.KV.delete(sk);
    const { note, tags } = parseNote(text);
    if (await env.KV.get(key(code))) return io.send("این کد قبلاً ثبت شده.", MENU);
    await env.KV.put(key(code), JSON.stringify({ chat, code, carrier, note, tags, created: Date.now(), last: 0, done: false, fails: 0 }));
    return go({ only_new: "1" }, `✅ <b>ثبت شد</b>\n👤 ${esc(note || "—")}${tags.length ? `\n🏷 ${tags.map(esc).join(" · ")}` : ""}\n🔢 <code>${code}</code> · ${CARRIER[carrier]}\n\n⏳ در حال استعلام…`);
  };

  if (KNOWN.has(cmd) && !a.cb) a.eat?.push(a.msgIn); // a typed command has done its job once the answer is out (unknown ones are left alone, the bot stays silent on them)
  if (a.text !== undefined) { // plain text: continue a guided question, otherwise (Rubika private only) show the menu
    let st = await env.KV.get(sk, "json");
    // KV can answer "nothing" for up to a minute after the question was stored (a read cached at another location);
    // an answer quoting the bot's own question carries the same information
    if (!st && a.replyText) st = stateFromPrompt(a.replyText);
    if (st) a.eat?.push(a.msgIn, a.promptId); // an answer to a question: the answer and the answered question both go
    if (!st) {
      const found = codeIn(a.text); // a message that contains a tracking code: offer to register it
      if (found) {
        a.eat?.push(a.msgIn);
        if (await get(found)) return io.send(`🔢 <code>${found}</code>\nاین کد قبلاً ثبت شده.`, [[{ text: "🔍 دیدنش", data: `v:${found}` }]]);
        return ask(`کد <code>${found}</code> رو پیدا کردم 🔎\nاین مرسوله مال کیه؟ اسم بنویس (یا /skip). می‌تونی #برچسب هم بذاری.`, { step: "note", code: found }, "مثلاً آقای فلانی #مشتری");
      }
      return a.rubika ? io.send(welcome(), MENU) : undefined;
    }
    if (st.step === "find") {
      await env.KV.delete(sk);
      const v = await findView(a.text.trim());
      return io.send(v.text, v.rows);
    }
    if (st.step === "note") return pickCarrier(st.code, a.text.trim());
    if (st.step === "ren") {
      const p = await get(st.code);
      await env.KV.delete(sk);
      if (!p) return io.send("این مرسوله پیدا نشد.", MENU);
      const t = parseNote(a.text.trim());
      p.note = t.note;
      if (t.tags.length) p.tags = t.tags;
      await env.KV.put(key(p.code), JSON.stringify(p));
      const v = detailView(p, "✏️ ذخیره شد\n\n");
      return io.send(v.text, v.rows);
    }
    const code = norm(a.text);
    return validAny(code)
      ? ask(`🔢 <code>${code}</code>\nاین مرسوله مال کیه؟ اسم یا توضیح بنویس (یا /skip).`, { step: "note", code }, "مثلاً آقای فلانی")
      : ask("کد معتبر نیست؛ فقط حروف انگلیسی و عدد، بین ۶ تا ۳۰ کاراکتر. دوباره بفرست.", st, "کد رهگیری");
  }
  if (cmd === "skip") {
    const st = await env.KV.get(sk, "json");
    return st?.step === "note" ? pickCarrier(st.code, "") : io.send("الان سؤالی باز نیست که رد بشه.", MENU);
  }
  await env.KV.delete(sk); // any other command abandons a half-finished question

  switch (cmd) {
    case "add": {
      if (!args[0]) return ask("کد رهگیری مرسوله رو بفرست 🔢", { step: "code" }, "کد رهگیری");
      const code = norm(args[0]);
      return validAny(code) ? pickCarrier(code, args.slice(1).join(" ")) : io.send("کد باید فقط حروف انگلیسی و عدد، بین ۶ تا ۳۰ کاراکتر باشد.");
    }
    case "car": { // carrier button pressed: finish the registration saved in the session state
      const [carrier, c] = args;
      const code = norm(c || "");
      const st = await env.KV.get(`cs:${chat}:${code}`, "json");
      if (!st || !CARRIER[carrier]) return io.send("این مرحله منقضی شده؛ دوباره /add رو بزن.", MENU);
      if (carrier === "post" && !valid(code)) return io.send("کد پست باید ۱۳، ۱۴ یا ۲۴ رقم عدد باشد؛ اگر تیپاکسه همون دکمه رو بزن.");
      a.eat?.push(a.msgId); // the question has been answered
      return add(code, st.text, carrier);
    }
    case "list":
      return show(await listView("", (args[0] || "").replace(/^#/, "")));
    case "lt":
      return show(await listView("", args.join(":")));
    case "find": {
      if (!args.length) return ask("چی رو بگردم؟ اسم، بخشی از کد، برچسب یا وضعیت 🔎", { step: "find" }, "مثلاً مشتری");
      return show(await findView(args.join(" ")));
    }
    case "history":
      return show(await historyView());
    case "v": { // parcel detail
      const p = await get(norm(args[0] || ""));
      return p ? show(detailView(p)) : io.send("این مرسوله پیدا نشد.", MENU);
    }
    case "del": {
      const code = norm(args[0] || "");
      const p = code && (await get(code));
      if (!code) return show(await listView());
      if (!p) return io.send("این کد پیدا نشد.");
      if (a.cb) // from a button: ask first
        return show({
          text: `🗑 این مرسوله حذف بشه؟\n<b>${esc(title(p))}</b>\n<code>${p.code}</code>\n\nتاریخچه‌ی این مرسوله هم پاک می‌شه.`,
          rows: [[{ text: "✅ بله، حذف کن", data: `dly:${p.code}`, style: "danger" }, { text: "❌ نه", data: `v:${p.code}` }]],
        });
      await env.KV.delete(key(code)); // typed /del code is explicit enough
      return show(await listView("🗑 حذف شد.\n\n"));
    }
    case "dly": {
      const code = norm(args[0] || "");
      if (!(await get(code))) return io.send("این کد پیدا نشد.");
      await env.KV.delete(key(code));
      return show(await listView("🗑 حذف شد.\n\n"));
    }
    case "ren": {
      const p = await get(norm(args[0] || ""));
      return p ? ask(`اسم یا توضیح جدید برای «${p.note || p.code}» رو بفرست (می‌تونی #برچسب هم بذاری).`, { step: "ren", code: p.code }, "اسم جدید") : io.send("این مرسوله پیدا نشد.", MENU);
    }
    case "chk": {
      const p = await get(norm(args[0] || ""));
      if (!p) return io.send("این مرسوله پیدا نشد.", MENU);
      return go({ force: "1", code: p.code }, `🔄 در حال چک «${esc(title(p))}»…`);
    }
    case "check": // old name, same as the report
    case "report":
      if (!(await active())) return io.send(NONE, [[BTN.add, BTN.history]]);
      return go({ report: "1", to: String(chat) }, "📊 در حال چک همه و ساخت گزارش…");
    case "export":
      if (!(await mine()).length) return io.send("هنوز مرسوله‌ای ثبت نشده؛ برای خروجی اکسل اول یکی ثبت کن.", [[BTN.add]]);
      return go({ export: "1", to: String(chat) }, "📥 در حال ساخت فایل اکسل…");
    case "cancel":
      return io.send("انصراف داده شد.", MENU);
    case "help":
      return io.send(HELP, MENU);
    case "start":
    case "menu":
      return io.send(welcome(a.name), MENU);
  }
}

const parseCmd = (text) => {
  const [head, ...args] = text.trim().split(/\s+/);
  const [cmd, at] = head.slice(1).split("@");
  return { cmd: cmd.toLowerCase(), at, args };
};

async function onTelegram(u, env, ctx) {
  const q = u.callback_query;
  const m = q ? q.message : u.message;
  if (!m || !m.from || !tgAllowed(env).includes(m.chat.id)) return;
  const chat = m.chat.id;
  if (q) {
    ctx.waitUntil(tg(env, "answerCallbackQuery", { callback_query_id: q.id })); // stops the button's spinner
    const [cmd, ...args] = (q.data || "").split(":");
    const eat = [];
    const a = { chat, user: q.from.id, name: q.from.first_name, msgId: m.message_id, cmd, args, cb: true, eat };
    await act(env, ctx, a, telegramIO(env, chat, a));
    const ids = [...new Set(eat.filter(Boolean))];
    if (ids.length) ctx.waitUntil(tg(env, "deleteMessages", { chat_id: chat, message_ids: ids }));
    return;
  }
  const text = m.text || "";
  const quoted = m.reply_to_message?.from?.is_bot ? m.reply_to_message : undefined;
  const eat = []; // message ids to delete once the answer is out (needs the bot to be an admin with "delete messages"; otherwise they just stay)
  const a = { chat, user: m.from.id, name: m.from.first_name, msgIn: m.message_id, promptId: quoted?.message_id, replyText: quoted?.text, eat };
  const done = async (p) => {
    await p;
    const ids = [...new Set(eat.filter(Boolean))];
    if (ids.length) ctx.waitUntil(tg(env, "deleteMessages", { chat_id: chat, message_ids: ids }));
  };
  if (!text.startsWith("/")) return done(act(env, ctx, { ...a, text }, telegramIO(env, chat, a)));
  const { cmd, at, args } = parseCmd(text);
  if (at && at.toLowerCase() !== BOT) return; // a command meant for another bot in the group
  return done(act(env, ctx, { ...a, cmd, args }, telegramIO(env, chat, a)));
}

// Rubika updates (from getUpdates): { type, chat_id, new_message: { sender_id, text, aux_data: { button_id } } }
async function onRubika(u, env, ctx) {
  const up = u.update || u;
  const m = up.new_message || up.inline_message;
  const chat = up.chat_id || m?.chat_id;
  if (!chat || !rbAllowed(env).includes(chat)) return;
  const io = rubikaIO(env, chat);
  const base = { chat, user: m?.sender_id || chat, rubika: true };
  if (up.type === "StartedBot") return act(env, ctx, { ...base, cmd: "start" }, io);
  if (!m) return;
  const data = m.aux_data?.button_id;
  if (data) {
    const [cmd, ...args] = data.split(":");
    return act(env, ctx, { ...base, cmd, args, cb: true }, io);
  }
  const text = m.text || "";
  if (!text.startsWith("/")) return act(env, ctx, { ...base, text }, io);
  const { cmd, args } = parseCmd(text);
  return act(env, ctx, { ...base, cmd, args }, io);
}

// A KV lock here cost ~6 puts per cron tick (~8k/day); the free plan allows 1000 puts/day, so the
// whole account got blocked. Overlap guard is in-memory now; KV is written only when the offset moves.
// shortcut: guard is per isolate, so a cron tick running >60s in another isolate could re-read the same updates; upgrade to a Durable Object lock if that ever shows up.
let rbBusy = false;
async function pollRubika(env, ctx) {
  if (rbBusy) return; // a slow previous cron is still polling; don't process updates twice
  rbBusy = true;
  try {
    let off = await env.KV.get("rb:offset");
    for (let i = 0; i < 5; i++) {
      const r = await (await rb(env, "getUpdates", { limit: 50, ...(off && { offset_id: off }) })).json().catch(() => ({}));
      for (const u of r.data?.updates || []) {
        try {
          await onRubika(u, env, ctx);
        } catch (e) {
          console.log("rubika handler error", e);
        }
      }
      const next = r.data?.next_offset_id;
      if (next && next !== off) {
        off = next;
        if (r.data.updates?.length) await env.KV.put("rb:offset", next); // idle polls never write, even if Rubika moves the offset on its own
      }
      if (i < 4) await new Promise((res) => setTimeout(res, 10000)); // the cron fires once a minute; poll a few times inside it
    }
  } finally {
    rbBusy = false;
  }
}

// ---------- API used by the GitHub Action ----------
const allParcels = async (env) => {
  const keys = await listAll(env, "p:");
  const vals = await Promise.all(keys.map((k) => env.KV.get(k.name, "json")));
  return keys.flatMap((k, i) => (vals[i] ? [{ key: k.name, ...vals[i] }] : [])); // a parcel deleted mid-list is skipped
};

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    if (url.pathname === "/tg" && req.method === "POST") {
      if (!eq(req.headers.get("x-telegram-bot-api-secret-token") || "", await webhookSecret(env)))
        return new Response("forbidden", { status: 403 });
      try {
        await onTelegram(await req.json(), env, ctx);
      } catch (e) {
        console.log("handler error", e); // still answer 200 so Telegram doesn't retry the same update forever
      }
      return new Response("ok");
    }
    if (url.pathname.startsWith("/api/")) {
      if (!eq(req.headers.get("authorization") || "", `Bearer ${await apiSecret(env)}`))
        return new Response("forbidden", { status: 403 });
      if (url.pathname === "/api/parcels") return Response.json((await allParcels(env)).filter((p) => !p.done));
      if (url.pathname === "/api/all") return Response.json(await allParcels(env));
      if (url.pathname === "/api/junk") { // chatter ids for the sweep after a report; reading them also forgets them (?chat= limits to one chat, ?keep= spares one message id)
        const only = url.searchParams.get("chat"), keep = url.searchParams.get("keep");
        const rows = (await listAll(env, "j:")).flatMap((k) => {
          const [, chat, id] = k.name.split(":");
          return (!only || chat === only) && id !== keep ? [{ key: k.name, chat, id: Number(id) }] : [];
        });
        await Promise.all(rows.map((r) => env.KV.delete(r.key)));
        return Response.json(rows.map(({ chat, id }) => ({ chat, id })));
      }
      if (url.pathname === "/api/postcache") { // Iran Post results uploaded by the desktop app (postban/), read by track.py
        const code = url.searchParams.get("code") || "";
        if (!/^\d{13,24}$/.test(code)) return new Response("bad code", { status: 400 });
        if (req.method === "POST") {
          const body = await req.text();
          let events;
          try { events = JSON.parse(body).events; } catch {}
          if (!Array.isArray(events) || !events.length || body.length > 200000) return new Response("bad data", { status: 400 });
          await env.KV.put(`pc:${code}`, body, { expirationTtl: 172800 }); // 2 days: an old answer must not pass as fresh
          return new Response("ok");
        }
        const hit = await env.KV.get(`pc:${code}`, "json");
        return hit ? Response.json(hit) : new Response("not found", { status: 404 });
      }
      if (url.pathname === "/api/update" && req.method === "POST") {
        let rows;
        try {
          rows = await req.json();
        } catch {
          return new Response("bad json", { status: 400 });
        }
        if (!Array.isArray(rows)) return new Response("expected an array", { status: 400 });
        // only the fields check.py is allowed to write, with sane types and sizes:
        // a compromised or buggy caller must not be able to move a parcel to another
        // chat, plant session state, or blow up a KV value with a huge events payload
        const FIELDS = {
          last: "number", fails: "number", locSince: "number", created: "number", doneAt: "number",
          done: "boolean", expired: "boolean", lateNotified: "boolean",
          status: "string", at: "string", loc: "string", stuckFor: "string",
          events: "array", courier: "object",
        };
        for (const row of rows) {
          const { key, ...patch } = row || {};
          if (!key?.startsWith("p:") || JSON.stringify(patch).length > 200000) continue; // only parcel records, bounded size
          const clean = {};
          for (const [f, t] of Object.entries(FIELDS)) {
            if (!(f in patch)) continue;
            const v = patch[f];
            if (t === "array" ? Array.isArray(v) && v.length <= 500 : t === "object" ? v === null || typeof v === "object" : typeof v === t) clean[f] = typeof v === "string" ? v.slice(0, 500) : v;
          }
          const cur = await env.KV.get(key, "json");
          if (cur) await env.KV.put(key, JSON.stringify({ ...cur, ...clean })); // skip if deleted meanwhile
        }
        return new Response("ok");
      }
    }
    return new Response(VERSION);
  },
  async scheduled(event, env, ctx) {
    if (env.RUBIKA_TOKEN && rbAllowed(env).length) await pollRubika(env, ctx);
  },
};
