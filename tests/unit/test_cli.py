from __future__ import annotations

import json

import pytest

from reglane import cli


def test_unexpected_select_failure_is_json_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    def unexpected(**_arguments: object) -> object:
        raise RuntimeError("sensitive internal detail")

    monkeypatch.setattr(cli, "run_selection", unexpected)
    exit_code = cli.main(["select", "--changed-file", "safe.py", "--json"])
    captured = capfd.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 3
    assert payload["result"] == "FAIL"
    assert payload["lane"] == "full"
    assert payload["source_mode"] == "override"
    assert payload["errors"] == ["internal_error"]
    assert "sensitive internal detail" not in captured.out
    assert captured.err == ""


def test_unexpected_validation_failure_uses_validation_contract(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_run_validation", lambda _arguments: 1 / 0)
    exit_code = cli.main(["validate-config", "--json"])
    captured = capfd.readouterr()
    assert exit_code == 3
    assert json.loads(captured.out) == {
        "schema_version": "1",
        "kind": "validation",
        "result": "FAIL",
        "exit_code": 3,
        "errors": ["internal_error"],
    }
