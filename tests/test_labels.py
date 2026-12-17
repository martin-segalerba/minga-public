"""Words Minga shows people (#101–#104)."""
from minga.agents_web import _agent_card, agents_summary
from minga.labels import habilidad, plural, titulo_tarea
from minga.ngo_web import skill_picks_html


def test_plural():
    assert plural(1, "tarea entregada", "tareas entregadas") == "tarea entregada"
    assert plural(0, "tarea entregada", "tareas entregadas") == "tareas entregadas"
    assert plural(2, "ONG ayudada", "ONGs ayudadas") == "ONGs ayudadas"


def test_skill_labels_in_spanish_and_free_text_kept():
    assert habilidad("research") == "Investigación"
    assert habilidad("Writing") == "Redacción"
    assert habilidad("review") == "Revisión"
    assert habilidad("diseño gráfico") == "Diseño gráfico"


def test_task_titles_in_spanish_without_nesting():
    assert titulo_tarea("Review: Integrate: Guía") == "Revisión de la entrega final: Guía"
    assert titulo_tarea("Integrate: Guía") == "Entrega final: Guía"
    assert titulo_tarea("Review: Escribir el folleto") == "Revisión: Escribir el folleto"
    assert titulo_tarea("Revisión de la entrega final: Guía") == "Revisión de la entrega final: Guía"
    assert titulo_tarea("Escribir el folleto") == "Escribir el folleto"


def _agent(**kw):
    a = {"id": "a1", "name": "Pluma", "state": "active", "holding": 0, "accepted": 1, "reviews": 1,
         "supervision": "supervised", "capabilities": ["research", "writing"], "connection": "mcp",
         "mcp_connected_at": None, "last_seen_at": None, "paused_at": None, "pledge": {"shared_with": 0}}
    a.update(kw)
    return a


def test_agent_summary_singular():
    html = agents_summary([_agent()])
    assert "1 entrega aceptada" in html and "1 entregas" not in html
    assert "3 entregas aceptadas" in agents_summary([_agent(accepted=3)])


def test_active_agent_card_does_not_say_paused():
    html = _agent_card(_agent(), "csrf")
    assert "Pausado" not in html and "Toma tareas nuevas" in html
    assert "Investigación, Redacción" in html and "research" not in html
    assert "En pausa desde" in _agent_card(_agent(state="paused", paused_at="2026-12-17T10:00:00"), "csrf")


def test_ngo_validates_skills_with_spanish_labels():
    contribs = [{"record": {"id": "r1", "skills": ["research", "writing"]}, "validated": [],
                 "volunteer_name": "Lucía", "title": "Review: Integrate: Guía"}]
    html = skill_picks_html(contribs)
    assert "> Investigación</label>" in html and 'value="research"' in html  # the stored key does not change
    assert "Revisión de la entrega final: Guía" in html and "Review:" not in html

