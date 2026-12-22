"""Хранение книг и правила учёта прогресса чтения."""

import sqlite3
from contextlib import closing
from datetime import date


SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id           INTEGER PRIMARY KEY,
    title        TEXT NOT NULL CHECK (length(trim(title)) > 0),
    author       TEXT NOT NULL CHECK (length(trim(author)) > 0),
    total_pages  INTEGER NOT NULL CHECK (total_pages BETWEEN 1 AND 10000),
    current_page INTEGER NOT NULL DEFAULT 0 CHECK (current_page BETWEEN 0 AND total_pages),
    note         TEXT NOT NULL DEFAULT '',
    finished_on  TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS unique_book ON books (norm(title), norm(author));

CREATE TABLE IF NOT EXISTS reading_history (
    id         INTEGER PRIMARY KEY,
    book_id    INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
    old_page   INTEGER NOT NULL,
    new_page   INTEGER NOT NULL,
    old_total  INTEGER NOT NULL,
    new_total  INTEGER NOT NULL,
    changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_history_book ON reading_history(book_id);

CREATE TRIGGER IF NOT EXISTS record_progress
AFTER UPDATE OF current_page, total_pages ON books
WHEN OLD.current_page <> NEW.current_page
  OR OLD.total_pages <> NEW.total_pages
BEGIN
    INSERT INTO reading_history
        (book_id, old_page, new_page, old_total, new_total)
    VALUES
        (NEW.id, OLD.current_page, NEW.current_page,
         OLD.total_pages, NEW.total_pages);
END;

CREATE TABLE IF NOT EXISTS reading_goals (
    year   INTEGER PRIMARY KEY,
    target INTEGER NOT NULL CHECK (target BETWEEN 1 AND 10000)
);
"""

INSERT = """
INSERT INTO books (title, author, total_pages, current_page, note)
VALUES (?, ?, ?, ?, ?)
"""

EXAMPLES = [
    ("Капитанская дочка", "Александр Пушкин", 200, 80, "Продолжить с главы о приступе."),
    ("Белые ночи", "Фёдор Достоевский", 96, 0, ""),
    ("Алые паруса", "Александр Грин", 128, 128, "Перечитать последнюю главу."),
    ("Отцы и дети", "Иван Тургенев", 320, 192, ""),
    ("Обломов", "Иван Гончаров", 480, 0, ""),
    ("Вишнёвый сад", "Антон Чехов", 112, 112, ""),
    ("Мёртвые души", "Николай Гоголь", 400, 100, "Выписать имена героев."),
    ("Война и мир", "Лев Толстой", 1300, 0, ""),
]


def norm(text):
    """Единое представление строки для поиска и проверки совпадений."""
    return " ".join(text.split()).casefold()


def connect(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.row_factory = sqlite3.Row
    db.create_function("norm", 1, norm, deterministic=True)
    return db


def initialize(path, demo=False):
    with closing(connect(path)) as db, db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='books'"
        ).fetchone()
        db.executescript(SCHEMA)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(books)")}
        if "finished_on" not in columns:
            db.execute("BEGIN")
            db.execute("ALTER TABLE books ADD COLUMN finished_on TEXT")
            db.execute("""
                UPDATE books SET finished_on = (
                    SELECT date(changed_at, 'localtime') FROM reading_history
                    WHERE book_id = books.id
                      AND old_page < old_total AND new_page = new_total
                    ORDER BY id DESC LIMIT 1
                ) WHERE current_page = total_pages
            """)
        if demo and not exists:
            db.executemany(INSERT, EXAMPLES)
            today = date.today()
            months = (2, 7) if today.month >= 7 else (1, today.month)
            for book_id, month in zip((3, 6), months):
                day = today.replace(month=month, day=1)
                db.execute("UPDATE books SET finished_on=? WHERE id=?",
                           (day.isoformat(), book_id))


def validate(data):
    if not isinstance(data, dict):
        raise ValueError("Ожидается объект с данными книги.")
    title, author = data.get("title"), data.get("author")
    total, page = data.get("total_pages"), data.get("current_page")
    note = data.get("note", "")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Укажите название книги.")
    if not isinstance(author, str) or not author.strip():
        raise ValueError("Укажите автора.")
    # В Python логические значения тоже считаются экземплярами int.
    if type(total) is not int or not 1 <= total <= 10000:
        raise ValueError("Укажите целый объём от 1 до 10 000 страниц.")
    if type(page) is not int or not 0 <= page <= total:
        raise ValueError(f"Введите целое число страниц от 0 до {total}.")
    if not isinstance(note, str):
        raise ValueError("Заметка должна быть текстом.")
    title = " ".join(title.split())
    author = " ".join(author.split())
    return title, author, total, page, note.strip()


def completion_date(db, data, book_id):
    if data["current_page"] != data["total_pages"]:
        return None
    today = date.today()
    if "finished_on" not in data:
        if book_id is None:
            return today.isoformat()
        old = db.execute(
            "SELECT finished_on FROM books WHERE id=? AND current_page=total_pages",
            (book_id,)
        ).fetchone()
        return old["finished_on"] if old else today.isoformat()

    value = data["finished_on"]
    if value is None or value == "":
        return None
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД.") from None
    if day.isoformat() != value or day.year < 1900 or day > today:
        raise ValueError("Выберите дату с 1 января 1900 года по сегодняшний день.")
    return value


def save_book(db, data, book_id=None):
    values = validate(data)
    with db:
        finished_on = completion_date(db, data, book_id)
        if book_id is None:
            book_id = db.execute(INSERT, values).lastrowid
            if finished_on:
                db.execute("UPDATE books SET finished_on=? WHERE id=?",
                           (finished_on, book_id))
            return book_id
        cursor = db.execute(
            """UPDATE books SET title=?, author=?, total_pages=?,
                                current_page=?, note=?, finished_on=?
               WHERE id=?""", (*values, finished_on, book_id)
        )
        if not cursor.rowcount:
            raise LookupError("Книга не найдена.")
        return book_id


def delete_book(db, book_id):
    with db:
        cursor = db.execute("DELETE FROM books WHERE id=?", (book_id,))
        if not cursor.rowcount:
            raise LookupError("Книга не найдена.")


HISTORY_SQL = """
SELECT old_page, new_page, old_total, new_total,
       strftime('%d.%m.%Y %H:%M:%S', changed_at, 'localtime') AS changed_at
FROM reading_history
WHERE book_id = ?
ORDER BY id DESC
"""


def get_history(db, book_id):
    if not db.execute(
        "SELECT 1 FROM books WHERE id = ?", (book_id,)
    ).fetchone():
        raise LookupError("Книга не найдена.")
    return [dict(row) for row in db.execute(HISTORY_SQL, (book_id,))]


def reading_status(page, total):
    if page == 0:
        return "planned"
    if page == total:
        return "finished"
    return "reading"


def list_books(db, query="", status="all"):
    counts = {"all": 0, "planned": 0, "reading": 0, "finished": 0}
    if status not in counts:
        raise ValueError("Неизвестный статус.")
    books = []
    query = norm(query)
    for row in db.execute("SELECT * FROM books ORDER BY id"):
        page, total = row["current_page"], row["total_pages"]
        state = reading_status(page, total)
        # Сводка учитывает всю полку, в том числе скрытые книги.
        counts["all"] += 1
        counts[state] += 1
        if status != "all" and state != status:
            continue
        if (query not in norm(row["title"])
                and query not in norm(row["author"])):
            continue
        books.append(dict(row, status=state, percent=page * 100 // total))
    return {"books": books, "counts": counts}


def check_year(year):
    if type(year) is not int or not 1900 <= year <= date.today().year:
        raise ValueError("Укажите год с 1900 по текущий включительно.")


def get_stats(db, year):
    check_year(year)
    goal = db.execute(
        "SELECT target FROM reading_goals WHERE year=?", (year,)
    ).fetchone()
    counts = {"all": 0, "planned": 0, "reading": 0, "finished": 0}
    months = [0] * 12
    undated = 0
    sql = "SELECT current_page, total_pages, finished_on FROM books"
    for page, total, finished_on in db.execute(sql):
        state = reading_status(page, total)
        counts["all"] += 1
        counts[state] += 1
        if state != "finished":
            continue
        if finished_on is None:
            undated += 1
            continue
        day = date.fromisoformat(finished_on)
        if day.year == year:
            months[day.month - 1] += 1
    return {"year": year, "target": goal["target"] if goal else 0,
            "counts": counts, "months": months, "undated": undated}


def set_goal(db, year, target):
    check_year(year)
    if type(target) is not int or not 0 <= target <= 10000:
        raise ValueError("Укажите целое число книг от 1 до 10 000 или 0 для снятия цели.")
    with db:
        if target == 0:
            db.execute("DELETE FROM reading_goals WHERE year=?", (year,))
        else:
            db.execute("""INSERT INTO reading_goals (year, target) VALUES (?, ?)
                          ON CONFLICT(year) DO UPDATE SET target=excluded.target""",
                       (year, target))
    return get_stats(db, year)
