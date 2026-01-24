"""
Telegram-бот с погодой, курсами валют и статистикой
Версия для python-telegram-bot >= 20.0
"""

import os
import sys
import nest_asyncio
import asyncio
import csv
import logging
import requests
import pandas as pd
import matplotlib.pyplot as plt
from datetime import datetime
from io import BytesIO
from dotenv import load_dotenv

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
    ContextTypes,
    ConversationHandler
)

# Применяем nest_asyncio для разрешения вложенных циклов
nest_asyncio.apply()  # <-- Добавьте эту строку

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Устанавливаем политику цикла событий для Windows (может помочь)
if sys.platform.startswith('win'):
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# Константы
TOKEN = os.getenv("TOKEN")
OPENWEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")
CBR_API_URL = "https://www.cbr-xml-daily.ru/daily_json.js"
WEATHER_LOG_PATH = "weather_logs.csv"
ADMIN_IDS = [123456789]  # ЗАМЕНИТЕ НА ВАШ TELEGRAM ID

# Состояния
WAITING_FOR_CITY = 1

# Проверка токенов
if not TOKEN:
    raise ValueError("❌ Не указан TOKEN Tелеграм бота в .env файле!")
if not OPENWEATHER_API_KEY:
    raise ValueError("❌ Не указан OPENWEATHER_API_KEY в .env файле!")

# Инициализация файла логов
if not os.path.exists(WEATHER_LOG_PATH):
    with open(WEATHER_LOG_PATH, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["timestamp", "user_id", "username", "city", "status"])
    logger.info("✅ Создан файл логов weather_logs.csv")
else:
    with open(WEATHER_LOG_PATH, "r", encoding="utf-8") as f:
        first_line = f.readline().strip()
    if not first_line.startswith("timestamp") or "user_id" not in first_line:
        with open(WEATHER_LOG_PATH, "r+", encoding="utf-8") as f:
            content = f.read()
            f.seek(0, 0)
            f.write("timestamp,user_id,username,city,status\n" + content)
        logger.info("✅ Добавлены заголовки в файл логов")


def log_weather_request(user_id: int, username: str, city: str, status: str):
    """Записывает данные о запросе в CSV-файл"""
    try:
        with open(WEATHER_LOG_PATH, "a", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow([datetime.now().isoformat(), user_id, username, city, status])
        logger.info(f"📝 Лог: {username} ({user_id}) - {city} - {status}")
    except Exception as e:
        logger.error(f"❌ Ошибка записи в лог: {e}")


def create_main_keyboard():
    keyboard = [
        [
            InlineKeyboardButton("🌤 Погода", callback_data="weather"),
            InlineKeyboardButton("💱 Курсы валют", callback_data="currency"),
        ],
        [InlineKeyboardButton("📊 Статистика", callback_data="stats")],
    ]
    return InlineKeyboardMarkup(keyboard)


def create_back_button():
    keyboard = [[InlineKeyboardButton("🔙 Назад в меню", callback_data="back_to_menu")]]
    return InlineKeyboardMarkup(keyboard)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    welcome_message = (
        f"👋 Привет, {user.first_name}!\n\n"
        f"Я бот с погодой и курсами валют.\n\n"
        f"*Доступные команды:*\n"
        f"/start - Главное меню\n"
        f"/weather_stats - Статистика (админы)\n\n"
        f"Выбери действие:"
    )
    await update.message.reply_text(welcome_message, parse_mode='Markdown', reply_markup=create_main_keyboard())


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "weather":
        await query.edit_message_text("🌤 Введите название города:", reply_markup=create_back_button())
        return WAITING_FOR_CITY
    elif query.data == "currency":
        await get_currency_rates(update, context)
        return ConversationHandler.END
    elif query.data == "stats":
        if query.from_user.id in ADMIN_IDS:
            await weather_stats(update, context)
        else:
            await query.edit_message_text("⚠️ Только для админов", reply_markup=create_main_keyboard())
        return ConversationHandler.END
    elif query.data == "back_to_menu":
        await query.edit_message_text("Главное меню:", reply_markup=create_main_keyboard())
        return ConversationHandler.END


async def get_weather(update: Update, context: ContextTypes.DEFAULT_TYPE):
    city = update.message.text.strip()
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or user.first_name or "Unknown"

    params = {"q": city, "appid": OPENWEATHER_API_KEY, "units": "metric", "lang": "ru"}

    try:
        response = requests.get("https://api.openweathermap.org/data/2.5/weather", params=params, timeout=10)

        if response.status_code == 200:
            log_weather_request(user_id, username, city, "success")
            data = response.json()
            temp = round(data["main"]["temp"], 1)
            feels_like = round(data["main"]["feels_like"], 1)
            description = data["weather"][0]["description"].capitalize()
            humidity = data["main"]["humidity"]
            wind_speed = round(data["wind"]["speed"], 1)

            weather_message = (
                f"🌤 *Погода в городе {city}:*\n\n"
                f"🌡 Температура: {temp}°C\n"
                f"🤔 Ощущается как: {feels_like}°C\n"
                f"☁️ {description}\n"
                f"💧 Влажность: {humidity}%\n"
                f"💨 Ветер: {wind_speed} м/с"
            )
            await update.message.reply_text(weather_message, parse_mode='Markdown', reply_markup=create_main_keyboard())
            return ConversationHandler.END

        elif response.status_code == 404:
            log_weather_request(user_id, username, city, "city_not_found")
            await update.message.reply_text(
                f"❌ Город '{city}' не найден. Попробуйте ещё раз:",
                reply_markup=create_back_button()
            )
            return WAITING_FOR_CITY

        else:
            log_weather_request(user_id, username, city, "error")
            await update.message.reply_text(
                f"⚠️ Ошибка API: {response.status_code}",
                reply_markup=create_main_keyboard()
            )
            return ConversationHandler.END

    except Exception as e:
        log_weather_request(user_id, username, city, "error")
        logger.error(f"Ошибка погоды: {e}")
        await update.message.reply_text(f"❌ Ошибка: {str(e)}", reply_markup=create_main_keyboard())
        return ConversationHandler.END


async def get_currency_rates(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        response = requests.get(CBR_API_URL, timeout=10)
        if response.status_code == 200:
            data = response.json()
            usd = data["Valute"]["USD"]
            eur = data["Valute"]["EUR"]
            cny = data["Valute"]["CNY"]

            rates_message = (
                f"💱 *Курсы валют ЦБ РФ:*\n\n"
                f"🇺🇸 USD: {round(usd['Value'], 2)} ₽ "
                f"({'+' if usd['Value'] > usd['Previous'] else ''}{round(usd['Value'] - usd['Previous'], 2)})\n"
                f"🇪🇺 EUR: {round(eur['Value'], 2)} ₽ "
                f"({'+' if eur['Value'] > eur['Previous'] else ''}{round(eur['Value'] - eur['Previous'], 2)})\n"
                f"🇨🇳 CNY: {round(cny['Value'], 2)} ₽ "
                f"({'+' if cny['Value'] > cny['Previous'] else ''}{round(cny['Value'] - cny['Previous'], 2)})"
            )

            if update.callback_query:
                await update.callback_query.edit_message_text(rates_message, parse_mode='Markdown', reply_markup=create_main_keyboard())
            else:
                await update.message.reply_text(rates_message, parse_mode='Markdown', reply_markup=create_main_keyboard())
        else:
            error_msg = f"⚠️ Ошибка: {response.status_code}"
            if update.callback_query:
                await update.callback_query.edit_message_text(error_msg, reply_markup=create_main_keyboard())
            else:
                await update.message.reply_text(error_msg, reply_markup=create_main_keyboard())
    except Exception as e:
        logger.error(f"Ошибка курсов: {e}")
        error_msg = f"❌ Ошибка: {str(e)}"
        if update.callback_query:
            await update.callback_query.edit_message_text(error_msg, reply_markup=create_main_keyboard())
        else:
            await update.message.reply_text(error_msg, reply_markup=create_main_keyboard())


async def weather_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id if user else 0

    if user_id not in ADMIN_IDS:
        msg = "⚠️ Только для админов"
        if update.callback_query:
            await update.callback_query.message.reply_text(msg)
        else:
            await update.message.reply_text(msg)
        return

    if not os.path.exists(WEATHER_LOG_PATH) or os.path.getsize(WEATHER_LOG_PATH) == 0:
        msg = "📊 Статистика недоступна. Запросов ещё не было."
        if update.callback_query:
            await update.callback_query.message.reply_text(msg)
        else:
            await update.message.reply_text(msg)
        return

    try:
        logs = []
        with open(WEATHER_LOG_PATH, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            next(reader, None)
            for row in reader:
                if not row:
                    continue
                if len(row) < 5:
                    row += [""] * (5 - len(row))
                logs.append(row[:5])

        df = pd.DataFrame(logs, columns=["timestamp", "user_id", "username", "city", "status"])

        if df.empty:
            msg = "📊 Нет данных для анализа."
            if update.callback_query:
                await update.callback_query.message.reply_text(msg)
            else:
                await update.message.reply_text(msg)
            return

        df["user_id"] = pd.to_numeric(df["user_id"], errors="coerce")

        total_requests = len(df)
        status_counts = df["status"].value_counts()
        success_requests = status_counts.get("success", 0)
        error_requests = status_counts.get("error", 0)
        city_not_found = status_counts.get("city_not_found", 0)
        unique_users = df["user_id"].nunique()
        popular_cities = df[df["status"] == "success"]["city"].value_counts().head(5)

        report = (
            f"📊 *Статистика запросов:*\n\n"
            f"• Всего: {total_requests}\n"
            f"• Успешных: {success_requests}\n"
            f"• Город не найден: {city_not_found}\n"
            f"• Ошибок: {error_requests}\n"
            f"• Уникальных юзеров: {unique_users}\n\n"
            f"🏙️ *Топ-5 городов:*\n"
        )

        if not popular_cities.empty:
            for city, count in popular_cities.items():
                report += f"  - {city}: {count}\n"
        else:
            report += "  Нет данных\n"

        try:
            df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
            df = df.dropna(subset=["timestamp"])
            if not df.empty:
                df["date"] = df["timestamp"].dt.date
                daily_activity = df.groupby("date").size().reset_index(name="requests")
                daily_activity = daily_activity.sort_values("date", ascending=False).head(7)
                report += "\n📅 *Активность за 7 дней:*\n"
                for _, row in daily_activity.iterrows():
                    report += f"  {row['date']}: {row['requests']} запросов\n"
            else:
                report += "\n📅 Нет данных об активности\n"
        except Exception as e:
            logger.error(f"Ошибка активности: {e}")
            report += "\n📅 Ошибка расчёта активности\n"

        # Отправка текстового отчёта
        if update.callback_query:
            await update.callback_query.message.reply_text(report, parse_mode='Markdown')
        else:
            await update.message.reply_text(report, parse_mode='Markdown')

        # График
        if not popular_cities.empty:
            plt.figure(figsize=(10, 6))
            popular_cities.plot(kind='bar', color='skyblue')
            plt.title('Топ запрашиваемых городов')
            plt.ylabel('Количество запросов')
            plt.xlabel('Город')
            plt.xticks(rotation=45, ha='right')
            plt.tight_layout()

            buf = BytesIO()
            plt.savefig(buf, format='png', dpi=80)
            buf.seek(0)

            chat_id = update.callback_query.message.chat_id if update.callback_query else update.message.chat_id
            await context.bot.send_photo(chat_id=chat_id, photo=buf)

            buf.close()
            plt.close()

    except Exception as e:
        logger.error(f"Ошибка статистики: {e}", exc_info=True)
        error_msg = "⚠️ Ошибка при формировании статистики"
        if update.callback_query:
            await update.callback_query.message.reply_text(error_msg)
        else:
            await update.message.reply_text(error_msg)


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Действие отменено.", reply_markup=create_main_keyboard())
    return ConversationHandler.END


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"⚠️ Update {update} вызвал ошибку: {context.error}")


async def main():
    logger.info("🚀 Запуск бота...")

    application = Application.builder().token(TOKEN).build()

    weather_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(button_callback, pattern='^(weather|currency|stats|back_to_menu)$')],
        states={WAITING_FOR_CITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_weather)]},
        fallbacks=[CommandHandler('cancel', cancel)]
    )

    application.add_handler(CommandHandler('start', start))
    application.add_handler(CommandHandler('weather_stats', weather_stats))
    application.add_handler(weather_conv_handler)
    application.add_error_handler(error_handler)

    logger.info("✅ Бот запущен и готов к работе!")
    await application.run_polling()

"""
if __name__ == '__main__':
    import asyncio
    asyncio.run(main())
"""

if __name__ == '__main__':
    import asyncio
    import sys

    # Решение проблемы с Windows и ProactorEventLoop
    if sys.platform.startswith('win'):
        # Устанавливаем политику цикла событий для Windows
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    # Запускаем асинхронную функцию main
    asyncio.run(main())

