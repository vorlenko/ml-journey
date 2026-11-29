# docker-hello

Docker-образ для [web-scraper](../web-scraper): `docker run` запускает скрейпер, и тот сохраняет
заголовки 10 статей в CSV. Код скрейпера не копируется: образ собирается прямо из `../web-scraper`.

## Быстрый старт

```bash
cd docker-hello
make run                                            # Hacker News -> output/titles.csv
make run URL=https://habr.com/ru/articles/ ARGS="-n 5 -o habr.csv"
```

Без `make`:

```bash
docker build -f Dockerfile -t web-scraper ../web-scraper
mkdir -p output
docker run --rm -v "$PWD/output:/data" web-scraper                                   # Hacker News
docker run --rm -v "$PWD/output:/data" web-scraper https://habr.com/ru/articles/ -o habr.csv
docker run --rm web-scraper --help
```

Всё, что указано после имени образа, передаётся в `web_scraper.py` как аргументы
(`URL`, `-n`, `-o`, `-s`, `--timeout`). Без аргументов скачиваются заголовки с Hacker News.
CSV пишется в `/data` внутри контейнера, поэтому подключайте туда папку хоста через `-v`.
Без `-v` файл пропадёт вместе с контейнером, а заголовки всё равно напечатаются в терминал.

Код выхода контейнера совпадает с кодом скрейпера: `0` — успешно, `1` — ошибка сети, HTTP-ошибка
или заголовки не найдены, `2` — неверные аргументы. Поэтому образ можно использовать в скриптах и CI.

## Команды make

| Команда | Что делает |
|---|---|
| `make build` | Собрать образ `web-scraper` |
| `make test` | Собрать стадию `test`: внутри Docker проходят 36 тестов скрейпера, при ошибке сборка падает |
| `make run [URL=...] [ARGS="..."]` | Собрать и запустить, CSV попадает в `./output` |
| `make shell` | Открыть bash внутри образа |
| `make clean` | Удалить образы и `./output` |

## Как устроен образ

- **Контекст сборки — `../web-scraper`.** `Dockerfile` лежит здесь, а код берётся из соседнего каталога.
  Поэтому скрейпер существует в одном экземпляре, и образ всегда собирается из актуальной версии.
- **`Dockerfile.dockerignore`.** BuildKit читает файл с таким именем рядом с Dockerfile.
  В контекст попадают только `web_scraper.py`, `requirements.txt`, `pyproject.toml` и `tests/`:
  около 35 КБ вместо сотен мегабайт с `.venv`.
- **Три стадии:** `base` (Python 3.12 slim и зависимости), `test` (base, pytest и прогон тестов),
  `runtime` (итоговый образ). В итоговый образ pytest и тесты не попадают.
- **Кэш слоёв.** `requirements.txt` копируется и устанавливается раньше кода, поэтому после правки
  `web_scraper.py` пересобирается только последний слой, и сборка занимает секунды.
- **Без root.** Скрейпер работает от пользователя `scraper` (uid 1000). В `make run` добавлен
  `--user "$(id -u):$(id -g)"`, чтобы файлы в `./output` принадлежали вам. На macOS это не важно,
  а на Linux без этого флага CSV принадлежал бы uid 1000.
- **Размер** итогового образа около 210 МБ, большая часть приходится на базовый `python:3.12-slim`.

## Проверено

```text
$ make test        ->  36 passed
$ docker run --rm -v "$PWD/output:/data" web-scraper
...
Сохранено 10 заголовков в titles.csv; стратегия: links
$ docker run --rm web-scraper https://httpbin.org/status/404; echo $?
Ошибка: HTTP 404 Not Found: https://httpbin.org/status/404
1
$ docker run --rm --entrypoint id web-scraper
uid=1000(scraper) gid=1000(scraper) groups=1000(scraper)
```

Папка `output/` добавлена в корневой `.gitignore`, чтобы результаты запусков не попадали в репозиторий.
