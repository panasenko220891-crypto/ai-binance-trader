const BAR = 900000, FEE = .0005, SLIP = .0003, MAX = 2, TOP = 20;
const TOKEN = /^\d+:[A-Za-z0-9_-]{20,}$/;
const CODE = /^[A-Za-z0-9_-]{20,128}$/;
const SYM = /^[A-Z0-9]{2,30}USDT$/;
const routes = new Set(["exchangeInfo", "ticker/24hr", "klines"]);
const tgRoutes = new Set(["getUpdates", "sendMessage"]);

export function initial() {
  return { owner: null, offset: 0, enabled: false, balance: 100, positions: {},
    day: "", baseline: 100, closed: 0, last: "", slot: -1, alerts: [],
    status: "ще не перевірено", checked: 0 };
}
function day(s, now) {
  const d = new Date(now).toISOString().slice(0, 10);
  if (s.day !== d) { s.day = d; s.baseline = s.balance; }
}
function locked(s) { return s.balance <= s.baseline * .98; }
function money(x) { return x.toFixed(2); }
function price(x) { return Number(x.toPrecision(8)).toString(); }
function queue(s, text) { if (s.owner) s.alerts = [...s.alerts.slice(-39), text]; }

export function command(s, update, code, now) {
  const m = update?.message, uid = m?.chat?.id;
  if (!Number.isSafeInteger(uid) || uid <= 0 || m.chat.type !== "private" ||
      m.from?.id !== uid || m.from?.is_bot || typeof m.text !== "string" ||
      typeof m.date !== "number" || now - m.date * 1000 > 300000 ||
      m.date * 1000 - now > 60000) return;
  const parts = m.text.trim().split(/\s+/u), cmd = parts[0]?.toLowerCase();
  if (!s.owner) {
    if (cmd === "/pair" && parts.length === 2 && CODE.test(parts[1]) && CODE.test(code)) {
      let diff = code.length ^ parts[1].length;
      for (let i = 0; i < code.length; i++) diff |= code.charCodeAt(i) ^ (parts[1].charCodeAt(i) || 0);
      if (diff === 0) { s.owner = uid; queue(s, "Чат прив’язано. Видали повідомлення з кодом. /on /off /status"); }
    }
    return;
  }
  if (uid !== s.owner) return;
  if (cmd === "/on" || cmd === "/enable") {
    s.enabled = true;
    queue(s, "🧪 ДЕМО увімкнено. Реальні ордери неможливі.");
  } else if (cmd === "/off" || cmd === "/disable") {
    s.enabled = false;
    queue(s, "Нові входи на паузі. Стопи й тейки відкритих демопозицій перевіряються далі.");
  } else if (cmd === "/status") {
    day(s, now);
    const pos = Object.entries(s.positions)
      .map(([sym, p]) => sym + (p.side === 1 ? " LONG" : " SHORT")).join(", ") || "немає";
    queue(s, "🧪 ДЕМО | Нові входи: " + (s.enabled ? "увімкнено" : "вимкнено") +
      (locked(s) ? " (денний ліміт)" : "") + "\nБаланс закритих угод: " + money(s.balance) +
      " USDT\nПозиції: " + pos + "\nЗакрито: " + s.closed + "\nОстання: " +
      (s.last || "немає") + "\nДані Binance: " + s.status);
  } else if (cmd === "/start" || cmd === "/help") {
    queue(s, "/on — почати демо\n/off — вимкнути нові входи\n/status — баланс і позиції");
  }
}

export function signal(bars) {
  const b = bars.slice(-21);
  if (b.length !== 21 || b.slice(1).some((v, i) => v[0] - b[i][0] !== BAR)) return 0;
  const end = b.pop()[4];
  return end > Math.max(...b.map(x => x[2])) ? 1 :
    end < Math.min(...b.map(x => x[3])) ? -1 : 0;
}
export function enter(s, sym, side, bar, now) {
  day(s, now);
  if (!s.enabled || locked(s) || ![-1, 1].includes(side) || !SYM.test(sym) ||
      sym in s.positions || Object.keys(s.positions).length >= MAX) return;
  const mark = bar[4];
  if (!Number.isFinite(mark) || mark <= 0) return;
  const e = mark * (1 + side * SLIP), stop = e * (1 - side * .012), take = e * (1 + side * .024);
  const used = Object.values(s.positions).reduce((a, p) => a + p.entry * p.qty, 0);
  const qty = Math.min(s.balance * .005 / (Math.abs(e - stop) + e * (2 * FEE + SLIP)),
    (s.balance * .5) / e, (s.balance - used) / e);
  if (!(qty * e >= 5)) return;
  s.positions[sym] = { side, entry: e, stop, take, qty, last: bar[0] };
  queue(s, "🧪 ДЕМО " + sym + (side === 1 ? " LONG" : " SHORT") + "\nВхід: " + price(e) +
    " | SL: " + price(stop) + " | TP: " + price(take) + "\nРозмір: " + money(e * qty) + " USDT");
}

export function settle(s, sym, bars) {
  const p = s.positions[sym];
  for (const [stamp, open, hi, lo] of bars) {
    if (stamp <= p.last) continue;
    if (stamp !== p.last + BAR) {
      if (!p.gap) queue(s, "⚠️ " + sym + ": пропуск свічок. Нові входи призупинено.");
      p.gap = true; s.enabled = false; return false;
    }
    p.last = stamp; delete p.gap;
    const stopped = p.side === 1 ? lo <= p.stop : hi >= p.stop;
    const taken = p.side === 1 ? hi >= p.take : lo <= p.take;
    if (!stopped && !taken) continue;
    const level = stopped ? (p.side === 1 ? Math.min(p.stop, open) : Math.max(p.stop, open)) : p.take;
    const fill = level * (1 - p.side * SLIP);
    const pnl = p.qty * (p.side * (fill - p.entry) - FEE * (fill + p.entry));
    s.balance += pnl; s.closed++;
    s.last = sym + (stopped ? " SL: " : " TP: ") + (pnl >= 0 ? "+" : "") + money(pnl) + " USDT";
    delete s.positions[sym];
    queue(s, "🧪 ДЕМО " + s.last + ". Баланс: " + money(s.balance) + " USDT.");
    return true;
  }
  return !p.gap;
}

class Upstream extends Error { constructor(code) { super("upstream"); this.code = code; } }
async function request(url, body) {
  const r = await fetch(url, {
    redirect: "error", signal: AbortSignal.timeout(6000),
    ...(body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {})
  });
  if (!r.ok) throw new Upstream(r.status);
  return r.json();
}
async function market(route, args = {}) {
  if (!routes.has(route)) throw new Error("market path");
  const u = new URL("https://fapi.binance.com/fapi/v1/" + route);
  for (const [k,v] of Object.entries(args)) u.searchParams.set(k, v);
  return request(u);
}
async function tg(token, method, params) {
  if (!tgRoutes.has(method) || !TOKEN.test(token)) throw new Error("Telegram config");
  const r = await request("https://api.telegram.org/bot" + token + "/" + method, params);
  if (!r.ok) throw new Upstream(r.error_code || 0);
  return r.result;
}

async function ranked(storage, now) {
  let cache = await storage.get("contracts");
  if (!cache || cache.at + 21600000 < now) {
    const x = await market("exchangeInfo");
    cache = { at: now, names: x.symbols.filter(v => v.status === "TRADING" &&
      v.quoteAsset === "USDT" && v.contractType === "PERPETUAL" && SYM.test(v.symbol)).map(v => v.symbol) };
    await storage.put("contracts", cache);
  }
  const listed = new Set(cache.names);
  const xs = await market("ticker/24hr");
  return xs.filter(v => listed.has(v.symbol) && +v.quoteVolume >= 10000000)
    .sort((a,b) => +b.quoteVolume - +a.quoteVolume).slice(0,TOP).map(v => v.symbol);
}
async function candles(sym, now) {
  const xs = await market("klines", { symbol: sym, interval: "15m", limit: 100 });
  return xs.filter(v => +v[6] < now).map(v => v.slice(0, 5).map(Number))
    .filter(v => v.length === 5 && v.every(Number.isFinite) && v.slice(1).every(x => x > 0));
}

export async function scan(s, storage, now) {
  day(s, now);
  const slot = Math.floor(now / BAR), last = (slot - 1) * BAR;
  const want = s.enabled && !locked(s) && s.slot !== slot && now % BAR <= 180000;
  const open = Object.keys(s.positions);
  if (!(open.length || want)) return;
  let list = [], code = null;
  if (want && open.length < MAX) {
    try { list = await ranked(storage, now); }
    catch (e) { code = e?.code || "мережа"; }
  }
  const symbols = [...new Set([...open, ...list])];
  const table = new Map();
  for (let i = 0; i < symbols.length; i += 6) {
    await Promise.all(symbols.slice(i, i+6).map(async sym => {
      try { table.set(sym, await candles(sym, now)); }
      catch (e) { code = e?.code || "мережа"; }
    }));
  }
  let ready = true;
  for (const sym of open) {
    const bars = table.get(sym);
    if (!bars?.length || bars.at(-1)[0] !== last) { ready = false; continue; }
    if (!settle(s, sym, bars)) ready = false;
  }
  if (want && ready && list.length && !code && table.size) {
    s.slot = slot;
    for (const sym of list) {
      if (open.includes(sym)) continue;
      const b = table.get(sym);
      if (b?.at(-1)?.[0] === last) enter(s, sym, signal(b), b.at(-1), now);
    }
  }
  if (code !== null) {
    const status = "недоступні (" + code + ")";
    if (s.status !== status) queue(s, "⚠️ Binance: " + status + ". На неповних даних нових входів немає.");
    s.status = status;
  } else if (table.size) {
    s.status = "отримано публічні свічки";
  }
  s.checked = now;
}

export class Trader {
  constructor(ctx, env) { this.storage = ctx.storage; this.env = env; this.active = null; }
  fetch() {
    if (this.active) return new Response("Already running", {status: 202});
    this.active = this.tick().finally(() => { this.active = null; });
    return this.active;
  }
  async tick() {
    const token = this.env.TELEGRAM_BOT_TOKEN, code = this.env.TELEGRAM_PAIR_CODE;
    if (!TOKEN.test(token ?? "") || !CODE.test(code ?? "")) return new Response("Secrets missing", {status: 503});
    const s = await this.storage.get("paper-v1") ?? initial();
    const now = Date.now();
    try {
      const updates = await tg(token, "getUpdates", { offset: s.offset, limit: 20, timeout: 0, allowed_updates: ["message"] });
      for (const u of updates) {
        if (!Number.isSafeInteger(u.update_id) || u.update_id < s.offset) continue;
        command(s, u, code, now);
        s.offset = u.update_id + 1;
      }
    } catch(e) { console.warn("Telegram polling unavailable:", e?.code || "network"); }
    await this.storage.put("paper-v1", s);
    if (s.enabled || Object.keys(s.positions).length) {
      await scan(s, this.storage, now);
      await this.storage.put("paper-v1", s);
    }
    for (let i = 0; i < 10 && s.owner && s.alerts.length; i++) {
      try { await tg(token, "sendMessage", { chat_id: s.owner, text: s.alerts[0] }); }
      catch (e) { console.warn("Telegram delivery unavailable:", e?.code || "network"); break; }
      s.alerts.shift();
      await this.storage.put("paper-v1", s);
    }
    return new Response("ok");
  }
}

export default {
  fetch() { return new Response("Not found", { status: 404 }); },
  async scheduled(_event, env) {
    const tr = env.TRADER.get(env.TRADER.idFromName("paper-trader-single"));
    const r = await tr.fetch("https://internal/tick");
    if (!r.ok) console.warn("Paper tick unavailable:", r.status);
  }
};
