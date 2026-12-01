"""
Telegram Robux Top-up Bot  (python-telegram-bot v20+)

Run (PowerShell):
    $env:BOT_TOKEN="telegram token"
    $env:DZ_API_KEY="digizay key"
    python bot.py
"""
import os
import re
import html
import sqlite3
import logging
import asyncio
import hashlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from datetime import datetime

import httpx
from telegram import (
    BotCommand, CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup,
    KeyboardButton, ReplyKeyboardMarkup, Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes,
    ConversationHandler, Defaults, MessageHandler, filters,
)

logging.basicConfig(level=logging.INFO)

# ================= CONFIG =================
BOT_TOKEN = os.getenv("BOT_TOKEN", "PUT_YOUR_BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "7177836231"))
CONTACT = "@fucking_guys2xx9"
SHOP_NAME = "Robux Top-up"

# Digizay (auto order)
DZ_API_KEY = os.getenv("DZ_API_KEY", "")
DZ_BASE = "https://digizay.com/api/v1"
DZ_PRODUCTS = {  # Robux amount: Digizay product id
    10: 663, 20: 664, 30: 665, 40: 666, 100: 668,
    200: 669, 400: 671, 800: 675, 900: 676, 1000: 677,
}
DZ_INPUT_KEY = "username"

# key: (Robux amount, price in MMK)
PACKAGES = {
    "p10": (10, 800),
    "p20": (20, 1800),
    "p30": (30, 2200),
    "p40": (40, 2600),
    "p100": (100, 6500),
    "p200": (200, 12500),
    "p400": (400, 26500),
    "p800": (800, 54500),
    "p900": (900, 56000),
    "p1000": (1000, 60000),
}

PAY_TEXT = (
    "💳 <b>ငွေလွှဲရန်</b>\n"
    "🟡 KPay  : <code>09796116544</code>  [LPH]\n"
    "🔵 Wave  : <code>09425346414</code>  [TMK]"
)

LINE = "━━━━━━━━━━━━━━━━"

# Bottom menu buttons
BTN_BUY = "🛒 Robux ဝယ်မယ်"
BTN_PRICE = "💰 ဈေးနှုန်း"
BTN_ORDERS = "📦 ကျွန်တော့် Order"
BTN_HELP = "☎️ Admin ဆက်သွယ်ရန်"
MENU_FILTER = filters.Text([BTN_BUY, BTN_PRICE, BTN_ORDERS, BTN_HELP])

KPAY_NO = "09796116544"
WAVE_NO = "09425346414"


# ---- ခလုတ်အရောင် (style: "primary"=အပြာ, "success"=အစိမ်း, "danger"=အနီ) ----
def btn(text, style=None, **kw):
    """Inline ခလုတ်။ PTB version အဟောင်းဆိုရင် အရောင်မပါဘဲ ပုံမှန်ပြပါမယ်။"""
    if style:
        try:
            return InlineKeyboardButton(text, style=style, **kw)
        except TypeError:
            pass
    return InlineKeyboardButton(text, **kw)


def kbtn(text, style=None):
    if style:
        try:
            return KeyboardButton(text, style=style)
        except TypeError:
            pass
    return KeyboardButton(text)


MENU_KB = ReplyKeyboardMarkup(
    [
        [kbtn(BTN_BUY, "success"), kbtn(BTN_PRICE, "primary")],
        [kbtn(BTN_ORDERS, "primary"), kbtn(BTN_HELP)],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Menu ကို ရွေးပါ 👇",
)

STATUS_LABEL = {
    "pending": "⏳ စစ်ဆေးနေဆဲ",
    "processing": "🔄 လုပ်ဆောင်နေဆဲ",
    "approved": "✅ အတည်ပြုပြီး",
    "delivered": "🎉 ပို့ပြီး",
    "rejected": "❌ ပယ်ချခံရ",
}

USERNAME, PHOTO = range(2)
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")

# ================= DATABASE =================
db = sqlite3.connect("orders.db", check_same_thread=False)
db.execute(
    """CREATE TABLE IF NOT EXISTS orders(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER, tg_username TEXT, roblox_user TEXT,
        robux INTEGER, price INTEGER, status TEXT, created TEXT)"""
)
db.commit()


# ================= UI HELPERS =================
def pkg_keyboard() -> InlineKeyboardMarkup:
    btns = [
        btn(f"💎 {r:,} R$ • {p:,}Ks", "primary", callback_data=f"pkg_{k}")
        for k, (r, p) in PACKAGES.items()
    ]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    return InlineKeyboardMarkup(rows)


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[btn("❌ ပယ်ဖျက်မယ်", "danger", callback_data="cancel")]])


def pay_keyboard(price: int) -> InlineKeyboardMarkup:
    """ငွေလွှဲစာမျက်နှာ: နှိပ်ရင် နံပါတ်/ငွေပမာဏ copy ကူးပေးတဲ့ ခလုတ်များ"""
    return InlineKeyboardMarkup([
        [btn("📋 KPay နံပါတ် Copy", "primary", copy_text=CopyTextButton(text=KPAY_NO))],
        [btn("📋 Wave နံပါတ် Copy", "primary", copy_text=CopyTextButton(text=WAVE_NO))],
        [btn(f"💰 ငွေပမာဏ {price:,} Copy", "success", copy_text=CopyTextButton(text=str(price)))],
        [btn("❌ ပယ်ဖျက်မယ်", "danger", callback_data="cancel")],
    ])


WELCOME = (
    f"🎮 <b>Roblox {SHOP_NAME}</b>\n"
    f"{LINE}\n"
    "⚡ <b>Username ပဲလိုပါတယ်</b>\n"
    "⏱ Wait time : <b>1 - 5 မိနစ်</b>\n"
    "🤖 အလိုအလျောက် ပို့ပေးပါတယ်\n"
    f"{LINE}\n"
    "‼️ <b>သတိပြုရန်</b>\n"
    "Robux မဝယ်ခင် ကိုယ့်အကောင့် <b>Age Check</b> ပြီး/မပြီး အရင်စစ်ပါ။\n"
    f"Checked မပေါ်သေးရင် {CONTACT} ကို လာပြပါ။\n"
    "<i>(Age 16 - 18+)</i>"
)

PACKAGE_PROMPT = "👇 <b>ဝယ်ယူလိုတဲ့ Package ကို ရွေးပါ</b>"


async def say(update: Update, text: str, **kw):
    return await update.effective_message.reply_text(text, **kw)


# ================= MENU / INFO =================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await say(update, WELCOME, reply_markup=MENU_KB)
    await say(update, PACKAGE_PROMPT, reply_markup=pkg_keyboard())
    return ConversationHandler.END


async def buy_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await say(update, PACKAGE_PROMPT, reply_markup=pkg_keyboard())


async def prices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    lines = [f"{r:>5,} R$   {p:>7,} Ks" for r, p in PACKAGES.values()]
    text = (
        "💰 <b>ဈေးနှုန်းများ</b>\n"
        f"<pre>{chr(10).join(lines)}</pre>\n"
        "⚡ Username ပဲလိုပါတယ် • 1-5 မိနစ်\n"
        "🛒 ဝယ်ရန် အောက်က <b>Robux ဝယ်မယ်</b> ကိုနှိပ်ပါ"
    )
    await say(update, text, reply_markup=MENU_KB)


async def my_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.execute(
        "SELECT id,robux,price,status,created FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 8",
        (update.effective_user.id,),
    ).fetchall()
    if not rows:
        await say(update, "📦 Order မရှိသေးပါ။\n🛒 <b>Robux ဝယ်မယ်</b> ကို နှိပ်ပြီး စတင်ပါ။", reply_markup=MENU_KB)
        return
    out = ["📦 <b>ကျွန်တော့် Order များ</b>", LINE]
    for oid, robux, price, status, created in rows:
        out.append(
            f"📦 <b>{robux:,} R$</b> • {price:,} Ks\n"
            f"   {STATUS_LABEL.get(status, status)}  <i>{created}</i>"
        )
    await say(update, "\n".join(out), reply_markup=MENU_KB)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await say(
        update,
        f"☎️ <b>အကူအညီလိုရင်</b>\n{LINE}\nAdmin : {CONTACT}\n"
        "Order နံပါတ် (#) နဲ့အတူ မေးပေးပါ။",
        reply_markup=MENU_KB,
    )


async def menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    t = update.effective_message.text
    if t == BTN_BUY:
        await buy_menu(update, context)
    elif t == BTN_PRICE:
        await prices(update, context)
    elif t == BTN_ORDERS:
        await my_orders(update, context)
    elif t == BTN_HELP:
        await help_cmd(update, context)
    return ConversationHandler.END


# ================= ORDER FLOW =================
async def choose_pkg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    key = q.data.replace("pkg_", "")
    if key not in PACKAGES:
        return ConversationHandler.END
    context.user_data["pkg"] = key
    robux, price = PACKAGES[key]
    await q.message.reply_text(
        f"✅ <b>{robux:,} Robux</b> — {price:,} Ks ရွေးထားပါတယ်\n"
        f"{LINE}\n"
        "<b>Step 1/2</b>  👤 Roblox <b>Username</b> ကို ရိုက်ထည့်ပါ\n"
        "<i>(Display name မဟုတ်ဘဲ Username အတိအကျ)</i>",
        reply_markup=cancel_keyboard(),
    )
    return USERNAME


async def get_username(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if not USERNAME_RE.match(name):
        await update.message.reply_text(
            "❌ Username မမှန်ပါ။\n"
            "<i>စာလုံး၊ ဂဏန်း၊ _ ပဲ ပါရမယ်၊ 3-20 လုံး၊ space မပါရ</i>\nပြန်ရိုက်ပါ 👇",
            reply_markup=cancel_keyboard(),
        )
        return USERNAME
    context.user_data["roblox"] = name
    robux, price = PACKAGES[context.user_data["pkg"]]
    await update.message.reply_text(
        "📋 <b>Order Summary</b>\n"
        f"{LINE}\n"
        f"📦 Robux     : <b>{robux:,}</b>\n"
        f"👤 Username : <code>{html.escape(name)}</code>\n"
        f"💰 ကျသင့်ငွေ : <b>{price:,} Ks</b>\n"
        f"{LINE}\n"
        f"{PAY_TEXT}\n"
        f"{LINE}\n"
        "<b>Step 2/2</b>  📸 ငွေလွှဲပြီးရင် <b>screenshot</b> ကို ဒီမှာ ပို့ပါ\n"
        "<i>(အောက်က ခလုတ်ကိုနှိပ်ရင် နံပါတ် copy ကူးပေးပါမယ်)</i>",
        reply_markup=pay_keyboard(price),
    )
    return PHOTO


async def get_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    robux, price = PACKAGES[context.user_data["pkg"]]
    roblox = context.user_data["roblox"]
    cur = db.execute(
        "INSERT INTO orders(user_id,tg_username,roblox_user,robux,price,status,created) "
        "VALUES(?,?,?,?,?,?,?)",
        (u.id, u.username or "", roblox, robux, price, "pending",
         datetime.now().strftime("%Y-%m-%d %H:%M")),
    )
    db.commit()
    oid = cur.lastrowid

    kb = InlineKeyboardMarkup([[
        btn("✅ Approve", "success", callback_data=f"ok_{oid}"),
        btn("❌ Reject", "danger", callback_data=f"no_{oid}"),
    ]])
    await context.bot.send_photo(
        ADMIN_ID,
        update.message.photo[-1].file_id,
        caption=(f"🆕 Order #{oid}\n👤 @{u.username or '-'} (ID {u.id})\n"
                 f"🎮 Roblox: {roblox}\n📦 {robux:,} R$\n💰 {price:,} Ks"),
        reply_markup=kb,
        parse_mode=None,
    )
    await update.message.reply_text(
        "✅ <b>Order လက်ခံရရှိပါပြီ</b>\n"
        f"{LINE}\n"
        f"📦 {robux:,} Robux\n"
        f"👤 <code>{html.escape(roblox)}</code>\n"
        f"💰 {price:,} Ks\n"
        f"{LINE}\n"
        "⏳ Admin စစ်ဆေးနေပါတယ် (1-5 မိနစ်)\n"
        "📦 Order အခြေအနေကို <b>ကျွန်တော့် Order</b> မှာ ကြည့်နိုင်ပါတယ်",
        reply_markup=MENU_KB,
    )
    context.user_data.clear()
    return ConversationHandler.END


async def need_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📸 ငွေလွှဲ <b>screenshot ပုံ</b> ကို ပို့ပေးပါ။",
        reply_markup=cancel_keyboard(),
    )
    return PHOTO


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await say(update, "❌ ပယ်ဖျက်ပြီးပါပြီ။\n🛒 ပြန်ဝယ်ချင်ရင် <b>Robux ဝယ်မယ်</b> ကို နှိပ်ပါ။", reply_markup=MENU_KB)
    return ConversationHandler.END


async def cancel_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer("ပယ်ဖျက်ပြီး")
    context.user_data.clear()
    try:
        await q.edit_message_reply_markup(reply_markup=None)
    except Exception:
        pass
    await q.message.reply_text(
        "❌ ပယ်ဖျက်ပြီးပါပြီ။\n🛒 ပြန်ဝယ်ချင်ရင် <b>Robux ဝယ်မယ်</b> ကို နှိပ်ပါ။",
        reply_markup=MENU_KB,
    )
    return ConversationHandler.END


# ================= ADMIN (manual) =================
async def admin_decide(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("Admin only", show_alert=True)
        return
    action, oid = q.data.split("_")
    row = db.execute("SELECT user_id,robux,status FROM orders WHERE id=?", (oid,)).fetchone()
    if not row or row[2] != "pending":
        await q.answer("ဒီ order ကို ကိုင်တွယ်ပြီးသားပါ")
        return
    user_id, robux, _ = row
    if action == "ok":
        db.execute("UPDATE orders SET status='approved' WHERE id=?", (oid,))
        msg = (f"🎉 <b>Order အတည်ပြုပြီးပါပြီ!</b>\n"
               f"📦 {robux:,} Robux ကို မကြာခင် ပို့ပေးပါမယ်")
        tag = "✅ APPROVED"
    else:
        db.execute("UPDATE orders SET status='rejected' WHERE id=?", (oid,))
        msg = (f"❌ <b>Order ပယ်ချခံရပါတယ်</b>\n"
               f"အကူအညီလိုရင် {CONTACT} ကို ဆက်သွယ်ပါ")
        tag = "❌ REJECTED"
    db.commit()
    await context.bot.send_message(user_id, msg)
    await q.edit_message_caption((q.message.caption or "") + f"\n\n{tag}", parse_mode=None)
    await q.answer("Done")


async def orders_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    rows = db.execute(
        "SELECT id,roblox_user,robux,price FROM orders WHERE status='pending'"
    ).fetchall()
    if not rows:
        await update.message.reply_text("Pending order မရှိပါ။")
        return
    await update.message.reply_text(
        "\n".join(f"#{i} | {html.escape(n)} | {r:,} R$ | {p:,} Ks" for i, n, r, p in rows)
    )


# ================= DIGIZAY AUTO ORDER =================
async def dz_request(method, path, **kw):
    headers = {"X-Api-Key": DZ_API_KEY}
    headers.update(kw.pop("headers", {}))
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.request(method, DZ_BASE + path, headers=headers, **kw)
    try:
        data = r.json()
    except Exception:
        data = {"raw": r.text[:300]}
    return r.status_code, data


def delivered_text(oid, robux):
    return (
        "🎉 <b>Order ပို့ပေးပြီးပါပြီ!</b>\n"
        f"{LINE}\n"
        f"📦 {robux:,} Robux သင့် Roblox account ထဲ ဝင်သွားပါပြီ\n"
        "🙏 ဝယ်ယူအားပေးမှုကို ကျေးဇူးတင်ပါတယ်\n"
        "🔁 ထပ်ဝယ်ချင်ရင် <b>Robux ဝယ်မယ်</b> ကို နှိပ်ပါ"
    )


async def poll_delivery(app, oid, user_id, robux, code):
    for _ in range(20):  # ~2 မိနစ်
        await asyncio.sleep(6)
        try:
            _, d = await dz_request("GET", f"/order/{code}")
        except Exception:
            continue
        st = (d or {}).get("status")
        if st == "delivered":
            db.execute("UPDATE orders SET status='delivered' WHERE id=?", (oid,))
            db.commit()
            await app.bot.send_message(user_id, delivered_text(oid, robux))
            await app.bot.send_message(ADMIN_ID, f"✅ Order #{oid} ({code}) delivered")
            return
        if st in ("failed", "cancelled", "refunded"):
            await app.bot.send_message(
                ADMIN_ID, f"⚠️ Order #{oid} ({code}) status: {st}. Digizay မှာ စစ်ပါ။")
            return
    await app.bot.send_message(
        ADMIN_ID, f"⏳ Order #{oid} ({code}) ကို ၂ မိနစ်အတွင်း delivered မဖြစ်သေးပါ။ Digizay မှာ စစ်ပါ။")


async def admin_decide_auto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    action, oid = q.data.split("_")
    if q.from_user.id != ADMIN_ID or action != "ok" or not DZ_API_KEY:
        return await admin_decide(update, context)
    row = db.execute(
        "SELECT user_id,robux,roblox_user,created,status FROM orders WHERE id=?", (oid,)
    ).fetchone()
    if not row or row[4] != "pending" or row[1] not in DZ_PRODUCTS:
        return await admin_decide(update, context)  # manual fallback

    user_id, robux, roblox, created, _ = row
    db.execute("UPDATE orders SET status='processing' WHERE id=?", (oid,))
    db.commit()
    await q.answer("Digizay ကို order တင်နေပါတယ်...")

    idem = hashlib.sha1(f"{oid}|{user_id}|{created}".encode()).hexdigest()[:32]
    body = {"product": DZ_PRODUCTS[robux], "qty": 1, "inputs": {DZ_INPUT_KEY: roblox}}
    try:
        status, data = await dz_request(
            "POST", "/order", json=body, headers={"Idempotency-Key": idem})
    except Exception as e:
        status, data = 0, {"error": str(e)}

    code = data.get("order") if isinstance(data, dict) else None
    if status not in (200, 201) or not code:
        db.execute("UPDATE orders SET status='pending' WHERE id=?", (oid,))
        db.commit()
        await context.bot.send_message(
            ADMIN_ID,
            f"❌ Order #{oid} Digizay မှာ မအောင်မြင်ပါ (HTTP {status})\n"
            f"{html.escape(str(data)[:400])}\n"
            "ပြင်ပြီးရင် Approve ကို ထပ်နှိပ်နိုင်ပါတယ်။")
        return

    db.execute("UPDATE orders SET status='approved' WHERE id=?", (oid,))
    db.commit()
    await q.edit_message_caption((q.message.caption or "") + f"\n\n✅ AUTO ORDER {code}", parse_mode=None)
    await context.bot.send_message(
        user_id,
        "✅ <b>Order အတည်ပြုပြီးပါပြီ</b>\n"
        f"🚀 {robux:,} Robux ပို့နေပါပြီ (1-5 မိနစ်)",
    )
    if data.get("status") == "delivered":
        db.execute("UPDATE orders SET status='delivered' WHERE id=?", (oid,))
        db.commit()
        await context.bot.send_message(user_id, delivered_text(oid, robux))
    else:
        asyncio.create_task(poll_delivery(context.application, oid, user_id, robux, code))


async def services_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    if not DZ_API_KEY:
        await update.message.reply_text("DZ_API_KEY မထည့်ရသေးပါ။")
        return
    try:
        _, bal = await dz_request("GET", "/balance")
        _, data = await dz_request("GET", "/services")
    except Exception as e:
        await update.message.reply_text(f"Error: {html.escape(str(e))}")
        return
    items = data.get("services", []) if isinstance(data, dict) else []
    rows = [s for s in items if "robux" in f"{s.get('name')} {s.get('variant')} {s.get('category')}".lower()]
    lines = [f"💰 Balance: {html.escape(str(bal))}"]
    for s in rows[:40]:
        lines.append(html.escape(
            f"id {s.get('id')} | {s.get('name')} | {s.get('variant')} | "
            f"{s.get('price')} Ks | stock {s.get('stock')} | inputs {s.get('requiredInputs')}"))
    if not rows:
        lines.append("Robux service မတွေ့ပါ။")
    await update.message.reply_text("\n".join(lines)[:4000])


# ================= MAIN =================
class _Ping(BaseHTTPRequestHandler):
    """Render က PORT ကို နားထောင်တဲ့ web service လိုချင်လို့၊ UptimeRobot ping ကို ပြန်ဖြေဖို့"""

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def start_keepalive():
    port = os.getenv("PORT")  # Render က PORT ကို အလိုအလျောက် ပေးတယ်၊ ကိုယ့် PC မှာ မရှိဘူး
    if not port:
        return
    srv = HTTPServer(("0.0.0.0", int(port)), _Ping)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "🏠 Menu ဖွင့်မယ်"),
        BotCommand("prices", "💰 ဈေးနှုန်းကြည့်မယ်"),
        BotCommand("myorders", "📦 ကျွန်တော့် Order များ"),
        BotCommand("cancel", "❌ ပယ်ဖျက်မယ်"),
    ])


def main():
    start_keepalive()
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .defaults(Defaults(parse_mode=ParseMode.HTML))
        .post_init(post_init)
        .build()
    )

    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(choose_pkg, pattern="^pkg_")],
        states={
            USERNAME: [
                CallbackQueryHandler(cancel_cb, pattern="^cancel$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND & ~MENU_FILTER, get_username),
            ],
            PHOTO: [
                CallbackQueryHandler(cancel_cb, pattern="^cancel$"),
                MessageHandler(filters.PHOTO, get_photo),
                MessageHandler(filters.ALL & ~filters.COMMAND & ~MENU_FILTER, need_photo),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("start", start),
            MessageHandler(MENU_FILTER, menu_router),
        ],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("prices", prices))
    app.add_handler(CommandHandler("myorders", my_orders))
    app.add_handler(CommandHandler("orders", orders_cmd))
    app.add_handler(CommandHandler("services", services_cmd))
    app.add_handler(conv)
    app.add_handler(MessageHandler(MENU_FILTER, menu_router))
    app.add_handler(CallbackQueryHandler(admin_decide_auto, pattern="^(ok|no)_"))
    app.run_polling()


if __name__ == "__main__":
    main()
