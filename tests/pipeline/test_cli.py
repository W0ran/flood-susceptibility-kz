import pytest

from pipeline.__main__ import STEPS, build_parser, load_step, main


def test_info_for_one_city(capsys):
    assert main(["info", "--city", "petropavl"]) == 0
    out = capsys.readouterr().out
    assert "EPSG:32642" in out and "Petropavl" in out


def test_info_for_all_cities(capsys):
    assert main(["info", "--city", "all"]) == 0
    out = capsys.readouterr().out
    for city in ("petropavl", "oral", "kulsary", "atyrau"):
        assert city in out


def test_alias_works(capsys):
    assert main(["info", "--city", "uralsk"]) == 0
    assert "oral" in capsys.readouterr().out


def test_unknown_city_returns_error(capsys):
    assert main(["info", "--city", "astana"]) == 2
    assert "Unknown city" in capsys.readouterr().err


def test_unknown_step_is_rejected():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["deploy", "--city", "oral"])


def test_every_step_names_its_task():
    for name, (module, func, task) in STEPS.items():
        assert module.startswith("pipeline.") and func and task.startswith("TG-"), name


def test_planned_step_explains_itself():
    with pytest.raises(SystemExit, match="TG-54"):
        load_step("dataset")


def test_factors_step_is_implemented():
    assert callable(load_step("factors"))
