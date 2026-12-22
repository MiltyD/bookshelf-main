"""Проверки на временных файлах SQLite. Пользовательская база не открывается."""

import json
import sqlite3
import tempfile
import threading
import unittest
from datetime import date, timedelta
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode

import library
import server


BOOK = dict(title="Капитанская дочка", author="Александр Пушкин",
            total_pages=200, current_page=80, note="Глава VII")


class LibraryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.db"
        library.initialize(self.path)
        self.db = library.connect(self.path)
        self.addCleanup(self.db.close)

    def test_empty_and_demo(self):
        self.assertEqual(library.list_books(self.db)["books"], [])
        path = self.path.with_name("example.db")
        library.initialize(path, demo=True)
        db = library.connect(path)
        self.addCleanup(db.close)
        data = library.list_books(db)
        self.assertEqual(data["counts"], dict(all=8, planned=3, reading=3, finished=2))
        demo_stats = library.get_stats(db, date.today().year)
        self.assertEqual(sum(demo_stats["months"]), 2)
        first = data["books"][0]
        self.assertEqual((first["title"], first["author"]), (BOOK["title"], BOOK["author"]))
        self.assertEqual((first["current_page"], first["total_pages"], first["percent"]),
                         (80, 200, 40))
        for book in data["books"]:
            library.delete_book(db, book["id"])
        library.initialize(path, demo=True)
        self.assertEqual(library.list_books(db)["books"], [])

    def test_add_and_reopen(self):
        book_id = library.save_book(self.db, BOOK)
        other = library.connect(self.path)
        self.addCleanup(other.close)
        self.assertEqual(library.list_books(other)["books"], [
            dict(BOOK, id=book_id, status="reading", percent=40, finished_on=None)
        ])

    def test_edit_and_status(self):
        book_id = library.save_book(self.db, BOOK)
        for page, status, percent in [(0, "planned", 0), (1, "reading", 0),
                                      (199, "reading", 99), (200, "finished", 100)]:
            data = dict(BOOK, title="Другое название", current_page=page, note="Изменено")
            library.save_book(self.db, data, book_id)
            finished_on = date.today().isoformat() if status == "finished" else None
            self.assertEqual(library.list_books(self.db)["books"], [
                dict(data, id=book_id, status=status, percent=percent, finished_on=finished_on)
            ])

    def test_allowed_limits(self):
        for total in (1, 10000):
            entry = dict(BOOK, title=str(total), total_pages=total, current_page=total)
            library.save_book(self.db, entry)
        self.assertEqual(library.list_books(self.db)["counts"]["finished"], 2)

    def test_invalid_numbers(self):
        for key, values in [
            ("total_pages", [0, -1, 10001, 200.5, True, "200", None]),
            ("current_page", [-1, 201, 30.5, False, "80", None]),
        ]:
            for value in values:
                with self.subTest(field=key, value=value), self.assertRaises(ValueError):
                    library.save_book(self.db, {**BOOK, key: value})
        self.assertEqual(library.list_books(self.db)["books"], [])

    def test_invalid_text(self):
        for changes in ({"title": "   "}, {"author": ""}, {"note": 17}, {"title": None}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                library.save_book(self.db, {**BOOK, **changes})

    def test_normalized_duplicate(self):
        library.save_book(self.db, BOOK)
        duplicate = dict(BOOK, title="  КАПИТАНСКАЯ   дочка ", author="александр ПУШКИН ")
        with self.assertRaises(sqlite3.IntegrityError):
            library.save_book(self.db, duplicate)
        library.save_book(self.db, dict(duplicate, author="Другой автор"))
        self.assertEqual(library.list_books(self.db)["counts"]["all"], 2)

    def test_duplicate_edit_preserves_data(self):
        library.save_book(self.db, BOOK)
        book_id = library.save_book(self.db, dict(BOOK, title="Дубровский"))
        before = library.list_books(self.db)
        with self.assertRaises(sqlite3.IntegrityError):
            library.save_book(self.db, BOOK, book_id)
        self.assertEqual(library.list_books(self.db), before)

    def test_search_filter_and_counts(self):
        library.save_book(self.db, BOOK)
        library.save_book(self.db, dict(BOOK, title="Дубровский", current_page=0))
        all_books = library.list_books(self.db)
        self.assertEqual(library.list_books(self.db, "ПУшКИн"), all_books)
        found = library.list_books(self.db, " пУшкин  ", "reading")
        self.assertEqual(found["books"], [all_books["books"][0]])
        self.assertEqual(found["counts"], dict(all=2, planned=1, reading=1, finished=0))
        self.assertEqual(library.list_books(self.db, "кАЯ    ДОЧКА"), found)
        self.assertEqual(library.list_books(self.db, "дочка", "planned")["books"], [])
        with self.assertRaises(ValueError):
            library.list_books(self.db, status="unknown")

    def test_delete_and_missing_id(self):
        book_id = library.save_book(self.db, BOOK)
        library.delete_book(self.db, book_id)
        self.assertEqual(library.list_books(self.db)["books"], [])
        with self.assertRaises(LookupError):
            library.delete_book(self.db, book_id)
        with self.assertRaises(LookupError):
            library.save_book(self.db, BOOK, book_id)

    def test_history_order_and_correction(self):
        book_id = library.save_book(self.db, BOOK)
        self.assertEqual(library.get_history(self.db, book_id), [])
        for page in [125, 120, 200]:
            library.save_book(self.db, dict(BOOK, current_page=page), book_id)
        changes = library.get_history(self.db, book_id)
        self.assertEqual([(r["old_page"], r["new_page"]) for r in changes],
                         [(120, 200), (125, 120), (80, 125)])
        self.assertTrue(all(r["changed_at"] for r in changes))

    def test_history_note_and_volume(self):
        book_id = library.save_book(self.db, BOOK)
        library.save_book(self.db, BOOK, book_id)
        library.save_book(self.db, dict(BOOK, note="Глава VIII"), book_id)
        self.assertEqual(library.get_history(self.db, book_id), [])
        library.save_book(self.db, dict(BOOK, total_pages=210), book_id)
        change, = library.get_history(self.db, book_id)
        self.assertEqual((change["old_total"], change["new_total"]), (200, 210))

    def test_history_on_failed_edit(self):
        book_id = library.save_book(self.db, BOOK)
        library.save_book(self.db, dict(BOOK, title="Дубровский"))
        with self.assertRaises(sqlite3.IntegrityError):
            data = dict(BOOK, title="Дубровский", current_page=100)
            library.save_book(self.db, data, book_id)
        with self.assertRaises(ValueError):
            library.save_book(self.db, dict(BOOK, current_page=201), book_id)
        self.assertEqual(library.get_history(self.db, book_id), [])
        self.assertEqual(library.list_books(self.db)["books"][0]["current_page"], 80)

    def test_history_isolation_and_delete(self):
        first = library.save_book(self.db, BOOK)
        second = library.save_book(self.db, dict(BOOK, title="Метель"))
        library.save_book(self.db, dict(BOOK, current_page=125), first)
        self.assertEqual(library.get_history(self.db, second), [])
        library.delete_book(self.db, first)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM reading_history").fetchone()[0], 0)
        with self.assertRaises(LookupError):
            library.get_history(self.db, first)

    def test_upgrade_existing_database(self):
        book_id = library.save_book(self.db, BOOK)
        self.db.executescript("DROP TRIGGER record_progress; DROP TABLE reading_history;")
        library.initialize(self.path)
        self.assertEqual(library.list_books(self.db)["books"][0]["current_page"], 80)
        self.assertEqual(library.get_history(self.db, book_id), [])
        library.save_book(self.db, dict(BOOK, current_page=125), book_id)
        library.initialize(self.path)
        self.assertEqual(len(library.get_history(self.db, book_id)), 1)

    def test_goal_per_year(self):
        self.assertEqual(library.get_stats(self.db, 2000)["target"], 0)
        library.set_goal(self.db, 2000, 1)
        library.set_goal(self.db, 2001, 10000)
        library.set_goal(self.db, 2000, 12)
        other = library.connect(self.path)
        self.addCleanup(other.close)
        self.assertEqual(library.get_stats(other, 2000)["target"], 12)
        library.set_goal(other, 2000, 0)
        self.assertEqual(library.get_stats(self.db, 2000)["target"], 0)
        self.assertEqual(library.get_stats(self.db, 2001)["target"], 10000)

    def test_goal_limits(self):
        library.set_goal(self.db, 1900, 10)
        for year in (1899, date.today().year + 1, True, 2000.0, "2000", None):
            with self.subTest(year=year), self.assertRaises(ValueError):
                library.set_goal(self.db, year, 12)
            with self.assertRaises(ValueError):
                library.get_stats(self.db, year)
        for target in (-1, 10001, False, 2.5, "12", None):
            with self.subTest(target=target), self.assertRaises(ValueError):
                library.set_goal(self.db, 1900, target)
        self.assertEqual(library.get_stats(self.db, 1900)["target"], 10)

    def test_monthly_totals(self):
        library.save_book(self.db, BOOK)
        library.save_book(self.db, dict(BOOK, title="Метель", current_page=0))
        dates = ["1999-12-31", "2000-01-01", "2000-02-29", "2000-02-10",
                 "2000-12-31", "2001-01-01", None, ""]
        for i, day in enumerate(dates):
            book = dict(BOOK, title=str(i), current_page=200, finished_on=day)
            library.save_book(self.db, book)
        stats = library.get_stats(self.db, 2000)
        self.assertEqual(stats["months"], [1, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(stats["counts"], dict(all=10, planned=1, reading=1, finished=8))
        self.assertEqual(stats["undated"], 2)

    def test_invalid_completion_date(self):
        future = (date.today() + timedelta(days=2)).isoformat()
        book = dict(BOOK, current_page=200, finished_on="1900-01-01")
        key = library.save_book(self.db, book)
        for day in ("1899-12-31", "2001-02-29", "20000101", "01.01.2000", future, True, 0):
            with self.subTest(day=day), self.assertRaises(ValueError):
                library.save_book(self.db, dict(book, finished_on=day), key)
        self.assertEqual(library.list_books(self.db)["books"][0]["finished_on"], "1900-01-01")

    def test_automatic_completion_date(self):
        done = dict(BOOK, current_page=200)
        key = library.save_book(self.db, done)
        self.assertEqual(library.list_books(self.db)["books"][0]["finished_on"],
                         date.today().isoformat())
        library.save_book(self.db, dict(BOOK, finished_on="2000-01-01"), key)
        self.assertIsNone(library.list_books(self.db)["books"][0]["finished_on"])
        library.save_book(self.db, done, key)
        self.assertEqual(sum(library.get_stats(self.db, date.today().year)["months"]), 1)

    def test_completion_correction(self):
        done = dict(BOOK, current_page=200)
        key = library.save_book(self.db, dict(done, finished_on="2000-06-05"))
        library.save_book(self.db, dict(done, note="Исправлено"), key)
        self.assertEqual(library.get_stats(self.db, 2000)["months"][5], 1)
        library.save_book(self.db, dict(done, finished_on="2001-02-03"), key)
        self.assertEqual(sum(library.get_stats(self.db, 2000)["months"]), 0)
        self.assertEqual(library.get_history(self.db, key), [])
        library.save_book(self.db, BOOK, key)
        self.assertEqual(sum(library.get_stats(self.db, 2001)["months"]), 0)
        library.save_book(self.db, dict(done, finished_on="2001-02-03"), key)
        self.assertEqual(sum(library.get_stats(self.db, 2001)["months"]), 1)
        library.delete_book(self.db, key)
        self.assertEqual(sum(library.get_stats(self.db, 2001)["months"]), 0)

    def test_upgrade_completion_dates(self):
        path = self.path.with_name("old.db")
        db = library.connect(path)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE books (id INTEGER PRIMARY KEY, title, author, total_pages,
                                current_page, note);
            CREATE TABLE reading_history (id INTEGER PRIMARY KEY, book_id, old_page,
                                          new_page, old_total, new_total, changed_at);
            INSERT INTO books VALUES (1, 'Метель', 'Пушкин', 30, 30, ''),
                                     (2, 'Дубровский', 'Пушкин', 120, 120, '');
            INSERT INTO reading_history VALUES
                (1, 1, 20, 30, 30, 30, '2000-01-10 12:00:00'),
                (2, 1, 30, 29, 30, 30, '2000-02-01 12:00:00'),
                (3, 1, 29, 30, 30, 30, datetime('2000-02-02 01:00:00', 'utc'));
        """)
        library.initialize(path)
        first, second = library.list_books(db)["books"]
        self.assertEqual(first["finished_on"], "2000-02-02")
        self.assertIsNone(second["finished_on"])
        library.save_book(db, dict(first, finished_on=None), 1)
        library.initialize(path)
        self.assertEqual(library.get_stats(db, 2000)["undated"], 2)
        self.assertEqual(len(library.get_history(db, 1)), 3)

    def start_server(self):
        class QuietHandler(server.Handler):
            def log_message(self, *args):
                pass

        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        httpd.database = self.path
        self.addCleanup(httpd.server_close)
        thread = threading.Thread(target=httpd.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(httpd.shutdown)

        def call(method, suffix, code, data=None):
            connection = HTTPConnection("127.0.0.1", httpd.server_port, timeout=5)
            self.addCleanup(connection.close)
            body = json.dumps(data).encode() if data is not None else None
            connection.request(method, "/api/books" + suffix, body,
                               {"Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(response.status, code)
            return json.loads(response.read())

        return call

    def test_stats_api(self):
        call = self.start_server()
        empty = call("GET", "/stats", 200)
        self.assertEqual(empty["year"], date.today().year)
        self.assertEqual(empty["months"], [0] * 12)
        call("POST", "", 201, dict(BOOK, current_page=200, finished_on="2000-05-03"))
        stats = call("PUT", "/goal", 200, {"year": 2000, "target": 20})
        self.assertEqual(stats["target"], 20)
        self.assertEqual(stats["months"][4], 1)
        self.assertEqual(call("GET", "/stats?year=2000", 200), stats)
        for year in ("abc", "", "2000&year=2001"):
            call("GET", "/stats?year=" + year, 400)
        call("PUT", "/stats", 405)
        call("GET", "/goal", 405)
        call("PUT", "/goal", 400, {"year": 2000, "target": True})
        call("PUT", "/goal", 400, {"year": 2000})
        self.assertEqual(call("GET", "/stats?year=2000", 200), stats)

    def test_http_api(self):
        call = self.start_server()
        call("POST", "", 400, dict(BOOK, current_page=201))
        for suffix in ["/", "/-1", "/0", "/01", "/abc", "/1/2", "/1234567890123456789"]:
            call("DELETE", suffix, 404)
        record = call("POST", "", 201, BOOK)
        suffix = "/" + str(record["id"])
        self.assertEqual(call("GET", suffix + "/history", 200), [])
        for method in ["PUT", "DELETE", "POST"]:
            call(method, suffix + "/history", 405)
        call("DELETE", suffix + "/history/history", 404)
        call("POST", "", 409, BOOK)
        call("PUT", suffix, 200, dict(BOOK, current_page=200))
        change, = call("GET", suffix + "/history", 200)
        self.assertEqual((change["old_page"], change["new_page"]), (80, 200))
        query = urlencode({"q": "ПУШКИН", "status": "finished"})
        self.assertEqual(call("GET", "?" + query, 200)["books"][0]["percent"], 100)
        call("DELETE", suffix, 200)
        call("GET", suffix + "/history", 404)
        call("DELETE", suffix, 404)
        self.assertEqual(call("GET", "", 200)["books"], [])


if __name__ == "__main__":
    unittest.main()
