"""`minga agent` reaches the runner (#46: --cmd used to shadow the subcommand)."""
from minga import cli, runner


class FakeRunner:
    seen = {}

    def __init__(self, client, brain, local_cap_usd):
        FakeRunner.seen = {"brain": brain, "cap": local_cap_usd}
        self.log = []

    def run_once(self):
        return None


def test_agent_command_brain_runs(monkeypatch, capsys):
    monkeypatch.setenv("MINGA_AGENT_TOKEN", "agt_test")
    monkeypatch.setattr(runner, "Runner", FakeRunner)
    assert cli.main(["agent", "--brain", "command", "--cmd", "instinct run --stdin", "--once",
                     "--local-cap-usd", "2"]) == 0
    assert FakeRunner.seen["brain"].cmd == ["instinct", "run", "--stdin"]
    assert FakeRunner.seen["cap"] == 2.0
    assert '"task": null' in capsys.readouterr().out
