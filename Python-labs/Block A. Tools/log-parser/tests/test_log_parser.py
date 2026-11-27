import io
from pathlib import Path

import pytest

import generate_logs
from log_parser import Report, analyze, extract_request_time, main, open_log, parse_line

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
EXAMPLES = ROOT / "examples"


def analyze_file(name: str) -> Report:
    with open_log(str(FIXTURES / name)) as f:
        return analyze(f)


# --- parse_line ---------------------------------------------------------------

LINE = '10.0.0.1 - bob [20/Nov/2026:10:00:00 +0300] "GET /x HTTP/1.1" 200 612 "-" "curl/8.7.1" 0.123'


def test_parse_combined_with_trailing_time():
    entry = parse_line(LINE)
    assert (entry.ip, entry.status, entry.request_time) == ("10.0.0.1", 200, 0.123)


@pytest.mark.parametrize(
    "rest, expected",
    [
        (" 0.5", 0.5),
        (" 2", 2.0),
        (" 0.5  ", 0.5),
        (" rt=0.250", 0.25),
        (' rt="1.5" uct="-"', 1.5),
        (" request_time=0.75 upstream=1.2.3.4:80", 0.75),
        (' uct="0.001" urt="0.245" rt=0.3', 0.3),  # urt= не путаем с rt=
        (' urt="0.245"', None),
        (" -", None),
        ("", None),
        (" 0.1 0.2", None),  # два числа — неоднозначно, не угадываем
        (" rt=abc", None),
    ],
)
def test_extract_request_time(rest, expected):
    assert extract_request_time(rest) == expected


@pytest.mark.parametrize(
    "line",
    [
        "",
        "garbage",
        '10.0.0.1 - - [bad date "GET / HTTP/1.1" 200 1',
        '10.0.0.1 - - [20/Nov/2026:10:00:00 +0300] "GET / HTTP/1.1" OK 1 "-" "curl"',
        '10.0.0.1 - - [20/Nov/2026:10:00:00 +0300] "GET / HTTP/1.1" 2000 1 "-" "curl"',
        '10.0.0.1 - - [20/Nov/2026:10:00:00 +0300] GET / HTTP/1.1 200 1 "-" "curl"',
    ],
)
def test_malformed_lines_return_none(line):
    assert parse_line(line) is None


def test_parse_strips_crlf():
    assert parse_line(LINE + "\r\n").request_time == 0.123


# --- фикстуры -----------------------------------------------------------------


def test_combined_rt_counts_and_average():
    r = analyze_file("combined_rt.log")
    assert (r.total_lines, r.parsed, r.malformed) == (6, 6, 0)
    assert r.top_ips() == [("10.0.0.1", 3), ("10.0.0.2", 2), ("10.0.0.3", 1)]
    assert r.avg_time == pytest.approx(4.6 / 6)
    assert r.ip_avg_time("10.0.0.1") == pytest.approx(0.2)
    assert r.ip_avg_time("10.0.0.2") == pytest.approx(2.0)
    assert r.ip_avg_time("10.0.0.3") == 0.0  # нулевое время — валидное значение, а не «нет данных»


def test_kv_format():
    r = analyze_file("kv_format.log")
    assert r.time_count == 3
    assert r.avg_time == pytest.approx((0.25 + 0.75 + 1.5) / 3)


def test_log_without_request_time():
    r = analyze_file("no_time.log")
    assert r.parsed == 3 and r.time_count == 0
    assert r.avg_time is None
    assert r.ip_avg_time("10.2.0.1") is None
    assert r.top_ips()[0] == ("10.2.0.1", 2)


def test_common_format_without_referer_and_agent():
    r = analyze_file("common_format.log")
    assert r.parsed == 2 and r.time_count == 1
    assert r.avg_time == pytest.approx(0.4)


def test_tricky_lines():
    """IPv6, экранированные кавычки, запрос "-", бинарный мусор от TLS-сканеров, время "-"."""
    r = analyze_file("tricky.log")
    assert (r.parsed, r.malformed) == (5, 0)
    assert r.ip_counts["2001:db8::1"] == 2
    assert r.time_count == 4  # у последней строки время "-"
    assert r.avg_time == pytest.approx((0.010 + 0.020 + 0.000 + 0.001) / 4)


def test_crlf_line_endings():
    r = analyze_file("crlf.log")
    assert r.parsed == 2 and r.avg_time == pytest.approx(1.0)


def test_malformed_lines_are_counted_and_skipped():
    r = analyze_file("malformed.log")
    assert (r.total_lines, r.parsed, r.malformed) == (5, 1, 4)  # пустая строка не считается
    assert r.top_ips() == [("10.6.0.2", 1)]
    assert r.avg_time == pytest.approx(0.9)


def test_empty_log():
    r = analyze_file("empty.log")
    assert (r.total_lines, r.parsed) == (0, 0)
    assert r.top_ips() == [] and r.avg_time is None


def test_gzip_log():
    r = analyze_file("rotated.log.gz")
    assert r.parsed == 6
    assert sorted(r.ip_counts.values()) == [2, 2, 2]
    assert r.avg_time == pytest.approx(0.25)


def test_top_10_cutoff():
    r = analyze_file("twelve_ips.log")
    top = r.top_ips(10)
    assert len(top) == 10
    assert top[0] == ("172.16.0.12", 12)
    assert top[-1] == ("172.16.0.3", 3)
    assert "172.16.0.2" not in dict(top)


def test_ties_keep_first_seen_order():
    lines = [LINE.replace("10.0.0.1", ip) for ip in ["b", "a", "c", "a", "b", "c"]]
    assert [ip for ip, _ in analyze(lines).top_ips()] == ["b", "a", "c"]


def test_reports_accumulate_across_files():
    report = Report()
    for name in ("combined_rt.log", "rotated.log.gz"):
        with open_log(str(FIXTURES / name)) as f:
            analyze(f, report)
    assert report.parsed == 12
    assert report.avg_time == pytest.approx((4.6 + 1.5) / 12)


# --- сгенерированные логи -----------------------------------------------------


def test_generator_is_deterministic():
    assert generate_logs.generate(300, seed=1) == generate_logs.generate(300, seed=1)
    assert generate_logs.generate(300, seed=1) != generate_logs.generate(300, seed=2)


def test_example_log_matches_generator():
    expected = "\n".join(generate_logs.generate(2000, 42)) + "\n"
    assert (EXAMPLES / "access.log").read_text(encoding="utf-8") == expected


def test_generated_log_parses():
    lines = generate_logs.generate(2000, seed=42)
    r = analyze(lines)
    garbage = sum(1 for line in lines if line.strip() and parse_line(line) is None)
    assert r.malformed == garbage > 0
    assert r.parsed == r.time_count  # в каждой валидной строке есть время
    assert r.parsed + r.malformed == r.total_lines
    assert len(r.top_ips()) == 10
    assert 0.05 < r.avg_time < 1.0


# --- CLI ----------------------------------------------------------------------


def test_cli_output(capsys):
    assert main([str(FIXTURES / "combined_rt.log")]) == 0
    out = capsys.readouterr().out
    assert "Строк: 6, разобрано: 6, пропущено (не формат nginx): 0" in out
    assert "Среднее время ответа: 0.767 с (по 6 из 6 запросов)" in out
    assert "Топ-3 IP" in out
    assert out.index("10.0.0.1") < out.index("10.0.0.2") < out.index("10.0.0.3")


def test_cli_top_n(capsys):
    main([str(FIXTURES / "twelve_ips.log"), "-n", "3"])
    out = capsys.readouterr().out
    assert "Топ-3 IP" in out and "172.16.0.10" in out and "172.16.0.9 " not in out


def test_cli_no_request_time(capsys):
    main([str(FIXTURES / "no_time.log")])
    assert "нет $request_time" in capsys.readouterr().out


def test_cli_empty_log(capsys):
    assert main([str(FIXTURES / "empty.log")]) == 0
    assert "Нет разобранных запросов" in capsys.readouterr().out


def test_cli_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(LINE + "\n"))
    main(["-"])
    assert "0.123" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args, message",
    [
        (["/no/such.log"], "не найден"),
        ([str(FIXTURES)], "каталог"),
        ([str(FIXTURES / "broken.gz")], "не удалось прочитать"),
        ([str(FIXTURES / "empty.log"), "-n", "0"], "--top"),
        ([], "required"),
    ],
)
def test_cli_errors_exit_2(args, message, capsys):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err
