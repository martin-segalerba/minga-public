"""The Fly.io config (#51) stays consistent with the image and the app."""
import pathlib
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_fly_toml_matches_the_image():
    cfg = tomllib.loads((ROOT / "fly.toml").read_text())
    docker = (ROOT / "Dockerfile").read_text()
    svc = cfg["http_service"]
    assert f"--port\", \"{svc['internal_port']}\"" in docker
    assert svc["force_https"] is True
    assert svc["auto_stop_machines"] == "off" and svc["min_machines_running"] == 1
    assert svc["checks"][0]["path"] == "/health"
    assert cfg["mounts"]["destination"] == cfg["env"]["MINGA_DATA_DIR"] == "/data"
    assert 1 <= cfg["mounts"]["snapshot_retention"] <= 60
    assert cfg["env"]["MINGA_CLIENT_IP_HEADER"] == "fly-client-ip"


def test_no_secrets_in_fly_toml():
    env = tomllib.loads((ROOT / "fly.toml").read_text())["env"]
    assert not any(k.endswith(("KEY", "TOKEN", "SECRET", "PASSWORD", "CERT")) for k in env)


def test_entrypoint_keeps_data_on_the_volume():
    run = (ROOT / "deploy" / "run.sh").read_text()
    for var in ("MINGA_DB", "MINGA_STORAGE_DIR", "MINGA_PUBLISH_DIR", "MINGA_OUTBOX_DIR"):
        assert f'export {var}="${{{var}:-$DATA/' in run
    assert "setpriv" in run and (ROOT / ".dockerignore").read_text().splitlines().count("*.db") == 1
