import os
import httpx
from telegram.ext import Application, CommandHandler
OWNER = int(os.environ["TELEGRAM_OWNER_ID"])
enabled = False
async def allowed(update):
    return update.effective_user.id == OWNER and update.effective_chat.type == "private"
async def status(update, context):
    if not await allowed(update): return
    await update.message.reply_text(f"Paper mode | Scanner: {'ON' if enabled else 'OFF'} | Initial virtual balance: 100 USDT | No orders implemented")
async def start(update, context):
    if not await allowed(update): return
    await update.message.reply_text("/status /enable /disable /market")
async def enable(update, context):
    global enabled
    if not await allowed(update): return
    enabled = True
    await update.message.reply_text("Market queries enabled. No automated orders.")
async def disable(update, context):
    global enabled
    if not await allowed(update): return
    enabled = False
    await update.message.reply_text("Market queries disabled.")
async def market(update, context):
    if not await allowed(update): return
    if not enabled:
        await update.message.reply_text("Use /enable first.")
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get("https://fapi.binance.com/fapi/v1/ticker/24hr")
            response.raise_for_status()
            rows = sorted((r for r in response.json() if r["symbol"].endswith("USDT")), key=lambda r: float(r["quoteVolume"]), reverse=True)[:10]
        await update.message.reply_text("\n".join(f'{r["symbol"]}: {r["lastPrice"]} ({r["priceChangePercent"]}%)' for r in rows))
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        await update.message.reply_text("Market data unavailable.")
def main():
    app = Application.builder().token(os.environ["TELEGRAM_BOT_TOKEN"]).build()
    for name, handler in [("start",start),("status",status),("enable",enable),("disable",disable),("market",market)]:
        app.add_handler(CommandHandler(name,handler))
    app.run_polling(drop_pending_updates=True)
if __name__ == "__main__":
    main()
