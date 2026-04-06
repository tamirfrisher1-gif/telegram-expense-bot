import io
import logging
import os
import sqlite3
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

DB_PATH = Path("expenses.db")
DATABASE_URL = os.getenv("DATABASE_URL")
USE_POSTGRES = bool(DATABASE_URL)
CATEGORY_SELECTED, WAITING_FOR_AMOUNT = range(2)
MENU_ADD = "menu:add"
MENU_DELETE = "menu:delete"
MENU_PIE = "menu:pie"
MENU_COMPARE = "menu:compare"
MENU_LIST = "menu:list"
MENU_HELP = "menu:help"

CATEGORIES = [
    ("🍔 אוכל", "food"),
    ("🚕 תחבורה", "transport"),
    ("🛒 סופר", "supermarket"),
    ("🛍 קניות", "shopping"),
    ("🏠 דיור", "housing"),
    ("🎉 בילוי", "entertainment"),
    ("💊 בריאות", "health"),
    ("📚 לימודים", "education"),
    ("🧾 אחר", "other"),
]

CATEGORY_CODE_TO_NAME = {code: label for label, code in CATEGORIES}


def init_db() -> None:
    if USE_POSTGRES:
        import psycopg

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS expenses (
                        id BIGSERIAL PRIMARY KEY,
                        user_id BIGINT NOT NULL,
                        amount DOUBLE PRECISION NOT NULL,
                        category TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
            conn.commit()
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            category TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


def save_expense(user_id: int, amount: float, category: str) -> None:
    if USE_POSTGRES:
        import psycopg

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO expenses (user_id, amount, category, created_at)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (user_id, amount, category, datetime.now().isoformat()),
                )
            conn.commit()
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO expenses (user_id, amount, category, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (user_id, amount, category, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def get_recent_expenses(user_id: int, limit: int = 10) -> list[tuple[int, float, str, str]]:
    if USE_POSTGRES:
        import psycopg

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, amount, category, created_at
                    FROM expenses
                    WHERE user_id = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (user_id, limit),
                )
                rows = cur.fetchall()
        return rows

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, amount, category, created_at
        FROM expenses
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (user_id, limit),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def delete_expense_by_id(user_id: int, expense_id: int) -> bool:
    if USE_POSTGRES:
        import psycopg

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM expenses
                    WHERE id = %s AND user_id = %s
                    """,
                    (expense_id, user_id),
                )
                deleted = cur.rowcount > 0
            conn.commit()
        return deleted

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        DELETE FROM expenses
        WHERE id = ? AND user_id = ?
        """,
        (expense_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    conn.close()
    return deleted


def get_expenses_by_month(
    user_id: int, year: int, month: int
) -> list[tuple[float, str, str]]:
    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1)
    else:
        end = datetime(year, month + 1, 1)

    if USE_POSTGRES:
        import psycopg

        with psycopg.connect(DATABASE_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT amount, category, created_at
                    FROM expenses
                    WHERE user_id = %s AND created_at >= %s AND created_at < %s
                    ORDER BY created_at ASC
                    """,
                    (user_id, start.isoformat(), end.isoformat()),
                )
                rows = cur.fetchall()
        return rows

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT amount, category, created_at
        FROM expenses
        WHERE user_id = ? AND created_at >= ? AND created_at < ?
        ORDER BY created_at ASC
        """,
        (user_id, start.isoformat(), end.isoformat()),
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def aggregate_by_category(rows: list[tuple[float, str, str]]) -> dict[str, float]:
    totals: dict[str, float] = defaultdict(float)
    for amount, category, _created_at in rows:
        totals[category] += amount
    return dict(totals)


def plot_pie_chart(totals: dict[str, float], title: str) -> io.BytesIO:
    labels = [CATEGORY_CODE_TO_NAME.get(code, code) for code in totals.keys()]
    values = list(totals.values())

    fig, ax = plt.subplots(figsize=(7, 7))
    ax.pie(values, labels=labels, autopct="%1.1f%%", startangle=140)
    ax.set_title(title)
    ax.axis("equal")

    image = io.BytesIO()
    fig.savefig(image, format="png", bbox_inches="tight")
    plt.close(fig)
    image.seek(0)
    return image


def plot_compare_chart(
    current_totals: dict[str, float], previous_totals: dict[str, float], title: str
) -> io.BytesIO:
    all_categories = sorted(set(current_totals.keys()) | set(previous_totals.keys()))
    current_values = [current_totals.get(cat, 0.0) for cat in all_categories]
    previous_values = [previous_totals.get(cat, 0.0) for cat in all_categories]
    labels = [CATEGORY_CODE_TO_NAME.get(cat, cat) for cat in all_categories]

    x = list(range(len(all_categories)))
    width = 0.38

    fig, ax = plt.subplots(figsize=(11, 6))
    ax.bar([i - width / 2 for i in x], previous_values, width, label="חודש קודם")
    ax.bar([i + width / 2 for i in x], current_values, width, label="חודש נוכחי")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=25, ha="right")
    ax.set_ylabel("סכום")
    ax.set_title(title)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.35)

    image = io.BytesIO()
    fig.savefig(image, format="png", bbox_inches="tight")
    plt.close(fig)
    image.seek(0)
    return image


def month_name_hebrew(month: int) -> str:
    names = [
        "ינואר",
        "פברואר",
        "מרץ",
        "אפריל",
        "מאי",
        "יוני",
        "יולי",
        "אוגוסט",
        "ספטמבר",
        "אוקטובר",
        "נובמבר",
        "דצמבר",
    ]
    return names[month - 1]


def category_keyboard() -> InlineKeyboardMarkup:
    rows = []
    for i in range(0, len(CATEGORIES), 2):
        line = []
        for label, code in CATEGORIES[i : i + 2]:
            line.append(InlineKeyboardButton(label, callback_data=f"cat:{code}"))
        rows.append(line)
    rows.append([InlineKeyboardButton("ביטול", callback_data="cancel")])
    return InlineKeyboardMarkup(rows)


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("➕ הוספת הוצאה", callback_data=MENU_ADD),
                InlineKeyboardButton("🗑 מחיקת הוצאה", callback_data=MENU_DELETE),
            ],
            [
                InlineKeyboardButton("🥧 תרשים עוגה", callback_data=MENU_PIE),
                InlineKeyboardButton("📊 השוואת חודשים", callback_data=MENU_COMPARE),
            ],
            [
                InlineKeyboardButton("📋 הוצאות החודש", callback_data=MENU_LIST),
                InlineKeyboardButton("❓ עזרה", callback_data=MENU_HELP),
            ],
        ]
    )


async def send_text(
    update: Update, text: str, reply_markup: InlineKeyboardMarkup | None = None
) -> None:
    if update.message:
        await update.message.reply_text(text, reply_markup=reply_markup)
    elif update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=reply_markup)


async def send_photo(
    update: Update, photo: io.BytesIO, caption: str
) -> None:
    if update.message:
        await update.message.reply_photo(photo=photo, caption=caption)
    elif update.callback_query:
        await update.callback_query.message.reply_photo(photo=photo, caption=caption)


async def show_main_menu(update: Update, text: str = "מה תרצה/י לעשות עכשיו?") -> None:
    await send_text(update, text, reply_markup=main_menu_keyboard())


def delete_keyboard(rows: list[tuple[int, float, str, str]]) -> InlineKeyboardMarkup:
    buttons = []
    for expense_id, amount, category, created_at in rows:
        ts = datetime.fromisoformat(created_at).strftime("%d/%m %H:%M")
        cat_name = CATEGORY_CODE_TO_NAME.get(category, category)
        label = f"❌ {ts} | {cat_name} | ₪{amount:.2f}"
        buttons.append([InlineKeyboardButton(label, callback_data=f"del:{expense_id}")])
    buttons.append([InlineKeyboardButton("ביטול", callback_data="cancel_delete")])
    return InlineKeyboardMarkup(buttons)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "היי! אני בוט מעקב הוצאות.\n\n"
        "אפשר לעבוד רק עם הכפתורים כאן, בלי להקליד פקודות.\n\n"
        "פקודות חשובות:\n"
        "/add - הוספת הוצאה חדשה\n"
        "/delete - מחיקת הוצאה קיימת\n"
        "/list - רשימת הוצאות החודש\n"
        "/pie - תרשים עוגה לחודש הנוכחי\n"
        "/compare - השוואה בין החודש הנוכחי לקודם\n"
        "/help - עזרה"
    )
    await show_main_menu(update, text)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await start(update, context)


async def add_expense_entry(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    await send_text(update, "בחר/י קטגוריה להוצאה:", reply_markup=category_keyboard())
    return CATEGORY_SELECTED


async def add_expense_from_menu(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("בחר/י קטגוריה להוצאה:", reply_markup=category_keyboard())
    return CATEGORY_SELECTED


async def category_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == "cancel":
        await query.edit_message_text("בוטל.")
        await show_main_menu(update)
        return ConversationHandler.END

    category = query.data.split(":", maxsplit=1)[1]
    context.user_data["selected_category"] = category
    await query.edit_message_text(
        f"נבחרה קטגוריה: {CATEGORY_CODE_TO_NAME.get(category, category)}\n"
        "עכשיו שלח/י סכום (למשל: 34.90)"
    )
    return WAITING_FOR_AMOUNT


def parse_amount(text: str) -> float:
    normalized = text.strip().replace(",", ".")
    amount = Decimal(normalized)
    if amount <= 0:
        raise InvalidOperation("Amount must be positive")
    return float(amount)


async def amount_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    category = context.user_data.get("selected_category")
    if not category:
        await update.message.reply_text("לא נמצאה קטגוריה. נסה/י שוב עם /add")
        return ConversationHandler.END

    try:
        amount = parse_amount(update.message.text)
    except (InvalidOperation, ValueError):
        await update.message.reply_text("סכום לא תקין. נא לשלוח מספר חיובי, למשל 42.5")
        return WAITING_FOR_AMOUNT

    user_id = update.effective_user.id
    save_expense(user_id=user_id, amount=amount, category=category)

    await update.message.reply_text(
        f"נשמרה הוצאה: ₪{amount:.2f} בקטגוריה {CATEGORY_CODE_TO_NAME.get(category, category)}"
    )
    context.user_data.pop("selected_category", None)
    await show_main_menu(update)
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if update.message:
        await update.message.reply_text("בוטל.")
    elif update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text("בוטל.")
    await show_main_menu(update)
    return ConversationHandler.END


async def pie(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    now = datetime.now()
    rows = get_expenses_by_month(update.effective_user.id, now.year, now.month)
    if not rows:
        await send_text(update, "אין עדיין הוצאות לחודש הנוכחי.")
        await show_main_menu(update)
        return

    totals = aggregate_by_category(rows)
    chart = plot_pie_chart(totals, f"הוצאות - {month_name_hebrew(now.month)} {now.year}")
    await send_photo(update, photo=chart, caption="תרשים עוגה חודשי")
    await show_main_menu(update)


async def list_month_expenses(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    now = datetime.now()
    rows = get_expenses_by_month(update.effective_user.id, now.year, now.month)
    if not rows:
        await send_text(update, "אין עדיין הוצאות לחודש הנוכחי.")
        await show_main_menu(update)
        return

    lines = [f"📋 הוצאות {month_name_hebrew(now.month)} {now.year}:"]
    total = 0.0
    for amount, category, created_at in reversed(rows):
        ts = datetime.fromisoformat(created_at).strftime("%d/%m %H:%M")
        cat_name = CATEGORY_CODE_TO_NAME.get(category, category)
        lines.append(f"- {ts} | {cat_name} | ₪{amount:.2f}")
        total += amount

    lines.append("")
    lines.append(f"סה\"כ החודש: ₪{total:.2f}")
    await send_text(update, "\n".join(lines))
    await show_main_menu(update)


async def delete_expense_entry(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    rows = get_recent_expenses(update.effective_user.id, limit=10)
    if not rows:
        await send_text(update, "אין הוצאות למחיקה כרגע.")
        await show_main_menu(update)
        return

    await send_text(
        update,
        "בחר/י הוצאה למחיקה (10 האחרונות):",
        reply_markup=delete_keyboard(rows),
    )


async def delete_expense_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    await query.answer()

    if query.data == "cancel_delete":
        await query.edit_message_text("בוטל.")
        await show_main_menu(update)
        return

    expense_id_text = query.data.split(":", maxsplit=1)[1]
    try:
        expense_id = int(expense_id_text)
    except ValueError:
        await query.edit_message_text("מזהה הוצאה לא תקין.")
        await show_main_menu(update)
        return

    deleted = delete_expense_by_id(update.effective_user.id, expense_id)
    if deleted:
        await query.edit_message_text("ההוצאה נמחקה בהצלחה.")
    else:
        await query.edit_message_text("לא הצלחתי למחוק (אולי כבר נמחקה).")
    await show_main_menu(update)


async def compare(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    now = datetime.now()
    current_rows = get_expenses_by_month(update.effective_user.id, now.year, now.month)

    if now.month == 1:
        prev_year, prev_month = now.year - 1, 12
    else:
        prev_year, prev_month = now.year, now.month - 1

    previous_rows = get_expenses_by_month(
        update.effective_user.id, prev_year, prev_month
    )

    if not current_rows and not previous_rows:
        await send_text(update, "אין מספיק נתונים להשוואה כרגע.")
        await show_main_menu(update)
        return

    current_totals = aggregate_by_category(current_rows)
    previous_totals = aggregate_by_category(previous_rows)
    title = (
        f"השוואת הוצאות: {month_name_hebrew(prev_month)} {prev_year} "
        f"מול {month_name_hebrew(now.month)} {now.year}"
    )
    chart = plot_compare_chart(current_totals, previous_totals, title)
    await send_photo(update, photo=chart, caption="השוואה חודשית לפי קטגוריות")
    await show_main_menu(update)


async def main_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    action = query.data.split(":", maxsplit=1)[1]

    if action == "delete":
        await delete_expense_entry(update, context)
    elif action == "pie":
        await pie(update, context)
    elif action == "compare":
        await compare(update, context)
    elif action == "list":
        await list_month_expenses(update, context)
    elif action == "help":
        await start(update, context)


def build_application(token: str) -> Application:
    app = Application.builder().token(token).build()

    conversation = ConversationHandler(
        entry_points=[
            CommandHandler("add", add_expense_entry),
            CallbackQueryHandler(add_expense_from_menu, pattern=r"^menu:add$"),
        ],
        states={
            CATEGORY_SELECTED: [CallbackQueryHandler(category_chosen, pattern=r"^(cat:|cancel)")],
            WAITING_FOR_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, amount_received)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        per_chat=True,
        per_user=True,
        per_message=False,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("delete", delete_expense_entry))
    app.add_handler(CommandHandler("list", list_month_expenses))
    app.add_handler(CommandHandler("pie", pie))
    app.add_handler(CommandHandler("compare", compare))
    app.add_handler(
        CallbackQueryHandler(
            main_menu_callback, pattern=r"^menu:(delete|pie|compare|list|help)$"
        )
    )
    app.add_handler(
        CallbackQueryHandler(delete_expense_callback, pattern=r"^(del:|cancel_delete)")
    )
    app.add_handler(conversation)
    return app


def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("Missing BOT_TOKEN environment variable")

    init_db()
    app = build_application(token)
    logger.info("Database mode: %s", "PostgreSQL" if USE_POSTGRES else "SQLite")
    logger.info("Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
