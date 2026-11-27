import csv
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from web_scraper import (
    Article,
    ScraperError,
    clean_text,
    extract_articles,
    is_allowed_by_robots,
    main,
    make_session,
    save_csv,
    scrape,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BASE = "http://site.test/section/page.html"


def html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- extract_articles: стратегии на HTML-фикстурах ------------------------------


def test_article_strategy_takes_first_10_and_cleans_text():
    articles, strategy = extract_articles(html("blog_articles.html"), BASE)
    assert strategy == "article"
    assert len(articles) == 10
    assert articles[0] == Article("Статья номер 1: про Python", "http://site.test/posts/1")
    assert articles[1].url == "https://blog.example.com/posts/2"  # абсолютная ссылка не меняется
    assert articles[-1].title == "Статья номер 10: про Python"


def test_headings_strategy_skips_nav_header_duplicates_and_fake_links():
    articles, strategy = extract_articles(html("news_headings.html"), BASE)
    assert strategy == "headings"
    titles = [a.title for a in articles]
    assert titles == [f"Новость {i}: важное событие дня" for i in range(1, 11)]
    assert articles[0].url == "http://site.test/section/news/1.html"  # относительно страницы
    for junk in ("Мой блог", "Все теги сайта", "Раздел без ссылки", "Наверх страницы", "Показать ещё"):
        assert junk not in titles


def test_links_strategy_uses_long_links_in_main():
    articles, strategy = extract_articles(html("links_only.html"), BASE)
    assert strategy == "links"
    assert len(articles) == 10
    assert articles[0] == Article("Подробный разбор темы номер 1 для начинающих", "http://site.test/read?id=1")
    assert all("Политика" not in a.title and a.title != "ещё" for a in articles)


def test_fewer_than_limit_returns_what_was_found():
    articles, strategy = extract_articles(html("few_articles.html"), BASE)
    assert strategy == "article"
    assert [a.title for a in articles] == ["Короткий пост 1", "Короткий пост 2", "Короткий пост 3"]


def test_no_titles_found():
    assert extract_articles(html("empty.html"), BASE) == ([], "none")


@pytest.mark.parametrize("markup", ["", "<html></html>", "not html at all <<<>>>"])
def test_degenerate_html_does_not_crash(markup):
    assert extract_articles(markup, BASE)[0] == []


def test_custom_selector_finds_link_in_parent():
    articles, strategy = extract_articles(html("custom_markup.html"), BASE, selector="span.headline")
    assert strategy == "selector"
    assert articles[0] == Article("Карточка товара 1", "http://site.test/item/1")
    assert len(articles) == 10


def test_custom_markup_without_selector_finds_nothing():
    assert extract_articles(html("custom_markup.html"), BASE)[0] == []


def test_selector_matching_nothing():
    assert extract_articles(html("blog_articles.html"), BASE, selector="div.nope")[0] == []


@pytest.mark.parametrize("limit", [1, 3, 10])
def test_limit(limit):
    assert len(extract_articles(html("blog_articles.html"), BASE, limit=limit)[0]) == limit


def test_clean_text():
    assert clean_text("  a \n\t b   c ") == "a b c"


# --- CSV ----------------------------------------------------------------------


def test_save_csv_roundtrip_with_special_characters(tmp_path):
    path = tmp_path / "out.csv"
    articles = [Article('Запятая, "кавычки" и\nперенос', "http://x/1"), Article("Second", "")]
    save_csv(articles, str(path), "http://x/")
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM для Excel
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [r["rank"] for r in rows] == ["1", "2"]
    assert rows[0]["title"] == 'Запятая, "кавычки" и\nперенос'
    assert rows[1]["url"] == "" and rows[0]["source"] == "http://x/"
    assert rows[0]["scraped_at"].endswith("+00:00")


def test_save_csv_empty_list_writes_header_only(tmp_path):
    path = tmp_path / "out.csv"
    save_csv([], str(path), "http://x/")
    assert path.read_text(encoding="utf-8-sig").strip() == "rank,title,url,source,scraped_at"


# --- сеть: локальный HTTP-сервер вместо интернета -------------------------------

ROUTES = {
    "/robots.txt": (200, "text/plain", (FIXTURES / "robots.txt").read_bytes()),
    "/blog": (200, "text/html; charset=utf-8", (FIXTURES / "blog_articles.html").read_bytes()),
    "/cp1251": (200, "text/html", (FIXTURES / "cp1251.html").read_bytes()),  # charset только в <meta>
    "/empty": (200, "text/html; charset=utf-8", (FIXTURES / "empty.html").read_bytes()),
    "/private/secret": (200, "text/html; charset=utf-8", (FIXTURES / "blog_articles.html").read_bytes()),
    "/json": (200, "application/json", b'{"a": 1}'),
    "/error": (500, "text/html", b"<h1>oops</h1>"),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/old":
            self.send_response(301)
            self.send_header("Location", "/blog")
            self.end_headers()
            return
        if path == "/slow":
            time.sleep(1.0)
        status, ctype, body = ROUTES.get(path, (404, "text/html", b"not found"))
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # не засорять вывод pytest
        pass


@pytest.fixture(scope="module")
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_scrape_from_server(server):
    articles, strategy = scrape(f"{server}/blog")
    assert strategy == "article" and len(articles) == 10
    assert articles[0].url == f"{server}/posts/1"


def test_cp1251_page_is_decoded(server):
    articles, _ = scrape(f"{server}/cp1251")
    assert articles[0].title == "Заголовок в кодировке cp1251 №1"


def test_redirect_resolves_links_against_final_url(server):
    articles, _ = scrape(f"{server}/old")
    assert articles[0].url == f"{server}/posts/1"


def test_robots_txt_disallows(server):
    with pytest.raises(ScraperError, match="robots.txt"):
        scrape(f"{server}/private/secret")
    assert is_allowed_by_robots(make_session(), f"{server}/blog")


def test_missing_robots_txt_means_allowed():
    session = make_session()
    # порт 9 (discard) обычно закрыт — сеть недоступна, значит ограничений нет
    assert is_allowed_by_robots(session, "http://127.0.0.1:9/page", timeout=0.5)


@pytest.mark.parametrize(
    "path, message",
    [("/nope", "HTTP 404"), ("/error", "HTTP 500"), ("/json", "не HTML")],
)
def test_http_errors(server, path, message):
    with pytest.raises(ScraperError, match=message):
        scrape(f"{server}{path}")


def test_timeout(server):
    with pytest.raises(ScraperError, match="не ответил"):
        scrape(f"{server}/slow", timeout=0.3, check_robots=False)


def test_connection_refused():
    with pytest.raises(ScraperError, match="подключиться"):
        scrape("http://127.0.0.1:9/", timeout=0.5)


def test_user_agent_is_sent(server):
    session = make_session()
    assert "web-scraper" in session.headers["User-Agent"]


# --- CLI ----------------------------------------------------------------------


def test_cli_writes_csv(server, tmp_path, capsys):
    out = tmp_path / "titles.csv"
    assert main([f"{server}/blog", "-o", str(out)]) == 0
    stdout = capsys.readouterr().out
    assert " 1. Статья номер 1: про Python" in stdout
    assert "Сохранено 10 заголовков" in stdout
    with open(out, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 10 and rows[9]["rank"] == "10"


def test_cli_limit_and_selector(server, tmp_path, capsys):
    out = tmp_path / "t.csv"
    assert main([f"{server}/blog", "-n", "3", "-s", "h2.post-title", "-o", str(out)]) == 0
    assert "стратегия: selector" in capsys.readouterr().out
    assert len(out.read_text(encoding="utf-8-sig").strip().splitlines()) == 4  # заголовок + 3


def test_cli_nothing_found_exits_1_without_file(server, tmp_path, capsys):
    out = tmp_path / "t.csv"
    assert main([f"{server}/empty", "-o", str(out)]) == 1
    assert "--selector" in capsys.readouterr().err
    assert not out.exists()


def test_cli_http_error_exits_1(server, tmp_path, capsys):
    assert main([f"{server}/nope", "-o", str(tmp_path / "t.csv")]) == 1
    assert "HTTP 404" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["example.com"], ["ftp://example.com"], ["http://"], ["http://x.test", "-n", "0"]])
def test_cli_bad_arguments_exit_2(args):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
