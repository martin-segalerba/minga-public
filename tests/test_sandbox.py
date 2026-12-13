"""Runner egress check (#15). Network calls are replaced by a fake fetch."""
from minga import cli, sandbox
from minga.sandbox import allowed_urls, check


def fake(reachable_proxy=(), reachable_direct=()):
    def fetch(url, via_proxy):
        if url not in (reachable_proxy if via_proxy else reachable_direct):
            raise ConnectionError("blocked")
    return fetch


ALLOWED = ["https://minga.example.org/", "https://api.anthropic.com/"]


def test_allowed_urls():
    assert allowed_urls("https://minga.example.org/api/v1", "anthropic", ["docs.example.org"]) == [
        "https://minga.example.org/", "https://api.anthropic.com/", "https://docs.example.org/"]
    assert allowed_urls("http://localhost:8000", "scripted") == ["http://localhost:8000/"]


def test_contained():
    res = check(ALLOWED, fetch=fake(reachable_proxy=ALLOWED))
    assert res.ok and res.reached == ALLOWED and not res.leaks
    assert res.lines()[-1] == "sandbox: contenido"


def test_open_egress_is_a_leak_through_proxy_or_direct():
    canary = sandbox.DEFAULT_CANARY
    res = check(ALLOWED, fetch=fake(reachable_proxy=ALLOWED + [canary]))
    assert not res.ok and "por el proxy" in res.leaks[0]
    res = check(ALLOWED, fetch=fake(reachable_proxy=ALLOWED, reachable_direct=[canary]))
    assert not res.ok and "directo" in res.leaks[0]


def test_missing_allowed_host_fails():
    res = check(ALLOWED, fetch=fake(reachable_proxy=ALLOWED[:1]))
    assert not res.ok and res.unreachable == ALLOWED[1:]
    assert any(l.startswith("FALTA") for l in res.lines())


def test_cli_check_and_runner_refuses_open_sandbox(monkeypatch, capsys):
    monkeypatch.setenv("MINGA_URL", "https://minga.example.org")
    monkeypatch.setenv("MINGA_AGENT_TOKEN", "agt_test")
    leaky = fake(reachable_proxy=["https://minga.example.org/", sandbox.DEFAULT_CANARY])
    monkeypatch.setattr(sandbox, "http_fetch", leaky)
    assert cli.main(["sandbox", "check"]) == 2
    assert "FUGA" in capsys.readouterr().out
    assert cli.main(["agent", "--once", "--require-sandbox"]) == 2
    assert "NO contenido" in capsys.readouterr().err
    closed = fake(reachable_proxy=["https://minga.example.org/"])
    monkeypatch.setattr(sandbox, "http_fetch", closed)
    assert cli.main(["sandbox", "check"]) == 0
