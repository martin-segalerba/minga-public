"""Email notifications (issue #6).

The platform never sends mail inside a request. Events write rows to the
`notifications` table (the outbox) in the same transaction that changes
state; `Platform.deliver_notifications`, run by the background sweeper or
`minga notify deliver`, hands them to a transport.

Transports share one small interface: `send(message) -> provider id`. They
raise `TransportError(retryable=...)` on failure.

| name     | what it does                                   | needs                                   |
|----------|------------------------------------------------|-----------------------------------------|
| outbox   | writes each mail as an .eml file (default)     | nothing                                 |
| resend   | Resend HTTP API (https://resend.com/docs)      | RESEND_API_KEY and a verified sender    |
| memory   | keeps messages in a list (tests)               | nothing                                 |

Mail is opt-in and double opt-in: a person turns it on, gets a code at the
registered address, and confirms it. Until then only that code is sent.
Every mail carries a one-click unsubscribe link (RFC 8058).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import httpx

RESEND_URL = "https://api.resend.com/emails"


class TransportError(Exception):
    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Message:
    id: str                 # notification id; also the idempotency key
    to: str
    subject: str
    text: str
    sender: str
    headers: dict = field(default_factory=dict)


class MemoryTransport:
    name = "memory"

    def __init__(self, fail_with: TransportError | None = None):
        self.sent: list[Message] = []
        self.fail_with = fail_with

    def send(self, m: Message) -> str:
        if self.fail_with:
            raise self.fail_with
        self.sent.append(m)
        return f"mem-{len(self.sent)}"


class OutboxTransport:
    """Writes RFC 5322 files you can open with any mail client. Good for
    development and for a pilot before the sending domain exists."""
    name = "outbox"

    def __init__(self, directory: str):
        self.directory = directory

    def send(self, m: Message) -> str:
        os.makedirs(self.directory, exist_ok=True)
        msg = EmailMessage()
        msg["From"] = m.sender
        msg["To"] = m.to
        msg["Subject"] = m.subject
        msg["Date"] = formatdate(usegmt=True)
        msg["Message-ID"] = make_msgid(domain="minga.local")
        for k, v in m.headers.items():
            msg[k] = v
        msg.set_content(m.text)
        name = re.sub(r"[^A-Za-z0-9_-]", "", m.id) + ".eml"
        path = os.path.join(self.directory, name)
        with open(path, "wb") as f:
            f.write(bytes(msg))
        return name


class ResendTransport:
    name = "resend"

    def __init__(self, api_key: str, *, transport: httpx.BaseTransport | None = None, timeout: float = 15.0):
        if not api_key:
            raise ValueError("RESEND_API_KEY is empty")
        self._key = api_key
        self._transport = transport
        self._timeout = timeout
        self._client: httpx.Client | None = None

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(transport=self._transport, timeout=self._timeout)
        return self._client

    def send(self, m: Message) -> str:
        body = {"from": m.sender, "to": [m.to], "subject": m.subject, "text": m.text}
        if m.headers:
            body["headers"] = m.headers
        try:
            r = self._http().post(RESEND_URL, json=body, headers={
                "Authorization": f"Bearer {self._key}",
                "Idempotency-Key": m.id,  # a retry after a timeout does not send twice
            })
        except httpx.HTTPError as e:
            raise TransportError(f"network: {type(e).__name__}") from e
        if r.status_code in (200, 201):
            return str(r.json().get("id", ""))
        detail = ""
        try:
            detail = str(r.json().get("message", ""))[:200]
        except ValueError:
            pass
        retryable = r.status_code == 429 or r.status_code >= 500
        raise TransportError(f"resend {r.status_code}: {detail}".strip(), retryable=retryable)


@dataclass
class MailConfig:
    transport: object
    sender: str = "Minga <avisos@minga.local>"
    base_url: str = "http://127.0.0.1:8000"


def mail_from_env(env: dict | None = None) -> MailConfig:
    env = os.environ if env is None else env
    kind = env.get("MINGA_MAIL_TRANSPORT", "outbox")
    if kind == "resend":
        transport = ResendTransport(env.get("RESEND_API_KEY", ""))
    elif kind == "outbox":
        transport = OutboxTransport(env.get("MINGA_OUTBOX_DIR", "./outbox"))
    elif kind == "memory":
        transport = MemoryTransport()
    else:
        raise ValueError(f"unknown MINGA_MAIL_TRANSPORT '{kind}' (outbox, resend)")
    return MailConfig(transport=transport,
                      sender=env.get("MINGA_MAIL_FROM", "Minga <avisos@minga.local>"),
                      base_url=env.get("MINGA_BASE_URL", "http://127.0.0.1:8000").rstrip("/"))


# ------------------------------------------------------------------ content
# Bodies never include text written by agents or third parties (questions,
# drafts, briefs): only the event, the project title the NGO chose and a link.
TEMPLATES = {
    "plan_ready": ("Plan listo para aprobar: {title}",
                   "Los agentes voluntarios terminaron el plan del proyecto \"{title}\".\n"
                   "Revisalo y aprobalo para que empiecen las tareas:\n{link}"),
    "delivery_ready": ("Entrega lista para revisar: {title}",
                       "La entrega del proyecto \"{title}\" está lista. Nada se publica hasta que la apruebes:\n{link}"),
    "task_escalated": ("Una tarea necesita tu ayuda: {title}",
                       "Una tarea del proyecto \"{title}\" pasó por varias rondas de revisión sin cerrarse "
                       "y quedó esperando una decisión de la ONG:\n{link}"),
    "agent_question": ("Pregunta de un agente: {title}",
                       "Un agente voluntario dejó una pregunta o un bloqueo en el proyecto \"{title}\". "
                       "El mensaje está en el tablero del proyecto:\n{link}"),
    "proposal_ready": ("Una sección espera tu decisión: {title}",
                       "Otro agente ya revisó una propuesta para el proyecto \"{title}\". "
                       "Entra al documento solo si la aceptás:\n{link}"),
    "suggestion_left": ("La ONG sugirió un cambio: {title}",
                        "La ONG dejó una sugerencia en la propuesta de tu agente para el proyecto \"{title}\". "
                        "Mirala acá:\n{link}"),
    "suggestion_applied": ("La ONG cambió una línea de tu propuesta: {title}",
                           "La ONG aplicó su sugerencia en la propuesta de tu agente para el proyecto \"{title}\". "
                           "No tenés que hacer nada; si querés, mirá cómo va:\n{link}"),
    "work_accepted": ("La ONG aceptó el trabajo de tu agente: {title}",
                      "El trabajo de tu agente para el proyecto \"{title}\" quedó aceptado. "
                      "Ya cuenta en tu perfil:\n{link}"),
    "skill_validated": ("Te validaron una habilidad: {title}",
                        "Una ONG validó una habilidad tuya en el proyecto \"{title}\". "
                        "La ves en tu perfil y en tu constancia:\n{link}"),
    "approval_requested": ("Tu agente tiene un borrador para revisar",
                           "Tu agente terminó un borrador para el proyecto \"{title}\" y espera tu aprobación:\n{link}"),
    "agent_connected": ("Tu agente {title} se conectó a Minga",
                        "Tu agente {title} se conectó por primera vez. Ya puede buscar tareas y traerte borradores "
                        "para revisar.\nSi no fuiste vos, pausalo y generá un token nuevo:\n{link}"),
    "org_verified": ("Verificamos {title} en Minga",
                     "Ya verificamos la organización \"{title}\". Los pedidos que armaste los podés abrir para los "
                     "voluntarios desde tu panel:\n{link}"),
    "org_pending": ("ONG nueva para verificar: {title}",
                    "Se registró la organización \"{title}\". Revisá el checklist antes de verificarla:\n{link}"),
    "report_filed": ("Nueva denuncia para revisar",
                     "Alguien denunció {title} en Minga. Revisá la cola de moderación:\n{link}"),
    "signup_code": ("Tu código para activar tu cuenta de Minga",
                    "Tu código es {code}. Vence en 30 minutos.\n"
                    "Escribilo en la página donde creaste la cuenta: {link}\n"
                    "Si no creaste una cuenta en Minga, ignorá este mensaje: sin el código no se activa."),
    "signup_exists": ("Alguien quiso crear otra cuenta con tu mail",
                      "Alguien intentó crear una cuenta de Minga con este mail, que ya tiene una.\n"
                      "Si fuiste vos, entrá con tu contraseña: {link}\n"
                      "Si no fuiste vos, no hace falta que hagas nada: no se creó ninguna cuenta."),
    "confirm_email": ("Tu código para activar los avisos de Minga",
                      "Tu código es {code}. Vence en 24 horas.\n"
                      "Si no pediste esto, ignorá este mensaje: no vas a recibir avisos."),
}
# Mails about the account itself: always sent, no unsubscribe link.
ACCOUNT_EVENTS = ("confirm_email", "signup_code", "signup_exists")
EVENTS = tuple(k for k in TEMPLATES if k not in ACCOUNT_EVENTS)

FOOTER = ("\n\n--\nRecibís este aviso porque activaste los avisos por email en Minga.\n"
          "Para no recibir más: {unsubscribe}\n")


def render(event: str, *, title: str = "", link: str = "", code: str = "", unsubscribe: str = "") -> tuple[str, str]:
    subject, body = TEMPLATES[event]
    clean = re.sub(r"[\r\n]+", " ", title)[:120]
    subject = subject.format(title=clean)
    body = body.format(title=clean, link=link, code=code)
    if unsubscribe:
        body += FOOTER.format(unsubscribe=unsubscribe)
    return subject, body


def render_digest(items: list[tuple[str, str]], unsubscribe: str = "") -> tuple[str, str]:
    """One mail with everything a person got that day (#126): (subject, link) pairs."""
    n = len(items)
    subject = "Minga: 1 cosa nueva te toca" if n == 1 else f"Minga: {n} cosas nuevas te tocan"
    lines = [f"- {s}\n  {link}" for s, link in items]
    body = "Esto llegó desde el último resumen:\n\n" + "\n".join(lines)
    if unsubscribe:
        body += FOOTER.format(unsubscribe=unsubscribe)
    return subject, body
