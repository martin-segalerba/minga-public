"""Example data for the demo server (issue #97)."""
import os
import stat

from fastapi.testclient import TestClient

from minga import cli
from minga.api import create_app
from minga.demo_data import MARKER, seed, write_logins


def _login(p, login, password, area):
    http = TestClient(create_app(p, cookie_secure=False))
    path = "/approve/login" if area == "Voluntario" else "/ngo/login"
    r = http.post(path, data={"login": login, "password": password})
    assert r.status_code == 200, r.text
    return http


def test_seed_fills_every_screen_and_runs_once(world, tmp_path):
    p = world.p
    before = p.db.conn.execute("SELECT id, name FROM organizations").fetchall()
    result = seed(p)
    assert result["organizations"] == 4 and result["volunteers"] == 5 and result["projects"] == 5
    assert seed(p) == {"skipped": True}

    rows = p.db.conn.execute("SELECT o.name, p.status FROM projects p JOIN organizations o ON o.id=p.org_id").fetchall()
    states = {r["status"] for r in rows}
    assert {"published", "awaiting_approval", "in_progress", "planning"} <= states
    assert all(r["name"].endswith("(demo)") for r in rows)
    # nothing that was there before changed
    assert all(p.db.conn.execute("SELECT name FROM organizations WHERE id=?", (r["id"],)).fetchone()["name"] == r["name"]
               for r in before)
    # every person is fictional
    emails = [r["email"] for r in p.db.conn.execute("SELECT email FROM principals WHERE email IS NOT NULL")]
    assert emails and all(e.endswith("example.org") for e in emails)
    assert p.db.conn.execute("SELECT COUNT(*) FROM notifications WHERE status='pending'").fetchone()[0] == 0
    # work in progress keeps its lease while the demo is recorded
    assert p.db.conn.execute("SELECT COUNT(*) FROM tasks WHERE status='claimed' AND lease_expires_at<?",
                             (p.now(),)).fetchone()[0] == 0

    logins = {x["name"]: x for x in result["logins"]}
    lucia = logins["Lucía Medina"]
    http = _login(p, lucia["login"], lucia["password"], "Voluntario")
    perfil = http.get("/approve/perfil").text
    assert "1 borrador de tu agente espera tu revisión" in perfil
    assert "Instinct" in perfil and "Claude" in perfil and "Aceptada" in perfil
    for page in ("/approve", "/approve/conectar"):
        assert http.get(page).status_code == 200

    tinta = next(x for x in result["logins"] if "Tinta Fresca" in x["name"])
    ngo = _login(p, tinta["login"], tinta["password"], "ONG")
    panel = ngo.get("/ngo")
    assert panel.status_code == 200 and "Campaña de socios 2027" in panel.text


def test_write_logins_is_private_and_never_overwrites(tmp_path):
    path = str(tmp_path / "logins.txt")
    write_logins(path, [{"area": "ONG", "name": "Demo", "login": "a@example.org", "password": "x" * 12}])
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    try:
        write_logins(path, [])
    except FileExistsError:
        pass
    else:
        raise AssertionError("overwrote the logins file")


def test_cli_seed_demo_prints_no_password(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MINGA_DB", str(tmp_path / "m.db"))
    monkeypatch.setenv("MINGA_PUBLISH_DIR", str(tmp_path / "pub"))
    monkeypatch.setenv("MINGA_MAIL_TRANSPORT", "memory")
    logins = tmp_path / "logins.txt"
    assert cli.main(["seed-demo", "--logins-file", str(logins)]) == 0
    out = capsys.readouterr().out
    text = logins.read_text()
    passwords = [line.split(": ", 1)[1] for line in text.splitlines() if "contraseña" in line]
    assert len(passwords) == 9 and not any(pw in out for pw in passwords)
    assert MARKER not in out
    # Already loaded: nothing to do, and the logins file is left alone.
    assert cli.main(["seed-demo", "--logins-file", str(logins)]) == 0
    assert "nothing to do" in capsys.readouterr().out and logins.read_text() == text


def test_cli_refuses_to_overwrite_logins_on_a_new_database(tmp_path, monkeypatch):
    monkeypatch.setenv("MINGA_DB", str(tmp_path / "m.db"))
    monkeypatch.setenv("MINGA_PUBLISH_DIR", str(tmp_path / "pub"))
    monkeypatch.setenv("MINGA_MAIL_TRANSPORT", "memory")
    logins = tmp_path / "logins.txt"
    logins.write_text("ya estaba")
    assert cli.main(["seed-demo", "--logins-file", str(logins)]) == 1
    assert logins.read_text() == "ya estaba"


def test_living_document_example(world):
    """#112: a workspace project with authorship, a proposal waiting, a line
    comment and an agent waiting for the NGO's answer."""
    from minga.demo_data import WORKSPACE_MARKER, _member_of, seed_workspace
    p = world.p
    assert seed_workspace(p)["skipped"]  # needs the rest of the example data first
    seed(p)
    assert seed_workspace(p) == {"skipped": True}
    proj = p._one("SELECT * FROM projects WHERE title=?", (WORKSPACE_MARKER,))
    ngo = _member_of(p, "Red Vecinal Las Acacias (demo)")
    status = sorted(x["status"] for x in p.project_proposals(ngo, proj["id"]))
    assert status == ["accepted", "reviewed"]
    doc = p.project_documents(ngo, proj["id"])[0]
    blame = p.document_blame(ngo, doc["id"])["que-hicimos"]
    assert len(blame) == 3 and "ferias" in blame[0]["text"] and blame[0]["by"] == "agente de Tomás Ríos"
    room = p.room(ngo, proj["id"])
    assert len(room["waiting"]) == 1 and len(room["threads"]) == 4
    assert p.tasks_waiting_answer(ngo) == {proj["id"]: 1}
    assert p.db.conn.execute("SELECT COUNT(*) FROM tasks WHERE status='claimed' AND lease_expires_at<?",
                             (p.now(),)).fetchone()[0] == 0


def test_room_and_document_read_well(world):
    """#122: thread tabs without bullets, room dates like the rest of the
    site, and a version note that says the section once and ends in a period."""
    import re
    from minga.demo_data import WORKSPACE_MARKER
    from minga.proposals import _proposal_message
    assert _proposal_message("Qué hicimos", "Qué hicimos") == "Propuesta para «Qué hicimos»"
    assert _proposal_message("Cifras", "Números del año") == "Propuesta para «Números del año» (tarea «Cifras»)"
    p = world.p
    res = seed(p)
    x = next(v for v in res["logins"] if "Las Acacias" in v["name"])
    http = TestClient(create_app(p, cookie_secure=False))
    assert http.post("/ngo/login", data={"login": x["login"], "password": x["password"], "code": ""},
                     follow_redirects=False).status_code in (302, 303)
    pid = p._one("SELECT id FROM projects WHERE title=?", (WORKSPACE_MARKER,))["id"]
    doc = p._one("SELECT id FROM documents WHERE project_id=?", (pid,))["id"]
    sala = http.get(f"/ngo/projects/{pid}/sala?hilo={doc}:agradecimientos").text
    assert re.search(r"Pregunta · \d{1,2} [a-z]{3} \d\d:\d\d", sala)
    assert not re.search(r"Pregunta · \d{4}-\d\d-\d\d", sala)
    assert 'class="fila hilos"' in sala
    page = http.get(f"/ngo/projects/{pid}/docs/{doc}").text
    assert "Propuesta para «Qué hicimos». Pasá el mouse" in page
    assert "» en «" not in page


def test_busy_paste_agent_says_why_it_sees_no_tasks(world):
    """#124: an agent at its limit used to say «no hay tareas» while some fit."""
    from minga.paste_web import board_body
    p = world.p
    seed(p)
    busy = p._all("SELECT a.id, a.operator_id FROM agents a WHERE a.connection='paste' AND (SELECT COUNT(*) "
                  "FROM tasks t WHERE t.claimed_by=a.id AND t.status='claimed') >= a.max_concurrent")
    assert busy
    found = False
    for a in busy:
        from minga.platform import Actor
        vol = Actor(kind="volunteer", id=a["operator_id"], channel="web")
        board = p.paste_board(vol, a["id"])
        if board["waiting_for_slot"]:
            found = True
            html = board_body(board, "x")
            assert "pero ya tiene una en curso" in html and "no hay tareas" not in html
    assert found
