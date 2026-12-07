"""Telegram paper-trading worker. No authenticated Binance endpoints."""
import concurrent.futures
import datetime
import hmac
import json
import math
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request

BINANCE = "https://fapi.binance.com"
INTERVAL = 900_000
RISK = .005
FEE = .0005
SLIP = .0003
MAX_POS = 2
TOP = 20
DAY_LIMIT = .02


class RemoteError(Exception):
    pass


def request(host, path, *, query=None, post=None, timeout=8):
    if query:
        path += "?" + urllib.parse.urlencode(query)
    data = None if post is None else json.dumps(post).encode()
    req = urllib.request.Request(host + path, data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.load(res)
    except urllib.error.HTTPError as exc:
        raise RemoteError(f"HTTP {exc.code}") from None
    except (ValueError, OSError):
        raise RemoteError("network or response error") from None


def market(path, **query):
    return request(BINANCE, "/fapi/v1/" + path, query=query)


def telegram(token, method, **params):
    allowed = {"getMe", "getUpdates", "sendMessage", "getWebhookInfo"}
    if method not in allowed:
        raise ValueError("invalid method")
    res = request("https://api.telegram.org", "/bot" + token + "/" + method,
                  post=params, timeout=14)
    if not res.get("ok"):
        raise RemoteError("Telegram rejected request")
    return res["result"]


def initial():
    return dict(owner=None, offset=0, enabled=False, cash=100., positions={},
                day=None, day_base=100., last_scan=0,
                trades=0, last_result=None)


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        row = self.db.execute("SELECT data FROM state WHERE id=1").fetchone()
        self.s = initial() if row is None else json.loads(row[0])
        self.s["enabled"] = False
        self.save()

    def save(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO state VALUES (1, ?)", (json.dumps(self.s),))


def candles(sym):
    now = int(time.time()*1000)
    rows = market("klines", symbol=sym, interval="15m", limit=100)
    return [(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4])) for k in rows
            if int(k[6]) < now]


def universe():
    candidates = {x["symbol"] for x in market("exchangeInfo")["symbols"]
                  if x["status"] == "TRADING" and x["quoteAsset"] == "USDT"
                  and x["contractType"] == "PERPETUAL"}
    ranked = [(float(x["quoteVolume"]), x["symbol"]) for x in market("ticker/24hr")
              if x["symbol"] in candidates and float(x["quoteVolume"]) >= 10_000_000]
    return [sym for _, sym in sorted(ranked, reverse=True)[:TOP]]


def signal(rows):
    if len(rows) < 22:
        return 0
    prev = rows[-21:-1]
    close = rows[-1][4]
    if close > max(k[2] for k in prev):
        return 1
    if close < min(k[3] for k in prev):
        return -1
    return 0


def rotate_day(s):
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    if s["day"] != today:
        s["day"], s["day_base"] = today, s["cash"]


def entry(s, sym, side, bar):
    rotate_day(s)
    cash = s["cash"]
    if (not s["enabled"] or not side or sym in s["positions"] or cash <= 0
            or len(s["positions"]) >= MAX_POS or cash <= s["day_base"]*(1-DAY_LIMIT)):
        return
    stamp, _, _, _, price = bar
    if not math.isfinite(price) or price <= 0:
        return
    fill = price * (1 + side*SLIP)
    stop = fill*(1-.012*side)
    take = fill*(1+.024*side)
    exposure = sum(p["entry"]*p["qty"] for p in s["positions"].values())
    size = min((cash*RISK)/(abs(fill-stop)+fill*(2*FEE+SLIP)),
               (cash*.5)/fill, max(0., cash-exposure)/fill)
    if size*fill < 5.:
        return
    s["positions"][sym] = dict(side=side, entry=fill, stop=stop, take=take,
                               qty=size, last=stamp)
    return (f"🧪 ДЕМО {sym} {'LONG' if side == 1 else 'SHORT'}"
            f"\nВхід {fill:.8g} | SL {stop:.8g} | TP {take:.8g}"
            f"\nУмовний розмір {size*fill:.2f} USDT.")


def exit_position(s, sym, rows):
    p = s["positions"][sym]
    side = p["side"]
    future = [r for r in rows if r[0] > p["last"]]
    if not future:
        return
    if future[0][0] != p["last"] + INTERVAL:
        return f"⚠️ {sym}: пропуск історії. Нові входи призупинено; позицію не закрито."
    for stamp, op, hi, lo, _ in future:
        if stamp != p["last"] + INTERVAL:
            return f"⚠️ {sym}: пропуск історії. Нові входи призупинено; позицію не закрито."
        p["last"] = stamp
        stopped = lo <= p["stop"] if side == 1 else hi >= p["stop"]
        taken = hi >= p["take"] if side == 1 else lo <= p["take"]
        if not (stopped or taken):
            continue
        if stopped:  # If both touched, pessimistically take the stop.
            level = min(p["stop"], op) if side == 1 else max(p["stop"], op)
        else:
            level = p["take"]
        fill = level*(1-side*SLIP)
        pnl = p["qty"]*(side*(fill-p["entry"])-FEE*(fill+p["entry"]))
        s["cash"] += pnl
        s["trades"] += 1
        reason = "SL" if stopped else "TP"
        s["last_result"] = f"{sym} {reason}: {pnl:+.2f} USDT"
        del s["positions"][sym]
        return f"🧪 ДЕМО {sym} {reason}: {pnl:+.2f} USDT. Баланс {s['cash']:.2f} USDT."


def command(s, update, pair_code):
    msg = update.get("message", {})
    chat, sender = msg.get("chat", {}), msg.get("from", {})
    if (chat.get("type") != "private" or chat.get("id") != sender.get("id")
            or sender.get("is_bot") or time.time()-msg.get("date", 0) > 300):
        return
    uid = chat["id"]
    fields = msg.get("text", "").strip().split(maxsplit=1)
    if not fields:
        return
    raw, _, target = fields[0].partition("@")
    if target and target.lower() != os.getenv("BOT_USERNAME", "").lower():
        return
    cmd = raw.lower()
    arg = fields[1] if len(fields) == 2 else ""
    if s["owner"] is None:
        if cmd == "/pair" and hmac.compare_digest(arg.encode("utf-8"), pair_code.encode("utf-8")):
            s["owner"] = uid
            return uid, "Прив’язано цей чат. Видали повідомлення з кодом. /on, /off, /status."
        return
    if uid != s["owner"]:
        return
    if cmd == "/on":
        s["enabled"] = True
        return uid, "ДЕМО увімкнено. Реальні ордери неможливі."
    if cmd == "/off":
        s["enabled"] = False
        return uid, "Нові входи вимкнено. Відкриті демопозиції далі перевіряються за SL/TP."
    if cmd == "/status":
        rotate_day(s)
        pos = ", ".join(f"{k} {'LONG' if v['side']==1 else 'SHORT'}"
                        for k, v in s["positions"].items()) or "немає"
        status = "увімкнено" if s["enabled"] else "вимкнено"
        locked = s["cash"] <= s["day_base"]*(1-DAY_LIMIT)
        return uid, (f"🧪 ДЕМО; нові входи: {status}"
                     f"{' (денний ліміт)' if locked else ''}"
                     f"\nРеалізований баланс: {s['cash']:.2f} USDT"
                     f"\nПозиції: {pos}\nЗакритих угод: {s['trades']}\n"
                     f"Остання угода: {s['last_result'] or 'немає'}")
    if cmd in {"/start", "/help"}:
        return uid, "/on — запуск демо\n/off — пауза нових входів\n/status — підсумок"


def scan(store, token, pool):
    s = store.s
    stamp = int(time.time()*1000)
    slot = stamp//INTERVAL
    new_slot = slot != s["last_scan"]
    syms = list(s["positions"])
    if new_slot and s["enabled"] and len(syms) < MAX_POS:
        try:
            syms.extend(sym for sym in universe() if sym not in s["positions"])
        except RemoteError:
            if not syms:
                raise
    fetched = {}
    pages = {pool.submit(candles, sym): sym for sym in syms}
    for fut in concurrent.futures.as_completed(pages):
        try:
            fetched[pages[fut]] = fut.result()
        except RemoteError:
            pass
    messages = []
    was_open = set(s["positions"])
    for sym in was_open:
        if sym in fetched:
            notice = exit_position(s, sym, fetched[sym])
            if notice:
                if notice.startswith("⚠️"):
                    if s["enabled"]:
                        messages.append(notice)
                    s["enabled"] = False
                else:
                    messages.append(notice)
    # Don't enter on missing/stale data for an existing position.
    last_closed = (stamp//INTERVAL-1)*INTERVAL
    ready = all(fetched.get(k) and fetched[k][-1][0] == last_closed for k in was_open)
    if new_slot and s["enabled"] and ready and fetched and stamp % INTERVAL >= 10_000:
        s["last_scan"] = slot
        if 10_000 <= stamp % INTERVAL <= 120_000:
            for sym in syms:
                rows = fetched.get(sym)
                if sym in was_open or not rows or rows[-1][0] != last_closed:
                    continue
                notice = entry(s, sym, signal(rows) if all(b[0]-a[0]==INTERVAL
                               for a,b in zip(rows[-22:-1],rows[-21:])) else 0, rows[-1])
                if notice:
                    messages.append(notice)
    store.save()
    for notice in messages:
        telegram(token, "sendMessage", chat_id=s["owner"], text=notice)


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    pair = os.environ.get("TELEGRAM_PAIR_CODE", "")
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", token) or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", pair):
        raise SystemExit("Set TELEGRAM_BOT_TOKEN and a random 20+ character TELEGRAM_PAIR_CODE.")
    data = os.environ.get("PAPER_DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or "."
    os.makedirs(data, exist_ok=True)
    store = Store(os.path.join(data, "paper.sqlite3"))
    try:
        identity = telegram(token, "getMe")
        if telegram(token, "getWebhookInfo").get("url"):
            raise SystemExit("An existing webhook is active. Keep it or disable it yourself before polling.")
    except RemoteError as exc:
        raise SystemExit(f"Telegram startup failed: {exc}") from None
    os.environ["BOT_USERNAME"] = identity["username"]
    print(f"Started @{identity['username']} in PAPER mode; use one worker only.", flush=True)
    scan_after = 0.
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        while True:
            try:
                updates = telegram(token, "getUpdates", offset=store.s["offset"],
                                   timeout=5, allowed_updates=["message"])
                for update in updates:
                    reply = command(store.s, update, pair)
                    store.s["offset"] = update["update_id"] + 1
                    store.save()
                    if reply:
                        uid, response = reply
                        telegram(token, "sendMessage", chat_id=uid, text=response)
                if (store.s["positions"] or store.s["enabled"]) and time.monotonic() >= scan_after:
                    scan_after = time.monotonic() + 35
                    scan(store, token, pool)
            except RemoteError as exc:
                print(f"External service temporarily unavailable: {exc}", flush=True)
                time.sleep(8)


if __name__ == "__main__":
    main()
