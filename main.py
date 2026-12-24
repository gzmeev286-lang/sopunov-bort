"""Gift Garant — бот координации сделок без хранения денег и NFT.

BOT_TOKEN обязателен. Данные сделок хранятся в SQLite-файле deals.sqlite.
Бот не принимает платежи, не подтверждает оплату и не может сам переместить
подарок из Telegram-профиля. Передача выполняется владельцами самостоятельно
через официальные функции Telegram.
"""
import os
import sqlite3
import secrets
import string
import html
import json
from pathlib import Path
from threading import RLock

import telebot
from telebot import types

TOKEN = (os.getenv("BOT_TOKEN") or "").strip()
if not TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN в переменных окружения хостинга.")

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")
EXPECTED_BOT_USERNAME = (os.getenv("EXPECTED_BOT_USERNAME", "giftotcnftsell_bot") or "").strip().lstrip("@").lower()

# Необязательный отдельный бот для служебных уведомлений в тему группы.
LOG_TOKEN = os.getenv("LOG_BOT_TOKEN", "").strip()
LOG_CHAT_ID_RAW = os.getenv("LOG_BOT_CHAT_ID", "").strip()
LOG_THREAD_ID_RAW = os.getenv("LOG_BOT_THREAD_ID", "").strip()
MANAGER_ID_RAW = os.getenv("MANAGER_ID", "8989223069").strip()
try:
    MANAGER_ID = int(MANAGER_ID_RAW) if MANAGER_ID_RAW else None
except ValueError:
    MANAGER_ID = None
log_bot = telebot.TeleBot(LOG_TOKEN) if LOG_TOKEN else None
try:
    LOG_CHAT_ID = int(LOG_CHAT_ID_RAW) if LOG_CHAT_ID_RAW else None
    LOG_THREAD_ID = int(LOG_THREAD_ID_RAW) if LOG_THREAD_ID_RAW else None
except ValueError:
    LOG_CHAT_ID = None
    LOG_THREAD_ID = None

def log_event(message):
    if not log_bot or not LOG_CHAT_ID:
        return
    try:
        kwargs = {}
        if LOG_THREAD_ID:
            kwargs["message_thread_id"] = LOG_THREAD_ID
        log_bot.send_message(LOG_CHAT_ID, message, **kwargs)
    except Exception as exc:
        print(f"Не удалось отправить лог: {exc}")

DATA_DIR = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parent))).expanduser()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "deals.sqlite"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
USE_POSTGRES = bool(DATABASE_URL)
db_lock = RLock()
user_states = {}

class DBConnection:
    """Небольшой адаптер: один SQL-код работает с SQLite и PostgreSQL."""
    def __init__(self, conn, postgres):
        self.conn = conn
        self.postgres = postgres

    def execute(self, query, params=()):
        if self.postgres:
            query = query.replace("?", "%s")
        return self.conn.execute(query, params)

    def commit(self):
        return self.conn.commit()

    def __enter__(self):
        self.conn.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        return self.conn.__exit__(exc_type, exc, tb)

def db():
    if USE_POSTGRES:
        import psycopg
        from psycopg.rows import dict_row
        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=15)
        return DBConnection(conn, True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return DBConnection(conn, False)

def init_db():
    with db_lock, db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS deals (
            code TEXT PRIMARY KEY,
            creator_id BIGINT NOT NULL,
            creator_name TEXT NOT NULL,
            creator_role TEXT NOT NULL,
            partner_id BIGINT,
            partner_name TEXT,
            item TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        con.commit()

class BlueButton(types.InlineKeyboardButton):
    """Синяя кнопка Telegram."""
    def to_dict(self):
        data = super().to_dict()
        data["style"] = "primary"
        return data

    def to_json(self):
        return json.dumps(self.to_dict(), ensure_ascii=False)


def menu():
    k = types.InlineKeyboardMarkup(row_width=1)
    k.add(
        BlueButton("📩 Управление реквизитами", callback_data="menu:details"),
        BlueButton("📝 Создать сделку", callback_data="menu:create"),
        BlueButton("💱 Обменник", callback_data="menu:exchange"),
        BlueButton("🔗 Реферальная ссылка", callback_data="menu:referral"),
        BlueButton("➕ Пополнить баланс", callback_data="menu:topup"),
        BlueButton("💰 Мой баланс", callback_data="menu:balance"),
        BlueButton("🔑 Войти по коду", callback_data="menu:join"),
        BlueButton("📂 Мои сделки", callback_data="menu:deals"),
        BlueButton("🛡 Правила безопасности", callback_data="menu:safety"),
        BlueButton("📞 Поддержка", url="https://t.me/sopunov912")
    )
    return k

@bot.callback_query_handler(func=lambda c: c.data.startswith("menu:"))
def menu_action(call):
    action = call.data.split(":", 1)[1]
    uid = call.from_user.id
    bot.answer_callback_query(call.id)
    if action == "details":
        bot.send_message(call.message.chat.id,
            "📩 <b>Управление реквизитами</b>\n\n"
            "Не отправляй сюда номера карт, пароли или секретные данные. "
            "Для связи используй поддержку: @sopunov912", reply_markup=menu())
    elif action == "exchange":
        bot.send_message(call.message.chat.id,
            "💱 <b>Обменник</b>\n\nРаздел обмена сейчас недоступен. "
            "Бот не проводит обмен и не принимает средства.", reply_markup=menu())
    elif action == "referral":
        me = bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{uid}"
        bot.send_message(call.message.chat.id,
            f"🔗 <b>Ваша ссылка:</b>\n<code>{link}</code>", reply_markup=menu())
    elif action == "topup":
        bot.send_message(call.message.chat.id,
            "➕ <b>Пополнение баланса</b>\n\n"
            "Пополнение и реальные денежные балансы в этой версии не поддерживаются.",
            reply_markup=menu())
    elif action == "balance":
        bot.send_message(call.message.chat.id,
            "💰 <b>Мой баланс</b>\n\n"
            "В этой версии нет денежного баланса и учёта реальных средств.",
            reply_markup=menu())
    elif action == "create":
        user_states[uid] = {"step": "item"}
        bot.send_message(call.message.chat.id,
            "🔷 <b>Создание сделки</b>\n\n"
            "Напиши, какой подарок или предмет обсуждается. "
            "Не указывай пароли, коды и платёжные данные.")
    elif action == "join":
        user_states[uid] = {"step": "join_code"}
        bot.send_message(call.message.chat.id, "🔑 <b>Вход по коду</b>\n\nОтправь 8-значный код приглашения.")
    elif action == "deals":
        with db_lock, db() as con:
            rows = con.execute(
                "SELECT * FROM deals WHERE creator_id=? OR partner_id=? ORDER BY created_at DESC LIMIT 10",
                (uid, uid)
            ).fetchall()
        if not rows:
            bot.send_message(call.message.chat.id, "📂 У тебя пока нет сделок.", reply_markup=menu())
        else:
            for d in rows:
                bot.send_message(call.message.chat.id, deal_card(d), reply_markup=menu())
    elif action == "safety":
        bot.send_message(call.message.chat.id,
            "🛡 <b>Правила безопасности</b>\n"
            "• Не отправляй подарки или деньги на личные аккаунты посредников.\n"
            "• Не сообщай коды входа, пароли и облачные пароли.\n"
            "• Проверяй профиль второго участника самостоятельно.\n"
            "• Передачу подарка подтверждай только официальным интерфейсом Telegram.\n"
            "• Статус в боте не доказывает факт оплаты или получения NFT.",
            reply_markup=menu())

def display_name(user):
    return user.username and "@" + user.username or (user.first_name or "Участник")

def make_code():
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))

def get_deal(code):
    with db_lock, db() as con:
        return con.execute("SELECT * FROM deals WHERE code=?", (code.upper(),)).fetchone()

def notify_user(uid, text, markup=None):
    if uid:
        try:
            bot.send_message(uid, text, reply_markup=markup)
        except Exception as exc:
            print(f"Не удалось отправить уведомление {uid}: {exc}")

def deal_card(d):
    creator_role = "Покупатель" if d["creator_role"] == "buyer" else "Продавец"
    partner_role = "Покупатель" if d["creator_role"] == "seller" else "Продавец"
    partner = html.escape(d["partner_name"] or "Ожидает участника")
    return (
        f"🔷 <b>Сделка {html.escape(d['code'])}</b>\n"
        f"📦 Предмет: {html.escape(d['item'])}\n"
        f"👤 Создатель: {html.escape(d['creator_name'])} ({creator_role})\n"
        f"👥 Второй участник: {partner} ({partner_role})\n"
        f"📌 Статус: <b>{html.escape(d['status'])}</b>\n\n"
        "Важно: бот только фиксирует договорённости и статусы. "
        "Он не хранит деньги, не проверяет оплату и не передаёт NFT."
    )

@bot.message_handler(commands=["start", "help"])
def start(message):
    text = (
        "<b>Добро пожаловать в Gift Garant – P2P-сделки</b>\n\n"
        "<b>💼 Покупайте и продавайте Telegram-подарки</b>\n"
        "Создавайте сделки, приглашайте второго участника и отмечайте этапы.\n\n"
        "🔹 Управление реквизитами\n"
        "🔹 Реферальная система\n\n"
        "👇 <b>Выберите нужный раздел в меню ниже!</b>"
    )
    log_event(f"🔷 Gift Garant: пользователь {message.from_user.id} открыл /start")
    photo = Path(__file__).with_name("ava.jpg")
    if photo.is_file():
        try:
            with photo.open("rb") as f:
                bot.send_photo(message.chat.id, f, caption=text, reply_markup=menu())
            return
        except Exception as exc:
            print("Фото не отправлено:", exc)
    bot.send_message(message.chat.id, text, reply_markup=menu())

@bot.message_handler(func=lambda m: m.text == "➕ Создать сделку")
def create_start(message):
    user_states[message.from_user.id] = {"step": "item"}
    bot.send_message(message.chat.id, "Напиши, какой подарок или предмет обсуждается. Не указывай пароли, коды и платёжные данные.")

@bot.message_handler(func=lambda m: m.text == "🔑 Войти по коду")
def join_start(message):
    user_states[message.from_user.id] = {"step": "join_code"}
    bot.send_message(message.chat.id, "Отправь 8-значный код приглашения.")

@bot.message_handler(func=lambda m: m.text == "📂 Мои сделки")
def my_deals(message):
    uid = message.from_user.id
    with db_lock, db() as con:
        rows = con.execute(
            "SELECT * FROM deals WHERE creator_id=? OR partner_id=? ORDER BY created_at DESC LIMIT 10",
            (uid, uid)
        ).fetchall()
    if not rows:
        bot.send_message(message.chat.id, "У тебя пока нет сделок.", reply_markup=menu())
        return
    for d in rows:
        bot.send_message(message.chat.id, deal_card(d))

@bot.message_handler(func=lambda m: m.text == "🛡 Безопасность")
def safety(message):
    bot.send_message(message.chat.id,
        "🛡 <b>Правила безопасности</b>\n"
        "• Не отправляй подарки или деньги на личные аккаунты посредников.\n"
        "• Не сообщай коды входа, пароли и облачные пароли.\n"
        "• Проверяй профиль второго участника самостоятельно.\n"
        "• Передачу подарка подтверждай только официальным интерфейсом Telegram.\n"
        "• Статус в боте не доказывает факт оплаты или получения NFT.")

@bot.callback_query_handler(func=lambda c: c.data.startswith("role:"))
def choose_role(call):
    uid = call.from_user.id
    state = user_states.get(uid)
    if not state or state.get("step") != "role":
        bot.answer_callback_query(call.id, "Начни создание сделки заново.")
        return
    role = call.data.split(":", 1)[1]
    code = make_code()
    name = display_name(call.from_user)
    with db_lock, db() as con:
        while con.execute("SELECT 1 FROM deals WHERE code=?", (code,)).fetchone():
            code = make_code()
        con.execute(
            "INSERT INTO deals(code,creator_id,creator_name,creator_role,item,status) VALUES(?,?,?,?,?,?)",
            (code, uid, name, role, state["item"], "Ожидает второго участника")
        )
        con.commit()
    user_states.pop(uid, None)
    d = get_deal(code)
    bot.answer_callback_query(call.id, "Карточка создана")
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("✅ Отметить согласие", callback_data=f"agree:{code}"))
    kb.row(types.InlineKeyboardButton("📦 Отметить передачу участнику", callback_data=f"handoff:{code}"))
    log_event(f"🆕 Создана карточка сделки {code}. Создатель ID: {uid}. Роль: {role}.")
    bot.send_message(call.message.chat.id,
        deal_card(d) + f"\n\n🔑 <b>Код приглашения: <code>{code}</code></b>\n"
        "Отправь этот код второму участнику. Он должен открыть бота и нажать «Войти по коду».",
        reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("agree:"))
def agree(call):
    code = call.data.split(":", 1)[1]
    d = get_deal(code)
    if not d or call.from_user.id not in (d["creator_id"], d["partner_id"]):
        bot.answer_callback_query(call.id, "Сделка не найдена или ты не участник.")
        return
    with db_lock, db() as con:
        con.execute("UPDATE deals SET status=? WHERE code=?", ("Участники подтвердили условия", code))
        con.commit()
    d = get_deal(code)
    bot.answer_callback_query(call.id, "Отметка сохранена")
    log_event(f"✅ Отметка согласия по сделке {code}. Пользователь ID: {call.from_user.id}. Это не проверка оплаты.")
    text = deal_card(d) + "\n\nОба участника могут отметить согласие. Эта отметка не подтверждает оплату."
    notify_user(d["creator_id"], text)
    notify_user(d["partner_id"], text)

@bot.callback_query_handler(func=lambda c: c.data.startswith("handoff:"))
def handoff(call):
    code = call.data.split(":", 1)[1]
    d = get_deal(code)
    if not d or call.from_user.id not in (d["creator_id"], d["partner_id"]):
        bot.answer_callback_query(call.id, "Сделка не найдена или ты не участник.")
        return
    with db_lock, db() as con:
        con.execute("UPDATE deals SET status=? WHERE code=?", ("Участник отметил передачу подарка", code))
        con.commit()
    d = get_deal(code)
    bot.answer_callback_query(call.id, "Статус обновлён")
    log_event(f"🎁 Отметка передачи по сделке {code}. Пользователь ID: {call.from_user.id}. Передача не проверена ботом.")
    text = deal_card(d) + "\n\n⚠️ Это только отметка пользователя, бот не проверял передачу."
    notify_user(d["creator_id"], text)
    notify_user(d["partner_id"], text)

@bot.callback_query_handler(func=lambda c: c.data.startswith("manager_sent:"))
def manager_sent(call):
    code = call.data.split(":", 1)[1]
    d = get_deal(code)
    if not d or call.from_user.id not in (d["creator_id"], d["partner_id"]):
        bot.answer_callback_query(call.id, "Сделка не найдена или ты не участник.")
        return
    with db_lock, db() as con:
        con.execute("UPDATE deals SET status=? WHERE code=?",
                    ("Участник отметил отправку NFT менеджеру @wesume — ожидается ручное подтверждение", code))
        con.commit()
    d = get_deal(code)
    bot.answer_callback_query(call.id, "Отметка сохранена")
    log_event(f"📨 Пользователь отметил отправку NFT менеджеру по сделке {code}. ID: {call.from_user.id}. Передача не проверена.")
    note = (
        deal_card(d) +
        "\n\n📨 Старая отметка отправки NFT менеджеру. Не отправляй активы на личный аккаунт. "
        "Это не подтверждает фактическую передачу. Менеджер должен отдельно проверить её."
    )
    notify_user(d["creator_id"], note)
    notify_user(d["partner_id"], note)

@bot.message_handler(commands=["manager_confirm"])
def manager_confirm(message):
    if not MANAGER_ID or message.from_user.id != MANAGER_ID:
        bot.reply_to(message, "Команда доступна только менеджеру после настройки MANAGER_ID.")
        return
    parts = (message.text or "").split()
    if len(parts) != 2:
        bot.reply_to(message, "Формат: /manager_confirm КОД_СДЕЛКИ")
        return
    code = parts[1].upper()
    d = get_deal(code)
    if not d:
        bot.reply_to(message, "Сделка не найдена.")
        return
    with db_lock, db() as con:
        con.execute("UPDATE deals SET status=? WHERE code=?",
                    ("Менеджер вручную подтвердил получение NFT", code))
        con.commit()
    d = get_deal(code)
    log_event(f"✅ Менеджер вручную подтвердил получение NFT по сделке {code}.")
    note = deal_card(d) + "\\n\\nМенеджер вручную отметил получение. Бот не проверяет блокчейн или Telegram-передачу."
    notify_user(d["creator_id"], note)
    notify_user(d["partner_id"], note)
    bot.reply_to(message, "Ручная отметка сохранена. Участники уведомлены.")

@bot.message_handler(func=lambda m: True, content_types=["text"])
def text_router(message):
    uid = message.from_user.id
    state = user_states.get(uid)
    if not state:
        bot.send_message(message.chat.id, "Выбери действие в меню или отправь /start.", reply_markup=menu())
        return
    if state["step"] == "item":
        item = message.text.strip()
        if len(item) < 2 or len(item) > 180:
            bot.send_message(message.chat.id, "Опиши предмет короче (2–180 символов).")
            return
        user_states[uid] = {"step": "role", "item": item}
        kb = types.InlineKeyboardMarkup()
        kb.row(
            types.InlineKeyboardButton("🔵 Я покупатель", callback_data="role:buyer"),
            types.InlineKeyboardButton("🔷 Я продавец", callback_data="role:seller")
        )
        bot.send_message(message.chat.id, "Выбери свою роль:", reply_markup=kb)
        return
    if state["step"] == "join_code":
        code = message.text.strip().upper()
        if len(code) != 8:
            bot.send_message(message.chat.id, "Код должен содержать 8 символов. Попробуй ещё раз.")
            return
        d = get_deal(code)
        if not d:
            bot.send_message(message.chat.id, "Такой код не найден. Проверь его и отправь снова.")
            return
        if d["creator_id"] == uid:
            bot.send_message(message.chat.id, "Нельзя присоединиться к собственной сделке.")
            return
        if d["partner_id"]:
            bot.send_message(message.chat.id, "К этой сделке уже присоединился второй участник.")
            return
        name = display_name(message.from_user)
        with db_lock, db() as con:
            con.execute("UPDATE deals SET partner_id=?, partner_name=?, status=? WHERE code=? AND partner_id IS NULL",
                        (uid, name, "Ожидает подтверждения участников", code))
            con.commit()
        user_states.pop(uid, None)
        d = get_deal(code)
        kb = types.InlineKeyboardMarkup()
        kb.row(types.InlineKeyboardButton("✅ Отметить согласие", callback_data=f"agree:{code}"))
        kb.row(types.InlineKeyboardButton("📦 Отметить передачу участнику", callback_data=f"handoff:{code}"))
        log_event(f"👥 К сделке {code} присоединился участник ID: {uid}.")
        card = deal_card(d) + "\n\nКнопки отмечают только действия пользователя и не являются проверкой оплаты или передачи."
        bot.send_message(message.chat.id, card, reply_markup=kb)
        notify_user(d["creator_id"], "👥 К сделке присоединился второй участник.\n\n" + card, kb)
        return

if __name__ == "__main__":
    init_db()
    me = bot.get_me()
    actual_username = (me.username or "").lower()
    if EXPECTED_BOT_USERNAME and actual_username != EXPECTED_BOT_USERNAME:
        raise RuntimeError(
            f"Неверный BOT_TOKEN: подключён @{me.username or 'без username'}, "
            f"ожидался @{EXPECTED_BOT_USERNAME}. Проверь токен в настройках хостинга."
        )
    print(f"Бот @{me.username} запущен. База:", "PostgreSQL" if USE_POSTGRES else str(DB_PATH), flush=True)
    log_event(f"🚀 Бот @{me.username} запущен. Служебные логи подключены.")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
