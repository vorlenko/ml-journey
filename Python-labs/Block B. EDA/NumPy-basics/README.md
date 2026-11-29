# NumPy-basics

`mean`, `std`, `covariance` и `pearson_correlation` на чистом NumPy, без готовых `np.mean`,
`np.std`, `np.var`, `np.cov` и `np.corrcoef`. Результаты сравниваются с эталонами:
NumPy, модулем `statistics` из стандартной библиотеки и `scipy.stats.pearsonr`.

```bash
pip install -r requirements-dev.txt   # numpy, pytest, scipy, ruff
python compare.py                     # таблица сравнения с эталонами + демо устойчивости
python -m pytest                      # 97 тестов
```

Нужен Python 3.10+ (`statistics.covariance` и `statistics.correlation` появились в 3.10).
Проверено на Python 3.12 (Anaconda) и NumPy 2.3.

## Функции (`numpy_stats.py`)

| Функция | Формула | По умолчанию | Эталон |
|---|---|---|---|
| `mean(x, axis=None)` | Σx / n | | `np.mean`, `statistics.fmean` |
| `var(x, axis=None, ddof=0)` | Σ(x − x̄)² / (n − ddof) | ddof=0 | `np.var` |
| `std(x, axis=None, ddof=0)` | √var | ddof=0 | `np.std`, `statistics.pstdev` / `stdev` |
| `covariance(x, y, ddof=1)` | Σ(x − x̄)(y − ȳ) / (n − ddof) | ddof=1 | `np.cov(x, y)[0, 1]`, `statistics.covariance` |
| `pearson_correlation(x, y)` | cov(x, y) / (σx · σy) | | `np.corrcoef`, `scipy.stats.pearsonr`, `statistics.correlation` |
| `covariance_matrix(X, ddof=1)` | Xcᵀ · Xc / (n − ddof) | строки — наблюдения | `np.cov(X, rowvar=False)` |
| `correlation_matrix(X)` | C / (σ σᵀ) | | `np.corrcoef(X, rowvar=False)` |

`ddof` по умолчанию разный, но так устроены сами эталоны: `np.std` делит на n, а `np.cov`
делит на n − 1. Функции повторяют это поведение, чтобы сравнение было честным.

**Что используется из NumPy:** только `np.sum`, `np.sqrt`, `np.max`, `np.abs`, `np.clip`,
`np.diag`, `np.outer`, арифметика массивов и `@`. Запрет на готовые статистики проверяется
двумя тестами: AST-разбор исходника ищет обращения `np.mean`, `x.std()` и подобные, а второй тест
подменяет `np.mean`, `np.std`, `np.var`, `np.cov` и `np.corrcoef` функцией, которая падает, и
проверяет, что результаты не изменились.

## Детали реализации

- **Два прохода.** Сначала считается среднее, потом сумма квадратов отклонений от него.
  Однопроходная формула E[x²] − E[x]² на данных со смещением 1e9 теряет все значащие цифры:

  ```text
    offset   two-pass (ours)   naive E[x²]−E[x]²        np.std
     0e+00      0.9980768626        0.9980768626  0.9980768626
     1e+06      0.9980768626        0.9982284112  0.9980768626
     1e+08      0.9980768625        1.4142135624  0.9980768625
     1e+09      0.9980768627        0.0000000000  0.9980768627
  ```

- **Всё считается в float64.** Списки, int и float32 приводятся к float64. На 10 млн значений 0.1
  в float32 это даёт точный ответ.
- **Пирсон без переполнения.** r не зависит от масштаба, поэтому отклонения делятся на свой
  максимум по модулю до возведения в квадрат. Данные порядка 1e200 и 1e-100 считаются без
  `overflow`, хотя прямой расчёт даёт `inf / inf = nan`.
- **|r| ≤ 1.** Округление может дать 1.0000000000000002, поэтому результат обрезается до [−1, 1],
  как в `np.corrcoef`.
- **Постоянная выборка.** σ = 0, корреляция не определена. Возвращается `nan`
  с `RuntimeWarning`, как в NumPy.
- **Ошибки входа.** Пустой массив, длины x и y не совпадают, n ≤ ddof, неверный `axis` или
  нечисловые данные приводят к `ValueError` с понятным сообщением. NumPy в части этих случаев
  молча возвращает `nan`.
- **NaN во входных данных** даёт `nan` в результате, как `np.mean`.

## Сравнение с эталоном (`compare.py`)

Наборы данных: нормальное распределение (10 тыс. значений), равномерное (1 млн), целые числа,
отрицательная корреляция, смещение 1e9, n = 2, случайная матрица 500×6 и числовые колонки
Titanic из [`csv-stats/SVMtrain.csv`](../../Block%20A.%20Tools/csv-stats/SVMtrain.csv)
(889×8 после удаления строк с пропусками, плюс пара Age~Fare). Другой CSV можно передать через `--csv`.

```text
function     dataset                            ours         reference  via                rel.err
-----------  ---------------------  ----------------  ----------------  -----------------  -------  --
mean         normal n=10k                9.969250374       9.969250374  np.mean            0.0e+00  ok
std ddof=1   normal n=10k                 3.01900826        3.01900826  statistics.stdev   0.0e+00  ok
covariance   uniform n=1M           -0.0004139663631  -0.0004139663631  np.cov             3.1e-15  ok
pearson      offset 1e9               -0.02144951256    -0.02144951256  scipy.pearsonr     0.0e+00  ok
corr matrix  SVMtrain.csv 889x8                  8x8               8x8  np.corrcoef        2.1e-16  ok
pearson      SVMtrain.csv Age~Fare   -0.003306734239   -0.003306734239  statistics.corr    2.0e-15  ok
...
Проверок: 80, расхождений больше 1e-12: 0
```

Наибольшая относительная ошибка составила 3.8e-15, то есть несколько ULP float64.
`mean` и `std` совпадают с NumPy бит в бит: `np.sum`, как и `np.mean`, использует попарное
суммирование. Небольшие отличия у `cov` и `corrcoef` появляются из-за другого порядка операций.
Если расхождение превысит 1e-12, `compare.py` завершится с кодом 1.

## Файлы

```
numpy_stats.py            функции
compare.py                сравнение с NumPy / statistics / scipy и демо устойчивости
tests/test_numpy_stats.py 95 тестов: эталоны, свойства (симметрия, инвариантность), граничные случаи
tests/test_compare.py     compare.py проходит без расхождений; наивная формула ломается
```
