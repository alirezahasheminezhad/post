// Cloudflare Worker: dashboard API for PostBan (parcel tracker admin panel).
// Secrets (Cloudflare → Workers & Pages → post-dash → Settings → Variables and Secrets):
//   DASH_TOKEN  required — Bearer token the dashboard UI must send on every request.
//   GH_PAT      optional — GitHub token (repo: post, Actions: Read and write) needed only for /dispatch.
// Bindings: KV (parcel records, key "p:<chat>:<code>").
// Synced from the live deployment on Cloudflare; edit here and redeploy via Dashboard, or vice versa.

const H = {'access-control-allow-origin': '*', 'access-control-allow-headers': 'authorization,content-type', 'access-control-allow-methods': 'GET,POST,OPTIONS', 'access-control-max-age': '86400'};
const J = (d, s = 200) => new Response(JSON.stringify(d), {status: s, headers: Object.assign({'content-type': 'application/json'}, H)});
const eq = (a, b) => { if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false; let d = 0; for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i); return d === 0; };
const norm = t => String(t || '').replace(/[۰-۹]/g, c => c.charCodeAt(0) - 0x6f0).replace(/[٠-٩]/g, c => c.charCodeAt(0) - 0x660).replace(/\s/g, '');
const okCode = (c, car) => car === 'post' ? (/^\d+$/.test(c) && [13, 14, 24].includes(c.length)) : /^[A-Za-z0-9]{6,30}$/.test(c);
const KEY = /^p:-?\d+:[A-Za-z0-9]+$/;
const tagsOf = a => [...new Set((Array.isArray(a) ? a : []).map(x => String(x).replace(/^#/, '').trim().slice(0, 12)).filter(Boolean))].slice(0, 5);
const GH = 'https://api.github.com/repos/alirezahasheminezhad/post/actions/workflows/check.yml/dispatches';
async function all(env) {
  const keys = []; let cur;
  do { const r = await env.KV.list({prefix: 'p:', ...(cur && {cursor: cur})}); keys.push(...r.keys); cur = r.list_complete === false ? r.cursor : undefined; } while (cur);
  const v = await Promise.all(keys.map(k => env.KV.get(k.name, 'json')));
  return keys.flatMap((k, i) => v[i] ? [Object.assign({key: k.name}, v[i])] : []);
}
const handler = {
  async fetch(req, env) {
    if (req.method === 'OPTIONS') return new Response(null, {status: 204, headers: H});
    if (!env.DASH_TOKEN || !eq(req.headers.get('authorization') || '', 'Bearer ' + env.DASH_TOKEN)) return J({error: 'forbidden'}, 403);
    const p = new URL(req.url).pathname;
    if (p === '/parcels' && req.method === 'GET') return J({now: Date.now(), parcels: await all(env)});
    if (p === '/ping' && req.method === 'GET') return J({ok: true, dispatch: !!env.GH_PAT});
    if (req.method !== 'POST') return J({error: 'not found'}, 404);
    let b; try { b = await req.json(); } catch { return J({error: 'bad json'}, 400); }
    if (p === '/dispatch') {
      if (!env.GH_PAT) return J({error: 'توکن GitHub هنوز روی سرور تنظیم نشده (GH_PAT)'}, 501);
      const inputs = {};
      if (b.force) inputs.force = '1';
      if (b.code) { const c = norm(b.code); if (!/^[A-Za-z0-9]{6,30}$/.test(c)) return J({error: 'کد نامعتبر'}, 400); inputs.code = c; }
      const r = await fetch(GH, {method: 'POST', headers: {Authorization: 'Bearer ' + env.GH_PAT, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'post-dash', 'Content-Type': 'application/json'}, body: JSON.stringify({ref: 'main', inputs})});
      if (r.status !== 204) return J({error: [401, 403, 404].includes(r.status) ? 'توکن GitHub معتبر نیست یا دسترسی Actions ندارد' : 'GitHub ' + r.status}, 502);
      return J({ok: true});
    }
    if (p === '/add') {
      const carrier = b.carrier === 'tipax' ? 'tipax' : 'post', code = norm(b.code);
      if (!okCode(code, carrier)) return J({error: 'کد نامعتبر است'}, 400);
      const chat = Number(env.DASH_CHAT || 6560822534), key = 'p:' + chat + ':' + code;
      if (await env.KV.get(key)) return J({error: 'این کد قبلا ثبت شده'}, 409);
      const note = String(b.note || '').replace(/#\S+/g, '').trim().slice(0, 80);
      const tags = tagsOf([...String(b.note || '').matchAll(/#(\S+)/g)].map(x => x[1]).concat(b.tags || []));
      await env.KV.put(key, JSON.stringify({chat, code, carrier, note, tags, created: Date.now(), last: 0, done: false, fails: 0}));
      return J({ok: true, key});
    }
    if (p === '/restore') {
      const r = b.record;
      if (!r || typeof r !== 'object' || !Number.isFinite(Number(r.chat)) || !/^[A-Za-z0-9]{6,30}$/.test(String(r.code))) return J({error: 'bad record'}, 400);
      const key = 'p:' + Number(r.chat) + ':' + r.code;
      if (await env.KV.get(key)) return J({ok: true, key});
      const s = JSON.stringify(r); if (s.length > 200000) return J({error: 'too big'}, 400);
      await env.KV.put(key, s); return J({ok: true, key});
    }
    const key = String(b.key || '');
    if (!KEY.test(key)) return J({error: 'bad key'}, 400);
    const cur = await env.KV.get(key, 'json');
    if (!cur) return J({error: 'پیدا نشد'}, 404);
    if (p === '/delete') { await env.KV.delete(key); return J({ok: true}); }
    if (p === '/rename') { cur.note = String(b.note || '').slice(0, 80); await env.KV.put(key, JSON.stringify(cur)); return J({ok: true}); }
    if (p === '/edit') {
      if ('note' in b) cur.note = String(b.note || '').slice(0, 80);
      if ('tags' in b) cur.tags = tagsOf(b.tags);
      if (b.carrier === 'post' || b.carrier === 'tipax') { if (!okCode(cur.code, b.carrier)) return J({error: 'کد با این شرکت سازگار نیست'}, 400); cur.carrier = b.carrier; }
      await env.KV.put(key, JSON.stringify(cur)); return J({ok: true});
    }
    if (p === '/done') {
      if (b.done) { cur.done = true; cur.doneAt = Date.now(); } else { cur.done = false; cur.expired = false; delete cur.doneAt; }
      await env.KV.put(key, JSON.stringify(cur)); return J({ok: true});
    }
    return J({error: 'not found'}, 404);
  },
};

export default handler;
