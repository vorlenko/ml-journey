# log-parser

CLI-утилита, которая парсит access-лог nginx и выводит **топ-10 IP по числу запросов**
и **среднее время ответа** (общее и для каждого IP из топа).
Только стандартная библиотека: `re` + `collections.Counter`. Python 3.9+.

## Формат лога

Базовый формат — стандартный nginx `combined` (формат `common`, без referer и user-agent, тоже подходит).
Времени ответа в `combined` нет, его добавляют в `log_format`. Утилита понимает оба популярных варианта:

```nginx
# число в конце строки
log_format timed '$remote_addr - $remote_user [$time_local] "$request" '
                 '$status $body_bytes_sent "$http_referer" "$http_user_agent" $request_time';

# ключ=значение (rt=... или request_time=...), порядок полей в хвосте любой
log_format kv    '... "$http_user_agent" rt=$request_time uct="$upstream_connect_time" urt="$upstream_response_time"';
```

- Строки без времени ответа (или с `-`) идут в топ IP, но не в среднее.
- Строки не в формате nginx (например, сообщения из error.log или мусор) пропускаются, и в отчёте выводится их число.
- Поддерживаются IPv6, экранированные кавычки (`\x22`, `\"`), окончания строк CRLF и сжатые ротированные логи `*.gz`.

## Использование

```bash
python log_parser.py FILE [FILE ...] [-n TOP]
```

| Аргумент | Описание |
|---|---|
| `files` | Один или несколько логов; `*.gz` читается напрямую, `-` означает stdin |
| `-n`, `--top` | Сколько IP показать (по умолчанию 10) |

Если файлов несколько, статистика считается по всем вместе.

```bash
$ python log_parser.py examples/access.log examples/access.log.1.gz
Строк: 2995, разобрано: 2985, пропущено (не формат nginx): 10
Среднее время ответа: 0.363 с (по 2985 из 2985 запросов)

Топ-10 IP по числу запросов:
 #  ip             requests  share  avg_time, s
--  -------------  --------  -----  -----------
 1  192.168.0.7         486  16.3%        0.332
 2  192.168.0.74        248   8.3%        0.392
 ...
```

## Тестовые логи

`generate_logs.py` генерирует реалистичные логи: распределение Ципфа по IP, IPv6, ответы 3xx/4xx/5xx
(5xx отвечают медленнее), кавычки в user-agent и немного мусорных строк. Seed фиксированный,
поэтому файлы получаются одинаковыми при каждом запуске.

```bash
python generate_logs.py                       # пересоздать examples/access.log и access.log.1.gz
python generate_logs.py -n 100000 -o big.log  # большой лог для проверки скорости
```

Небольшие логи для пограничных случаев, написанные вручную, лежат в `tests/fixtures/`.
Для них ожидаемые значения посчитаны заранее.

## Тесты

```bash
pip install -r requirements-dev.txt
python -m pytest
```
