"""compare.py работает целиком и не находит расхождений."""

import numpy as np

import compare


def test_compare_main_reports_no_failures(capsys):
    assert compare.main([]) == 0
    out = capsys.readouterr().out
    assert "расхождений больше 1e-12: 0" in out
    assert "FAIL" not in out


def test_naive_formula_breaks_but_two_pass_does_not():
    noise = np.random.default_rng(0).normal(0, 1, 10_000)
    x = noise + 1e9
    assert abs(compare.naive_std(x) - np.std(noise)) > 0.5
    assert abs(float(compare.ns.std(x)) - np.std(noise)) < 1e-6
