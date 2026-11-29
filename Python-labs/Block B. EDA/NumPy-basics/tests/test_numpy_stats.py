"""Тесты numpy_stats: совпадение с эталонами NumPy/statistics и граничные случаи."""

import ast
import statistics
from pathlib import Path

import numpy as np
import pytest

import numpy_stats as ns

RTOL = 1e-12
MODULE_PATH = Path(ns.__file__)
FORBIDDEN = {"mean", "average", "std", "var", "cov", "corrcoef", "nanmean", "nanstd", "nanvar", "median"}


def rng(seed=0):
    return np.random.default_rng(seed)


def close(a, b, rtol=RTOL):
    np.testing.assert_allclose(a, b, rtol=rtol, atol=1e-15)


DATASETS = {
    "normal": rng(1).normal(5, 2, 1000),
    "uniform": rng(2).uniform(-100, 100, 5000),
    "ints": np.array([2, 4, 4, 4, 5, 5, 7, 9]),
    "negative": -rng(3).exponential(3, 300),
    "offset_1e9": 1e9 + rng(4).normal(0, 1, 1000),
    "tiny": rng(5).normal(0, 1e-12, 100),
    "two": np.array([1.0, 3.0]),
}


# ---------- запрет готовых функций ----------


def test_no_forbidden_numpy_calls_in_source():
    """В модуле нет обращений вида np.mean / np.cov / ... и x.mean() / x.std()."""
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
    used = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not used & FORBIDDEN, used & FORBIDDEN


def test_works_when_numpy_stat_functions_are_broken(monkeypatch):
    """Даже если подменить np.mean и компанию, функции считают правильно."""
    x, y = DATASETS["normal"], DATASETS["normal"][::-1]
    expected = (np.mean(x), np.std(x), np.cov(x, y)[0, 1], np.corrcoef(x, y)[0, 1])

    def boom(*args, **kwargs):
        raise AssertionError("готовая функция NumPy вызвана")

    for name in ("mean", "average", "std", "var", "cov", "corrcoef"):
        monkeypatch.setattr(np, name, boom)
    close(
        (ns.mean(x), ns.std(x), ns.covariance(x, y), ns.pearson_correlation(x, y)),
        expected,
    )


# ---------- mean ----------


@pytest.mark.parametrize("name", DATASETS)
def test_mean_matches_numpy_and_statistics(name):
    x = DATASETS[name]
    close(ns.mean(x), np.mean(x))
    close(ns.mean(x), statistics.fmean(x.tolist()))


def test_mean_accepts_lists_and_ints():
    assert ns.mean([1, 2, 3, 4]) == 2.5
    assert isinstance(ns.mean([1, 2]), np.floating)


@pytest.mark.parametrize("axis", [None, 0, 1, 2, -1])
def test_mean_axis(axis):
    x = rng(6).normal(size=(4, 5, 6))
    close(ns.mean(x, axis=axis), np.mean(x, axis=axis))


def test_mean_float32_is_computed_in_float64():
    x = np.full(10_000_000, 0.1, dtype=np.float32)
    close(ns.mean(x), np.float64(np.float32(0.1)))


def test_mean_nan_propagates_like_numpy():
    assert np.isnan(ns.mean([1.0, np.nan, 3.0]))


# ---------- std ----------


@pytest.mark.parametrize("ddof", [0, 1])
@pytest.mark.parametrize("name", DATASETS)
def test_std_matches_numpy(name, ddof):
    x = DATASETS[name]
    close(ns.std(x, ddof=ddof), np.std(x, ddof=ddof))
    close(ns.var(x, ddof=ddof), np.var(x, ddof=ddof))


@pytest.mark.parametrize("name", DATASETS)
def test_std_matches_statistics(name):
    xs = DATASETS[name].tolist()
    close(ns.std(xs), statistics.pstdev(xs), rtol=1e-9)
    close(ns.std(xs, ddof=1), statistics.stdev(xs), rtol=1e-9)


def test_std_known_value():
    # классический пример: среднее 5, std генеральной совокупности ровно 2
    assert ns.std([2, 4, 4, 4, 5, 5, 7, 9]) == 2.0


def test_std_of_constant_is_zero():
    assert ns.std([7.5] * 100) == 0.0


@pytest.mark.parametrize("axis", [0, 1, -1])
@pytest.mark.parametrize("ddof", [0, 1])
def test_std_axis(axis, ddof):
    x = rng(7).normal(size=(30, 8))
    close(ns.std(x, axis=axis, ddof=ddof), np.std(x, axis=axis, ddof=ddof))


def test_std_is_stable_with_large_offset():
    noise = rng(8).normal(0, 1, 10_000)
    close(ns.std(noise + 1e9), np.std(noise), rtol=1e-6)


def test_std_shift_and_scale_invariance():
    x = DATASETS["normal"]
    close(ns.std(x + 1000), ns.std(x), rtol=1e-10)
    close(ns.std(-3 * x), 3 * ns.std(x))


# ---------- covariance ----------


@pytest.mark.parametrize("ddof", [0, 1])
@pytest.mark.parametrize("name", DATASETS)
def test_covariance_matches_numpy(name, ddof):
    x = DATASETS[name]
    y = x[::-1] * 0.5 + rng(9).normal(0, 1, x.size)
    close(ns.covariance(x, y, ddof=ddof), np.cov(x, y, ddof=ddof)[0, 1])


def test_covariance_matches_statistics():
    x, y = [1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 1, 2, 3, 1, 2, 3]
    close(ns.covariance(x, y), statistics.covariance(x, y))


def test_covariance_with_itself_is_variance():
    x = DATASETS["uniform"]
    close(ns.covariance(x, x), ns.var(x, ddof=1))
    close(ns.covariance(x, x, ddof=0), ns.var(x))


def test_covariance_is_symmetric_and_bilinear():
    x, y = DATASETS["normal"], rng(10).normal(size=1000)
    close(ns.covariance(x, y), ns.covariance(y, x))
    close(ns.covariance(2 * x + 5, y), 2 * ns.covariance(x, y), rtol=1e-10)


def test_covariance_with_constant_is_zero():
    assert ns.covariance([1, 2, 3], [4, 4, 4]) == 0.0


# ---------- pearson_correlation ----------


@pytest.mark.parametrize("name", DATASETS)
def test_pearson_matches_references(name):
    x = DATASETS[name]
    y = np.sin(x) + rng(11).normal(0, 0.5, x.size) if x.size > 2 else x[::-1]
    r = ns.pearson_correlation(x, y)
    close(r, np.corrcoef(x, y)[0, 1], rtol=1e-10)
    if x.size > 2:
        close(r, statistics.correlation(x.tolist(), y.tolist()), rtol=1e-10)


def test_pearson_matches_scipy():
    stats = pytest.importorskip("scipy.stats")
    x = DATASETS["normal"]
    y = 3 * x + rng(12).normal(0, 2, x.size)
    close(ns.pearson_correlation(x, y), stats.pearsonr(x, y).statistic)


@pytest.mark.parametrize(
    ("y_of_x", "expected"),
    [(lambda x: 3 * x + 1, 1.0), (lambda x: -0.1 * x + 7, -1.0)],
)
def test_pearson_perfect_linear(y_of_x, expected):
    x = DATASETS["uniform"]
    r = ns.pearson_correlation(x, y_of_x(x))
    close(r, expected)
    assert -1.0 <= r <= 1.0


def test_pearson_is_bounded_and_scale_invariant():
    x, y = DATASETS["normal"], rng(13).normal(size=1000)
    r = ns.pearson_correlation(x, y)
    assert -1.0 <= r <= 1.0
    close(ns.pearson_correlation(10 * x - 3, 0.01 * y + 1e6), r, rtol=1e-8)
    close(ns.pearson_correlation(-x, y), -r)


def test_pearson_independent_is_near_zero():
    a, b = rng(14).normal(size=(2, 200_000))
    assert abs(ns.pearson_correlation(a, b)) < 0.01


def test_pearson_constant_returns_nan_with_warning():
    with pytest.warns(RuntimeWarning, match="постоянна"):
        assert np.isnan(ns.pearson_correlation([1, 2, 3], [5, 5, 5]))


def test_pearson_huge_values_do_not_overflow():
    x = np.array([1e200, 2e200, 3e200, 5e200])
    with np.errstate(all="raise"):
        r = ns.pearson_correlation(x, x[::-1])
    close(r, np.corrcoef(x / 1e200, x[::-1] / 1e200)[0, 1])
    close(ns.pearson_correlation(x * 1e-300, x[::-1]), r)  # и с очень маленькими (1e-100)


# ---------- матрицы ----------


def test_covariance_and_correlation_matrices_match_numpy():
    data = rng(15).normal(size=(200, 5)) @ rng(16).normal(size=(5, 5))
    close(ns.covariance_matrix(data), np.cov(data, rowvar=False))
    close(ns.covariance_matrix(data, ddof=0), np.cov(data, rowvar=False, ddof=0))
    corr = ns.correlation_matrix(data)
    close(corr, np.corrcoef(data, rowvar=False))
    close(np.diag(corr), np.ones(5))
    close(corr, corr.T)


def test_matrix_entries_match_pairwise_functions():
    data = rng(17).normal(size=(50, 3))
    cov, corr = ns.covariance_matrix(data), ns.correlation_matrix(data)
    close(cov[0, 2], ns.covariance(data[:, 0], data[:, 2]))
    close(corr[1, 2], ns.pearson_correlation(data[:, 1], data[:, 2]))


def test_correlation_matrix_constant_column_warns():
    data = np.column_stack([np.arange(10.0), np.ones(10)])
    with pytest.warns(RuntimeWarning):
        corr = ns.correlation_matrix(data)
    assert np.isnan(corr[0, 1]) and np.isnan(corr[1, 1])
    close(corr[0, 0], 1.0)


# ---------- ошибки ----------


@pytest.mark.parametrize(
    ("call", "match"),
    [
        (lambda: ns.mean([]), "пустой"),
        (lambda: ns.std([]), "пустой"),
        (lambda: ns.std([1.0], ddof=1), "больше 1"),
        (lambda: ns.mean(np.zeros((3, 0)), axis=1), "пустой"),
        (lambda: ns.mean([1, 2], axis=1), "axis=1"),
        (lambda: ns.covariance([1, 2, 3], [1, 2]), "разной длины"),
        (lambda: ns.covariance([1], [2]), "больше 1"),
        (lambda: ns.covariance([[1, 2]], [[1, 2]]), "одномерными"),
        (lambda: ns.pearson_correlation([1], [2]), "минимум 2"),
        (lambda: ns.covariance_matrix([1, 2, 3]), "2D"),
        (lambda: ns.covariance_matrix([[1, 2]]), "наблюдений"),
        (lambda: ns.mean(["a", "b"]), "could not convert"),
    ],
)
def test_invalid_input_raises(call, match):
    with pytest.raises(ValueError, match=match):
        call()
