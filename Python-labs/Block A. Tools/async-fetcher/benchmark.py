"""Сравнение скорости: синхронный web-scraper против async_fetcher.

Обе версии решают одну задачу: по каждому URL скачать страницу и найти
10 заголовков. HTML разбирает одна и та же функция extract_articles,
так что разница во времени — это только сетевая часть.

    python benchmark.py                         # локально: 10 сайтов, задержка 0.3 с, 3 повтора
    python benchmark.py --sites 50 --delay 0.2  # больше сайтов -> больше выигрыш
    python benchmark.py --real https://habr.com/ru/articles/ https://news.ycombinator.com/ ...

В локальном режиме robots.txt не проверяется (сервер свой). В режиме --real
обе версии проверяют robots.txt как обычно.
"""

import argparse
import asyncio
import statistics
import time
from typing import Callable, List, Optional, Tuple

import async_fetcher
import web_scraper  # путь к ../web-scraper уже добавлен при импорте async_fetcher
from local_server import LatencyServer

Titles = List[Tuple[str, ...]]  # заголовки по каждому сайту; () — ошибка


def run_sync(urls: List[str], check_robots: bool, timeout: float) -> Titles:
    session = web_scraper.make_session()
    out = []
    for url in urls:
        try:
            articles, _ = web_scraper.scrape(url, timeout=timeout, check_robots=check_robots, session=session)
            out.append(tuple(a.title for a in articles))
        except web_scraper.ScraperError:
            out.append(())
    return out


def run_async(urls: List[str], check_robots: bool, timeout: float, concurrency: int) -> Titles:
    results = asyncio.run(
        async_fetcher.scrape_many(urls, timeout=timeout, concurrency=concurrency, check_robots=check_robots)
    )
    return [tuple(a.title for a in r.articles) if r.error is None else () for r in results]


def measure(fn: Callable[[], Titles], repeats: int) -> Tuple[List[float], Titles]:
    times, titles = [], []
    for _ in range(repeats):
        start = time.perf_counter()
        titles = fn()
        times.append(time.perf_counter() - start)
    return times, titles


def report(urls: List[str], repeats: int, check_robots: bool, timeout: float, concurrency: int,
           expected: Optional[str] = None) -> None:
    print(f"Сайтов: {len(urls)}, повторов: {repeats}, concurrency: {concurrency}")
    if expected:
        print(expected)
    sync_times, sync_titles = measure(lambda: run_sync(urls, check_robots, timeout), repeats)
    async_times, async_titles = measure(lambda: run_async(urls, check_robots, timeout, concurrency), repeats)

    print(f"\n{'версия':<22}{'лучшее, с':>10}{'медиана, с':>12}")
    print(f"{'-' * 20:<22}{'-' * 9:>10}{'-' * 10:>12}")
    for name, times in (("sync  (requests)", sync_times), ("async (aiohttp)", async_times)):
        print(f"{name:<22}{min(times):>10.3f}{statistics.median(times):>12.3f}")
    speedup = statistics.median(sync_times) / statistics.median(async_times)
    print(f"\nУскорение async: ×{speedup:.1f} (по медиане)")

    ok = sum(1 for t in sync_titles if t)
    if sync_titles == async_titles:
        print(f"Результаты совпадают: {ok} из {len(urls)} сайтов, {sum(map(len, sync_titles))} заголовков.")
    else:
        diff = [u for u, a, b in zip(urls, sync_titles, async_titles) if a != b]
        print(f"⚠ Результаты различаются на {len(diff)} сайтах (живые сайты меняются между запросами): {diff}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Сравнение sync (requests) и async (aiohttp) версий.")
    parser.add_argument("--sites", type=int, default=10, help="Число локальных «сайтов» (по умолчанию 10)")
    parser.add_argument("--delay", type=float, default=0.3, help="Задержка ответа локального сервера, с")
    parser.add_argument("--repeats", type=int, default=3, help="Повторов каждого замера (по умолчанию 3)")
    parser.add_argument("-c", "--concurrency", type=int, default=async_fetcher.DEFAULT_CONCURRENCY)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--real", nargs="+", metavar="URL", help="Мерить на настоящих сайтах вместо локального")
    args = parser.parse_args(argv)

    if args.real:
        report(args.real, args.repeats, True, args.timeout, args.concurrency)
        return 0

    with LatencyServer(delay=args.delay) as srv:
        urls = [srv.url(f"/site/{i}") for i in range(1, args.sites + 1)]
        waves = -(-args.sites // args.concurrency)  # округление вверх
        expected = (
            f"Ожидание: sync ≈ {args.sites} × {args.delay} = {args.sites * args.delay:.2f} с, "
            f"async ≈ {waves} × {args.delay} = {waves * args.delay:.2f} с (+ накладные расходы)"
        )
        report(urls, args.repeats, False, args.timeout, args.concurrency, expected)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
