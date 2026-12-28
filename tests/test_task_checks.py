"""Small tasks in the open task format, accepted by their own checks (#153, #154)."""
import json

import pytest
from fastapi.testclient import TestClient

from minga import checks, task_format
from minga.api import create_app
from minga.errors import Forbidden, Invalid

CSV_TASK = {
    "format": "minga-task/v1",
    "title": "Donations of the week as a table",
    "instructions": "Turn the WhatsApp notes below into one row per donation.",
    "input": "lunes: 12 kg de arroz (panaderia)\nmartes: 5 kg de fideos",
    "output": "csv",
    "skills": ["data"],
    "cause": "poverty",
    "checks": [
        {"type": "csv", "columns": ["date", "item", "kg", "donor"], "numeric": ["kg"], "min_rows": 2},
        {"type": "not_contains", "phrases": ["DNI"]},
    ],
}
GOOD = "date,item,kg,donor\n2026-12-21,arroz,12,Panadería\n2026-12-22,fideos,5,\n"
BAD = "date,item,kg,donor\n2026-12-21,arroz,doce,Panadería\n"


# ------------------------------------------------------------------ checks
@pytest.mark.parametrize("check,text,ok", [
    ({"type": "words", "min": 3, "max": 5}, "one two three four", True),
    ({"type": "words", "min": 3}, "one two", False),
    ({"type": "words", "max": 2}, "one two three", False),
    ({"type": "max_chars", "value": 5}, "123456", False),
    ({"type": "contains", "all": ["Saturday", "10 AM"]}, "Open on saturday at 10 am.", True),
    ({"type": "contains", "all": ["Saturday"]}, "Open on Sunday.", False),
    ({"type": "contains", "any": ["adopt", "foster"]}, "You can foster a dog.", True),
    ({"type": "not_contains", "phrases": ["guaranteed"]}, "Results guaranteed!", False),
    ({"type": "headings", "required": ["Who we are", "How to help"]}, "# Who we are\nx\n## How to help\ny", True),
    ({"type": "headings", "required": ["How to help"]}, "How to help\n-----", False),
    ({"type": "json", "required": ["name", "phone"], "min_items": 2},
     '[{"name":"a","phone":"1"},{"name":"b","phone":"2"}]', True),
    ({"type": "json", "required": ["name"]}, '{"nombre": "a"}', False),
    ({"type": "json", "required": []}, "not json", False),
    ({"type": "json", "required": ["a"]}, '```json\n{"a": 1}\n```', True),
    ({"type": "csv", "columns": ["kg"], "numeric": ["kg"]}, "kg\ndoce\n", False),
    ({"type": "csv", "columns": ["kg"], "numeric": ["kg"]}, 'kg\n"12,5"\n', True),
    ({"type": "csv", "columns": ["a", "b"]}, "a\n1\n", False),
])
def test_each_check_type(check, text, ok):
    report = checks.run(checks.normalize([check]), text)
    assert report["passed"] is ok
    assert report["results"][0]["detail"]


@pytest.mark.parametrize("bad", [
    [{"type": "regex", "pattern": ".*"}],  # no regular expressions: nothing that can hang the server
    [{"type": "words"}],
    [{"type": "words", "min": 5, "max": 2}],
    [{"type": "contains"}],
    [{"type": "csv", "columns": ["a"], "numeric": ["b"]}],
    [{"type": "max_chars", "value": 5, "code": "print(1)"}],
    [{"type": "words", "min": True}],
    "words",
])
def test_bad_checks_are_refused(bad):
    with pytest.raises(checks.CheckError):
        checks.normalize(bad)


def test_report_counts_and_summary():
    cs = checks.normalize(CSV_TASK["checks"])
    r = checks.run(cs, BAD)
    assert (r["passed"], r["passed_count"], r["total"]) == (False, 1, 2)
    assert "has 1 rows, needs at least 2" in checks.summary(r)


# ------------------------------------------------------------------ format
def test_format_parses_and_defaults():
    t = task_format.parse({"format": "minga-task/v1", "title": "Short bio",
                           "instructions": "Write a short bio of the NGO.",
                           "checks": [{"type": "words", "max": 80}]})
    assert t["output"] == "markdown" and t["skills"] == ["writing"] and t["license"] == "CC-BY-4.0"


@pytest.mark.parametrize("change", [
    {"format": "minga-task/v2"}, {"title": "x"}, {"output": "pdf"}, {"checks": []}, {"skills": []},
    {"run": "rm -rf /"},
])
def test_format_errors(change):
    with pytest.raises(task_format.TaskFormatError):
        task_format.parse({**CSV_TASK, **change})


def test_examples_in_repo_are_valid():
    import pathlib
    files = sorted(pathlib.Path(__file__).parent.parent.joinpath("examples", "tasks").glob("*.json"))
    assert files
    for f in files:
        task_format.parse(json.loads(f.read_text()))


# ------------------------------------------------------------------ flow
def _setup(world):
    org, member = world.org(causes=["poverty"])
    agent, _ = world.agent(["data"])
    out = world.p.publish_task(member, CSV_TASK)
    return member, agent, out["task"]["id"], out["project"]["id"]


def test_publish_flow_fail_then_pass_with_attribution(world):
    p = world.p
    member, agent, tid, pid = _setup(world)
    listed = {t["id"]: t for t in p.available_tasks(agent)}
    assert listed[tid]["checks"][0].startswith("CSV with columns date, item, kg, donor")
    p.claim(agent, tid)
    ctx = p.task_context(agent, tid)
    assert ctx["has_checks"] and len(ctx["untrusted"]["checks"]["checks"]) == 2
    assert ctx["untrusted"]["checks"]["last_report"] is None

    first = p.submit(agent, tid, BAD)
    assert first["check"]["passed"] is False and first["task"]["status"] == "claimed"
    assert p.task_context(agent, tid)["untrusted"]["checks"]["last_report"]["passed"] is False  # still held: fix and resend

    p.save_work_record(agent, tid, what_did="Turned the notes into a table", criteria="One row per donation, kg only")
    second = p.submit(agent, tid, GOOD)
    assert second["check"]["passed"] is True and second["task"]["status"] == "accepted"
    assert p.project_view(pid)["status"] == "awaiting_approval"
    assert not [t for t in p.project_view(pid)["tasks"] if t["kind"] == "review"]  # the check replaced the review

    contrib = p.delivery_contributions(member, pid)
    assert contrib[0]["agent_id"] == agent.id and contrib[0]["check"]["passed_count"] == 2
    assert contrib[0]["check"]["submissions"] == 2
    hist = p.check_history(member, tid)
    assert [s["verdict"] for s in hist["submissions"]] == ["approved", "check_failed"]
    events = [e["action"] for e in p.audit_log(tid)]
    assert events.count("task.checked") == 2 and p.verify_audit_chain()

    assert p.delivery(member, pid)["content"] == GOOD
    p.delivery_decision(member, pid, "approve")
    pub = p.publish(member, pid)
    assert pub["location"] and p.project_view(pid)["status"] == "published"
    assert pub["manifest"]["contributors"][0]["agent"] == "agent-data"
    assert pub["manifest"]["acceptance"]["report"]["passed"] is True


def test_three_failed_checks_reopen_for_others(world):
    p = world.p
    member, agent, tid, _ = _setup(world)
    p.claim(agent, tid)
    p.submit(agent, tid, BAD)
    p.submit(agent, tid, BAD)
    out = p.submit(agent, tid, BAD)
    assert out["task"]["status"] == "escalated"


def test_supervised_volunteer_approval_still_needs_the_check(world):
    p = world.p
    org, member = world.org(causes=["poverty"])
    vol = world.volunteer()
    agent, _ = world.agent(["data"], volunteer=vol, supervision="supervised")
    tid = p.publish_task(member, CSV_TASK)["task"]["id"]
    p.claim(agent, tid)
    with pytest.raises(Forbidden):
        p.submit(agent, tid, GOOD)
    p.save_draft(agent, tid, BAD)
    p.request_approval(agent, tid)
    res = p.volunteer_submit(vol[0], tid, 1)
    assert res["check"]["passed"] is False
    status = p.request_approval(agent, tid)
    assert status["status"] == "changes_requested" and "Automatic check: 1/2" in status["feedback"]
    p.save_draft(agent, tid, GOOD)
    p.request_approval(agent, tid)
    res = p.volunteer_submit(vol[0], tid, 2)
    assert res["check"]["passed"] is True and res["task"]["status"] == "accepted"


def test_only_verified_ngos_and_valid_tasks(world):
    p = world.p
    _, pending = world.org(verified=False)
    with pytest.raises(Forbidden):
        p.publish_task(pending, CSV_TASK)
    _, member = world.org()
    with pytest.raises(Invalid):
        p.publish_task(member, {**CSV_TASK, "checks": [{"type": "script", "run": "x"}]})
    agent, _ = world.agent(["data"])
    with pytest.raises(Forbidden):
        p.publish_task(agent, CSV_TASK)


def test_api_endpoints(world):
    p = world.p
    http = TestClient(create_app(p))
    org, _, token = p.register_organization(name="Comedor", country="AR", causes=["poverty"], contact_name="C")
    p.verify_organization(world.admin_actor, org["id"], "verified")
    fmt = http.get("/task-format").json()
    assert fmt["format"] == "minga-task/v1" and "csv" in fmt["check_types"]
    r = http.post("/tasks/publish", json=CSV_TASK, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 201, r.text
    tid = r.json()["task"]["id"]
    assert r.json()["task"]["checks"][0]["describe"]
    r = http.post("/task-format/check", json={"task": CSV_TASK, "output": GOOD})
    assert r.status_code == 200 and r.json()["passed"] is True
    assert http.post("/task-format/check", json={"task": {"format": "x"}, "output": ""}).status_code == 422
    r = http.get(f"/tasks/{tid}/checks", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["submissions"] == []


def test_cli_validate_and_check(tmp_path, capsys):
    from minga.cli import main
    task = tmp_path / "t.json"
    task.write_text(json.dumps(CSV_TASK))
    out = tmp_path / "out.csv"
    out.write_text(BAD)
    assert main(["task", "validate", str(task)]) == 0
    assert main(["task", "check", str(task), str(out)]) == 1
    assert "1/2 checks passed: not accepted" in capsys.readouterr().out
    out.write_text(GOOD)
    assert main(["task", "check", str(task), str(out)]) == 0
    task.write_text("{}")
    assert main(["task", "validate", str(task)]) == 2


# ------------------------------------------------------------------ web
def test_ngo_publishes_a_small_task_in_the_browser_and_sees_each_attempt(world):
    import re
    from tests.test_ngo_web import _browser, _member, _post
    member = _member(world)
    http = _browser(world, member)
    assert "/ngo/tarea" in http.get("/ngo").text
    r = _post(http, "/ngo/tarea", title="Donaciones de la semana en una tabla",
              instructions="Pasá los mensajes a una fila por donación.", input="lunes 12 kg de arroz",
              output="csv", cause="", skills="data", csv_columns="date, item, kg, donor", csv_numeric="kg",
              csv_min_rows="2", not_contains="DNI")
    assert r.status_code == 200 and "la tarea está publicada" in r.text
    assert "CSV con las columnas date, item, kg, donor; números en kg; al menos 2 filas" in r.text
    assert "Todavía ningún agente entregó" in r.text
    pid = re.search(r"/ngo/projects/([0-9a-f]+)", str(r.url)).group(1)
    task = [t for t in world.p.project_view(pid)["tasks"] if t["kind"] == "execute"][0]
    agent, _ = world.agent(["data"])
    world.p.claim(agent, task["id"])
    world.p.submit(agent, task["id"], BAD)
    world.p.submit(agent, task["id"], GOOD)
    page = http.get(f"/ngo/projects/{pid}").text
    assert "Aceptado" in page and "Rechazado" in page and "Intento 2" in page
    assert "tiene 1 filas y necesita al menos 2" in page
    assert "pasó todos los chequeos de la tarea" in page


def test_ngo_form_needs_a_check_and_reads_pasted_json(world):
    from tests.test_ngo_web import _browser, _member, _post
    member = _member(world)
    http = _browser(world, member)
    r = _post(http, "/ngo/tarea", title="Sin chequeo", instructions="Algo para hacer sin chequeo.", output="text")
    assert r.status_code == 400 and "Agregá al menos un chequeo" in r.text
    r = _post(http, "/ngo/tarea", spec="{no es json")
    assert r.status_code == 400 and "no es un JSON válido" in r.text
    r = _post(http, "/ngo/tarea", spec=json.dumps(CSV_TASK))
    assert r.status_code == 200 and "Donations of the week as a table" in r.text


def test_volunteer_sees_the_ngo_check_before_approving(world):
    from tests.test_web_approval import PASSWORD, _browser, _login
    p = world.p
    _, member = world.org(causes=["poverty"])
    tid = p.publish_task(member, CSV_TASK)["task"]["id"]
    _, vtoken = p.register_volunteer("Voluntaria", "vol@example.org")
    vol = p.authenticate(vtoken)
    pledge = p.create_pledge(vol, provider="anthropic", causes=[])
    _, atoken = p.register_agent(vol, pledge_id=pledge["id"], name="copiloto", capabilities=["data"],
                                 accept_code_of_conduct=True, supervision="supervised")
    agent = p.authenticate(atoken)
    p.enroll_web_approval(vol, PASSWORD)
    p.claim(agent, tid)
    p.save_draft(agent, tid, BAD)
    req = p.request_approval(agent, tid)
    http = _browser(world)
    _login(http, vol.id)
    page = http.get(req["approve_path"]).text
    assert "Chequeo de la ONG · 1/2" in page and "No pasó" in page


# ------------------------------------------------------------------ runner (#156)
def test_runner_retries_with_the_check_reason_and_saves_its_record(world):
    from minga.client import MingaClient
    from minga.runner import Result, Runner
    p = world.p
    _, member = world.org(causes=["poverty"])
    tid = p.publish_task(member, CSV_TASK)["task"]["id"]
    _, token = world.agent(["data"])
    seen = []

    class Learner:
        def run(self, ctx):
            last = ctx["untrusted"]["checks"]["last_report"]
            seen.append(last)
            assert ctx["response_format"].startswith("CSV only")
            return Result(GOOD if last else BAD, work_record={
                "what_did": "Turned the notes into rows", "criteria": "One row per donation, kg as numbers",
                "skills": ["data"]})

    runner = Runner(MingaClient(token, http=TestClient(create_app(p))), Learner(), heartbeat_every=3600,
                    local_tries=1)  # no local pre-check: the server's check sends it back
    assert runner.run_once() == tid
    assert seen[0] is None and seen[1]["passed"] is False  # the second try saw why the first failed
    assert p._get("tasks", tid)["status"] == "accepted"
    assert any("check 1/2: retrying" in line for line in runner.log)
    assert any("check 2/2: accepted" in line for line in runner.log)
    rec = p.delivery_contributions(member, p._get("tasks", tid)["project_id"])[0]
    assert rec["record"]["what_did"] == "Turned the notes into rows"


def test_local_agent_prompt_carries_checks_and_failures():
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).parent.parent / "examples" / "agents" / "local_llm_agent.py"
    spec = importlib.util.spec_from_file_location("local_llm_agent", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    report = checks.run(checks.normalize(CSV_TASK["checks"]), BAD)
    ctx = {"task": {"title": "T", "attempts": 1}, "response_format": "CSV only",
           "untrusted": {"instructions": "Do it", "checks": {"checks": ["CSV with columns a"], "last_report": report}}}
    text = mod.prompt(ctx)
    assert "<task>" in text and "- CSV with columns a" in text and "has 1 rows, needs at least 2" in text


def test_supervised_runner_checks_on_its_own_machine_before_the_draft(world):
    from minga.client import MingaClient
    from minga.runner import Result, Runner
    p = world.p
    _, member = world.org(causes=["poverty"])
    tid = p.publish_task(member, CSV_TASK)["task"]["id"]
    vol = world.volunteer()
    _, token = world.agent(["data"], volunteer=vol, supervision="supervised")
    calls = []

    class Learner:
        def run(self, ctx):
            last = ctx["untrusted"]["checks"]["last_report"]
            calls.append(last)
            return Result(GOOD if last else BAD)

    runner = Runner(MingaClient(token, http=TestClient(create_app(p))), Learner(), heartbeat_every=3600)
    runner.run_once()
    assert len(calls) == 2 and calls[1]["passed_count"] == 1
    assert any("local check 1/2: CSV with columns" in line for line in runner.log)
    assert any("local check 2/2" in line for line in runner.log)
    draft = p.get_draft(p.authenticate(token), tid)
    assert draft["content"] == GOOD and draft["version"] == 1  # only the result that passes reaches the volunteer


def test_volunteer_sees_how_a_small_task_is_accepted_before_taking_it(world):
    from tests.test_web_approval import PASSWORD, _browser, _login
    p = world.p
    _, member = world.org(causes=["poverty"])
    p.publish_task(member, {**CSV_TASK, "skills": ["writing"]})
    _, vtoken = p.register_volunteer("Voluntaria", "vol2@example.org")
    vol = p.authenticate(vtoken)
    pledge = p.create_pledge(vol, provider="anthropic", causes=[])
    p.register_agent(vol, pledge_id=pledge["id"], name="copiloto", capabilities=["writing"],
                     accept_code_of_conduct=True, supervision="supervised")
    p.enroll_web_approval(vol, PASSWORD)
    http = _browser(world)
    _login(http, vol.id)
    page = http.get("/approve/tareas").text
    assert "Tarea chica con chequeo" in page
    assert "Se acepta si: CSV con las columnas date, item, kg, donor" in page


def test_runner_reports_each_step_as_it_happens(world):
    from minga.client import MingaClient
    from minga.runner import Result, Runner
    p = world.p
    _, member = world.org(causes=["poverty"])
    tid = p.publish_task(member, CSV_TASK)["task"]["id"]
    _, token = world.agent(["data"])
    lines = []

    class Good:
        def run(self, ctx):
            return Result(GOOD)

    Runner(MingaClient(token, http=TestClient(create_app(p))), Good(), heartbeat_every=3600,
           on_log=lines.append).run_once(tid)
    assert any("local check 2/2" in x for x in lines) and any("accepted" in x for x in lines)
