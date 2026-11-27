import pytest

from csv_stats import column_stats, compute_stats, main, parse_number, read_columns


@pytest.mark.parametrize(
    "raw, expected",
    [("42", 42), (" -7 ", -7), ("3.5", 3.5), ("1e3", 1000.0), ("abc", None), ("nan", None), ("inf", None)],
)
def test_parse_number(raw, expected):
    assert parse_number(raw) == expected


def test_int_column():
    s = column_stats("x", ["1", "2", "3", "6"])
    assert (s.dtype, s.count, s.missing, s.minimum, s.maximum, s.mean) == ("int", 4, 0, 1, 6, 3.0)


def test_float_column_with_missing():
    s = column_stats("x", ["1.5", "", "NA", "2", " "])
    assert s.dtype == "float"
    assert s.missing == 3
    assert s.minimum == 1.5 and s.maximum == 2
    assert s.mean == pytest.approx(1.75)


def test_str_column():
    s = column_stats("sex", ["male", "female", "male", ""])
    assert s.dtype == "str"
    assert s.missing == 1
    assert s.unique == 2 and s.top == "male"
    assert s.minimum is None and s.mean is None


def test_mixed_numbers_and_text_is_str():
    assert column_stats("x", ["1", "two", "3"]).dtype == "str"


def test_all_missing_column():
    s = column_stats("x", ["", "nan"])
    assert (s.dtype, s.count, s.missing) == ("empty", 0, 2)


def test_read_columns_pads_short_rows(tmp_path):
    p = tmp_path / "data.csv"
    p.write_text("a,b,c\n1,2,3\n4,5\n\n7,8,9\n")
    cols = read_columns(str(p))
    assert cols == {"a": ["1", "4", "7"], "b": ["2", "5", "8"], "c": ["3", "", "9"]}
    stats = {s.name: s for s in compute_stats(cols)}
    assert stats["c"].missing == 1


def test_read_columns_custom_delimiter(tmp_path):
    p = tmp_path / "data.csv"
    p.write_text("a;b\n1;x\n")
    assert read_columns(str(p), delimiter=";") == {"a": ["1"], "b": ["x"]}


def test_empty_file_raises(tmp_path):
    p = tmp_path / "empty.csv"
    p.write_text("")
    with pytest.raises(ValueError, match="пустой"):
        read_columns(str(p))


def test_main_prints_table(tmp_path, capsys):
    p = tmp_path / "data.csv"
    p.write_text("age,name\n10,Ann\n,Bob\n30,Ann\n")
    assert main([str(p)]) == 0
    out = capsys.readouterr().out
    assert "Строк: 3, колонок: 2" in out
    assert "age" in out and "int" in out and "1 (33.3%)" in out
    assert "Ann" in out


def test_main_missing_file_exits_2(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["/no/such/file.csv"])
    assert exc.value.code == 2
    assert "не найден" in capsys.readouterr().err
