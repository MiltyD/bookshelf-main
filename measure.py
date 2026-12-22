"""Сравнение времени выборки на временных базах SQLite."""

import platform
import sqlite3
from contextlib import closing
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import library

RUNS = 21


def measure(read):
    expected = read()  # Первый вызов прогревает кеш и не входит в замеры.
    samples = []
    for _ in range(RUNS):
        start = perf_counter_ns()
        result = read()
        elapsed = perf_counter_ns() - start
        if result != expected:
            raise RuntimeError("При повторной выборке результат изменился")
        samples.append(elapsed / 1_000_000)
        del result
    return median(samples), expected


def compare_history(db, book_id):
    def read():
        return library.get_history(db, book_id)

    def plan():
        rows = db.execute("EXPLAIN QUERY PLAN " + library.HISTORY_SQL, (book_id,))
        return " | ".join(row["detail"] for row in rows)

    db.execute("DROP INDEX idx_history_book")
    print("Без индекса:", plan())
    before, changes = measure(read)
    db.execute("CREATE INDEX idx_history_book ON reading_history(book_id)")
    print("С индексом:", plan())
    after, indexed_changes = measure(read)
    if changes != indexed_changes or len(changes) != 5:
        raise RuntimeError("История книги не совпала")
    print(f"История, мс: {before:.4f} без индекса, {after:.4f} с индексом")


def run(db, n):
    books = ((f"Книга {i:05d}", f"Автор {i % 100:02d}", 200, i % 196, "")
             for i in range(n))
    with db:
        db.executemany(library.INSERT, books)
        for _ in range(5):
            db.execute("UPDATE books SET current_page = current_page + 1")
    count = db.execute("SELECT COUNT(*) FROM reading_history").fetchone()[0]
    print(f"\nКниг: {n}, изменений: {count}")
    full, shelf = measure(lambda: library.list_books(db))
    search, found = measure(lambda: library.list_books(db, "автор 07"))
    if len(shelf["books"]) != n or len(found["books"]) != n // 100 or count != 5 * n:
        raise RuntimeError("Неверное количество записей")
    print(f"Вся полка: {full:.3f} мс, поиск: {search:.3f} мс, найдено: {n // 100}")
    compare_history(db, n // 2)


def main():
    print(f"Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, {RUNS} повторов")
    with TemporaryDirectory() as folder:
        for n in (100, 1000, 10000):
            path = Path(folder) / f"data{n}.db"
            library.initialize(path)
            with closing(library.connect(path)) as db:
                run(db, n)


if __name__ == "__main__":
    main()
