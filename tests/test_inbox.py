"""«Te toca»: one inbox per person, a mail per new item or a daily summary (#126)."""
import re

from fastapi.testclient import TestClient

from minga.api import create_app
from minga.demo_data import WORKSPACE_MARKER, _member_of, seed
from minga.platform import Actor


def _opt_in_all(p):
    p.db.conn.execute("UPDATE principals SET email=COALESCE(email, id || '@example.org'), notify_email='on', "
                      "email_confirmed_at=COALESCE(email_confirmed_at, '2026-12-01T00:00:00+00:00'), "
                      "notify_unsub=COALESCE(notify_unsub, 'uns_' || id) WHERE kind IN ('ngo_member','volunteer')")


def _fire(p, action, entity_id, data, actor="system"):
    with p.db.tx() as c:
        p._notify_on(c, actor, action, entity_id, data)


def _mails(p, event):
    return p.db.conn.execute("SELECT * FROM notifications WHERE event=?", (event,)).fetchall()


def test_inbox_lists_what_waits_oldest_first(world):
    p = world.p
    seed(p)
    ngo = _member_of(p, "Red Vecinal Las Acacias (demo)")
    items = p.inbox(ngo)
    assert [i["kind"] for i in items] == ["propuesta", "pregunta"]
    assert items[0]["since"] <= items[1]["since"]
    assert "/proposals/" in items[0]["href"] and "/sala?hilo=" in items[1]["href"] and "#m-" in items[1]["href"]
    assert items[1]["what"] == "El agente de Camila Ferreyra espera tu respuesta"
    huellas = _member_of(p, "Asociación Huellas del Sur (demo)")
    assert [i["kind"] for i in p.inbox(huellas)] == ["entrega"]
    tomas = p._one("SELECT id FROM principals WHERE name='Tomás Ríos'")["id"]
    sug = p.inbox(Actor(kind="volunteer", id=tomas, channel="web"))
    assert sug and sug[0]["kind"] == "sugerencia" and sug[0]["href"].startswith("/approve#sugerencia-")


def test_inbox_pages_for_ngo_and_volunteer(world):
    p = world.p
    res = seed(p)
    http = TestClient(create_app(p, cookie_secure=False))
    x = next(v for v in res["logins"] if "Las Acacias" in v["name"])
    http.post("/ngo/login", data={"login": x["login"], "password": x["password"], "code": ""})
    home = http.get("/ngo").text
    assert home.index(">Te toca<") < home.index("Una propuesta para «Números del año»") < home.index(">Tus proyectos<")
    lucia = next(v for v in res["logins"] if v["name"] == "Lucía Medina")
    v = TestClient(create_app(p, cookie_secure=False))
    v.post("/approve/login", data={"login": lucia["login"], "password": lucia["password"], "code": ""})
    page = v.get("/approve").text
    assert "<h1>Te toca</h1>" in page and "terminó un borrador de" in page and "Te toca (1)" in page


def test_missing_mails_now_go_out_with_a_link_to_the_item(world):
    p = world.p
    seed(p)
    _opt_in_all(p)
    proj = p._one("SELECT id FROM projects WHERE title=?", (WORKSPACE_MARKER,))
    prop = p._one("SELECT * FROM doc_proposals WHERE project_id=? AND status='reviewed'", (proj["id"],))
    _fire(p, "proposal.reviewed", prop["task_id"], {"proposal_id": prop["id"]})
    ready = _mails(p, "proposal_ready")
    assert ready and all(f"/ngo/projects/{proj['id']}/proposals/{prop['id']}" in m["body"] for m in ready)

    sug = p._one("SELECT id FROM doc_comments WHERE suggestion IS NOT NULL AND author_kind='principal'")
    _fire(p, "comment.created", proj["id"], {"comment_id": sug["id"]})
    left = _mails(p, "suggestion_left")
    assert len(left) == 1 and left[0]["link"].endswith("/approve")
    p.db.conn.execute("UPDATE doc_comments SET suggestion=NULL WHERE id=?", (sug["id"],))
    _fire(p, "comment.created", proj["id"], {"comment_id": sug["id"]})  # a plain comment mails nobody
    assert len(_mails(p, "suggestion_left")) == 1

    acc = p._one("SELECT * FROM doc_proposals WHERE status='accepted'")
    _fire(p, "proposal.accepted", acc["task_id"], {"proposal_id": acc["id"]})
    assert len(_mails(p, "work_accepted")) == 1
    vol = p._one("SELECT a.operator_id FROM agents a WHERE a.id=?", (acc["agent_id"],))["operator_id"]
    _fire(p, "skills.validated", acc["task_id"], {"volunteer_id": vol, "skills": ["writing"]})
    skill = _mails(p, "skill_validated")
    assert len(skill) == 1 and skill[0]["principal_id"] == vol and "/approve/perfil" in skill[0]["body"]


def test_daily_summary_holds_items_and_sends_one_mail(world, clock):
    p = world.p
    seed(p)
    _opt_in_all(p)
    ngo = _member_of(p, "Red Vecinal Las Acacias (demo)")
    p.deliver_notifications(limit=500)
    sent_before = len(p.mail.transport.sent)
    assert p.set_mail_mode(ngo, "daily") == "daily" and p.mail_mode(ngo) == "daily"
    proj = p._one("SELECT id FROM projects WHERE title=?", (WORKSPACE_MARKER,))
    prop = p._one("SELECT * FROM doc_proposals WHERE project_id=? AND status='reviewed'", (proj["id"],))
    _fire(p, "proposal.reviewed", prop["task_id"], {"proposal_id": prop["id"]})
    q = p._one("SELECT id FROM messages WHERE project_id=? AND kind='question'", (proj["id"],))
    _fire(p, "message.posted", proj["id"], {"kind": "question", "message_id": q["id"]}, actor="agent:x")
    p.deliver_notifications()
    mine = [m for m in p.mail.transport.sent[sent_before:] if m.to == p._get("principals", ngo.id)["email"]]
    assert mine == []  # held until the morning
    clock.advance(hours=25)
    p.deliver_notifications()
    mine = [m for m in p.mail.transport.sent[sent_before:] if m.to == p._get("principals", ngo.id)["email"]]
    assert len(mine) == 1 and mine[0].subject == "Minga: 2 cosas nuevas te tocan"
    assert "/proposals/" in mine[0].text and "/sala" in mine[0].text and "List-Unsubscribe" in mine[0].headers
    # back to one mail per item: what waited for the summary goes out right away
    _fire(p, "proposal.reviewed", prop["task_id"], {"proposal_id": prop["id"]})
    clock.advance(hours=2)
    _fire(p, "proposal.reviewed", prop["task_id"], {"proposal_id": prop["id"]})
    assert p.db.conn.execute("SELECT COUNT(*) FROM notifications WHERE principal_id=? AND digest=1 AND "
                             "status='pending'", (ngo.id,)).fetchone()[0] == 2
    p.set_mail_mode(ngo, "each")
    assert p.db.conn.execute("SELECT COUNT(*) FROM notifications WHERE principal_id=? AND digest=1 AND "
                             "status='pending'", (ngo.id,)).fetchone()[0] == 0
    assert p.set_mail_mode(ngo, "off") == "off" and p.mail_mode(ngo) == "off"


def test_account_page_switches_the_mail_mode(world):
    p = world.p
    res = seed(p)
    _opt_in_all(p)
    lucia = next(v for v in res["logins"] if v["name"] == "Lucía Medina")
    v = TestClient(create_app(p, cookie_secure=False))
    v.post("/approve/login", data={"login": lucia["login"], "password": lucia["password"], "code": ""})
    page = v.get("/approve/avisos").text  # its own page (#148)
    assert 'id="avisos"' in page and 'value="each" checked' in page
    csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    done = v.post("/approve/avisos", data={"csrf": csrf, "action": "mail", "mode": "daily"}).text
    assert "Listo: te llega un resumen por día." in done and 'value="daily" checked' in done
    assert "/approve/avisos" in v.get("/approve/perfil").text
    assert "/approve/avisos" in v.get("/approve/2fa").text
