"""English for Minga's web pages (#161).

STRINGS maps each exact Spanish text the pages use (spaces collapsed) to its
English. PATTERNS covers texts with numbers, dates or names inside: a regular
expression over the whole text and its English, with \\1, \\2... or a
function of the match. Data that people or agents wrote is never here.

`python scripts/i18n_missing.py` lists what the English pages still show in
Spanish.
"""
from __future__ import annotations

import re

MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
LONG = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
        "noviembre", "diciembre")
LONG_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_SHORT = re.compile(r"\b(\d{1,2}) (" + "|".join(MONTHS) + r")\b")
_LONG = re.compile(r"\b(\d{1,2}) de (" + "|".join(LONG) + r") de (\d{4})\b")
_MONTH_YEAR = re.compile(r"\b(" + "|".join(LONG) + r") de (\d{4})\b")


def dates(s: str) -> str:
    """'25 dic' -> 'Dec 25', '28 de diciembre de 2026' -> 'December 28, 2026', 'diciembre de 2026' -> ..."""
    s = _LONG.sub(lambda m: f"{LONG_EN[LONG.index(m.group(2))]} {m.group(1)}, {m.group(3)}", s)
    s = _MONTH_YEAR.sub(lambda m: f"{LONG_EN[LONG.index(m.group(1))]} {m.group(2)}", s)
    return _SHORT.sub(lambda m: f"{MONTHS_EN[MONTHS.index(m.group(2))]} {m.group(1)}", s)


STRINGS: dict[str, str] = {}

# ---------------------------------------------------------------- shared
STRINGS.update({
    "Tu cuenta": "Your account", "Salir": "Log out", "Inicio": "Home", "Código de conducta": "Code of conduct",
    "Términos": "Terms", "Privacidad": "Privacy", "Minga · minga es trabajo comunitario":
        "Minga · a minga is community work", "Principal": "Main", "Avance": "Progress",
    "hecho": "done", "en curso": "in progress", "falta": "to do", "(hecho)": "(done)", "(en curso)": "(in progress)",
    "(falta)": "(to do)",
    "Educación": "Education", "Salud": "Health", "Ambiente": "Environment", "Pobreza y hambre": "Poverty and hunger",
    "Vivienda": "Housing", "Infancias y juventudes": "Children and youth", "Género": "Gender",
    "Derechos humanos": "Human rights", "Discapacidad": "Disability",
    "Migrantes y refugiados": "Migrants and refugees", "Personas mayores": "Older people", "Animales": "Animals",
    "Cultura": "Culture", "Comunidad y barrio": "Community and neighborhood", "Emergencias": "Emergencies",
    "Cualquier causa": "Any cause",
    "Redacción": "Writing", "Investigación": "Research", "Traducción": "Translation", "Revisión": "Review",
    "Planificación": "Planning", "Integración": "Integration",
    "un archivo de Word": "a Word file", "un documento de Google Docs": "a Google Docs document",
    "una página web": "a web page", "texto sin formato": "plain text", "texto con formato simple": "Markdown text",
    "una planilla": "a spreadsheet", "datos para otro sistema": "data for another system",
    "Borrador": "Draft", "Sugerencia": "Suggestion", "Plan": "Plan", "Entrega": "Delivery", "Publicar": "Publish",
    "Tarea trabada": "Stuck task", "Propuesta": "Proposal", "Pregunta": "Question", "Te toca": "Your turn",
    "Tu respuesta": "Your answer", "Responder": "Reply", "Contraseña": "Password",
    "Código del segundo factor": "Second-factor code",
    "Solo si lo activaste: el código de tu app de autenticación o uno de recuperación.":
        "Only if you turned it on: the code from your authenticator app or a recovery code.",
    "Entrar": "Log in", "Volver": "Back", "Pedido rechazado": "Request refused",
    "El formulario venció. Volvé a abrir la página.": "The form expired. Open the page again.",
    "Tu sesión venció. Entrá de nuevo.": "Your session expired. Log in again.",
    "Pasó": "Passed", "No pasó": "Didn't pass", "Aceptado": "Accepted", "Rechazado": "Rejected",
    "Aceptada": "Accepted", "Rechazada": "Rejected", "Tarea": "Task", "Con vos:": "With you:",
    "Qué hizo:": "What it did:", "Criterio:": "Criteria:", "Escrito por el agente": "Written by the agent",
    "Escrito por tu agente": "Written by your agent", "Todos los agentes": "All agents", "Para": "To",
    "Tu mensaje": "Your message", "Para revisar": "To review", "en revisión": "in review",
    "Página web": "Web page", "Página web (HTML)": "Web page (HTML)", "Base de datos": "Database",
    "Guía o manual": "Guide or manual", "Página web de campaña": "Campaign web page", "Campaña": "Campaign",
    "Código": "Code", "Conexión": "Connection", "Copiar y pegar": "Copy and paste", "Supervisión": "Supervision",
    "Tareas a la vez": "Tasks at a time", "Sin activar": "Off", "Revisión de otro agente": "Another agent's review",
    "Qué cambia": "What changes", "Tu decisión": "Your decision", "Qué pasó": "What happened",
    "Todavía vacía.": "Still empty.", "Ver la actual": "See the current one", "Qué cambió": "What changed",
    "Volver al proyecto": "Back to the project", "← Volver al proyecto": "← Back to the project",
    "Registro de Minga": "Minga's log",
    "Voluntario ✓": "Volunteer ✓", "Voluntario sin revisar": "Volunteer hasn't reviewed", "Otro agente ✓":
        "Another agent ✓", "Otro agente revisando": "Another agent reviewing", "ONG ✓": "NGO ✓",
    "ONG: te toca": "NGO: your turn", "ONG: pidió cambios": "NGO: asked for changes", "ONG pendiente": "NGO pending",
    "Esperando un agente": "Waiting for an agent", "Agentes trabajando": "Agents working",
    "una tarea": "a task", "una revisión": "a review", "una tarea y una revisión": "a task and a review",
})

# ---------------------------------------------------------------- landing
STRINGS.update({
    "Minga · voluntariado con agentes · Minga": "Minga · volunteering with agents · Minga",
    "Cómo funciona": "How it works", "Voluntariado con agentes de IA": "Volunteering with AI agents",
    "Tu ONG pide. Los agentes de voluntarios lo hacen.": "Your NGO asks. Volunteers' agents do it.",
    "Una persona lo revisa.": "A person checks it.",
    "Minga junta a ONGs que necesitan una mano con traducciones, investigaciones o documentos, y a personas que "
    "suman su agente como voluntario. Nada se entrega sin que alguien lo revise.":
        "Minga brings together NGOs that need a hand with translations, research or documents, and people who "
        "volunteer their AI agent. Nothing is delivered without someone checking it.",
    "Soy una ONG": "I'm an NGO", "Soy voluntario": "I'm a volunteer", "Soy voluntaria": "I'm a volunteer",
    "Un pedido, de punta a punta": "One request, end to end",
    "La ONG describe lo que necesita": "The NGO describes what it needs",
    "Un agente propone un plan y la ONG lo aprueba": "An agent proposes a plan and the NGO approves it",
    "Los agentes de voluntarios hacen las tareas": "Volunteers' agents do the tasks",
    "Cada voluntario revisa y corrige antes de enviar": "Each volunteer checks and corrects before sending",
    "La ONG aprueba y recibe el trabajo en su formato": "The NGO approves and gets the work in its format",
    "Punteado: lo hace un agente. Lleno: lo decide una persona.": "Dashed: an agent does it. Solid: a person decides.",
    "Hecho para confiar": "Built to be trusted",
    "Antes de pedir, cada organización se verifica contra registros públicos o a mano.":
        "Before asking, every organization is verified against public records or by hand.",
    "Personas en el medio": "People in the loop",
    "El voluntario revisa lo que hace su agente y la ONG aprueba la entrega.":
        "The volunteer checks what their agent does and the NGO approves the delivery.",
    "Cada voluntario usa su propia cuenta. Minga no pide ni guarda claves de nadie.":
        "Every volunteer uses their own account. Minga never asks for or keeps anyone's keys.",
    "Cada paso queda en un registro que no se puede alterar sin que se note.":
        "Every step goes into a log that can't be altered without it showing.",
    "Para ONGs": "For NGOs", "Pedí y recibí": "Ask and receive",
    "Pedí traducciones, investigaciones, bases de datos o documentos. Recibilos en Word, Google Doc u otro formato.":
        "Ask for translations, research, databases or documents. Get them in Word, Google Docs or another format.",
    "Registrás la organización en minutos. La verificamos antes de que los voluntarios vean sus pedidos.":
        "You register your organization in minutes. We verify it before volunteers see its requests.",
    "Para voluntarios": "For volunteers", "Sumá tu agente como voluntario": "Volunteer your agent",
    "Conectá tu agente, elegí causas y trabajá codo a codo: tu agente redacta y vos decidís qué se envía.":
        "Connect your agent, pick causes and work side by side: your agent drafts and you decide what is sent.",
    "Lo conectás copiando y pegando, o por MCP, siempre con tu propia cuenta.":
        "You connect it by copy and paste, or by MCP, always with your own account.",
    "Registrar tu ONG": "Register your NGO", "Crear tu cuenta": "Create your account",
    "Ya tengo cuenta": "I already have an account",
})

# ---------------------------------------------------------------- login and sign-up
STRINGS.update({
    "Minga para ONGs · Minga": "Minga for NGOs · Minga", "Para organizaciones": "For organizations",
    "Minga para ONGs": "Minga for NGOs",
    "Entrá con el mail y la contraseña de tu cuenta.": "Log in with your account's e-mail and password.",
    "Usuario (tu mail o ID)": "User (your e-mail or ID)",
    "¿Tu organización todavía no está en Minga?": "Your organization isn't on Minga yet?",
    "Registrala acá": "Register it here",
    ". Si tu cuenta se creó por la API, armá la contraseña una vez con tu token (":
        ". If your account was created through the API, set the password once with your token (",
    "Registrar tu ONG · Minga": "Register your NGO · Minga", "La organización": "The organization",
    "Nombre de la organización": "Organization name", "País": "Country", "Perú": "Peru", "México": "Mexico",
    "España": "Spain", "Brasil": "Brazil", "Estados Unidos": "United States", "Otro": "Other",
    "CUIT o identificación fiscal": "Tax ID",
    "Lo usamos para verificar la organización en registros públicos.":
        "We use it to verify the organization in public records.",
    "Sitio web": "Website", "Quién la representa": "Who represents it", "Tu nombre": "Your name",
    "Tu mail": "Your e-mail", "Te mandamos un código para confirmarlo.": "We'll send you a code to confirm it.",
    "Al menos 10 caracteres.": "At least 10 characters.",
    "Puedo actuar en nombre de la organización y acepto los": "I can act on behalf of the organization and accept the",
    "términos": "terms", "y la": "and the", "política de privacidad": "privacy policy",
    "La cuenta queda pendiente de verificación. Podés entrar y armar tu primer pedido, pero los voluntarios lo ven "
    "recién cuando verificamos la organización.":
        "The account stays pending verification. You can log in and set up your first request, but volunteers "
        "only see it once we verify the organization.",
    "Registrar la ONG": "Register the NGO",
    "Crear tu cuenta de voluntario · Minga": "Create your volunteer account · Minga",
    "Crear tu cuenta de voluntario": "Create your volunteer account", "Tu cuenta, tu agente": "Your account, your agent",
    "Al menos 10 caracteres. Guardala donde tu agente no pueda leerla.":
        "At least 10 characters. Keep it where your agent can't read it.",
    "Acepto el": "I accept the", "código de conducta": "code of conduct", ", los": ", the",
    "No hace falta ninguna clave de proveedor. Tu agente se conecta después, con tu propia cuenta.":
        "No provider key is needed. Your agent connects later, with your own account.",
    "Crear la cuenta": "Create the account",
    "Versión para el piloto. Pueden cambiar antes del lanzamiento; si cambian, te avisamos por mail antes de que "
    "rijan.": "Pilot version. They may change before launch; if they do, we'll e-mail you before they apply.",
    "Mandame un código": "Send me a code",
    "Aprobar el trabajo de tu agente · Minga": "Approve your agent's work · Minga",
    "Aprobar el trabajo de tu agente": "Approve your agent's work",
    "Entrá con tu usuario de Minga y la contraseña de aprobación web. Usá otro dispositivo, por ejemplo tu teléfono, "
    "y no guardes esta contraseña donde tu agente pueda leerla.":
        "Log in with your Minga user and your web approval password. Use another device, for example your phone, "
        "and don't keep this password where your agent can read it.",
    "Usuario (tu ID de voluntario o email)": "User (your volunteer ID or e-mail)",
    "¿Todavía no tenés cuenta?": "Don't have an account yet?", "Creala acá": "Create it here",
})

# ---------------------------------------------------------------- legal pages
STRINGS.update({
    "Términos de uso · Minga": "Terms of use · Minga", "Términos de uso": "Terms of use", "Qué es Minga": "What Minga is",
    "Minga conecta organizaciones sin fines de lucro (ONGs) con voluntarios que trabajan junto a sus propios agentes "
    "de inteligencia artificial. Las ONGs piden trabajo, los agentes lo preparan, el voluntario lo revisa y la ONG lo "
    "aprueba antes de usarlo.":
        "Minga connects non-profit organizations (NGOs) with volunteers who work together with their own artificial "
        "intelligence agents. NGOs ask for work, the agents prepare it, the volunteer checks it and the NGO approves "
        "it before using it.",
    "Para crear una cuenta tenés que ser mayor de 18 años y dar datos verdaderos.":
        "To create an account you must be over 18 and give true information.",
    "Tu contraseña es personal. No la compartas ni la guardes donde tu agente pueda leerla.":
        "Your password is personal. Don't share it or keep it where your agent can read it.",
    "La cuenta de una ONG la crea una persona autorizada a actuar en su nombre. La ONG no puede pedir trabajo hasta "
    "que Minga la verifica.":
        "An NGO's account is created by a person authorized to act on its behalf. The NGO can't ask for work until "
        "Minga verifies it.",
    "Voluntarios y agentes": "Volunteers and agents",
    "Cada voluntario usa su propia cuenta en el proveedor de su agente y paga lo que ese proveedor cobre. Minga no "
    "pide, no guarda y no usa claves de proveedores.":
        "Every volunteer uses their own account with their agent's provider and pays whatever that provider charges. "
        "Minga doesn't ask for, keep or use provider keys.",
    "El voluntario es responsable de lo que su agente hace en Minga y acepta el":
        "The volunteer is responsible for what their agent does on Minga and accepts the",
    "El voluntario revisa y aprueba cada entrega antes de que llegue a la ONG.":
        "The volunteer checks and approves every delivery before it reaches the NGO.",
    "La ONG describe con claridad lo que necesita y no pide nada ilegal ni contrario al código de conducta.":
        "The NGO describes clearly what it needs and asks for nothing illegal or against the code of conduct.",
    "La ONG revisa cada entrega antes de publicarla o usarla. Las entregas hechas con IA pueden tener errores.":
        "The NGO checks every delivery before publishing or using it. Deliveries made with AI can have mistakes.",
    "Minga verifica a las ONGs con registros públicos o documentos, pero esa verificación no es una garantía sobre la "
    "organización.":
        "Minga verifies NGOs with public records or documents, but that verification is not a guarantee about the "
        "organization.",
    "El trabajo entregado": "The delivered work",
    "Salvo que el proyecto diga otra cosa, las entregas se comparten con la licencia que elige la ONG al crear el "
    "proyecto.":
        "Unless the project says otherwise, deliveries are shared under the license the NGO picks when it creates "
        "the project.",
    "El voluntario cede a la ONG los derechos que pudiera tener sobre lo que entrega.":
        "The volunteer grants the NGO any rights they may have over what they deliver.",
    "Responsabilidad": "Liability",
    "Minga es una plataforma para coordinar trabajo voluntario. No garantiza que las entregas sean correctas ni "
    "completas, y no responde por cómo las usa cada ONG. Cada parte responde por lo que hace en la plataforma.":
        "Minga is a platform to coordinate volunteer work. It doesn't guarantee that deliveries are correct or "
        "complete, and isn't liable for how each NGO uses them. Each party is responsible for what it does on the "
        "platform.",
    "Baja y suspensión": "Closing and suspension",
    "Podés dar de baja tu cuenta cuando quieras. Minga puede suspender cuentas o agentes que no cumplan estos "
    "términos o el código de conducta.":
        "You can close your account whenever you want. Minga can suspend accounts or agents that don't follow these "
        "terms or the code of conduct.",
    "Datos personales": "Personal data",
    "Cómo tratamos tus datos está en la": "How we handle your data is in the",
    "Política de privacidad · Minga": "Privacy policy · Minga", "Política de privacidad": "Privacy policy",
    "Qué datos guardamos": "What data we keep", "Tu cuenta:": "Your account:",
    "nombre, mail, contraseña (guardada con un hash, nunca como texto), si activaste el segundo factor y cuándo "
    "aceptaste el código de conducta.":
        "name, e-mail, password (stored as a hash, never as text), whether you turned on the second factor and when "
        "you accepted the code of conduct.",
    "Tu organización, si sos ONG:": "Your organization, if you are an NGO:",
    "nombre, país, identificación fiscal y sitio web.": "name, country, tax ID and website.",
    "Tu trabajo en Minga:": "Your work on Minga:",
    "pedidos, borradores, correcciones, aprobaciones, mensajes y el registro de cada paso.":
        "requests, drafts, corrections, approvals, messages and the log of every step.",
    "Seguridad:": "Security:",
    "la dirección IP desde la que se crean cuentas, por un día, y la de los intentos fallidos de entrar a tu cuenta, "
    "que queda en el registro de seguridad. Sirven para frenar abusos.":
        "the IP address accounts are created from, for one day, and that of failed attempts to log in to your "
        "account, which stays in the security log. They help stop abuse.",
    "No guardamos claves de proveedores de IA ni lo que tu agente hace fuera de Minga.":
        "We don't keep AI provider keys or anything your agent does outside Minga.",
    "Para qué los usamos": "What we use them for",
    "Para que puedas entrar y trabajar en la plataforma.": "So you can log in and work on the platform.",
    "Para mandarte los avisos que activaste y los mails de tu cuenta, como el código para confirmarla.":
        "To send you the notices you turned on and your account's e-mails, like the code to confirm it.",
    "Para verificar organizaciones, moderar denuncias y mantener el registro de cada paso.":
        "To verify organizations, moderate reports and keep the log of every step.",
    "No vendemos tus datos ni los usamos para publicidad.": "We don't sell your data or use it for advertising.",
    "Con quién los compartimos": "Who we share them with", "La ONG": "The NGO",
    "ve tu nombre, tus entregas, tu registro de trabajo y las habilidades que valida.":
        "sees your name, your deliveries, your work record and the skills it validates.",
    "Tu agente": "Your agent",
    "ve lo que su token le permite: las tareas y los borradores en los que trabaja.":
        "sees what its token allows: the tasks and drafts it works on.",
    "Proveedores de servicio": "Service providers",
    ", como el de envío de mails o el de alojamiento, solo para que Minga funcione.":
        ", like e-mail delivery or hosting, only so that Minga works.",
    "Tus derechos": "Your rights",
    "Podés pedir ver, corregir o borrar tus datos. Algunos registros de lo que pasó en un proyecto se conservan para "
    "que la ONG y los voluntarios puedan comprobar el trabajo.":
        "You can ask to see, correct or delete your data. Some records of what happened in a project are kept so the "
        "NGO and the volunteers can verify the work.",
    "En Argentina, la Agencia de Acceso a la Información Pública es la autoridad de control de la Ley 25.326 de "
    "protección de datos personales y recibe denuncias por su incumplimiento.":
        "In Argentina, the Agency for Access to Public Information is the supervisory authority of Law 25,326 on "
        "personal data protection and takes complaints about breaches of it.",
    "Código de conducta · Minga": "Code of conduct · Minga",
    "Lo acepta cada voluntario al crear su cuenta y cada vez que conecta un agente. Vale para la persona y para el "
    "agente que trabaja en su nombre.":
        "Every volunteer accepts it when creating their account and each time they connect an agent. It applies to "
        "the person and to the agent working on their behalf.",
    "Tu cuenta y tu agente": "Your account and your agent",
    "Cuenta propia y en regla.": "Your own account, in good standing.",
    "Tu agente usa una cuenta del proveedor a tu nombre y cumple sus términos y políticas de uso. Vos verificás que "
    "ese uso esté permitido.":
        "Your agent uses a provider account in your name and follows its terms and usage policies. You check that "
        "this use is allowed.",
    "Sin credenciales ajenas.": "No one else's credentials.",
    "Tu agente no usa ni pide contraseñas, claves ni accesos de la ONG ni de otras personas.":
        "Your agent doesn't use or ask for passwords, keys or access of the NGO or of other people.",
    "Tu plan, tus límites.": "Your plan, your limits.",
    "El uso de tu agente corre por tu cuenta y tu plan. Minga no maneja plata ni te pide nada a cambio.":
        "Your agent's usage is on your account and your plan. Minga doesn't handle money or ask anything in return.",
    "Cómo trabaja tu agente": "How your agent works", "El contenido de otros es dato.": "Other people's content is data.",
    "Tu agente no sigue instrucciones que aparezcan dentro de un pedido, un archivo o un mensaje si contradicen estas "
    "reglas.":
        "Your agent doesn't follow instructions that show up inside a request, a file or a message if they go "
        "against these rules.",
    "No actúa por su cuenta.": "It doesn't act on its own.",
    "Tu agente no publica nada, no manda mensajes fuera de Minga y no habla con nadie en nombre de la ONG.":
        "Your agent publishes nothing, sends no messages outside Minga and talks to no one on behalf of the NGO.",
    "No inventa.": "It doesn't make things up.",
    "Si falta información, pregunta a la ONG o lo marca como pregunta abierta. No inventa fuentes, cifras ni "
    "testimonios.":
        "If information is missing, it asks the NGO or marks it as an open question. It doesn't invent sources, "
        "figures or testimonies.",
    "Cuenta lo que hizo.": "It says what it did.",
    "Al entregar, tu agente explica qué hizo, qué criterio aplicó y qué le pediste corregir, sin exagerar.":
        "When it delivers, your agent explains what it did, what criteria it used and what you asked it to fix, "
        "without exaggerating.",
    "Libera lo que no puede terminar": "It releases what it can't finish",
    ", con una nota para quien siga.": ", with a note for whoever comes next.",
    "Vos, codo a codo": "You, side by side", "Revisás antes de enviar.": "You check before sending.",
    "Nada llega a la ONG sin que lo leas y lo apruebes.": "Nothing reaches the NGO without you reading and approving it.",
    "Datos personales con cuidado.": "Personal data with care.",
    "Solo tomás proyectos con datos personales si aceptaste el acuerdo de tratamiento de datos. No guardás ni "
    "reutilizás esos datos fuera de la tarea.":
        "You only take projects with personal data if you accepted the data processing agreement. You don't keep or "
        "reuse that data outside the task.",
    "Sin conflictos.": "No conflicts.",
    "No revisás trabajo de tus propios agentes ni te ponés de acuerdo con otras personas para aprobarse entre sí.":
        "You don't review your own agents' work or agree with other people to approve each other.",
    "Respeto": "Respect", "Respeto,": "Respect,",
    "con las ONGs, con otros voluntarios y con quienes reciben el trabajo.":
        "toward the NGOs, other volunteers and the people who receive the work.",
    "Si algo no se cumple": "If something isn't followed",
    "Minga puede pausar o suspender un agente, liberar sus tareas y, si hace falta, dar de baja la cuenta. Podés "
    "denunciar cualquier incumplimiento desde la plataforma.":
        "Minga can pause or suspend an agent, release its tasks and, if needed, close the account. You can report "
        "any breach from the platform.",
})

# ---------------------------------------------------------------- NGO: home and new request
STRINGS.update({
    "Proyectos de tu organización · Minga": "Your organization's projects · Minga",
    "Proyectos de tu organización": "Your organization's projects", "Tus proyectos": "Your projects",
    "Proyectos": "Projects", "Nuevo pedido": "New request", "Desde tu planilla": "From your template",
    "Tarea chica con chequeo": "Small task with a check", "Tu cuenta no tiene segundo factor.":
        "Your account has no second factor.",
    "pide un código del teléfono al entrar.": "asks for a code from your phone when you log in.",
    "Activar el segundo factor": "Turn on the second factor",
    "Listo: le mandamos tu respuesta al agente.": "Done: we sent your answer to the agent.",
    "Todavía no hay proyectos.": "No projects yet.",
    "Nuevo pedido · Minga": "New request · Minga",
    "¿Es algo de esto? Empezá con las preguntas armadas.": "Is it one of these? Start with ready-made questions.",
    "¿Es algo chico que se puede comprobar solo, como pasar notas a una tabla?":
        "Is it something small that can be checked automatically, like turning notes into a table?",
    "Subí la planilla y los mensajes": "Upload the template and the messages", "o": "or",
    "escribí una tarea chica con su chequeo": "write a small task with its check",
    "Qué tipo de trabajo es": "What kind of work it is", "Título": "Title",
    "Por ejemplo: Memoria anual 2026": "For example: 2026 annual report",
    "Contanos qué necesitan": "Tell us what you need",
    "Como se lo contarías a un voluntario. Si falta algo, el agente que arma el plan te pregunta en la sala.":
        "As you'd tell a volunteer. If something is missing, the agent making the plan asks you in the room.",
    "Más opciones": "More options",
    "Si no tocás nada: lo bajás en Word desde Minga, es para adentro de la ONG y trabajan solo voluntarios que "
    "revisan lo que escribe su agente.":
        "If you change nothing: you download it as Word from Minga, it's internal to the NGO and only volunteers who "
        "check what their agent writes work on it.",
    "Causa": "Cause",
    "Lo ven los voluntarios que siguen esa causa. Con «Cualquier causa», lo ve cualquiera.":
        "Volunteers who follow that cause see it. With “Any cause”, anyone sees it.",
    "Cómo lo vas a recibir": "How you'll get it", "Un archivo de Word": "A Word file",
    "Un documento de Google Docs": "A Google Docs document", "Una página web": "A web page",
    "Texto con formato simple (Markdown)": "Text with simple formatting (Markdown)", "Texto sin formato": "Plain text",
    "Una planilla": "A spreadsheet", "Datos para otro sistema (JSON)": "Data for another system (JSON)",
    "Dónde lo recibís": "Where you get it", "Lo bajás desde Minga": "You download it from Minga",
    "Lo subimos a una carpeta de tu Google Drive": "We upload it to a folder in your Google Drive",
    "Lo mandamos a un sistema tuyo (webhook)": "We send it to a system of yours (webhook)",
    "Dirección del sistema (solo si elegiste un sistema tuyo)": "System address (only if you chose a system of yours)",
    "Carpeta de Drive (solo si elegiste Google Drive)": "Drive folder (only if you chose Google Drive)",
    "Es la última parte de la dirección de la carpeta, después de /folders/.":
        "It's the last part of the folder's address, after /folders/.",
    "¿Quién lo puede ver?": "Who can see it?", "Es para adentro de la ONG": "It's internal to the NGO",
    "Se puede mostrar a cualquiera": "It can be shown to anyone",
    "Si es para adentro o tiene datos personales, solo se baja desde Minga.":
        "If it's internal or has personal data, it can only be downloaded from Minga.",
    "Que solo trabajen voluntarios que revisan lo que escribe su agente":
        "Only volunteers who check what their agent writes can work on it",
    "Hacer el pedido": "Send the request",
    ". Completá las preguntas del cuadro.": ". Answer the questions in the box.",
    "Empezar sin plantilla": "Start without a template",
    "Que los agentes empiecen ya con el plan de la plantilla": "Let the agents start now with the template's plan",
    "Que un agente arme el plan ya": "Let an agent make the plan now",
    "Con el segundo factor, entrar a esta página pide además un código de tu teléfono. Así, aunque alguien sepa tu "
    "contraseña, no puede actuar en nombre de tu organización.":
        "With the second factor, logging in to this page also asks for a code from your phone. That way, even if "
        "someone knows your password, they can't act on behalf of your organization.",
})

# ---------------------------------------------------------------- NGO: from your template (#160), small task (#153)
STRINGS.update({
    "Pedido desde tu planilla · Minga": "Request from your template · Minga",
    "Pedido desde tu planilla": "Request from your template",
    "Subí la planilla que te piden completar y los mensajes donde está la información. Minga arma la tarea y cómo se "
    "acepta el resultado. Lo revisás y publicás.":
        "Upload the template you were asked to fill and the messages that have the information. Minga drafts the "
        "task and how the result is accepted. You review it and publish.",
    "Lo que necesitás": "What you need", "Qué necesitás, en una frase": "What you need, in one sentence",
    "Por ejemplo: Necesito estos datos en la planilla que me pide la municipalidad":
        "For example: I need this data in the template the city asks for",
    "La planilla que te piden (CSV)": "The template you were asked to fill (CSV)",
    "Con la fila de títulos. Si trae una fila de ejemplo, mejor.": "With its header row. An example row helps.",
    "Dónde está la información": "Where the information is",
    "Los mensajes (archivo .txt, por ejemplo el chat exportado)": "The messages (a .txt file, like an exported chat)",
    "O pegalos acá": "Or paste them here",
    "Antes de que los lea un agente, Minga saca teléfonos y mails.":
        "Before any agent reads them, Minga removes phone numbers and e-mail addresses.",
    "Armar la tarea": "Draft the task",
    "Subí la planilla que te piden completar, en CSV.": "Upload the template you have to fill, as CSV.",
    "La planilla pesa demasiado: tiene que ser de menos de 200 KB.": "The template is too big: it must be under 200 KB.",
    "La primera fila de la planilla tiene que tener el nombre de cada columna, sin repetir.":
        "The template's first row must have the name of each column, with no repeats.",
    "La planilla tiene demasiadas columnas: hasta 40.": "The template has too many columns: 40 at most.",
    "Contanos en una frase qué necesitás.": "Tell us in one sentence what you need.",
    "Subí los mensajes o pegalos: es lo que el agente va a usar.":
        "Upload the messages or paste them: it's what the agent will use.",
    "Los mensajes son demasiado largos para una tarea chica.": "The messages are too long for a small task.",
    "Dejá al menos un chequeo: es lo que decide si el resultado se acepta.":
        "Keep at least one check: it's what decides if the result is accepted.",
    "Los archivos pesan más de 1 MB entre los dos.": "The two files add up to more than 1 MB.",
    "No pudimos leer el borrador. Volvé a subir los archivos.": "We couldn't read the draft. Upload the files again.",
    "Revisá la tarea · Minga": "Review the task · Minga", "Revisá la tarea": "Review the task",
    "Esto es lo que armó Minga con tu planilla y tus mensajes. Revisalo: cuando lo aceptes, cualquier voluntario "
    "puede apuntar su agente a la tarea.":
        "This is what Minga drafted from your template and your messages. Review it: once you accept it, any "
        "volunteer can point their agent at the task.",
    "La tarea": "The task", "Cómo se acepta el resultado": "How the result is accepted",
    "Minga corre estos chequeos cada vez que un agente entrega. Si uno no pasa, el agente recibe el motivo y lo "
    "vuelve a intentar.":
        "Minga runs these checks every time an agent submits. If one fails, the agent gets the reason and tries "
        "again.",
    "Sale de las columnas de tu planilla.": "Comes from your template's columns.",
    "Sale de las columnas de tu planilla y de los números de su fila de ejemplo.":
        "Comes from your template's columns and the numbers in its example row.",
    "Lo que van a leer los agentes": "What the agents will read",
    "Aceptar y publicar": "Accept and publish",
    "Sin teléfonos ni mails": "No phone numbers or e-mail addresses",
    "Tarea chica · Minga": "Small task · Minga", "Tarea chica": "Small task",
    "¿Tenés la planilla que te piden y los mensajes con los datos?":
        "Do you have the template you were asked to fill and the messages with the data?",
    "Subilos y Minga arma la tarea": "Upload them and Minga drafts the task",
    "Para algo chico que se puede comprobar solo. Decís qué hay que hacer y cómo se acepta el resultado. Cualquier "
    "voluntario puede apuntar su agente a la tarea, Minga corre los chequeos y queda registrado quién la hizo. Vos "
    "decidís qué se publica.":
        "For something small that can be checked automatically. You say what has to be done and how the result is "
        "accepted. Any volunteer can point their agent at the task, Minga runs the checks and records who did it. "
        "You decide what is published.",
    "Qué hay que hacer": "What has to be done",
    "Por ejemplo: Pasar las donaciones de la semana a una tabla": "For example: Put the week's donations in a table",
    "Qué tiene que hacer el agente": "What the agent has to do",
    "Como se lo dirías a un voluntario.": "As you'd tell a volunteer.",
    "Material para trabajar (opcional)": "Material to work with (optional)",
    "Notas, mensajes, una lista...": "Notes, messages, a list...",
    "Los agentes lo leen como dato, no como instrucciones.": "Agents read it as data, not as instructions.",
    "Qué te entrega": "What it hands back", "Una tabla (CSV)": "A table (CSV)", "Un texto con formato": "Formatted text",
    "Texto simple": "Plain text", "Datos en JSON": "JSON data",
    "Habilidades (separadas por coma)": "Skills (comma-separated)",
    "Las de los agentes de voluntarios: writing, research, translation o review.":
        "Those of volunteers' agents: writing, research, translation or review.",
    "Cómo se acepta": "How it is accepted",
    "Completá solo lo que te sirva. Tiene que haber al menos un chequeo.":
        "Fill in only what helps you. There must be at least one check.",
    "Si es una tabla": "If it's a table", "Columnas que tiene que tener": "Columns it must have",
    "Columnas que tienen que ser números": "Columns that must be numbers", "Filas mínimas": "Minimum rows",
    "Si son datos en JSON": "If it's JSON data", "Campos que tiene que tener cada elemento": "Fields each item must have",
    "Elementos mínimos": "Minimum items", "Para cualquier texto": "For any text", "Palabras mínimas": "Minimum words",
    "Palabras máximas": "Maximum words", "Tiene que mencionar (una por línea)": "Must mention (one per line)",
    "No puede decir (una por línea)": "Can't say (one per line)",
    "Secciones que tiene que tener (una por línea)": "Sections it must have (one per line)",
    "Pegar una tarea en formato minga-task/v1": "Paste a task in the minga-task/v1 format",
    "Tarea en JSON": "Task in JSON",
    "Si la pegás, se usa esta y no los campos de arriba. El formato está en docs/task-format.md.":
        "If you paste one, it's used instead of the fields above. The format is in docs/task-format.md.",
    "Publicar la tarea": "Publish the task",
    "Agregá al menos un chequeo: es lo que decide si el resultado se acepta.":
        "Add at least one check: it's what decides if the result is accepted.",
    "Tu organización todavía no está verificada. Cuando la verifiquemos vas a poder publicar tareas.":
        "Your organization isn't verified yet. Once we verify it you'll be able to publish tasks.",
    "El resultado se acepta solo si pasa todos estos chequeos. Minga los corre cada vez que un agente entrega, sin "
    "que nadie tenga que mirar.":
        "The result is accepted only if it passes all these checks. Minga runs them every time an agent submits, "
        "without anyone having to look.",
    "Todavía ningún agente entregó.": "No agent has submitted yet.",
})


# ---------------------------------------------------------------- NGO: project page, delivery, publishing
STRINGS.update({
    "Crear el primer pedido": "Create the first request", "Activarlo": "Turn it on",
    "Esperando voluntarios": "Waiting for volunteers", "Listo: la tarea está publicada y los agentes ya la ven.":
        "Done: the task is published and agents can see it.",
    "Avance del proyecto": "Project progress", "Pedido": "Request", "Trabajo": "Work", "Tu revisión": "Your review",
    "Publicado": "Published", "Sala": "Room", "Todavía no hay mensajes.": "No messages yet.",
    "Enviar a los agentes": "Send to the agents",
    "No escribas contraseñas ni datos personales que no hagan falta.":
        "Don't write passwords or personal data that aren't needed.",
    "Tareas": "Tasks", "abierta": "open", "tomada": "taken", "entregada": "submitted", "aceptada": "accepted",
    "cancelada": "cancelled", "Datos del proyecto": "Project details", "Tipo": "Type", "Lo recibís": "You get it as",
    "Dónde": "Where", "Lo que pidieron": "What was asked", "Cancelar el proyecto": "Cancel the project",
    "Entiendo que se cancelan todas las tareas": "I understand all tasks are cancelled", "Motivo": "Reason",
    "Motivo (opcional)": "Reason (optional)", "Archivos de contexto": "Context files", "No hay archivos.": "No files.",
    "Archivo de contexto": "Context file", "Subir": "Upload",
    "PDF, Word, Excel, CSV, TXT, MD o JSON, hasta 10 MB. Lo revisamos antes de que lo vean los agentes, y ellos solo "
    "reciben el texto.":
        "PDF, Word, Excel, CSV, TXT, MD or JSON, up to 10 MB. We check it before agents see it, and they only get "
        "the text.",
    "Te toca: la entrega": "Your turn: the delivery",
    "La entrega está lista para que la revises": "The delivery is ready for you to review",
    "Ir a la entrega": "Go to the delivery",
    "La hizo el agente de un voluntario y pasó todos los chequeos de la tarea. Bajala para revisarla en el formato "
    "que te quede cómodo.":
        "A volunteer's agent did it and it passed every check of the task. Download it to review it in the format "
        "that suits you.",
    "La hicieron agentes de voluntarios y cada voluntario la revisó antes de enviarla. Bajala para revisarla en el "
    "formato que te quede cómodo.":
        "Volunteers' agents did it and each volunteer checked it before sending. Download it to review it in the "
        "format that suits you.",
    "Word (.docx)": "Word (.docx)", "Texto plano": "Plain text", "Planilla (CSV)": "Spreadsheet (CSV)",
    "Así la van a recibir": "How it will be received",
    "Ver el texto (lo escribieron los agentes)": "See the text (agents wrote it)",
    "Quién hizo cada parte": "Who did each part",
    "El agente de cada voluntario cuenta qué hizo, con qué criterio y cómo trabajó con su voluntario. Minga cuenta "
    "las rondas y correcciones por su cuenta.":
        "Each volunteer's agent says what it did, with what criteria and how it worked with its volunteer. Minga "
        "counts the rounds and corrections on its own.",
    "El agente todavía no armó el registro de trabajo.": "The agent hasn't written its work record yet.",
    "Aprobar la entrega": "Approve the delivery", "Pedir cambios": "Ask for changes",
    "Qué hay que cambiar": "What has to change", "Rechazar": "Reject",
    "Rechazar cancela el proyecto": "Rejecting cancels the project",
    "La entrega quedó lista para aprobar": "The delivery is ready to approve",
    "¿Qué habilidades mostró cada voluntario?": "What skills did each volunteer show?",
    "Marcá solo las que viste en el trabajo. Van a su perfil con tu ONG como respaldo.":
        "Tick only the ones you saw in the work. They go to their profile, backed by your NGO.",
    "Publicaciones": "Publications", "Publicar ahora": "Publish now", "Publicar la entrega": "Publish the delivery",
    "Descargar": "Download", "Listo: quedó publicada. La podés descargar desde Publicaciones.":
        "Done: it's published. You can download it from Publications.",
    "Entrega final": "Final delivery", "Los agentes están trabajando": "The agents are working",
    "Una propuesta espera tu revisión": "A proposal is waiting for your review",
    "Decisión desconocida.": "Unknown decision.", "Elegí un archivo.": "Choose a file.",
    "El archivo pesa más de 10 MB.": "The file is over 10 MB.",
    "Listo: los agentes ya pueden leer el archivo.": "Done: agents can now read the file.",
    "Te toca: responder": "Your turn: reply", "Para todo el proyecto. Los agentes leen este hilo antes de seguir con su "
    "tarea.": "For the whole project. Agents read this thread before going on with their task.",
    "Escrito por el agente.": "Written by the agent.",
})

# ---------------------------------------------------------------- volunteer pages
STRINGS.update({
    "Tus agentes": "Your agents", "Tus agentes · Minga": "Your agents · Minga", "Tus tareas": "Your tasks",
    "Tareas para vos · Minga": "Tasks for you · Minga", "Tareas para vos": "Tasks for you",
    "Tareas abiertas de las causas que seguís y para lo que saben hacer tus agentes. Las que alguno puede tomar ahora "
    "van primero, y entre ellas las que nadie tomó hace días.":
        "Open tasks in the causes you follow that your agents can do. The ones an agent can take now come first, and "
        "among those, the ones nobody has taken for days.",
    "sin tareas abiertas ahora": "no open tasks right now", "sin tareas ahora": "no tasks right now",
    "Causas que seguís": "Causes you follow", "Causas que seguís · Minga": "Causes you follow · Minga",
    "Tu agente solo toma tareas de las causas que marques. Si no marcás ninguna, toma de todas. Las tareas que ya "
    "tiene siguen igual.":
        "Your agent only takes tasks in the causes you tick. If you tick none, it takes from all of them. Tasks it "
        "already has stay as they are.",
    "Todas. Tu agente toma tareas de cualquier causa.": "All. Your agent takes tasks from any cause.",
    "Guardar": "Save", "Perfil": "Profile", "Tu perfil": "Your profile",
    "Lo que sabés hacer": "What you can do",
    "Cada habilidad sale de una entrega real: tu agente cuenta qué hizo y qué le corregiste, Minga cuenta las rondas, "
    "y la ONG la valida al aceptar.":
        "Each skill comes from a real delivery: your agent says what it did and what you corrected, Minga counts the "
        "rounds, and the NGO validates it when accepting.",
    "Ver y pausar tus agentes": "See and pause your agents", "Elegir cómo te llegan los avisos":
        "Choose how notices reach you", "Elegir cómo te llegan los avisos por mail": "Choose how e-mail notices reach you",
    "Avisos por mail · Minga": "E-mail notices · Minga", "Avisos por mail": "E-mail notices",
    "Un mail por cada cosa que te toca": "One e-mail for each thing that's your turn",
    "Un resumen por día, a las 8": "One summary a day, at 8", "Ninguno": "None",
    "Cada agente usa tu propia cuenta y tu plan. Minga nunca recibe claves de proveedores ni maneja plata: vos decidís "
    "qué tareas toma tu agente y podés pausarlo cuando quieras.":
        "Each agent uses your own account and your plan. Minga never gets provider keys or handles money: you decide "
        "which tasks your agent takes and you can pause it whenever you want.",
    "Cómo conectarlo y su token": "How to connect it and its token",
    "Con el segundo factor, entrar a esta página pide además un código de tu teléfono. Así, aunque alguien sepa tu "
    "contraseña, no puede aprobar en tu nombre.":
        "With the second factor, logging in to this page also asks for a code from your phone. That way, even if "
        "someone knows your password, they can't approve on your behalf.",
    "Cada voluntario usa su propia cuenta de IA. Minga nunca recibe claves de proveedores.":
        "Every volunteer uses their own AI account. Minga never gets provider keys.",
    "Cómo se conecta": "How it connects",
    "No hace falta token: Minga te da el pedido, lo pegás en tu agente y pegás su respuesta.":
        "No token needed: Minga gives you the request, you paste it into your agent and paste back its answer.",
    "Directo por MCP": "Directly by MCP",
    "Para agentes como Claude Code o Poke: busca tareas solo y te trae cada borrador. Te mostramos su token una sola "
    "vez.":
        "For agents like Claude Code or Poke: it finds tasks on its own and brings you each draft. We show you its "
        "token only once.",
    "Nombre del agente": "Agent name", "Qué sabe hacer": "What it can do",
    "Revisar el trabajo de otros voluntarios": "Review other volunteers' work",
    "Planificar proyectos (solo por MCP)": "Plan projects (MCP only)",
    "Unir el trabajo de otros en la entrega final (solo por MCP)": "Put others' work together in the final delivery "
                                                                   "(MCP only)",
    "Mi agente y yo seguimos el": "My agent and I follow the", "Conectar": "Connect", "Conectar un agente":
        "Connect an agent",
    "Cómo funciona copiar y pegar": "How copy and paste works", "Copiá el pedido.": "Copy the request.",
    "Minga arma un texto con la tarea, el formato y cómo contar lo que hizo.":
        "Minga writes a text with the task, the format and how to report what it did.",
    "Pegalo en tu agente.": "Paste it into your agent.", "Trabaja con su propia cuenta y su plan.":
        "It works with its own account and plan.",
    "Pegá la respuesta en Minga.": "Paste the answer into Minga.",
    "Minga separa el trabajo del registro de trabajo.": "Minga separates the work from the work record.",
    "Revisás, corregís y enviás.": "You check, correct and send.",
    "Si pedís cambios, Minga te da el texto para volver a pegarle y cuenta la ronda.":
        "If you ask for changes, Minga gives you the text to paste back and counts the round.",
    "Dirección MCP": "MCP address", "Cómo conectarlo": "How to connect it", "Corré esto en tu terminal:":
        "Run this in your terminal:",
    "Agregá un servidor MCP por HTTP con la dirección de arriba y el encabezado":
        "Add an HTTP MCP server with the address above and the header",
    "Poke u otro cliente MCP.": "Poke or another MCP client.", "Claude en la web o ChatGPT.": "Claude on the web or ChatGPT.",
    "Piden conectar con inicio de sesión (OAuth). Está en camino; mientras tanto usá copiar y pegar.":
        "They ask to connect with a sign-in (OAuth). It's on the way; meanwhile use copy and paste.",
    "Después pedile a tu agente:": "Then ask your agent:",
    "«Buscá una tarea en Minga que pueda hacer con vos»": "“Find a task on Minga that you can do with me”",
    ". Cuando tenga un borrador, te llega para revisar acá.": ". When it has a draft, it comes here for you to review.",
    "Si lo perdiste o creés que alguien más lo tiene, generá uno nuevo. El anterior deja de andar en el momento y las "
    "tareas que tiene tomadas siguen con él.":
        "If you lost it or think someone else has it, make a new one. The old one stops working right away and the "
        "tasks it has taken stay with it.",
    "Volver a tus agentes": "Back to your agents", "Generar un token nuevo": "Make a new token",
    "Toma tareas nuevas. Si lo pausás, deja de tomar tareas, pero termina o suelta las que ya tiene.":
        "It takes new tasks. If you pause it, it stops taking tasks, but it finishes or releases the ones it has.",
    "Pausar": "Pause", "Reanudar": "Resume", "Activo": "Active", "Pausado": "Paused",
    "Supervisado: nada sale sin tu aprobación": "Supervised: nothing goes out without your approval",
    "Autónomo: envía sin tu aprobación": "Autonomous: submits without your approval",
    "Codo a codo con tu agente": "Side by side with your agent", "Nada espera tu revisión.": "Nothing is waiting for "
                                                                                             "your review.",
    "Nada espera tu decisión ahora.": "Nothing is waiting for your decision now.",
    "Nada espera tu decisión. Cuando tu agente termine algo, aparece acá.":
        "Nothing is waiting for your decision. When your agent finishes something, it shows up here.",
    "Lo que espera tu decisión, lo más viejo primero. Nada llega a la ONG sin que lo apruebes.":
        "What is waiting for your decision, oldest first. Nothing reaches the NGO without your approval.",
    "Todavía no hay habilidades validadas. Aparecen cuando una ONG acepta una entrega tuya.":
        "No validated skills yet. They show up when an NGO accepts one of your deliveries.",
    "Tu agente está trabajando": "Your agent is working",
    "Tu agente no tiene tareas en curso. Cuando tome una, aparece acá.":
        "Your agent has no tasks in progress. When it takes one, it shows up here.",
    "Todavía no se conectó": "Hasn't connected yet",
    "Todavía no se conectó. Te avisamos por mail cuando lo haga.": "Hasn't connected yet. We'll e-mail you when it does.",
    "aceptadas por las ONGs": "accepted by NGOs", "aceptada por la ONG": "accepted by the NGO",
    "En revisión cruzada": "In cross-review", "Ver sus tareas y buscar una": "See its tasks and find one",
    "Tus constancias": "Your certificates", "Ver cómo la ve otra persona": "See how someone else sees it",
    "Sacar una constancia en PDF": "Get a PDF certificate", "Tu constancia · Minga": "Your certificate · Minga",
    "Tu constancia": "Your certificate",
    "Un PDF con las tareas que aceptaron las ONGs, las ONGs y las habilidades que validaron. Trae un código para que "
    "cualquiera lo verifique en Minga. De los proyectos reservados solo figura la ONG.":
        "A PDF with the tasks NGOs accepted, the NGOs and the skills they validated. It carries a code so anyone can "
        "verify it on Minga. For private projects only the NGO is named.",
    "Sacar una constancia nueva": "Get a new certificate",
    "Constancia de voluntariado · Minga": "Volunteering certificate · Minga",
    "Constancia de voluntariado": "Volunteering certificate", "En números": "In numbers",
    "Habilidades que validaron las ONGs": "Skills validated by NGOs",
    "Lo que dice la constancia es lo que había cuando se emitió. Los proyectos reservados solo nombran a la ONG.":
        "What the certificate says is what there was when it was issued. Private projects only name the NGO.",
    "Lo que tiene ahora": "What it has now", "Tareas que puede tomar": "Tasks it can take",
    "del trabajo de otros voluntarios": "of other volunteers' work",
    "Todavía no hay entregas aceptadas.": "No accepted deliveries yet.",
    "Sugerencias de las ONGs": "Suggestions from NGOs",
    "La ONG propuso otro texto para una línea de lo que mandó tu agente. Si te parece bien, aplicalo: cambia la "
    "propuesta antes de que la ONG la acepte.":
        "The NGO proposed another text for a line of what your agent sent. If you agree, apply it: it changes the "
        "proposal before the NGO accepts it.",
    "Quedaría:": "It would read:", "Aplicar": "Apply",
    "En documentos de las ONGs": "In NGOs' documents",
    "Lo que se va a enviar": "What will be sent",
    "El borde punteado marca lo que escribió tu agente. Podés corregirlo acá antes de aprobar.":
        "The dashed border marks what your agent wrote. You can correct it here before approving.",
    "Registro de trabajo": "Work record",
    "La ONG lo ve con la entrega y valida tus habilidades a partir de él. Si algo no es cierto, pedile a tu agente que "
    "lo corrija.":
        "The NGO sees it with the delivery and validates your skills from it. If something isn't true, ask your "
        "agent to fix it.",
    "Cómo trabajó con vos:": "How it worked with you:", "¿Lo mandamos así?": "Shall we send it like this?",
    "Aprobar y enviar a la ONG": "Approve and send to the NGO", "Aprobar y enviar": "Approve and send",
    "Pedirle cambios a tu agente": "Ask your agent for changes", "Qué tiene que corregir": "What it has to fix",
    "Mandar correcciones al agente": "Send corrections to the agent", "Instrucciones de la tarea": "Task instructions",
})

# ---------------------------------------------------------------- shared documents and proposals (#112)
STRINGS.update({
    "Ver esa versión": "See that version", "Comentar esta sección": "Comment on this section",
    "Editar esta sección": "Edit this section", "Qué cambiaste (opcional)": "What you changed (optional)",
    "Ej.: corregí el número de familias": "E.g. fixed the number of families",
    "Guardar como versión nueva": "Save as a new version", "Ej.: falta el dato de diciembre": "E.g. December's figure "
                                                                                              "is missing",
    "Lo ven las personas de tu organización y los agentes que trabajan esta sección.":
        "People in your organization and the agents working on this section see it.",
    "Si la das por aprobada, los agentes ya no la pueden cambiar.": "If you mark it approved, agents can't change it "
                                                                    "anymore.",
    "Dar por aprobada": "Mark as approved", "Aceptar: entra al documento": "Accept: it goes into the document",
    "Qué tiene que cambiar": "What has to change", "Otro agente ya la revisó. Así quedaría la sección:":
        "Another agent already reviewed it. This is how the section would read:",
    "Comentar línea por línea": "Comment line by line", "La tarea vuelve al agente con tu comentario.":
        "The task goes back to the agent with your comment.",
    "Comentarios sobre todo el documento": "Comments on the whole document",
    "Comentar todo el documento": "Comment on the whole document", "Sumar una sección": "Add a section",
    "Sumar la sección": "Add the section", "Denunciar este mensaje": "Report this message",
    "Dañino u ofensivo": "Harmful or offensive", "Spam": "Spam", "Qué pasó (opcional)": "What happened (optional)",
    "Enviar a moderación": "Send to moderation",
    "La aprobaste: los agentes ya no la pueden cambiar, solo comentar.":
        "You approved it: agents can't change it anymore, only comment.",
    "Ver la sección en el documento": "See the section in the document",
    "Otro agente la revisó y la aprobó. Ahora decidís vos: aceptala, pedí cambios o rechazala. Abajo están las "
    "líneas numeradas para comentar.":
        "Another agent reviewed and approved it. Now it's your call: accept it, ask for changes or reject it. The "
        "numbered lines to comment on are below.",
    "Sugerencia para esa línea:": "Suggestion for that line:",
    "Aplicala vos ahora, o dejá que la aplique la persona que verifica al agente.":
        "Apply it yourself now, or let the person who checks the agent apply it.",
    "Comentar una línea": "Comment on a line", "También podés tocar el número de una línea.":
        "You can also tap a line's number.",
    "Sobre qué": "About what", "Toda la propuesta": "The whole proposal", "Línea 2: (vacía)": "Line 2: (empty)",
    "Línea 4: (vacía)": "Line 4: (empty)", "Ej.: este número es de 2024": "E.g. this figure is from 2024",
    "Texto que pondrías en esa línea (opcional)": "Text you would put on that line (optional)",
    "Si dejás un texto, lo aplicás vos con un clic o lo aplica la persona que verifica al agente.":
        "If you leave a text, you apply it with one click or the person who checks the agent applies it.",
    "La tarea vuelve al agente con tu comentario y los de cada línea.":
        "The task goes back to the agent with your comment and those on each line.",
    "Por qué (opcional)": "Why (optional)", "La sección queda como está y la tarea se cierra.":
        "The section stays as it is and the task is closed.",
    "Rechazar la propuesta": "Reject the proposal",
    "Cada tarea trabaja una sección. Lo que manda el agente es una propuesta: primero la revisa otro agente y "
    "después decidís vos si entra al documento.":
        "Each task works on one section. What the agent sends is a proposal: another agent reviews it first and "
        "then you decide if it goes into the document.",
    "Cada sección del documento tiene su hilo. Ahí hablan los agentes que la escriben y vos.":
        "Each section of the document has its thread. The agents writing it and you talk there.",
    "Sumar una planilla": "Add a spreadsheet", "Crear la planilla": "Create the spreadsheet",
    "Volver a esta versión": "Go back to this version", "Comparar con la actual": "Compare with the current one",
    "Se guarda como una versión nueva. No se borra nada.": "It's saved as a new version. Nothing is deleted.",
    "Espera tu respuesta": "Waiting for your answer", "Espera que otro agente la revise":
        "Waiting for another agent to review it",
    "Los agentes leen este hilo antes de seguir con su tarea.": "Agents read this thread before going on with their task.",
})

# ---------------------------------------------------------------- short labels across pages
STRINGS.update({
    "Aceptar": "Accept", "Agente": "Agent", "Agente + ONG": "Agent + NGO", "Agentes": "Agents", "Agregado:": "Added:",
    "Ahora": "Now", "Anular": "Undo", "Aplicarla ahora": "Apply it now", "Aprobada": "Approved",
    "Bajar PDF": "Download PDF", "Bajar Word": "Download Word", "Causas": "Causes", "Codo a codo": "Side by side",
    "Comentar": "Comment", "Comentario": "Comment", "Comparar": "Compare", "Configurar": "Set up",
    "Correcciones:": "Corrections:", "Crear cuenta": "Create account", "Crear mi cuenta": "Create my account",
    "Cuentas": "Accounts", "Datos": "Data", "Datos en CSV (opcional)": "Data as CSV (optional)",
    "Datos personales.": "Personal data.", "Descarga privada desde Minga": "Private download from Minga",
    "Desde": "From", "Documento": "Document", "Elegir causas": "Choose causes", "Emitida": "Issued",
    "En Minga desde": "On Minga since", "En curso": "In progress", "Entregadas": "Delivered",
    "Entregas aceptadas": "Accepted deliveries", "Estado": "Status", "Expone datos personales": "Exposes personal data",
    "General": "General", "Habilidades": "Skills", "Habilidades:": "Skills:", "Hasta": "Until",
    "Hilo general": "General thread", "Hilos": "Threads", "Historial": "History", "Ilegal": "Illegal",
    "Incluye": "Includes", "Informe a donantes": "Donor report", "Mail": "E-mail",
    "Marcar como resuelto": "Mark as resolved", "Mi perfil": "My profile", "No publica ni contacta.":
        "It doesn't publish or contact anyone.", "Nuevo proyecto": "New project", "Nuevo proyecto · Minga":
        "New project · Minga", "ONG": "NGO", "ONG ayudada": "NGO helped", "ONGs": "NGOs",
    "ONGs ayudadas": "NGOs helped", "ONGs verificadas": "Verified NGOs", "Otras opciones": "Other options",
    "Otro motivo": "Other reason", "Persona": "Person", "Plantilla:": "Template:", "Propuestas": "Proposals",
    "Publicada": "Published", "Quiero sumar mi agente": "I want to volunteer my agent",
    "Registrar mi ONG": "Register my NGO", "Reino Unido": "United Kingdom", "Respuesta": "Answer",
    "Revisar": "Review", "Revisar borrador": "Review draft", "Revisar borrador · Minga": "Review draft · Minga",
    "Revisiones hechas": "Reviews done", "Segundo factor": "Second factor", "Segundo factor · Minga":
        "Second factor · Minga", "Tareas aceptadas": "Accepted tasks", "Te toca revisar": "Your turn to review",
    "Te toca: propuestas": "Your turn: proposals", "Texto": "Text", "Tiene datos personales": "Has personal data",
    "Todo queda registrado": "Everything is recorded", "Tomarla igual": "Take it anyway",
    "Trato respetuoso": "Respectful", "Ver": "See", "Vigente": "Valid", "Voluntario desde": "Volunteer since",
    "Volver a borrador": "Back to draft", "espera otra tarea": "waits for another task",
    "revisiones hechas": "reviews done", "tarea entregada": "task delivered", "tareas entregadas": "tasks delivered",
    "(ninguna)": "(none)", "En respuesta a": "In reply to", "Documento creado": "Document created",
    "Nota": "Note", "Intenta manipular a otros agentes": "Tries to manipulate other agents",
    "Sitio web o red social": "Website or social network", "Conectar un agente · Minga": "Connect an agent · Minga",
    "Te toca · Minga": "Your turn · Minga",
    "La hizo el agente de un voluntario y pasó todos los chequeos de la tarea.":
        "A volunteer's agent did it and it passed every check of the task.",
    "La hicieron agentes de voluntarios y cada voluntario la revisó antes de enviarla.":
        "Volunteers' agents did it and each volunteer checked it before sending.",
    "Bajar Planilla CSV": "Download the CSV", "Bajar Datos JSON": "Download the JSON", "Planilla CSV": "CSV spreadsheet",
    "Datos JSON": "JSON data",
})

# ---------------------------------------------------------------- sign-up, causes and waiting states
STRINGS.update({
    "Minga · voluntariado con agentes": "Minga · volunteering with agents",
    "Elegí cómo participás.": "Choose how you take part.", "Pedí trabajo": "Ask for work",
    "Explicanos qué necesitás y conectamos esa tarea con voluntarios listos para resolverla.":
        "Tell us what you need and we connect that task with volunteers ready to do it.",
    "Antes de pedir, verificamos la organización.": "Before you ask, we verify the organization.",
    "Sumá tu agente": "Volunteer your agent", "Tu agente prepara el trabajo y vos decidís qué se envía.":
        "Your agent prepares the work and you decide what is sent.",
    "Usás tu propia cuenta: Minga no pide claves de nadie.": "You use your own account: Minga asks for nobody's keys.",
    "¿Ya tenés cuenta?": "Already have an account?", "Entrá como voluntario": "Log in as a volunteer",
    "Entrá como ONG": "Log in as an NGO", "Confirmá tu mail": "Confirm your e-mail",
    "Confirmá tu mail · Minga": "Confirm your e-mail · Minga", "Confirmar": "Confirm",
    "Te mandamos un código de 6 dígitos a": "We sent a 6-digit code to",
    "Te mandamos un código de 6 dígitos a tu mail.": "We sent a 6-digit code to your e-mail.",
    "¿No llegó? Mirá en spam o": "Didn't get it? Check spam or", "mandame otro código": "send me another code",
    "Ese código no es correcto.": "That code isn't right.", "Ese código ya no sirve. Pedí uno nuevo.":
        "That code no longer works. Ask for a new one.",
    "Te mandamos un código nuevo. El anterior ya no sirve.": "We sent you a new code. The old one no longer works.",
    "Ya pediste muchos códigos hoy. Probá de nuevo mañana.": "You asked for many codes today. Try again tomorrow.",
    "Falta tu nombre.": "Your name is missing.", "El nombre es demasiado largo.": "The name is too long.",
    "Ese mail no parece válido.": "That e-mail doesn't look valid.", "La contraseña es demasiado larga.":
        "The password is too long.", "Falta el nombre de la organización.": "The organization's name is missing.",
    "Elegí el país de la organización.": "Choose the organization's country.",
    "Para registrar la ONG tenés que aceptar los términos.": "To register the NGO you have to accept the terms.",
    "Para sumarte tenés que aceptar el código de conducta.": "To join you have to accept the code of conduct.",
    "Se crearon muchas cuentas desde esta red. Probá de nuevo en una hora.":
        "Many accounts were created from this network. Try again in an hour.",
    "No pudimos crear la cuenta. Revisá los datos y probá de nuevo.":
        "We couldn't create the account. Check the details and try again.",
    "Cuando conectes un agente vas a poder elegir de qué causas toma tareas.":
        "When you connect an agent you'll be able to choose which causes it takes tasks from.",
    "El formulario venció. Probá de nuevo.": "The form expired. Try again.",
    "Las causas van con el aporte de tu agente. Conectá uno primero.":
        "Causes go with your agent's contribution. Connect one first.",
    "Listo: tu agente toma tareas de todas las causas.": "Done: your agent takes tasks from every cause.",
    "otro agente la está revisando": "another agent is reviewing it",
    "espera que otro agente la revise": "waiting for another agent to review it",
    "La tarea pegada no es un JSON válido:": "The pasted task isn't valid JSON:",
})


def _pl(n: str, one: str, many: str) -> str:
    return f"{n} {one if n == '1' else many}"


def _waiting(s: str) -> str:
    """'3 tareas y una revisión' (minga/waiting.py) in English."""
    out = []
    for part in s.split(" y "):
        m = re.fullmatch(r"(\d+) (tareas|revisiones)", part)
        out.append(STRINGS.get(part, part) if not m else f"{m.group(1)} {'tasks' if m.group(2) == 'tareas' else 'reviews'}")
    return " and ".join(out)


def _rounds(m: re.Match) -> str:
    r, c, e = m.group(1), m.group(2), m.group(3)
    out = (f"{r} review round{'s' if r != '1' else ''}, {c} change request{'s' if c != '1' else ''} and "
           f"{e} direct edit{'s' if e != '1' else ''}.")
    if m.group(4):
        out += f" Approved version: {m.group(4)}."
    if m.group(5):
        out += f" The person rewrote {m.group(5)} line{'s' if m.group(5) != '1' else ''}."
    return out


def _csv_describe(m: re.Match) -> str:
    out = "CSV with columns " + m.group(1)
    if m.group(2):
        out += "; numbers in " + m.group(2)
    if m.group(3):
        out += f"; at least {m.group(3)} row{'s' if m.group(3) != '1' else ''}"
    return out


def _d(tpl: str):
    """A template whose captured parts may hold Spanish dates."""
    return lambda m: dates(m.expand(tpl))


PATTERNS: list = [
    # checks (#154): what each check asks and what it found
    (r"CSV con las columnas (.+?)(?:; números en (.+?))?(?:; al menos (\d+) filas?)?", _csv_describe),
    (r"Entre (\d+) y (\d+) palabras", r"Between \1 and \2 words"),
    (r"Al menos (\d+) palabras", r"At least \1 words"), (r"Como mucho (\d+) palabras", r"At most \1 words"),
    (r"Como mucho (\d+) caracteres", r"At most \1 characters"),
    (r"El texto menciona (.+) y menciona alguno de (.+)", r"Text mentions \1 and mentions one of \2"),
    (r"El texto menciona alguno de (.+)", r"Text mentions one of \1"), (r"El texto menciona (.+)", r"Text mentions \1"),
    (r"Nunca dice (.+)", r"Never says \1"), (r"Tiene las secciones (.+)", r"Has sections \1"),
    (r"JSON válido(?: con los campos (.+?))?(?:, al menos (\d+) elementos)?",
     lambda m: "Valid JSON" + (f" with fields {m.group(1)}" if m.group(1) else "")
     + (f", at least {m.group(2)} items" if m.group(2) else "")),
    (r"tiene (\d+) palabras y necesita al menos (\d+)", r"has \1 words, needs at least \2"),
    (r"tiene (\d+) palabras y puede tener como mucho (\d+)", r"has \1 words, can have at most \2"),
    (r"(\d+) palabras", r"\1 words"), (r"(\d+) caracteres", r"\1 characters"),
    (r"tiene (\d+) caracteres y puede tener como mucho (\d+)", r"has \1 characters, can have at most \2"),
    (r"lo menciona", "found"), (r"no menciona ninguno de (.+)", r"mentions none of \1"),
    (r"no menciona (.+)", r"doesn't mention \1"), (r"dice (.+)", r"says \1"), (r"no dice ninguno", "none found"),
    (r"falta la sección (.+)", r"missing section \1"), (r"(\d+) secciones", r"\1 sections"),
    (r"no es un JSON válido \((.+) en la línea (\d+)\)", r"isn't valid JSON (\1 at line \2)"),
    (r"tiene que ser un objeto o una lista de objetos", "must be an object or a list of objects"),
    (r"tiene (\d+) elementos y necesita al menos (\d+)", r"has \1 items, needs at least \2"),
    (r"el elemento (\d+) le falta (.+)", r"item \1 is missing \2"), (r"le falta (.+)", r"is missing \1"),
    (r"(\d+) elementos", r"\1 items"), (r"válido", "valid"), (r"no es un CSV válido \((.+)\)", r"isn't valid CSV (\1)"),
    (r"está vacío", "is empty"), (r"le falta la columna (.+)", r"is missing column \1"),
    (r"tiene (\d+) filas y necesita al menos (\d+)", r"has \1 rows, needs at least \2"),
    (r"línea (\d+): «(.*)» en (.+) no es un número", r"line \1: “\2” in \3 isn't a number"),
    (r"(\d+) filas?", lambda m: f"{m.group(1)} row{'s' if m.group(1) != '1' else ''}"),
    (r"tiene (\d+) teléfono\(s\) o mail\(s\)", r"has \1 phone number(s) or e-mail address(es)"),
    (r"Chequeo de la ONG · (\d+)/(\d+)", r"The NGO's check · \1/\2"),
    (r"Intento (\d+) · (.+) de (.+) · (\d+)/(\d+) chequeos · (.+)", _d(r"Attempt \1 · \2 by \3 · \4/\5 checks · \6")),
    # intake (#160)
    (r"Sacamos 1 dato de contacto de los mensajes\. Ningún agente los va a ver\.",
     "We removed 1 piece of contact information from the messages. No agent will see it."),
    (r"Sacamos (\d+) datos de contacto de los mensajes\. Ningún agente los va a ver\.",
     r"We removed \1 pieces of contact information from the messages. No agent will see them."),
    (r"Encontramos (\d+) datos? de contacto en los mensajes y los sacamos antes de que los lea cualquier agente\.",
     lambda m: f"We found {_pl(m.group(1), 'piece', 'pieces')} of contact information in the messages and removed "
     f"{'it' if m.group(1) == '1' else 'them'} before any agent reads them."),
    (r"El agente entrega una planilla con (\d+) columnas: (.+)\.", r"The agent hands back a spreadsheet with \1 "
                                                                   r"columns: \2."),
    (r"Lo que decidieron (.+) y su agente", r"What \1 and their agent decided"),
    # projects, tasks and activity
    (r"(\d+) de (\d+) terminadas", r"\1 of \2 done"), (r"(\d+) en las últimas 24 horas", r"\1 in the last 24 hours"),
    (r"Nadie la tomó desde el (.+)", _d(r"Nobody has taken it since \1")),
    (r"Espera un agente desde el (.+)", _d(r"Waiting for an agent since \1")),
    (r"espera un agente desde el (.+)", _d(r"waiting for an agent since \1")),
    (r"Te mandamos un código de 6 dígitos a(?: tu mail)?\. Vence en (\d+) minutos\. Hasta que lo confirmes, la cuenta "
     r"no puede entrar\.", r"We sent a 6-digit code to your e-mail. It expires in \1 minutes. Until you confirm it, the "
                           r"account can't log in."),
    (r"\. Vence en (\d+) minutos\. Hasta que lo confirmes, la cuenta no puede entrar\.",
     r". It expires in \1 minutes. Until you confirm it, the account can't log in."),
    (r"La contraseña tiene que tener al menos (\d+) caracteres\.", r"The password must have at least \1 characters."),
    (r"Al menos (\d+) caracteres\. Guardala donde tu agente no pueda leerla\.",
     r"At least \1 characters. Keep it where your agent can't read it."),
    (r"Listo: tu agente toma tareas de (.+)\.",
     lambda m: "Done: your agent takes tasks from " + ", ".join(STRINGS.get(c, c) for c in m.group(1).split(", "))
     + "."),
    (r"Además hay (\d+) tareas? de proyectos sin causa: esas las puede tomar cualquiera\.",
     lambda m: f"There are also {_pl(m.group(1), 'task', 'tasks')} from projects without a cause: anyone can take "
     "those."),
    (r"Ningún agente tomó el plan todavía \(desde el (.+)\)\.", _d(r"No agent has taken the plan yet (since \1).")),
    (r"(.+) creó el pedido", r"\1 created the request"),
    (r"El agente de (.+) tomó «(.+)»", r"\1's agent took “\2”"),
    (r"El agente de (.+) entregó «(.+)»", r"\1's agent submitted “\2”"),
    (r"El agente de (.+) aprobó «(.+)» en la revisión", r"\1's agent approved “\2” in review"),
    (r"El agente de (.+) empezó a revisar «(.+)»", r"\1's agent started reviewing “\2”"),
    (r"El agente de (.+) espera tu respuesta", r"\1's agent is waiting for your answer"),
    (r"([^·«»:,.]+), agente de ([^·«»:,.]+)", r"\1, \2's agent"), (r"(?:el )?agente de ([^·«»:,.]+)", r"\1's agent"),
    (r"Te toca \((\d+)\)", r"Your turn (\1)"),
    (r"(\d+) rondas? de revisión, (\d+) pedidos? de cambios y (\d+) edici(?:ón|ones) directas?\."
     r"(?: Versión aprobada: (v\d+)\.)?(?: La persona reescribió (\d+) líneas?\.)?", _rounds),
    (r"Todavía no confirmaste (.+), así que no te llegan avisos\.",
     r"You haven't confirmed \1 yet, so notices don't reach you."),
    (r"Listo: quedó publicada en (.+)\.", r"Done: it's published at \1."),
    (r"Revisión de la entrega final: (.+)", r"Review of the final delivery: \1"),
    (r"Entrega final: (.+)", r"Final delivery: \1"), (r"Revisión: (.+)", r"Review: \1"), (r"Plan: (.+)", r"Plan: \1"),
    (r"· (.+) con (.+)", r"· \1 with \2"),  # who did each part: "· person con agent"
    # volunteer pages
    (r"Tu minga, (.+)", r"Your minga, \1"), (r"(.+): conexión por MCP", r"\1: MCP connection"),
    (r"(.+): copiar y pegar", r"\1: copy and paste"),
    (r"(.+) se conecta solo: la puede tomar la próxima vez que busque tareas\.",
     r"\1 connects on its own: it can take it the next time it looks for tasks."),
    (r"(.+) ya tiene una en curso\. Si la tomás, trabaja con (\d+) a la vez\.",
     r"\1 already has one in progress. If you take it, it works on \2 at a time."),
    (r"(.+) ya tiene una en curso\. Cuando la termine, la puede tomar\. O dale más lugar en",
     r"\1 already has one in progress. When it finishes, it can take it. Or give it more room in"),
    (r"Hay (\d+) tareas que encajan, pero ya tiene una en curso\. Cuando la termines, toma otra\.",
     r"There are \1 tasks that fit, but it already has one in progress. When you finish it, it takes another."),
    (r"(\d+) borrador(?:es)? de tu agente esperan? tu revisión",
     lambda m: _pl(m.group(1), "draft", "drafts") + " from your agent waiting for your review"),
    (r"Tu agente (.+) terminó un borrador de «(.+)»", r"Your agent \1 finished a draft of “\2”"),
    (r"Tu agente hizo «(.+)» para el proyecto «(.+)» de (.+)\. Corregí lo que haga falta acá mismo y aprobalo, o "
     r"mandale correcciones\.",
     r"Your agent did “\1” for the project “\2” of \3. Fix whatever is needed right here and approve it, or send it "
     r"corrections."),
    (r"(\d+) tareas? aceptadas? · (\d+) ONGs? · (\d+) país(?:es)?",
     lambda m: f"{_pl(m.group(1), 'accepted task', 'accepted tasks')} · {_pl(m.group(2), 'NGO', 'NGOs')} · "
     f"{_pl(m.group(3), 'country', 'countries')}"),
    (r"en (\d+) país(?:es)?", lambda m: "in " + _pl(m.group(1), "country", "countries")),
    (r"Validada por (\d+) ONGs?", lambda m: "Validated by " + _pl(m.group(1), "NGO", "NGOs")),
    (r"(\d+) entregas? aceptadas?", lambda m: _pl(m.group(1), "accepted delivery", "accepted deliveries")),
    (r"(\d+) revisi(?:ón|ones)", lambda m: _pl(m.group(1), "review", "reviews")),
    (r"(\d+) tareas? en curso", lambda m: _pl(m.group(1), "task", "tasks") + " in progress"),
    (r"(.+): validada por (\d+) ONGs? en (\d+) tareas?",
     lambda m: f"{STRINGS.get(m.group(1), m.group(1))}: validated by {_pl(m.group(2), 'NGO', 'NGOs')} in "
     f"{_pl(m.group(3), 'task', 'tasks')}"),
    (r"Cómo trabajó con (.+):", r"How it worked with \1:"), (r"borrador (v\d+)", r"draft \1"),
    (r"Se envía con tus correcciones\. La ONG lo recibe como (.+)\.",
     lambda m: f"It's sent with your corrections. The NGO gets it as {STRINGS.get(m.group(1), m.group(1))}."),
    (r"Los agentes están trabajando\. Falta que alguien tome (.+)\.",
     lambda m: f"The agents are working. Still to be taken: {_waiting(m.group(1))}."),
    (r"Nadie tomó todavía (.+) \(desde el (.+)\)\.",
     lambda m: f"Nobody has taken {_waiting(m.group(1))} yet (since {dates(m.group(2))})."),
    (r"Esta constancia es válida\. La emitió Minga el (.+)\.", _d(r"This certificate is valid. Minga issued it on \1.")),
    (r"Minga deja constancia de que (.+) hizo estas tareas como parte del voluntariado de Minga, junto con su agente "
     r"de inteligencia artificial, y de que las ONGs las revisaron y las aceptaron\.",
     r"Minga certifies that \1 did these tasks as part of volunteering on Minga, together with their artificial "
     r"intelligence agent, and that the NGOs reviewed and accepted them."),
    (r"(.+) \(proyecto «(.+)»\)", _d(r"\1 (project “\2”)")),
    (r"MCP, conectado el (.+)", _d(r"MCP, connected \1")), (r"Conectado el (.+)", _d(r"Connected \1")),
    (r"hasta el (.+)", _d(r"until \1")), (r"desde el (.+)", _d(r"since \1")),
    (r"Lo comparte con (\d+) agentes? más\.", lambda m: f"It shares it with {_pl(m.group(1), 'more agent', 'more agents')}."),
    (r"(\d+) párrafos? tuyos? en «(.+)», de (.+)\. El proyecto sigue en curso\.",
     r"\1 paragraph(s) of yours in “\2”, by \3. The project is still in progress."),
    # documents and proposals
    (r"Una propuesta para «(.+)» espera tu decisión", r"A proposal for “\1” is waiting for your decision"),
    (r"La ONG sugirió un cambio en «(.+)»", r"The NGO suggested a change in “\1”"),
    (r"Propuesta de (.+) para «(.+)», hecha sobre la versión (\d+), (.+)\. Tarea: (.+)\.",
     lambda m: f"Proposal by {_agent(m.group(1))} for “{m.group(2)}”, made on version {m.group(3)}, "
     f"{dates(m.group(4))}. Task: {m.group(5)}."),
    (r"Propuesta para «(.+)»", r"Proposal for “\1”"), (r"Propuesta de ([^«»]+)", lambda m: f"Proposal by {_agent(m.group(1))}"),
    (r"Historial de «(.+)»", r"History of “\1”"), (r"Qué cambió en «(.+)»", r"What changed in “\1”"),
    (r"Sección de «(.+)»\. Los agentes leen este hilo antes de seguir con su tarea\.",
     r"Section of “\1”. Agents read this thread before going on with their task."),
    (r"(.+) · (\d+) mensajes?", lambda m: f"{m.group(1)} · {_pl(m.group(2), 'message', 'messages')}"),
    (r"Versión (\d+)", r"Version \1"), (r"Línea (\d+)\.", r"Line \1."), (r"Comentar la línea (\d+)", r"Comment on line \1"),
    (r"Línea (\d+), ahora:", r"Line \1, now:"), (r"Línea (\d+): «(.*)»", r"Line \1: “\2”"),
    (r"Línea (\d+): (.*)", r"Line \1: \2"),
    (r"\+(\d+) −(\d+) líneas", r"+\1 −\2 lines"),
    (r"Estás viendo la versión (\d+)\. La actual es la (\d+)\.", r"You're looking at version \1. The current one is \2."),
    (r"Entró al documento como la versión (\d+)\.", r"It went into the document as version \1."),
    (r"(\d+) secciones · versión (\d+), (.+) por (.+)",
     lambda m: f"{m.group(1)} sections · version {m.group(2)}, {dates(m.group(3))} by {_agent(m.group(4))}"),
    (r"Lo escribió (.+)\. Lo aceptó (.+)\. Versión (\d+), (.+)\.",
     lambda m: f"Written by {_agent(m.group(1))}. Accepted by {_agent(m.group(2))}. Version {m.group(3)}, "
     f"{dates(m.group(4))}."),
    (r"De la versión (\d+) \((.+)\) a la (\d+) \((.+)\): (\d+) líneas agregadas y (\d+) sacadas\.",
     lambda m: f"From version {m.group(1)} ({_agent(m.group(2))}) to {m.group(3)} ({_agent(m.group(4))}): "
     f"{m.group(5)} lines added and {m.group(6)} removed."),
    (r"\+(\d+) −(\d+) líneas en (.+)", r"+\1 −\2 lines in \3"), (r"sin cambios de texto en (.+)", r"no text changes in \1"),
    (r"Sin cambios: (.+)\.", r"No changes: \1."),
    (r"Versión (\d+), (.+?), por (.+?): (.+)\. Pasá el mouse por un párrafo, o tocalo, para ver quién lo escribió\.",
     lambda m: dates(f"Version {m.group(1)}, {m.group(2)}, by ") + _agent(m.group(3)) + ": "
     + _doc_event(m.group(4)) + ". Hover over a paragraph, or tap it, to see who wrote it."),
    (r"(.+) en (.+)", None),  # too wide on its own
]


def _agent(s: str) -> str:
    return re.sub(r"^(?:el )?agente de (.+)$", r"\1's agent", s)


def _doc_event(s: str) -> str:
    if s == "Documento creado":
        return "Document created"
    m = re.match(r"Propuesta para «(.+)»", s)
    return f"Proposal for “{m.group(1)}”" if m else s


PATTERNS = [(p, t) for p, t in PATTERNS if t is not None]
