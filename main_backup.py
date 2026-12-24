import telebot
from telebot import types
import json
import os
import random
import string
from telebot.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault
from functools import wraps
from datetime import datetime
import re
import html
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
from decimal import Decimal, InvalidOperation


class BlueButton(types.InlineKeyboardButton):
    """Inline-кнопка с синим фоном (style='primary', Telegram Bot API 9.4+)."""
    def to_dict(self):
        data = super().to_dict()
        data['style'] = 'primary'
        return data

    def to_json(self):
        import json as _json
        return _json.dumps(self.to_dict())

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("Не задан BOT_TOKEN. В PowerShell выполните: $env:BOT_TOKEN=\"НОВЫЙ_ТОКЕН_ОТ_BOTFATHER\"")
bot = telebot.TeleBot(BOT_TOKEN)

# Ранняя диагностическая команда: доступна участникам группы, чтобы проверить
# получение команд ботом независимо от списка OWNERS.
@bot.message_handler(commands=['testwelcome'])
def test_welcome_command(message):
    print(f"[WELCOME TEST] Команда получена: chat_id={message.chat.id}, user_id={getattr(message.from_user, 'id', None)}, text={message.text!r}")
    if message.chat.type not in ('group', 'supergroup'):
        bot.reply_to(message, "Команда работает только в группе Rapter team.")
        return
    try:
        sent = bot.send_message(
            chat_id=-1005800230332,
            text='👋 Тест приветствия RAPTER TEAM 💙\n\nСообщения в теме «Чат» отправляются.',
            message_thread_id=7
        )
        bot.reply_to(message, "Тестовое сообщение отправлено в тему «Чат» (ID 7).")
        print(f"[WELCOME TEST] Успех: message_id={sent.message_id}, topic_id=7")
    except Exception as exc:
        bot.reply_to(message, f"Не удалось отправить тест в тему «Чат»: {exc}")
        print(f"[WELCOME TEST] Ошибка отправки: {exc}")
OWNERS = [8754670802]
FORMER_OWNER_IDS = {6129751292, 8620998059}
ADMINS = OWNERS.copy()


def _get_actor_id(update):
    """Получает Telegram user ID из Message или CallbackQuery."""
    actor = getattr(update, 'from_user', None)
    return getattr(actor, 'id', None)


def admin_only(func):
    """Доступ владельцам и администраторам из списка ADMINS."""
    @wraps(func)
    def wrapper(update, *args, **kwargs):
        user_id = _get_actor_id(update)
        if user_id not in ADMINS:
            if hasattr(update, 'id') and hasattr(update, 'data'):
                try:
                    bot.answer_callback_query(update.id, "Недостаточно прав.", show_alert=True)
                except Exception:
                    pass
            elif hasattr(update, 'chat'):
                bot.send_message(update.chat.id, "⛔ Эта команда доступна только администраторам.")
            return
        return func(update, *args, **kwargs)
    return wrapper


def main_admin_only(func):
    """Доступ только владельцам бота из списка OWNERS."""
    @wraps(func)
    def wrapper(update, *args, **kwargs):
        user_id = _get_actor_id(update)
        if user_id not in OWNERS:
            if hasattr(update, 'id') and hasattr(update, 'data'):
                try:
                    bot.answer_callback_query(update.id, "Только владелец может выполнить это действие.", show_alert=True)
                except Exception:
                    pass
            elif hasattr(update, 'chat'):
                bot.send_message(update.chat.id, "⛔ Это действие доступно только владельцу бота.")
            return
        return func(update, *args, **kwargs)
    return wrapper

# Жёстко закреплённая группа и форумная тема: не читаем их из .env,
# чтобы случайная настройка не отправила логи в General или другой чат.
LOG_CHANNEL_ID = -1005800230332
LOG_BOT_TOKEN = os.getenv('LOG_BOT_TOKEN')
LOG_BOT_CHAT_ID = -1005800230332
LOG_BOT_THREAD_ID = 2
log_bot = telebot.TeleBot(LOG_BOT_TOKEN) if LOG_BOT_TOKEN else None

# Платежи по сделкам, созданным продавцом, поступают напрямую на кошелёк поддержки.
TON_PAYMENT_WALLET = "UQAusSYJXtA4DHRVTnG2-YgSw3ti8DQ8-R90Jd9Z1zRz2L7a"
TONAPI_KEY = os.getenv("TONAPI_KEY")
TONAPI_BASE_URL = "https://tonapi.io/v2"
TON_MONITOR_INTERVAL = 15
TON_MONITOR_LIMIT = 100


def send_log_message(message, parse_mode='HTML'):
    """Единственная точка отправки: Rapter team -> тема Logs (thread_id=2)."""
    if log_bot is None:
        raise RuntimeError("Не задан LOG_BOT_TOKEN")
    # Превращаем один или несколько буквальных \n в настоящие переносы строк.
    message = re.sub(r'\\+n', '\n', str(message))
    return log_bot.send_message(
        chat_id=-1005800230332,
        text=message,
        parse_mode=parse_mode,
        message_thread_id=2
    )


log_message_ids = {}
user_states = {}
photo_message_ids = {}
user_data = {}
referral_data = {}
deal_creation_messages = {}
deal_message_id = {}

def load_data(filename):
    try:
        with open(filename, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

def save_data(data, filename):
    with open(filename, 'w') as f:
        json.dump(data, f, indent=4)
        print(f"Сохранено в {filename}: {data}")

ORDERS_FILE = 'orders.json'
data = load_data('data.json')
orders = load_data('orders.json')
referral_data = load_data('referrals.json')
try:
    with open('admins.json', 'r') as f:
        loaded_admins = json.load(f)
        ADMINS.extend([admin for admin in loaded_admins if admin not in OWNERS and admin not in FORMER_OWNER_IDS])
except FileNotFoundError:
    pass

def generate_deal_code():
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=10))


def amount_currency_label(currency):
    """Human-readable label only; does not change payment processing."""
    return {'TON': 'TON', 'Stars': 'Stars', 'RUB': 'рублей (RUB)'}.get(currency, currency or '')

def blue_caption(content):
    """Единое оформление экранов обычными Unicode-эмодзи, доступными всем."""
    content = (content or "").strip()
    header = "🔷 <b>GIFT GARANT</b>  💠\n<i>Надёжное сопровождение P2P-сделок</i>\n\n"
    footer = ("\n\n💙 <i>Безопасность • Прозрачные условия • Контроль сделки</i>")
    if content.startswith("🔷 <b>GIFT GARANT</b>"):
        return content
    # Telegram photo captions are limited to 1024 characters.
    if len(header) + len(content) + len(footer) > 1024:
        return content
    return header + content + footer


# Централизованно оформляем все последующие изменения подписи к ava.jpg.
_original_edit_message_caption = bot.edit_message_caption

def _edit_message_caption_blue(*args, **kwargs):
    if kwargs.get('caption') is not None:
        kwargs['caption'] = blue_caption(kwargs['caption'])
    elif len(args) >= 3 and args[2] is not None:
        args = list(args)
        args[2] = blue_caption(args[2])
        args = tuple(args)
    return _original_edit_message_caption(*args, **kwargs)

bot.edit_message_caption = _edit_message_caption_blue


def render_photo_menu(chat_id, caption, markup):
    """Показывает меню на существующей фотографии или отправляет новую."""
    message_id = photo_message_ids.get(chat_id)
    if message_id:
        try:
            bot.edit_message_caption(
                chat_id=chat_id,
                message_id=message_id,
                caption=caption,
                reply_markup=markup,
                parse_mode='HTML'
            )
            return
        except telebot.apihelper.ApiTelegramException:
            pass

    # ava.jpg необязателен: если файла нет на хостинге, меню отправляется обычным сообщением.
    if os.path.isfile('ava.jpg'):
        with open('ava.jpg', 'rb') as photo:
            sent_message = bot.send_photo(
                chat_id,
                photo,
                caption=blue_caption(caption),
                reply_markup=markup,
                parse_mode='HTML'
            )
    else:
        sent_message = bot.send_message(
            chat_id,
            blue_caption(caption),
            reply_markup=markup,
            parse_mode='HTML'
        )
    photo_message_ids[chat_id] = sent_message.message_id


def send_main_menu(chat_id):
    """Главное меню со всеми прежними действиями; выбор роли — внутри создания сделки."""
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        BlueButton("🔹 Войти по коду", callback_data='join_deal_by_code'),
        BlueButton("🔷 Создать сделку", callback_data='create_deal'),
        BlueButton("💳 Реквизиты", callback_data='manage_details'),
        BlueButton("📘 Мои сделки", callback_data='my_deals'),
        BlueButton("💱 Обменник", callback_data='exchange'),
        BlueButton("🔗 Рефералы", callback_data='referral_link'),
        BlueButton("🛟 Поддержка", url="tg://user?id=8754670802")
    )
    render_photo_menu(
        chat_id,
        "<b>✨ Добро пожаловать!</b>\n\n"
        "🤝 <b>Gift Garant</b> помогает организовать P2P-сделку: "
        "согласовать условия, выбрать способ оплаты и отслеживать каждый этап.\n\n"
        "🛡️ <b>Всё важное — в одном чате.</b>\n\n"
        "<b>👇 Выберите действие:</b>",
        markup
    )


def show_buyer_menu(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        BlueButton("🔹 Войти по коду", callback_data='join_deal_by_code'),
        BlueButton("💱 Обменник", callback_data='exchange'),
        BlueButton("🔗 Рефералы", callback_data='referral_link'),
        BlueButton("🛟 Поддержка", url="tg://user?id=8754670802")
    )
    markup.add(BlueButton("🔹 В главное меню", callback_data='back_to_menu'))
    render_photo_menu(chat_id, "<b>🔷 Меню покупателя</b>\n\nВыберите нужное действие:", markup)


def show_seller_menu(chat_id):
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        BlueButton("💳 Реквизиты", callback_data='manage_details'),
        BlueButton("🔷 Создать сделку", callback_data='create_deal'),
        BlueButton("📘 Мои сделки", callback_data='my_deals'),
        BlueButton("💱 Обменник", callback_data='exchange'),
        BlueButton("🔗 Рефералы", callback_data='referral_link'),
        BlueButton("🛟 Поддержка", url="tg://user?id=8754670802")
    )
    markup.add(BlueButton("🔹 В главное меню", callback_data='back_to_menu'))
    render_photo_menu(chat_id, "<b>🔷 Меню продавца</b>\n\nВыберите нужное действие:", markup)


@bot.callback_query_handler(func=lambda call: call.data == 'role_buyer')
def role_buyer(call):
    bot.answer_callback_query(call.id)
    show_buyer_menu(call.message.chat.id)


@bot.callback_query_handler(func=lambda call: call.data == 'role_seller')
def role_seller(call):
    bot.answer_callback_query(call.id)
    show_seller_menu(call.message.chat.id)


@bot.callback_query_handler(func=lambda call: call.data == 'join_deal_by_code')
def join_deal_by_code(call):
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    user_states[chat_id] = 'waiting_for_buyer_deal_code'
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(BlueButton("🔹 Отмена", callback_data='back_to_menu'))
    render_photo_menu(
        chat_id,
        "<b>🔑 Введите код сделки</b>\n\n"
        "Отправьте код, который вам дал продавец. Также можно открыть персональную ссылку сделки.",
        markup
    )


@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_buyer_deal_code')
def process_buyer_deal_code(message):
    chat_id = message.chat.id
    deal_code = (message.text or '').strip()
    if not deal_code:
        bot.send_message(chat_id, "Отправьте код сделки текстом.")
        return
    user_states.pop(chat_id, None)
    if deal_code not in orders:
        bot.send_message(chat_id, "❌ Сделка с таким кодом не найдена. Проверьте код и попробуйте снова.")
        return
    handle_deal_start(message, deal_code, message.from_user.id)


@bot.callback_query_handler(func=lambda call: call.data == 'my_deals')
def my_deals(call):
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    seller_id = call.from_user.id
    seller_deals = [
        (code, deal) for code, deal in orders.items()
        if str(deal.get('seller_id')) == str(seller_id)
    ]
    if not seller_deals:
        text = "📋 <b>У вас пока нет созданных сделок.</b>"
    else:
        status_names = {
            'open': 'Открыта',
            'paid': 'Ожидает подтверждения оплаты',
            'payment_check_requested': 'Ожидает проверки оплаты администратором',
            'confirmed_payment': 'Оплата подтверждена',
            'sent_payment': 'Товар отправлен'
        }
        lines = ["📋 <b>Ваши сделки:</b>"]
        for code, deal in seller_deals[-20:]:
            status = status_names.get(deal.get('status'), deal.get('status', 'Неизвестно'))
            lines.append(
                f"\n• <code>#{code}</code> — {deal.get('amount', '?')} "
                f"{amount_currency_label(deal.get('currency', ''))} — {status}"
            )
        text = "\n".join(lines)
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(BlueButton("🔹 В меню продавца", callback_data='role_seller'))
    render_photo_menu(chat_id, text, markup)


def log_to_channel(message):
    """Отправляет логи только в тему Logs группы Rapter team."""
    if log_bot is None:
        print("Предупреждение: LOG_BOT_TOKEN не задан — RAPTER TEAM LOGS не подключён.")
        return
    safe_lines = [
        line for line in str(message).splitlines()
        if 'реквизит' not in line.lower()
    ]
    community_message = "\n".join(safe_lines).strip()
    if community_message:
        try:
            send_log_message(community_message, parse_mode='HTML')
        except Exception as e:
            print(f"Ошибка отправки в RAPTER TEAM LOGS: {e}")
            with open('error_log.txt', 'a', encoding='utf-8') as f:
                f.write(f"{datetime.now()}: RAPTER TEAM LOGS: {e}\n")


@bot.message_handler(commands=['start'])
def start(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    start_parameter = message.text.split(' ', 1)[1].strip() if len(message.text.split(' ', 1)) > 1 else None
    ref_code = start_parameter if start_parameter and start_parameter.startswith('ref_') else None
    deal_code = start_parameter if start_parameter and not ref_code else None

    if ref_code:
        handle_referral(message, ref_code, user_id)
        send_main_menu(chat_id)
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
    item_back_to_menu = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item_back_to_menu)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption=f"🔗 Ваша реферальная ссылка:\n\n"
                                     f"<code>{ref_link}</code>\n\n"
                                     f"👥 <b>Количество рефералов:</b> {num_referrals}\n"
                                     f"💰 <b>Заработано с рефералов:</b> {earned_from_referrals:.1f} TON\n"
                                     f"40% от комиссии бота",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'manage_details')
def manage_details(call):
    chat_id = call.message.chat.id

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("💎 TON-кошелёк", callback_data='add_ton_wallet')
    item2 = BlueButton("💳 Банковская карта", callback_data='add_card')
    item3 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1, item2, item3)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption="<b>📥 Управление реквизитами</b>\n\n"
                                     "<i>Используйте кнопки ниже чтобы добавить/изменить реквизиты</i>👇",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'add_ton_wallet')
def add_ton_wallet(call):
    chat_id = call.message.chat.id

    user_states[chat_id] = 'waiting_for_ton_wallet'

    markup = types.InlineKeyboardMarkup(row_width=1)
    item_back_to_menu = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item_back_to_menu)

    if str(call.from_user.id) in data and 'ton' in data[str(call.from_user.id)]:
        bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 caption=f"<b>🔑 Ваш текущий TON-кошелек:</b> <code>{data[str(call.from_user.id)]['ton']}</code>\n\n"
                                         "Отправьте новый адрес кошелька для изменения или нажмите кнопку ниже для возврата в меню.",
                                 parse_mode='HTML', reply_markup=markup)
    else:
        bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 caption="<b>🔑 Добавьте ваш TON-кошелек:</b>\n\nПожалуйста, отправьте адрес вашего кошелька",
                                 parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'add_card')
def add_card(call):
    chat_id = call.message.chat.id

    user_states[chat_id] = 'waiting_for_card'

    markup = types.InlineKeyboardMarkup(row_width=1)
    item_back_to_menu = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item_back_to_menu)

    if str(call.from_user.id) in data and 'card' in data[str(call.from_user.id)]:
        bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 caption=f"<b>💳 Ваши текущие реквизиты карты:</b> <code>{data[str(call.from_user.id)]['card']}</code>\n\n"
                                         "Отправьте новые реквизиты для изменения или нажмите кнопку ниже для возврата в меню.",
                                 parse_mode='HTML', reply_markup=markup)
    else:
        bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 caption="<b>💳 Добавьте ваши реквизиты:</b>\n\n"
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
    item1 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption=f"<b>🔑 Ваш текущий TON-кошелек:</b> <code>{ton_wallet}</code>\n\n"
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
    item1 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption=f"<b>💳 Ваши текущие реквизиты карты:</b> <code>{card_details}</code>\n\n"
                                     "Отправьте новые реквизиты для изменения или нажмите кнопку ниже для возврата в меню.",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'create_deal')
def create_deal(call):
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id

    # Красивый выбор роли в две колонки; остальные кнопки главного меню сохранены.
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        BlueButton("🔹 Покупатель", callback_data='create_role_buyer'),
        BlueButton("🔷 Продавец", callback_data='create_role_seller')
    )
    markup.add(BlueButton("🔹 В главное меню", callback_data='back_to_menu'))

    bot.edit_message_caption(
        chat_id=chat_id,
        message_id=photo_message_ids[chat_id],
        caption="<b>🔹 СОЗДАНИЕ СДЕЛКИ</b>\n\n"
                "Кем вы будете в этой сделке?\n"
                "Выберите свою роль:",
        parse_mode='HTML',
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'create_role_buyer')
def create_role_buyer(call):
    """Покупатель начинает создание новой сделки и затем приглашает продавца."""
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    user_states[chat_id] = 'waiting_for_deal_amount'
    user_data[chat_id] = {
        'currency': 'TON',
        'payment_method': None,
        'creator_role': 'buyer'
    }

    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        BlueButton("💱 Изменить валюту", callback_data='change_currency'),
        BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    )
    bot.edit_message_caption(
        chat_id=chat_id,
        message_id=photo_message_ids[chat_id],
        caption=("<b>🔷 СОЗДАНИЕ СДЕЛКИ КАК ПОКУПАТЕЛЬ</b>\n\n"
                 "Укажите сумму покупки. После создания вы получите персональную ссылку "
                 "и сможете отправить её продавцу для подключения к сделке.\n\n"
                 "Выберите подпись суммы кнопкой «Изменить валюту» и введите число, например: <code>100.5</code>"),
        parse_mode='HTML',
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'create_role_seller')
def create_role_seller(call):
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        BlueButton("💎 Оплата настоящими TON", callback_data='deal_ton'),
        BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    )
    bot.edit_message_caption(
        chat_id=chat_id,
        message_id=photo_message_ids[chat_id],
        caption="<b>💠 РОЛЬ: ПРОДАВЕЦ</b>\n\n"
                "Выберите удобный способ получения оплаты:",
        parse_mode='HTML',
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data == 'deal_ton')
def deal_ton(call):
    chat_id = call.message.chat.id
    user_states[chat_id] = 'waiting_for_deal_amount'
    user_data[chat_id] = {
        'currency': 'TON',
        'payment_method': 'ton',
        'creator_role': 'seller'
    }
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(BlueButton("🔹 В главное меню", callback_data='back_to_menu'))

    bot.edit_message_caption(
        chat_id=chat_id,
        message_id=photo_message_ids[chat_id],
        caption=(
            "💼 <b>Создание сделки</b>\n\n"
            "Покупатель оплатит настоящими TON напрямую на кошелёк поддержки.\n"
            "Введите сумму TON в формате: <code>1.5</code>"
        ),
        parse_mode='HTML',
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data == 'deal_card')
def deal_card(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id

    if str(user_id) not in data or 'card' not in data[str(user_id)]:
        markup = types.InlineKeyboardMarkup(row_width=1)
        item1 = BlueButton("📩 Управление реквизитами", callback_data='manage_details')
        markup.add(item1)
        bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 caption="❌ <b>Сначала добавьте ваш номер карты перед созданием сделки.</b>",
                                 parse_mode='HTML', reply_markup=markup)
    else:
        user_states[chat_id] = 'waiting_for_deal_amount'
        user_data[chat_id] = {'currency': 'TON', 'payment_method': 'card'}
        markup = types.InlineKeyboardMarkup(row_width=1)
        item1 = BlueButton("💱 Изменить валюту", callback_data='change_currency')
        item2 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
        markup.add(item1, item2)

        bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                                 caption="💼 <b>Создание сделки</b>\n\n"
                                         "Введите сумму TON сделки в формате: <code>100.5</code>",
                                 parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'deal_stars')
def deal_stars(call):
    chat_id = call.message.chat.id
    user_id = call.from_user.id

    user_states[chat_id] = 'waiting_for_deal_amount'
    user_data[chat_id] = {'currency': 'Stars', 'payment_method': 'stars'}
    markup = types.InlineKeyboardMarkup(row_width=1)
    item2 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item2)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption="💼 <b>Создание сделки</b>\n\nВведите сумму Stars сделки в формате: <code>100.5</code>",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'change_currency')
def change_currency(call):
    chat_id = call.message.chat.id
    markup = types.InlineKeyboardMarkup(row_width=2)

    # Для сделки, создаваемой покупателем, выбирается только подпись единицы суммы.
    # Это не подключает новый способ оплаты и не выполняет конвертацию валют.
    if user_data.get(chat_id, {}).get('creator_role') == 'buyer':
        markup.add(
            BlueButton("TON 💎", callback_data='select_currency_TON'),
            BlueButton("Stars ⭐", callback_data='select_currency_Stars'),
            BlueButton("Рубли (RUB) 🇷🇺", callback_data='select_currency_RUB')
        )
    else:
        item1 = BlueButton("RUB 🇷🇺", callback_data='select_currency_RUB')
        item2 = BlueButton("UAH 🇺🇦", callback_data='select_currency_UAH')
        item3 = BlueButton("KZT 🇰🇿", callback_data='select_currency_KZT')
        item4 = BlueButton("BYN 🇧🇾", callback_data='select_currency_BYN')
        item5 = BlueButton("UZS 🇺🇿", callback_data='select_currency_UZS')
        item6 = BlueButton("KGS 🇰🇬", callback_data='select_currency_KGS')
        item7 = BlueButton("AZN 🇦🇿", callback_data='select_currency_AZN')
        item8 = BlueButton("TON 💎", callback_data='select_currency_TON')
        markup.add(item1, item2, item3, item4)
        markup.add(item5, item6, item7, item8)

    markup.add(BlueButton("🔹 Назад", callback_data='back_to_deal_amount'))
    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption="💱 <b>Выберите подпись валюты для суммы:</b>",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('select_currency_'))
def select_currency(call):
    chat_id = call.message.chat.id
    currency = call.data.split('_', 2)[2]

    user_data[chat_id]['currency'] = currency

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("💱 Изменить валюту", callback_data='change_currency')
    item2 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1, item2)

    currency_label = {'TON': 'TON', 'Stars': 'Stars', 'RUB': 'рублей (RUB)'}.get(currency, currency)
    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption=f"💼 <b>Создание сделки</b>\n\n"
                                     f"Введите сумму {currency_label} в формате: <code>100.5</code>\n\n"
                                     "<i>Выбор меняет только обозначение суммы, а не способ оплаты.</i>",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == 'back_to_deal_amount')
def back_to_deal_amount(call):
    chat_id = call.message.chat.id
    currency = user_data[chat_id]['currency']

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("💱 Изменить валюту", callback_data='change_currency')
    item2 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1, item2)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption=f"💼 <b>Создание сделки</b>\n\n"
                                     f"Введите сумму {currency} сделки в формате: <code>100.5</code>",
                             parse_mode='HTML', reply_markup=markup)

@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_deal_amount')
def process_deal_amount(message):
    chat_id = message.chat.id
    amount = message.text

    try:
        amount = float(amount)
    except ValueError:
        bot.send_message(chat_id, "❌ Некорректный формат суммы. Используйте формат 100.5")
        return

    user_data[chat_id]['deal_amount'] = amount
    user_states[chat_id] = 'waiting_for_deal_description'
    currency = user_data[chat_id]['currency']
    bot.send_message(chat_id, "<b>Опишите предмет сделки:</b>\n\n"
                             "<blockquote><i>Например: <a href=\"https://t.me/nft/PlushPepe-111\">https://t.me/nft/PlushPepe-111</a>\n"
                             "или просто текстовое описание товара</i></blockquote>",
                     parse_mode='HTML')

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
        item_confirm_payment = BlueButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_by_admin_{deal_code}")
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

@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_payment_by_admin_'))
@admin_only
def confirm_payment_by_admin(call):
    chat_id = call.message.chat.id
    try:
        deal_code = call.data.replace('confirm_payment_by_admin_', '')
        print(f"Извлеченный deal_code: {deal_code}")
    except Exception as e:
        print(f"Ошибка при извлечении deal_code: {e}")
        bot.send_message(chat_id, "Произошла ошибка при обработке запроса.")
        return

    print(f"Перед подтверждением оплаты: orders = {orders}")
    print(f"Проверяем deal_code: {deal_code}")

    if deal_code and deal_code in orders:
        deal = orders[deal_code]
        if deal.get('status') not in ('paid', 'payment_check_requested'):
            bot.answer_callback_query(call.id, "Запрос уже обработан или сделка не ожидает проверки.", show_alert=True)
            return

        orders[deal_code]['status'] = 'confirmed_payment'
        orders[deal_code].pop('payment_previous_status', None)
        save_data(orders, 'orders.json')

        seller_id = deal['seller_id']
        buyer_id = deal.get('buyer_id')
        try:
            seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
            admin_username = bot.get_chat(call.from_user.id).username if bot.get_chat(call.from_user.id).username else "Нет username"
            buyer_username = bot.get_chat(buyer_id).username if buyer_id and bot.get_chat(buyer_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"
            admin_username = "Недоступно"
            buyer_username = "Недоступно"

        # Уведомление продавцу
        seller_message = f"✅ Оплата подтверждена для сделки {deal_code}.\n\n" \
                         f"<b>Сумма:</b> <code>{deal['amount']} {amount_currency_label(deal['currency'])}</code>\n" \
                         f"<b>Описание:</b> <code>{deal['description']}</code>\n\n" \
                         f"❗️ <b>Пожалуйста, передайте NFT-подарок:</b>\n" \
                         f"Администратору Gift Garant на аккаунт: <a href=\"tg://user?id=8754670802\">Telegram ID 8754670802</a>.\n\n" \
                         f"⚠️ <b>Обратите внимание:</b>\n" \
                         f"➤ Передайте подарок именно этому аккаунту, а не покупателю напрямую.\n" \
                         f"➤ Это стандартный процесс обработки сделки через администратора Gift Garant.\n\n" \
                         f"<b>После отправки подарка администратору:</b>\n" \
                         f"Подтвердите действие кнопкой ниже:"
        
        markup = types.InlineKeyboardMarkup(row_width=2)
        item_confirm_send = BlueButton("✅ Я отправил подарок", callback_data=f"confirm_send_{deal_code}")
        item_support_pls = BlueButton("🆘 Тех. Поддержка", url="tg://user?id=8754670802")
        markup.add(item_confirm_send)
        markup.add(item_support_pls)
        bot.send_message(seller_id, seller_message, reply_markup=markup, parse_mode='HTML')

        # Уведомление покупателю
        if buyer_id:
            buyer_message = f"💳 <b>Оплата по сделке #{deal_code} подтверждена.</b>\n" \
                            f"<b>Продавец:</b> @{seller_username}\n" \
                            f"<b>Сумма:</b> <code>{deal['amount']} {amount_currency_label(deal['currency'])}</code>\n" \
                            f"<b>Описание:</b> <code>{deal['description']}</code>\n\n" \
                            f"Ожидайте, пока продавец отправит товар/услугу."
            bot.send_message(buyer_id, buyer_message, parse_mode='HTML')

        # Обновление сообщения админу
        bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id,
                              text=f"✅ Оплата подтверждена для сделки #{deal_code}.\nОжидайте подтверждение от покупателя.")

        # Редактируем существующее сообщение в логе
        if deal_code in log_message_ids:
            updated_log_message = f"""
🛠 <b>Пользователь присоединился к сделке</b>

🔷 <b>Покупатель:</b> @{buyer_username} ({buyer_id})
🔷 <b>Сделка:</b> #{deal_code}
🔷 <b>Продавец:</b> @{seller_username} ({seller_id})
🔷 <b>Оплату подтвердил:</b> @{admin_username} ({call.from_user.id})
"""
            try:
                log_bot.edit_message_text(chat_id=LOG_BOT_CHAT_ID, message_id=log_message_ids[deal_code],
                                      text=updated_log_message, parse_mode='HTML')
            except telebot.apihelper.ApiTelegramException as e:
                print(f"Не удалось отредактировать сообщение в логе: {e}")
                # Если не удалось отредактировать, можно отправить новое сообщение
                send_log_message(updated_log_message, parse_mode='HTML')
    else:
        bot.send_message(chat_id, f"Сделка #{deal_code} не найдена. Возможно, она была удалена или не сохранена.")
@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_payment_by_seller_'))
def confirm_payment_by_seller(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[3]

    if deal_code and deal_code in orders:
        deal = orders[deal_code]
        if deal['status'] != 'paid':
            bot.send_message(chat_id, "Оплата уже подтверждена или сделка имеет другой статус.")
            return

        orders[deal_code]['status'] = 'confirmed_payment'

        seller_id = deal['seller_id']
        buyer_id = deal.get('buyer_id')
        try:
            seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"

        bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id,
                              text=f"✅ Оплата по сделке #{deal_code} успешно подтверждена.\n\nТеперь отправьте покупателю товар/услугу.")

        if buyer_id:
            admin_message = f"💳 <b>Оплата по сделке #{deal_code} подтверждена продавцом (@{seller_username}).</b>\n\nПродавец должен отправить товар/услугу."
            markup = types.InlineKeyboardMarkup(row_width=1)
            item_confirm_send = BlueButton("✅ Подтвердить отправку", callback_data=f"confirm_send_{deal_code}")
            markup.add(item_confirm_send)
            bot.send_message(buyer_id, admin_message, reply_markup=markup, parse_mode='HTML')

        save_data(orders, 'orders.json')

        log_message = f"""
🛠 <b>Оплата подтверждена продавцом</b>

🔷 <b>Сделка:</b> <code>#{deal_code}</code>
🔷 <b>Продавец:</b> <code>@{seller_username}</code>
🔷 <b>Статус:</b> <code>confirmed_payment</code>
"""
        log_to_channel(log_message)
    else:
        bot.send_message(chat_id, "Сделка не найдена.")

@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_send_'))
def confirm_send(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]

    if deal_code and deal_code in orders:
        deal = orders[deal_code]
        buyer_id = deal.get('buyer_id')

        if not buyer_id:
            bot.send_message(chat_id, "Ошибка: покупатель не найден.")
            return

        # Уведомление продавцу (текущему пользователю, который нажал "Я отправил подарок") в HTML-формате
        seller_message = f"✅ Вы подтвердили отправку подарка для сделки <b>#{deal_code}</b>.\nОжидайте подтверждение от покупателя."
        markup_seller = types.InlineKeyboardMarkup(row_width=1)
        item_support = BlueButton("🆘 Тех. Поддержка", url="tg://user?id=8754670802")
        markup_seller.add(item_support)
        bot.send_message(chat_id, seller_message, reply_markup=markup_seller, parse_mode='HTML')

        # Уведомление покупателю (админу) в HTML-формате
        admin_message = f"🎁 Продавец подтвердил отправку подарка для сделки <b>#{deal_code}</b>.\nПожалуйста, подтвердите получение."
        markup_buyer = types.InlineKeyboardMarkup(row_width=1)
        item_confirm_receive = BlueButton("✅ Подтвердить получение", callback_data=f"confirm_receive_{deal_code}")
        markup_buyer.add(item_confirm_receive)
        bot.send_message(buyer_id, admin_message, reply_markup=markup_buyer, parse_mode='HTML')

        try:
            bot.delete_message(chat_id, call.message.message_id)
        except telebot.apihelper.ApiTelegramException:
            pass
        save_data(orders, 'orders.json')

#         log_message = f"""
# 🛠 <b>Продавец подтвердил отправку</b>
#
# 🔷 <b>Сделка:</b> <code>#{deal_code}</code>
# 🔷 <b>Статус:</b> <code>Ожидание подтверждения получения</code>
# """
#         log_to_channel(log_message)
    else:
        bot.send_message(chat_id, "Сделка не найдена.")

@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_receive_'))
def confirm_receive(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]
    if deal_code and deal_code in orders:
        buyer_id = call.from_user.id
        seller_id = orders[deal_code]['seller_id']

        if str(seller_id) not in data:
            data[str(seller_id)] = {'successful_deals': 0}
        if str(buyer_id) not in data:
            data[str(buyer_id)] = {'successful_deals': 0}

        try:
            seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
            buyer_username = bot.get_chat(buyer_id).username if bot.get_chat(buyer_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"
            buyer_username = "Недоступно"

        data[str(seller_id)]['successful_deals'] += 1
        data[str(buyer_id)]['successful_deals'] += 1
        save_data(data, 'data.json')
        del orders[deal_code]
        save_data(orders, 'orders.json')

        # Уведомление покупателю (админу)
        bot.send_message(chat_id, f"✅ Вы подтвердили получение подарка для сделки <b>#{deal_code}</b>. Сделка успешно завершена!", parse_mode='HTML')

        # Уведомление продавцу в HTML-формате
        seller_message = f"✅ Сделка <b>#{deal_code}</b> успешно завершена!\nПокупатель <b>@{buyer_username}</b> подтвердил получение подарка."
        bot.send_message(seller_id, seller_message, parse_mode='HTML')

        try:
            bot.delete_message(chat_id, call.message.message_id)
        except telebot.apihelper.ApiTelegramException:
            pass

        log_to_channel(
            f"💎 <b>Сделка успешно завершена</b>\n\n"
            f"Сделка: #{deal_code}\n"
            f"Продавец: @{seller_username} ({seller_id})\n"
            f"Покупатель: @{buyer_username} ({buyer_id})\n"
            f"Сумма: {deal.get('amount', '?')} {amount_currency_label(deal.get('currency', ''))}"
        )
    else:
        bot.send_message(chat_id, "Сделка не найдена.")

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
    chat_id = call.message.chat.id

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("💎 TON -> RUB 🇷🇺 (306.94)", callback_data='exchange_RUB')
    item2 = BlueButton("💎 TON -> UAH 🇺🇦 (151.79)", callback_data='exchange_UAH')
    item3 = BlueButton("💎 TON -> KZT 🇰🇿 (1835.68)", callback_data='exchange_KZT')
    item4 = BlueButton("💎 TON -> BYN 🇧🇾 (11.95)", callback_data='exchange_BYN')
    item5 = BlueButton("💎 TON -> UZS 🇺🇿 (47210.63)", callback_data='exchange_UZS')
    item6 = BlueButton("💎 TON -> KGS 🇰🇬 (312.59)", callback_data='exchange_KGS')
    item7 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1, item2, item3, item4, item5, item6, item7)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption="💱 <b>Выберите валюту для обмена</b> 👇",
                             parse_mode='HTML', reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith('exchange_'))
def select_currency(call):
    chat_id = call.message.chat.id
    currency = call.data.split('_')[1]
    rate = EXCHANGE_RATES[currency]

    user_data[chat_id] = {'exchange_currency': currency, 'rate': rate}

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("Начать обмен 💱", callback_data=f'start_exchange_{currency}')
    item2 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1, item2)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],
                             caption=f"Цена за 💎 1 TON: {rate} {currency}\n\n"
                                     f"Лимиты: 💎 {EXCHANGE_LIMITS['min']} - {EXCHANGE_LIMITS['max']} TON\n"
                                     f"Способ оплаты: Карта {currency} {get_flag(currency)}\n\n"
                                     f"Для обмена используйте кнопки ниже 👇",
                             parse_mode='HTML', reply_markup=markup)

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
    chat_id = call.message.chat.id
    currency = call.data.split('_')[2]

    user_states[chat_id] = 'waiting_for_exchange_amount'
    user_data[chat_id]['exchange_currency'] = currency

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1)

    bot.edit_message_caption(chat_id=chat_id, message_id=photo_message_ids[chat_id],  # Исправлено CHAT_ID на chat_id
                             caption="💼 <b>Создание обмена</b>\n\n"
                                     "Введите сумму TON обмена в формате: <code>100.5</code>",
                             parse_mode='HTML', reply_markup=markup)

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
    item1 = BlueButton("🔹 В главное меню", callback_data='back_to_menu')
    markup.add(item1)

    bot.send_message(chat_id, "💳 <b>Отправьте реквизиты для получения оплаты:</b>\n\n"
                              "Пример: <code>1234567891012345</code>",
                     parse_mode='HTML', reply_markup=markup)

@bot.message_handler(func=lambda message: user_states.get(message.chat.id) == 'waiting_for_exchange_details')
def process_exchange_details(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    details = message.text

    amount = user_data[chat_id]['exchange_amount']
    currency = user_data[chat_id]['exchange_currency']
    rate = EXCHANGE_RATES[currency]

    amount_to_receive = amount * rate

    exchange_code = generate_deal_code()

    exchange_data = {
        'user_id': user_id,
        'amount': amount,
        'currency': currency,
        'amount_to_receive': amount_to_receive,
        'details': details,
        'status': 'open'
    }
    orders[exchange_code] = exchange_data
    save_data(orders, 'orders.json')

    payment_address = "UQCu-PPts_eqX31ww9pm9D3eXt8ARNX4YElKiWAHEUSls0G-"
    memo = exchange_code

    exchange_message = f"""
💳 Информация о обмене #{exchange_code}

🏦 Адрес для оплаты:
<code>{payment_address}</code>

💰 Сумма к оплате: <code>{amount}</code> TON
📝 Комментарий к платежу(мемо): <code>{memo}</code>

💸 Сумма к получению: {amount_to_receive:.2f} {currency}
💳 Реквизиты для получения средств: {details}

⚠️ <b>Пожалуйста, убедитесь в правильности данных перед оплатой. Комментарий(мемо) обязателен!</b>

"""

    markup = types.InlineKeyboardMarkup(row_width=2)
    item1 = BlueButton("Открыть в Tonkeeper", url=f"ton://transfer/1?amount={amount}&text={memo}")
    item2 = BlueButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_{exchange_code}")
    item3 = BlueButton("❌ Отменить обмен", callback_data=f"cancel_exchange_{exchange_code}")
    markup.add(item1)
    markup.add(item2, item3)

    sent_message = bot.send_message(chat_id, exchange_message, parse_mode='HTML', reply_markup=markup)
    deal_message_id[chat_id] = sent_message.message_id

    try:
        username = bot.get_chat(user_id).username if bot.get_chat(user_id).username else "Нет username"
    except telebot.apihelper.ApiTelegramException:
        username = "Недоступно"

    log_message = f"""
🛠 Создана новая операция обмена:

🔷 Пользователь: @{username}
🔷 Сумма: {amount} TON
🔷 К получению: {amount_to_receive:.2f} {currency}
🔷 Реквизиты: {details}
🔷 Тег обмена: #{exchange_code}
"""
    log_to_channel(log_message)

    user_states.pop(chat_id, None)
    user_data.pop(chat_id, None)

@bot.callback_query_handler(func=lambda call: call.data.startswith('cancel_exchange_'))
def cancel_exchange(call):
    chat_id = call.message.chat.id
    exchange_code = call.data.split('_')[2]

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("✅ Да, отменить", callback_data=f"confirm_cancel_exchange_{exchange_code}")
    item2 = BlueButton("🔙 Нет", callback_data="cancel_cancel_exchange")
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
        currency = amount_currency_label(deal['currency'])

        status_text = {
            'open': 'Открыта',
            'paid': 'Оплачена (ожидает подтверждения)',
            'payment_check_requested': 'Ожидает проверки оплаты администратором',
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
        if status in ('paid', 'payment_check_requested'):
            item_confirm_payment = BlueButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_admin_{deal_code}")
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
        if deal.get('status') not in ('paid', 'payment_check_requested'):
            bot.answer_callback_query(call.id, "Запрос уже обработан или сделка не ожидает проверки.", show_alert=True)
            return

        orders[deal_code]['status'] = 'confirmed_payment'
        orders[deal_code].pop('payment_previous_status', None)

        seller_id = deal['seller_id']
        try:
            seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"

        seller_message = f"✅ Админ подтвердил оплату по сделке #{deal_code}.\n\nТеперь отправьте покупателю товар/услугу."
        markup = types.InlineKeyboardMarkup(row_width=1)
        item_confirm_send = BlueButton("✅ Подтвердить отправку", callback_data=f"confirm_send_{deal_code}")
        markup.add(item_confirm_send)
        bot.send_message(seller_id, seller_message, reply_markup=markup)

        bot.edit_message_text(chat_id=chat_id, message_id=call.message.message_id,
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
    description = (message.text or '').strip()
    if not description:
        bot.send_message(chat_id, "Отправьте текстовое описание товара или услуги.")
        return

    creation_data = user_data.get(chat_id, {})
    creator_role = creation_data.get('creator_role', 'seller')
    deal_amount = creation_data['deal_amount']
    currency = creation_data['currency']
    payment_method = creation_data.get('payment_method')
    deal_code = generate_deal_code()

    if creator_role == 'buyer':
        # Покупатель создаёт условия сделки, а продавец подключается по ссылке.
        deal = {
            'buyer_id': user_id,
            'seller_id': None,
            'creator_role': 'buyer',
            'amount': deal_amount,
            'description': description,
            'currency': currency,
            'payment_method': None,
            'status': 'waiting_for_seller'
        }
        link_label = 'Ссылка для продавца'
        next_step = 'Отправьте эту ссылку продавцу. Он откроет её, выберет способ получения оплаты и подключится к сделке.'
    else:
        # Прежний сценарий продавца сохраняется без изменения.
        deal = {
            'seller_id': user_id,
            'creator_role': 'seller',
            'amount': deal_amount,
            'description': description,
            'currency': 'TON',
            'payment_method': 'ton',
            'ton_monitor_enabled': True,
            'created_at': int(datetime.now().timestamp()),
            'status': 'open'
        }
        link_label = 'Ссылка для покупателя'
        next_step = 'Отправьте ссылку покупателю, чтобы он присоединился к сделке.'

    orders[deal_code] = deal
    save_data(orders, 'orders.json')

    bot_username = bot.get_me().username
    deal_link = f"https://t.me/{bot_username}?start={deal_code}"
    successful_deal_message = (
        f"🔷 <b>Сделка успешно создана!</b>\n\n"
        f"💠 Сумма: <b>{deal_amount} {amount_currency_label(currency)}</b>\n"
        f"🔹 Описание: {description}\n\n"
        f"🔗 <b>{link_label}:</b>\n<code>{deal_link}</code>\n\n"
        f"{next_step}"
    )
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(BlueButton("✖️ Отменить сделку", callback_data=f"cancel_deal_{deal_code}"))
    sent_message = bot.send_message(chat_id, successful_deal_message, parse_mode='HTML', reply_markup=markup)
    deal_creation_messages[deal_code] = sent_message.message_id

    user_states.pop(chat_id, None)
    user_data.pop(chat_id, None)

    try:
        creator_username = bot.get_chat(user_id).username or "Нет username"
    except telebot.apihelper.ApiTelegramException:
        creator_username = "Недоступно"

    if creator_role == 'buyer':
        log_message = f"""
🔷 <b>Создана новая сделка покупателем</b>

🔹 Покупатель: @{creator_username} ({user_id})
🔹 Сумма: {deal_amount} {amount_currency_label(currency)}
🔹 Описание: {description}
🔹 Статус: Ожидает продавца
🔹 Тег сделки: #{deal_code}
"""
    else:
        seller_data = data.get(str(user_id), {})
        if payment_method == 'card':
            seller_requisites = seller_data.get('card', 'Не указаны')
        elif payment_method == 'ton':
            seller_requisites = seller_data.get('ton', 'Не указаны')
        else:
            seller_requisites = 'Не указаны'
        log_message = f"""
🔷 <b>Создана новая сделка продавцом</b>

🔹 Продавец: @{creator_username} ({user_id})
🔹 Сумма: {deal_amount} {amount_currency_label(currency)}
🔹 Описание: {description}
🔹 Реквизиты: {seller_requisites}
🔹 Тег сделки: #{deal_code}
"""
    log_to_channel(log_message)


def show_seller_join_options(chat_id, deal_code, deal):
    """Показывает продавцу условия сделки, созданной покупателем, и выбор реквизитов."""
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        BlueButton("💎 Подключиться с TON-кошельком", callback_data=f"join_buyerdeal_ton_{deal_code}"),
        BlueButton("💳 Подключиться с банковской картой", callback_data=f"join_buyerdeal_card_{deal_code}"),
        BlueButton("⭐ Подключиться через Stars", callback_data=f"join_buyerdeal_stars_{deal_code}")
    )
    bot.send_message(
        chat_id,
        f"🔷 <b>Покупатель приглашает вас в сделку #{deal_code}</b>\n\n"
        f"💠 Сумма: <b>{deal.get('amount')} {amount_currency_label(deal.get('currency'))}</b>\n"
        f"🔹 Описание: {deal.get('description', 'Не указано')}\n\n"
        "Выберите способ получения оплаты, чтобы подключиться к сделке.\n"
        "Для TON или карты реквизиты должны быть заранее добавлены в профиле Gift Garant.",
        parse_mode='HTML',
        reply_markup=markup
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith('join_buyerdeal_'))
def join_buyer_created_deal(call):
    """Продавец принимает приглашение покупателя и закрепляется за сделкой."""
    parts = call.data.split('_', 3)
    if len(parts) != 4:
        bot.answer_callback_query(call.id, "Некорректная ссылка на сделку.", show_alert=True)
        return

    payment_method, deal_code = parts[2], parts[3]
    chat_id = call.message.chat.id
    seller_id = call.from_user.id

    deal = orders.get(deal_code)
    if not deal or deal.get('creator_role') != 'buyer':
        bot.answer_callback_query(call.id, "Эта сделка не найдена или уже недоступна.", show_alert=True)
        return

    buyer_id = deal.get('buyer_id')
    if str(buyer_id) == str(seller_id):
        bot.answer_callback_query(call.id, "Вы создали эту сделку и не можете подключиться как продавец.", show_alert=True)
        return

    current_seller_id = deal.get('seller_id')
    if current_seller_id and str(current_seller_id) != str(seller_id):
        bot.answer_callback_query(call.id, "К этой сделке уже подключился другой продавец.", show_alert=True)
        return
    if current_seller_id and str(current_seller_id) == str(seller_id):
        bot.answer_callback_query(call.id, "Вы уже подключены к этой сделке.")
        return

    seller_profile = data.get(str(seller_id), {})
    if payment_method == 'ton' and not seller_profile.get('ton'):
        bot.answer_callback_query(call.id, "Сначала добавьте TON-кошелёк в разделе «Реквизиты», затем откройте ссылку снова.", show_alert=True)
        return
    if payment_method == 'card' and not seller_profile.get('card'):
        bot.answer_callback_query(call.id, "Сначала добавьте карту в разделе «Реквизиты», затем откройте ссылку снова.", show_alert=True)
        return
    if payment_method not in ('ton', 'card', 'stars'):
        bot.answer_callback_query(call.id, "Выбран неизвестный способ оплаты.", show_alert=True)
        return

    deal['seller_id'] = seller_id
    deal['payment_method'] = payment_method
    deal['status'] = 'open'
    save_data(orders, 'orders.json')
    bot.answer_callback_query(call.id, "Вы подключились к сделке!")

    try:
        seller_username = bot.get_chat(seller_id).username or "Нет username"
    except telebot.apihelper.ApiTelegramException:
        seller_username = "Недоступно"
    try:
        buyer_username = bot.get_chat(buyer_id).username or "Нет username"
    except telebot.apihelper.ApiTelegramException:
        buyer_username = "Недоступно"

    # Обновляем сообщение, с которого покупатель делился ссылкой.
    pending_message_id = deal_creation_messages.pop(deal_code, None)
    if pending_message_id:
        try:
            bot.edit_message_text(
                chat_id=buyer_id,
                message_id=pending_message_id,
                text=(f"🔷 <b>Продавец @{seller_username} подключился к сделке #{deal_code}.</b>\n\n"
                      "Ниже находится информация для продолжения сделки."),
                parse_mode='HTML'
            )
        except telebot.apihelper.ApiTelegramException:
            pass

    bot.send_message(
        chat_id,
        f"🔷 <b>Вы подключились к сделке #{deal_code}.</b>\n\n"
        f"Покупатель: @{buyer_username}\n"
        f"Сумма: <b>{deal.get('amount')} {deal.get('currency')}</b>\n"
        "Ожидайте дальнейшие уведомления по сделке.",
        parse_mode='HTML'
    )

    # Покупатель получает карточку сделки после того, как продавец подключился.
    try:
        send_deal_info(buyer_id, deal_code, buyer_id, deal)
    except telebot.apihelper.ApiTelegramException as exc:
        print(f"Не удалось отправить покупателю информацию по сделке {deal_code}: {exc}")

    log_to_channel(
        f"🔷 <b>Продавец подключился к сделке покупателя</b>\n\n"
        f"Покупатель: @{buyer_username} ({buyer_id})\n"
        f"Продавец: @{seller_username} ({seller_id})\n"
        f"Сделка: #{deal_code}\n"
        f"Способ получения: {payment_method}"
    )


def handle_deal_start(message, deal_code, user_id):
    chat_id = message.chat.id

    if deal_code and deal_code in orders:
        deal = orders[deal_code]

        # Новый сценарий: покупатель создал сделку, продавец входит по ссылке.
        if deal.get('creator_role') == 'buyer':
            buyer_id = deal.get('buyer_id')
            if str(user_id) == str(buyer_id):
                bot.send_message(chat_id, "🔹 Это ваша сделка. Отправьте ссылку продавцу, чтобы он подключился.")
                return

            seller_id = deal.get('seller_id')
            if seller_id:
                if str(seller_id) == str(user_id):
                    bot.send_message(chat_id, f"🔷 Вы уже подключены к сделке #{deal_code}.")
                else:
                    bot.send_message(chat_id, "Эта сделка уже занята другим продавцом.")
                return

            if deal.get('status') != 'waiting_for_seller':
                bot.send_message(chat_id, "Сделка сейчас недоступна для подключения.")
                return

            show_seller_join_options(chat_id, deal_code, deal)
            return

        # Прежний сценарий: продавец создал сделку, покупатель входит по ссылке.
        seller_id = deal.get('seller_id')
        if not seller_id:
            bot.send_message(chat_id, "У этой сделки пока не указан продавец.")
            return

        if str(user_id) == str(seller_id):
            bot.send_message(chat_id, "❌ Вы не можете участвовать в своей же сделке.")
            return

        if str(deal.get('buyer_id')) == str(user_id):
            send_deal_info(chat_id, deal_code, user_id, deal)
            return

        if deal.get('buyer_id'):
            bot.send_message(chat_id, "К этой сделке уже присоединился покупатель.")
            return

        deal['buyer_id'] = user_id
        save_data(orders, 'orders.json')

        seller_info = data.get(str(seller_id), {})
        try:
            seller_username = bot.get_chat(seller_id).username or "Нет username"
        except telebot.apihelper.ApiTelegramException:
            seller_username = "Недоступно"
        buyer_info = data.get(str(user_id), {})
        try:
            buyer_username = bot.get_chat(user_id).username or "Нет username"
        except telebot.apihelper.ApiTelegramException:
            buyer_username = "Недоступно"
        buyer_successful_deals = buyer_info.get('successful_deals', 0)

        notification_message = f"""
<b>Пользователь @{buyer_username}</b>
<b>Присоединился к сделке #{deal_code}</b>

<b>· Успешные сделки:</b> {buyer_successful_deals}
⚠️ <b>Проверьте соответствие пользователя</b>
"""
        bot.send_message(seller_id, notification_message, parse_mode='HTML')

        log_message = f"""
🔷 <b>Пользователь присоединился к сделке</b>

🔹 <b>Покупатель:</b> @{buyer_username} ({user_id})
🔹 <b>Сделка:</b> #{deal_code}
🔹 <b>Продавец:</b> @{seller_username} ({seller_id})
"""
        sent_log_message = send_log_message(log_message, parse_mode='HTML')
        log_message_ids[deal_code] = sent_log_message.message_id
        send_deal_info(chat_id, deal_code, user_id, deal)
    else:
        bot.send_message(chat_id, "Сделка не найдена.")

def send_deal_info(chat_id, deal_code, user_id, deal):
    # Получаем данные о продавце для отображения покупателю
    seller_id = deal['seller_id']
    try:
        seller_username = bot.get_chat(seller_id).username if bot.get_chat(seller_id).username else "Нет username"
    except telebot.apihelper.ApiTelegramException:
        seller_username = "Недоступно"
    seller_successful_deals = data.get(str(seller_id), {}).get('successful_deals', 0)

    amount = deal['amount']
    currency = amount_currency_label(deal['currency'])
    description = deal['description']

    is_seller_created_ton = (
        deal.get('creator_role', 'seller') == 'seller'
        and deal.get('payment_method') == 'ton'
    )
    if is_seller_created_ton:
        payment_address = TON_PAYMENT_WALLET
        amount_nano = int((Decimal(str(amount)) * Decimal('1000000000')).to_integral_value())
        payment_link = f"ton://transfer/{payment_address}?amount={amount_nano}&text={urllib.parse.quote(deal_code)}"
        payment_note = "Оплата поступит напрямую на кошелёк поддержки."
    else:
        # Старый сценарий сделок, созданных покупателем, не меняем.
        payment_address = "UQCu-PPts_eqX31ww9pm9D3eXt8ARNX4YElKiWAHEUSls0G-"
        payment_link = f"ton://transfer/1?amount={amount}&text={deal_code}"
        payment_note = ""

    memo = deal_code

    deal_info_message = f"""
💳 <b>Информация о сделке #{deal_code}</b>

👤 <b>Вы покупатель в сделке.</b>
📌 Продавец: @{seller_username} <b>({seller_id})</b>
• Успешные сделки: {seller_successful_deals}

• Вы покупаете: {description}

🏦 Адрес для оплаты:
<code>{payment_address}</code>

💰 Сумма к оплате: <code>{amount}</code> {currency}
📝 Комментарий к платежу(мемо): <code>{memo}</code>

{payment_note}

⚠️ <b>Пожалуйста, убедитесь в правильности данных перед оплатой. Комментарий(мемо) обязателен!</b>
"""

    markup = types.InlineKeyboardMarkup(row_width=2)
    item1 = BlueButton("Открыть в Tonkeeper", url=payment_link)
    item2 = BlueButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_{deal_code}")
    item3 = BlueButton("❌ Выйти из сделки", callback_data=f"exit_deal_{deal_code}")
    markup.add(item1)
    markup.add(item2, item3)

    sent_message = bot.send_message(chat_id, deal_info_message, parse_mode='HTML', reply_markup=markup)
    deal_message_id[chat_id] = sent_message.message_id


@bot.callback_query_handler(func=lambda call: call.data.startswith('exit_deal_'))
def exit_deal(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("✅ Да, покинуть", callback_data=f"confirm_exit_{deal_code}")
    item2 = BlueButton("🔙 Нет", callback_data="cancel_exit")
    markup.add(item1, item2)

    bot.send_message(chat_id,
                     f"❓ <b>Вы уверены, что хотите покинуть сделку #{deal_code}?</b>\n\nЭто действие уведомит продавца, и сделка будет возвращена в исходное состояние.",
                     parse_mode='HTML', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_exit_'))
def confirm_exit(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]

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

    # log_message = f"""
    # 🛠 <b>Выход из сделки</b>
    #
    # 🔷 <b>Пользователь:</b> <code>{chat_id}</code>
    # 🔷 <b>Сделка:</b> <code>#{deal_code}</code>
    # """
    # log_to_channel(log_message)


@bot.callback_query_handler(func=lambda call: call.data == 'cancel_exit')
def cancel_exit(call):
    chat_id = call.message.chat.id
    bot.delete_message(chat_id, call.message.message_id)


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_payment_'))
def confirm_payment(call):
    """Покупатель отправляет администратору запрос на ручную проверку оплаты сделки."""
    chat_id = call.message.chat.id
    deal_code = call.data[len('confirm_payment_'):]
    deal = orders.get(deal_code)

    if not deal:
        bot.answer_callback_query(call.id, "Сделка или операция не найдена.", show_alert=True)
        return

    # Кнопка подтверждения обмена использует тот же префикс, но не является сделкой купли-продажи.
    if 'user_id' in deal and 'buyer_id' not in deal:
        bot.answer_callback_query(
            call.id,
            "Проверка оплаты операции обмена пока не подключена. Обратитесь в поддержку.",
            show_alert=True
        )
        return

    buyer_id = deal.get('buyer_id')
    if not buyer_id or str(buyer_id) != str(call.from_user.id):
        bot.answer_callback_query(call.id, "Эта кнопка доступна только покупателю сделки.", show_alert=True)
        return

    seller_id = deal.get('seller_id')
    if not seller_id:
        bot.answer_callback_query(call.id, "К сделке ещё не подключился продавец.", show_alert=True)
        return

    status = deal.get('status')
    if status == 'payment_check_requested':
        bot.answer_callback_query(call.id, "Запрос уже отправлен администратору.")
        return
    if status == 'confirmed_payment':
        bot.answer_callback_query(call.id, "Оплата уже подтверждена администратором.")
        return
    if status not in ('open', 'paid'):
        bot.answer_callback_query(call.id, f"Нельзя отправить запрос при текущем статусе: {status}.", show_alert=True)
        return

    # Запоминаем прежний статус, чтобы администратор мог безопасно отклонить запрос.
    deal['payment_previous_status'] = status
    deal['status'] = 'payment_check_requested'
    save_data(orders, ORDERS_FILE)

    admin_markup = types.InlineKeyboardMarkup(row_width=1)
    admin_markup.add(
        BlueButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_by_admin_{deal_code}"),
        BlueButton("❌ Отклонить: оплаты нет", callback_data=f"reject_payment_by_admin_{deal_code}")
    )
    admin_message = (
        f"💳 Запрос на проверку оплаты по сделке #{deal_code}\n\n"
        f"Покупатель ID: {buyer_id}\n"
        f"Продавец ID: {seller_id}\n"
        f"Сумма: {deal.get('amount', '?')} {amount_currency_label(deal.get('currency', ''))}\n"
        f"Описание: {deal.get('description', 'не указано')}\n\n"
        "Проверьте фактическое поступление средств в кошельке или банковском приложении. "
        "Подтверждайте оплату только после получения денег."
    )

    delivered_to_admin = False
    last_error = None
    # Отправляем запрос владельцу/владельцам бота; у каждого бота свой OWNERS.
    for admin_id in OWNERS:
        try:
            bot.send_message(admin_id, admin_message, reply_markup=admin_markup)
            delivered_to_admin = True
        except telebot.apihelper.ApiTelegramException as exc:
            last_error = exc
            print(f"Не удалось отправить запрос на оплату администратору {admin_id}: {exc}")

    if not delivered_to_admin:
        deal['status'] = deal.pop('payment_previous_status', 'open')
        save_data(orders, ORDERS_FILE)
        bot.answer_callback_query(
            call.id,
            "Не удалось связаться с администратором. Попросите его открыть бота и нажмите ещё раз.",
            show_alert=True
        )
        if last_error:
            print(f"Запрос оплаты по сделке {deal_code} не доставлен ни одному владельцу: {last_error}")
        return

    bot.answer_callback_query(call.id, "Запрос отправлен администратору.")
    bot.send_message(
        chat_id,
        f"📨 Запрос на проверку оплаты по сделке #{deal_code} отправлен администратору.\n\n"
        "Сделка пока не считается оплаченной. Продавец получит подтверждение только после ручной проверки поступления денег."
    )
    log_to_channel(
        f"📨 <b>Покупатель запросил проверку оплаты</b>\n\n"
        f"Сделка: #{deal_code}\n"
        f"Покупатель ID: <code>{buyer_id}</code>\n"
        f"Продавец ID: <code>{seller_id}</code>\n"
        f"Сумма: {deal.get('amount', '?')} {amount_currency_label(deal.get('currency', ''))}"
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith('reject_payment_by_admin_'))
@admin_only
def reject_payment_by_admin(call):
    """Администратор отклоняет запрос, если фактическое поступление средств не найдено."""
    deal_code = call.data[len('reject_payment_by_admin_'):]
    deal = orders.get(deal_code)
    if not deal:
        bot.answer_callback_query(call.id, "Сделка не найдена.", show_alert=True)
        return
    if deal.get('status') != 'payment_check_requested':
        bot.answer_callback_query(call.id, "Запрос уже обработан или больше не ожидает проверки.", show_alert=True)
        return

    previous_status = deal.pop('payment_previous_status', 'open')
    deal['status'] = previous_status if previous_status in ('open', 'paid') else 'open'
    save_data(orders, ORDERS_FILE)
    buyer_id = deal.get('buyer_id')

    bot.answer_callback_query(call.id, "Запрос отклонён: оплата не подтверждена.")
    try:
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=f"❌ Запрос по сделке #{deal_code} отклонён. Поступление оплаты не подтверждено.",
            reply_markup=None
        )
    except telebot.apihelper.ApiTelegramException as exc:
        print(f"Не удалось обновить сообщение администратора по сделке {deal_code}: {exc}")

    if buyer_id:
        bot.send_message(
            buyer_id,
            f"⚠️ Администратор не подтвердил поступление оплаты по сделке #{deal_code}.\n\n"
            "Проверьте статус перевода. Не отправляйте повторный платёж, пока не выясните судьбу предыдущего перевода."
        )

    log_to_channel(
        f"⚠️ <b>Оплата не подтверждена администратором</b>\n\n"
        f"Сделка: #{deal_code}\n"
        f"Покупатель ID: <code>{buyer_id}</code>\n"
        f"Администратор ID: <code>{call.from_user.id}</code>"
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith('cancel_deal_'))
def cancel_deal(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]

    markup = types.InlineKeyboardMarkup(row_width=1)
    item1 = BlueButton("✅ Да, отменить", callback_data=f"confirm_cancel_{deal_code}")
    item2 = BlueButton("🔙 Нет", callback_data="cancel_cancel")
    markup.add(item1, item2)

    bot.send_message(chat_id,
                     f"❌ <b>Вы уверены, что хотите отменить сделку #{deal_code}?</b>\n\nЭто действие нельзя будет отменить.",
                     parse_mode='HTML', reply_markup=markup)


@bot.callback_query_handler(func=lambda call: call.data.startswith('confirm_cancel_'))
def confirm_cancel(call):
    chat_id = call.message.chat.id
    deal_code = call.data.split('_')[2]

    cancelled_deal = orders.get(deal_code)
    if cancelled_deal:
        del orders[deal_code]
        save_data(orders, 'orders.json')
        log_to_channel(
            f"❌ <b>Сделка отменена</b>\n\n"
            f"Сделка: #{deal_code}\n"
            f"Инициатор отмены ID: <code>{call.from_user.id}</code>\n"
            f"Сумма: {cancelled_deal.get('amount', '?')} "
            f"{amount_currency_label(cancelled_deal.get('currency', ''))}"
        )

    if deal_code in deal_creation_messages:
        try:
            bot.delete_message(chat_id, deal_creation_messages[deal_code])
        except telebot.apihelper.ApiTelegramException:
            pass
        del deal_creation_messages[deal_code]

        try:
            bot.delete_message(chat_id, call.message.message_id)
        except telebot.apihelper.ApiTelegramException:
            pass

    # log_message = f"""
    # 🛠 <b>Отмена сделки</b>
    #
    # 🔷 <b>Сделка:</b> <code>#{deal_code}</code>
    # """
    # log_to_channel(log_message)


@bot.callback_query_handler(func=lambda call: call.data == 'cancel_cancel')
def cancel_cancel(call):
    chat_id = call.message.chat.id
    bot.delete_message(chat_id, call.message.message_id)


@bot.callback_query_handler(func=lambda call: call.data == 'back_to_menu')
def back_to_menu(call):
    bot.answer_callback_query(call.id)
    user_states.pop(call.message.chat.id, None)
    send_main_menu(call.message.chat.id)


def set_bot_commands():
    default_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("testwelcome", "Проверить приветствие в теме Чат")
    ]

    admin_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("buy", "Инициировать оплату сделки (для админов)"),
        BotCommand("info_deal", "Получить информацию о сделке (для админов)"),
        BotCommand("set_my_deals", "Установить количество успешных сделок (для админов)")
    ]

    owner_commands = [
        BotCommand("start", "Запустить бота"),
        BotCommand("buy", "Инициировать оплату сделки (для админов)"),
        BotCommand("info_deal", "Получить информацию о сделке (для админов)"),
        BotCommand("set_my_deals", "Установить количество успешных сделок (для админов)"),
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



# Приветствие новых участников в форумной теме «Чат».
WELCOME_CHAT_ID = -1005800230332
WELCOME_THREAD_ID = 7


@bot.message_handler(content_types=['new_chat_members'])
def welcome_new_members(message):
    # Telegram sends this service message only when a person actually joins.
    print(
        f"[WELCOME] Получено событие входа: chat_id={message.chat.id}, "
        f"thread_id={getattr(message, 'message_thread_id', None)}"
    )
    if message.chat.id != WELCOME_CHAT_ID:
        print(f"[WELCOME] Пропуск: ожидалась группа {WELCOME_CHAT_ID}")
        return

    for member in (getattr(message, 'new_chat_members', None) or []):
        if getattr(member, 'is_bot', False):
            continue
        first_name = html.escape(getattr(member, 'first_name', None) or 'друг')
        mention = f'<a href="tg://user?id={member.id}">{first_name}</a>'
        text = (
            f'👋 Добро пожаловать в Rapter team, {mention}!\n\n'
            'Рады видеть тебя в нашей команде 💙'
        )
        try:
            sent = bot.send_message(
                chat_id=WELCOME_CHAT_ID,
                text=text,
                parse_mode='HTML',
                message_thread_id=WELCOME_THREAD_ID
            )
            print(
                f"[WELCOME] Приветствие отправлено: user_id={member.id}, "
                f"message_id={sent.message_id}, topic_id={WELCOME_THREAD_ID}"
            )
        except Exception as exc:
            print(f'[WELCOME] Ошибка отправки в тему Чат (ID {WELCOME_THREAD_ID}): {exc}')


@bot.message_handler(commands=['topicid'])
def show_topic_id(message):
    topic_id = getattr(message, 'message_thread_id', None)
    if topic_id is None:
        bot.reply_to(message, "Это сообщение не находится внутри отдельной темы форума.")
    else:
        bot.reply_to(message, f"ID этой темы: {topic_id}")


def _tonapi_get_recent_transactions():
    """Получает последние транзакции кошелька поддержки через TONAPI."""
    if not TONAPI_KEY:
        raise RuntimeError("TONAPI_KEY не задан")
    address = urllib.parse.quote(TON_PAYMENT_WALLET, safe='')
    url = f"{TONAPI_BASE_URL}/blockchain/accounts/{address}/transactions?limit={TON_MONITOR_LIMIT}"
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {TONAPI_KEY}",
            "Accept": "application/json",
            "User-Agent": "RAPTER-TEAM-TON-Monitor/1.0"
        },
        method="GET"
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if isinstance(payload, dict):
        return payload.get("transactions", []) or []
    return []


def _find_ton_comment(message):
    """Достаёт текстовый комментарий из разных вариантов структуры TONAPI."""
    if not isinstance(message, dict):
        return ""
    direct = message.get("message") or message.get("comment")
    if isinstance(direct, str):
        return direct.strip()
    keys = ("decoded_body", "message_content", "msg_data", "decoded")
    for key in keys:
        value = message.get(key)
        if isinstance(value, str):
            if key == "decoded_body":
                return value.strip()
        elif isinstance(value, dict):
            for text_key in ("comment", "text", "message"):
                text_value = value.get(text_key)
                if isinstance(text_value, str) and text_value.strip():
                    return text_value.strip()
            decoded = value.get("decoded")
            if isinstance(decoded, dict):
                for text_key in ("comment", "text", "message"):
                    text_value = decoded.get(text_key)
                    if isinstance(text_value, str) and text_value.strip():
                        return text_value.strip()
    return ""


def _ton_transaction_matches_deal(transaction, deal_code, deal):
    """Строго сверяет входящее сообщение, memo, сумму и успешность транзакции."""
    if not isinstance(transaction, dict):
        return False
    if transaction.get("success") is False or transaction.get("aborted") is True:
        return False

    in_msg = transaction.get("in_msg") or {}
    if not isinstance(in_msg, dict):
        return False
    if in_msg.get("bounced") is True:
        return False

    # История запрашивается у конкретного кошелька поддержки; если API вернул
    # destination, он должен быть непустым.
    destination = in_msg.get("destination")
    if isinstance(destination, dict):
        destination = destination.get("address") or destination.get("account_address")
    if destination is not None and not str(destination).strip():
        return False

    comment = _find_ton_comment(in_msg)
    if comment != str(deal_code):
        return False

    try:
        expected_nano = int(
            (Decimal(str(deal.get("amount"))) * Decimal("1000000000")).to_integral_value()
        )
        received_nano = int(in_msg.get("value", 0))
    except (InvalidOperation, TypeError, ValueError):
        return False

    if expected_nano <= 0 or received_nano != expected_nano:
        return False

    created_at = deal.get("created_at")
    tx_time = transaction.get("utime")
    if created_at and tx_time and int(tx_time) < int(created_at):
        return False
    return True


def ton_payment_monitor():
    """Фоновая проверка входящих TON по memo-коду только в сделках продавца."""
    print("[TON] Автопроверка платежей включена.")
    while True:
        try:
            pending = [
                (code, deal) for code, deal in list(orders.items())
                if deal.get("ton_monitor_enabled")
                and deal.get("creator_role", "seller") == "seller"
                and deal.get("payment_method") == "ton"
                and deal.get("currency") == "TON"
                and deal.get("status") == "open"
            ]
            if pending:
                transactions = _tonapi_get_recent_transactions()
                for deal_code, deal in pending:
                    matched = next(
                        (tx for tx in transactions
                         if _ton_transaction_matches_deal(tx, deal_code, deal)),
                        None
                    )
                    if not matched:
                        continue

                    # Перепроверяем состояние перед изменением общего словаря.
                    current = orders.get(deal_code)
                    if not current or current.get("status") != "open":
                        continue

                    txid = matched.get("hash")
                    if not txid:
                        txid = (matched.get("transaction_id") or {}).get("hash")
                    current["status"] = "paid"
                    current["ton_payment_verified"] = True
                    current["ton_transaction_hash"] = txid or "не предоставлен TONAPI"
                    current["ton_payment_detected_at"] = int(datetime.now().timestamp())
                    save_data(orders, ORDERS_FILE)

                    buyer_id = current.get("buyer_id")
                    seller_id = current.get("seller_id")
                    amount_text = f"{current.get('amount')} TON"
                    admin_text = (
                        f"💎 <b>TON-оплата автоматически обнаружена</b>\\n\\n"
                        f"Сделка: <code>#{deal_code}</code>\\n"
                        f"Сумма: <b>{amount_text}</b>\\n"
                        f"Кошелёк: <code>{TON_PAYMENT_WALLET}</code>\\n"
                        f"Транзакция: <code>{current['ton_transaction_hash']}</code>\\n\\n"
                        "TONAPI подтвердил входящий перевод с нужной суммой и memo. "
                        "Нажмите кнопку ниже, чтобы продолжить обработку сделки."
                    )
                    admin_markup = types.InlineKeyboardMarkup(row_width=1)
                    admin_markup.add(
                        BlueButton("✅ Подтвердить оплату", callback_data=f"confirm_payment_by_admin_{deal_code}")
                    )
                    for admin_id in OWNERS:
                        try:
                            bot.send_message(admin_id, admin_text, parse_mode="HTML", reply_markup=admin_markup)
                        except Exception as exc:
                            print(f"[TON] Не удалось уведомить владельца {admin_id}: {exc}")

                    if seller_id:
                        try:
                            bot.send_message(
                                seller_id,
                                f"💎 Оплата {amount_text} по сделке #{deal_code} обнаружена в блокчейне TON. "
                                "Поддержка получила уведомление; ожидайте дальнейших инструкций."
                            )
                        except Exception as exc:
                            print(f"[TON] Не удалось уведомить продавца {seller_id}: {exc}")
                    if buyer_id:
                        try:
                            bot.send_message(
                                buyer_id,
                                f"✅ Перевод {amount_text} по сделке #{deal_code} найден в блокчейне TON. "
                                "Ожидайте подтверждения поддержки."
                            )
                        except Exception as exc:
                            print(f"[TON] Не удалось уведомить покупателя {buyer_id}: {exc}")

                    log_to_channel(
                        f"💎 <b>TON-платёж найден автоматически</b>\\n\\n"
                        f"Сделка: #{deal_code}\\n"
                        f"Сумма: {amount_text}\\n"
                        f"Транзакция: <code>{current['ton_transaction_hash']}</code>"
                    )
        except Exception as exc:
            print(f"[TON] Ошибка автоматической проверки: {exc}")
        time.sleep(TON_MONITOR_INTERVAL)


if __name__ == '__main__':
    orders = load_data('orders.json')  # Убедитесь, что orders загружается

    if not LOG_BOT_TOKEN:
        raise RuntimeError(
            'Не задан LOG_BOT_TOKEN. В PowerShell выполните: '
            '$env:LOG_BOT_TOKEN="ТОКЕН_ОТ_BOTFATHER_ДЛЯ_logsbyrapterteam_bot"'
        )

    try:
        log_bot_info = log_bot.get_me()
        print(f"RAPTER TEAM LOGS подключён: @{log_bot_info.username}")
        send_log_message(
            "🔷 <b>RAPTER TEAM LOGS подключён к Gift Garant.</b>\n\n"
            "Система готова принимать уведомления о сделках.",
            parse_mode='HTML'
        )
    except telebot.apihelper.ApiTelegramException as exc:
        print(f"Не удалось подключить RAPTER TEAM LOGS: {exc}")
        raise

    set_bot_commands()
    if TONAPI_KEY:
        threading.Thread(target=ton_payment_monitor, name="ton-payment-monitor", daemon=True).start()
    else:
        print("[TON] TONAPI_KEY не задан — автоматическая проверка TON отключена.")
    bot.infinity_polling(allowed_updates=['message', 'callback_query'])
