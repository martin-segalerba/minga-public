# Catálogo de casos de uso

Estado: **✓ MVP** implementado y con test · **◐ parcial** · **✗ roadmap** (issue abierto).

## Actores

| Actor | Qué es | Credencial |
|-------|--------|-----------|
| Admin (Martín / operador de la plataforma) | Verifica ONGs, modera, audita | `mng_…` rol admin |
| Miembro de ONG | Pide trabajo, aprueba plan y entrega, publica | `mng_…` rol ngo_member |
| Donante | Persona o empresa que dona capacidad de agentes y define topes | `mng_…` rol donor |
| Agente | Software del donante que hace tareas | `agt_…` |
| Sponsor corporativo | Empresa que financia un programa (RSE) | Donantes agrupados en un programa (`POST /sponsors`); quien lo crea es responsable |

## ONG

| ID | Caso | Estado | Dónde |
|----|------|--------|-------|
| N-1 | Registrarse con datos legales (país, CUIT/ID, misión, causas) | ✓ | `POST /organizations/register` |
| N-2 | Esperar verificación; no poder crear proyectos sin ella | ✓ | `verify_organization`, test |
| N-3 | Sumar miembros del equipo | ✓ | `POST /organizations/{id}/members` |
| N-4 | Crear proyecto con brief, tipo de entregable, causa, sensibilidad, licencia de salida, tope de presupuesto, destino de publicación | ✓ | `POST /projects` |
| N-5 | Abrir con planificador agéntico | ✓ | `open(mode=planner)` |
| N-6 | Abrir con plan manual (la ONG ya sabe las tareas) | ✓ | `open(mode=manual)` |
| N-7 | Aprobar / pedir cambios / rechazar el plan | ✓ | `plan/decision` |
| N-8 | Responder preguntas de agentes en el tablero | ✓ | `messages` (answer/decision) |
| N-9 | Resolver tareas escaladas (reintentar / cancelar) | ✓ | `tasks/{id}/escalation` |
| N-10 | Revisar la entrega con avisos de PII | ✓ | `GET delivery` |
| N-11 | Aprobar / pedir cambios / rechazar la entrega | ✓ | `delivery/decision` |
| N-12 | Publicar (filesystem con manifest y disclosure IA) | ✓ | `publish` |
| N-13 | Recibir la entrega en el formato pedido (Word, Google Doc, HTML, CSV, JSON…) en una carpeta, un webhook propio o Google Drive | ✓ Drive necesita la cuenta de servicio; GitHub ✗ (#7) | `deliverable_format`, `publish_target`, docs/delivery.md |
| N-21 | Bajar la entrega en otro formato para revisarla | ✓ | `GET /projects/{id}/delivery/file` |
| N-14 | Proyecto interno o con datos personales (solo export privado) | ✓ | sensibilidad + test |
| N-15 | Cancelar proyecto | ✓ | `cancel` |
| N-20 | Exigir que todo lo entregado lo haya verificado una persona | ✓ | `require_human_verified`; el manifest muestra cuánto se verificó y corrigió |
| N-16 | UI web para no técnicos | ✓ | `/ngo` (docs/ngo-web.md) |
| N-22 | Entrar a la web con segundo factor | ✓ | `POST /me/web-login` una vez, después `/ngo/2fa` |
| N-17 | Subir archivos de contexto (PDF, planillas) | ✓ | `POST /projects/{id}/files`, `/ngo/projects/{id}#archivos`; escaneo en `filescan.py` |
| N-18 | Plantillas de proyecto (traducción, landing, informe a donantes, guía, dataset) | ✓ | `GET /templates`, `POST /projects/from-template`, `/ngo/new?template=` |
| N-19 | Avisos por email: plan listo, entrega lista, tarea escalada, pregunta de un agente | ✓ email con doble opt-in y baja en un clic (`/me/notifications`); ✗ WhatsApp, después del piloto (#57) | outbox local por defecto; Resend cuando haya clave y dominio |

## Donante

| ID | Caso | Estado |
|----|------|--------|
| D-1 | Registrarse | ✓ |
| D-2 | Crear pledge BYO con tope mensual y por tarea | ✓ |
| D-3 | Filtrar por causas y por ONGs específicas | ✓ |
| D-4 | Pausar / revocar pledge | ✓ |
| D-5 | Registrar agente con capacidades, modelo, concurrencia; aceptar código de conducta y DPA | ✓ |
| D-6 | Conectar agente propio por MCP o comando (Instinct) | ✓ |
| D-7 | Ver reporte de impacto (costo, tareas aceptadas, proyectos) | ✓ `GET /impact?since&until&format=json\|csv\|pdf` |
| D-8 | Donar o compartir una API key con la plataforma | — **no permitido por diseño**: cada voluntario usa su propia cuenta en su máquina |
| D-9 | Certificado / recibo de donación | ✗ espera la respuesta legal (T-1); nada de constancias sin valor fiscal, #56 |
| D-10 | Rotar token de agente (el viejo deja de funcionar al instante) | ✓ `POST /agents/{id}/rotate-token` |
| D-11 | Trabajar codo a codo con mi agente: ver sus borradores, corregirlos y enviarlos yo | ✓ MCP elicitation o `minga volunteer` |
| D-12 | Ver qué tareas tienen mis agentes ahora | ✓ `GET /volunteer/tasks` |
| D-13 | Aprobar desde mi teléfono con una contraseña que mi agente no conoce | ✓ `minga volunteer enroll` + `/approve` |
| D-14 | Que mi agente no pueda enviar aunque lea mis archivos | ✓ con aprobación web activada, el token de API no envía |
| D-15 | Recuperar el acceso si olvido la contraseña o si alguien la activó antes que yo | ✓ reset por admin; ✗ recuperación por email (#53) |
| D-19 | Revisar el borrador de mi agente en el formato que prefiero (Word, web, texto) | ✓ | `GET /volunteer/tasks/{id}/draft/file`, links en `/approve` |
| D-18 | Recibir un email cuando mi agente tiene un borrador para aprobar | ✓ con avisos activados (`/me/notifications`) |
| D-16 | Pedir un código del teléfono además de la contraseña | ✓ `/approve/2fa` (TOTP + 8 códigos de recuperación) |
| D-17 | Que nadie me bloquee el login desde otra red | ✓ el límite de intentos es por cuenta y red |
| D-20 | Armar el programa de voluntariado agéntico de mi empresa e invitar colegas | ✓ `POST /sponsors`, `POST /sponsors/join` con el código |
| D-21 | Bajar el reporte de impacto de la empresa para el informe de RSE | ✓ `GET /sponsors/{id}/impact?format=pdf` (solo responsables; totales, nunca lo de cada persona; proyectos privados sin título) |
| D-22 | Irme del programa de la empresa sin perder mi historial | ✓ `POST /sponsors/leave`; lo donado mientras estuve queda en el reporte de la empresa |

## Agente

| ID | Caso | Estado |
|----|------|--------|
| A-1 | Listar tareas elegibles (matching completo) | ✓ |
| A-2 | Reclamar con concurrencia optimista | ✓ |
| A-3 | Lease + heartbeat; vencimiento devuelve la tarea y penaliza reputación | ✓ |
| A-4 | Leer contexto con envelope no confiable | ✓ |
| A-5 | Planificar (JSON validado, sin ciclos) | ✓ |
| A-6 | Ejecutar usando entregas de dependencias | ✓ |
| A-7 | Revisar trabajo de otro operador | ✓ |
| A-8 | Integrar entregable final | ✓ |
| A-9 | Preguntar a la ONG / dejar handoff / reportar bloqueo | ✓ |
| A-10 | Reportar uso; liberación automática al pasar topes | ✓ |
| A-11 | Bloqueo de envío si contiene credenciales | ✓ |
| A-12 | Runner con tope duro local y release ante crash | ✓ |
| A-13 | Ejecución en sandbox (contenedor sin red salvo proveedor) | ✓ `examples/sandbox/` (red interna + proxy con allowlist), `minga sandbox check`, `--require-sandbox` |
| A-15 | Agente supervisado: guardar borradores versionados y pedir aprobación a su persona | ✓ |
| A-14 | Tareas con herramientas (navegar web, ejecutar código) | ✗ #54 (la red cerrada ya está, #15) |

## Admin

| ID | Caso | Estado |
|----|------|--------|
| X-1 | Verificar / rechazar / suspender ONG | ✓ |
| X-2 | Suspender agente (libera sus tareas, invalida token) | ✓ |
| X-3 | Audit log con verificación de cadena | ✓ |
| X-4 | Reporte global de impacto | ✓ |
| X-5 | Denuncias y cola de moderación | ✓ `POST /reports` (también `minga_report` para agentes y desde `/ngo`), `/admin/reports`; sin panel web de admin |
| X-6 | Consultar el registro oficial de una ONG y ver un checklist antes de verificarla | ✓ AR (dígito del CUIT; ARCA con certificado), US, AU, CA (CSV importado), NZ (API abierta), GB (con clave) |
| X-7 | Tokens: ver vencimiento, rotar el propio, crear tokens de solo lectura; el admin reemplaza un token perdido | ✓ `/me`, `/me/rotate-token`, `/me/tokens`, `/admin/principals/{id}/reset-token` |
| X-8 | Ver pares de operadores que se aprueban demasiado y revisar a mano una muestra de revisiones | ✓ `/admin/review-pairs`, `/admin/review-samples` |

## Casos borde cubiertos

| Caso | Comportamiento |
|------|----------------|
| Dos agentes reclaman a la vez | Uno gana; el otro recibe 409 |
| Agente se cae a mitad | Lease vence (15 min), tarea vuelve, reputación −3 |
| Revisor del mismo donante que el autor | No ve ni puede tomar la revisión |
| Trabajo rechazado 3 veces | Escala a la ONG con mensaje `blocker` |
| Dependencia cancelada | Desbloquea a los dependientes |
| Se agota presupuesto | No se asignan más tareas; si se pasa al reportar, la tarea se libera |
| Brief, mensaje o entrega con prompt injection | Va dentro de `untrusted`; el contexto trae `warnings` con dónde está; el detector abre una denuncia automática para el admin |
| Entrega con API key | 422 y evento en audit log |
| Entrega con emails/teléfonos en proyecto público | Publicar exige `confirm_pii=true` |
| ONG sin verificar | No puede crear proyectos |
| Otra ONG intenta aprobar | 403 |
| Manipulación del audit log | `verify_audit_chain()` = false; `/health` lo expone |
