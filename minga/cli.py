"""Command line entry point: `python -m minga <command>`.

  serve        run the HTTP API (uvicorn)
  init         create the first admin and print its token
  vault-key    print a new master key for hosted_key mode
  demo         run the whole flow in-process with scripted agents
  agent        run the reference agent runner against a server
  mcp          run the MCP stdio bridge for an MCP-capable agent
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
    for donor_name, agent_name, caps in [
        ("Donante A", "planner-a", ["planning", "integration"]),
        ("Donante B", "writer-b", ["research", "writing"]),
        ("Donante C", "reviewer-c", ["review"]),
        ("Donante D", "reviewer-d", ["review"]),
    ]:
        d = call("POST", "/donors/register", body={"name": donor_name})["token"]
        pledge = call("POST", "/pledges", d, {"provider": "anthropic", "monthly_cap_usd": 20,
                                              "per_task_cap_usd": 2, "causes": ["education"]})
        a = call("POST", "/agents", d, {"pledge_id": pledge["id"], "name": agent_name, "capabilities": caps,
                                        "model": "scripted", "accept_code_of_conduct": True})
        agents[agent_name] = Runner(MingaClient(a["token"], http=http), ScriptedBrain(), heartbeat_every=3600)
    say(f"3. {len(agents)} donantes con pledge BYO y agente registrado")

    project = call("POST", "/projects", ngo, {
        "title": "Guía de seguridad digital para adultos mayores",
        "brief": "Una guía corta y clara para evitar estafas telefónicas y por WhatsApp, en español rioplatense.",
        "deliverable_type": "document", "cause": "education", "budget_cap_usd": 10})
    pid = project["id"]
    call("POST", f"/projects/{pid}/open", ngo, {"mode": "planner"})
    say("4. Proyecto creado y abierto con planificador")

    def drain(rounds=20):
        for _ in range(rounds):
            progressed = False
            for r in agents.values():
                if r.run_once():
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
    say("6. Tareas ejecutadas, revisadas por otro operador e integradas")

    call("POST", f"/projects/{pid}/delivery/decision", ngo, {"decision": "approve", "comments": "Publicar"})
    pub = call("POST", f"/projects/{pid}/publish", ngo, {"confirm_pii": True})
    say(f"7. Aprobado por la ONG y publicado en: {pub['location']}")

    audit = call("GET", "/audit", admin)
    impact = call("GET", "/impact", admin)
    say(f"8. Audit log: {len(audit['events'])} eventos, cadena íntegra={audit['chain_ok']}; "
        f"costo total USD {impact['cost_usd']}")
    return {"project_id": pid, "publication": pub, "delivery": delivery, "audit_ok": audit["chain_ok"],
            "impact": impact}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="minga")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    i = sub.add_parser("init")
    i.add_argument("--name", default="admin")
    sub.add_parser("vault-key")
    d = sub.add_parser("demo")
    d.add_argument("--out", default=None)
    g = sub.add_parser("agent")
    g.add_argument("--brain", choices=["scripted", "command", "anthropic"], default="scripted")
    g.add_argument("--cmd", help="command for the command brain, e.g. 'instinct run --stdin'")
    g.add_argument("--local-cap-usd", type=float, default=5.0)
    g.add_argument("--once", action="store_true")
    sub.add_parser("mcp")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        import uvicorn
        from .api import app_from_env
        uvicorn.run(app_from_env(), host=args.host, port=args.port)
    elif args.cmd == "init":
        from .api import platform_from_env
        _, token = platform_from_env().bootstrap_admin(args.name)
        print(f"Admin token (store it now, it is not shown again):\n{token}")
    elif args.cmd == "vault-key":
        from .security import KeyVault
        print(KeyVault.generate_master_key())
    elif args.cmd == "demo":
        result = _demo(args.out)
        print("\n--- deliverable ---\n" + result["delivery"]["content"])
    elif args.cmd == "agent":
        from .client import MingaClient
        from .runner import Runner, brain_from_env
        client = MingaClient(os.environ["MINGA_AGENT_TOKEN"], os.environ.get("MINGA_URL"))
        runner = Runner(client, brain_from_env(args.brain, args.cmd), local_cap_usd=args.local_cap_usd)
        if args.once:
            print(json.dumps({"task": runner.run_once(), "log": runner.log}, indent=2))
        else:
            runner.run_forever()
    elif args.cmd == "mcp":
        from .mcp_server import serve_stdio
        serve_stdio()
    return 0


if __name__ == "__main__":
    sys.exit(main())
