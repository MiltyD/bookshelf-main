"""Локальный HTTP-сервер приложения «Книжная полка»."""

import argparse
import json
import sqlite3
import webbrowser
from contextlib import closing
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import library


ROOT = Path(__file__).resolve().parent
FILES = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/fonts/Lora.ttf": ("fonts/Lora.ttf", "font/ttf"),
    "/fonts/GolosText.ttf": ("fonts/GolosText.ttf", "font/ttf"),
}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, content, mime="application/json"):
        if mime == "application/json":
            content = json.dumps(content, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        charset = "" if mime == "font/ttf" else "; charset=utf-8"
        self.send_header("Content-Type", mime + charset)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def read_data(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Нужны данные в формате JSON.")
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 1_000_000:
            raise ValueError("Недопустимый размер запроса.")
        try:
            return json.loads(self.rfile.read(size).decode("utf-8"))
        except (ValueError, RecursionError):
            raise ValueError("Не удалось прочитать данные запроса.")

    def dispatch(self):
        url = urlsplit(self.path)
        if self.command == "GET" and url.path in FILES:
            name, mime = FILES[url.path]
            self.reply(200, (ROOT / "static" / name).read_bytes(), mime)
            return

        with closing(library.connect(self.server.database)) as db:
            if url.path == "/api/books" and self.command == "GET":
                args = parse_qs(url.query)
                query = args.get("q", [""])[0]
                status = args.get("status", ["all"])[0]
                self.reply(200, library.list_books(db, query, status))
            elif url.path == "/api/books" and self.command == "POST":
                book_id = library.save_book(db, self.read_data())
                self.reply(201, {"id": book_id})
            elif url.path == "/api/books/stats" and self.command == "GET":
                args = parse_qs(url.query, keep_blank_values=True)
                years = args.get("year", [str(date.today().year)])
                year = years[0]
                if len(years) != 1 or len(year) != 4 or not year.isascii() or not year.isdigit():
                    raise ValueError("Укажите год четырьмя цифрами.")
                self.reply(200, library.get_stats(db, int(year)))
            elif url.path == "/api/books/goal" and self.command == "PUT":
                data = self.read_data()
                if not isinstance(data, dict):
                    raise ValueError("Укажите год и число книг.")
                self.reply(200, library.set_goal(db, data.get("year"), data.get("target")))
            elif url.path in ("/api/books/stats", "/api/books/goal"):
                self.reply(405, {"error": "Метод не поддерживается."})
            elif url.path.startswith("/api/books/"):
                suffix = url.path.removeprefix("/api/books/")
                history = suffix.endswith("/history")
                number = suffix.removesuffix("/history")
                if not number.isascii() or not number.isdecimal():
                    raise LookupError("Неверный номер книги.")
                if number.startswith("0") or len(number) > 18:
                    raise LookupError("Неверный номер книги.")
                book_id = int(number)
                if history and self.command == "GET":
                    self.reply(200, library.get_history(db, book_id))
                elif history:
                    self.reply(405, {"error": "История доступна только для чтения."})
                elif self.command == "PUT":
                    library.save_book(db, self.read_data(), book_id)
                    self.reply(200, {"id": book_id})
                elif self.command == "DELETE":
                    library.delete_book(db, book_id)
                    self.reply(200, {"id": book_id})
                else:
                    self.reply(405, {"error": "Метод не поддерживается."})
            else:
                self.reply(404, {"error": "Адрес не найден."})

    def handle_request(self):
        try:
            self.dispatch()
        except ValueError as error:
            self.reply(400, {"error": str(error)})
        except LookupError as error:
            self.reply(404, {"error": str(error)})
        except sqlite3.IntegrityError:
            text = "Книга с таким названием и автором уже есть на полке."
            self.reply(409, {"error": text})
        except sqlite3.Error:
            text = "Не удалось выполнить операцию с базой данных."
            self.reply(500, {"error": text})

    do_GET = handle_request
    do_POST = handle_request
    do_PUT = handle_request
    do_DELETE = handle_request


def main():
    parser = argparse.ArgumentParser(description="Книжная полка")
    parser.add_argument("--demo", action="store_true", help="использовать базу с примерами")
    parser.add_argument("--open", action="store_true", help="открыть страницу в браузере")
    parser.add_argument("--port", type=int, default=8000, help="порт сервера")
    args = parser.parse_args()
    database = ROOT / ("demo.db" if args.demo else "library.db")
    library.initialize(database, args.demo)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.database = database
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Книжная полка ({database.name}) — {url}")
        print("Для остановки нажмите Ctrl+C.")
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
