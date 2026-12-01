import json
import logging

import pytest

from myinvoices.observability.logging import configure_logging


def test_json_logging_renders_json_lines(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_logs=True)
    logging.getLogger("some.library").warning("hello %s", "world")
    entry = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert entry["event"] == "hello world"
    assert entry["level"] == "warning"


def test_console_logging_is_not_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_logs=False)
    logging.getLogger("some.library").info("plain message")
    out = capsys.readouterr().out
    assert "plain message" in out
    assert not out.strip().startswith("{")


def test_log_level_is_respected(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("ERROR", json_logs=True)
    logging.getLogger("some.library").warning("hidden")
    assert capsys.readouterr().out == ""
