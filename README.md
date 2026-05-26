# Currency Travel Bot

Telegram-бот «кошелёк путешественника» на Python ([pyTelegramBotAPI](https://github.com/eternnoir/pyTelegramBotAPI)). Ведёт бюджет поездки в двух валютах: домашней и валюте страны пребывания. Курсы и конвертация — через [api.exchangerate.host](http://api.exchangerate.host/).

## Возможности

- Создание нескольких путешествий и переключение между ними
- Получение курса через API с возможностью ввести свой (обменник)
- Стартовый баланс в обеих валютах при создании поездки
- Учёт расходов: число в чате = сумма в валюте страны пребывания
- Inline-меню и команды `/newtrip`, `/switch`, `/balance`, `/history`, `/setrate`
- Локальное хранение данных в SQLite

## Стек

- Python 3
- pyTelegramBotAPI
- SQLite
- requests, python-dotenv
- api.exchangerate.host (`/convert`)

## Структура проекта

```
currency-travel-bot/
├── bot.py           # логика Telegram-бота
├── current_api.py   # запросы к api.exchangerate.host
├── database.py      # SQLite (путешествия, балансы, расходы)
├── countries.py     # страна → код валюты
├── requirements.txt
├── .env.example
└── README.md
```

## Установка и запуск

1. Клонируйте репозиторий и перейдите в папку проекта.

2. Создайте виртуальное окружение и установите зависимости:

```bash
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

3. Скопируйте `.env.example` в `.env` и заполните переменные:

| Переменная   | Описание                                      |
|--------------|-----------------------------------------------|
| `BOT_TOKEN`  | Токен бота от [@BotFather](https://t.me/BotFather) |
| `ACCESS_KEY` | Ключ [exchangerate.host](https://exchangerate.host/) |

4. Запустите бота:

```bash
python bot.py
```

## Пример использования

1. `/start` — главное меню  
2. `/newtrip` — Россия → Китай → подтвердить курс → ввести стартовую сумму в RUB  
3. Отправить `100` — расход 100 CNY, подтвердить кнопкой «Да»  
4. `/balance` — остаток в CNY и RUB  

## Лицензия

Учебный проект. Свободное использование с указанием авторства.
