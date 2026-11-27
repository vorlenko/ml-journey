"""CLI-утилита: парсит access-лог nginx, считает топ-10 IP по числу запросов
и среднее время ответа.

Поддерживаемый формат — стандартный nginx `combined`:

    $remote_addr - $remote_user [$time_local] "$request" $status $body_bytes_sent
    "$http_referer" "$http_user_agent"

В стандартном `combined` нет времени ответа, его добавляют в log_format сами.
Утилита понимает два распространённых варианта:

    ... "$http_user_agent" $request_time           -> ... "curl/8.0" 0.123
    ... "$http_user_agent" rt=$request_time ...    -> ... "curl/8.0" rt=0.123 uct="0.001"

Также принимается `request_time=0.123`. Строки без времени ответа учитываются
в топе IP, но не в среднем. Строки, не похожие на лог nginx, пропускаются и
подсчитываются отдельно.

Только стандартная библиотека: re + collections.Counter.
"""

import argparse
import gzip
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import IO, Dict, Iterable, List, Optional, Tuple

# Строка в кавычках; nginx экранирует кавычки внутри значения, учитываем и \"
_QUOTED = r'"(?:[^"\\]|\\.)*"'

LINE_RE = re.compile(
    r"^(?P<ip>\S+) \S+ \S+ "
    r"\[(?P<time>[^\]]+)\] "
    r'"(?P<request>(?:[^"\\]|\\.)*)" '
    r"(?P<status>\d{3}) "
    r"(?P<bytes>\d+|-)"
    rf"(?: {_QUOTED} {_QUOTED})?"  # referer и user-agent (в формате common их нет)
    r"(?P<rest>.*)$"
)

# Время ответа в «хвосте» строки: rt=0.123 / request_time=0.123 или просто число в конце
KV_TIME_RE = re.compile(r"(?:^|\s)(?:rt|request_time)=\"?(\d+(?:\.\d+)?)\"?(?=\s|$)")
TRAILING_TIME_RE = re.compile(r"^\s+(\d+(?:\.\d+)?)\s*$")


@dataclass
class LogEntry:
    ip: str
    status: int
    request_time: Optional[float]


@dataclass
class Report:
    total_lines: int = 0
    parsed: int = 0
    malformed: int = 0
    ip_counts: Counter = field(default_factory=Counter)
    time_sum: float = 0.0
    time_count: int = 0
    ip_time_sum: Dict[str, float] = field(default_factory=dict)
    ip_time_count: Counter = field(default_factory=Counter)

    def add(self, entry: LogEntry) -> None:
        self.parsed += 1
        self.ip_counts[entry.ip] += 1
        if entry.request_time is not None:
            self.time_sum += entry.request_time
            self.time_count += 1
            self.ip_time_sum[entry.ip] = self.ip_time_sum.get(entry.ip, 0.0) + entry.request_time
            self.ip_time_count[entry.ip] += 1

    @property
    def avg_time(self) -> Optional[float]:
        return self.time_sum / self.time_count if self.time_count else None

    def ip_avg_time(self, ip: str) -> Optional[float]:
        n = self.ip_time_count[ip]
        return self.ip_time_sum[ip] / n if n else None

    def top_ips(self, n: int = 10) -> List[Tuple[str, int]]:
        return self.ip_counts.most_common(n)


def extract_request_time(rest: str) -> Optional[float]:
    """Найти время ответа в части строки после user-agent."""
    match = KV_TIME_RE.search(rest) or TRAILING_TIME_RE.match(rest)
    return float(match.group(1)) if match else None


def parse_line(line: str) -> Optional[LogEntry]:
    """Разобрать одну строку лога; None, если строка не в формате nginx."""
    match = LINE_RE.match(line.rstrip("\r\n"))
    if not match:
        return None
    return LogEntry(
        ip=match.group("ip"),
        status=int(match.group("status")),
        request_time=extract_request_time(match.group("rest")),
    )


def analyze(lines: Iterable[str], report: Optional[Report] = None) -> Report:
    report = report or Report()
    for line in lines:
        if not line.strip():
            continue  # пустые строки не считаем ни строками, ни ошибками
        report.total_lines += 1
        entry = parse_line(line)
        if entry is None:
            report.malformed += 1
        else:
            report.add(entry)
    return report


def open_log(path: str) -> IO[str]:
    """Открыть лог: '-' — stdin, *.gz — сжатый (ротированные логи nginx)."""
    if path == "-":
        return sys.stdin
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def format_report(report: Report, top: int = 10) -> str:
    out = [
        f"Строк: {report.total_lines}, разобрано: {report.parsed}, пропущено (не формат nginx): {report.malformed}",
    ]
    if report.avg_time is None:
        out.append("Среднее время ответа: — (в логе нет $request_time)")
    else:
        out.append(
            f"Среднее время ответа: {report.avg_time:.3f} с "
            f"(по {report.time_count} из {report.parsed} запросов)"
        )

    top_ips = report.top_ips(top)
    if not top_ips:
        out.append("\nНет разобранных запросов.")
        return "\n".join(out)

    out.append(f"\nТоп-{len(top_ips)} IP по числу запросов:")
    rows = []
    for rank, (ip, count) in enumerate(top_ips, 1):
        avg = report.ip_avg_time(ip)
        rows.append([
            str(rank),
            ip,
            str(count),
            f"{count / report.parsed:.1%}",
            "—" if avg is None else f"{avg:.3f}",
        ])
    headers = ["#", "ip", "requests", "share", "avg_time, s"]
    widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(headers)]
    left = {1}

    def line(cells: List[str]) -> str:
        return "  ".join(c.ljust(w) if i in left else c.rjust(w) for i, (c, w) in enumerate(zip(cells, widths)))

    out.append(line(headers))
    out.append(line(["-" * w for w in widths]))
    out.extend(line(r) for r in rows)
    return "\n".join(out)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="log_parser",
        description="Топ IP по числу запросов и среднее время ответа по access-логу nginx.",
    )
    parser.add_argument("files", nargs="+", help="Файлы логов (*.gz поддерживается, '-' — stdin)")
    parser.add_argument("-n", "--top", type=int, default=10, help="Сколько IP показать (по умолчанию 10)")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.top < 1:
        parser.error("--top должен быть >= 1")

    report = Report()
    for path in args.files:
        try:
            with open_log(path) as f:
                analyze(f, report)
        except FileNotFoundError:
            parser.error(f"Файл не найден: {path}")
        except IsADirectoryError:
            parser.error(f"Это каталог, а не файл: {path}")
        except (OSError, EOFError) as exc:  # например, битый .gz
            parser.error(f"{path}: не удалось прочитать ({exc})")

    print(format_report(report, args.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
