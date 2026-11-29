"""Базовые статистики на чистом NumPy: mean, std, covariance, pearson_correlation.

Готовые функции NumPy для статистик (np.mean, np.average, np.std, np.var, np.cov,
np.corrcoef и их nan-варианты) не используются. Из NumPy берутся только
примитивы: np.sum, np.sqrt, арифметика массивов и матричное умножение `@`.

Все функции считают в float64 и используют двухпроходный алгоритм:
сначала среднее, потом сумма квадратов отклонений от него. Формула
E[x²] − E[x]² короче, но на данных с большим смещением (например, 1e9 + шум)
теряет все значащие цифры, см. compare.py.
"""

import warnings

import numpy as np
from numpy.typing import ArrayLike

Result = np.float64 | np.ndarray


def _as_float_array(x: ArrayLike, name: str = "x") -> np.ndarray:
    arr = np.asarray(x, dtype=np.float64)
    if arr.size == 0:
        raise ValueError(f"{name}: пустой массив")
    return arr


def _count(arr: np.ndarray, axis: int | None) -> int:
    """Число элементов, по которым идёт усреднение."""
    if axis is None:
        return arr.size
    if not -arr.ndim <= axis < arr.ndim:
        raise ValueError(f"axis={axis} вне диапазона для массива размерности {arr.ndim}")
    return arr.shape[axis]


def _mean(arr: np.ndarray, axis: int | None, keepdims: bool = False) -> Result:
    # оси нулевой длины быть не может: пустые массивы отсекает _as_float_array
    n = _count(arr, axis)  # до np.sum, чтобы неверный axis дал понятную ошибку
    return np.sum(arr, axis=axis, keepdims=keepdims) / n


def mean(x: ArrayLike, axis: int | None = None) -> Result:
    """Среднее арифметическое: sum(x) / n.

    axis=None — по всем элементам, иначе вдоль указанной оси (как np.mean).
    """
    return _mean(_as_float_array(x), axis)


def var(x: ArrayLike, axis: int | None = None, ddof: int = 0) -> Result:
    """Дисперсия: sum((x - mean)²) / (n - ddof).

    ddof=0 — дисперсия генеральной совокупности (по умолчанию, как np.var),
    ddof=1 — несмещённая выборочная оценка.
    """
    arr = _as_float_array(x)
    n = _count(arr, axis)
    if n - ddof <= 0:
        raise ValueError(f"нужно больше {ddof} значений для ddof={ddof}, получено {n}")
    deviations = arr - _mean(arr, axis, keepdims=True)
    return np.sum(deviations * deviations, axis=axis) / (n - ddof)


def std(x: ArrayLike, axis: int | None = None, ddof: int = 0) -> Result:
    """Стандартное отклонение: sqrt(var). ddof — как в np.std (по умолчанию 0)."""
    return np.sqrt(var(x, axis=axis, ddof=ddof))


def _paired(x: ArrayLike, y: ArrayLike) -> tuple[np.ndarray, np.ndarray]:
    xa, ya = _as_float_array(x, "x"), _as_float_array(y, "y")
    if xa.ndim != 1 or ya.ndim != 1:
        raise ValueError("x и y должны быть одномерными (для матриц есть covariance_matrix)")
    if xa.shape != ya.shape:
        raise ValueError(f"x и y разной длины: {xa.size} и {ya.size}")
    return xa, ya


def covariance(x: ArrayLike, y: ArrayLike, ddof: int = 1) -> np.float64:
    """Ковариация двух выборок: sum((x - mx)(y - my)) / (n - ddof).

    ddof=1 по умолчанию, как в np.cov и statistics.covariance (выборочная оценка).
    Обратите внимание: у std по умолчанию ddof=0, как в np.std. Так устроен сам NumPy.
    """
    xa, ya = _paired(x, y)
    n = xa.size
    if n - ddof <= 0:
        raise ValueError(f"нужно больше {ddof} значений для ddof={ddof}, получено {n}")
    return np.sum((xa - _mean(xa, None)) * (ya - _mean(ya, None))) / (n - ddof)


def _warn_constant() -> None:
    warnings.warn(
        "одна из выборок постоянна: стандартное отклонение 0, корреляция не определена",
        RuntimeWarning,
        stacklevel=3,
    )


def pearson_correlation(x: ArrayLike, y: ArrayLike) -> np.float64:
    """Коэффициент корреляции Пирсона: cov(x, y) / (std(x) · std(y)).

    Знаменатели (n - ddof) в числителе и знаменателе сокращаются, поэтому считаем
    r = Σ(dx·dy) / (sqrt(Σdx²) · sqrt(Σdy²)). r не зависит от масштаба, поэтому
    отклонения сначала делятся на max|dx| и max|dy|: квадраты не переполнятся даже на 1e200.
    Если одна из выборок постоянна, возвращается nan с RuntimeWarning (как np.corrcoef).
    """
    xa, ya = _paired(x, y)
    if xa.size < 2:
        raise ValueError("для корреляции нужно минимум 2 значения")
    dx = xa - _mean(xa, None)
    dy = ya - _mean(ya, None)
    scale_x, scale_y = np.max(np.abs(dx)), np.max(np.abs(dy))
    if scale_x == 0 or scale_y == 0:
        _warn_constant()
        return np.float64(np.nan)
    dx, dy = dx / scale_x, dy / scale_y
    r = np.sum(dx * dy) / (np.sqrt(np.sum(dx * dx)) * np.sqrt(np.sum(dy * dy)))
    # из-за округления |r| может выйти за 1 на ~1e-16
    return np.clip(r, -1.0, 1.0)


def _as_matrix(data: ArrayLike) -> np.ndarray:
    arr = _as_float_array(data, "data")
    if arr.ndim != 2:
        raise ValueError(
            f"нужна 2D-матрица (строки — наблюдения, столбцы — признаки), получено ndim={arr.ndim}"
        )
    return arr


def covariance_matrix(data: ArrayLike, ddof: int = 1) -> np.ndarray:
    """Ковариационная матрица признаков: Xcᵀ·Xc / (n - ddof).

    data: строки — наблюдения, столбцы — признаки (как np.cov(data, rowvar=False)).
    """
    arr = _as_matrix(data)
    n = arr.shape[0]
    if n - ddof <= 0:
        raise ValueError(f"нужно больше {ddof} наблюдений для ddof={ddof}, получено {n}")
    centered = arr - _mean(arr, 0, keepdims=True)
    return centered.T @ centered / (n - ddof)


def correlation_matrix(data: ArrayLike) -> np.ndarray:
    """Матрица корреляций Пирсона признаков (как np.corrcoef(data, rowvar=False))."""
    cov = covariance_matrix(data)
    sd = np.sqrt(np.diag(cov))
    with np.errstate(divide="ignore", invalid="ignore"):
        corr = cov / np.outer(sd, sd)
    if np.any(sd == 0):
        _warn_constant()
    return np.clip(corr, -1.0, 1.0)
