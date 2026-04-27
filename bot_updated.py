import os
import logging
import requests
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes, ConversationHandler
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Env ──────────────────────────────────────────────────────────────────────
BOT_TOKEN = os.environ["BOT_TOKEN"]
WEBHOOK_URL = os.environ["WEBHOOK_URL"]  # Apps Script URL

# Telegram usernames (без @) → ключ пользователя
USER_MAP = {
    os.environ.get("USERNAME_LENA", "alenka_md"): "Лена",
    os.environ.get("USERNAME_YARIK", "Jarik_18"): "Ярик",
}

# Conversation states
TYPE, H1, H2, H3, AMOUNT, CURRENCY, COMMENT = range(7)

CURRENCIES = ["$", "₽", "грн"]

# ── Helpers ───────────────────────────────────────────────────────────────────
def get_user_key(update: Update) -> str | None:
    username = update.effective_user.username or ""
    return USER_MAP.get(username)

def build_keyboard(options: list[str], prefix: str, cols: int = 2) -> InlineKeyboardMarkup:
    buttons = [InlineKeyboardButton(o, callback_data=f"{prefix}:{o}") for o in options]
    keyboard = [buttons[i:i+cols] for i in range(0, len(buttons), cols)]
    keyboard.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(keyboard)

def load_categories(user_key: str) -> list[dict]:
    """Загружает категории из Apps Script."""
    try:
        response = requests.get(f"{WEBHOOK_URL}?action=getCategories", timeout=10)
        if response.status_code != 200:
            return []
        
        categories = response.json()
        
        # Фильтруем по пользователю
        col_map = {"Лена": "Кому видна категория в боте/@alenka_md",
                   "Ярик": "Кому видна категория в боте/@Jarik_18"}
        visibility_col = col_map.get(user_key, "")
        
        result = []
        for cat in categories:
            if not cat.get("Н1"):
                continue
            if visibility_col and str(cat.get(visibility_col, "")).strip() != "Да":
                continue
            result.append({
                "h1": str(cat.get("Н1", "")).strip(),
                "h2": str(cat.get("Н2", "")).strip(),
                "h3": str(cat.get("Н3", "")).strip(),
                "type": str(cat.get("Тип", "")).strip(),
            })
        return result
    except Exception as e:
        logger.error(f"Error loading categories: {e}")
        return []

def write_transaction(data: dict):
    """Отправляет транзакцию в Apps Script."""
    try:
        response = requests.post(WEBHOOK_URL, json=data, timeout=10)
        if response.status_code != 200:
            raise Exception(f"HTTP {response.status_code}: {response.text}")
        return True
    except Exception as e:
        logger.error(f"Error writing transaction: {e}")
        raise e

# ── Handlers ──────────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_key = get_user_key(update)
    if not user_key:
        await update.message.reply_text(
            "❌ Твой Telegram username не в списке разрешённых.\n"
            "Попроси Лену добавить тебя в настройки бота."
        )
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["who"] = user_key

    keyboard = build_keyboard(["Расходы", "Доходы"], "type", cols=2)
    await update.message.reply_text(
        f"Привет, {user_key}! 💰\nЧто вносим?",
        reply_markup=keyboard
    )
    return TYPE

async def select_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "cancel":
        await query.edit_message_text("Отменено.")
        return ConversationHandler.END

    tx_type = query.data.split(":", 1)[1]
    context.user_data["type"] = tx_type

    user_key = context.user_data["who"]
    cats = load_categories(user_key)
    # Фильтруем по типу
    cats = [c for c in cats if c["type"] == tx_type]

    h1_list = sorted(set(c["h1"] for c in cats))
    context.user_data["cats"] = cats

    keyboard = build_keyboard(h1_list, "h1", cols=2)
    await query.edit_message_text("📂 Выбери категорию:", reply_markup=keyboard)
    return H1

async def select_h1(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "cancel":
        await query.edit_message_text("Отменено.")
        return ConversationHandler.END

    h1 = query.data.split(":", 1)[1]
    context.user_data["h1"] = h1

    cats = context.user_data["cats"]
    h2_list = sorted(set(c["h2"] for c in cats if c["h1"] == h1 and c["h2"]))

    if not h2_list:
        # Нет подкатегорий — сразу к сумме
        context.user_data["h2"] = ""
        context.user_data["h3"] = ""
        return await ask_amount(update, context)

    keyboard = build_keyboard(h2_list, "h2", cols=2)
    await query.edit_message_text("📁 Уточни подкатегорию:", reply_markup=keyboard)
    return H2

async def select_h2(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "cancel":
        await query.edit_message_text("Отменено.")
        return ConversationHandler.END

    h2 = query.data.split(":", 1)[1]
    context.user_data["h2"] = h2

    cats = context.user_data["cats"]
    h3_list = sorted(set(
        c["h3"] for c in cats
        if c["h1"] == context.user_data["h1"] and c["h2"] == h2 and c["h3"]
    ))

    if not h3_list:
        context.user_data["h3"] = ""
        return await ask_amount(update, context)

    keyboard = build_keyboard(h3_list, "h3", cols=2)
    await query.edit_message_text("🗂 Детализируй:", reply_markup=keyboard)
    return H3

async def select_h3(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "cancel":
        await query.edit_message_text("Отменено.")
        return ConversationHandler.END

    h3 = query.data.split(":", 1)[1]
    context.user_data["h3"] = h3
    return await ask_amount(update, context)

async def ask_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Запрашивает сумму — вызывается из разных мест."""
    msg = "💵 Введи сумму (только число, например: 1500):"
    if update.callback_query:
        await update.callback_query.edit_message_text(msg)
    else:
        await update.message.reply_text(msg)
    return AMOUNT

async def receive_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip().replace(",", ".")
    try:
        amount = float(text)
    except ValueError:
        await update.message.reply_text("Введи число, например: 450 или 12.50")
        return AMOUNT

    context.user_data["amount"] = amount

    keyboard = build_keyboard(CURRENCIES, "currency", cols=3)
    await update.message.reply_text("💱 Валюта?", reply_markup=keyboard)
    return CURRENCY

async def select_currency(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "cancel":
        await query.edit_message_text("Отменено.")
        return ConversationHandler.END

    currency = query.data.split(":", 1)[1]
    context.user_data["currency"] = currency

    await query.edit_message_text(
        "✏️ Комментарий? (необязательно)\n"
        "Напиши текст или отправь /skip"
    )
    return COMMENT

async def receive_comment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["comment"] = update.message.text.strip()
    return await save_transaction(update, context)

async def skip_comment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["comment"] = ""
    return await save_transaction(update, context)

async def save_transaction(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = context.user_data
    try:
        write_transaction(data)
        h1 = data.get("h1", "")
        h2 = data.get("h2", "")
        h3 = data.get("h3", "")
        category_str = " → ".join(filter(None, [h1, h2, h3]))
        amount = data.get("amount", "")
        currency = data.get("currency", "")
        tx_type = data.get("type", "")
        sign = "-" if tx_type == "Расходы" else "+"

        msg = (
            f"✅ Записано!\n\n"
            f"📂 {category_str}\n"
            f"💰 {sign}{amount} {currency}\n"
        )
        if data.get("comment"):
            msg += f"💬 {data['comment']}\n"

        msg += "\nЕщё? /start"

        if update.message:
            await update.message.reply_text(msg)
        else:
            await update.callback_query.edit_message_text(msg)

    except Exception as e:
        logger.error(f"Error saving: {e}")
        err_msg = f"❌ Ошибка записи: {e}\nПопробуй ещё раз /start"
        if update.message:
            await update.message.reply_text(err_msg)
        else:
            await update.callback_query.edit_message_text(err_msg)

    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отменено. /start — начать заново.")
    return ConversationHandler.END

# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            TYPE:     [CallbackQueryHandler(select_type)],
            H1:       [CallbackQueryHandler(select_h1)],
            H2:       [CallbackQueryHandler(select_h2)],
            H3:       [CallbackQueryHandler(select_h3)],
            AMOUNT:   [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_amount)],
            CURRENCY: [CallbackQueryHandler(select_currency)],
            COMMENT:  [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_comment),
                CommandHandler("skip", skip_comment),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    logger.info("Bot started")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
