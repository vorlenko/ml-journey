"""Сравнение numpy_stats с эталонами: NumPy, модуль statistics и scipy (если установлен).

    python compare.py                 # синтетические данные + Titanic из csv-stats
    python compare.py --csv data.csv  # другой CSV: берутся числовые колонки

Для каждой функции и набора данных печатается наше значение, значение эталона
и относительная ошибка. В конце демонстрация того, почему std считается
в два прохода, а не по формуле E[x²] − E[x]².
"""

import argparse
import statistics
import sys
import warnings
from pathlib import Path

import numpy as np

import numpy_stats as ns

try:
    from scipy import stats as scipy_stats
except ImportError:  # scipy не обязателен
    scipy_stats = None

DEFAULT_CSV = Path(__file__).resolve().parents[2] / "Block A. Tools" / "csv-stats" / "SVMtrain.csv"
RTOL = 1e-12  # допустимая относительная ошибка: float64 даёт ~1e-16, запас на округления


def rel_error(ours, ref) -> float:
    ours, ref = np.asarray(ours, dtype=float), np.asarray(ref, dtype=float)
    scale = np.maximum(np.abs(ref), np.finfo(float).tiny)
    return float(np.max(np.abs(ours - ref) / scale))


def synthetic_datasets() -> dict[str, tuple[np.ndarray, np.ndarray]]:
    rng = np.random.default_rng(42)
    x = rng.normal(10, 3, 10_000)
    return {
        "normal n=10k": (x, 2 * x + rng.normal(0, 4, x.size)),
        "uniform n=1M": (rng.uniform(-1, 1, 1_000_000), rng.uniform(-1, 1, 1_000_000)),
        "ints n=7": (np.array([2, 4, 4, 4, 5, 5, 7]), np.array([1, 3, 2, 5, 4, 6, 9])),
        "negative r": (x, -0.5 * x + rng.normal(0, 1, x.size)),
        "offset 1e9": (1e9 + rng.normal(0, 1, 1000), 1e9 + rng.normal(0, 1, 1000)),
        "n=2": (np.array([1.0, 3.0]), np.array([10.0, 2.0])),
    }


def load_numeric_csv(path: Path) -> tuple[list[str], np.ndarray]:
    """Числовые колонки CSV; строки с пропусками отбрасываются целиком."""
    data = np.genfromtxt(path, delimiter=",", names=True, dtype=float, encoding="utf-8")
    names = [n for n in data.dtype.names if not np.all(np.isnan(data[n]))]
    matrix = np.column_stack([data[n] for n in names])
    complete = ~np.any(np.isnan(matrix), axis=1)
    return names, matrix[complete]


Row = tuple[str, str, float, float, str]


def check(rows: list[Row], func: str, case: str, ours, ref, ref_name: str) -> None:
    rows.append((func, case, ours, ref, ref_name))


def compare_pair(rows: list[Row], case: str, x: np.ndarray, y: np.ndarray) -> None:
    xs, ys = x.tolist(), y.tolist()
    small = x.size <= 100_000  # statistics на чистом Python медленный на миллионе значений

    check(rows, "mean", case, ns.mean(x), np.mean(x), "np.mean")
    if small:
        check(rows, "mean", case, ns.mean(x), statistics.fmean(xs), "statistics.fmean")

    check(rows, "std ddof=0", case, ns.std(x), np.std(x), "np.std")
    check(rows, "std ddof=1", case, ns.std(x, ddof=1), np.std(x, ddof=1), "np.std(ddof=1)")
    if small:
        check(rows, "std ddof=0", case, ns.std(x), statistics.pstdev(xs), "statistics.pstdev")
        check(rows, "std ddof=1", case, ns.std(x, ddof=1), statistics.stdev(xs), "statistics.stdev")

    check(rows, "covariance", case, ns.covariance(x, y), np.cov(x, y)[0, 1], "np.cov")
    if small:
        check(rows, "covariance", case, ns.covariance(x, y), statistics.covariance(xs, ys), "statistics.cov")

    r = ns.pearson_correlation(x, y)
    check(rows, "pearson", case, r, np.corrcoef(x, y)[0, 1], "np.corrcoef")
    if small:
        check(rows, "pearson", case, r, statistics.correlation(xs, ys), "statistics.corr")
    if scipy_stats is not None:
        check(rows, "pearson", case, r, scipy_stats.pearsonr(x, y).statistic, "scipy.pearsonr")


def compare_matrix(rows: list[Row], case: str, data: np.ndarray) -> None:
    check(rows, "mean axis=0", case, ns.mean(data, axis=0), np.mean(data, axis=0), "np.mean")
    check(rows, "std axis=0", case, ns.std(data, axis=0), np.std(data, axis=0), "np.std")
    check(rows, "cov matrix", case, ns.covariance_matrix(data), np.cov(data, rowvar=False), "np.cov")
    check(
        rows,
        "corr matrix",
        case,
        ns.correlation_matrix(data),
        np.corrcoef(data, rowvar=False),
        "np.corrcoef",
    )


def fmt_value(value) -> str:
    arr = np.asarray(value)
    if arr.ndim:
        return f"{arr.shape[0]}x{arr.shape[1]}" if arr.ndim == 2 else f"[{arr.size}]"
    return f"{float(arr):.10g}"


def print_rows(rows: list[Row]) -> int:
    headers = ("function", "dataset", "ours", "reference", "via", "rel.err", "")
    table = []
    failures = 0
    for func, case, ours, ref, ref_name in rows:
        err = rel_error(ours, ref)
        ok = err <= RTOL
        failures += not ok
        table.append(
            (func, case, fmt_value(ours), fmt_value(ref), ref_name, f"{err:.1e}", "ok" if ok else "FAIL")
        )
    widths = [max(len(h), *(len(r[i]) for r in table)) for i, h in enumerate(headers)]
    right = {2, 3, 5}
    for line in [headers, tuple("-" * w for w in widths), *table]:
        cells = zip(line, widths, strict=True)
        print("  ".join(c.rjust(w) if i in right else c.ljust(w) for i, (c, w) in enumerate(cells)).rstrip())
    return failures


def naive_std(x: np.ndarray) -> float:
    """Однопроходная формула sqrt(E[x²] − E[x]²): короткая, но численно неустойчивая."""
    n = x.size
    return float(np.sqrt(max(np.sum(x * x) / n - (np.sum(x) / n) ** 2, 0.0)))


def stability_demo() -> None:
    print("\nПочему два прохода: std выборки N(0, 1), сдвинутой на offset")
    print(f"{'offset':>8}  {'two-pass (ours)':>16}  {'naive E[x²]−E[x]²':>18}  {'np.std':>12}")
    noise = np.random.default_rng(0).normal(0, 1, 10_000)
    for offset in (0.0, 1e4, 1e6, 1e8, 1e9):
        x = noise + offset
        print(
            f"{offset:>8.0e}  {float(ns.std(x)):>16.10f}  {naive_std(x):>18.10f}  {float(np.std(x)):>12.10f}"
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Сравнить numpy_stats с NumPy, statistics и scipy.")
    parser.add_argument(
        "--csv", type=Path, default=DEFAULT_CSV, help="CSV с заголовком (по умолчанию Titanic)"
    )
    args = parser.parse_args(argv)

    rows: list[Row] = []
    for case, (x, y) in synthetic_datasets().items():
        compare_pair(rows, case, x, y)

    rng = np.random.default_rng(7)
    compare_matrix(rows, "random 500x6", rng.normal(size=(500, 6)) @ rng.normal(size=(6, 6)))

    if args.csv.exists():
        names, data = load_numeric_csv(args.csv)
        case = f"{args.csv.name} {data.shape[0]}x{data.shape[1]}"
        compare_matrix(rows, case, data)
        if {"Age", "Fare"} <= set(names):
            age, fare = data[:, names.index("Age")], data[:, names.index("Fare")]
            compare_pair(rows, f"{args.csv.name} Age~Fare", age, fare)
    else:
        print(f"CSV не найден, пропускаю: {args.csv}", file=sys.stderr)

    failures = print_rows(rows)
    print(f"\nПроверок: {len(rows)}, расхождений больше {RTOL:g}: {failures}")
    stability_demo()
    return 1 if failures else 0


if __name__ == "__main__":
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        sys.exit(main())
