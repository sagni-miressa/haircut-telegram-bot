import os
import sqlite3
from datetime import date
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)

# --- CONFIGURATION (Loaded safely from server environment variables) ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_GROUP_ID = int(os.environ.get("ADMIN_GROUP_ID", "0"))

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is missing! Set it in your cloud host or terminal before running.")

# Conversation states
LANG, NAME, PHONE, SERVICES, MODE, LOCATION, SLOT = range(7)

# Persistent bottom button label
BOOK_AGAIN_BTN = "💈 Book Again / እንደገና ይዘዙ"

# Catalog (Price in Birr, Duration in mins)
CATALOG = {
    "haircut": {"en": "Haircut", "am": "ፀጉር መቆረጥ", "price": 300, "mins": 30},
    "beard": {"en": "Beard Trim", "am": "ጢም ማስተካከል", "price": 150, "mins": 15},
    "wash": {"en": "Hair Wash", "am": "ፀጉር መታጠብ", "price": 100, "mins": 15},
    "home_fee": {"en": "Home Service Fee", "am": "የቤት ለቤት አገልግሎት ክፍያ", "price": 200, "mins": 0},
}

TIME_SLOTS = ["09:00 AM", "10:30 AM", "12:00 PM", "02:00 PM", "03:30 PM", "05:00 PM"]

# Bilingual text dictionary
TEXT = {
    "en": {
        "ask_name": "👤 Please type your full name:\n⬇️",
        "ask_phone": "📞 Please type your phone number (e.g., 0911...):\n⬇️",
        "choose_service": "💼 **Choose Service**",
        "nothing": "— Nothing selected",
        "tap_hint": "Tap to add or remove a service:",
        "continue": "➡️ Continue",
        "ask_mode": "🏠 Where would you like your haircut?",
        "mode_shop": "💈 At the Barbershop",
        "mode_home": "🏠 At My Home (Home Service)",
        "ask_loc": "📍 Tap **Share Location** below or type your address/landmark (e.g., Bole, near Edna Mall):",
        "share_btn": "📍 Share My GPS Location",
        "ask_slot": "🕒 Choose a preferred time for today:",
        "confirmed": "✅ **Order Sent!**\nOur barbers have received your request. We will notify you here as soon as a barber accepts it.",
    },
    "am": {
        "ask_name": "👤 እባክዎ ሙሉ ስምዎን ይጻፉ:\n⬇️",
        "ask_phone": "📞 እባክዎ ስልክ ቁጥርዎን ይጻፉ (ለምሳሌ 0911...):\n⬇️",
        "choose_service": "💼 **አገልግሎት ይምረጡ**",
        "nothing": "— ምንም አልተመረጠም",
        "tap_hint": "አገልግሎት ለመጨመር ወይም ለመቀነስ ይጫኑ:",
        "continue": "➡️ ቀጥል",
        "ask_mode": "🏠 አገልግሎቱን የት ማግኘት ይፈልጋሉ?",
        "mode_shop": "💈 ፀጉር ቤት መጥቼ",
        "mode_home": "🏠 እቤቴ ድረስ (Home Service)",
        "ask_loc": "📍 ከታች **Share My GPS Location** የሚለውን ይጫኑ ወይም አድራሻዎን በጽሁፍ ይላኩ:",
        "share_btn": "📍 የቤቴን ቦታ (GPS) ላክ",
        "ask_slot": "🕒 ለዛሬ የሚመችዎትን ሰዓት ይምረጡ:",
        "confirmed": "✅ **ትዕዛዝዎ ተልኳል!**\nባለሙያዎቻችን ትዕዛዝዎን ተቀብለዋል። አንድ ባለሙያ ሲቀበለው ወዲያውኑ እዚህ እናሳውቅዎታለን።",
    },
}

# --- DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect("barbershop.db")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_chat_id INTEGER,
            name TEXT,
            phone TEXT,
            services TEXT,
            total_birr INTEGER,
            mode TEXT,
            address TEXT,
            lat REAL,
            lon REAL,
            slot TEXT,
            status TEXT DEFAULT 'PENDING',
            barber_name TEXT
        )
    """)
    conn.commit()
    conn.close()

# --- HELPER FUNCTIONS ---
def build_service_menu(selected_ids: set, lang: str):
    t = TEXT[lang]
    total_birr = sum(CATALOG[s]["price"] for s in selected_ids)
    total_mins = sum(CATALOG[s]["mins"] for s in selected_ids)

    if selected_ids:
        lines = "\n".join(f"✅ {CATALOG[s][lang]} ({CATALOG[s]['price']} Birr)" for s in selected_ids)
    else:
        lines = t["nothing"]

    msg = (
        f"{t['choose_service']}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{lines}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 Total: {total_birr} Birr   ⏱ {total_mins} mins\n"
        f"📅 Date: {date.today().isoformat()}\n\n"
        f"{t['tap_hint']}"
    )

    buttons = []
    for key in ["haircut", "beard", "wash"]:
        item = CATALOG[key]
        mark = "✅ " if key in selected_ids else "➕ "
        buttons.append([InlineKeyboardButton(f"{mark}{item[lang]} — {item['price']} Birr", callback_data=f"srv_{key}")])

    if selected_ids:
        buttons.append([InlineKeyboardButton(t["continue"], callback_data="srv_done")])

    return msg, InlineKeyboardMarkup(buttons)

# --- CUSTOMER FLOW HANDLERS ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    context.user_data["selected"] = set()
    kb = [[
        InlineKeyboardButton("🇪🇹 አማርኛ", callback_data="lang_am"),
        InlineKeyboardButton("🇬🇧 English", callback_data="lang_en"),
    ]]
    await update.message.reply_text(
        "👋 እንኳን ደህና መጡ! / Welcome!\nቋንቋ ይምረጡ / Choose language:",
        reply_markup=InlineKeyboardMarkup(kb),
    )
    return LANG

async def set_lang(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    lang = query.data.split("_")[1]
    context.user_data["lang"] = lang
    await query.message.reply_text(TEXT[lang]["ask_name"], reply_markup=ReplyKeyboardRemove())
    return NAME

async def set_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["name"] = update.message.text.strip()
    lang = context.user_data["lang"]
    await update.message.reply_text(TEXT[lang]["ask_phone"])
    return PHONE

async def set_phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["phone"] = update.message.text.strip()
    lang = context.user_data["lang"]
    msg, kb = build_service_menu(context.user_data["selected"], lang)
    await update.message.reply_text(msg, reply_markup=kb, parse_mode="Markdown")
    return SERVICES

async def handle_services(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    lang = context.user_data["lang"]
    t = TEXT[lang]

    if query.data == "srv_done":
        kb = [
            [InlineKeyboardButton(t["mode_shop"], callback_data="mode_shop")],
            [InlineKeyboardButton(t["mode_home"], callback_data="mode_home")],
        ]
        await query.edit_message_text(t["ask_mode"], reply_markup=InlineKeyboardMarkup(kb))
        return MODE

    srv_key = query.data.replace("srv_", "")
    selected = context.user_data["selected"]
    selected.remove(srv_key) if srv_key in selected else selected.add(srv_key)

    msg, kb = build_service_menu(selected, lang)
    await query.edit_message_text(msg, reply_markup=kb, parse_mode="Markdown")
    return SERVICES

async def handle_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    lang = context.user_data["lang"]
    t = TEXT[lang]

    if query.data == "mode_home":
        context.user_data["mode"] = "HOME"
        context.user_data["selected"].add("home_fee")
        loc_kb = ReplyKeyboardMarkup(
            [[KeyboardButton(t["share_btn"], request_location=True)]],
            resize_keyboard=True,
            one_time_keyboard=True,
        )
        await query.message.reply_text(t["ask_loc"], reply_markup=loc_kb, parse_mode="Markdown")
        return LOCATION

    context.user_data["mode"] = "SHOP"
    context.user_data["address"] = "In-Shop"
    context.user_data["lat"] = None
    context.user_data["lon"] = None
    return await prompt_time_slots(query.message, lang)

async def handle_location(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    lang = context.user_data["lang"]
    if update.message.location:
        context.user_data["lat"] = update.message.location.latitude
        context.user_data["lon"] = update.message.location.longitude
        context.user_data["address"] = "GPS Pin Shared"
    else:
        context.user_data["lat"] = None
        context.user_data["lon"] = None
        context.user_data["address"] = update.message.text.strip()

    return await prompt_time_slots(update.message, lang, remove_kb=True)

async def prompt_time_slots(message, lang: str, remove_kb: bool = False) -> int:
    if remove_kb:
        await message.reply_text("📍 ✔️", reply_markup=ReplyKeyboardRemove())

    buttons = [
        [InlineKeyboardButton(f"🕒 {slot}", callback_data=f"slot_{slot}")]
        for slot in TIME_SLOTS
    ]
    await message.reply_text(TEXT[lang]["ask_slot"], reply_markup=InlineKeyboardMarkup(buttons))
    return SLOT

async def finalize_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    slot = query.data.replace("slot_", "")
    lang = context.user_data["lang"]

    selected = context.user_data["selected"]
    service_names = ", ".join(CATALOG[s]["en"] for s in selected)
    total_birr = sum(CATALOG[s]["price"] for s in selected)

    # Save order to SQLite
    conn = sqlite3.connect("barbershop.db")
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO orders (customer_chat_id, name, phone, services, total_birr, mode, address, lat, lon, slot)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            update.effective_chat.id,
            context.user_data["name"],
            context.user_data["phone"],
            service_names,
            total_birr,
            context.user_data["mode"],
            context.user_data["address"],
            context.user_data["lat"],
            context.user_data["lon"],
            slot,
        ),
    )
    order_id = cur.lastrowid
    conn.commit()
    conn.close()

    # Confirm to customer and show persistent bottom Start/Book Again button
    again_kb = ReplyKeyboardMarkup([[BOOK_AGAIN_BTN]], resize_keyboard=True)
    await query.edit_message_text(TEXT[lang]["confirmed"], parse_mode="Markdown")
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="👇 Tap the button below anytime to make another booking:",
        reply_markup=again_kb,
    )

    # Notify Barbers Group
    mode_badge = "🏠 HOME SERVICE" if context.user_data["mode"] == "HOME" else "💈 IN-SHOP"
    admin_text = (
        f"🆕 **NEW ORDER #{order_id}** ({mode_badge})\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 **Customer:** {context.user_data['name']}\n"
        f"📞 **Phone:** {context.user_data['phone']}\n"
        f"✂️ **Services:** {service_names}\n"
        f"💰 **Total:** {total_birr} Birr\n"
        f"🕒 **Time:** {slot}\n"
        f"📍 **Location:** {context.user_data['address']}"
    )

    admin_kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Accept Order", callback_data=f"ord_accept_{order_id}")],
        [
            InlineKeyboardButton("🚗 On the Way", callback_data=f"ord_way_{order_id}"),
            InlineKeyboardButton("✔️ Completed", callback_data=f"ord_done_{order_id}"),
        ],
    ])

    await context.bot.send_message(
        chat_id=ADMIN_GROUP_ID, text=admin_text, reply_markup=admin_kb, parse_mode="Markdown"
    )

    # Send actual map pin to barbers if GPS was shared
    if context.user_data["lat"] and context.user_data["lon"]:
        await context.bot.send_location(
            chat_id=ADMIN_GROUP_ID,
            latitude=context.user_data["lat"],
            longitude=context.user_data["lon"],
        )

    return ConversationHandler.END

# --- BARBER DISPATCH HANDLER (In Barbers Group) ---
async def barber_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    _, action, order_id = query.data.split("_")
    barber = query.from_user.first_name

    conn = sqlite3.connect("barbershop.db")
    cur = conn.cursor()
    cur.execute("SELECT customer_chat_id, status, barber_name FROM orders WHERE id = ?", (order_id,))
    row = cur.fetchone()

    if not row:
        await query.answer("Order not found.", show_alert=True)
        conn.close()
        return

    customer_id, current_status, assigned_barber = row

    if action == "accept":
        if current_status != "PENDING":
            await query.answer(f"Already accepted by {assigned_barber}!", show_alert=True)
            conn.close()
            return
        cur.execute("UPDATE orders SET status = 'ACCEPTED', barber_name = ? WHERE id = ?", (barber, order_id))
        conn.commit()
        await query.answer("Order accepted!")
        await query.edit_message_text(
            query.message.text + f"\n\n✅ **Accepted by:** {barber}",
            reply_markup=query.message.reply_markup,
            parse_mode="Markdown",
        )
        await context.bot.send_message(
            chat_id=customer_id,
            text=f"✅ Good news! Barber **{barber}** has accepted your order (#{order_id}).",
            parse_mode="Markdown",
        )

    elif action == "way":
        cur.execute("UPDATE orders SET status = 'ON_THE_WAY' WHERE id = ?", (order_id,))
        conn.commit()
        await query.answer("Customer notified!")
        await context.bot.send_message(
            chat_id=customer_id,
            text=f"🚗 Your barber **{barber}** is on the way to your location!",
            parse_mode="Markdown",
        )

    elif action == "done":
        cur.execute("UPDATE orders SET status = 'COMPLETED' WHERE id = ?", (order_id,))
        conn.commit()
        await query.answer("Order marked completed!")
        await query.edit_message_text(
            query.message.text + f"\n✔️ **Completed by {barber}**",
            parse_mode="Markdown",
        )
        again_kb = ReplyKeyboardMarkup([[BOOK_AGAIN_BTN]], resize_keyboard=True)
        await context.bot.send_message(
            chat_id=customer_id,
            text="🙏 Thank you for choosing us! Your haircut service is complete.\nTap **💈 Book Again / እንደገና ይዘዙ** below anytime to book again.",
            reply_markup=again_kb,
            parse_mode="Markdown",
        )

    conn.close()

def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    start_triggers = [
        CommandHandler("start", start),
        MessageHandler(filters.Regex(f"^{BOOK_AGAIN_BTN}$"), start),
    ]

    conv = ConversationHandler(
        entry_points=start_triggers,
        states={
            LANG: [CallbackQueryHandler(set_lang, pattern="^lang_")],
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_name)],
            PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, set_phone)],
            SERVICES: [CallbackQueryHandler(handle_services, pattern="^srv_")],
            MODE: [CallbackQueryHandler(handle_mode, pattern="^mode_")],
            LOCATION: [MessageHandler(filters.LOCATION | (filters.TEXT & ~filters.COMMAND), handle_location)],
            SLOT: [CallbackQueryHandler(finalize_order, pattern="^slot_")],
        },
        fallbacks=start_triggers,
    )

    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(barber_action, pattern="^ord_"))
    app.run_polling()

if __name__ == "__main__":
    main()