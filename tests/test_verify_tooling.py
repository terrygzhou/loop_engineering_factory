"""
Tests for VERIFY's pytest run (verify_tooling._run_test_infrastructure).

The VERIFY gate counts ``failures`` on each tool result; the pytest result
never set it, so a generated project's failing (or uncollectable) test
suite could not fail VERIFY. These run a real pytest subprocess on a tiny
project in tmp_path.
"""

from unittest.mock import MagicMock

from graph.nodes.verify_tooling import _run_test_infrastructure


def _project(tmp_path, test_body: str):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_sample.py").write_text(test_body)
    return str(tmp_path)


def _run(project_path):
    return _run_test_infrastructure(project_path, lambda _e: None, MagicMock())[
        "pytest"
    ]


def test_failing_suite_reports_failures(tmp_path):
    result = _run(_project(tmp_path, "def test_bad():\n    assert False\n"))
    assert result["failures"] > 0, result


def test_passing_suite_reports_no_failures(tmp_path):
    result = _run(_project(tmp_path, "def test_ok():\n    assert True\n"))
    assert result["failures"] == 0, result
