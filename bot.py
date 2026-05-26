"""
Telegram-бот «кошелёк путешественника».
Курсы и конвертация — только через api.exchangerate.host/convert (current_api).
"""

import os
import re
from dataclasses import dataclass, field

import telebot
from dotenv import load_dotenv
from telebot import types

import database as db
from countries import resolve_currency
from current_api import convert_amount, rate_home_per_dest

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("В .env задайте BOT_TOKEN — токен Telegram-бота.")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# --- FSM состояния ---
STATE_IDLE = "idle"
STATE_HOME_COUNTRY = "home_country"
STATE_DEST_COUNTRY = "dest_country"
STATE_CONFIRM_RATE = "confirm_rate"
STATE_CUSTOM_RATE = "custom_rate"
STATE_INITIAL_AMOUNT = "initial_amount"
STATE_SET_RATE = "set_rate"


@dataclass
class NewTripDraft:
    home_country: str = ""
    dest_country: str = ""
    home_currency: str = ""
    dest_currency: str = ""
    rate_home_per_dest: float = 0.0


@dataclass
class UserSession:
    state: str = STATE_IDLE
    new_trip: NewTripDraft = field(default_factory=NewTripDraft)


user_sessions: dict[int, UserSession] = {}
pending_expenses: dict[int, dict] = {}


def session(user_id: int) -> UserSession:
    if user_id not in user_sessions:
        user_sessions[user_id] = UserSession()
    return user_sessions[user_id]


def reset_session(user_id: int) -> None:
    user_sessions[user_id] = UserSession()


def fmt_amount(value: float) -> str:
    if abs(value - round(value)) < 0.01:
        return f"{round(value):,}".replace(",", " ")
    return f"{value:,.2f}".replace(",", " ")


def balance_text(trip: db.Trip) -> str:
    return (
        f"Остаток: {fmt_amount(trip.balance_dest)} {trip.dest_currency} "
        f"= {fmt_amount(trip.balance_home)} {trip.home_currency}"
    )


def main_menu_keyboard() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        types.InlineKeyboardButton("✈️ Создать новое путешествие", callback_data="menu:newtrip"),
        types.InlineKeyboardButton("🗺 Мои путешествия", callback_data="menu:trips"),
        types.InlineKeyboardButton("💰 Баланс", callback_data="menu:balance"),
        types.InlineKeyboardButton("📋 История расходов", callback_data="menu:history"),
        types.InlineKeyboardButton("📈 Изменить курс", callback_data="menu:setrate"),
    )
    return kb


def back_menu_keyboard() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("◀️ Главное меню", callback_data="menu:main"))
    return kb


def yes_no_keyboard(yes_data: str, no_data: str) -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("✅ Да", callback_data=yes_data),
        types.InlineKeyboardButton("❌ Нет", callback_data=no_data),
    )
    return kb


def expense_confirm_keyboard() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("✅ Да", callback_data="expense:yes"),
        types.InlineKeyboardButton("❌ Нет", callback_data="expense:no"),
    )
    return kb


def welcome_text() -> str:
    return (
        "👋 <b>Кошелёк путешественника</b>\n\n"
        "Ведите расходы в валюте страны пребывания — бот пересчитает их в домашнюю валюту "
        "и покажет остаток в обеих валютах.\n\n"
        "Начните с создания путешествия или выберите раздел в меню:"
    )


def send_main_menu(chat_id: int, text: str | None = None) -> None:
    bot.send_message(
        chat_id,
        text or welcome_text(),
        reply_markup=main_menu_keyboard(),
    )


def start_new_trip_flow(chat_id: int, user_id: int) -> None:
    reset_session(user_id)
    session(user_id).state = STATE_HOME_COUNTRY
    bot.send_message(
        chat_id,
        "🌍 <b>Новое путешествие</b>\n\n"
        "Введите <b>страну отправления</b> (откуда выезжаете).\n"
        "Например: <i>Россия</i> или код валюты <i>RUB</i>.",
        reply_markup=back_menu_keyboard(),
    )


def parse_positive_number(text: str) -> float | None:
    cleaned = text.strip().replace(",", ".").replace(" ", "")
    if not re.fullmatch(r"\d+(\.\d+)?", cleaned):
        return None
    value = float(cleaned)
    if value <= 0:
        return None
    return value


def show_rate_and_confirm(chat_id: int, user_id: int) -> None:
    draft = session(user_id).new_trip
    rate, err = rate_home_per_dest(draft.home_currency, draft.dest_currency)
    if err:
        bot.send_message(
            chat_id,
            f"❌ {err}\n\n"
            "Проверьте коды валют или попробуйте позже.",
            reply_markup=back_menu_keyboard(),
        )
        reset_session(user_id)
        return

    draft.rate_home_per_dest = rate
    session(user_id).state = STATE_CONFIRM_RATE

    inverse = 1.0 / rate if rate else 0
    bot.send_message(
        chat_id,
        f"💱 Для пары <b>{draft.home_currency}</b> → <b>{draft.dest_currency}</b>:\n\n"
        f"• 1 {draft.dest_currency} = {fmt_amount(rate)} {draft.home_currency}\n"
        f"• 1 {draft.home_currency} ≈ {fmt_amount(inverse)} {draft.dest_currency}\n\n"
        f"Курс получен через api.exchangerate.host.\n"
        f"Подходит этот курс?",
        reply_markup=yes_no_keyboard("rate:yes", "rate:no"),
    )


def finish_trip_creation(chat_id: int, user_id: int, initial_home: float) -> None:
    draft = session(user_id).new_trip
    dest_amount, err = convert_amount(
        initial_home, draft.home_currency, draft.dest_currency
    )
    if err:
        bot.send_message(chat_id, f"❌ {err}", reply_markup=back_menu_keyboard())
        session(user_id).state = STATE_INITIAL_AMOUNT
        return

    trip = db.create_trip(
        telegram_id=user_id,
        title=draft.dest_country,
        home_country=draft.home_country,
        dest_country=draft.dest_country,
        home_currency=draft.home_currency,
        dest_currency=draft.dest_currency,
        rate_home_per_dest=draft.rate_home_per_dest,
        balance_home=round(initial_home, 2),
        balance_dest=round(dest_amount, 2),
    )
    reset_session(user_id)

    bot.send_message(
        chat_id,
        f"✅ Путешествие «<b>{trip.title}</b>» создано!\n\n"
        f"Стартовый бюджет: {fmt_amount(initial_home)} {trip.home_currency} "
        f"→ {fmt_amount(dest_amount)} {trip.dest_currency}\n\n"
        f"{balance_text(trip)}\n\n"
        "Пишите суммы числом — это расходы в валюте страны пребывания.",
        reply_markup=main_menu_keyboard(),
    )


def show_balance(chat_id: int, user_id: int) -> None:
    trip_id = db.get_active_trip_id(user_id)
    if not trip_id:
        bot.send_message(
            chat_id,
            "У вас нет активного путешествия. Создайте его или выберите в «Мои путешествия».",
            reply_markup=main_menu_keyboard(),
        )
        return
    trip = db.get_trip(trip_id, user_id)
    if not trip:
        bot.send_message(chat_id, "Путешествие не найдено.", reply_markup=main_menu_keyboard())
        return
    bot.send_message(
        chat_id,
        f"💰 <b>{trip.title}</b>\n"
        f"Пара: {trip.home_currency} / {trip.dest_currency}\n"
        f"Курс: 1 {trip.dest_currency} = {fmt_amount(trip.rate_home_per_dest)} {trip.home_currency}\n\n"
        f"{balance_text(trip)}",
        reply_markup=main_menu_keyboard(),
    )


def show_trips(chat_id: int, user_id: int) -> None:
    trips = db.list_trips(user_id)
    if not trips:
        bot.send_message(
            chat_id,
            "Пока нет путешествий. Создайте первое!",
            reply_markup=main_menu_keyboard(),
        )
        return

    active_id = db.get_active_trip_id(user_id)
    kb = types.InlineKeyboardMarkup(row_width=1)
    for t in trips:
        mark = "✅ " if t.id == active_id else ""
        kb.add(
            types.InlineKeyboardButton(
                f"{mark}{t.title} ({t.dest_currency})",
                callback_data=f"trip:switch:{t.id}",
            )
        )
    kb.add(types.InlineKeyboardButton("◀️ Главное меню", callback_data="menu:main"))
    bot.send_message(
        chat_id,
        "🗺 <b>Мои путешествия</b>\n\nНажмите, чтобы сделать путешествие активным:",
        reply_markup=kb,
    )


def show_history(chat_id: int, user_id: int) -> None:
    trip_id = db.get_active_trip_id(user_id)
    if not trip_id:
        bot.send_message(
            chat_id,
            "Сначала выберите или создайте путешествие.",
            reply_markup=main_menu_keyboard(),
        )
        return
    trip = db.get_trip(trip_id, user_id)
    if not trip:
        return

    expenses = db.list_expenses(trip_id, user_id)
    if not expenses:
        bot.send_message(
            chat_id,
            f"📋 Расходов по «{trip.title}» пока нет.",
            reply_markup=main_menu_keyboard(),
        )
        return

    lines = [f"📋 <b>История — {trip.title}</b>\n"]
    for e in expenses:
        lines.append(
            f"• −{fmt_amount(e.amount_dest)} {trip.dest_currency} "
            f"({fmt_amount(e.amount_home)} {trip.home_currency})"
        )
    bot.send_message(chat_id, "\n".join(lines), reply_markup=main_menu_keyboard())


def start_set_rate(chat_id: int, user_id: int) -> None:
    trip_id = db.get_active_trip_id(user_id)
    if not trip_id:
        bot.send_message(
            chat_id,
            "Нет активного путешествия.",
            reply_markup=main_menu_keyboard(),
        )
        return
    trip = db.get_trip(trip_id, user_id)
    if not trip:
        return
    session(user_id).state = STATE_SET_RATE
    bot.send_message(
        chat_id,
        f"📈 Введите новый курс: сколько <b>{trip.home_currency}</b> за "
        f"<b>1 {trip.dest_currency}</b>\n"
        f"(сейчас: {fmt_amount(trip.rate_home_per_dest)})",
        reply_markup=back_menu_keyboard(),
    )


def handle_expense_number(chat_id: int, user_id: int, amount: float) -> None:
    trip_id = db.get_active_trip_id(user_id)
    if not trip_id:
        bot.send_message(
            chat_id,
            "Сначала создайте или выберите путешествие.",
            reply_markup=main_menu_keyboard(),
        )
        return

    trip = db.get_trip(trip_id, user_id)
    if not trip:
        return

    if session(user_id).state != STATE_IDLE:
        return

    amount_home = round(amount * trip.rate_home_per_dest, 2)
    pending_expenses[user_id] = {
        "trip_id": trip_id,
        "amount_dest": amount,
        "amount_home": amount_home,
    }

    bot.send_message(
        chat_id,
        f"<b>{fmt_amount(amount)} {trip.dest_currency}</b> "
        f"= <b>{fmt_amount(amount_home)} {trip.home_currency}</b>\n\n"
        "Учесть как расход?",
        reply_markup=expense_confirm_keyboard(),
    )


# --- Команды ---


@bot.message_handler(commands=["start"])
def cmd_start(message: types.Message) -> None:
    db.ensure_user(message.from_user.id)
    reset_session(message.from_user.id)
    send_main_menu(message.chat.id)


@bot.message_handler(commands=["newtrip"])
def cmd_newtrip(message: types.Message) -> None:
    db.ensure_user(message.from_user.id)
    start_new_trip_flow(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["switch"])
def cmd_switch(message: types.Message) -> None:
    db.ensure_user(message.from_user.id)
    show_trips(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["balance"])
def cmd_balance(message: types.Message) -> None:
    db.ensure_user(message.from_user.id)
    show_balance(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["history"])
def cmd_history(message: types.Message) -> None:
    db.ensure_user(message.from_user.id)
    show_history(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["setrate"])
def cmd_setrate(message: types.Message) -> None:
    db.ensure_user(message.from_user.id)
    start_set_rate(message.chat.id, message.from_user.id)


# --- Callback ---


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("menu:"))
def on_menu(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    action = call.data.split(":", 1)[1]

    if action == "main":
        reset_session(user_id)
        send_main_menu(chat_id)
        return
    if action == "newtrip":
        start_new_trip_flow(chat_id, user_id)
        return
    if action == "trips":
        show_trips(chat_id, user_id)
        return
    if action == "balance":
        show_balance(chat_id, user_id)
        return
    if action == "history":
        show_history(chat_id, user_id)
        return
    if action == "setrate":
        start_set_rate(chat_id, user_id)
        return


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("trip:switch:"))
def on_trip_switch(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    user_id = call.from_user.id
    trip_id = int(call.data.split(":")[-1])
    trip = db.get_trip(trip_id, user_id)
    if not trip:
        bot.send_message(call.message.chat.id, "Путешествие не найдено.")
        return
    db.set_active_trip(user_id, trip_id)
    bot.send_message(
        call.message.chat.id,
        f"✅ Активно: <b>{trip.title}</b>\n\n{balance_text(trip)}",
        reply_markup=main_menu_keyboard(),
    )


@bot.callback_query_handler(func=lambda c: c.data in ("rate:yes", "rate:no"))
def on_rate_confirm(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    user_id = call.from_user.id
    chat_id = call.message.chat.id

    if call.data == "rate:no":
        session(user_id).state = STATE_CUSTOM_RATE
        draft = session(user_id).new_trip
        bot.send_message(
            chat_id,
            f"Введите курс вручную: сколько <b>{draft.home_currency}</b> за "
            f"<b>1 {draft.dest_currency}</b>\n"
            f"(как в обменнике, например 12.8)",
            reply_markup=back_menu_keyboard(),
        )
        return

    session(user_id).state = STATE_INITIAL_AMOUNT
    draft = session(user_id).new_trip
    bot.send_message(
        chat_id,
        f"💵 Введите стартовую сумму в <b>{draft.home_currency}</b> "
        f"(сколько берёте с собой из дома):",
        reply_markup=back_menu_keyboard(),
    )


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("expense:"))
def on_expense_confirm(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    user_id = call.from_user.id
    chat_id = call.message.chat.id

    if call.data == "expense:no":
        pending_expenses.pop(user_id, None)
        bot.send_message(chat_id, "Расход не записан.", reply_markup=main_menu_keyboard())
        return

    pending = pending_expenses.pop(user_id, None)
    if not pending:
        bot.send_message(chat_id, "Нет суммы для записи. Отправьте число ещё раз.")
        return

    expense = db.add_expense(
        pending["trip_id"],
        user_id,
        pending["amount_dest"],
        pending["amount_home"],
    )
    if not expense:
        bot.send_message(chat_id, "Не удалось записать расход.")
        return

    trip = db.get_trip(pending["trip_id"], user_id)
    bot.send_message(
        chat_id,
        f"✅ Расход учтён.\n\n{balance_text(trip)}",
        reply_markup=main_menu_keyboard(),
    )


# --- Текстовые сообщения ---


@bot.message_handler(func=lambda m: m.text and not m.text.startswith("/"))
def on_text(message: types.Message) -> None:
    user_id = message.from_user.id
    chat_id = message.chat.id
    text = message.text.strip()
    db.ensure_user(user_id)
    sess = session(user_id)

    # Расход по числу (только в idle)
    if sess.state == STATE_IDLE:
        amount = parse_positive_number(text)
        if amount is not None:
            handle_expense_number(chat_id, user_id, amount)
            return

    if sess.state == STATE_HOME_COUNTRY:
        currency = resolve_currency(text)
        if not currency:
            bot.send_message(
                chat_id,
                "Не удалось определить валюту. Введите страну из списка или код из 3 букв (например RUB).",
            )
            return
        sess.new_trip.home_country = text.strip()
        sess.new_trip.home_currency = currency
        sess.state = STATE_DEST_COUNTRY
        bot.send_message(
            chat_id,
            f"Домашняя валюта: <b>{currency}</b>.\n\n"
            "Теперь введите <b>страну назначения</b>:",
        )
        return

    if sess.state == STATE_DEST_COUNTRY:
        currency = resolve_currency(text)
        if not currency:
            bot.send_message(
                chat_id,
                "Не удалось определить валюту страны назначения. Попробуйте снова.",
            )
            return
        if currency == sess.new_trip.home_currency:
            bot.send_message(
                chat_id,
                "Валюты отправления и назначения совпадают. Укажите другую страну.",
            )
            return
        sess.new_trip.dest_country = text.strip()
        sess.new_trip.dest_currency = currency
        show_rate_and_confirm(chat_id, user_id)
        return

    if sess.state == STATE_CUSTOM_RATE:
        rate = parse_positive_number(text)
        if rate is None:
            bot.send_message(chat_id, "Введите положительное число — курс обмена.")
            return
        sess.new_trip.rate_home_per_dest = rate
        sess.state = STATE_INITIAL_AMOUNT
        draft = sess.new_trip
        bot.send_message(
            chat_id,
            f"Курс сохранён: 1 {draft.dest_currency} = {fmt_amount(rate)} {draft.home_currency}.\n\n"
            f"Введите стартовую сумму в <b>{draft.home_currency}</b>:",
        )
        return

    if sess.state == STATE_INITIAL_AMOUNT:
        amount = parse_positive_number(text)
        if amount is None:
            bot.send_message(chat_id, "Введите положительное число — сумму в домашней валюте.")
            return
        finish_trip_creation(chat_id, user_id, amount)
        return

    if sess.state == STATE_SET_RATE:
        rate = parse_positive_number(text)
        if rate is None:
            bot.send_message(chat_id, "Введите положительное число.")
            return
        trip_id = db.get_active_trip_id(user_id)
        if not trip_id:
            reset_session(user_id)
            send_main_menu(chat_id)
            return
        if db.update_rate(trip_id, user_id, rate):
            trip = db.get_trip(trip_id, user_id)
            reset_session(user_id)
            bot.send_message(
                chat_id,
                f"✅ Курс обновлён: 1 {trip.dest_currency} = {fmt_amount(rate)} {trip.home_currency}\n\n"
                f"{balance_text(trip)}",
                reply_markup=main_menu_keyboard(),
            )
        return

    bot.send_message(
        chat_id,
        "Используйте меню ниже или отправьте число — это расход в валюте страны пребывания.",
        reply_markup=main_menu_keyboard(),
    )


def main() -> None:
    if not os.getenv("ACCESS_KEY"):
        raise RuntimeError("В .env задайте ACCESS_KEY — ключ api.exchangerate.host.")
    db.init_db()
    print("Бот запущен…")
    bot.infinity_polling()


if __name__ == "__main__":
    main()
