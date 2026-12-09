import json
from pathlib import Path

import pytest

from codereview.cli import main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
VULNERABLE = str(EXAMPLES / "01-sql-injection.diff")
CLEAN = str(EXAMPLES / "03-clean-refactor.diff")


def test_text_report_on_vulnerable_diff(capsys):
    code = main(["--diff", VULNERABLE, "--provider", "mock"])
    captured = capsys.readouterr()
    assert code == 0
    assert "file(s) reviewed" in captured.out
    assert "hardcoded-secret" in captured.out


def test_fail_on_high_exits_one(capsys):
    code = main(["--diff", VULNERABLE, "--provider", "mock", "--fail-on", "high"])
    capsys.readouterr()
    assert code == 1


def test_fail_on_critical_passes_when_none_are_critical(capsys):
    code = main(["--diff", VULNERABLE, "--provider", "mock", "--fail-on", "critical"])
    capsys.readouterr()
    assert code == 0


def test_json_report_is_valid_json(capsys):
    code = main(["--diff", VULNERABLE, "--provider", "mock", "--format", "json"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["summary"]["total"] > 0
    assert payload["files"][0]["path"] == "api/reports.py"
    assert all("severity" in item for item in payload["annotations"])


def test_markdown_report(capsys):
    code = main(["--diff", VULNERABLE, "--provider", "mock", "--format", "markdown"])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.out.startswith("# AI code review")
    assert "| Severity | Findings |" in captured.out


def test_clean_diff_has_no_findings(capsys):
    code = main(["--diff", CLEAN, "--provider", "mock", "--format", "json"])
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["annotations"] == []


def test_writes_report_to_file(tmp_path, capsys):
    target = tmp_path / "report.md"
    code = main(
        ["--diff", VULNERABLE, "--provider", "mock", "--format", "markdown", "--out", str(target)]
    )
    capsys.readouterr()
    assert code == 0
    assert target.read_text().startswith("# AI code review")


def test_missing_diff_file_exits_two(capsys):
    code = main(["--diff", "/nonexistent/nope.diff", "--provider", "mock"])
    captured = capsys.readouterr()
    assert code == 2
    assert "cannot read diff" in captured.err


def test_empty_diff_exits_two(tmp_path, capsys):
    empty = tmp_path / "empty.diff"
    empty.write_text("")
    code = main(["--diff", str(empty), "--provider", "mock"])
    captured = capsys.readouterr()
    assert code == 2
    assert "diff is empty" in captured.err


def test_show_routing(capsys):
    code = main(["--show-routing"])
    captured = capsys.readouterr()
    assert code == 0
    assert "security" in captured.out
    assert "anthropic" in captured.out


def test_requested_provider_without_key_is_reported(capsys, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    code = main(["--diff", VULNERABLE, "--provider", "openai"])
    captured = capsys.readouterr()
    assert code == 2
    assert "not configured" in captured.err
