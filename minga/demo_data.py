"""Example data for a demo server (issue #97).

`minga seed-demo` fills an existing database with fictional NGOs,
volunteers, agents, projects and tasks in every state, so every screen has
something to show in a video or a screenshot. Everything it creates is
fictional: organizations end in "(demo)" and people use @example.org
addresses. It never touches what is already there, sends no mail (pending
notifications of the accounts it creates are cancelled) and runs once: a
second run finds the marker organization and does nothing.

The web passwords it sets are returned to the caller, which writes them to
a private file; they are never printed.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta

from .platform import Actor, Platform, _iso

MARKER = "Comedor Barrial Los Girasoles (demo)"
WORKSPACE_MARKER = "Memoria anual 2026 de la red vecinal"
LEASE_DAYS = 30

REVIEW_OK = [
    "Cumple lo que pide la tarea. El tono es claro y sin tecnicismos.",
    "Revisé cada punto contra las instrucciones. Está completo y listo para integrar.",
    "Leí la entrega completa. Las secciones están en orden y no falta nada.",
]


def _org(p: Platform, admin: Actor, name, cause, mission, contact, email):
    org, member, _ = p.register_organization(name=name, country="AR", mission=mission, causes=[cause],
                                             contact_name=contact, contact_email=email)
    p.verify_organization(admin, org["id"], "verified", "Datos de ejemplo para la demo")
    return org, Actor(kind="ngo_member", id=member["id"], org_id=org["id"], channel="web")


def _review(p: Platform, reviewer: Actor, task_id: str, comments: str):
    review = p._one("SELECT id FROM tasks WHERE kind='review' AND reviews_task_id=? AND status='open' "
                    "ORDER BY created_at DESC LIMIT 1", (task_id,))
    p.claim(reviewer, review["id"])
    p.submit(reviewer, review["id"], json.dumps({"verdict": "approve", "comments": comments}))


def _task(p: Platform, project: dict, key_title: str, kind: str = "execute") -> dict:
    return p._one("SELECT * FROM tasks WHERE project_id=? AND kind=? AND title=?", (project["id"], kind, key_title))


def _integrate(p: Platform, project: dict) -> dict:
    return p._one("SELECT * FROM tasks WHERE project_id=? AND kind='integrate'", (project["id"],))


def _record(p, agent, task_id, what_did, criteria, interactions="", corrections="", skills=None):
    p.save_work_record(agent, task_id, what_did=what_did, criteria=criteria, interactions=interactions,
                       corrections=corrections, skills=skills)


def already_seeded(p: Platform) -> bool:
    return p._one("SELECT id FROM organizations WHERE name=?", (MARKER,)) is not None


def seed(p: Platform, *, now: datetime | None = None) -> dict:
    """Load the example data. Returns what was created and the web logins
    (with their passwords) for the caller to store privately."""
    if already_seeded(p):
        return {"skipped": True}
    real_clock = p.clock
    end = now or real_clock()
    t = [end - timedelta(days=12)]

    def clock():
        return t[0]

    def at(days_ago: float, minutes: int = 0):
        t[0] = end - timedelta(days=days_ago) + timedelta(minutes=minutes)

    def step(minutes: int = 7):
        t[0] = t[0] + timedelta(minutes=minutes)

    logins: list[dict] = []
    created: list[str] = []

    def password() -> str:
        return secrets.token_urlsafe(12)

    def web_login(actor: Actor, area: str, name: str, login: str):
        pw = password()
        p.enroll_web_approval(Actor(kind=actor.kind, id=actor.id, org_id=actor.org_id), pw)
        logins.append({"area": area, "name": name, "login": login, "password": pw})

    p.clock = clock
    try:
        at(12)
        admin_row = p._one("SELECT id FROM principals WHERE kind='admin' ORDER BY created_at LIMIT 1")
        if admin_row:
            admin = Actor(kind="admin", id=admin_row["id"])
        else:
            admin = p.authenticate(p.bootstrap_admin("Admin (demo)")[1])

        # ------------------------------------------------------------ NGOs
        orgs = {}
        for key, name, cause, mission, contact, email in [
            ("girasoles", MARKER, "poverty",
             "Comedor comunitario que sirve almuerzo a 120 chicos y adultos de lunes a viernes.",
             "Rosa Benítez", "coordinacion@girasoles.example.org"),
            ("tinta", "Biblioteca Popular Tinta Fresca (demo)", "culture",
             "Biblioteca de barrio con préstamo de libros, taller de lectura y apoyo escolar.",
             "Martina Ledesma", "comision@tintafresca.example.org"),
            ("huellas", "Asociación Huellas del Sur (demo)", "animals",
             "Rescate, castración y adopción responsable de perros y gatos.",
             "Gabriel Ortiz", "adopciones@huellasdelsur.example.org"),
            ("acacias", "Red Vecinal Las Acacias (demo)", "community",
             "Vecinos que organizan ferias, limpiezas de plaza y un boletín mensual.",
             "Norma Quiroga", "boletin@lasacacias.example.org"),
        ]:
            org, member = _org(p, admin, name, cause, mission, contact, email)
            orgs[key] = (org, member)
            created.append(member.id)
            web_login(member, "ONG", f"{contact} · {name}", email)
            step(30)

        # ------------------------------------------------------ volunteers
        def volunteer(name, email):
            principal, token = p.register_volunteer(name, email)
            created.append(principal["id"])
            return p.authenticate(token)

        def token_agent(vol, name, caps, supervision, max_concurrent=1):
            pledge = p.create_pledge(vol, provider="anthropic", causes=[])
            _, token = p.register_agent(vol, pledge_id=pledge["id"], name=name, capabilities=caps,
                                        model="claude", max_concurrent=max_concurrent,
                                        accept_code_of_conduct=True, supervision=supervision)
            return p.authenticate(token)

        at(11)
        lucia = volunteer("Lucía Medina", "lucia.medina@example.org")
        tomas = volunteer("Tomás Ríos", "tomas.rios@example.org")
        vale = volunteer("Valentina Sosa", "valentina.sosa@example.org")
        joaco = volunteer("Joaquín Paz", "joaquin.paz@example.org")
        cami = volunteer("Camila Ferreyra", "camila.ferreyra@example.org")

        redactor = token_agent(tomas, "Redactor de Tomás", ["research", "translation", "writing"], "autonomous", 3)
        revisora = token_agent(vale, "Revisora de Valentina", ["review"], "autonomous", 5)
        integrador = token_agent(joaco, "Integrador de Joaquín", ["integration", "planning", "review"],
                                 "autonomous", 3)
        hark = token_agent(cami, "Hark", ["translation", "writing"], "supervised")

        for vol, name, email in [(lucia, "Lucía Medina", "lucia.medina@example.org"),
                                 (tomas, "Tomás Ríos", "tomas.rios@example.org"),
                                 (vale, "Valentina Sosa", "valentina.sosa@example.org"),
                                 (joaco, "Joaquín Paz", "joaquin.paz@example.org"),
                                 (cami, "Camila Ferreyra", "camila.ferreyra@example.org")]:
            web_login(vol, "Voluntario", name, email)
        lucia_web = Actor(kind="volunteer", id=lucia.id, channel="web")
        cami_web = Actor(kind="volunteer", id=cami.id, channel="web")

        step(40)
        instinct = p.register_paste_agent(lucia_web, name="Instinct", capabilities=["research", "writing"],
                                          accept_code_of_conduct=True)
        claude, claude_token = p.register_mcp_agent(lucia_web, name="Claude",
                                                    capabilities=["research", "review", "writing"],
                                                    accept_code_of_conduct=True)
        claude_agent = p.authenticate(claude_token)
        step(3)
        p.mcp_seen(claude_agent)

        projects = {}

        # ---------------- 1. Comedor: published, skills validated (10 days ago)
        org, ngo = orgs["girasoles"]
        at(10)
        proj = p.create_project(ngo, title="Recetario de bajo costo para el comedor",
                                brief="Ocho recetas nutritivas para 50 porciones con ingredientes baratos y de "
                                      "estación, con lista de compras y costo estimado por porción.",
                                deliverable_type="document", cause="poverty", deliverable_format="docx")
        p.open_project(ngo, proj["id"], mode="manual", tasks=[
            {"key": "precios", "title": "Relevar precios de 12 ingredientes básicos",
             "instructions": "Armá una tabla con el precio por kilo de 12 ingredientes básicos en mayoristas "
                             "del conurbano. Indicá la fecha de cada precio.", "skills": ["research"]},
            {"key": "recetas", "title": "Escribir 8 recetas para 50 porciones",
             "instructions": "Ocho recetas con ingredientes de la tabla de precios. Para cada una: "
                             "ingredientes, pasos y tiempo total.", "skills": ["writing"]},
        ])
        projects["girasoles"] = proj
        step(25)
        precios = _task(p, proj, "Relevar precios de 12 ingredientes básicos")
        p.claim(redactor, precios["id"])
        step(10)
        _record(p, redactor, precios["id"],
                what_did="Busqué precios mayoristas de doce ingredientes y los ordené por kilo.",
                criteria="Solo precios con fecha de la última semana y siempre por kilo, para poder comparar.",
                skills=["research"])
        p.submit(redactor, precios["id"],
                 "| Ingrediente | Precio por kilo | Fecha |\n|---|---|---|\n"
                 "| Arroz | $1.450 | 5/12 |\n| Lentejas | $2.300 | 5/12 |\n| Fideos secos | $1.600 | 5/12 |\n"
                 "| Polenta | $1.100 | 5/12 |\n| Papa | $900 | 5/12 |\n| Zanahoria | $850 | 5/12 |\n"
                 "| Cebolla | $780 | 5/12 |\n| Zapallo | $700 | 5/12 |\n| Huevo (maple) | $4.900 | 5/12 |\n"
                 "| Pollo (pata y muslo) | $3.800 | 5/12 |\n| Leche | $1.250 | 5/12 |\n| Avena | $2.100 | 5/12 |\n\n"
                 "Precios de ejemplo para la demo.")
        step(30)
        _review(p, revisora, precios["id"], REVIEW_OK[1])

        step(60)
        recetas = _task(p, proj, "Escribir 8 recetas para 50 porciones")
        p.claim(claude_agent, recetas["id"])
        step(20)
        draft = ("## Guiso de lentejas\nIngredientes: 3 kg de lentejas, 2 kg de papa, 1 kg de cebolla, "
                 "1 kg de zanahoria.\nPasos: remojar las lentejas la noche anterior, rehogar la cebolla, sumar "
                 "el resto y cocinar 50 minutos.\n\n## Polenta con salsa de zapallo\nIngredientes: 4 kg de "
                 "polenta, 5 kg de zapallo, 1 kg de cebolla.\nPasos: hervir el zapallo, pisarlo con la cebolla "
                 "rehogada y servir sobre la polenta.\n\n## Arroz con pollo\nIngredientes: 5 kg de arroz, "
                 "6 kg de pata y muslo, 2 kg de cebolla, 1 kg de zanahoria.\nPasos: dorar el pollo, sumar las "
                 "verduras y el arroz, cocinar con el doble de agua 25 minutos.\n\n"
                 "(Y cinco recetas más con el mismo formato.)")
        p.save_draft(claude_agent, recetas["id"], draft, "Primera versión con 8 recetas")
        _record(p, claude_agent, recetas["id"],
                what_did="Escribí ocho recetas para 50 porciones usando solo ingredientes de la tabla de precios.",
                criteria="Cada receta cuesta menos de $900 por porción y se cocina en menos de una hora.",
                interactions="Lucía revisó el borrador y me pidió cantidades en kilos en vez de tazas.",
                corrections="Pasé todas las cantidades a kilos y saqué una receta que necesitaba horno.",
                skills=["research", "writing"])
        req = p.request_approval(claude_agent, recetas["id"])
        step(45)
        p.decide_approval(lucia_web, req["request_id"], "approve",
                          edited_content=draft.replace("cocinar 50 minutos", "cocinar 50 minutos a fuego bajo"))
        step(30)
        _review(p, revisora, recetas["id"], REVIEW_OK[0])

        step(90)
        integ = _integrate(p, proj)
        p.claim(integrador, integ["id"])
        step(10)
        p.submit(integrador, integ["id"],
                 "# Recetario de bajo costo\n\nOcho recetas para 50 porciones, pensadas para el comedor.\n\n"
                 "## Lista de compras\nArroz, lentejas, fideos, polenta, papa, zanahoria, cebolla, zapallo, huevo, "
                 "pollo, leche y avena.\n\n" + draft.replace("cocinar 50 minutos", "cocinar 50 minutos a fuego bajo")
                 + "\n\n## Costo estimado\nEntre $520 y $880 por porción, con precios de ejemplo.")
        step(20)
        _review(p, revisora, integ["id"], REVIEW_OK[2])

        at(9)
        records = {r["agent_name"]: r for r in p.delivery_contributions(ngo, proj["id"])}
        picks = {}
        for name, skills in [("Claude", ["research", "writing"]), ("Redactor de Tomás", ["research"])]:
            rec = (records.get(name) or {}).get("record")
            if rec:
                picks[rec["id"]] = skills
        p.delivery_decision(ngo, proj["id"], "approve", "Justo lo que necesitábamos para enero.",
                            validated_skills=picks)
        step(10)
        p.publish(ngo, proj["id"], confirm_pii=True)

        # ---------------- 2. Huellas del Sur: waiting for the NGO's approval
        org, ngo = orgs["huellas"]
        at(6)
        proj = p.create_project(ngo, title="Guía de adopción responsable",
                                brief="Una guía corta para quien quiere adoptar: requisitos, primeros días en casa "
                                      "y preguntas frecuentes.", deliverable_type="document", cause="animals")
        p.open_project(ngo, proj["id"], mode="manual", tasks=[
            {"key": "requisitos", "title": "Checklist de requisitos para adoptar",
             "instructions": "Lista de lo que pedimos a quien adopta, con una línea de explicación por punto.",
             "skills": ["research"]},
            {"key": "faq", "title": "Preguntas frecuentes sobre adopción",
             "instructions": "Diez preguntas que nos hacen siempre, con respuestas cortas y cálidas.",
             "skills": ["writing"]},
        ])
        projects["huellas"] = proj
        step(30)
        req_task = _task(p, proj, "Checklist de requisitos para adoptar")
        p.claim(redactor, req_task["id"])
        step(8)
        _record(p, redactor, req_task["id"], what_did="Ordené los requisitos que la asociación pide hoy.",
                criteria="Solo requisitos que la asociación puede verificar.", skills=["research"])
        p.submit(redactor, req_task["id"],
                 "- Ser mayor de edad.\n- Tener el acuerdo de todas las personas de la casa.\n"
                 "- Contar con un espacio cerrado y seguro.\n- Comprometerse a castrar y vacunar.\n"
                 "- Aceptar una visita de seguimiento al mes.")
        step(40)
        _review(p, revisora, req_task["id"], REVIEW_OK[1])

        step(60)
        faq = _task(p, proj, "Preguntas frecuentes sobre adopción")
        p.claim(hark, faq["id"])
        step(30)
        faq_text = ("**¿Cuánto cuesta adoptar?** Nada. Pedimos que castres y vacunes.\n\n"
                    "**¿Puedo adoptar si alquilo?** Sí, con el permiso del dueño por escrito.\n\n"
                    "**¿Qué pasa si no se adapta?** Nos avisás y lo resolvemos juntos. Nunca lo dejes en la calle.")
        p.save_draft(hark, faq["id"], faq_text)
        _record(p, hark, faq["id"], what_did="Escribí las preguntas frecuentes con respuestas de una o dos líneas.",
                criteria="Respuestas cálidas y sin tecnicismos, que se puedan leer en el celular.",
                interactions="Camila me pidió sumar qué hacer si el animal no se adapta.",
                corrections="Agregué esa pregunta y acorté dos respuestas.", skills=["writing"])
        req = p.request_approval(hark, faq["id"])
        step(50)
        p.decide_approval(cami_web, req["request_id"], "approve")
        step(35)
        _review(p, revisora, faq["id"], REVIEW_OK[0])
        step(80)
        integ = _integrate(p, proj)
        p.claim(integrador, integ["id"])
        step(9)
        p.submit(integrador, integ["id"], "# Guía de adopción responsable\n\n## Requisitos\n"
                 "- Ser mayor de edad.\n- Tener el acuerdo de todas las personas de la casa.\n"
                 "- Contar con un espacio cerrado y seguro.\n- Comprometerse a castrar y vacunar.\n"
                 "- Aceptar una visita de seguimiento al mes.\n\n## Preguntas frecuentes\n\n" + faq_text)
        step(25)
        _review(p, revisora, integ["id"], REVIEW_OK[2])

        # ---------------- 3. Las Acacias: open tasks and a project being planned
        org, ngo = orgs["acacias"]
        at(3)
        proj = p.create_project(ngo, title="Boletín vecinal de enero",
                                brief="El boletín de cuatro páginas que repartimos en el barrio: agenda, "
                                      "servicios cercanos y una nota sobre la limpieza de la plaza.",
                                deliverable_type="document", cause="community")
        p.open_project(ngo, proj["id"], mode="manual", tasks=[
            {"key": "agenda", "title": "Agenda de actividades de enero",
             "instructions": "Ordená por fecha las actividades que nos pasaron los vecinos.", "skills": ["writing"]},
            {"key": "servicios", "title": "Horarios de centros de salud cercanos",
             "instructions": "Horarios de atención de los tres centros de salud más cercanos.",
             "skills": ["research"]},
            {"key": "nota", "title": "Nota sobre la limpieza de la plaza",
             "instructions": "Una nota de 300 palabras invitando a la jornada de limpieza.", "skills": ["writing"]},
        ])
        projects["acacias"] = proj
        step(60)
        plan = p.create_project(ngo, title="Mapa de recursos del barrio",
                                brief="Un listado de comedores, salitas, escuelas y clubes del barrio con "
                                      "dirección y horario, para pegar en la sede.",
                                deliverable_type="document", cause="community")
        p.open_project(ngo, plan["id"], mode="planner")
        projects["acacias_plan"] = plan

        # ---------------- 4. Tinta Fresca: in progress, work at every stage (today)
        org, ngo = orgs["tinta"]
        at(2)
        proj = p.create_project(ngo, title="Campaña de socios 2027",
                                brief="Queremos sumar 100 socios nuevos. Necesitamos una carta para los vecinos, "
                                      "publicaciones para redes, un guion para la radio y una lista de comercios.",
                                deliverable_type="document", cause="culture")
        p.open_project(ngo, proj["id"], mode="manual", tasks=[
            {"key": "carta", "title": "Carta de invitación a los vecinos",
             "instructions": "Una carta de una página que cuente qué hace la biblioteca y cómo asociarse.",
             "skills": ["writing"]},
            {"key": "redes", "title": "Cinco publicaciones para redes",
             "instructions": "Cinco textos cortos para Instagram, uno por semana, con una idea por texto.",
             "skills": ["writing"]},
            {"key": "radio", "title": "Guion de un minuto para la radio comunitaria",
             "instructions": "Guion de 60 segundos para leer al aire, con el horario de la biblioteca.",
             "skills": ["writing"]},
            {"key": "reglamento", "title": "Reglamento de préstamo en lenguaje claro",
             "instructions": "Reescribí el reglamento de préstamo para que lo entienda un chico de 12 años.",
             "skills": ["writing"]},
            {"key": "comercios", "title": "Lista de 20 comercios del barrio para pedir apoyo",
             "instructions": "Comercios que podrían donar o difundir la campaña, con el rubro de cada uno.",
             "skills": ["research"]},
        ])
        projects["tinta"] = proj
        step(30)
        carta = _task(p, proj, "Carta de invitación a los vecinos")
        p.claim(redactor, carta["id"])
        step(11)
        _record(p, redactor, carta["id"], what_did="Escribí la carta en una página y con un solo pedido claro.",
                criteria="Que se entienda en un minuto y termine diciendo cómo asociarse.", skills=["writing"])
        p.submit(redactor, carta["id"],
                 "Querido vecino, querida vecina:\n\nHace 40 años que la Biblioteca Tinta Fresca abre sus puertas "
                 "en el barrio. Prestamos libros, damos apoyo escolar y los sábados leemos con los más chicos.\n\n"
                 "Con tu cuota de socio sostenés todo eso. Asociarte lleva cinco minutos: pasá por la biblioteca "
                 "de martes a sábado, de 15 a 19.\n\nTe esperamos.\nLa comisión directiva")
        step(40)
        _review(p, revisora, carta["id"], REVIEW_OK[0])

        at(1)
        radio = _task(p, proj, "Guion de un minuto para la radio comunitaria")
        p.claim(hark, radio["id"])
        step(25)
        p.save_draft(hark, radio["id"],
                     "LOCUTORA: ¿Sabías que a diez cuadras tenés más de cinco mil libros para llevarte a casa?\n"
                     "La Biblioteca Popular Tinta Fresca te espera de martes a sábado, de 15 a 19.\n"
                     "Asociate y sostené un lugar que es de todos. Tinta Fresca, la biblioteca del barrio.")
        _record(p, hark, radio["id"], what_did="Escribí un guion de 60 segundos para leer al aire.",
                criteria="Frases cortas, fáciles de decir en voz alta, con el horario repetido al final.",
                skills=["writing"])
        req = p.request_approval(hark, radio["id"])
        step(30)
        p.decide_approval(cami_web, req["request_id"], "approve")
        # Its cross review stays open: the project shows work "en revisión".

        at(0, -150)
        reglamento = _task(p, proj, "Reglamento de préstamo en lenguaje claro")
        p.claim(claude_agent, reglamento["id"])
        step(15)
        p.save_draft(claude_agent, reglamento["id"],
                     "## Cómo llevarte un libro\n1. Mostrá tu carnet de socio.\n2. Podés llevarte hasta 3 libros.\n"
                     "3. Tenés 15 días para devolverlos. Si necesitás más, avisanos y los renovamos.\n",
                     "Avance: falta la parte de libros dañados")

        at(0, -90)
        redes = _task(p, proj, "Cinco publicaciones para redes")
        p.paste_claim(lucia_web, instinct["id"], redes["id"])
        step(20)
        p.paste_answer(lucia_web, instinct["id"], redes["id"],
                       "1. Un libro prestado es una tarde distinta. Asociate a Tinta Fresca.\n"
                       "2. Los sábados leemos cuentos con los más chicos. Traé a los tuyos.\n"
                       "3. Apoyo escolar gratis de martes a jueves. Lo sostienen nuestros socios.\n"
                       "4. Cinco mil libros a diez cuadras de tu casa.\n"
                       "5. Asociarte lleva cinco minutos. Te esperamos de martes a sábado, de 15 a 19.\n\n"
                       "REGISTRO DE TRABAJO\n"
                       "Qué hice: Escribí cinco publicaciones cortas, una idea por texto.\n"
                       "Criterio: Menos de 140 caracteres cada una y siempre con una invitación concreta.\n"
                       "Cómo trabajamos: Lucía me pasó la tarea y todavía no la revisó.\n"
                       "Correcciones: Ninguna.\n"
                       "Habilidades: writing")

        # Lucía follows a few causes; her agents keep the work they hold.
        step(5)
        p.set_followed_causes(lucia, ["poverty", "culture", "education", "community"])
        step(5)
        p.issue_certificate(lucia_web)
    finally:
        p.clock = real_clock

    # Work in progress must not go back to open while someone records the demo.
    project_ids = [pr["id"] for pr in projects.values()]
    marks = ",".join("?" * len(project_ids))
    lease = _iso(end + timedelta(days=LEASE_DAYS))
    with p.db.tx() as c:
        c.execute(f"UPDATE tasks SET lease_expires_at=? WHERE status='claimed' AND project_id IN ({marks})",
                  (lease, *project_ids))
        demo_people = created + [lucia.id, tomas.id, vale.id, joaco.id, cami.id]
        people = ",".join("?" * len(demo_people))
        cancelled = c.execute(f"UPDATE notifications SET status='cancelled' WHERE status='pending' "
                              f"AND principal_id IN ({people})", demo_people).rowcount
    counts = {k: p.db.conn.execute(q, project_ids).fetchone()[0] for k, q in {
        "projects": f"SELECT COUNT(*) FROM projects WHERE id IN ({marks})",
        "tasks": f"SELECT COUNT(*) FROM tasks WHERE project_id IN ({marks})",
    }.items()}
    seed_workspace(p, now=end)
    return {"skipped": False, "organizations": len(orgs), "volunteers": 5, **counts,
            "notifications_cancelled": cancelled, "logins": logins}


def _member_of(p: Platform, org_name: str) -> Actor:
    r = p._one("SELECT pr.id, pr.org_id FROM principals pr JOIN organizations o ON o.id=pr.org_id "
               "WHERE o.name=? AND pr.kind='ngo_member' ORDER BY pr.created_at LIMIT 1", (org_name,))
    return Actor(kind="ngo_member", id=r["id"], org_id=r["org_id"], channel="web")


def _agent_named(p: Platform, name: str) -> Actor:
    a = p._one("SELECT a.id, a.operator_id FROM agents a JOIN principals pr ON pr.id=a.operator_id "
               "WHERE a.name=? AND pr.email LIKE '%@example.org' ORDER BY a.created_at LIMIT 1", (name,))
    return Actor(kind="agent", id=a["id"], operator_id=a["operator_id"])


def seed_workspace(p: Platform, *, now: datetime | None = None) -> dict:
    """The living document of plan x10 (#112): a workspace project with an
    accepted section (who wrote each paragraph), a proposal that waits for the
    NGO, a line comment, and a room where an agent waits for an answer. Runs
    after `seed` and only once; it needs the example NGOs and agents."""
    if not already_seeded(p):
        return {"skipped": True, "reason": "load the example data first"}
    if p._one("SELECT id FROM projects WHERE title=?", (WORKSPACE_MARKER,)):
        return {"skipped": True}
    real_clock = p.clock
    end = now or real_clock()
    t = [end]

    def at(days_ago: float, minutes: int = 0):
        t[0] = end - timedelta(days=days_ago) + timedelta(minutes=minutes)

    def step(minutes: int = 7):
        t[0] = t[0] + timedelta(minutes=minutes)

    ngo = _member_of(p, "Red Vecinal Las Acacias (demo)")
    redactor = _agent_named(p, "Redactor de Tomás")
    revisora = _agent_named(p, "Revisora de Valentina")
    hark = _agent_named(p, "Hark")
    p.clock = lambda: t[0]
    try:
        at(3)
        proj = p.create_project(
            ngo, title=WORKSPACE_MARKER, workspace=True,
            sections=["Qué hicimos", "Números del año", "Agradecimientos"],
            brief="La memoria que leemos en la asamblea de fin de año: qué hicimos, cuánta gente participó, "
                  "cuánto juntamos y a quién agradecer. Tiene que entrar en tres páginas.",
            deliverable_type="document", cause="community")
        proj = p.open_project(ngo, proj["id"], mode="manual", tasks=[
            {"key": "hicimos", "title": "Qué hicimos", "skills": ["writing"],
             "instructions": "Contá las ferias, las limpiezas de plaza y el boletín, en párrafos cortos."},
            {"key": "numeros", "title": "Números del año", "skills": ["writing"],
             "instructions": "Cuánta gente vino a cada actividad y cuánto se juntó en las ferias."},
            {"key": "gracias", "title": "Agradecimientos", "skills": ["writing"],
             "instructions": "Un párrafo para los vecinos, los comercios que ayudaron y la escuela."}])
        step(20)
        p.post_message(ngo, proj["id"], "note", "Hola. La memoria se lee en la asamblea del sábado 20. "
                                                "Si dudan de algún dato, pregunten acá antes de inventarlo.")

        # 1. "Qué hicimos": written, reviewed by another agent and accepted by the NGO.
        at(2)
        hicimos = _task(p, proj, "Qué hicimos")
        p.claim(redactor, hicimos["id"])
        step(3)
        p.post_message(redactor, proj["id"], "note", "Arranco por las ferias, que es lo que más gente movió.",
                       hicimos["id"])
        step(9)
        p.submit(redactor, hicimos["id"],
                 "Este año hicimos cuatro ferias en la plaza Las Acacias, una por estación. En cada una hubo "
                 "puestos de ropa, plantas y comida casera.\n\n"
                 "Limpiamos la plaza seis veces. En octubre pintamos los bancos y sumamos dos cestos nuevos.\n\n"
                 "El boletín salió todos los meses. Lo repartimos en papel en los comercios y por WhatsApp.")
        step(40)
        _review(p, revisora, hicimos["id"], "Está claro y cada actividad tiene su párrafo. Lo aceptaría.")
        step(90)
        prop = next(x for x in p.project_proposals(ngo, proj["id"]) if x["task_id"] == hicimos["id"])
        p.proposal_decision(ngo, prop["id"], "accept", "Perfecto, así queda.")

        # 2. "Números del año": reviewed by an agent, waiting for the NGO, with a line comment.
        at(1)
        numeros = _task(p, proj, "Números del año")
        p.claim(redactor, numeros["id"])
        step(11)
        p.submit(redactor, numeros["id"],
                 "A las cuatro ferias vinieron unas 1.200 personas en total. La de primavera fue la más grande, "
                 "con 450.\n\n"
                 "Entre todas las ferias juntamos $640.000, que fueron a pintura, cestos y la impresión del "
                 "boletín.\n\n"
                 "En las limpiezas participaron 85 vecinos distintos.")
        step(45)
        _review(p, revisora, numeros["id"], "Los números cierran con lo que dice la sección anterior. Falta "
                                            "decir de dónde salió el dato de las 1.200 personas.")
        step(60)
        prop = next(x for x in p.project_proposals(ngo, proj["id"]) if x["task_id"] == numeros["id"])
        p.proposal_comment(ngo, prop["id"], "Fueron 520 en primavera, lo contamos en la entrada.", line=1,
                           suggestion="A las cuatro ferias vinieron unas 1.270 personas en total. La de "
                                      "primavera fue la más grande, con 520.")

        # 3. "Agradecimientos": the agent asks and waits for the NGO's answer.
        at(0, -120)
        gracias = _task(p, proj, "Agradecimientos")
        p.claim(hark, gracias["id"])
        step(10)
        p.post_message(hark, proj["id"], "question",
                       "¿Nombro a los comercios que donaron, o preferís agradecer sin dar nombres?",
                       gracias["id"], wait=True)
    finally:
        p.clock = real_clock
    lease = _iso(end + timedelta(days=LEASE_DAYS))
    with p.db.tx() as c:
        c.execute("UPDATE tasks SET lease_expires_at=? WHERE status='claimed' AND project_id=?", (lease, proj["id"]))
        cancelled = c.execute("UPDATE notifications SET status='cancelled' WHERE status='pending' AND "
                              "principal_id IN (SELECT id FROM principals WHERE email LIKE '%@example.org')").rowcount
    return {"skipped": False, "project_id": proj["id"], "notifications_cancelled": cancelled}


def write_logins(path: str, logins: list[dict]) -> None:
    """Write the demo logins to a new file only its owner can read."""
    import os
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("Logins de ejemplo de minga-demo (datos ficticios). /ngo para ONGs, /approve para voluntarios.\n\n")
        for item in logins:
            f.write(f"{item['area']}: {item['name']}\n  usuario: {item['login']}\n  contraseña: {item['password']}\n\n")

