import telebot
from telebot import types
import json
import html
import random
import string
import os
from datetime import datetime
from decimal import Decimal, InvalidOperation
from telebot.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault
from functools import wraps
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path


class GreenButton(types.InlineKeyboardButton):
    """Кнопка в фирменном синем стиле Telegram (Bot API 9.4+)."""
    def to_dict(self):
        d = super().to_dict()
        d['style'] = 'primary'
        return d

    def to_json(self):
        import json as _json
        return _json.dumps(self.to_dict())

BOT_TOKEN = (os.getenv("BOT_TOKEN") or "").strip()
if not BOT_TOKEN:
    raise SystemExit("Не задан BOT_TOKEN в переменных окружения хостинга.")

bot = telebot.TeleBot(BOT_TOKEN)
EXPECTED_BOT_USERNAME = (os.getenv("EXPECTED_BOT_USERNAME", "giftgarantnftotc_bot") or "").strip().lstrip("@").lower()

DATA_DIR = Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parent).expanduser()
DATA_DIR.mkdir(parents=True, exist_ok=True)

def parse_ids(raw_value, variable_name):
    result = []
    for part in raw_value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = int(part)
        except ValueError as exc:
            raise RuntimeError(f"{variable_name} должен содержать Telegram ID через запятую.") from exc
        if value <= 0:
            raise RuntimeError(f"{variable_name}: Telegram ID должен быть положительным.")
        if value not in result:
            result.append(value)
    return result

OWNERS = parse_ids(os.getenv("OWNER_IDS", "8754670802"), "OWNER_IDS")
if not OWNERS:
    raise RuntimeError("Укажи хотя бы один Telegram ID в OWNER_IDS.")
ADMINS = OWNERS.copy()

LOG_CHANNEL_ID = int(os.getenv("LOG_BOT_CHAT_ID", "-1005800230332"))
LOG_THREAD_ID_RAW = (os.getenv("LOG_BOT_THREAD_ID", "2") or "").strip()
LOG_THREAD_ID = int(LOG_THREAD_ID_RAW) if LOG_THREAD_ID_RAW else None
LOG_BOT_TOKEN = (os.getenv("LOG_BOT_TOKEN") or "").strip()
log_bot = telebot.TeleBot(LOG_BOT_TOKEN) if LOG_BOT_TOKEN else bot

log_message_ids = {}
user_states = {}
photo_message_ids = {}
photo_menu_message_ids = set()

def edit_screen_text(*args, **kwargs):
    """Обновляет текстовый экран или подпись единственного фото-меню."""
    message_id = kwargs.get("message_id")
    chat_id = kwargs.get("chat_id")
    text_value = kwargs.get("text", args[0] if args else None)

    if message_id in photo_menu_message_ids:
        caption_kwargs = {key: value for key, value in kwargs.items() if key != "text"}
        try:
            return bot.edit_message_caption(
                caption=text_value, chat_id=chat_id, message_id=message_id,
                **{key: value for key, value in caption_kwargs.items()
                   if key not in ("chat_id", "message_id")}
            )
        except telebot.apihelper.ApiTelegramException as exc:
            error_text = str(exc).lower()
            if "caption" not in error_text and "too long" not in error_text:
                raise
            try:
                bot.delete_message(chat_id, message_id)
            except telebot.apihelper.ApiTelegramException:
                pass
            photo_menu_message_ids.discard(message_id)
            sent = bot.send_message(
                chat_id, text_value,
                reply_markup=kwargs.get("reply_markup"),
                parse_mode=kwargs.get("parse_mode")
            )
            photo_message_ids[chat_id] = sent.message_id
            return sent

    return bot.edit_message_text(*args, **kwargs)
user_data = {}
referral_data = {}
deal_creation_messages = {}
deal_message_id = {}

def data_file(filename):
    path = (DATA_DIR / filename).resolve()
    root = DATA_DIR.resolve()
    if path != root and root not in path.parents:
        raise ValueError("Недопустимый путь к файлу данных.")
    return path

def load_data(filename):
    path = data_file(filename)
    try:
        with path.open('r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

def save_data(data, filename):
    path = data_file(filename)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open('w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)
    print(f"Сохранён файл данных: {path.name}", flush=True)

data = load_data('data.json')
orders = load_data('orders.json')
topups = load_data('topups.json')
referral_data = load_data('referrals.json')
loaded_admins = load_data('admins.json')
if isinstance(loaded_admins, list):
    ADMINS.extend(int(admin) for admin in loaded_admins if int(admin) not in ADMINS)

def generate_deal_code():
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=10))

def build_main_menu_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.row(
        GreenButton("🔷 Войти по коду", callback_data='enter_deal_code'),
        GreenButton("🔷 Создать сделку", callback_data='create_deal')
    )
    markup.row(
        GreenButton("💳 Реквизиты", callback_data='manage_details'),
        GreenButton("📘 Мои сделки", callback_data='my_deals')
    )
    markup.row(
        GreenButton("💱 Обменник", callback_data='exchange'),
        GreenButton("🔗 Рефералы", callback_data='referral_link')
    )
    markup.row(GreenButton("🛟 Поддержка", url="tg://user?id=8754670802"))
    return markup


def main_menu_text():
    return (
        "🔷 <b>GIFT GARANT</b> 💠\n"
        "<i>Надёжное сопровождение\nP2P-сделок</i>\n\n"
        "✨ <b>Добро пожаловать!</b>\n\n"
        "🤝 Gift Garant помогает\n"
        "организовать P2P-сделку:\n"
        "согласовать условия, выбрать\n"
        "способ оплаты и отслеживать\n"
        "каждый этап.\n\n"
        "🛡️ Всё важное — в одном чате.\n\n"
        "👇 Выберите действие:\n\n"
        "💙 <i>Безопасность • Прозрачные\n"
        "условия • Контроль сделки</i>"
    )


def send_main_menu(chat_id):
    menu_text = main_menu_text()
    markup = build_main_menu_markup()
    avatar_path = Path(__file__).resolve().parent / "ava.jpg"
    if avatar_path.is_file():
        try:
            with avatar_path.open("rb") as avatar:
                sent_message = bot.send_photo(
                    chat_id, avatar, caption=menu_text,
                    reply_markup=markup, parse_mode='HTML'
                )
            photo_message_ids[chat_id] = sent_message.message_id
            photo_menu_message_ids.add(sent_message.message_id)
            return
        except Exception as exc:
            print(f"Не удалось отправить меню с ava.jpg: {exc}", flush=True)
    sent_message = bot.send_message(
        chat_id, menu_text, reply_markup=markup, parse_mode='HTML'
    )
    photo_message_ids[chat_id] = sent_message.message_id


GUIDE_PAGES = [
    (
        "<b>📖 ИНСТРУКЦИЯ GIFT GARANT</b>\n"
        "<i>Страница 1 из 4 · Начало работы</i>\n\n"
        "🔷 <b>О сервисе</b>\n"
        "GIFT GARANT помогает участникам оформить сделку, сохранить её условия "
        "и получать уведомления о ходе процесса. Бот не заменяет проверку действий "
        "участников и не подтверждает оплату автоматически, если это отдельно не указано.\n\n"
        "📝 <b>Создание сделки</b>\n"
        "1. Нажмите «Создать сделку» в главном меню.\n"
        "2. Выберите свою роль — покупатель или продавец.\n"
        "3. Заполните запрашиваемые поля.\n"
        "4. Проверьте сумму, валюту, описание и данные второй стороны.\n"
        "5. Передайте второй стороне ссылку или код сделки, если бот их сформировал."
    ),
    (
        "<b>📖 ИНСТРУКЦИЯ GIFT GARANT</b>\n"
        "<i>Страница 2 из 4 · Оплата и передача подарка</i>\n\n"
        "💳 <b>Оплата</b>\n"
        "Покупатель и продавец согласовывают способ оплаты и используют реквизиты, "
        "указанные в карточке сделки. Следуйте текущим сообщениям бота. Не считайте "
        "оплату подтверждённой только по скриншоту или сообщению от другой стороны.\n\n"
        "🎁 <b>Передача NFT</b>\n"
        "Передача Telegram-подарка выполняется продавцом вручную. Перед отправкой "
        "сверьте получателя и сам подарок с условиями сделки. Не передавайте подарок "
        "по реквизитам или ссылкам, присланным посторонними аккаунтами."
    ),
    (
        "<b>📖 ИНСТРУКЦИЯ GIFT GARANT</b>\n"
        "<i>Страница 3 из 4 · Подтверждение и настройки</i>\n\n"
        "✅ <b>Подтверждение получения</b>\n"
        "После передачи подарка следуйте инструкции в карточке сделки. Статус "
        "получения должен быть подтверждён предусмотренным в боте способом. "
        "Если сведения о передаче не совпадают, обратитесь в поддержку до дальнейших действий.\n\n"
        "💼 <b>Реквизиты</b>\n"
        "Откройте раздел «Реквизиты», чтобы добавить или изменить доступные платёжные "
        "данные. Вводите только те данные, которыми вы вправе делиться для расчётов "
        "по сделке.\n\n"
        "🔗 <b>Реферальная ссылка</b>\n"
        "Откройте соответствующий раздел, скопируйте персональную ссылку и отправьте "
        "её тем, кого хотите пригласить."
    ),
    (
        "<b>📖 ИНСТРУКЦИЯ GIFT GARANT</b>\n"
        "<i>Страница 4 из 4 · Поддержка</i>\n\n"
        "🔵 <b>Связь с поддержкой</b>\n"
        "Если возник вопрос по работе бота или статусу сделки, воспользуйтесь кнопкой "
        "«Поддержка» в главном меню. В обращении укажите код сделки и кратко опишите "
        "ситуацию. Не отправляйте пароли, коды входа Telegram или секретные фразы кошелька.\n\n"
        "💠 <b>Спасибо, что пользуетесь GIFT GARANT!</b>\n"
        "Для возврата к основным функциям нажмите кнопку «В главное меню»."
    )
]


def show_guide_page(chat_id, message_id, page):
    page = max(0, min(page, len(GUIDE_PAGES) - 1))
    markup = types.InlineKeyboardMarkup(row_width=2)
    navigation = []
    if page > 0:
        navigation.append(GreenButton("⬅️ Назад", callback_data=f'guide_page_{page - 1}'))
    if page < len(GUIDE_PAGES) - 1:
        navigation.append(GreenButton("Далее ➡️", callback_data=f'guide_page_{page + 1}'))
    if navigation:
        markup.row(*navigation)
    markup.add(GreenButton("🏠 В главное меню", callback_data='back_to_menu'))
    edit_screen_text(
        GUIDE_PAGES[page],
        chat_id=chat_id,
        message_id=message_id,
        parse_mode='HTML',
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'usage_guide')
def usage_guide(call):
    bot.answer_callback_query(call.id)
    show_guide_page(call.message.chat.id, call.message.message_id, 0)


@bot.callback_query_handler(func=lambda call: call.data.startswith('guide_page_'))
def guide_page(call):
    try:
        page = int(call.data.rsplit('_', 1)[1])
    except (ValueError, IndexError):
        bot.answer_callback_query(call.id, "Не удалось открыть страницу.", show_alert=True)
        return
    bot.answer_callback_query(call.id)
    show_guide_page(call.message.chat.id, call.message.message_id, page)


def log_to_channel(message):
    try:
        kwargs = {"parse_mode": "HTML"}
        if LOG_THREAD_ID:
            kwargs["message_thread_id"] = LOG_THREAD_ID
        log_bot.send_message(LOG_CHANNEL_ID, message, **kwargs)
    except Exception as exc:
        print(f"Ошибка отправки в лог-канал: {exc}", flush=True)
        try:
            with (DATA_DIR / "error_log.txt").open('a', encoding='utf-8') as f:
                f.write(f"{datetime.now()}: {exc}\n")
        except OSError as file_exc:
            print(f"Не удалось сохранить ошибку логирования: {file_exc}", flush=True)
def admin_only(handler):
    @wraps(handler)
    def wrapped(update):
        if update.from_user.id not in ADMINS:
            if hasattr(update, 'message'):
                bot.answer_callback_query(update.id, "Доступ только для администраторов.")
            else:
                bot.send_message(update.chat.id, "Доступ только для администраторов.")
            return
        return handler(update)
    return wrapped

def main_admin_only(handler):
    @wraps(handler)
    def wrapped(message):
        if message.from_user.id not in OWNERS:
            bot.send_message(message.chat.id, "Эта команда доступна только владельцам бота.")
            return
        return handler(message)
    return wrapped

def get_admins_list():
    admins_list = []
    for admin_id in ADMINS:
        try:
            username = bot.get_chat(admin_id).username if bot.get_chat(admin_id).username else "Нет username"
            admins_list.append(f"@{username} (ID: {admin_id})")
        except telebot.apihelper.ApiTelegramException:
            admins_list.append(f"Недоступно (ID: {admin_id})")
    return "\n".join(admins_list) if admins_list else "Список админов пуст."

@bot.message_handler(commands=['start'])
def start(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    deal_code = message.text.split(' ')[1] if len(message.text.split(' ')) > 1 else None
    ref_code = message.text.split(' ')[1] if len(message.text.split(' ')) > 1 and message.text.split(' ')[1].startswith('ref_') else None

    if ref_code:
        handle_referral(message, ref_code, user_id)
        return

    if deal_code:
        handle_deal_start(message, deal_code, user_id)
        return

    send_main_menu(chat_id)

    if str(user_id) not in data:
        data[str(user_id)] = {'successful_deals': 0}
        save_data(data, 'data.json')

def handle_referral(message, ref_code, user_id):
    referrer_id = ref_code.split('_')[1]
    if str(user_id) == referrer_id:
        bot.send_message(message.chat.id, "Вы не можете быть своим собственным рефералом!")
        return

    bot.send_message(message.chat.id, f"Вы были приглашены пользователем {referrer_id}!")

    if str(user_id) not in data:
        data[str(user_id)] = {'successful_deals': 0, 'referrer': referrer_id}
    else:
        data[str(user_id)]['referrer'] = referrer_id
    save_data(data, 'data.json')

@bot.callback_query_handler(func=lambda call: call.data == 'my_deals')
def my_deals(call):
    user_id = call.from_user.id
    user_deals = []
    for code, deal in orders.items():
        if str(deal.get('buyer_id')) == str(user_id) or str(deal.get('seller_id')) == str(user_id):
            user_deals.append((code, deal))
    user_deals.sort(key=lambda item: str(item[1].get('created_at', '')), reverse=True)
    if not user_deals:
        text_value = "📘 <b>Мои сделки</b>\n\nУ вас пока нет сохранённых активных сделок."
    else:
        lines = ["📘 <b>Мои сделки</b>", ""]
        for code, deal in user_deals[:10]:
            status = html.escape(str(deal.get('status', 'неизвестен')))
            amount = html.escape(str(deal.get('amount', '—')))
            currency = html.escape(str(deal.get('currency', '')))
            role = "покупатель" if str(deal.get('buyer_id')) == str(user_id) else "продавец"
            lines.append(
                f"🔹 <b>#{html.escape(str(code))}</b> · {role}\n"
                f"Сумма: <code>{amount} {currency}</code>\n"
                f"Статус: <code>{status}</code>"
            )
        text_value = "\n\n".join(lines)
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu'))
    bot.answer_callback_query(call.id)
    edit_screen_text(
        text_value,
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        parse_mode='HTML',
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'referral_link')
def referral_link(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    bot_username = bot.get_me().username

    ref_link = f"https://t.me/{bot_username}?start=ref_{user_id}"

    num_referrals = 0
    earned_from_referrals = 0.0
    if str(user_id) in referral_data:
        num_referrals = referral_data[str(user_id)]['referrals']
        earned_from_referrals = referral_data[str(user_id)]['earned']

    markup = types.InlineKeyboardMarkup(row_width=1)
    item_back_to_menu = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item_back_to_menu)

    edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             text=f"🔗 Ваша реферальная ссылка:\n\n"
                                     f"<code>{ref_link}</code>\n\n"
                                     f"👥 <b>Количество рефералов:</b> {num_referrals}\n"
                                     f"💰 <b>Заработано с рефералов:</b> {earned_from_referrals:.1f} TON\n"
                                     f"40% от комиссии бота",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'manage_details')
def manage_details(call):
    chat_id = call.message.chat.id

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("💳 Добавить/изменить карту", callback_data='add_card')
    item_wallet = GreenButton("💎 Добавить/изменить TON-кошелёк", callback_data='add_ton_wallet')
    item2 = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item1, item_wallet, item2)

    edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             text="<b>📥 Управление реквизитами</b>\n\n"
                                     "<i>Используйте кнопки ниже чтобы добавить/изменить реквизиты</i>👇",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'add_ton_wallet')
def add_ton_wallet(call):
    chat_id = call.message.chat.id

    user_states[chat_id] = 'waiting_for_ton_wallet'

    markup = types.InlineKeyboardMarkup(row_width=1)
    item_back_to_menu = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item_back_to_menu)

    if str(call.from_user.id) in data and 'ton' in data[str(call.from_user.id)]:
        edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 text=f"<b>🔑 Ваш текущий TON-кошелек:</b> <code>{data[str(call.from_user.id)]['ton']}</code>\n\n"
                                         "Отправьте новый адрес кошелька для изменения или нажмите кнопку ниже для возврата в меню.",
                                 parse_mode='HTML', reply_markup=markup)
    else:
        edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 text="<b>🔑 Добавьте ваш TON-кошелек:</b>\n\nПожалуйста, отправьте адрес вашего кошелька",
                                 parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'add_card')
def add_card(call):
    chat_id = call.message.chat.id

    user_states[chat_id] = 'waiting_for_card'

    markup = types.InlineKeyboardMarkup(row_width=1)
    item_back_to_menu = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item_back_to_menu)

    if str(call.from_user.id) in data and 'card' in data[str(call.from_user.id)]:
        edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 text=f"<b>💳 Ваши текущие реквизиты карты:</b> <code>{data[str(call.from_user.id)]['card']}</code>\n\n"
                                         "Отправьте новые реквизиты для изменения или нажмите кнопку ниже для возврата в меню.",
                                 parse_mode='HTML', reply_markup=markup)
    else:
        edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 text="<b>💳 Добавьте ваши реквизиты:</b>\n\n"
                                         "Пожалуйста, отправьте реквизиты в таком формате:\n\n"
                                         "<code>1234567891012345</code>",
                                 parse_mode='HTML', reply_markup=markup)

@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_ton_wallet')
def process_ton_wallet(message):
    chat_id = message.chat.id
    ton_wallet = message.text
    user_id = message.from_user.id

    if str(user_id) not in data:
        data[str(user_id)] = {}
    data[str(user_id)]['ton'] = ton_wallet
    save_data(data, 'data.json')

    user_states.pop(chat_id)

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item1)

    edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             text=f"<b>🔑 Ваш текущий TON-кошелек:</b> <code>{ton_wallet}</code>\n\n"
                                     "Отправьте новый адрес кошелька для изменения или нажмите кнопку ниже для возврата в меню.",
                             parse_mode='HTML', reply_markup=markup)

@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_card')
def process_card(message):
    chat_id = message.chat.id
    card_details = message.text
    user_id = message.from_user.id

    if str(user_id) not in data:
        data[str(user_id)] = {}
    data[str(user_id)]['card'] = card_details
    save_data(data, 'data.json')

    user_states.pop(chat_id)

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item1)

    edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             text=f"<b>💳 Ваши текущие реквизиты карты:</b> <code>{card_details}</code>\n\n"
                                     "Отправьте новые реквизиты для изменения или нажмите кнопку ниже для возврата в меню.",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'enter_deal_code')
def enter_deal_code(call):
    chat_id = call.message.chat.id
    user_data[chat_id] = {'role': 'buyer'}
    user_states[chat_id] = 'waiting_for_buyer_deal_code'
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu'))
    bot.answer_callback_query(call.id)
    edit_screen_text(
        "🔷 <b>Вход в сделку</b>\n\n"
        "Отправьте код сделки или ссылку Gift Garant.\n"
        "Например: <code>abcdefgh12</code>",
        chat_id=chat_id,
        message_id=call.message.message_id,
        parse_mode='HTML',
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'create_deal')
def create_deal(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    user_states.pop(chat_id, None)
    user_data[chat_id] = {'role': None, 'creator_id': user_id}

    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        GreenButton("🟢 Я продавец", callback_data='role_seller'),
        GreenButton("🔵 Я покупатель", callback_data='role_buyer'),
        GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    )
    bot.answer_callback_query(call.id)
    edit_screen_text(
        chat_id=chat_id,
        message_id=call.message.message_id,
        text="🤝 <b>Выберите свою роль в сделке:</b>\n\n"
             "🟢 <b>Продавец</b> — создаёт предложение и отправляет ссылку покупателю.\n"
             "🔵 <b>Покупатель</b> — вводит ссылку или код уже созданной сделки.",
        parse_mode='HTML', reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'role_seller')
def choose_seller_role(call):
    chat_id = call.message.chat.id
    user_data.setdefault(chat_id, {})['role'] = 'seller'
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        GreenButton("💎 TON", callback_data='deal_ton'),
        GreenButton("💳 На карту", callback_data='deal_card'),
        GreenButton("⭐ Stars", callback_data='deal_stars'),
        GreenButton("🔙 Назад", callback_data='create_deal')
    )
    bot.answer_callback_query(call.id)
    edit_screen_text(
        chat_id=chat_id, message_id=call.message.message_id,
        text="🟢 <b>Вы продавец.</b>\n\n💰 Выберите метод получения оплаты:",
        parse_mode='HTML', reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'role_buyer')
def choose_buyer_role(call):
    chat_id = call.message.chat.id
    user_data[chat_id] = {'role': 'buyer'}
    user_states[chat_id] = 'waiting_for_buyer_deal_code'
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu'))
    bot.answer_callback_query(call.id)
    edit_screen_text(
        chat_id=chat_id, message_id=call.message.message_id,
        text="🔵 <b>Вы покупатель.</b>\n\n"
             "Отправьте ссылку на сделку Gift Garant или её код.\n"
             "Например: <code>abcdefgh12</code>",
        parse_mode='HTML', reply_markup=markup
    )


@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_buyer_deal_code')
def process_buyer_deal_code(message):
    import re
    chat_id = message.chat.id
    raw_value = (message.text or '').strip()
    match = re.search(r'(?:start=|#)?([a-zA-Z0-9]{10})$', raw_value)
    if not match:
        bot.send_message(chat_id, "❌ Не удалось распознать код. Отправьте 10-значный код сделки или ссылку на неё.")
        return
    deal_code = match.group(1).lower()
    if deal_code not in orders:
        bot.send_message(chat_id, "❌ Сделка с таким кодом не найдена. Проверьте ссылку или код.")
        return
    user_states.pop(chat_id, None)
    user_data.pop(chat_id, None)
    handle_deal_start(message, deal_code, message.from_user.id)

@bot.callback_query_handler(func=lambda call: call.data == 'deal_ton')
def deal_ton(call):
    chat_id = call.message.chat.id
    user_states[chat_id] = 'waiting_for_deal_amount'
    user_data.setdefault(chat_id, {}).update({
        'role': 'seller', 'currency': 'TON', 'payment_method': 'ton'
    })
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu'))
    bot.answer_callback_query(call.id)
    edit_screen_text(
        chat_id=chat_id, message_id=call.message.message_id,
        text="💼 <b>Создание сделки</b>\n\n"
             "💎 Введите сумму в TON, например: <code>5.5</code>\n"
             "<i>Оплата будет списана с баланса Gift Garant.</i>",
        parse_mode='HTML', reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data == 'deal_card')
def deal_card(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id

    if str(user_id) not in data or 'card' not in data[str(user_id)]:
        markup = types.InlineKeyboardMarkup(row_width=1)
        item1 = GreenButton("📩 Управление реквизитами", callback_data='manage_details')
        markup.add(item1)
        edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 text="❌ <b>Сначала добавьте ваш номер карты перед созданием сделки.</b>",
                                 parse_mode='HTML', reply_markup=markup)
    else:
        user_states[chat_id] = 'waiting_for_deal_amount'
        user_data.setdefault(chat_id, {}).update({'role': 'seller', 'currency': 'TON', 'payment_method': 'card'})
        markup = types.InlineKeyboardMarkup(row_width=1)
        item1 = GreenButton("💱 Изменить валюту", callback_data='change_currency')
        item2 = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
        markup.add(item1, item2)

        edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 text="💼 <b>Создание сделки</b>\n\n"
                                         "Введите сумму TON сделки в формате: <code>100.5</code>",
                                 parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'deal_stars')
def deal_stars(call):
    chat_id = call.message.chat.id
    user_states[chat_id] = 'waiting_for_deal_amount'
    user_data.setdefault(chat_id, {}).update({
        'role': 'seller', 'currency': 'Stars', 'payment_method': 'stars'
    })
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu'))
    bot.answer_callback_query(call.id)
    edit_screen_text(
        chat_id=chat_id, message_id=call.message.message_id,
        text="💼 <b>Создание сделки</b>\n\n"
             "⭐ Введите количество Stars, например: <code>100</code>\n"
             "<i>Оплата будет списана с баланса Gift Garant.</i>",
        parse_mode='HTML', reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data == 'change_currency')
def change_currency(call):
    chat_id = call.message.chat.id

    markup = types.InlineKeyboardMarkup(row_width=4)
    item1 = GreenButton("RUB 🇷🇺", callback_data='select_currency_RUB')
    item2 = GreenButton("UAH 🇺🇦", callback_data='select_currency_UAH')
    item3 = GreenButton("KZT 🇰🇿", callback_data='select_currency_KZT')
    item4 = GreenButton("BYN 🇧🇾", callback_data='select_currency_BYN')
    item5 = GreenButton("UZS 🇺🇿", callback_data='select_currency_UZS')
    item6 = GreenButton("KGS 🇰🇬", callback_data='select_currency_KGS')
    item7 = GreenButton("AZN 🇦🇿", callback_data='select_currency_AZN')
    item8 = GreenButton("TON 💎", callback_data='select_currency_TON')
    item9 = GreenButton("🔙 Назад", callback_data='back_to_deal_amount')
    markup.add(item1, item2, item3, item4)
    markup.add(item5, item6, item7, item8)
    markup.add(item9)

    edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             text="💱 <b>Выберите валюту для сделки:</b>",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('select_currency_'))
def select_currency(call):
    chat_id = call.message.chat.id
    currency = call.data.split('_')[2]

    user_data[chat_id]['currency'] = currency

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("💱 Изменить валюту", callback_data='change_currency')
    item2 = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item1, item2)

    edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             text=f"💼 <b>Создание сделки</b>\n\n"
                                     f"Введите сумму {currency} сделки в формате: <code>100.5</code>",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'back_to_deal_amount')
def back_to_deal_amount(call):
    chat_id = call.message.chat.id
    currency = user_data[chat_id]['currency']

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("💱 Изменить валюту", callback_data='change_currency')
    item2 = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item1, item2)

    edit_screen_text(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             text=f"💼 <b>Создание сделки</b>\n\n"
                                     f"Введите сумму {currency} сделки в формате: <code>100.5</code>",
                             parse_mode='HTML', reply_markup=markup)

@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_deal_amount')
def process_deal_amount(message):
    chat_id = message.chat.id
    raw_amount = (message.text or '').strip().replace(',', '.')
    currency = user_data.get(chat_id, {}).get('currency')

    try:
        amount = Decimal(raw_amount)
        if not amount.is_finite() or amount <= 0 or amount > Decimal('1000000000'):
            raise InvalidOperation
        if currency == 'Stars':
            if amount != amount.to_integral_value():
                bot.send_message(chat_id, "❌ Для Stars укажите целое число, например 100.")
                return
        else:
            amount = amount.quantize(Decimal('0.000000001'))
    except (InvalidOperation, ValueError):
        bot.send_message(chat_id, "❌ Некорректная сумма. Введите число больше 0, например 5.5.")
        return

    user_data.setdefault(chat_id, {})['deal_amount'] = format(amount, 'f')
    user_states[chat_id] = 'waiting_for_deal_description'
    bot.send_message(
        chat_id,
        "<b>Опишите предмет сделки:</b>\n\n"
        "<blockquote><i>Например: ссылка на подарок или текстовое описание товара</i></blockquote>",
        parse_mode='HTML'
    )

@bot.callback_query_handler(func=lambda call: call.data == 'confirm_send_gift')
def confirm_send_gift(call):
    chat_id = call.message.chat.id
    
    # Удаляем сообщение с кнопкой
    try:
        bot.delete_message(chat_id, call.message.message_id)
    except telebot.apihelper.ApiTelegramException:
        pass
    
    # Отправляем сообщение о подтверждении
    bot.send_message(chat_id, "✅ Вы подтвердили отправку подарка менеджеру. Теперь введите описание сделки:")
@bot.message_handler(commands=['buy'])
@admin_only
def buy_command(message):
    deal_code = message.text.split(' ')[1] if len(message.text.split(' ')) > 1 else None
    if not deal_code:
        bot.send_message(message.chat.id, "Пожалуйста, укажите код сделки после команды /buy")
        return
    process_buy(message.chat.id, deal_code, message.from_user.id)

def process_buy(admin_chat_id, deal_code, admin_id):
    if deal_code and deal_code in orders:
        deal = orders[deal_code]
        if deal.get('payment_method') in ('ton', 'stars') and deal.get('currency') in ('TON', 'Stars'):
            bot.send_message(admin_chat_id, "Эта сделка оплачивается только балансом самого покупателя. Команда /buy для неё отключена.")
            return
        seller_id = deal['seller_id']
        try:
            seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
            admin_username = bot.get_chat(admin_id).username if bot.get_chat(admin_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"
            admin_username = "Недоступно"

        orders[deal_code]['status'] = 'paid'
        orders[deal_code]['buyer_id'] = admin_id
        save_data(orders, 'orders.json')

        print(f"После /buy: orders[{deal_code}] = {orders[deal_code]}")

        # Уведомление админу с кнопкой подтверждения оплаты
        admin_message = f"✅ Вы подтвердили отправку подарка для сделки #{deal_code}.\nОжидайте подтверждение от покупателя."
        markup = types.InlineKeyboardMarkup(row_width=1)
        item_confirm_payment = GreenButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_by_admin_{deal_code}")
        markup.add(item_confirm_payment)
        bot.send_message(admin_chat_id, admin_message, reply_markup=markup)

#         log_message = f"""
# 🛠 <b>Лог команды /buy</b>
#
# 🔷 <b>Админ:</b> @{admin_username}
# 🔷 <b>Сделка:</b> <code>#{deal_code}</code>
# 🔷 <b>Описание:</b> <code>{deal['description']}</code>
# 🔷 <b>Статус:</b> <code>paid</code>
# 🔷 <b>Покупатель:</b> <code>@{admin_username}</code>
# """
#         log_to_channel(log_message)
    else:
        bot.send_message(admin_chat_id, "Сделка не найдена.")

NFT_RECIPIENT_ID = int(os.getenv("NFT_RECIPIENT_ID", "8754670802"))

def send_seller_nft_transfer_prompt(deal_code, deal):
    """Отправляет продавцу прозрачную инструкцию ручной передачи NFT."""
    seller_id = deal.get("seller_id")
    if not seller_id:
        return
    recipient_link = f"tg://user?id={NFT_RECIPIENT_ID}"
    amount = html.escape(str(deal.get("amount", "")))
    currency = html.escape(str(deal.get("currency", "")))
    description = html.escape(str(deal.get("description", "—")))
    message = (
        f"🔷 <b>GIFT GARANT — передача NFT</b>\n\n"
        f"Оплата по сделке <b>#{deal_code}</b> подтверждена.\n"
        f"<b>Сумма:</b> <code>{amount} {currency}</code>\n"
        f"<b>Описание:</b> {description}\n\n"
        "Бот не может открыть список подарков вашего личного Telegram-аккаунта. "
        "Выберите подарок самостоятельно в Telegram и вручную проверьте получателя.\n\n"
        f"<b>Получатель:</b> <a href=\"{recipient_link}\">аккаунт Gift Garant (ID {NFT_RECIPIENT_ID})</a>.\n"
        "Передавайте NFT только если согласны отправить его именно этому аккаунту. "
        "Бот не выполняет перевод и не проверяет его автоматически."
    )
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🎁 Передать NFT", callback_data=f"open_nft_transfer_{deal_code}"))
    bot.send_message(seller_id, message, reply_markup=markup, parse_mode="HTML")


@bot.callback_query_handler(func=lambda call: call.data.startswith("open_nft_transfer_"))
def open_nft_transfer(call):
    deal_code = call.data.replace("open_nft_transfer_", "", 1)
    deal = orders.get(deal_code)
    if not deal or str(call.from_user.id) != str(deal.get("seller_id")):
        bot.answer_callback_query(call.id, "Сделка не найдена или кнопка доступна только продавцу.", show_alert=True)
        return
    if deal.get("status") != "confirmed_payment":
        bot.answer_callback_query(call.id, "Сделка ещё не готова к передаче NFT.", show_alert=True)
        return
    message = (
        f"🎁 <b>Ручная передача NFT — сделка #{deal_code}</b>\n\n"
        "Откройте свой Telegram-профиль и самостоятельно выберите подарок для отправки. "
        "Настоящий список ваших подарков внутри этого бота недоступен.\n\n"
        f"<b>Получатель:</b> <a href=\"tg://user?id={NFT_RECIPIENT_ID}\">Gift Garant (ID {NFT_RECIPIENT_ID})</a>.\n\n"
        "После ручной отправки нажмите кнопку ниже. Нажатие только уведомит администратора "
        "и не выполняет перевод за вас."
    )
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("✅ Я передал NFT этому получателю", callback_data=f"confirm_send_{deal_code}"))
    bot.send_message(call.message.chat.id, message, reply_markup=markup, parse_mode="HTML")
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_payment_by_admin_'))
@admin_only
def confirm_payment_by_admin(call):
    chat_id = call.message.chat.id
    deal_code = call.data.replace('confirm_payment_by_admin_', '', 1)
    deal = orders.get(deal_code)
    if not deal:
        bot.answer_callback_query(call.id, "Сделка не найдена.", show_alert=True)
        return
    if deal.get('payment_method') in ('ton', 'stars') and deal.get('currency') in ('TON', 'Stars'):
        bot.answer_callback_query(call.id, "Оплату этой сделки подтверждает покупатель.", show_alert=True)
        return
    if deal.get('status') != 'paid':
        bot.answer_callback_query(call.id, "Оплата уже подтверждена или статус сделки изменился.", show_alert=True)
        return

    deal['status'] = 'confirmed_payment'
    save_data(orders, 'orders.json')
    seller_id = deal.get('seller_id')
    buyer_id = deal.get('buyer_id')
    try:
        seller_username = bot.get_chat(seller_id).username or "Нет username"
    except Exception:
        seller_username = "Недоступно"
    try:
        buyer_username = bot.get_chat(buyer_id).username if buyer_id else "Нет username"
    except Exception:
        buyer_username = "Недоступно"

    send_seller_nft_transfer_prompt(deal_code, deal)
    if buyer_id:
        bot.send_message(
            buyer_id,
            f"💳 <b>Оплата по сделке #{deal_code} подтверждена.</b>\n"
            f"<b>Продавец:</b> @{html.escape(str(seller_username))}\n"
            f"<b>Сумма:</b> <code>{html.escape(str(deal.get('amount', '')))} {html.escape(str(deal.get('currency', '')))}</code>\n"
            f"<b>Описание:</b> {html.escape(str(deal.get('description', '—')))}\n\n"
            "Ожидайте уведомления о ручной передаче NFT и проверки получения администратором.",
            parse_mode='HTML'
        )
    try:
        edit_screen_text(
            chat_id=chat_id, message_id=call.message.message_id,
            text=f"✅ Оплата подтверждена для сделки #{deal_code}. Продавцу отправлена инструкция по ручной передаче NFT."
        )
    except telebot.apihelper.ApiTelegramException:
        bot.send_message(chat_id, f"✅ Оплата подтверждена для сделки #{deal_code}.")
    log_to_channel(
        f"🛠 <b>Оплата подтверждена администратором</b>\n\n"
        f"<b>Сделка:</b> #{deal_code}\n<b>Продавец:</b> <code>{seller_id}</code>\n"
        f"<b>Покупатель:</b> <code>{buyer_id}</code>\n<b>Статус:</b> <code>confirmed_payment</code>"
    )
    bot.answer_callback_query(call.id, "Оплата подтверждена")


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_payment_by_seller_'))
def confirm_payment_by_seller(call):
    deal_code = call.data.replace('confirm_payment_by_seller_', '', 1)
    deal = orders.get(deal_code)
    if not deal or str(call.from_user.id) != str(deal.get('seller_id')):
        bot.answer_callback_query(call.id, "Сделка не найдена или кнопка доступна только продавцу.", show_alert=True)
        return
    if deal.get('payment_method') in ('ton', 'stars') and deal.get('currency') in ('TON', 'Stars'):
        bot.answer_callback_query(call.id, "Оплату этой сделки подтверждает покупатель.", show_alert=True)
        return
    if deal.get('status') != 'paid':
        bot.answer_callback_query(call.id, "Оплата уже подтверждена или статус сделки изменился.", show_alert=True)
        return
    deal['status'] = 'confirmed_payment'
    save_data(orders, 'orders.json')
    send_seller_nft_transfer_prompt(deal_code, deal)
    try:
        edit_screen_text(
            chat_id=call.message.chat.id, message_id=call.message.message_id,
            text=f"✅ Оплата по сделке #{deal_code} подтверждена. Вам отправлена инструкция по ручной передаче NFT."
        )
    except telebot.apihelper.ApiTelegramException:
        pass
    buyer_id = deal.get('buyer_id')
    if buyer_id:
        bot.send_message(
            buyer_id,
            f"💳 Оплата по сделке <b>#{deal_code}</b> подтверждена. Ожидайте ручной передачи NFT и проверки получения.",
            parse_mode='HTML'
        )
    log_to_channel(f"🛠 <b>Оплата подтверждена продавцом</b>\n\n<b>Сделка:</b> #{deal_code}\n<b>Продавец:</b> <code>{deal.get('seller_id')}</code>")
    bot.answer_callback_query(call.id, "Инструкция по передаче отправлена")


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_send_'))
def confirm_send(call):
    deal_code = call.data.replace('confirm_send_', '', 1)
    deal = orders.get(deal_code)
    if not deal:
        bot.answer_callback_query(call.id, "Сделка не найдена.", show_alert=True)
        return
    if str(call.from_user.id) != str(deal.get('seller_id')):
        bot.answer_callback_query(call.id, "Подтвердить передачу может только продавец.", show_alert=True)
        return
    if deal.get('status') != 'confirmed_payment':
        bot.answer_callback_query(call.id, "Сделка ещё не готова к передаче NFT.", show_alert=True)
        return

    deal['status'] = 'seller_claimed_transfer'
    deal['seller_transfer_confirmed_at'] = datetime.utcnow().isoformat()
    save_data(orders, 'orders.json')
    bot.send_message(
        call.message.chat.id,
        f"✅ Вы отметили, что вручную передали NFT получателю по сделке <b>#{deal_code}</b>.\n"
        "Ожидайте проверки фактического получения администратором.",
        parse_mode='HTML'
    )
    seller_id = deal.get('seller_id')
    buyer_id = deal.get('buyer_id')
    admin_markup = types.InlineKeyboardMarkup(row_width=1)
    admin_markup.add(GreenButton("📥 Подтвердить получение NFT", callback_data=f"confirm_receive_{deal_code}"))
    admin_text = (
        f"🎁 <b>Продавец заявил о ручной передаче NFT</b>\n\n"
        f"<b>Сделка:</b> #{deal_code}\n"
        f"<b>Продавец ID:</b> <code>{seller_id}</code>\n"
        f"<b>Покупатель ID:</b> <code>{buyer_id}</code>\n"
        f"<b>Получатель NFT ID:</b> <code>{NFT_RECIPIENT_ID}</code>\n\n"
        "Проверьте фактическое получение NFT в аккаунте получателя. Подтверждайте только после проверки."
    )
    for admin_id in ADMINS:
        try:
            bot.send_message(admin_id, admin_text, reply_markup=admin_markup, parse_mode='HTML')
        except telebot.apihelper.ApiTelegramException as exc:
            print(f"Не удалось уведомить администратора {admin_id}: {exc}", flush=True)
    if buyer_id:
        bot.send_message(
            buyer_id,
            f"⏳ Продавец отметил передачу NFT по сделке <b>#{deal_code}</b>. Ожидается проверка получения администратором.",
            parse_mode='HTML'
        )
    bot.answer_callback_query(call.id, "Уведомление отправлено")


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_receive_'))
@admin_only
def confirm_receive(call):
    deal_code = call.data.replace('confirm_receive_', '', 1)
    deal = orders.get(deal_code)
    if not deal or deal.get('status') != 'seller_claimed_transfer':
        bot.answer_callback_query(call.id, "Сделка не найдена или передача ещё не заявлена.", show_alert=True)
        return
    deal['status'] = 'completed'
    deal['admin_received_nft_confirmed_at'] = datetime.utcnow().isoformat()

    # Если покупатель оплатил внутренним балансом, зачисляем удержанную сумму продавцу
    # только после подтверждения фактического получения NFT администратором.
    if deal.get('virtual_escrow'):
        escrow_currency = deal.get('escrow_currency')
        escrow_amount = Decimal(str(deal.get('escrow_amount', deal.get('amount', '0'))))
        if escrow_currency not in ('TON', 'Stars') or escrow_amount <= 0:
            bot.answer_callback_query(call.id, "Ошибка данных эскроу. Обратитесь к администратору.", show_alert=True)
            return
        seller_id = int(deal.get('seller_id'))
        seller_balance = get_user_balance(seller_id, escrow_currency) + escrow_amount
        set_user_balance(seller_id, escrow_currency, seller_balance)
        bot.send_message(
            seller_id,
            f"➕ После подтверждения получения NFT на ваш баланс зачислено "
            f"{format(escrow_amount, 'f')} {escrow_currency}. "
            f"Новый баланс: {format(seller_balance, 'f')} {escrow_currency}."
        )

    save_data(orders, 'orders.json')
    try:
        edit_screen_text(
            f"✅ Получение NFT по сделке #{deal_code} подтверждено администратором.",
            chat_id=call.message.chat.id, message_id=call.message.message_id
        )
    except telebot.apihelper.ApiTelegramException:
        bot.send_message(call.message.chat.id, f"✅ Получение NFT по сделке #{deal_code} подтверждено.")
    for uid in (deal.get('seller_id'), deal.get('buyer_id')):
        if uid:
            try:
                bot.send_message(uid, f"✅ Получение NFT по сделке <b>#{deal_code}</b> подтверждено администратором.", parse_mode='HTML')
            except telebot.apihelper.ApiTelegramException as exc:
                print(f"Не удалось отправить уведомление {uid}: {exc}", flush=True)
    log_to_channel(
        f"🎁 <b>Получение NFT подтверждено администратором</b>\n\n"
        f"<b>Сделка:</b> #{deal_code}\n<b>Продавец:</b> <code>{deal.get('seller_id')}</code>\n"
        f"<b>Покупатель:</b> <code>{deal.get('buyer_id')}</code>\n<b>Получатель:</b> <code>{NFT_RECIPIENT_ID}</code>"
    )
    bot.answer_callback_query(call.id, "Получение подтверждено")


EXCHANGE_RATES = {
    'RUB': 306.94,
    'UAH': 151.79,
    'KZT': 1835.68,
    'BYN': 11.95,
    'UZS': 47210.63,
    'KGS': 312.59
}

EXCHANGE_LIMITS = {
    'min': 1,
    'max': 1999.9
}

@bot.callback_query_handler(func=lambda call: call.data == 'exchange')
def exchange_menu(call):
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu'))
    edit_screen_text(
        "💱 <b>Обменник временно отключён</b>\n\n"
        "В Gift Garant TON и Stars используются только как единицы внутри бота. "
        "Обмен на реальные деньги и криптовалютные переводы не выполняются.",
        chat_id=call.message.chat.id, message_id=call.message.message_id,
        parse_mode='HTML', reply_markup=markup
    )
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda call: call.data.startswith('exchange_'))
def select_currency(call):
    bot.answer_callback_query(call.id, "Обменник отключён: TON и Stars являются единицами.", show_alert=True)

def get_flag(currency):
    flags = {
        'RUB': '🇷🇺',
        'UAH': '🇺🇦',
        'KZT': '🇰🇿',
        'BYN': '🇧🇾',
        'UZS': '🇺🇿',
        'KGS': '🇰🇬'
    }
    return flags.get(currency, '')

@bot.callback_query_handler(func=lambda call: call.data.startswith('start_exchange_'))
def start_exchange(call):
    bot.answer_callback_query(call.id, "Обменник отключён: реальные переводы не поддерживаются.", show_alert=True)

@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_exchange_amount')
def process_exchange_amount(message):
    chat_id = message.chat.id
    amount = message.text

    try:
        amount = float(amount)
        if amount < EXCHANGE_LIMITS['min'] or amount > EXCHANGE_LIMITS['max']:
            bot.send_message(chat_id,
                             f"❌ Сумма должна быть в пределах от {EXCHANGE_LIMITS['min']} до {EXCHANGE_LIMITS['max']} TON")
            return
    except ValueError:
        bot.send_message(chat_id, "❌ Некорректный формат суммы. Используйте формат 100.5")
        return

    user_data[chat_id]['exchange_amount'] = amount
    user_states[chat_id] = 'waiting_for_exchange_details'

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu')
    markup.add(item1)

    bot.send_message(chat_id, "💳 <b>Отправьте реквизиты для получения оплаты:</b>\n\n"
                              "Пример: <code>1234567891012345</code>",
                     parse_mode='HTML', reply_markup=markup)

@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_exchange_details')
def process_exchange_details(message):
    user_states.pop(message.chat.id, None)
    user_data.pop(message.chat.id, None)
    bot.send_message(
        message.chat.id,
        "💱 Обменник отключён. TON и Stars нельзя обменять на реальные деньги."
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith('cancel_exchange_'))
def cancel_exchange(call):
    chat_id = call.message.chat.id
    exchange_code = call.data.split('_')[2]

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("✅ Да, отменить", callback_data=f"confirm_cancel_exchange_{exchange_code}")
    item2 = GreenButton("🔙 Нет", callback_data="cancel_cancel_exchange")
    markup.add(item1, item2)

    bot.send_message(chat_id,
                     f"❌ <b>Вы уверены, что хотите отменить обмен #{exchange_code}?</b>\n\nЭто действие нельзя будет отменить.",
                     parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_cancel_exchange_'))
def confirm_cancel_exchange(call):
    chat_id = call.message.chat.id
    exchange_code = call.data.split('_')[3]

    if exchange_code in orders:
        del orders[exchange_code]
        save_data(orders, 'orders.json')

    if chat_id in deal_message_id:
        try:
            bot.delete_message(chat_id, deal_message_id[chat_id])
            del deal_message_id[chat_id]
        except telebot.apihelper.ApiTelegramException:
            pass

    try:
        bot.delete_message(chat_id, call.message.message_id)
    except telebot.apihelper.ApiTelegramException:
        pass

    log_message = f"""
🛠 <b>Отмена обмена</b>

🔷 <b>Обмен:</b> <code>#{exchange_code}</code>
"""
    log_to_channel(log_message)

@bot.callback_query_handler(func=lambda call: call.data == 'cancel_cancel_exchange')
def cancel_cancel_exchange(call):
    chat_id = call.message.chat.id
    bot.delete_message(chat_id, call.message.message_id)

@bot.message_handler(commands=['info_deal'])
@admin_only
def info_deal_command(message):
    deal_code = message.text.split(' ')[1] if len(message.text.split(' ')) > 1 else None
    if not deal_code:
        bot.send_message(message.chat.id, "Пожалуйста, укажите код сделки после команды /info_deal")
        return

    if deal_code and deal_code in orders:
        deal = orders[deal_code]
        status = deal['status']
        buyer_id = "Админ"
        seller_id = deal['seller_id']
        description = deal['description']
        amount = deal['amount']
        currency = deal['currency']

        status_text = {
            'open': 'Открыта',
            'paid': 'Оплачена (ожидает подтверждения)',
            'confirmed_payment': 'Оплата подтверждена',
            'sent_payment': 'Товар отправлен (ожидает подтверждения получения)'
        }.get(status, 'Неизвестный статус')

        info_message = f"""
💳 Информация о сделке #{deal_code}
🔍 Статус: {status_text}
👤 Покупатель: {buyer_id}
👤 Продавец: {seller_id}
💬 Описание: {description}
💰 Сумма: {amount} {currency}
"""
        markup = types.InlineKeyboardMarkup(row_width=1)
        if status == 'paid':
            item_confirm_payment = GreenButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_admin_{deal_code}")
            markup.add(item_confirm_payment)

        bot.send_message(message.chat.id, info_message, reply_markup=markup)

#         log_message = f"""
# 🛠 <b>Лог команды /info_deal</b>
#
# 🔷 <b>Админ:</b> @{bot.get_chat(message.from_user.id).username if bot.get_chat(message.from_user.id).username else 'Нет username'}
# 🔷 <b>Сделка:</b> <code>#{deal_code}</code>
# 🔷 <b>Статус:</b> <code>{status}</code>
# """
#         log_to_channel(log_message)
    else:
        bot.send_message(message.chat.id, "Сделка не найдена.")

@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_payment_admin_'))
@admin_only
def confirm_payment_admin(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[3]

    if deal_code and deal_code in orders:
        deal = orders[deal_code]
        if deal.get('payment_method') in ('ton', 'stars') and deal.get('currency') in ('TON', 'Stars'):
            bot.answer_callback_query(call.id, "оплату может подтвердить только покупатель кнопкой в сделке.", show_alert=True)
            return
        if deal['status'] != 'paid':
            bot.send_message(chat_id, "Оплата уже подтверждена или сделка имеет другой статус.")
            return

        orders[deal_code]['status'] = 'confirmed_payment'

        seller_id = deal['seller_id']
        try:
            seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"

        seller_message = f"✅ Админ подтвердил оплату по сделке #{deal_code}.\n\nТеперь отправьте покупателю товар/услугу."
        markup = types.InlineKeyboardMarkup(row_width=1)
        item_confirm_send = GreenButton("✅ Подтвердить отправку", callback_data=f"confirm_send_{deal_code}")
        markup.add(item_confirm_send)
        bot.send_message(seller_id, seller_message, reply_markup=markup)

        edit_screen_text(chat_id=chat_id, message_id=call.message.message_id,
                              text=f"✅ Оплата по сделке #{deal_code} подтверждена.\n\nПродавец должен отправить товар/услугу.")

        save_data(orders, 'orders.json')

        log_message = f"""
🛠 <b>Оплата подтверждена админом</b>

🔷 <b>Сделка:</b> <code>#{deal_code}</code>
🔷 <b>Продавец:</b> <code>@{seller_username}</code>
🔷 <b>Статус:</b> <code>confirmed_payment</code>
"""
        log_to_channel(log_message)
    else:
        bot.send_message(chat_id, "Сделка не найдена.")

@bot.message_handler(commands=['set_my_deals'])
@admin_only
def set_my_deals_command(message):
    try:
        num_deals = int(message.text.split(' ')[1])
    except (IndexError, ValueError):
        bot.send_message(message.chat.id, "Пожалуйста, укажите число после команды /set_my_deals")
        return

    user_id = message.from_user.id
    if str(user_id) not in data:
        data[str(user_id)] = {'successful_deals': 0}

    data[str(user_id)]['successful_deals'] = num_deals
    save_data(data, 'data.json')
    bot.send_message(message.chat.id, f"Успешные сделки установлены на {num_deals}.")

    log_message = f"""
🛠 <b>Лог команды /set_my_deals</b>

🔷 <b>Админ:</b> @{bot.get_chat(message.from_user.id).username if bot.get_chat(message.from_user.id).username else 'Нет username'}
🔷 <b>Количество сделок:</b> <code>{num_deals}</code>
"""
    log_to_channel(log_message)

@bot.message_handler(commands=['add_admin'])
@main_admin_only
def add_admin_command(message):
    try:
        new_admin_id = int(message.text.split(' ')[1])
    except (IndexError, ValueError):
        bot.send_message(message.chat.id, "Пожалуйста, укажите user ID нового админа после команды /add_admin")
        return

    if new_admin_id in ADMINS:
        bot.send_message(message.chat.id, "Этот user ID уже в списке админов.")
        return

    if new_admin_id in OWNERS:
        bot.send_message(message.chat.id, "Этот user ID уже является владельцем.")
        return

    ADMINS.append(new_admin_id)
    save_data(ADMINS, 'admins.json')
    admins_list = get_admins_list()
    bot.send_message(message.chat.id, f"User ID {new_admin_id} добавлен в список админов.\n\n<b>Текущий список админов:</b>\n{admins_list}", parse_mode='HTML')

    set_bot_commands()

    log_message = f"""
    🛠 <b>Лог команды /add_admin</b>

    🔷 <b>Админ:</b> @{bot.get_chat(message.from_user.id).username if bot.get_chat(message.from_user.id).username else 'Нет username'}
    🔷 <b>Добавлен админ:</b> <code>{new_admin_id}</code>
    """
    log_to_channel(log_message)


@bot.message_handler(commands=['del_admin'])
@main_admin_only
def del_admin_command(message):
    try:
        admin_to_delete = int(message.text.split(' ')[1])
    except (IndexError, ValueError):
        bot.send_message(message.chat.id, "Пожалуйста, укажите user ID админа для удаления после команды /del_admin")
        return

    if admin_to_delete not in ADMINS:
        bot.send_message(message.chat.id, "Этого user ID нет в списке админов.")
        return

    if admin_to_delete in OWNERS:
        bot.send_message(message.chat.id, "Нельзя удалить владельца.")
        return

    ADMINS.remove(admin_to_delete)
    save_data(ADMINS, 'admins.json')
    admins_list = get_admins_list()
    bot.send_message(message.chat.id,
                     f"User ID {admin_to_delete} удален из списка админов.\n\n<b>Текущий список админов:</b>\n{admins_list}",
                     parse_mode='HTML')

    set_bot_commands()

    log_message = f"""
    🛠 <b>Лог команды /del_admin</b>

    🔷 <b>Админ:</b> @{bot.get_chat(message.from_user.id).username if bot.get_chat(message.from_user.id).username else 'Нет username'}
    🔷 <b>Удален админ:</b> <code>{admin_to_delete}</code>
    """
    log_to_channel(log_message)


@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_deal_description')
def process_deal_description(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    description = (message.text or message.caption or '').strip()
    if not description:
        bot.send_message(chat_id, "❌ Не вижу описание. Отправьте текст или ссылку на подарок.")
        return

    current_user = user_data.get(chat_id, {})
    if current_user.get('role') != 'seller':
        user_states.pop(chat_id, None)
        bot.send_message(chat_id, "❌ Создавать предложение может только продавец. Нажмите /start и выберите роль заново.")
        return

    required_fields = ('deal_amount', 'currency', 'payment_method')
    if any(not current_user.get(field) for field in required_fields):
        user_states.pop(chat_id, None)
        user_data.pop(chat_id, None)
        bot.send_message(chat_id, "❌ Данные сделки потерялись. Начните создание сделки заново через /start.")
        return

    try:
        deal_code = generate_deal_code()
        deal = {
            'seller_id': user_id,
            'amount': current_user['deal_amount'],
            'description': description,
            'currency': current_user['currency'],
            'payment_method': current_user['payment_method'],
            'gift_recipient': 'buyer',
            'gift_type': 'telegram_collectible',
            'status': 'open'
        }
        orders[deal_code] = deal
        save_data(orders, 'orders.json')

        bot_username = bot.get_me().username
        deal_link = f"https://t.me/{bot_username}?start={deal_code}"
        safe_description = html.escape(description)
        safe_amount = html.escape(str(current_user['deal_amount']))
        safe_currency = html.escape(str(current_user['currency']))
        successful_deal_message = (
            "✅ <b>Сделка успешно создана!</b>\n\n"
            f"💰 Сумма: {safe_amount} {safe_currency}\n"
            f"📜 Описание: {safe_description}\n"
            "🎁 Получатель Telegram-подарка: <b>покупатель сделки</b>\n"
            f"🔗 Ссылка для покупателя: {deal_link}"
        )
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(GreenButton("❌ Отменить сделку", callback_data=f"cancel_deal_{deal_code}"))
        sent_message = bot.send_message(
            chat_id, successful_deal_message, parse_mode='HTML',
            reply_markup=markup, disable_web_page_preview=True
        )
        deal_creation_messages[deal_code] = sent_message.message_id

        deal_amount = current_user['deal_amount']
        currency = current_user['currency']
        payment_method = current_user['payment_method']
        user_states.pop(chat_id, None)
        user_data.pop(chat_id, None)

        seller_data = data.get(str(user_id), {})
        if payment_method == 'card':
            seller_requisites = seller_data.get('card', 'Не указаны')
        elif payment_method in ('ton', 'stars'):
            seller_requisites = 'Баланс Gift Garant'
        else:
            seller_requisites = 'Не указаны'

        try:
            seller_username = bot.get_chat(user_id).username or "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"

        log_message = f"""
🛠 Создана новая сделка:

🔷 Продавец: @{seller_username}
🔷 Получатель Telegram-подарка: покупатель сделки
🔷 Сумма: {deal_amount} {currency}
🔷 Описание: {html.escape(str(description))}
🔷 Реквизиты: {seller_requisites}
🔷 Тег сделки: #{deal_code}
"""
        log_to_channel(log_message)
    except Exception as exc:
        print(f"[DEAL CREATE ERROR] chat_id={chat_id}, user_id={user_id}: {exc!r}")
        import traceback
        traceback.print_exc()
        bot.send_message(chat_id, "❌ Не удалось создать сделку. Посмотрите ошибку в PowerShell и пришлите её без токена.")


def handle_deal_start(message, deal_code, user_id):
    chat_id = message.chat.id

    if deal_code and deal_code in orders:
        deal = orders[deal_code]
        seller_id = deal['seller_id']

        if int(user_id) == int(seller_id):
            bot.send_message(chat_id, "❌ Вы не можете участвовать в своей же сделке.")
            return

        # Проверяем, был ли покупатель уже добавлен в сделку
        if 'buyer_id' in deal and int(deal['buyer_id']) != int(user_id):
            bot.send_message(chat_id, "❌ В этой сделке уже есть покупатель.")
            return

        if 'buyer_id' in deal and int(deal['buyer_id']) == int(user_id):
            # Если покупатель уже участвует, просто обновляем интерфейс без повторного логирования
            send_deal_info(chat_id, deal_code, user_id, deal)
            return

        # Добавляем покупателя в сделку, если его там еще нет
        deal['buyer_id'] = user_id
        save_data(orders, 'orders.json')

        # Получаем информацию о продавце
        seller_info = data.get(str(seller_id), {})
        try:
            seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"
        seller_successful_deals = seller_info.get('successful_deals', 0)

        # Получаем информацию о покупателе
        buyer_info = data.get(str(user_id), {})
        try:
            buyer_username = bot.get_chat(user_id).username if bot.get_chat(user_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            buyer_username = "Недоступно"
        buyer_successful_deals = buyer_info.get('successful_deals', 0)

        # Формируем и отправляем уведомление продавцу
        notification_message = f"""
<b>Пользователь @{buyer_username}</b>
<b>Присоединился к сделке #{deal_code}</b>

<b>· Успешные сделки:</b> {buyer_successful_deals}
⚠️ <b>Проверьте соответствие пользователя</b>
"""
        bot.send_message(seller_id, notification_message, parse_mode='HTML')

        # Логируем событие и сохраняем ID сообщения
        log_message = f"""
🛠 <b>Пользователь присоединился к сделке</b>

🔷 <b>Покупатель:</b> @{buyer_username} ({user_id})
🔷 <b>Сделка:</b> #{deal_code}
🔷 <b>Продавец:</b> @{seller_username} ({seller_id})
"""
        sent_log_message = log_bot.send_message(LOG_CHANNEL_ID, log_message, parse_mode='HTML', message_thread_id=LOG_THREAD_ID)
        log_message_ids[deal_code] = sent_log_message.message_id  # Сохраняем ID сообщения

        # Отправляем информацию о сделке покупателю
        send_deal_info(chat_id, deal_code, user_id, deal)
    else:
        bot.send_message(chat_id, "Сделка не найдена.")

def send_deal_info(chat_id, deal_code, user_id, deal):
    seller_id = deal['seller_id']
    try:
        seller_username = bot.get_chat(seller_id).username or "Нет username"
    except telebot.apihelper.ApiTelegramException:
        seller_username = "Недоступно"

    seller_successful_deals = data.get(str(seller_id), {}).get('successful_deals', 0)
    amount = deal['amount']
    currency = deal['currency']
    description = deal['description']

    if deal.get('payment_method') in ('ton', 'stars') and currency in ('TON', 'Stars'):
        symbol = '💎' if currency == 'TON' else '⭐'
        buyer_balance = get_user_balance(user_id, currency)
        deal_info_message = (
            f"💳 <b>Информация о сделке #{deal_code}</b>\n\n"
            f"👤 <b>Вы покупатель в сделке.</b>\n"
            f"📌 Продавец: @{seller_username} <b>({seller_id})</b>\n"
            f"• Успешные сделки продавца: {seller_successful_deals}\n\n"
            f"• Вы покупаете: {description}\n"
            f"• Сумма: <code>{amount} {currency}</code> {symbol}\n"
            f"• Ваш баланс: <code>{format(buyer_balance, 'f')} {currency}</code>\n\n"
            "При нажатии кнопки сумма будет списана с вашего баланса "
            "и временно удержана до завершения сделки. Баланс используется только внутри бота; реальные переводы и вывод недоступны."
        )
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(GreenButton("✅ Оплатить", callback_data=f"confirm_payment_{deal_code}"))
        markup.add(GreenButton("❌ Выйти из сделки", callback_data=f"exit_deal_{deal_code}"))
    else:
        deal_info_message = (
            f"💳 <b>Информация о сделке #{deal_code}</b>\n\n"
            f"👤 <b>Вы покупатель в сделке.</b>\n"
            f"📌 Продавец: @{seller_username} <b>({seller_id})</b>\n"
            f"• Успешные сделки продавца: {seller_successful_deals}\n\n"
            f"• Вы покупаете: {description}\n"
            f"💰 Сумма: <code>{amount} {currency}</code>\n\n"
            "Для этой сделки оплата с баланса TON/Stars не предусмотрена."
        )
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(GreenButton("❌ Выйти из сделки", callback_data=f"exit_deal_{deal_code}"))

    sent_message = bot.send_message(chat_id, deal_info_message, parse_mode='HTML', reply_markup=markup)
    deal_message_id[chat_id] = sent_message.message_id

@bot.callback_query_handler(func=lambda call: call.data.startswith('exit_deal_'))
def exit_deal(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("✅ Да, покинуть", callback_data=f"confirm_exit_{deal_code}")
    item2 = GreenButton("🔙 Нет", callback_data="cancel_exit")
    markup.add(item1, item2)

    bot.send_message(chat_id,
                     f"❓ <b>Вы уверены, что хотите покинуть сделку #{deal_code}?</b>\n\nЭто действие уведомит продавца, и сделка будет возвращена в исходное состояние.",
                     parse_mode='HTML', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_exit_'))
def confirm_exit(call):
    chat_id = call.message.chat.id
    deal_code = call.data[len('confirm_exit_'):]
    deal = orders.get(deal_code)
    if not deal:
        bot.answer_callback_query(call.id, "Сделка не найдена.", show_alert=True)
        return
    if call.from_user.id != int(deal.get('buyer_id', 0)):
        bot.answer_callback_query(call.id, "Покинуть сделку может только покупатель.", show_alert=True)
        return
    if deal.get('virtual_escrow') or deal.get('status') != 'open':
        bot.answer_callback_query(call.id, "После оплаты выйти из сделки нельзя. Обратитесь к поддержке для отмены и возврата.", show_alert=True)
        return

    seller_id = int(deal['seller_id'])
    deal.pop('buyer_id', None)
    save_data(orders, 'orders.json')
    try:
        bot.send_message(seller_id, f"Покупатель покинул сделку #{deal_code}. Теперь к ней может присоединиться другой пользователь.")
    except telebot.apihelper.ApiTelegramException:
        pass

    if chat_id in deal_message_id:
        try:
            bot.delete_message(chat_id, deal_message_id[chat_id])
        except telebot.apihelper.ApiTelegramException:
            pass
        deal_message_id.pop(chat_id, None)
    try:
        bot.delete_message(chat_id, call.message.message_id)
    except telebot.apihelper.ApiTelegramException:
        pass
    bot.answer_callback_query(call.id, "Вы покинули сделку.")

@bot.callback_query_handler(func=lambda call: call.data == 'cancel_exit')
def cancel_exit(call):
    chat_id = call.message.chat.id
    bot.delete_message(chat_id, call.message.message_id)


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_payment_'))
def confirm_payment(call):
    chat_id = call.message.chat.id
    deal_code = call.data[len('confirm_payment_'):]
    deal = orders.get(deal_code)

    if not deal:
        bot.answer_callback_query(call.id, "Сделка не найдена.", show_alert=True)
        return
    if call.from_user.id != int(deal.get('buyer_id', 0)):
        bot.answer_callback_query(call.id, "Оплатить может только покупатель этой сделки.", show_alert=True)
        return
    if deal.get('status') != 'open':
        bot.answer_callback_query(call.id, "Сделка уже оплачена или закрыта.", show_alert=True)
        return
    currency = deal.get('currency')
    if deal.get('payment_method') not in ('ton', 'stars') or currency not in ('TON', 'Stars'):
        bot.answer_callback_query(call.id, "Для этой сделки оплата недоступна.", show_alert=True)
        return

    buyer_id = call.from_user.id
    seller_id = int(deal['seller_id'])
    amount = Decimal(str(deal['amount']))
    balance = get_user_balance(buyer_id, currency)
    if balance < amount:
        bot.answer_callback_query(
            call.id,
            f"Недостаточно {currency}. Ваш баланс: {format(balance, 'f')}.",
            show_alert=True
        )
        return

    # Списание с покупателя и удержание суммы в эскроу.
    set_user_balance(buyer_id, currency, balance - amount)
    deal['status'] = 'confirmed_payment'
    deal['virtual_escrow'] = True
    deal['escrow_amount'] = format(amount, 'f')
    deal['escrow_currency'] = currency
    deal['paid_at'] = datetime.utcnow().isoformat()
    save_data(data, 'data.json')
    save_data(orders, 'orders.json')

    symbol = '💎' if currency == 'TON' else '⭐'
    bot.answer_callback_query(call.id, "оплата прошла.")
    try:
        edit_screen_text(
            f"✅ оплата по сделке #{deal_code} принята.\n"
            f"Удержано: {format(amount, 'f')} {currency} {symbol}.\n"
            "Средства будут зачислены продавцу после подтверждения получения товара.",
            chat_id=chat_id, message_id=call.message.message_id
        )
    except telebot.apihelper.ApiTelegramException:
        pass

    send_seller_nft_transfer_prompt(deal_code, deal)
    log_to_channel(
        f"🛠 <b>оплата сделки</b>\n"
        f"Сделка: <code>#{deal_code}</code>\n"
        f"Покупатель: <code>{buyer_id}</code>\n"
        f"Продавец: <code>{seller_id}</code>\n"
        f"Сумма: <code>{format(amount, 'f')} {currency}</code>"
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith('cancel_deal_'))
def cancel_deal(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = GreenButton("✅ Да, отменить", callback_data=f"confirm_cancel_{deal_code}")
    item2 = GreenButton("🔙 Нет", callback_data="cancel_cancel")
    markup.add(item1, item2)

    bot.send_message(chat_id,
                     f"❌ <b>Вы уверены, что хотите отменить сделку #{deal_code}?</b>\n\nЭто действие нельзя будет отменить.",
                     parse_mode='HTML', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_cancel_'))
def confirm_cancel(call):
    chat_id = call.message.chat.id
    deal_code = call.data[len('confirm_cancel_'):]
    deal = orders.get(deal_code)
    if not deal:
        bot.answer_callback_query(call.id, "Сделка не найдена.", show_alert=True)
        return
    if call.from_user.id != int(deal.get('seller_id', 0)):
        bot.answer_callback_query(call.id, "Отменить сделку может только продавец.", show_alert=True)
        return
    if deal.get('status') == 'sent_payment':
        bot.answer_callback_query(call.id, "Товар уже отмечен как отправленный. Для отмены обратитесь в поддержку.", show_alert=True)
        return

    # Если покупатель уже оплатил единицами, возвращаем их ему.
    if deal.get('virtual_escrow'):
        buyer_id = deal.get('buyer_id')
        currency = deal.get('escrow_currency')
        amount = Decimal(str(deal.get('escrow_amount', deal.get('amount', '0'))))
        if buyer_id and currency in ('TON', 'Stars') and amount > 0:
            refunded = get_user_balance(buyer_id, currency) + amount
            set_user_balance(buyer_id, currency, refunded)
            save_data(data, 'data.json')
            try:
                bot.send_message(
                    int(buyer_id),
                    f"↩️ Сделка #{deal_code} отменена. Возвращено {format(amount, 'f')} {currency}. "
                    f"Новый баланс: {format(refunded, 'f')} {currency}."
                )
            except telebot.apihelper.ApiTelegramException:
                pass

    del orders[deal_code]
    save_data(orders, 'orders.json')
    if deal_code in deal_creation_messages:
        try:
            bot.delete_message(chat_id, deal_creation_messages[deal_code])
        except telebot.apihelper.ApiTelegramException:
            pass
        deal_creation_messages.pop(deal_code, None)
    try:
        bot.delete_message(chat_id, call.message.message_id)
    except telebot.apihelper.ApiTelegramException:
        pass
    bot.answer_callback_query(call.id, "Сделка отменена.")

# -------------------- балансы TON / Stars --------------------
def get_user_balance(user_id, currency='TON'):
    user = data.setdefault(str(user_id), {'successful_deals': 0})
    field = 'balance_stars' if currency == 'Stars' else 'balance_ton'
    legacy = user.get('balance', '0') if currency == 'TON' else '0'
    try:
        return Decimal(str(user.get(field, legacy)))
    except (InvalidOperation, ValueError):
        return Decimal('0')


def set_user_balance(user_id, currency, amount):
    user = data.setdefault(str(user_id), {'successful_deals': 0})
    field = 'balance_stars' if currency == 'Stars' else 'balance_ton'
    normalized = format(Decimal(str(amount)), 'f')
    user[field] = normalized
    # Сохраняем совместимость со старым TON-полем balance.
    if currency == 'TON':
        user['balance'] = normalized


def _admin_change_virtual_balance(message, currency, operation):
    """Начисление или списание внутренних TON / Stars."""
    parts = (message.text or "").split()
    if len(parts) != 3:
        command = "/addton" if currency == "TON" and operation == "add" else \
                  "/taketon" if currency == "TON" else \
                  "/addstars" if operation == "add" else "/takestars"
        bot.send_message(
            message.chat.id,
            f"Формат: <code>{command} ID СУММА</code>\n"
            "Пример: <code>{command} 123456789 10</code>",
            parse_mode="HTML"
        )
        return

    try:
        target_id = int(parts[1])
        amount = Decimal(parts[2].replace(",", "."))
        if target_id <= 0 or not amount.is_finite() or amount <= 0:
            raise ValueError
        if currency == "Stars" and amount != amount.to_integral_value():
            bot.send_message(message.chat.id, "Количество Stars должно быть целым числом.")
            return
        if currency == "TON" and max(0, -amount.as_tuple().exponent) > 9:
            bot.send_message(message.chat.id, "Для TON допускается не более 9 знаков после запятой.")
            return
    except (ValueError, InvalidOperation):
        bot.send_message(message.chat.id, "Неверный ID или сумма. Укажи положительный ID и сумму больше нуля.")
        return

    current = get_user_balance(target_id, currency)
    if operation == "remove" and current < amount:
        bot.send_message(
            message.chat.id,
            f"Недостаточно средств для списания. Баланс пользователя: "
            f"{format(current, 'f')} {currency}."
        )
        return

    updated = current + amount if operation == "add" else current - amount
    set_user_balance(target_id, currency, updated)
    save_data(data, "data.json")

    action = "начислено" if operation == "add" else "списано"
    bot.send_message(
        message.chat.id,
        f"✅ Пользователю <code>{target_id}</code> {action} "
        f"<b>{format(amount, 'f')} {currency}</b>.\n"
        f"Новый баланс: <b>{format(updated, 'f')} {currency}</b>.",
        parse_mode="HTML"
    )
    try:
        bot.send_message(
            target_id,
            f"💰 Администратор {action} вам "
            f"<b>{format(amount, 'f')} {currency}</b>.\n"
            f"Текущий баланс: <b>{format(updated, 'f')} {currency}</b>.",
            parse_mode="HTML"
        )
    except telebot.apihelper.ApiTelegramException:
        pass

    log_to_channel(
        f"🛠 <b>Изменение баланса</b>\n"
        f"Админ ID: <code>{message.from_user.id}</code>\n"
        f"Пользователь ID: <code>{target_id}</code>\n"
        f"Действие: <b>{action}</b>\n"
        f"Сумма: <code>{format(amount, 'f')} {currency}</code>\n"
        f"Новый баланс: <code>{format(updated, 'f')} {currency}</code>"
    )


@bot.message_handler(commands=["addton"])
@admin_only
def admin_add_ton(message):
    _admin_change_virtual_balance(message, "TON", "add")


@bot.message_handler(commands=["taketon"])
@admin_only
def admin_take_ton(message):
    _admin_change_virtual_balance(message, "TON", "remove")


@bot.message_handler(commands=["addstars"])
@admin_only
def admin_add_stars(message):
    _admin_change_virtual_balance(message, "Stars", "add")


@bot.message_handler(commands=["takestars"])
@admin_only
def admin_take_stars(message):
    _admin_change_virtual_balance(message, "Stars", "remove")


@bot.callback_query_handler(func=lambda call: call.data == 'show_balance')
def show_balance(call):
    user_states.pop(call.message.chat.id, None)
    user_data.get(call.message.chat.id, {}).pop('virtual_topup_currency', None)
    ton_balance = get_user_balance(call.from_user.id, 'TON')
    stars_balance = get_user_balance(call.from_user.id, 'Stars')
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("➕ Пополнить баланс", callback_data='topup_balance'))
    markup.add(GreenButton("🔙 Вернуться в меню", callback_data='back_to_menu'))
    edit_screen_text(
        f"💰 <b>Ваш баланс</b>\n\n"
        f"💎 TON: <code>{format(ton_balance, 'f')}</code>\n"
        f"⭐ Stars: <code>{format(stars_balance, 'f')}</code>\n\n"
        "<i>Это внутренние записи бота, не кошелёк TON/Stars. Депозит, вывод и реальные переводы не поддерживаются.</i>",
        chat_id=call.message.chat.id, message_id=call.message.message_id,
        parse_mode='HTML', reply_markup=markup
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == 'topup_balance')
def topup_balance_start(call):
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        GreenButton("💎 Запросить TON", callback_data='virtual_topup_TON'),
        GreenButton("⭐ Запросить Stars", callback_data='virtual_topup_Stars'),
        GreenButton("🔙 Назад", callback_data='show_balance')
    )
    edit_screen_text(
        "➕ <b>Внутренние единицы учёта</b>\n\n"
        "Выберите валюту. Запрос будет отправлен администраторам на ручное начисление.\n"
        "Администратор может вручную изменить только внутреннюю запись. Это не подтверждает реальный депозит.",
        chat_id=call.message.chat.id, message_id=call.message.message_id,
        parse_mode='HTML', reply_markup=markup
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data in ('virtual_topup_TON', 'virtual_topup_Stars'))
def choose_virtual_topup_currency(call):
    currency = call.data.replace('virtual_topup_', '')
    chat_id = call.message.chat.id
    user_states[chat_id] = 'waiting_for_virtual_topup_amount'
    user_data.setdefault(chat_id, {})['virtual_topup_currency'] = currency
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(GreenButton("🔙 Вернуться к балансу", callback_data='show_balance'))
    example = '2.5' if currency == 'TON' else '100'
    edit_screen_text(
        f"Введите количество {currency}, например <code>{example}</code>.\n\n"
        "<i>Это только внутренние единицы учёта бота, не депозит TON/Stars и не реальные средства.</i>",
        chat_id=chat_id, message_id=call.message.message_id,
        parse_mode='HTML', reply_markup=markup
    )
    bot.answer_callback_query(call.id)


@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_virtual_topup_amount')
def process_virtual_topup_amount(message):
    chat_id = message.chat.id
    currency = user_data.get(chat_id, {}).get('virtual_topup_currency', 'TON')
    raw = (message.text or '').strip().replace(',', '.')
    try:
        amount = Decimal(raw)
        if not amount.is_finite() or amount <= 0 or amount > Decimal('1000000000'):
            raise InvalidOperation
        if currency == 'Stars':
            if amount != amount.to_integral_value():
                raise InvalidOperation
        else:
            amount = amount.quantize(Decimal('0.000000001'))
    except (InvalidOperation, ValueError):
        example = '2.5' if currency == 'TON' else '100'
        bot.send_message(message.chat.id, f"❌ Введите корректное количество {currency}, например {example}.")
        return

    topup_id = ''.join(random.choices(string.ascii_lowercase + string.digits, k=8))
    topups[topup_id] = {
        'user_id': message.from_user.id,
        'amount': format(amount, 'f'),
        'currency': currency,
        'status': 'pending',
        'created_at': datetime.utcnow().isoformat()
    }
    save_data(topups, 'topups.json')
    user_states.pop(chat_id, None)
    user_data.get(chat_id, {}).pop('virtual_topup_currency', None)

    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        GreenButton("✅ Начислить", callback_data=f'topup_approve_{topup_id}'),
        GreenButton("❌ Отклонить", callback_data=f'topup_reject_{topup_id}')
    )
    admin_text = (
        f"➕ <b>Запрос баланса #{topup_id}</b>\n"
        f"Пользователь: <code>{message.from_user.id}</code>\n"
        f"Количество: <code>{format(amount, 'f')} {currency}</code>"
    )
    for admin_id in ADMINS:
        try:
            bot.send_message(admin_id, admin_text, parse_mode='HTML', reply_markup=markup)
        except telebot.apihelper.ApiTelegramException as exc:
            print(f"Не удалось отправить запрос админу {admin_id}: {exc}")
    bot.send_message(chat_id, "✅ Запрос на начисление отправлен администраторам.")


@bot.callback_query_handler(func=lambda call: call.data.startswith('topup_approve_'))
def approve_topup(call):
    if call.from_user.id not in ADMINS:
        bot.answer_callback_query(call.id, "Только для администраторов.", show_alert=True)
        return
    topup_id = call.data[len('topup_approve_'):]
    record = topups.get(topup_id)
    if not record or record.get('status') != 'pending':
        bot.answer_callback_query(call.id, "Заявка уже обработана или не найдена.", show_alert=True)
        return

    user_id = str(record['user_id'])
    currency = record.get('currency', 'TON')
    if currency not in ('TON', 'Stars'):
        bot.answer_callback_query(call.id, "Неизвестная валюта заявки.", show_alert=True)
        return
    amount = Decimal(str(record['amount']))
    balance = get_user_balance(user_id, currency) + amount
    set_user_balance(user_id, currency, balance)
    save_data(data, 'data.json')

    record['status'] = 'approved'
    record['approved_by'] = call.from_user.id
    record['approved_at'] = datetime.utcnow().isoformat()
    save_data(topups, 'topups.json')

    edit_screen_text(
        f"✅ Запрос #{topup_id} подтверждён. Начислено {format(amount, 'f')} {currency} пользователю {user_id}.",
        chat_id=call.message.chat.id, message_id=call.message.message_id
    )
    bot.send_message(
        int(user_id),
        f"✅ Начислено {format(amount, 'f')} {currency}. "
        f"Новый баланс: {format(balance, 'f')} {currency}."
    )
    bot.answer_callback_query(call.id, "Баланс начислен.")


@bot.callback_query_handler(func=lambda call: call.data.startswith('topup_reject_'))
def reject_topup(call):
    if call.from_user.id not in ADMINS:
        bot.answer_callback_query(call.id, "Только для администраторов.", show_alert=True)
        return
    topup_id = call.data[len('topup_reject_'):]
    record = topups.get(topup_id)
    if not record or record.get('status') != 'pending':
        bot.answer_callback_query(call.id, "Заявка уже обработана или не найдена.", show_alert=True)
        return
    record['status'] = 'rejected'
    record['rejected_by'] = call.from_user.id
    record['rejected_at'] = datetime.utcnow().isoformat()
    save_data(topups, 'topups.json')
    edit_screen_text(
        f"❌ Запрос #{topup_id} отклонён.",
        chat_id=call.message.chat.id, message_id=call.message.message_id
    )
    bot.send_message(int(record['user_id']), "❌ Запрос на начисление отклонён.")
    bot.answer_callback_query(call.id, "Запрос отклонён.")

# -------------------- end TON balance top-ups --------------------

@bot.callback_query_handler(func=lambda call: call.data == 'back_to_menu')
def back_to_menu(call):
    chat_id = call.message.chat.id
    user_states.pop(chat_id, None)
    menu_text = main_menu_text()
    markup = build_main_menu_markup()
    menu_message_id = photo_message_ids.get(chat_id, call.message.message_id)
    try:
        edit_screen_text(
            menu_text,
            chat_id=chat_id,
            message_id=menu_message_id,
            reply_markup=markup,
            parse_mode='HTML'
        )
        photo_message_ids[chat_id] = menu_message_id
    except telebot.apihelper.ApiTelegramException:
        send_main_menu(chat_id)
    bot.answer_callback_query(call.id)


def set_bot_commands():
    default_commands = [
        BotCommand("start", "Запустить бота")
    ]

    admin_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("buy", "Инициировать оплату сделки (для админов)"),
        BotCommand("info_deal", "Получить информацию о сделке (для админов)"),
        BotCommand("set_my_deals", "Установить количество успешных сделок (для админов)"),
        BotCommand("addton", "Начислить TON"),
        BotCommand("taketon", "Списать TON"),
        BotCommand("addstars", "Начислить Stars"),
        BotCommand("takestars", "Списать Stars")
    ]

    owner_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("buy", "Инициировать оплату сделки (для админов)"),
        BotCommand("info_deal", "Получить информацию о сделке (для админов)"),
        BotCommand("set_my_deals", "Установить количество успешных сделок (для админов)"),
        BotCommand("addton", "Начислить TON"),
        BotCommand("taketon", "Списать TON"),
        BotCommand("addstars", "Начислить Stars"),
        BotCommand("takestars", "Списать Stars"),
        BotCommand("add_admin", "Добавить нового админа (для владельцев)"),
        BotCommand("del_admin", "Удалить админа (для владельцев)")
    ]

    # Устанавливаем команды по умолчанию для всех пользователей
    bot.set_my_commands(commands=default_commands, scope=BotCommandScopeDefault())

    # Устанавливаем команды для админов и владельцев только если чат существует
    for admin_id in ADMINS:
        try:
            # Проверяем, существует ли чат с этим admin_id
            bot.get_chat(admin_id)  # Если чат не найден, будет исключение
            if admin_id in OWNERS:
                bot.set_my_commands(commands=owner_commands, scope=BotCommandScopeChat(chat_id=admin_id))
            else:
                bot.set_my_commands(commands=admin_commands, scope=BotCommandScopeChat(chat_id=admin_id))
            print(f"Команды успешно установлены для admin_id {admin_id}")
        except telebot.apihelper.ApiTelegramException as e:
            print(f"Не удалось установить команды для admin_id {admin_id}: {str(e)}")


if __name__ == '__main__':
    me = bot.get_me()
    actual_username = (me.username or "").lower()
    if EXPECTED_BOT_USERNAME and actual_username != EXPECTED_BOT_USERNAME:
        raise RuntimeError(
            f"Неверный BOT_TOKEN: подключён @{me.username or 'без username'}, "
            f"ожидался @{EXPECTED_BOT_USERNAME}. Проверь токен в настройках хостинга."
        )
    orders = load_data('orders.json')
    set_bot_commands()
    print(
        f"Старый бот @{me.username} запущен. Файлы данных: {DATA_DIR}. "
        f"Логи: {LOG_CHANNEL_ID}, тема: {LOG_THREAD_ID}.",
        flush=True
    )
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)