"""Web signup and public legal pages (issue #70).

/registro lets a volunteer or an NGO make an account on the site, with a
password of their own. The account stays pending until the 6-digit code that
Minga mails to the address is typed back on /registro/confirmar. NGOs are
announced to the admins for verification only after that.

/terminos, /privacidad and /codigo-de-conducta render the Markdown files in
minga/legal. Same headers and no-JavaScript rules as the rest of the site.
"""
from __future__ import annotations

from importlib import resources

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from . import formats, ui
from .errors import DomainError
from .platform import MIN_PASSWORD_LEN, SIGNUP_CODE_MINUTES, Platform
from .web import _HEADERS, _e, _form, client_ip

# Platform errors are written in English for the API; the site speaks Spanish.
_ES = {
    "name is required": "Falta tu nombre.",
    "name is too long": "El nombre es demasiado largo.",
    "organization name is required": "Falta el nombre de la organización.",
    "country must be a two-letter code, for example AR": "Elegí el país de la organización.",
    "that does not look like an email address": "Ese mail no parece válido.",
    f"password must have at least {MIN_PASSWORD_LEN} characters":
        f"La contraseña tiene que tener al menos {MIN_PASSWORD_LEN} caracteres.",
    "password is too long": "La contraseña es demasiado larga.",
    "you have to accept the code of conduct": "Para sumarte tenés que aceptar el código de conducta.",
    "too many accounts created from this network; try again in an hour":
        "Se crearon muchas cuentas desde esta red. Probá de nuevo en una hora.",
    "wrong code": "Ese código no es correcto.",
    "this code is no longer valid; ask for a new one": "Ese código ya no sirve. Pedí uno nuevo.",
    "this code is not valid; ask for a new one": "Ese código ya no sirve. Pedí uno nuevo.",
    "too many codes today; try again tomorrow": "Ya pediste muchos códigos hoy. Probá de nuevo mañana.",
}

PAISES = [("AR", "Argentina"), ("UY", "Uruguay"), ("CL", "Chile"), ("PY", "Paraguay"), ("BO", "Bolivia"),
          ("PE", "Perú"), ("CO", "Colombia"), ("MX", "México"), ("ES", "España"), ("US", "Estados Unidos"),
          ("GB", "Reino Unido")]

LEGAL = {
    "/terminos": ("terminos.md", "Términos de uso"),
    "/privacidad": ("privacidad.md", "Política de privacidad"),
    "/codigo-de-conducta": ("conducta.md", "Código de conducta"),
}


def _es(exc: DomainError) -> str:
    return _ES.get(exc.message, "No pudimos crear la cuenta. Revisá los datos y probá de nuevo.")


def _top() -> str:
    return ui.header(right='<a class="btn btn-sec btn-chico" href="/approve">Entrar</a>')


def _page(title: str, body: str, status: int = 200, kicker: str = "") -> HTMLResponse:
    head = f'<div class="titulo">{kicker}<h1>{_e(title)}</h1></div>'
    doc = ui.document(title, _top() + f'<main class="wrap angosto">{head}{body}</main>' + _pie())
    return HTMLResponse(doc, status_code=status, headers=_HEADERS)


def _pie() -> str:
    return ('<footer class="pie"><div class="aguayo" aria-hidden="true"></div><div class="in">'
            '<span>Minga · minga es trabajo comunitario</span>'
            '<span class="fila"><a href="/terminos">Términos</a><a href="/privacidad">Privacidad</a>'
            '<a href="/codigo-de-conducta">Código de conducta</a></span></div></footer>')


def _err(msg: str) -> str:
    return f'<p class="err" role="alert">{_e(msg)}</p>' if msg else ""


def _campo(name: str, label: str, value: str = "", *, kind: str = "text", auto: str = "", required=True,
           hint: str = "") -> str:
    val = f' value="{_e(value)}"' if value and kind != "password" else ""
    ac = f' autocomplete="{auto}"' if auto else ""
    extra = f' minlength="{MIN_PASSWORD_LEN}"' if kind == "password" else ""
    small = f"<small>{_e(hint)}</small>" if hint else ""
    return (f'<label class="campo">{_e(label)}<input name="{name}" type="{kind}"{val}{ac}{extra}'
            f'{" required" if required else ""}></label>{small}')


def elegir_page() -> HTMLResponse:
    body = (
        '<p>Elegí cómo participás.</p><section class="puertas">'
        '<div class="puerta ong"><span class="k">Para ONGs</span><h2>Pedí trabajo</h2>'
        '<p>Explicanos qué necesitás y conectamos esa tarea con voluntarios listos para resolverla.</p>'
        '<small>Antes de pedir, verificamos la organización.</small>'
        '<div class="acc"><a class="btn btn-tinta" href="/registro/ong">Registrar mi ONG</a></div></div>'
        '<div class="puerta vol"><span class="k">Para voluntarios</span><h2>Sumá tu agente</h2>'
        '<p>Tu agente prepara el trabajo y vos decidís qué se envía.</p>'
        '<small>Usás tu propia cuenta: Minga no pide claves de nadie.</small>'
        '<div class="acc"><a class="btn" href="/registro/voluntario">Crear mi cuenta</a></div></div>'
        '</section><p>¿Ya tenés cuenta? <a href="/approve">Entrá como voluntario</a> o '
        '<a href="/ngo">como ONG</a>.</p>')
    return _page("Sumate a minga", body)


def voluntario_page(form: dict | None = None, error: str = "", status: int = 200) -> HTMLResponse:
    f = form or {}
    body = (_err(error) + '<form class="pila persona" method="post" action="/registro/voluntario">'
            + _campo("name", "Tu nombre", f.get("name", ""), auto="name")
            + _campo("email", "Mail", f.get("email", ""), kind="email", auto="email",
                     hint="Te mandamos un código para confirmarlo.")
            + _campo("password", "Contraseña", kind="password", auto="new-password",
                     hint=f"Al menos {MIN_PASSWORD_LEN} caracteres. Guardala donde tu agente no pueda leerla.")
            + '<label class="fila"><input type="checkbox" name="conduct" value="1" required'
            + (" checked" if f.get("conduct") else "") + '> <span>Acepto el '
            '<a href="/codigo-de-conducta">código de conducta</a>, los <a href="/terminos">términos</a> y la '
            '<a href="/privacidad">política de privacidad</a>.</span></label>'
            '<div><button type="submit">Crear cuenta <span aria-hidden="true">→</span></button></div></form>'
            '<p class="nota">No hace falta ninguna clave de proveedor. Tu agente se conecta después, con tu '
            'propia cuenta.</p>')
    return _page("Crear tu cuenta de voluntario", body, status, kicker=ui.sello("agente", "Codo a codo"))


def ong_page(form: dict | None = None, error: str = "", status: int = 200) -> HTMLResponse:
    f = form or {}
    sel = f.get("country", "AR")
    opts = "".join(f'<option value="{c}"{" selected" if c == sel else ""}>{_e(n)}</option>' for c, n in PAISES)
    body = (_err(error) + '<form class="pila persona" method="post" action="/registro/ong">'
            + ui.seccion("01", "La organización", small=True)
            + _campo("org_name", "Nombre de la organización", f.get("org_name", ""), auto="organization")
            + f'<label class="campo">País<select name="country" required>{opts}</select></label>'
            + _campo("legal_id", "CUIT o identificación fiscal", f.get("legal_id", ""), required=False,
                     hint="Lo usamos para verificar la organización en registros públicos.")
            + _campo("website", "Sitio web o red social", f.get("website", ""), kind="url", auto="url",
                     required=False)
            + ui.seccion("02", "Quién la representa", small=True)
            + _campo("contact_name", "Tu nombre", f.get("contact_name", ""), auto="name")
            + _campo("email", "Mail", f.get("email", ""), kind="email", auto="email",
                     hint="Te mandamos un código para confirmarlo.")
            + _campo("password", "Contraseña", kind="password", auto="new-password",
                     hint=f"Al menos {MIN_PASSWORD_LEN} caracteres.")
            + '<label class="fila"><input type="checkbox" name="terms" value="1" required'
            + (" checked" if f.get("terms") else "") + '> <span>Puedo actuar en nombre de la organización y '
            'acepto los <a href="/terminos">términos</a> y la <a href="/privacidad">política de privacidad</a>.'
            '</span></label>'
            '<p class="warn">La cuenta queda pendiente de verificación. Podés entrar y armar tu primer pedido, '
            'pero los voluntarios lo ven recién cuando verificamos la organización.</p>'
            '<div><button type="submit">Registrar la ONG <span aria-hidden="true">→</span></button></div></form>')
    return _page("Registrar tu ONG", body, status)


def confirmar_page(signup: str, email: str = "", error: str = "", notice: str = "",
                   status: int = 200) -> HTMLResponse:
    where = f"a <b>{_e(email)}</b>" if email else "a tu mail"
    ok = f'<p class="ok" role="status">{_e(notice)}</p>' if notice else ""
    body = (_err(error) + ok + f'<p>Te mandamos un código de 6 dígitos {where}. Vence en {SIGNUP_CODE_MINUTES} '
            'minutos. Hasta que lo confirmes, la cuenta no puede entrar.</p>'
            '<form class="pila persona" method="post" action="/registro/confirmar">'
            f'<input type="hidden" name="s" value="{_e(signup)}">'
            '<label class="campo">Código<input name="code" required inputmode="numeric" '
            'autocomplete="one-time-code" pattern="[0-9 ]{6,7}" maxlength="7"></label>'
            '<div><button type="submit">Confirmar <span aria-hidden="true">→</span></button></div></form>'
            '<form method="post" action="/registro/reenviar" class="fila">'
            f'<input type="hidden" name="s" value="{_e(signup)}">'
            '<span class="nota">¿No llegó? Mirá en spam o</span>'
            '<button class="sec btn-chico" type="submit">mandame otro código</button></form>')
    return _page("Confirmá tu mail", body, status)


def legal_page(path: str) -> HTMLResponse:
    name, title = LEGAL[path]
    text = resources.files("minga").joinpath("legal", name).read_text(encoding="utf-8")
    blocks = formats.parse_markdown(text)
    if blocks and blocks[0][0] == "h" and blocks[0][1] == 1:
        blocks = blocks[1:]  # the page draws its own title
    body = f'<div class="legal">{formats.blocks_html(blocks, local_links=True)}</div>'
    return _page(title, body)


def register_signup(app: FastAPI, platform: Platform, *, trust_proxy: bool | str = False,
                    cookie_secure: bool = True) -> None:
    P = platform

    def _mail_now(response: HTMLResponse) -> HTMLResponse:
        """The code goes out right after the page answers, not on the next sweep (#92)."""
        response.background = BackgroundTask(P.send_account_mail_now)
        return response

    @app.get("/registro", include_in_schema=False)
    def registro():
        return elegir_page()

    @app.get("/registro/voluntario", include_in_schema=False)
    def registro_voluntario():
        return voluntario_page()

    @app.post("/registro/voluntario", include_in_schema=False)
    async def registro_voluntario_post(request: Request):
        form = await _form(request)
        try:
            res = await run_in_threadpool(
                lambda: P.signup_volunteer(name=form.get("name", ""), email=form.get("email", ""),
                                           password=form.get("password", ""),
                                           accept_code_of_conduct=form.get("conduct") == "1",
                                           ip=client_ip(request, trust_proxy)))
        except DomainError as exc:
            return voluntario_page(form, _es(exc), 400)
        return _mail_now(confirmar_page(res["signup"], res["email"]))

    @app.get("/registro/ong", include_in_schema=False)
    def registro_ong():
        return ong_page()

    @app.post("/registro/ong", include_in_schema=False)
    async def registro_ong_post(request: Request):
        form = await _form(request)
        if form.get("terms") != "1":
            return ong_page(form, "Para registrar la ONG tenés que aceptar los términos.", 400)
        try:
            res = await run_in_threadpool(
                lambda: P.signup_organization(org_name=form.get("org_name", ""), country=form.get("country", ""),
                                              legal_id=form.get("legal_id"), website=form.get("website"),
                                              contact_name=form.get("contact_name", ""),
                                              email=form.get("email", ""), password=form.get("password", ""),
                                              ip=client_ip(request, trust_proxy)))
        except DomainError as exc:
            return ong_page(form, _es(exc), 400)
        return _mail_now(confirmar_page(res["signup"], res["email"]))

    @app.get("/registro/confirmar", include_in_schema=False)
    def registro_confirmar(s: str = ""):
        if not s:
            return RedirectResponse("/registro", status_code=303)
        return confirmar_page(s)

    @app.post("/registro/confirmar", include_in_schema=False)
    async def registro_confirmar_post(request: Request):
        form = await _form(request)
        signup = form.get("s", "")
        try:
            res = await run_in_threadpool(P.confirm_signup, signup, form.get("code", "").replace(" ", ""))
        except DomainError as exc:
            return confirmar_page(signup, error=_es(exc), status=403)
        # Straight in (#146): the volunteer lands on their first steps, the NGO on its first request.
        volunteer = res["kind"] == "volunteer"
        where = "/approve" if volunteer else "/ngo/new?bienvenida=1"
        resp = RedirectResponse(where, status_code=303)
        resp.set_cookie("minga_web" if volunteer else "minga_ngo", res["session"]["token"], httponly=True,
                        samesite="strict", secure=cookie_secure, path="/approve" if volunteer else "/ngo",
                        max_age=12 * 3600)
        return resp

    @app.post("/registro/reenviar", include_in_schema=False)
    async def registro_reenviar(request: Request):
        form = await _form(request)
        signup = form.get("s", "")
        try:
            await run_in_threadpool(P.resend_signup_code, signup)
        except DomainError as exc:
            return confirmar_page(signup, error=_es(exc), status=429)
        return _mail_now(confirmar_page(signup, notice="Te mandamos un código nuevo. El anterior ya no sirve."))

    for path in LEGAL:
        app.add_api_route(path, (lambda p=path: legal_page(p)), methods=["GET"], include_in_schema=False)
