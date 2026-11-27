import copy
import json
from pathlib import Path

import pytest

from json_merger import MergeError, load_json, main, merge, merge_all, merge_files

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def fx(*names):
    return [str(FIXTURES / n) for n in names]


# --- merge(): правила слияния ------------------------------------------------


def test_disjoint_keys_are_combined():
    assert merge({"a": 1}, {"b": 2}) == {"a": 1, "b": 2}


def test_scalar_conflict_last_wins():
    assert merge({"a": 1}, {"a": 2}) == {"a": 2}


def test_nested_objects_merge_recursively():
    assert merge({"n": {"x": 1, "y": 2}}, {"n": {"y": 20, "z": 30}}) == {"n": {"x": 1, "y": 20, "z": 30}}


def test_lists_are_replaced_not_concatenated():
    assert merge({"l": [1, 2, 3]}, {"l": [9]}) == {"l": [9]}


def test_empty_list_overrides():
    assert merge({"l": [1, 2]}, {"l": []}) == {"l": []}


def test_null_overrides_value():
    assert merge({"a": 1}, {"a": None}) == {"a": None}


def test_value_overrides_null():
    assert merge({"a": None}, {"a": {"x": 1}}) == {"a": {"x": 1}}


@pytest.mark.parametrize(
    "base, override",
    [
        ({"a": {"x": 1}}, {"a": "str"}),  # объект -> строка
        ({"a": "str"}, {"a": {"x": 1}}),  # строка -> объект
        ({"a": [1]}, {"a": {"x": 1}}),  # список -> объект
        ({"a": {"x": 1}}, {"a": [1]}),  # объект -> список
        ({"a": 1}, {"a": True}),  # число -> bool
    ],
)
def test_type_change_last_wins(base, override):
    assert merge(base, override) == override


def test_empty_object_does_not_erase():
    assert merge({"a": 1}, {}) == {"a": 1}
    assert merge({}, {"a": 1}) == {"a": 1}


def test_nested_empty_object_does_not_erase():
    assert merge({"n": {"x": 1}}, {"n": {}}) == {"n": {"x": 1}}


@pytest.mark.parametrize(
    "base, override",
    [({"a": 1}, [1, 2]), ([1, 2], {"a": 1}), ([1], [2]), ({"a": 1}, 42), ("s", None)],
)
def test_top_level_non_objects_last_wins(base, override):
    assert merge(base, override) == override


def test_key_order_first_seen_then_new():
    result = merge({"b": 1, "a": 1}, {"c": 1, "a": 2})
    assert list(result) == ["b", "a", "c"]


def test_inputs_are_not_mutated():
    base = {"n": {"x": [1, 2]}, "k": 1}
    override = {"n": {"y": {"deep": [3]}}}
    base_copy, override_copy = copy.deepcopy(base), copy.deepcopy(override)
    result = merge(base, override)
    result["n"]["x"].append(99)
    result["n"]["y"]["deep"].append(99)
    assert base == base_copy and override == override_copy


# --- merge_all(): N документов ------------------------------------------------


def test_merge_all_single_document_is_copy():
    doc = {"a": {"b": 1}}
    result = merge_all([doc])
    assert result == doc and result is not doc and result["a"] is not doc["a"]


def test_merge_all_empty_raises():
    with pytest.raises(ValueError, match="хотя бы один"):
        merge_all([])


def test_merge_all_three_way_order_matters():
    docs = [{"a": 1, "b": 1, "c": 1}, {"b": 2, "c": 2}, {"c": 3}]
    assert merge_all(docs) == {"a": 1, "b": 2, "c": 3}
    assert merge_all(reversed(docs)) == {"a": 1, "b": 1, "c": 1}


def test_same_file_twice_is_idempotent():
    assert merge_files(fx("base.json", "base.json")) == load_json(fx("base.json")[0])


# --- файлы-фикстуры ---------------------------------------------------------


def test_files_base_override():
    assert merge_files(fx("base.json", "override.json")) == {
        "a": 2,
        "nested": {"x": 1, "y": 20, "z": 30},
        "list": [9],
    }


def test_files_type_change_and_null():
    result = merge_files(fx("base.json", "override.json", "type_change.json", "null_value.json"))
    assert result == {"a": None, "nested": "now a string", "list": [9], "b": True}


def test_files_top_level_array_replaces_object():
    assert merge_files(fx("base.json", "top_array.json")) == [1, 2, 3]
    assert merge_files(fx("top_array.json", "base.json"))["a"] == 1


def test_files_top_level_scalar():
    assert merge_files(fx("base.json", "top_scalar.json")) == 42


def test_files_empty_object_keeps_previous():
    assert merge_files(fx("base.json", "empty_object.json")) == load_json(fx("base.json")[0])


def test_duplicate_keys_inside_one_file_last_wins():
    assert load_json(fx("duplicate_keys.json")[0]) == {"key": "second"}


def test_unicode_preserved():
    assert load_json(fx("unicode.json")[0]) == {"текст": "Привет, мир! 🌍", "emoji": "✓"}


def test_bom_is_accepted():
    assert load_json(fx("bom.json")[0]) == {"bom": True}


def test_deep_nesting():
    result = merge_files(fx("deep_a.json", "deep_b.json"))
    node = result
    for i in range(50):
        node = node["level"]
        assert node.get("depth") == i
    assert node == {"depth": 49, "leaf": "b"}


def test_examples_config_layers():
    result = merge_files([str(EXAMPLES / n) for n in ("defaults.json", "production.json", "local.json")])
    assert result["app"] == {"name": "ml-journey", "debug": True, "port": 80, "greeting": "Привет"}
    assert result["db"]["host"] == "db.prod.internal"
    assert result["db"]["options"] == {"timeout": 5, "ssl": True}
    assert result["features"] == ["auth", "logging", "metrics"]
    assert result["owner"] is None


# --- ошибки ввода -----------------------------------------------------------


@pytest.mark.parametrize(
    "name, message",
    [
        ("empty.json", "пустой"),
        ("whitespace.json", "пустой"),
        ("invalid.json", r"некорректный JSON \(строка 1"),
        ("nan.json", "NaN"),
        ("not_utf8.json", "UTF-8"),
        ("does_not_exist.json", "не найден"),
    ],
)
def test_bad_input_raises_merge_error(name, message):
    with pytest.raises(MergeError, match=message):
        load_json(str(FIXTURES / name))


def test_directory_raises_merge_error():
    with pytest.raises(MergeError, match="каталог"):
        load_json(str(FIXTURES))


def test_error_in_later_file_names_that_file():
    with pytest.raises(MergeError, match="invalid.json"):
        merge_files(fx("base.json", "invalid.json"))


# --- CLI -------------------------------------------------------------------


def test_cli_stdout(capsys):
    assert main(fx("base.json", "override.json")) == 0
    assert json.loads(capsys.readouterr().out) == {"a": 2, "nested": {"x": 1, "y": 20, "z": 30}, "list": [9]}


def test_cli_unicode_not_escaped(capsys):
    main(fx("unicode.json"))
    out = capsys.readouterr().out
    assert "Привет, мир! 🌍" in out and "\\u" not in out


def test_cli_compact_and_sorted(capsys):
    main(fx("override.json") + ["--indent", "0", "--sort-keys"])
    assert capsys.readouterr().out == '{"a": 2, "list": [9], "nested": {"y": 20, "z": 30}}\n'


def test_cli_output_file(tmp_path):
    out = tmp_path / "merged.json"
    assert main(fx("base.json", "override.json") + ["-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["a"] == 2


def test_cli_output_can_overwrite_an_input(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text('{"x": 1}')
    b.write_text('{"y": 2}')
    main([str(a), str(b), "-o", str(a)])
    assert json.loads(a.read_text()) == {"x": 1, "y": 2}


def test_cli_bad_file_exits_2_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "merged.json"
    with pytest.raises(SystemExit) as exc:
        main(fx("base.json", "invalid.json") + ["-o", str(out)])
    assert exc.value.code == 2
    assert "invalid.json" in capsys.readouterr().err
    assert not out.exists()


def test_cli_no_files_exits_2():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_cli_negative_indent_exits_2():
    with pytest.raises(SystemExit) as exc:
        main(fx("base.json") + ["--indent", "-1"])
    assert exc.value.code == 2
