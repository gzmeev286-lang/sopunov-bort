"""
Gift Garant — безопасный демонстрационный Telegram-бот.

Запуск:
  1. Установите зависимости: pip install -r requirements.txt
  2. Задайте переменную окружения BOT_TOKEN.
  3. Запустите: python main.py

В этой демонстрационной версии отключены реальные сделки, переводы подарков,
пополнения, вывод средств и денежные балансы. Бот не просит отправлять подарки
на аккаунт менеджера.
"""

import os
from pathlib import Path

import telebot
from telebot import types

TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError(
        "Не задан BOT_TOKEN. Добавьте токен в переменные окружения хостинга."
    )

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")
BASE_DIR = Path(__file__).resolve().parent
PHOTO_PATH = BASE_DIR / "ava.jpg"


def main_menu():
    keyboard = types.ReplyKeyboardMarkup(resize_keyboard=True)
    keyboard.row("📋 Как это работает", "🛡 Правила безопасности")
    keyboard.row("ℹ️ О проекте", "🆘 Поддержка")
    return keyboard


@bot.message_handler(commands=["start", "help"])
def start(message):
    caption = (
        "🎁 <b>Gift Garant — DEMO</b>\n\n"
        "Это демонстрационный бот для просмотра интерфейса.\n"
        "Реальные сделки, платежи, переводы подарков и вывод средств "
        "<b>не поддерживаются</b>. Не отправляйте подарки или деньги кому-либо."
    )
    if PHOTO_PATH.is_file():
        with PHOTO_PATH.open("rb") as photo:
            bot.send_photo(
                message.chat.id,
                photo,
                caption=caption,
                reply_markup=main_menu(),
            )
    else:
        bot.send_message(
            message.chat.id,
            caption + "\n\n<i>Изображение ava.jpg не найдено.</i>",
            reply_markup=main_menu(),
        )


@bot.message_handler(func=lambda message: message.text == "📋 Как это работает")
def how_it_works(message):
    bot.send_message(
        message.chat.id,
        "В демо-версии можно только просмотреть разделы и правила. "
        "Создание и проведение реальных сделок отключено."
    )


@bot.message_handler(func=lambda message: message.text == "🛡 Правила безопасности")
def safety(message):
    bot.send_message(
        message.chat.id,
        "🛡 <b>Правила безопасности</b>\n"
        "• Не отправляйте Telegram-подарки на личные аккаунты посредников.\n"
        "• Не сообщайте коды входа, пароли и облачные пароли.\n"
        "• Не переводите деньги по просьбе незнакомых людей.\n"
        "• Проверяйте условия сделки и получателя самостоятельно."
    )


@bot.message_handler(func=lambda message: message.text == "ℹ️ О проекте")
def about(message):
    bot.send_message(
        message.chat.id,
        "<b>Gift Garant — демонстрационный проект.</b>\n"
        "Внутренние балансы и отображение денежных сумм не используются. "
        "Этот бот не является платёжным сервисом."
    )


@bot.message_handler(func=lambda message: message.text == "🆘 Поддержка")
def support(message):
    bot.send_message(
        message.chat.id,
        "Если вы нашли ошибку в демо-боте, обратитесь к владельцу проекта "
        "через известный вам официальный канал. Не отправляйте ему деньги "
        "или подарки для проверки."
    )


@bot.message_handler(func=lambda message: True)
def fallback(message):
    bot.send_message(
        message.chat.id,
        "Выберите раздел в меню или отправьте /start.",
        reply_markup=main_menu(),
    )


if __name__ == "__main__":
    print("Gift Garant DEMO запущен.")
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
