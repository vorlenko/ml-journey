# github-actions

CI для [csv-stats](../csv-stats): на каждый pull request GitHub Actions запускает линтер **ruff**
и тесты **pytest**.

> **Где лежит workflow.** GitHub выполняет workflow только из `.github/workflows/` в корне репозитория,
> поэтому сам файл находится в [`/.github/workflows/csv-stats.yml`](../../../.github/workflows/csv-stats.yml).
> Этот каталог содержит описание. В корневой `.gitignore` добавлено исключение `!.github/`, потому что
> правило `.*` игнорировало все каталоги с точкой, и workflow не попал бы в git.

## Что запускается

```
pull request / push в main / ручной запуск
        │
        ├── ruff                      ruff check  +  ruff format --check
        │
        ├── pytest (Python 3.9)       17 тестов  +  прогон на SVMtrain.csv
        ├── pytest (Python 3.12)      17 тестов  +  прогон на SVMtrain.csv
        └── pytest (Python 3.13)      17 тестов  +  прогон на SVMtrain.csv
```

Четыре задачи идут параллельно. Если хотя бы одна падает, PR помечается красным крестиком,
а замечания ruff (`--output-format=github`) показываются прямо в diff PR рядом с нужными строками.

| Решение | Зачем |
|---|---|
| `on: pull_request` без фильтра путей | Проверка запускается на **каждый** PR. Если сделать её обязательной (branch protection), она не «зависнет» на PR, которые не трогают csv-stats |
| Матрица Python 3.9, 3.12 и 3.13 | 3.9 — минимальная версия из README csv-stats, 3.12 — основная версия для разработки (Anaconda) и в Docker-образе, 3.13 — самая новая. Ловит и устаревший, и слишком новый синтаксис |
| 3.9 на `ubuntu-24.04`, остальное на `ubuntu-latest` | Поддержка Python 3.9 закончилась в октябре 2025, и `setup-python` не собирает её для Ubuntu 26.04 (`ubuntu-latest`). Первый запуск CI упал именно на этом |
| `actions/checkout@v7`, `setup-python@v7` | Актуальные версии на Node.js 24: версии v4/v5 на Node.js 20 выдают предупреждение об устаревании |
| `fail-fast: false` | Видно результат обеих версий, даже если одна упала |
| `ruff==0.17.6` в `requirements-dev.txt` | Фиксированная версия: новые правила ruff не сломают CI внезапно, а локально и в CI одинаковые проверки |
| `cache: pip` | Зависимости кэшируются между запусками |
| `concurrency` + `cancel-in-progress` | Новый push в PR отменяет ещё идущую проверку старого коммита |
| `permissions: contents: read` | Минимальные права для токена workflow |
| `timeout-minutes` | Зависший шаг не будет жечь минуты Actions 6 часов |

## Настройки ruff

В `csv-stats/pyproject.toml`:

```toml
[tool.ruff]
target-version = "py39"
line-length = 110

[tool.ruff.lint]
select = ["E", "W", "F", "I", "B", "UP", "SIM"]
```

`E`, `W` — стиль (pycodestyle), `F` — ошибки (pyflakes), `I` — порядок импортов, `B` — частые баги
(bugbear), `UP` — современный синтаксис для Python 3.9+, `SIM` — упрощения.

При подключении ruff нашёл в `csv_stats.py` 16 замечаний. Все исправлены: `List`/`Dict` заменены
на `list`/`dict`, `Sequence` теперь импортируется из `collections.abc`, у `raise` внутри `except`
добавлено `from None`. Поведение не изменилось: 17 тестов проходят.

## Проверить локально перед PR

```bash
cd "Python-labs/Block A. Tools/csv-stats"
pip install -r requirements-dev.txt
ruff check .              # ruff check --fix . исправит часть замечаний сам
ruff format --check .     # ruff format . отформатирует код
python -m pytest
```

## Как увидеть CI в работе

1. `git switch -c try-ci`, внести изменение в csv-stats, `git push -u origin try-ci`.
2. Открыть PR на GitHub. Во вкладке **Checks** появятся `ruff` и `pytest` для Python 3.9, 3.12 и 3.13.
3. Чтобы PR нельзя было слить с красным CI: **Settings → Branches → Add rule** для `main`,
   включить *Require status checks to pass* и выбрать эти четыре проверки.
