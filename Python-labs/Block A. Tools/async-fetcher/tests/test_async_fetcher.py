import asyncio
import csv
import time

import pytest

import async_fetcher
import benchmark
import web_scraper
from async_fetcher import SiteResult, main, read_url_file, save_csv, scrape_many
from local_server import LatencyServer, site_page
from web_scraper import Article

HTML = "text/html; charset=utf-8"


def run(urls, **kwargs):
    kwargs.setdefault("check_robots", False)
    return asyncio.run(scrape_many(urls, **kwargs))


@pytest.fixture
def srv():
    with LatencyServer() as server:
        yield server


# --- основная работа ----------------------------------------------------------


def test_scrapes_several_sites(srv):
    results = run([srv.url(f"/site/{i}") for i in (1, 2, 3)])
    assert all(r.ok for r in results)
    assert [r.articles[0].title for r in results] == ["Сайт 1: статья 1", "Сайт 2: статья 1", "Сайт 3: статья 1"]
    assert results[0].articles[0].url == srv.url("/site/1/post/1")
    assert {r.strategy for r in results} == {"article"}
    assert all(len(r.articles) == 10 for r in results)


def test_results_keep_input_order_even_if_first_is_slowest(srv):
    srv.routes["/slow/0.3"] = (200, HTML, site_page(99))
    results = run([srv.url("/slow/0.3"), srv.url("/site/1")])
    assert results[0].articles[0].title == "Сайт 99: статья 1"
    assert results[0].elapsed > results[1].elapsed


def test_limit_and_selector(srv):
    [r] = run([srv.url("/site/1")], limit=3, selector="h2 a")
    assert r.strategy == "selector" and len(r.articles) == 3


def test_same_result_as_sync_version(srv):
    urls = [srv.url(f"/site/{i}") for i in range(1, 4)]
    async_results = run(urls)
    for url, r in zip(urls, async_results):
        sync_articles, sync_strategy = web_scraper.scrape(url, check_robots=False)
        assert r.articles == sync_articles and r.strategy == sync_strategy


# --- конкурентность -----------------------------------------------------------


def test_requests_run_concurrently():
    with LatencyServer(delay=0.3) as srv:
        start = time.perf_counter()
        results = run([srv.url(f"/site/{i}") for i in range(10)])
        elapsed = time.perf_counter() - start
    assert all(r.ok for r in results)
    assert srv.max_in_flight == 10
    assert elapsed < 1.5  # последовательно было бы 10 × 0.3 = 3 с


def test_concurrency_limit_is_respected():
    with LatencyServer(delay=0.1) as srv:
        start = time.perf_counter()
        run([srv.url(f"/site/{i}") for i in range(6)], concurrency=2)
        elapsed = time.perf_counter() - start
    assert srv.max_in_flight <= 2
    assert elapsed >= 0.3  # 3 волны по 0.1 с


def test_html_parsing_does_not_block_event_loop(monkeypatch, srv):
    """Пока один поток медленно разбирает HTML, другие загрузки продолжаются."""
    original = async_fetcher.extract_articles

    def slow_extract(*args):
        time.sleep(0.3)
        return original(*args)

    monkeypatch.setattr(async_fetcher, "extract_articles", slow_extract)
    start = time.perf_counter()
    results = run([srv.url(f"/site/{i}") for i in range(4)])
    assert all(r.ok for r in results)
    assert time.perf_counter() - start < 1.0  # без to_thread было бы ≥ 4 × 0.3 = 1.2 с


# --- robots.txt ---------------------------------------------------------------


def test_robots_fetched_once_per_host(srv):
    run([srv.url(f"/site/{i}") for i in range(5)], check_robots=True)
    assert srv.hits["/robots.txt"] == 1


def test_robots_disallow_only_blocks_matching_pages(srv):
    srv.routes["/robots.txt"] = (200, "text/plain", b"User-agent: *\nDisallow: /site/2\n")
    results = run([srv.url("/site/1"), srv.url("/site/2")], check_robots=True)
    assert results[0].ok
    assert "robots.txt" in results[1].error
    assert srv.hits["/site/2"] == 0  # запрещённую страницу даже не запрашивали


def test_robots_403_blocks_everything(srv):
    srv.routes["/robots.txt"] = (403, "text/plain", b"")
    [r] = run([srv.url("/site/1")], check_robots=True)
    assert "robots.txt" in r.error


def test_robots_missing_means_allowed(srv):
    [r] = run([srv.url("/site/1")], check_robots=True)  # /robots.txt -> 404
    assert r.ok


# --- ошибки: один сломанный сайт не мешает остальным ---------------------------


def test_errors_are_isolated_per_site(srv):
    srv.routes["/json"] = (200, "application/json", b"{}")
    srv.routes["/boom"] = (500, "text/html", b"oops")
    urls = [srv.url("/site/1"), srv.url("/nope"), srv.url("/json"), srv.url("/boom"), "http://127.0.0.1:9/"]
    results = run(urls, timeout=2)
    assert results[0].ok
    assert "HTTP 404" in results[1].error
    assert "не HTML" in results[2].error
    assert "HTTP 500" in results[3].error
    assert "подключиться" in results[4].error


def test_timeout(srv):
    srv.routes["/slow/1"] = (200, HTML, site_page(1))
    [r] = run([srv.url("/slow/1")], timeout=0.3)
    assert "не ответил за 0.3 с" in r.error


def test_page_without_titles(srv):
    srv.routes["/empty"] = (200, HTML, b"<html><body><p>pusto</p></body></html>")
    [r] = run([srv.url("/empty")])
    assert r.error is None and r.articles == [] and not r.ok


# --- кодировки и редиректы ----------------------------------------------------


@pytest.mark.parametrize("ctype", ["text/html", "text/html; charset=bogus-charset"])
def test_cp1251_without_or_with_bad_charset_header(srv, ctype):
    page = '<html><head><meta charset="windows-1251"></head><body><article><h2><a href="/a">Привет, мир</a></h2></article></body></html>'
    srv.routes["/cp"] = (200, ctype, page.encode("cp1251"))
    [r] = run([srv.url("/cp")])
    assert r.articles[0].title == "Привет, мир"


def test_redirect_uses_final_url_for_links(srv):
    [r] = run([srv.url("/redirect/site/3")])
    assert r.articles[0].url == srv.url("/site/3/post/1")


# --- CSV и файл со ссылками ---------------------------------------------------


def test_save_csv_multiple_sources(tmp_path):
    results = [
        SiteResult("http://a/", [Article("A1", "http://a/1"), Article("A2", "")]),
        SiteResult("http://b/", [Article('B, "1"', "http://b/1")]),
    ]
    path = tmp_path / "out.csv"
    assert save_csv(results, str(path)) == 3
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [(r["rank"], r["source"]) for r in rows] == [("1", "http://a/"), ("2", "http://a/"), ("1", "http://b/")]
    assert rows[2]["title"] == 'B, "1"'


def test_read_url_file(tmp_path):
    path = tmp_path / "urls.txt"
    path.write_text("# сайты\nhttp://a/\n\n   http://b/  \n  # закомментирован\n", encoding="utf-8")
    assert read_url_file(str(path)) == ["http://a/", "http://b/"]


# --- CLI ----------------------------------------------------------------------


def test_cli_success(srv, tmp_path, capsys):
    out = tmp_path / "t.csv"
    urls_file = tmp_path / "urls.txt"
    urls_file.write_text(srv.url("/site/2") + "\n", encoding="utf-8")
    code = main([srv.url("/site/1"), srv.url("/site/1"), "-f", str(urls_file), "-o", str(out)])
    assert code == 0
    stdout = capsys.readouterr().out
    assert "Сайтов: 2 из 2, заголовков: 20" in stdout
    assert "1. Сайт 1: статья 1" in stdout
    assert srv.hits["/site/1"] == 1  # повторяющийся URL качается один раз
    assert len(out.read_text(encoding="utf-8-sig").strip().splitlines()) == 21


def test_cli_quiet_and_partial_failure(srv, tmp_path, capsys):
    code = main([srv.url("/site/1"), srv.url("/nope"), "-q", "-o", str(tmp_path / "t.csv")])
    captured = capsys.readouterr()
    assert code == 0
    assert "статья 1" not in captured.out and "Сайтов: 1 из 2" in captured.out
    assert "✗" in captured.err and "HTTP 404" in captured.err


def test_cli_all_failed_exits_1_without_file(srv, tmp_path, capsys):
    out = tmp_path / "t.csv"
    assert main([srv.url("/nope"), "-o", str(out)]) == 1
    assert "Ни с одного сайта" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize(
    "args",
    [[], ["example.com"], ["ftp://x.test"], ["http://x.test", "-n", "0"], ["http://x.test", "-c", "0"], ["-f", "/no/such.txt"]],
)
def test_cli_bad_arguments_exit_2(args):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2


# --- benchmark ----------------------------------------------------------------


def test_benchmark_runs_and_results_match(capsys):
    assert benchmark.main(["--sites", "4", "--delay", "0.05", "--repeats", "1"]) == 0
    out = capsys.readouterr().out
    assert "Ускорение async" in out
    assert "Результаты совпадают: 4 из 4 сайтов, 40 заголовков" in out
