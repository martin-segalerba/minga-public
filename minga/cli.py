"""Command line entry point: `python -m minga <command>`.

  serve        run the HTTP API (uvicorn)
  init         create the first admin and print its token
  demo         run the whole flow in-process with scripted agents
  agent        run the reference agent runner against a server
  mcp          run the MCP stdio bridge for an MCP-capable agent
  volunteer    review your agent's drafts; `volunteer enroll` turns on web approval
  task         the open task format: validate a task, run its checks offline, publish it
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile


def _demo(publish_dir: str | None = None, quiet: bool = False) -> dict:
    from fastapi.testclient import TestClient

    from .api import create_app
    from .client import MingaClient
    from .db import Database
    from .platform import Platform
    from .runner import Runner, ScriptedBrain

    publish_dir = publish_dir or tempfile.mkdtemp(prefix="minga-demo-")
    platform = Platform(Database(":memory:"), publish_dir=publish_dir)
    http = TestClient(create_app(platform))
    phone = TestClient(create_app(platform, cookie_secure=False))  # the volunteer's phone browser
    say = (lambda *a: None) if quiet else print

    def call(method, path, token=None, body=None):
        r = http.request(method, path, json=body, headers={"Authorization": f"Bearer {token}"} if token else {})
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path} -> {r.status_code} {r.text}")
        return r.json()

    _, admin = platform.bootstrap_admin("Martín (admin)")
    say("1. Admin creado")

    reg = call("POST", "/organizations/register", body={
        "name": "Fundación Ejemplo", "country": "AR", "legal_id": "30-00000000-0",
        "mission": "Alfabetización digital de adultos mayores", "causes": ["education"],
        "contact_name": "Coordinadora de voluntariado"})
    ngo = reg["token"]
    org_id = reg["organization"]["id"]
    call("POST", f"/organizations/{org_id}/verification", admin, {"decision": "verified", "notes": "Docs OK (demo)"})
    say("2. ONG registrada y verificada")

    agents = {}
    volunteers = {}
    for volunteer_name, agent_name, caps, supervision in [
        ("Voluntario A", "planner-a", ["planning", "integration"], "autonomous"),
        ("Voluntaria B", "writer-b", ["research", "writing"], "supervised"),
        ("Voluntaria C", "reviewer-c", ["review"], "autonomous"),
        ("Voluntario D", "reviewer-d", ["review"], "autonomous"),
    ]:
        d = call("POST", "/volunteers/register", body={"name": volunteer_name})["token"]
        pledge = call("POST", "/pledges", d, {"provider": "anthropic", "causes": ["education"]})
        a = call("POST", "/agents", d, {"pledge_id": pledge["id"], "name": agent_name, "capabilities": caps,
                                        "model": "scripted", "accept_code_of_conduct": True,
                                        "supervision": supervision})
        agents[agent_name] = Runner(MingaClient(a["token"], http=http), ScriptedBrain(), heartbeat_every=3600)
        if supervision == "supervised":
            vc = MingaClient(d, http=http)
            enrolled = vc.enroll_web_approval("clave-de-demo-del-telefono")
            r = phone.post("/approve/login", data={"login": enrolled["login"], "password": "clave-de-demo-del-telefono"})
            if r.status_code != 200:
                raise SystemExit(f"web login failed: {r.status_code}")
            volunteers[agent_name] = vc
    say(f"3. {len(agents)} voluntarios con su propia cuenta y agente; writer-b trabaja codo a codo con su voluntaria, "
        "que aprueba desde su teléfono")

    project = call("POST", "/projects", ngo, {
        "title": "Guía de seguridad digital para adultos mayores",
        "brief": "Una guía corta y clara para evitar estafas telefónicas y por WhatsApp, en español rioplatense.",
        "deliverable_type": "document", "cause": "education"})
    pid = project["id"]
    call("POST", f"/projects/{pid}/open", ngo, {"mode": "planner"})
    say("4. Proyecto creado y abierto con planificador")

    corrections = []

    def volunteer_pass():
        """The human volunteer opens the approval page on their phone, reads
        each draft, corrects it and approves it. Their API token can't submit."""
        import html
        import re
        done = False
        for path in sorted(set(re.findall(r'href="(/approve/[0-9a-f]{32})"', phone.get("/approve").text))):
            page = phone.get(path).text
            csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
            content = html.unescape(re.search(r'<textarea[^>]*name="content"[^>]*>(.*?)</textarea>', page, re.S).group(1))
            fixed = content + "\n> Revisado por la voluntaria: ajusté el tono para adultos mayores.\n"
            r = phone.post(path, data={"csrf": csrf, "decision": "approve", "content": fixed})
            if r.status_code != 200 or "Listo" not in r.text:
                raise SystemExit(f"approval failed: {r.status_code}")
            corrections.append(path)
            done = True
        return done

    def drain(rounds=20):
        for _ in range(rounds):
            progressed = False
            for r in agents.values():
                if r.run_once():
                    progressed = True
            if volunteer_pass():
                progressed = True
            if not progressed:
                return

    drain()
    assert call("GET", f"/projects/{pid}", ngo)["status"] == "plan_review"
    call("POST", f"/projects/{pid}/plan/decision", ngo, {"decision": "approve", "comments": "Plan OK"})
    say("5. Plan propuesto por agente y aprobado por la ONG")

    drain()
    status = call("GET", f"/projects/{pid}", ngo)["status"]
    assert status == "awaiting_approval", status
    delivery = call("GET", f"/projects/{pid}/delivery", ngo)
    say(f"6. Tareas ejecutadas ({len(corrections)} verificadas y corregidas por la voluntaria), "
        "revisadas por otro operador e integradas")

    call("POST", f"/projects/{pid}/delivery/decision", ngo, {"decision": "approve", "comments": "Publicar"})
    pub = call("POST", f"/projects/{pid}/publish", ngo, {"confirm_pii": True})
    say(f"7. Aprobado por la ONG y publicado en: {pub['location']}")

    audit = call("GET", "/audit", admin)
    impact = call("GET", "/impact", admin)
    say(f"8. Audit log: {len(audit['events'])} eventos, cadena íntegra={audit['chain_ok']}; "
        f"tareas aceptadas {impact['tasks_accepted']}")
    return {"project_id": pid, "publication": pub, "delivery": delivery, "audit_ok": audit["chain_ok"],
            "impact": impact}


def _volunteer(args, client=None, inp=input, out=print, edit=None, secret=None) -> int:
    """Volunteer side of co-pilot mode: list, read, correct and submit what
    your agent drafted. Nothing is submitted without an explicit 'y'."""
    from .client import MingaClient, MingaError
    client = client or MingaClient(os.environ["MINGA_VOLUNTEER_TOKEN"], os.environ.get("MINGA_URL"))
    if args.action == "enroll":
        import getpass
        ask = secret or getpass.getpass
        out("Web approval: you will approve your agent's work on a web page, with a password your agent never "
            "sees. After this, your API token can no longer submit. Changing the password later needs an admin.")
        pw = ask("New web approval password (10+ characters): ")
        if pw != ask("Repeat it: "):
            out("The passwords do not match. Nothing changed.")
            return 1
        try:
            res = client.enroll_web_approval(pw)
        except MingaError as exc:
            out(f"Not enabled: {exc.message}")
            return 1
        out(f"Web approval is on. Open {client.base_url}{res['approve_path']} on your phone and log in with "
            f"user {res['login']}. Do not save this password where your agent can read it.")
        for a in res.get("autonomous_agents_still_submit_directly") or []:
            out(f"Note: your autonomous agent {a['name']} still submits without your approval.")
        return 0
    if args.action == "list":
        tasks = client.volunteer_tasks()
        if not tasks:
            out("No tasks waiting for you.")
        for t in tasks:
            v = t.get("draft_version")
            out(f"{t['task_id']}  {t['title']}  (agent: {t['agent']}, draft: {'v' + str(v) if v else 'none yet'})")
        return 0
    view = client.volunteer_view(args.task_id)
    draft = view.get("latest_draft")
    if args.action == "release":
        client.volunteer_release(args.task_id, args.note or "")
        out("Task released.")
        return 0
    if not draft:
        out("Your agent has not saved a draft yet.")
        return 1
    out(f"# {view['task']['title']} — draft v{draft['version']} ({draft['author_kind']})\n")
    out(draft["content"])
    if args.edit:
        edited = (edit or _edit_in_editor)(draft["content"])
        if edited.strip() and edited != draft["content"]:
            draft = client.volunteer_edit_draft(args.task_id, edited, "edited by volunteer")
            out(f"Saved your correction as v{draft['version']}.")
    answer = inp(f"Submit v{draft['version']} to the NGO? [y/N] ").strip().lower()
    if answer != "y":
        out("Not submitted. Ask your agent for changes, or run with --edit to correct it yourself.")
        return 0
    try:
        client.volunteer_submit(args.task_id, draft["version"])
    except MingaError as exc:
        if exc.status == 403:
            out(f"Not submitted: {exc.message}. Approve it at {client.base_url}/approve")
            return 1
        raise
    out("Submitted. It now goes to cross-review by another agent.")
    return 0


def _edit_in_editor(text: str) -> str:
    import subprocess
    import tempfile
    editor = os.environ.get("EDITOR", "nano")
    with tempfile.NamedTemporaryFile("w+", suffix=".md", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        subprocess.run([editor, path], check=True)
        return open(path, encoding="utf-8").read()
    finally:
        os.unlink(path)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="minga")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    i = sub.add_parser("init")
    i.add_argument("--name", default="admin")
    d = sub.add_parser("demo")
    d.add_argument("--out", default=None)
    sd = sub.add_parser("seed-demo", help="load fictional example data into MINGA_DB, once (issue #97)")
    sd.add_argument("--logins-file", required=True,
                    help="new file (mode 600) for the example web logins; it must not exist")
    g = sub.add_parser("agent")
    g.add_argument("--brain", choices=["scripted", "command", "anthropic"], default="scripted")
    g.add_argument("--cmd", dest="brain_cmd", help="command for the command brain, e.g. 'instinct run --stdin'")
    g.add_argument("--max-tasks", type=int, default=5, help="stop claiming after this many tasks in one run")
    g.add_argument("--once", action="store_true")
    g.add_argument("--task", dest="task_id", help="work on this task id only (implies --once)")
    g.add_argument("--require-sandbox", action="store_true",
                   help="refuse to start unless egress is limited to the platform and the provider")
    sb = sub.add_parser("sandbox", help="check the runner container's network egress")
    sbs = sb.add_subparsers(dest="action", required=True)
    sc = sbs.add_parser("check")
    sc.add_argument("--brain", choices=["scripted", "command", "anthropic"], default="scripted")
    sc.add_argument("--allow", action="append", default=[], help="another host your agent needs")
    sub.add_parser("mcp")
    v = sub.add_parser("volunteer", help="verify, correct and submit what your agent drafted")
    vs = v.add_subparsers(dest="action", required=True)
    vs.add_parser("list")
    vs.add_parser("enroll", help="turn on web approval with a password of your own (recommended)")
    vr = vs.add_parser("review")
    vr.add_argument("task_id")
    vr.add_argument("--edit", action="store_true", help="open the draft in $EDITOR before submitting")
    vl = vs.add_parser("release")
    vl.add_argument("task_id")
    vl.add_argument("--note", default="")
    tk = sub.add_parser("task", help="the open task format (minga-task/v1): validate, check offline, publish")
    tks = tk.add_subparsers(dest="action", required=True)
    tv = tks.add_parser("validate", help="check that a task file is valid")
    tv.add_argument("file")
    tc = tks.add_parser("check", help="run a task's checks on a result, offline; exit 1 if any fails")
    tc.add_argument("file")
    tc.add_argument("output", help="file with the result, or - for stdin")
    tc.add_argument("--json", action="store_true", help="print the full report as JSON")
    tp = tks.add_parser("publish", help="publish a task on MINGA_URL with MINGA_TOKEN (an NGO member)")
    tp.add_argument("file")
    db = sub.add_parser("db", help="schema version and migrations of the database in MINGA_DB")
    dbs = db.add_subparsers(dest="action", required=True)
    dbs.add_parser("status")
    dbs.add_parser("migrate")
    sub.add_parser("sweep", help="release expired leases, delete expired web sessions and send due mail, once")
    nt = sub.add_parser("notify", help="email notifications outbox")
    nts = nt.add_subparsers(dest="action", required=True)
    nts.add_parser("deliver", help="send due notifications now with MINGA_MAIL_TRANSPORT")
    nts.add_parser("status", help="count notifications by status")
    rg = sub.add_parser("registry", help="official NGO registries used as evidence for verification")
    rgs = rg.add_subparsers(dest="action", required=True)
    rgs.add_parser("status")
    ri = rgs.add_parser("import", help="load a downloaded registry CSV (us_irs, au_acnc, ca_cra)")
    ri.add_argument("registry")
    ri.add_argument("file")
    ri.add_argument("--id-col")
    ri.add_argument("--name-col")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)

    if args.cmd == "serve":
        import uvicorn
        from .api import app_from_env
        uvicorn.run(app_from_env(), host=args.host, port=args.port)
    elif args.cmd == "init":
        from .api import platform_from_env
        _, token = platform_from_env().bootstrap_admin(args.name)
        print(f"Admin token (store it now, it is not shown again):\n{token}")
    elif args.cmd == "demo":
        result = _demo(args.out)
        print("\n--- deliverable ---\n" + result["delivery"]["content"])
    elif args.cmd == "seed-demo":
        return _seed_demo(args)
    elif args.cmd == "agent":
        from .client import MingaClient
        from .runner import Runner, brain_from_env
        if args.require_sandbox:
            from .sandbox import check_from_env
            result = check_from_env(args.brain)
            if not result.ok:
                print("\n".join(result.lines()), file=sys.stderr)
                return 2
        client = MingaClient(os.environ["MINGA_AGENT_TOKEN"], os.environ.get("MINGA_URL"))
        runner = Runner(client, brain_from_env(args.brain, args.brain_cmd), max_tasks=args.max_tasks,
                        on_log=lambda line: print(f"minga · {line}", file=sys.stderr, flush=True))
        if args.once or args.task_id:
            done = runner.run_once(args.task_id) if args.task_id else runner.run_once()
            print(json.dumps({"task": done, "log": runner.log}, indent=2))
        else:
            runner.run_forever()
    elif args.cmd == "mcp":
        from .mcp_server import serve_stdio
        serve_stdio()
    elif args.cmd == "volunteer":
        return _volunteer(args)
    elif args.cmd == "task":
        return _task(args)
    elif args.cmd == "db":
        return _db(args)
    elif args.cmd == "registry":
        return _registry(args)
    elif args.cmd == "notify":
        from .api import platform_from_env
        platform = platform_from_env()
        if args.action == "deliver":
            print(json.dumps(platform.deliver_notifications(limit=500)))
        rows = platform.db.conn.execute("SELECT status, COUNT(*) n FROM notifications GROUP BY status").fetchall()
        print(json.dumps({"transport": platform.mail.transport.name, **{r["status"]: r["n"] for r in rows}}))
    elif args.cmd == "sandbox":
        from .sandbox import check_from_env
        result = check_from_env(args.brain, args.allow)
        print("\n".join(result.lines()))
        return 0 if result.ok else 2
    elif args.cmd == "sweep":
        from .api import platform_from_env
        print(json.dumps(platform_from_env().sweep()))
    return 0


def _seed_demo(args) -> int:
    from .api import platform_from_env
    from .demo_data import already_seeded, seed, seed_workspace, write_logins
    from .notify import MailConfig, MemoryTransport
    platform = platform_from_env()
    platform.mail = MailConfig(transport=MemoryTransport())  # the example accounts get no mail
    if already_seeded(platform):
        # Later example data (the living document, #112) is added to a demo
        # that already has the rest; it creates no logins.
        extra = seed_workspace(platform)
        print("example data already loaded; nothing to do" if extra["skipped"] else
              json.dumps({"added": "workspace", **extra}))
        return 0
    if os.path.exists(args.logins_file):
        print(f"error: {args.logins_file} already exists", file=sys.stderr)
        return 1
    result = seed(platform)
    write_logins(args.logins_file, result.pop("logins"))
    print(json.dumps({**result, "logins_file": args.logins_file}))
    return 0


def _task(args) -> int:
    from . import checks, task_format
    try:
        with open(args.file, encoding="utf-8") as f:
            spec = task_format.parse(json.load(f))
    except (OSError, ValueError) as exc:  # TaskFormatError and JSON errors are ValueErrors
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.action == "validate":
        print(f"ok: {spec['format']} · {spec['title']}")
        for c in spec["checks"]:
            print(f"  - {checks.describe(c)}")
        return 0
    if args.action == "check":
        text = sys.stdin.read() if args.output == "-" else open(args.output, encoding="utf-8").read()
        report = checks.run(spec["checks"], text)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            for r in report["results"]:
                print(f"{'PASS' if r['passed'] else 'FAIL'}  {r['check']} — {r['detail']}")
            print(f"{report['passed_count']}/{report['total']} checks passed"
                  + (": accepted" if report["passed"] else ": not accepted"))
        return 0 if report["passed"] else 1
    from .client import MingaClient
    out = MingaClient(os.environ["MINGA_TOKEN"], os.environ.get("MINGA_URL")).publish_task(spec)
    print(json.dumps({"task_id": out["task"]["id"], "project_id": out["project"]["id"],
                      "checks": [c["describe"] for c in out["task"]["checks"]]}, indent=2, ensure_ascii=False))
    return 0


def _registry(args) -> int:
    from .api import platform_from_env
    from .verification import import_registry_file
    platform = platform_from_env()
    if args.action == "import":
        try:
            n = import_registry_file(platform.db, args.registry, args.file, id_col=args.id_col,
                                     name_col=args.name_col)
        except (ValueError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"{args.registry}: {n} entries imported")
        return 0
    for key, reg in platform.registries.items():
        state = "ready" if reg.configured() else "needs: " + reg.needs
        print(f"{key:13} {reg.country}  {reg.label} — {state}")
    return 0


def _db(args) -> int:
    from .db import LATEST_VERSION, Database
    database = Database(os.environ.get("MINGA_DB", "minga.db"), migrate=False)
    if args.action == "migrate":
        applied = database.migrate()
        print(f"applied: {applied or 'nothing'}")
    pending = database.pending_migrations()
    print(f"schema version {database.schema_version()} of {LATEST_VERSION}; "
          f"pending: {[v for v, _ in pending] or 'none'}")
    return 1 if pending else 0


if __name__ == "__main__":
    sys.exit(main())
