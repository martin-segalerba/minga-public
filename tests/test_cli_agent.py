"""`minga agent` reaches the runner (#46: --cmd used to shadow the subcommand)."""
from minga import cli, runner


class FakeRunner:
    seen = {}

    def __init__(self, client, brain, max_tasks, on_log=None):
        FakeRunner.seen = {"brain": brain, "max_tasks": max_tasks, "live_log": callable(on_log)}
        self.log = []

    def run_once(self):
        return None


def test_agent_command_brain_runs(monkeypatch, capsys):
    monkeypatch.setenv("MINGA_AGENT_TOKEN", "agt_test")
    monkeypatch.setattr(runner, "Runner", FakeRunner)
    assert cli.main(["agent", "--brain", "command", "--cmd", "instinct run --stdin", "--once",
                     "--max-tasks", "2"]) == 0
    assert FakeRunner.seen["brain"].cmd == ["instinct", "run", "--stdin"]
    assert FakeRunner.seen["max_tasks"] == 2
    assert '"task": null' in capsys.readouterr().out
