"""
Telegram-бот с погодой, курсами валют и статистикой
"""

import os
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
    Updater,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    Filters,
    CallbackContext,
    ConversationHandler
)

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Константы
TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
OPENWEATHER_API_KEY = os.getenv('OPENWEATHER_API_KEY')
CBR_API_URL = "https://www.cbr-xml-daily.ru/daily_json.js"
WEATHER_LOG_PATH = "weather_logs.csv"
ADMIN_IDS = [123456789]  # ЗАМЕНИТЕ НА ВАШ TELEGRAM ID

# Состояния для ConversationHandler
WAITING_FOR_CITY = 1

# Проверка наличия токенов
if not TOKEN:
    raise ValueError("❌ Не указан TELEGRAM_BOT_TOKEN в .env файле!")
if not OPENWEATHER_API_KEY:
    raise ValueError("❌ Не указан OPENWEATHER_API_KEY в .env файле!")

# ==================== ИНИЦИАЛИЗАЦИЯ ФАЙЛА ЛОГОВ ====================

if not os.path.exists(WEATHER_LOG_PATH):
    # Создание нового файла с заголовками
    with open(WEATHER_LOG_PATH, 'w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(['timestamp', 'user_id', 'username', 'city', 'status'])
    logger.info("✅ Создан файл логов weather_logs.csv")
else:
    # Проверка наличия заголовков в существующем файле
    with open(WEATHER_LOG_PATH, 'r', encoding='utf-8') as f:
        first_line = f.readline().strip()

    if not first_line.startswith('timestamp') or 'user_id' not in first_line:
        # Добавляем заголовки, если их нет
        with open(WEATHER_LOG_PATH, 'r+', encoding='utf-8') as f:
            content = f.read()
            f.seek(0, 0)
            f.write('timestamp,user_id,username,city,status\n' + content)
        logger.info("✅ Добавлены заголовки в файл логов")


# ==================== ФУНКЦИЯ ЛОГИРОВАНИЯ ====================

def log_weather_request(user_id: int, username: str, city: str, status: str):
    """
    Записывает данные о запросе погоды в CSV-файл

    Args:
        user_id: ID пользователя Telegram
        username: Имя пользователя
        city: Название города
        status: Статус запроса ('success', 'city_not_found', 'error')
    """
    try:
        with open(WEATHER_LOG_PATH, 'a', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow([
                datetime.now().isoformat(),  # Текущее время
                user_id,
                username,
                city,
                status
            ])
        logger.info(f"📝 Записан лог: {username} ({user_id}) - {city} - {status}")
    except Exception as e:
        logger.error(f"❌ Ошибка записи в лог: {e}")


# ==================== КЛАВИАТУРЫ ====================

def create_main_keyboard():
    """Создание главной inline-клавиатуры"""
    keyboard = [
        [
            InlineKeyboardButton("🌤 Погода", callback_data='weather'),
            InlineKeyboardButton("💱 Курсы валют", callback_data='currency')
        ],
        [
            InlineKeyboardButton("📊 Статистика", callback_data='stats')
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


def create_back_button():
    """Создание кнопки 'Назад'"""
    keyboard = [[InlineKeyboardButton("🔙 Назад в меню", callback_data='back_to_menu')]]
    return InlineKeyboardMarkup(keyboard)


# ==================== КОМАНДА /start ====================

def start(update: Update, context: CallbackContext):
    """Обработчик команды /start"""
    user = update.effective_user

    welcome_message = (
        f"👋 Привет, {user.first_name}!\n\n"
        f"Я бот с погодой и курсами валют.\n\n"
        f"*Доступные команды:*\n"
        f"/start - Главное меню\n"
        f"/weather_stats - Статистика (только для админов)\n\n"
        f"Выбери действие:"
    )

    update.message.reply_text(
        welcome_message,
        parse_mode='Markdown',
        reply_markup=create_main_keyboard()
    )


# ==================== ОБРАБОТЧИК КНОПОК ====================

def button_callback(update: Update, context: CallbackContext):
    """Обработчик нажатий на inline-кнопки"""
    query = update.callback_query
    query.answer()

    if query.data == 'weather':
        query.edit_message_text(
            "🌤 Введите название города для получения прогноза погоды:",
            reply_markup=create_back_button()
        )
        return WAITING_FOR_CITY

    elif query.data == 'currency':
        get_currency_rates(update, context)
        return ConversationHandler.END

    elif query.data == 'stats':
        # Проверка прав администратора
        if query.from_user.id in ADMIN_IDS:
            weather_stats(update, context)
        else:
            query.edit_message_text(
                "⚠️ Эта функция доступна только администраторам",
                reply_markup=create_main_keyboard()
            )
        return ConversationHandler.END

    elif query.data == 'back_to_menu':
        query.edit_message_text(
            "Главное меню. Выбери действие:",
            reply_markup=create_main_keyboard()
        )
        return ConversationHandler.END


# ==================== ФУНКЦИЯ ПОЛУЧЕНИЯ ПОГОДЫ ====================

def get_weather(update: Update, context: CallbackContext):
    """Получение и отправка информации о погоде"""
    city = update.message.text.strip()

    # Получаем информацию о пользователе
    user = update.effective_user
    user_id = user.id if user else 0
    username = user.username or user.first_name or "Unknown"

    # Параметры запроса к OpenWeather API
    params = {
        'q': city,
        'appid': OPENWEATHER_API_KEY,
        'units': 'metric',  # Температура в Цельсиях
        'lang': 'ru'  # Описание на русском
    }

    try:
        response = requests.get(
            'https://api.openweathermap.org/data/2.5/weather',
            params=params,
            timeout=10
        )

        if response.status_code == 200:
            # Успешный запрос - логируем
            log_weather_request(user_id, username, city, 'success')

            data = response.json()

            # Извлекаем данные
            temp = round(data['main']['temp'], 1)
            feels_like = round(data['main']['feels_like'], 1)
            description = data['weather'][0]['description'].capitalize()
            humidity = data['main']['humidity']
            wind_speed = round(data['wind']['speed'], 1)

            # Формируем сообщение
            weather_message = (
                f"🌤 *Погода в городе {city}:*\n\n"
                f"🌡 Температура: {temp}°C\n"
                f"🤔 Ощущается как: {feels_like}°C\n"
                f"☁️ Описание: {description}\n"
                f"💧 Влажность: {humidity}%\n"
                f"💨 Скорость ветра: {wind_speed} м/с"
            )

            update.message.reply_text(
                weather_message,
                parse_mode='Markdown',
                reply_markup=create_main_keyboard()
            )
            return ConversationHandler.END

        elif response.status_code == 404:
            # Город не найден - логируем
            log_weather_request(user_id, username, city, 'city_not_found')

            update.message.reply_text(
                f"❌ Город '{city}' не найден. Попробуйте ещё раз:",
                reply_markup=create_back_button()
            )
            return WAITING_FOR_CITY

        else:
            # Другая ошибка API - логируем
            log_weather_request(user_id, username, city, 'error')

            update.message.reply_text(
                f"⚠️ Ошибка API: {response.status_code}\nПопробуйте позже.",
                reply_markup=create_main_keyboard()
            )
            return ConversationHandler.END

    except Exception as e:
        # Системная ошибка - логируем
        log_weather_request(user_id, username, city, 'error')
        logger.error(f"Ошибка получения погоды: {e}")

        update.message.reply_text(
            f"❌ Произошла ошибка: {str(e)}",
            reply_markup=create_main_keyboard()
        )
        return ConversationHandler.END


# ==================== ФУНКЦИЯ ПОЛУЧЕНИЯ КУРСОВ ВАЛЮТ ====================

def get_currency_rates(update: Update, context: CallbackContext):
    """Получение и отправка курсов валют"""
    try:
        response = requests.get(CBR_API_URL, timeout=10)

        if response.status_code == 200:
            data = response.json()

            # Извлекаем данные о валютах
            usd = data['Valute']['USD']
            eur = data['Valute']['EUR']
            cny = data['Valute']['CNY']

            # Формируем сообщение
            rates_message = (
                f"💱 *Курсы валют ЦБ РФ:*\n\n"
                f"🇺🇸 USD: {round(usd['Value'], 2)} ₽ "
                f"({'+' if usd['Value'] > usd['Previous'] else ''}{round(usd['Value'] - usd['Previous'], 2)})\n"
                f"🇪🇺 EUR: {round(eur['Value'], 2)} ₽ "
                f"({'+' if eur['Value'] > eur['Previous'] else ''}{round(eur['Value'] - eur['Previous'], 2)})\n"
                f"🇨🇳 CNY: {round(cny['Value'], 2)} ₽ "
                f"({'+' if cny['Value'] > cny['Previous'] else ''}{round(cny['Value'] - cny['Previous'], 2)})\n"
            )

            # Если это callback query
            if update.callback_query:
                update.callback_query.edit_message_text(
                    rates_message,
                    parse_mode='Markdown',
                    reply_markup=create_main_keyboard()
                )
            else:
                update.message.reply_text(
                    rates_message,
                    parse_mode='Markdown',
                    reply_markup=create_main_keyboard()
                )
        else:
            error_msg = f"⚠️ Ошибка получения курсов: {response.status_code}"
            if update.callback_query:
                update.callback_query.edit_message_text(error_msg, reply_markup=create_main_keyboard())
            else:
                update.message.reply_text(error_msg, reply_markup=create_main_keyboard())

    except Exception as e:
        logger.error(f"Ошибка получения курсов валют: {e}")
        error_msg = f"❌ Ошибка: {str(e)}"
        if update.callback_query:
            update.callback_query.edit_message_text(error_msg, reply_markup=create_main_keyboard())
        else:
            update.message.reply_text(error_msg, reply_markup=create_main_keyboard())


# ==================== ФУНКЦИЯ СТАТИСТИКИ ====================

# Продолжение функции weather_stats

def weather_stats(update: Update, context: CallbackContext):
    """Вывод статистики запросов (только для администраторов)"""

    # Проверка прав администратора
    user_id = update.effective_user.id if update.effective_user else 0
    if user_id not in ADMIN_IDS:
        if update.callback_query:
            update.callback_query.message.reply_text("⚠️ Эта команда доступна только администраторам")
        else:
            update.message.reply_text("⚠️ Эта команда доступна только администраторам")
        return

    # Проверка существования и размера файла
    if not os.path.exists(WEATHER_LOG_PATH) or os.path.getsize(WEATHER_LOG_PATH) == 0:
        msg = "📊 Статистика пока недоступна. Запросы ещё не делались."
        if update.callback_query:
            update.callback_query.message.reply_text(msg)
        else:
            update.message.reply_text(msg)
        return

    try:
        # Чтение CSV-файла
        logs = []
        with open(WEATHER_LOG_PATH, 'r', encoding='utf-8') as f:
            reader = csv.reader(f)
            next(reader, None)  # Пропускаем заголовок

            for row in reader:
                if not row:  # Пропускаем пустые строки
                    continue

                # Дополняем строку до 5 элементов, если нужно
                if len(row) < 5:
                    row += [''] * (5 - len(row))
                logs.append(row[:5])

        # Создаём DataFrame
        df = pd.DataFrame(logs, columns=['timestamp', 'user_id', 'username', 'city', 'status'])

        # Проверка на пустоту
        if df.empty:
            msg = "📊 Статистика пока недоступна. Нет данных для анализа."
            if update.callback_query:
                update.callback_query.message.reply_text(msg)
            else:
                update.message.reply_text(msg)
            return

        # Преобразование user_id в числовой формат
        df['user_id'] = pd.to_numeric(df['user_id'], errors='coerce')

        # ========== РАСЧЁТ МЕТРИК ==========

        # Общее количество запросов
        total_requests = len(df)

        # Количество запросов по статусам
        status_counts = df['status'].value_counts()
        success_requests = status_counts.get('success', 0)
        error_requests = status_counts.get('error', 0)
        city_not_found = status_counts.get('city_not_found', 0)

        # Уникальные пользователи
        unique_users = df['user_id'].nunique()

        # Топ-5 городов (только успешные запросы)
        popular_cities = df[df['status'] == 'success']['city'].value_counts().head(5)

        # Формирование текстового отчёта
        report = (
            f"📊 *Статистика запросов погоды:*\n\n"
            f"• Всего запросов: {total_requests}\n"
            f"• Успешных запросов: {success_requests}\n"
            f"• Ошибок 'город не найден': {city_not_found}\n"
            f"• Системных ошибок: {error_requests}\n"
            f"• Уникальных пользователей: {unique_users}\n\n"
            f"🏙️ *Топ-5 запрашиваемых городов:*\n"
        )

        # Добавление списка городов
        if not popular_cities.empty:
            for city, count in popular_cities.items():
                report += f"  - {city}: {count}\n"
        else:
            report += "  Нет данных о городах\n"

        # ========== АНАЛИЗ ЕЖЕДНЕВНОЙ АКТИВНОСТИ ==========

        try:
            # Преобразование timestamp в datetime
            df['timestamp'] = pd.to_datetime(df['timestamp'], errors='coerce')
            df = df.dropna(subset=['timestamp'])

            if not df.empty:
                # Создание колонки с датой
                df['date'] = df['timestamp'].dt.date

                # Группировка по дате
                daily_activity = df.groupby('date').size().reset_index(name='requests')
                daily_activity = daily_activity.sort_values('date', ascending=False).head(7)

                # Добавление в отчёт
                if not daily_activity.empty:
                    report += "\n📅 *Активность за последние 7 дней:*\n"
                    for _, row in daily_activity.iterrows():
                        report += f"  {row['date']}: {row['requests']} запросов\n"
                else:
                    report += "\n📅 Нет данных о ежедневной активности\n"
            else:
                report += "\n📅 Нет данных о ежедневной активности\n"

        except Exception as e:
            logger.error(f"Ошибка при расчёте ежедневной активности: {e}")
            report += "\n📅 Не удалось рассчитать ежедневную активность\n"

        # Отправка текстового отчёта
        if update.callback_query:
            update.callback_query.message.reply_text(report, parse_mode='Markdown')
        else:
            update.message.reply_text(report, parse_mode='Markdown')

        # ========== СОЗДАНИЕ ГРАФИКА ==========

        if not popular_cities.empty:
            # Создание столбчатой диаграммы
            plt.figure(figsize=(10, 6))
            popular_cities.plot(kind='bar', color='skyblue')
            plt.title('Топ запрашиваемых городов')
            plt.ylabel('Количество запросов')
            plt.xlabel('Город')
            plt.xticks(rotation=45, ha='right')
            plt.tight_layout()

            # Сохранение графика в буфер
            buf = BytesIO()
            plt.savefig(buf, format='png', dpi=80)
            buf.seek(0)

            # Отправка графика
            if update.callback_query:
                update.callback_query.message.reply_photo(photo=buf)
            else:
                update.message.reply_photo(photo=buf)

            # Закрытие буфера и графика
            buf.close()
            plt.close()

    except Exception as e:
        logger.error(f"Ошибка генерации статистики: {e}", exc_info=True)
        error_msg = "⚠️ Произошла ошибка при формировании статистики"
        if update.callback_query:
            update.callback_query.message.reply_text(error_msg)
        else:
            update.message.reply_text(error_msg)


# ==================== ФУНКЦИЯ ОТМЕНЫ ====================

def cancel(update: Update, context: CallbackContext):
    """Отмена текущего действия"""
    update.message.reply_text(
        "Действие отменено.",
        reply_markup=create_main_keyboard()
    )
    return ConversationHandler.END


# ==================== ОБРАБОТЧИК ОШИБОК ====================

def error_handler(update: Update, context: CallbackContext):
    """Обработчик ошибок"""
    logger.error(f"⚠️ Update {update} вызвал ошибку: {context.error}")


# ==================== ФУНКЦИЯ MAIN ====================

def main():
    """Основная функция запуска бота"""
    logger.info("🚀 Запуск бота с погодой и статистикой...")

    try:
        # Создаём Updater
        updater = Updater(token=TOKEN, use_context=True)
        dispatcher = updater.dispatcher

        # ConversationHandler для запроса погоды
        weather_conv_handler = ConversationHandler(
            entry_points=[CallbackQueryHandler(button_callback, pattern='^(weather|currency|stats|back_to_menu)$')],
            states={
                WAITING_FOR_CITY: [MessageHandler(Filters.text & ~Filters.command, get_weather)]
            },
            fallbacks=[CommandHandler('cancel', cancel)]
        )

        # Регистрация обработчиков
        dispatcher.add_handler(CommandHandler('start', start))
        dispatcher.add_handler(CommandHandler('weather_stats', weather_stats))
        dispatcher.add_handler(weather_conv_handler)

        # Обработчик ошибок
        dispatcher.add_error_handler(error_handler)

        # Запуск бота
        logger.info("✅ Бот запущен и готов к работе!")
        logger.info("Нажмите Ctrl+C для остановки")
        updater.start_polling()
        updater.idle()

    except Exception as e:
        logger.error(f"❌ Критическая ошибка при запуске бота: {e}")
        raise
    finally:
        logger.info("🛑 Бот остановлен")


if __name__ == '__main__':
    main()
