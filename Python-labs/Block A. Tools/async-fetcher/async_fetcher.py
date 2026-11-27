"""CLI-утилита: та же задача, что у web-scraper (заголовки статей -> CSV),
но страницы скачиваются конкурентно через asyncio + aiohttp.

Заголовки ищутся той же функцией extract_articles из ../web-scraper:
меняется только сетевая часть, поэтому сравнение скорости честное.

Асинхронность ускоряет работу, когда запросов много: пока один сайт
отвечает, программа уже ждёт следующий. Поэтому утилита принимает
несколько URL сразу:

    python async_fetcher.py https://habr.com/ru/articles/ https://news.ycombinator.com/
    python async_fetcher.py -f urls.txt -c 5
"""

import argparse
import asyncio
import csv
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import aiohttp
from bs4 import UnicodeDammit

# Переиспользуем разбор HTML из синхронной версии (каталог web-scraper рядом)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web-scraper"))
from web_scraper import (  # noqa: E402
    CSV_FIELDS,
    DEFAULT_TIMEOUT,
    USER_AGENT,
    Article,
    ScraperError,
    extract_articles,
)

DEFAULT_CONCURRENCY = 10


@dataclass
class SiteResult:
    url: str
    articles: List[Article] = field(default_factory=list)
    strategy: str = "none"
    error: Optional[str] = None
    elapsed: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.articles)


# --- сеть ---------------------------------------------------------------------


def make_session(timeout: float = DEFAULT_TIMEOUT, concurrency: int = DEFAULT_CONCURRENCY) -> aiohttp.ClientSession:
    return aiohttp.ClientSession(
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
        timeout=aiohttp.ClientTimeout(total=timeout),
        connector=aiohttp.TCPConnector(limit=concurrency),
    )


def _deny_all() -> RobotFileParser:
    parser = RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /"])
    return parser


async def _load_robots(session: aiohttp.ClientSession, origin: str) -> Optional[RobotFileParser]:
    """Скачать robots.txt. None — ограничений нет. Правила те же, что в web-scraper:
    401/403 — запрещено всё, другие ошибки (404, сеть) — разрешено всё."""
    try:
        async with session.get(f"{origin}/robots.txt") as resp:
            if resp.status in (401, 403):
                return _deny_all()
            if resp.status >= 400:
                return None
            text = await resp.text(errors="replace")
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None
    parser = RobotFileParser()
    parser.parse(text.splitlines())
    return parser


class RobotsCache:
    """robots.txt запрашивается один раз на сайт, даже если к нему идут
    несколько задач одновременно: все они ждут один и тот же Future."""

    def __init__(self, session: aiohttp.ClientSession):
        self._session = session
        self._tasks: Dict[str, "asyncio.Task[Optional[RobotFileParser]]"] = {}

    async def allowed(self, url: str) -> bool:
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._tasks:
            self._tasks[origin] = asyncio.ensure_future(_load_robots(self._session, origin))
        parser = await self._tasks[origin]
        return parser is None or parser.can_fetch(USER_AGENT, url)


def _decode(body: bytes, charset: Optional[str]) -> str:
    if charset:
        try:
            return body.decode(charset, errors="replace")
        except LookupError:  # сервер прислал несуществующую кодировку
            pass
    # Нет charset в заголовке: кодировку определяет UnicodeDammit (по <meta>, BOM или угадывая)
    return UnicodeDammit(body, is_html=True).unicode_markup or ""


async def fetch_html(session: aiohttp.ClientSession, url: str) -> Tuple[str, str]:
    """Скачать страницу. Вернуть (html, итоговый URL после редиректов)."""
    try:
        async with session.get(url) as resp:
            if resp.status >= 400:
                raise ScraperError(f"HTTP {resp.status} {resp.reason}: {url}")
            content_type = resp.headers.get("Content-Type", "")
            if content_type and "html" not in content_type:
                raise ScraperError(f"Это не HTML-страница ({content_type}): {url}")
            body = await resp.read()
            return _decode(body, resp.charset), str(resp.url)
    except asyncio.TimeoutError:
        raise ScraperError(f"Сайт не ответил за {session.timeout.total} с: {url}")
    except aiohttp.ClientConnectorError:
        raise ScraperError(f"Не удалось подключиться: {url}")
    except aiohttp.ClientError as exc:
        raise ScraperError(f"Ошибка запроса: {exc}")


async def scrape_one(
    session: aiohttp.ClientSession,
    url: str,
    limit: int,
    selector: Optional[str],
    robots: Optional[RobotsCache],
    semaphore: asyncio.Semaphore,
) -> SiteResult:
    """Скачать один сайт. Ошибка не роняет остальные задачи, а записывается в результат."""
    async with semaphore:
        start = time.perf_counter()
        result = SiteResult(url)
        try:
            if robots and not await robots.allowed(url):
                raise ScraperError(f"robots.txt запрещает скачивать эту страницу: {url}")
            html, final_url = await fetch_html(session, url)
            # Разбор HTML — работа процессора, а не сети. В отдельном потоке он
            # не блокирует цикл событий, и другие загрузки идут дальше.
            result.articles, result.strategy = await asyncio.to_thread(
                extract_articles, html, final_url, limit, selector
            )
        except ScraperError as exc:
            result.error = str(exc)
        result.elapsed = time.perf_counter() - start
        return result


async def scrape_many(
    urls: List[str],
    limit: int = 10,
    selector: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT,
    concurrency: int = DEFAULT_CONCURRENCY,
    check_robots: bool = True,
) -> List[SiteResult]:
    """Скачать все URL конкурентно (не больше `concurrency` одновременно).
    Результаты возвращаются в том же порядке, что и urls."""
    semaphore = asyncio.Semaphore(concurrency)
    async with make_session(timeout, concurrency) as session:
        robots = RobotsCache(session) if check_robots else None
        tasks = [scrape_one(session, url, limit, selector, robots, semaphore) for url in urls]
        return list(await asyncio.gather(*tasks))


# --- CSV ----------------------------------------------------------------------


def save_csv(results: List[SiteResult], path: str) -> int:
    """Сохранить заголовки всех сайтов в один CSV (колонки как в web-scraper).
    Вернуть число записанных строк."""
    scraped_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for result in results:
            for rank, a in enumerate(result.articles, 1):
                writer.writerow(
                    {"rank": rank, "title": a.title, "url": a.url, "source": result.url, "scraped_at": scraped_at}
                )
                rows += 1
    return rows


# --- CLI ----------------------------------------------------------------------


def read_url_file(path: str) -> List[str]:
    """Один URL на строку; пустые строки и комментарии (#) пропускаются."""
    with open(path, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip() and not line.lstrip().startswith("#")]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="async_fetcher",
        description="Конкурентно скачивает заголовки статей с нескольких сайтов (asyncio + aiohttp) в CSV.",
    )
    parser.add_argument("urls", nargs="*", help="Адреса страниц (http или https)")
    parser.add_argument("-f", "--file", help="Файл со списком URL, по одному на строку")
    parser.add_argument("-n", "--limit", type=int, default=10, help="Заголовков с каждого сайта (по умолчанию 10)")
    parser.add_argument("-o", "--output", default="titles.csv", help="CSV-файл (по умолчанию titles.csv)")
    parser.add_argument("-s", "--selector", help="CSS-селектор заголовков (для всех сайтов)")
    parser.add_argument("-c", "--concurrency", type=int, default=DEFAULT_CONCURRENCY,
                        help=f"Сколько сайтов качать одновременно (по умолчанию {DEFAULT_CONCURRENCY})")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="Таймаут запроса, с")
    parser.add_argument("-q", "--quiet", action="store_true", help="Не печатать сами заголовки, только сводку")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    urls = list(args.urls)
    if args.file:
        try:
            urls += read_url_file(args.file)
        except OSError as exc:
            parser.error(f"Не удалось прочитать {args.file}: {exc.strerror}")
    urls = list(dict.fromkeys(urls))  # без повторов, порядок сохраняется
    if not urls:
        parser.error("Укажите хотя бы один URL (аргументом или через -f)")
    for url in urls:
        parts = urlparse(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            parser.error(f"Нужен полный адрес с http:// или https://, получено: {url}")
    if args.limit < 1:
        parser.error("--limit должен быть >= 1")
    if args.concurrency < 1:
        parser.error("--concurrency должен быть >= 1")

    start = time.perf_counter()
    results = asyncio.run(scrape_many(urls, args.limit, args.selector, args.timeout, args.concurrency))
    total = time.perf_counter() - start

    for r in results:
        if r.error:
            print(f"✗ {r.url} — {r.error}", file=sys.stderr)
        elif not r.articles:
            print(f"✗ {r.url} — заголовки не найдены, попробуйте --selector", file=sys.stderr)
        else:
            print(f"✓ {r.url} — {len(r.articles)} заголовков за {r.elapsed:.2f} с (стратегия: {r.strategy})")
            if not args.quiet:
                for rank, a in enumerate(r.articles, 1):
                    print(f"   {rank:>2}. {a.title}")

    ok = [r for r in results if r.ok]
    if not ok:
        print("\nНи с одного сайта не удалось получить заголовки.", file=sys.stderr)
        return 1
    rows = save_csv(ok, args.output)
    print(
        f"\nСайтов: {len(ok)} из {len(results)}, заголовков: {rows}, сохранено в {args.output}. "
        f"Общее время: {total:.2f} с (сумма по сайтам: {sum(r.elapsed for r in results):.2f} с)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
