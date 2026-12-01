import json
from types import SimpleNamespace

from nfl import hepsi


def test_hepsi_runs_all_tasks_in_order_and_records_quick_summary(tmp_path, monkeypatch):
    commands = []

    def run(command, **kwargs):
        commands.append((command, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(hepsi, "OUT", tmp_path)
    monkeypatch.setattr(hepsi.subprocess, "run", run)

    assert hepsi.main(["--quick"]) == 0

    assert [command[0][2] for command in commands] == [module for _, module in hepsi.TASKS]
    assert all("--quick" in command[0] for command in commands)
    assert commands[0][0][-2:] == ["--cnn-epochs", "2"]
    assert all(command[1]["cwd"] == hepsi.ROOT for command in commands)

    summary = json.loads((tmp_path / "calisma_ozeti.json").read_text(encoding="utf-8"))
    assert summary["status"] == "success"
    assert summary["success"] is True
    assert summary["quick"] is True
    assert [task["success"] for task in summary["tasks"]] == [True] * len(hepsi.TASKS)
    assert all(task["seconds"] >= 0 for task in summary["tasks"])


def test_hepsi_stops_at_failed_task_and_persists_failure(tmp_path, monkeypatch, capsys):
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return SimpleNamespace(returncode=7 if len(commands) == 2 else 0)

    monkeypatch.setattr(hepsi, "OUT", tmp_path)
    monkeypatch.setattr(hepsi.subprocess, "run", run)

    assert hepsi.main([]) == 1

    assert len(commands) == 2
    summary = json.loads((tmp_path / "calisma_ozeti.json").read_text(encoding="utf-8"))
    assert summary["status"] == "failed"
    assert summary["success"] is False
    assert [task["success"] for task in summary["tasks"]] == [True, False]
    assert summary["tasks"][1]["returncode"] == 7
    assert "ileri_tahmin adımı başarısız oldu" in capsys.readouterr().err
