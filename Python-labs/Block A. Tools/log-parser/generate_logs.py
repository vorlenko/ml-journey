"""Генератор тестовых access-логов nginx (формат combined + $request_time).

Генерация детерминированная (фиксированный seed), поэтому файлы можно
пересоздать в любой момент и получить те же самые строки:

    python generate_logs.py                 # examples/access.log и access.log.1.gz
    python generate_logs.py -n 5000 --seed 7 -o /tmp/big.log
"""

import argparse
import gzip
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

METHODS = ["GET"] * 8 + ["POST"] * 2 + ["PUT", "DELETE", "HEAD"]
PATHS = ["/", "/index.html", "/api/v1/users", "/api/v1/orders", "/api/v1/orders/42",
         "/static/app.js", "/static/style.css", "/login", "/search?q=nginx+log", "/favicon.ico"]
STATUSES = [200] * 20 + [201, 204, 301, 304, 304, 400, 401, 403, 404, 404, 404, 500, 502, 503]
AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "curl/8.7.1",
    "python-requests/2.32.3",
    "Googlebot/2.1 (+http://www.google.com/bot.html)",
    'Weird "quoted" agent/1.0',  # кавычки внутри — nginx экранирует их как \x22
]
REFERERS = ["-", "-", "https://example.com/", "https://www.google.com/"]
GARBAGE = [
    "",
    "this is not an nginx log line",
    '2026/11/20 10:00:00 [error] 1234#0: *1 open() "/var/www/x" failed (2: No such file or directory)',
    '10.0.0.1 - - [bad date "GET / HTTP/1.1" 200 1',
]


def make_ips(rng: random.Random, count: int) -> List[str]:
    ips = [f"192.168.{rng.randint(0, 3)}.{rng.randint(1, 254)}" for _ in range(count - 3)]
    ips += ["2001:db8::1", "2001:db8:85a3::8a2e:370:7334", "203.0.113.7"]
    return list(dict.fromkeys(ips))  # без дублей, порядок сохраняется


def make_line(rng: random.Random, ip: str, when: datetime) -> str:
    status = rng.choice(STATUSES)
    method = rng.choice(METHODS)
    body = 0 if method == "HEAD" or status in (204, 304) else rng.randint(150, 60000)
    # «тяжёлые» эндпоинты и ошибки 5xx отвечают дольше
    request_time = rng.expovariate(1 / 0.08)
    if status >= 500:
        request_time += rng.uniform(1.0, 5.0)
    agent = rng.choice(AGENTS).replace('"', "\\x22")
    return (
        f'{ip} - - [{when.strftime("%d/%b/%Y:%H:%M:%S %z")}] '
        f'"{method} {rng.choice(PATHS)} HTTP/1.1" {status} {body} '
        f'"{rng.choice(REFERERS)}" "{agent}" {request_time:.3f}'
    )


def generate(lines: int, seed: int, garbage_every: int = 200) -> List[str]:
    rng = random.Random(seed)
    ips = make_ips(rng, 40)
    # распределение Ципфа: несколько IP шлют большую часть запросов, как в реальных логах
    weights = [1 / (rank + 1) for rank in range(len(ips))]
    when = datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone(timedelta(hours=3)))
    out = []
    for i in range(lines):
        if garbage_every and i % garbage_every == garbage_every - 1:
            out.append(rng.choice(GARBAGE))
            continue
        when += timedelta(seconds=rng.randint(0, 5))
        out.append(make_line(rng, rng.choices(ips, weights)[0], when))
    return out


def write(path: Path, lines: List[str]) -> None:
    text = "\n".join(lines) + "\n"
    if path.suffix == ".gz":
        # mtime=0 — чтобы .gz был побайтно одинаковым при каждой генерации
        with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:
            f.write(text.encode("utf-8"))
    else:
        path.write_text(text, encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Генерирует тестовые логи nginx.")
    parser.add_argument("-n", "--lines", type=int, default=2000, help="Число строк (по умолчанию 2000)")
    parser.add_argument("--seed", type=int, default=42, help="Seed генератора (по умолчанию 42)")
    parser.add_argument("-o", "--output", help="Один файл вместо стандартного набора в examples/")
    args = parser.parse_args(argv)

    if args.output:
        write(Path(args.output), generate(args.lines, args.seed))
        print(f"Записан {args.output}")
        return 0

    examples = Path(__file__).resolve().parent / "examples"
    examples.mkdir(exist_ok=True)
    write(examples / "access.log", generate(args.lines, args.seed))
    write(examples / "access.log.1.gz", generate(args.lines // 2, args.seed + 1))
    print(f"Записаны {examples / 'access.log'} и {examples / 'access.log.1.gz'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
