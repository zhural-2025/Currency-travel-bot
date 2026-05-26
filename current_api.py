import os

import requests
from dotenv import load_dotenv

load_dotenv()

CONVERT_URL = "http://api.exchangerate.host/convert"


def _access_key() -> str | None:
    return os.getenv("ACCESS_KEY")


def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    """Запрос к api.exchangerate.host/convert."""
    params = {
        "access_key": _access_key(),
        "from": from_currency.upper(),
        "to": to_currency.upper(),
        "amount": amount,
    }
    response = requests.get(CONVERT_URL, params=params, timeout=30)
    response.raise_for_status()
    return response.json()


def convert_amount(amount: float, from_currency: str, to_currency: str) -> tuple[float | None, str | None]:
    """
    Конвертация суммы. Возвращает (результат, текст_ошибки).
    При успехе ошибка — None.
    """
    try:
        data = convert_currency(amount, from_currency, to_currency)
    except requests.RequestException:
        return None, "Не удалось связаться с сервисом курсов. Попробуйте позже."

    if not data.get("success"):
        err = data.get("error") or {}
        if isinstance(err, dict):
            message = err.get("info") or err.get("type") or "Ошибка API курсов валют."
        else:
            message = str(err) or "Ошибка API курсов валют."
        return None, message

    result = data.get("result")
    if result is None:
        return None, "API не вернул результат конвертации."

    return float(result), None


def rate_home_per_dest(home_currency: str, dest_currency: str) -> tuple[float | None, str | None]:
    """Сколько единиц домашней валюты за 1 единицу валюты назначения."""
    return convert_amount(1.0, dest_currency, home_currency)


if __name__ == "__main__":
    print(convert_currency(100, "USD", "EUR"))
