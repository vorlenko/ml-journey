"""CLI-утилита: скачивает заголовки статей с сайта (requests + BeautifulSoup)
и сохраняет их в CSV.

Разметка у каждого сайта своя, поэтому заголовки ищутся несколькими
стратегиями по очереди:

1. selector — CSS-селектор, если его передали через --selector;
2. article  — первый заголовок h1–h4 внутри каждого <article>;
3. headings — заголовки h1–h3 со ссылкой (вне nav/header/footer/aside);
4. links    — длинные ссылки (от 4 слов) в основной части страницы.

Берётся первая стратегия, нашедшая не меньше N заголовков. Если такой нет,
берётся та, что нашла больше всех.

Перед скачиванием проверяется robots.txt сайта.
"""

import argparse
import csv
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup, Tag, UnicodeDammit

USER_AGENT = "ml-journey-web-scraper/1.0 (+educational; python-requests)"
DEFAULT_TIMEOUT = 15
CSV_FIELDS = ["rank", "title", "url", "source", "scraped_at"]

# Служебные области страницы: меню, шапка, подвал, сайдбар
BOILERPLATE = ("nav", "header", "footer", "aside")
SKIP_HREF_PREFIXES = ("#", "javascript:", "mailto:", "tel:")


class ScraperError(Exception):
    """Понятная пользователю ошибка: сеть, HTTP-статус, robots.txt и т. п."""


@dataclass
class Article:
    title: str
    url: str


# --- извлечение заголовков ------------------------------------------------------


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _in_boilerplate(el: Tag) -> bool:
    return any(parent.name in BOILERPLATE for parent in el.parents)


def _absolute_url(href: Optional[str], base_url: str) -> str:
    if not href:
        return ""
    href = href.strip()
    if not href or href.lower().startswith(SKIP_HREF_PREFIXES):
        return ""
    return urljoin(base_url, href)


def _link_of(el: Tag, base_url: str) -> str:
    """Ссылка элемента: сам <a>, первый <a> внутри или ближайший <a> снаружи."""
    link = el if el.name == "a" else el.find("a", href=True) or el.find_parent("a", href=True)
    return _absolute_url(link.get("href"), base_url) if link else ""


def _by_selector(soup: BeautifulSoup, base_url: str, selector: str) -> List[Article]:
    return [Article(clean_text(el.get_text(" ")), _link_of(el, base_url)) for el in soup.select(selector)]


def _by_article(soup: BeautifulSoup, base_url: str) -> List[Article]:
    result = []
    for article in soup.find_all("article"):
        heading = article.find(["h1", "h2", "h3", "h4"])
        if heading:
            url = _link_of(heading, base_url) or _link_of(article, base_url)
            result.append(Article(clean_text(heading.get_text(" ")), url))
    return result


def _by_headings(soup: BeautifulSoup, base_url: str) -> List[Article]:
    result = []
    for heading in soup.find_all(["h1", "h2", "h3"]):
        if _in_boilerplate(heading):
            continue
        url = _link_of(heading, base_url)
        if url:
            result.append(Article(clean_text(heading.get_text(" ")), url))
    return result


def _by_links(soup: BeautifulSoup, base_url: str) -> List[Article]:
    root = soup.find("main") or soup.body or soup
    result = []
    for link in root.find_all("a", href=True):
        title = clean_text(link.get_text(" "))
        url = _absolute_url(link["href"], base_url)
        if url and len(title.split()) >= 4 and not _in_boilerplate(link):
            result.append(Article(title, url))
    return result


def _dedupe(articles: List[Article]) -> List[Article]:
    """Убрать пустые заголовки и повторы (одна статья часто встречается дважды)."""
    seen = set()
    result = []
    for a in articles:
        key = a.title.casefold()
        if len(a.title) < 2 or key in seen:
            continue
        seen.add(key)
        result.append(a)
    return result


def extract_articles(
    html: str, base_url: str, limit: int = 10, selector: Optional[str] = None
) -> Tuple[List[Article], str]:
    """Найти до `limit` заголовков статей. Вернуть (статьи, имя сработавшей стратегии)."""
    soup = BeautifulSoup(html, "html.parser")
    strategies: Dict[str, Callable[[], List[Article]]] = {}
    if selector:
        strategies["selector"] = lambda: _by_selector(soup, base_url, selector)
    else:
        strategies["article"] = lambda: _by_article(soup, base_url)
        strategies["headings"] = lambda: _by_headings(soup, base_url)
        strategies["links"] = lambda: _by_links(soup, base_url)

    best: Tuple[List[Article], str] = ([], "none")
    for name, strategy in strategies.items():
        found = _dedupe(strategy())
        if len(found) >= limit:
            return found[:limit], name
        if len(found) > len(best[0]):
            best = (found, name)
    return best


# --- сеть ---------------------------------------------------------------------


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    return session


def is_allowed_by_robots(session: requests.Session, url: str, timeout: float = DEFAULT_TIMEOUT) -> bool:
    """Проверить robots.txt. Как в urllib.robotparser: 401/403 — запрещено всё,
    другие ошибки (404, сеть) — ограничений нет."""
    parts = urlparse(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        response = session.get(robots_url, timeout=timeout)
    except requests.RequestException:
        return True
    if response.status_code in (401, 403):
        return False
    if response.status_code >= 400:
        return True
    parser = RobotFileParser()
    parser.parse(response.text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


def fetch_html(session: requests.Session, url: str, timeout: float = DEFAULT_TIMEOUT) -> Tuple[str, str]:
    """Скачать страницу. Вернуть (html, итоговый URL после редиректов)."""
    try:
        response = session.get(url, timeout=timeout)
    except requests.Timeout:
        raise ScraperError(f"Сайт не ответил за {timeout} с: {url}")
    except requests.ConnectionError:
        raise ScraperError(f"Не удалось подключиться: {url}")
    except requests.RequestException as exc:
        raise ScraperError(f"Ошибка запроса: {exc}")

    if response.status_code >= 400:
        raise ScraperError(f"HTTP {response.status_code} {response.reason}: {url}")
    content_type = response.headers.get("Content-Type", "")
    if content_type and "html" not in content_type:
        raise ScraperError(f"Это не HTML-страница ({content_type}): {url}")

    # Без charset в заголовке requests считает текст ISO-8859-1 и портит кириллицу.
    # Тогда кодировку определяет UnicodeDammit из bs4: по <meta charset>, BOM или угадывая.
    if "charset" in content_type.lower():
        return response.text, response.url
    return UnicodeDammit(response.content, is_html=True).unicode_markup or "", response.url


def scrape(
    url: str,
    limit: int = 10,
    selector: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT,
    check_robots: bool = True,
    session: Optional[requests.Session] = None,
) -> Tuple[List[Article], str]:
    session = session or make_session()
    if check_robots and not is_allowed_by_robots(session, url, timeout):
        raise ScraperError(f"robots.txt запрещает скачивать эту страницу: {url}")
    html, final_url = fetch_html(session, url, timeout)
    return extract_articles(html, final_url, limit, selector)


# --- CSV ----------------------------------------------------------------------


def save_csv(articles: List[Article], path: str, source: str) -> None:
    """Сохранить в CSV. utf-8-sig — чтобы Excel правильно открыл кириллицу."""
    scraped_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for rank, a in enumerate(articles, 1):
            writer.writerow({"rank": rank, "title": a.title, "url": a.url, "source": source, "scraped_at": scraped_at})


# --- CLI ----------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="web_scraper",
        description="Скачивает заголовки статей с сайта и сохраняет их в CSV.",
    )
    parser.add_argument("url", help="Адрес страницы (http или https)")
    parser.add_argument("-n", "--limit", type=int, default=10, help="Сколько заголовков взять (по умолчанию 10)")
    parser.add_argument("-o", "--output", default="titles.csv", help="CSV-файл (по умолчанию titles.csv)")
    parser.add_argument("-s", "--selector", help="CSS-селектор заголовков, например 'h2.post-title a'")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="Таймаут запроса, с")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if urlparse(args.url).scheme not in ("http", "https") or not urlparse(args.url).netloc:
        parser.error(f"Нужен полный адрес с http:// или https://, получено: {args.url}")
    if args.limit < 1:
        parser.error("--limit должен быть >= 1")

    try:
        articles, strategy = scrape(args.url, args.limit, args.selector, args.timeout)
    except ScraperError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1

    if not articles:
        hint = "" if args.selector else " Попробуйте указать --selector."
        print(f"Заголовки не найдены.{hint}", file=sys.stderr)
        return 1

    save_csv(articles, args.output, args.url)
    for rank, a in enumerate(articles, 1):
        print(f"{rank:>2}. {a.title}")
    note = f" (нашлось только {len(articles)})" if len(articles) < args.limit else ""
    print(f"\nСохранено {len(articles)} заголовков в {args.output}{note}; стратегия: {strategy}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
