import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "wallet.db"


@dataclass
class Trip:
    id: int
    telegram_id: int
    title: str
    home_country: str
    dest_country: str
    home_currency: str
    dest_currency: str
    rate_home_per_dest: float
    balance_home: float
    balance_dest: float
    created_at: str


@dataclass
class Expense:
    id: int
    trip_id: int
    amount_dest: float
    amount_home: float
    created_at: str


@contextmanager
def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                telegram_id INTEGER PRIMARY KEY,
                active_trip_id INTEGER
            );

            CREATE TABLE IF NOT EXISTS trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                home_country TEXT NOT NULL,
                dest_country TEXT NOT NULL,
                home_currency TEXT NOT NULL,
                dest_currency TEXT NOT NULL,
                rate_home_per_dest REAL NOT NULL,
                balance_home REAL NOT NULL,
                balance_dest REAL NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id INTEGER NOT NULL,
                amount_dest REAL NOT NULL,
                amount_home REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (trip_id) REFERENCES trips(id)
            );
            """
        )


def _row_to_trip(row: sqlite3.Row) -> Trip:
    return Trip(**dict(row))


def ensure_user(telegram_id: int) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (telegram_id, active_trip_id) VALUES (?, NULL)",
            (telegram_id,),
        )


def get_active_trip_id(telegram_id: int) -> int | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT active_trip_id FROM users WHERE telegram_id = ?",
            (telegram_id,),
        ).fetchone()
    if not row or row["active_trip_id"] is None:
        return None
    return int(row["active_trip_id"])


def set_active_trip(telegram_id: int, trip_id: int | None) -> None:
    ensure_user(telegram_id)
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET active_trip_id = ? WHERE telegram_id = ?",
            (trip_id, telegram_id),
        )


def get_trip(trip_id: int, telegram_id: int | None = None) -> Trip | None:
    with _connect() as conn:
        if telegram_id is not None:
            row = conn.execute(
                "SELECT * FROM trips WHERE id = ? AND telegram_id = ?",
                (trip_id, telegram_id),
            ).fetchone()
        else:
            row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
    return _row_to_trip(row) if row else None


def list_trips(telegram_id: int) -> list[Trip]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM trips WHERE telegram_id = ? ORDER BY id DESC",
            (telegram_id,),
        ).fetchall()
    return [_row_to_trip(r) for r in rows]


def create_trip(
    telegram_id: int,
    title: str,
    home_country: str,
    dest_country: str,
    home_currency: str,
    dest_currency: str,
    rate_home_per_dest: float,
    balance_home: float,
    balance_dest: float,
) -> Trip:
    ensure_user(telegram_id)
    created_at = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO trips (
                telegram_id, title, home_country, dest_country,
                home_currency, dest_currency, rate_home_per_dest,
                balance_home, balance_dest, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                telegram_id,
                title,
                home_country,
                dest_country,
                home_currency,
                dest_currency,
                rate_home_per_dest,
                balance_home,
                balance_dest,
                created_at,
            ),
        )
        trip_id = cur.lastrowid
        conn.execute(
            "UPDATE users SET active_trip_id = ? WHERE telegram_id = ?",
            (trip_id, telegram_id),
        )
    trip = get_trip(trip_id)
    assert trip is not None
    return trip


def update_rate(trip_id: int, telegram_id: int, rate_home_per_dest: float) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE trips SET rate_home_per_dest = ?
            WHERE id = ? AND telegram_id = ?
            """,
            (rate_home_per_dest, trip_id, telegram_id),
        )
        return cur.rowcount > 0


def update_balances(
    trip_id: int,
    telegram_id: int,
    balance_home: float,
    balance_dest: float,
) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE trips SET balance_home = ?, balance_dest = ?
            WHERE id = ? AND telegram_id = ?
            """,
            (balance_home, balance_dest, trip_id, telegram_id),
        )
        return cur.rowcount > 0


def add_expense(
    trip_id: int,
    telegram_id: int,
    amount_dest: float,
    amount_home: float,
) -> Expense | None:
    trip = get_trip(trip_id, telegram_id)
    if not trip:
        return None

    new_home = round(trip.balance_home - amount_home, 2)
    new_dest = round(trip.balance_dest - amount_dest, 2)
    if not update_balances(trip_id, telegram_id, new_home, new_dest):
        return None

    created_at = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO expenses (trip_id, amount_dest, amount_home, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (trip_id, amount_dest, amount_home, created_at),
        )
        expense_id = cur.lastrowid

    return Expense(
        id=expense_id,
        trip_id=trip_id,
        amount_dest=amount_dest,
        amount_home=amount_home,
        created_at=created_at,
    )


def list_expenses(trip_id: int, telegram_id: int, limit: int = 20) -> list[Expense]:
    trip = get_trip(trip_id, telegram_id)
    if not trip:
        return []
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT e.* FROM expenses e
            JOIN trips t ON t.id = e.trip_id
            WHERE e.trip_id = ? AND t.telegram_id = ?
            ORDER BY e.id DESC
            LIMIT ?
            """,
            (trip_id, telegram_id, limit),
        ).fetchall()
    return [Expense(**dict(r)) for r in rows]
