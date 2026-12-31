from __future__ import annotations


def test_legacy_e06_entry_is_closed_before_database_or_model(monkeypatch, capsys):
    from app import cli

    def forbidden(*args, **kwargs):
        raise AssertionError("legacy E06 must not initialize external execution")

    monkeypatch.setattr(cli, "Settings", forbidden)
    assert cli._e06_qwen_run() == 2
    assert "E06_LEGACY_BATCH_CLOSED" in capsys.readouterr().err
