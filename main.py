"""
AUTO-BUY v7.4 — PYROFORK
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Deteksi rarity berdasarkan emoji pertama di baris nama ikan:
- SECRET       = ✨ (baris diawali ✨)
- SECRET SHINY = 🌟 (baris diawali 🌟)
- CELESTIAL    = ☀️ (baris diawali ☀️)

Flow:
1. Ikan muncul di channel → cek emoji rarity → harga ≤ budget
2. Extract "buy_XXXXX" dari URL tombol
3. Kirim "/start buy_XXXXX" ke @fish_it_market_bot
4. Bot reply minta konfirmasi → auto klik "Ya, Beli Sekarang!"
5. Selesai. Full auto.
"""

import os
import re
import time
import asyncio
from pyrogram import Client, filters, idle
from pyrogram.types import Message
from pyrogram.errors import FloodWait, RPCError
from pyrogram.handlers import MessageHandler, EditedMessageHandler

# ━━━ CONFIG ━━━
API_ID = int(os.environ.get("API_ID", "0"))
API_HASH = os.environ.get("API_HASH", "")
SESSION_STRING = os.environ.get("SESSION_STRING", "")
MARKET_CHANNEL = os.environ.get("MARKET_CHANNEL", "fish_it_market")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "fish_it_market_bot").lstrip("@")
MAX_PRICE = int(os.environ.get("MAX_PRICE", "1000000"))

# Tombol konfirmasi di DM bot
CONFIRM_KEYWORDS = ["ya, beli sekarang", "ya, beli", "ya,beli", "confirm",
                     "ya", "yes", "beli sekarang", "konfirmasi", "✅", "ok"]
CANCEL_KEYWORDS = ["batal", "cancel", "tidak", "no", "❌"]

TARGET_RARITIES = ["SECRET SHINY", "CELESTIAL", "SECRET"]

RESOLVED_CHANNEL_ID = None

# ━━━ UTILS ━━━
def log(step, msg):
    print(f"[{time.strftime('%H:%M:%S')}] [{step}] {msg}", flush=True)


def extract_price(text):
    if not text:
        return None
    cleaned = re.sub(r'(?i)(rp\.?|idr|usd|\$|💰|koin)\s*', '', text)
    for pattern in [r'(\d{1,3}(?:\.\d{3})+)', r'(\d{1,3}(?:,\d{3})+)', r'(\d{4,})']:
        m = re.search(pattern, cleaned)
        if m:
            try:
                return float(m.group(1).replace('.', '').replace(',', ''))
            except ValueError:
                continue
    return None


def extract_rarity(text):
    """
    Deteksi rarity dari emoji pertama di tiap baris:
    - ☀️ = CELESTIAL
    - 🌟 = SECRET SHINY
    - ✨ = SECRET
    """
    if not text:
        return None

    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue

        if line.startswith('☀️'):
            return "CELESTIAL"
        if line.startswith('🌟'):
            return "SECRET SHINY"
        if line.startswith('✨'):
            return "SECRET"

    return None


def extract_start_param(message):
    """
    Extract parameter start dari URL button.
    Contoh URL: https://t.me/fish_it_market_bot?start=buy_51713
    Return: "buy_51713"
    """
    if not message.reply_markup or not hasattr(message.reply_markup, 'inline_keyboard'):
        return None
    for row in message.reply_markup.inline_keyboard:
        for btn in row:
            if btn.url and "?start=" in btn.url:
                param = btn.url.split("?start=")[-1]
                return param
    return None


def find_confirm_button(msg):
    """Cari tombol konfirmasi, skip tombol batal."""
    if not msg.reply_markup or not hasattr(msg.reply_markup, 'inline_keyboard'):
        return None
    for r, row in enumerate(msg.reply_markup.inline_keyboard):
        for c, btn in enumerate(row):
            txt = (btn.text or "").lower().strip()
            if any(cancel in txt for cancel in CANCEL_KEYWORDS):
                continue
            if any(kw.lower() in txt for kw in CONFIRM_KEYWORDS):
                return r, c, btn.text
    return None


async def instant_click(msg, r, c):
    try:
        await msg.click(r, c)
        return True
    except FloodWait as e:
        await asyncio.sleep(e.value)
        try:
            await msg.click(r, c)
            return True
        except:
            return False
    except:
        return False


# ━━━ CLIENT ━━━
app = Client("autobuy", api_id=API_ID, api_hash=API_HASH, session_string=SESSION_STRING)


# ━━━ STEP 1: CHANNEL — DETECT & KIRIM /start KE BOT ━━━
async def step1_buy(client, message):
    """
    Detect ikan di channel → cek rarity via emoji → extract harga → kirim /start ke bot.
    """
    text = message.text or message.caption or ""

    # Harus ada "IKAN DIJUAL" — skip post TERJUAL
    if "IKAN DIJUAL" not in text:
        return

    # Cek rarity via emoji
    rarity = extract_rarity(text)
    if rarity not in TARGET_RARITIES:
        return  # silent skip

    price = extract_price(text)
    if price is None:
        log("S1", f"⚠️ [{rarity}] Ketemu tapi harga gak ke-detect")
        return

    if price > MAX_PRICE:
        log("S1", f"🚫 [{rarity}] {price:,.0f} > {MAX_PRICE:,.0f} — skip")
        return

    # Extract start parameter dari URL button
    start_param = extract_start_param(message)
    if not start_param:
        log("S1", f"⚠️ [{rarity}] Harga {price:,.0f} OK tapi no URL button")
        return

    # LANGSUNG kirim /start ke bot!
    try:
        await client.send_message(BOT_USERNAME, f"/start {start_param}")
        log("S1", f"🛒 AUTO-BUY! [{rarity}] {price:,.0f} → /start {start_param} ✅")
    except FloodWait as e:
        await asyncio.sleep(e.value)
        try:
            await client.send_message(BOT_USERNAME, f"/start {start_param}")
            log("S1", f"🛒 AUTO-BUY! [{rarity}] {price:,.0f} → /start {start_param} ✅ (retry)")
        except Exception as ex:
            log("S1", f"❌ Gagal kirim /start: {ex}")
    except Exception as e:
        log("S1", f"❌ Gagal kirim /start: {e}")


# ━━━ STEP 2: BOT DM — AUTO KONFIRMASI ━━━
def is_bot(_, __, msg):
    if not msg.from_user:
        return False
    if msg.from_user.username:
        return msg.from_user.username.lower() == BOT_USERNAME.lower()
    return False

bot_filter = filters.create(is_bot)


@app.on_message(filters.private & bot_filter)
async def step2_confirm(client, message):
    """DM dari bot → langsung cari & klik tombol confirm."""
    result = find_confirm_button(message)
    if not result:
        text = message.text or message.caption or ""
        if text:
            log("S2", f"📩 {text[:60]}...")
        return

    r, c, label = result

    success = await instant_click(message, r, c)

    if success:
        log("S2", f"✅ AUTO-CONFIRM! '{label}' → PEMBELIAN SELESAI!")
    else:
        log("S2", f"❌ Gagal klik '{label}'")


@app.on_edited_message(filters.private & bot_filter)
async def step2_edit(client, message):
    await step2_confirm(client, message)


# ━━━ STARTUP ━━━
async def main():
    missing = []
    if not API_ID: missing.append("API_ID")
    if not API_HASH: missing.append("API_HASH")
    if not SESSION_STRING: missing.append("SESSION_STRING")
    if missing:
        print(f"❌ Missing: {', '.join(missing)}", flush=True)
        return

    print("=" * 50, flush=True)
    print("  🤖 AUTO-BUY v7.4 (Pyrofork)", flush=True)
    print(f"  📡 {MARKET_CHANNEL} | 🤖 @{BOT_USERNAME}", flush=True)
    print(f"  💰 Max: {MAX_PRICE:,.0f} | Mode: URL START", flush=True)
    print(f"  🎯 Target: ✨ SECRET | 🌟 SECRET SHINY | ☀️ CELESTIAL", flush=True)
    print("=" * 50, flush=True)

    await app.start()

    # Resolve channel
    log("INIT", f"Resolving @{MARKET_CHANNEL}...")
    try:
        chat = await app.get_chat(MARKET_CHANNEL)
        global RESOLVED_CHANNEL_ID
        RESOLVED_CHANNEL_ID = chat.id
        log("INIT", f"✅ Channel: {chat.title} (ID: {chat.id})")
    except Exception as e:
        log("INIT", f"❌ Channel error: {e}")
        await app.stop()
        return

    # Resolve bot
    try:
        bot = await app.get_users(BOT_USERNAME)
        log("INIT", f"✅ Bot: @{bot.username} (ID: {bot.id})")
    except Exception as e:
        log("INIT", f"⚠️ Bot: {e}")

    # Register channel handlers
    ch_filter = filters.chat(RESOLVED_CHANNEL_ID) & ~filters.service
    app.add_handler(MessageHandler(step1_buy, ch_filter), group=-1)
    app.add_handler(EditedMessageHandler(step1_buy, ch_filter), group=-1)

    log("INIT", "━" * 40)
    log("INIT", "🟢 FULL AUTO ACTIVE!")
    log("INIT", "   ✨ SECRET | 🌟 SECRET SHINY | ☀️ CELESTIAL")
    log("INIT", "   Harga ≤ budget → auto beli!")
    log("INIT", "   Tinggal ditinggal tidur 😴")
    log("INIT", "━" * 40)

    await idle()
    await app.stop()


if __name__ == "__main__":
    app.run(main())
