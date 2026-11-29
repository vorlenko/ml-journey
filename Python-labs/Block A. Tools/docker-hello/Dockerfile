# Docker-образ для web-scraper (../web-scraper).
#
# Контекст сборки — каталог web-scraper, сам Dockerfile лежит здесь:
#   docker build -f Dockerfile -t web-scraper ../web-scraper
# Что попадёт в контекст, задаёт Dockerfile.dockerignore рядом с этим файлом.
#
# Стадии:
#   base    — Python + зависимости + код скрейпера
#   test    — base + pytest; сборка падает, если тесты не прошли (--target test)
#   runtime — итоговый образ (по умолчанию): непривилегированный пользователь, CSV пишется в /data

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Сначала только зависимости: этот слой берётся из кэша, пока не изменится requirements.txt
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY web_scraper.py .


FROM base AS test

COPY pyproject.toml ./
RUN pip install "pytest>=7.0"
COPY tests ./tests
# Тесты не ходят в интернет: поднимают локальный HTTP-сервер внутри контейнера
RUN python -m pytest -q


FROM base AS runtime

LABEL org.opencontainers.image.title="web-scraper" \
      org.opencontainers.image.description="Скачивает заголовки 10 статей с сайта и сохраняет их в CSV (requests + BeautifulSoup)"

# Не запускаем от root: скрейперу не нужны никакие привилегии
RUN useradd --create-home --uid 1000 scraper \
    && mkdir /data \
    && chown scraper:scraper /data
USER scraper

# Рабочий каталог — /data, поэтому titles.csv по умолчанию попадает сюда.
# Подключите папку хоста: -v "$PWD/output:/data"
WORKDIR /data

# docker run <образ> [аргументы web_scraper.py]; без аргументов — Hacker News
ENTRYPOINT ["python", "/app/web_scraper.py"]
CMD ["https://news.ycombinator.com/"]
