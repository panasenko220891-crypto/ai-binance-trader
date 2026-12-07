import { test } from "node:test";
import assert from "node:assert/strict";
import worker, { initial, command, signal, enter, settle, Trader } from "./worker.mjs";

const I = 900000, now = 1255*I + 60000;
const PAIR = "X".repeat(24);
const m = (text,id=123,type="private", t=now) => ({ message: {
  text, date: Math.floor(t/1000), from: { id }, chat: { id, type }
}});
const bar = (i, o=100, h=101, l=99, c=100) => [i*I, o,h,l,c];
function storage() {
  const map = new Map();
  return { get: async k => structuredClone(map.get(k)),
    put: async (k,v) => map.set(k,structuredClone(v)) };
}

test("pair a single fresh private Telegram chat; reject other users", () => {
  const s = initial();
  command(s,m("/pair "+PAIR,123,"group"),PAIR,now);
  command(s,m("/pair nope"),PAIR,now);
  command(s,m("/pair "+PAIR,123,"private", now-360000),PAIR,now);
  assert.equal(s.owner,null);
  command(s,m("/pair "+PAIR),PAIR,now);
  assert.equal(s.owner,123);
  command(s,m("/on",456),PAIR,now);
  assert.equal(s.enabled,false);
  command(s,m("/on"),PAIR,now);
  assert.equal(s.enabled,true);
  command(s,m("/off"),PAIR,now);
  assert.equal(s.enabled,false);
});
test("trade signals require contiguous candles", () => {
  const rows = Array.from({length:20},(_,i)=>bar(i));
  assert.equal(signal([...rows,bar(20,100,104,99,104)]),1);
  assert.equal(signal([...rows,bar(20,100,101,96,96)]),-1);
  assert.equal(signal([...rows,bar(21,100,104,99,104)]),0);
});
test("both levels touched: pessimistic stop for long and short", () => {
  for (const side of [1,-1]){
    const s = initial(); s.enabled=true;
    enter(s,"BTCUSDT",side,bar(1),now);
    settle(s,"BTCUSDT",[bar(2,100,120,80)],now);
    assert.match(s.last,/ SL:/);
    assert.ok(s.balance<100);
  }
});
test("position count and daily loss cap", () => {
  const s = initial(); s.enabled=true;
  enter(s,"BTCUSDT",1,bar(1),now);
  enter(s,"ETHUSDT",-1,bar(1),now);
  enter(s,"BNBUSDT",1,bar(1),now);
  assert.equal(Object.keys(s.positions).length,2);
  s.positions={};s.balance=98;
  enter(s,"BNBUSDT",1,bar(1),now);
  assert.equal(Object.keys(s.positions).length,0);
});
test("stop data hole pauses entries without fabricating a fill", () => {
  const s = initial(); s.enabled=true;
  enter(s,"BTCUSDT",1,bar(1),now);
  assert.equal(settle(s,"BTCUSDT",[bar(3,100,120,80)]),false);
  assert.equal(s.enabled,false);
  assert.equal(s.balance,100);
  assert.ok(s.positions.BTCUSDT);
});
test("cron uses persisted owner; processes quote data and queues Telegram alerts", async t => {
  const kv = storage(), fetched = [], sent = [];
  const last = Math.floor(now / I)-1;
  const rows = Array.from({length:20},(_,i)=>bar(last-20+i));
  rows.push(bar(last,100,105,99,104));
  t.mock.method(Date,"now",()=>now);
  t.mock.method(globalThis,"fetch",async (url, options)=>{
    const u = new URL(url); fetched.push(u);
    const json = body => Response.json(body);
    if (u.pathname.endsWith("/getUpdates")) return json({ok:true,result:[
      {update_id:1,...m("/pair "+PAIR)},{update_id:2,...m("/on")}
    ]});
    if (u.pathname.endsWith("/sendMessage")) {
      sent.push(JSON.parse(options.body)); return json({ok:true,result:{}});
    }
    if (u.pathname.endsWith("/exchangeInfo")) return json({symbols:[{
      symbol:"BTCUSDT",status:"TRADING",quoteAsset:"USDT",contractType:"PERPETUAL"
    }]});
    if (u.pathname.endsWith("/ticker/24hr")) return json([{symbol:"BTCUSDT",quoteVolume:"100000000"}]);
    if (u.pathname.endsWith("/klines")) return json(rows.map(v=>[...v,0,v[0]+I-1]));
    throw new Error("Unexpected endpoint");
  });
  const tr = new Trader({storage:kv},{TELEGRAM_BOT_TOKEN:"123456:"+ "x".repeat(26),TELEGRAM_PAIR_CODE:PAIR});
  const namespace = {idFromName: k=>k,get:id=>tr};
  await worker.scheduled({}, {TRADER:namespace});
  const s = await kv.get("paper-v1");
  assert.equal(s.owner,123);
  assert.equal(s.offset,3);
  assert.ok(s.positions.BTCUSDT);
  assert.deepEqual(s.alerts,[]);
  assert.ok(sent.some(x=>x.text.includes("LONG") && x.chat_id===123));
  assert.ok(fetched.every(u=>u.host==="fapi.binance.com" || u.host==="api.telegram.org"));
});
test("public fetch exposes no control route", () => {
  assert.equal(worker.fetch().status,404);
});
