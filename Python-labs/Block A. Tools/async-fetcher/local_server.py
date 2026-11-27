"""Локальный HTTP-сервер с искусственной задержкой ответа.

Нужен для воспроизводимого сравнения sync и async без интернета, а также
для тестов. Каждая страница /site/<i> — список из 10 статей; задержка
имитирует медленный удалённый сервер.

    with LatencyServer(delay=0.3) as srv:
        srv.url("/site/1")       # http://127.0.0.1:<порт>/site/1
        srv.hits["/robots.txt"]  # сколько раз запросили путь
"""

import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, Optional, Tuple

Route = Tuple[int, str, bytes]  # (статус, Content-Type, тело)


def site_page(site: int, articles: int = 10) -> bytes:
    items = "\n".join(
        f'<article><h2><a href="/site/{site}/post/{i}">Сайт {site}: статья {i}</a></h2></article>'
        for i in range(1, articles + 1)
    )
    return (
        '<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>Сайт</title></head>'
        f'<body><nav><a href="/">Главная страница этого сайта</a></nav><main>\n{items}\n</main></body></html>'
    ).encode("utf-8")


class LatencyServer:
    def __init__(self, delay: float = 0.0, routes: Optional[Dict[str, Route]] = None):
        self.delay = delay
        self.routes: Dict[str, Route] = dict(routes or {})
        self.hits: Counter = Counter()
        self.max_in_flight = 0  # максимум одновременно обрабатываемых запросов
        self._in_flight = 0
        self._lock = threading.Lock()
        self._httpd: Optional[ThreadingHTTPServer] = None

    def url(self, path: str) -> str:
        assert self._httpd, "сервер не запущен"
        return f"http://127.0.0.1:{self._httpd.server_address[1]}{path}"

    def _route(self, path: str) -> Route:
        if path in self.routes:
            return self.routes[path]
        if path.startswith("/site/") and path[len("/site/"):].isdigit():
            return 200, "text/html; charset=utf-8", site_page(int(path[len("/site/"):]))
        return 404, "text/html", b"not found"

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                path = self.path.split("?")[0]
                with server._lock:
                    server.hits[path] += 1
                    server._in_flight += 1
                    server.max_in_flight = max(server.max_in_flight, server._in_flight)
                try:
                    if path.startswith("/redirect/"):
                        self.send_response(302)
                        self.send_header("Location", path[len("/redirect"):])
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    extra = float(path.rsplit("/", 1)[1]) if path.startswith("/slow/") else 0.0
                    time.sleep(server.delay + extra)
                    status, ctype, body = server._route(path)
                    self.send_response(status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # клиент ушёл по таймауту — это нормально
                finally:
                    with server._lock:
                        server._in_flight -= 1

            def log_message(self, *args):
                pass

        return Handler

    def __enter__(self) -> "LatencyServer":
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._httpd.daemon_threads = True
        threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def __exit__(self, *exc) -> None:
        assert self._httpd
        self._httpd.shutdown()
        self._httpd.server_close()
