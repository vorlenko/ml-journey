# csv-stats

CLI-утилита, которая читает CSV и выводит статистику по каждой колонке:
тип (`int` / `float` / `str` / `empty`), число пропусков, минимум, максимум и среднее.
Для строковых колонок — число уникальных значений и самое частое значение.

Только стандартная библиотека (`csv`, `argparse`), без pandas. Python 3.9+.

## Использование

```bash
python csv_stats.py <путь.csv> [-d РАЗДЕЛИТЕЛЬ] [-e КОДИРОВКА]
```

Пропусками считаются пустые значения и `NA`, `N/A`, `nan`, `null`, `none`, `?` (без учёта регистра).
Если в колонке есть хотя бы одно нечисловое значение, она считается `str`.

## Пример

```bash
$ python csv_stats.py SVMtrain.csv
Файл: SVMtrain.csv
Строк: 889, колонок: 9

column       type   count   missing   min       max     mean  unique  top
-----------  -----  -----  --------  ----  --------  -------  ------  ----
PassengerId  int      889  0 (0.0%)     1       891      446       —  —
Survived     int      889  0 (0.0%)     0         1   0.3825       —  —
Sex          str      889  0 (0.0%)     —         —        —       2  Male
Age          float    889  0 (0.0%)  0.42        80  35.6864       —  —
...
```

## Тесты

```bash
pip install -r requirements-dev.txt
python -m pytest
```
