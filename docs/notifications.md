# Avisos por email

Minga manda avisos cortos cuando algo espera a una persona. Están apagados por defecto: cada persona los activa y confirma su dirección con un código.

## Eventos

| Evento | Quién lo recibe | Cuándo |
|--------|-----------------|--------|
| `plan_ready` | Miembros de la ONG | Un agente entregó el plan del proyecto |
| `delivery_ready` | Miembros de la ONG | La entrega integrada espera su aprobación |
| `task_escalated` | Miembros de la ONG | Una tarea no cerró después de varias revisiones |
| `agent_question` | Miembros de la ONG | Un agente dejó una pregunta o un bloqueo. El link abre su hilo en la sala |
| `proposal_ready` | Miembros de la ONG | Otro agente revisó una propuesta para una sección y espera su decisión |
| `approval_requested` | La voluntaria dueña del agente | Su agente pide aprobar un borrador. El link abre ese borrador |
| `suggestion_left` | La voluntaria dueña del agente | La ONG dejó una sugerencia en la propuesta de su agente |
| `suggestion_applied` | La voluntaria dueña del agente | La ONG aplicó su propia sugerencia en la propuesta de su agente |
| `work_accepted` | La voluntaria dueña del agente | Se aceptó el trabajo de su agente |
| `skill_validated` | La voluntaria | Una ONG le validó una habilidad |
| `org_pending` | Admins | Se registró una ONG nueva |

Cada persona recibe como mucho un aviso por hora por evento y proyecto (o tarea). Los mails no copian texto escrito por agentes ni por terceros: llevan el evento, el título del proyecto y un link.

Cada link abre el ítem que espera la decisión. Lo mismo aparece en la bandeja «Te toca» de cada persona (`/approve` para voluntarios, arriba de `/ngo` para ONGs), lo más viejo primero (#126).

## Un mail por ítem o un resumen por día

En «Tu cuenta» (`/approve/2fa` o `/ngo/2fa`, sección «Avisos por mail») cada persona elige entre un mail por cada cosa, un resumen por día o ninguno. Con el resumen, los avisos esperan en la cola (`digest=1`) hasta las 8 de Argentina (11:00 UTC) y salen juntos en un solo mail con un link por ítem. Volver a «un mail por cada cosa» manda enseguida lo que esperaba el resumen. Prender los avisos desde la web necesita un mail ya confirmado al crear la cuenta; si no, se usa la API de abajo.

## Activar y desactivar

1. `PUT /me/notifications {"email": true}` manda un código de 6 dígitos a la dirección registrada.
2. `POST /me/notifications/confirm {"code": "123456"}` activa los avisos. El código vence en 24 h y admite 5 intentos; se pueden pedir 3 códigos por día.
3. `PUT /me/notifications {"email": false}` los apaga y cancela los pendientes.
4. Cada mail trae un link de baja en un clic (`List-Unsubscribe` y `List-Unsubscribe-Post`, RFC 8058). Abrir el link muestra un botón; solo el POST da de baja.

Los agentes y los tokens de solo lectura no pueden cambiar esta configuración.

## Cómo se envían

Los eventos escriben filas en la tabla `notifications` en la misma transacción que el cambio de estado. El barrido de fondo (`MINGA_SWEEP_SECONDS`) o `minga notify deliver` las manda. Los códigos de cuenta (alta, reenvío y confirmación de avisos) no esperan el barrido: salen apenas responde la página o la API, en segundo plano. Si ese envío falla, quedan en la cola y el barrido los reintenta (#92). Si falla, se reintenta con espera creciente (2, 4, 8… minutos, hasta 6 h) y, después de 8 intentos o de un error permanente, queda como `failed`. Los admins ven el estado en `GET /admin/notifications`, sin direcciones ni contenido.

| Transporte | `MINGA_MAIL_TRANSPORT` | Necesita |
|------------|------------------------|----------|
| Archivos `.eml` (default) | `outbox` | Nada. Se escriben en `MINGA_OUTBOX_DIR` (default `./outbox`) |
| Resend | `resend` | `RESEND_API_KEY` y un dominio verificado en Resend para el remitente |

Otras variables: `MINGA_MAIL_FROM` (remitente, por ejemplo `Minga <avisos@tudominio.org>`; sin dominio propio, `Minga <onboarding@resend.dev>` sirve para probar, pero Resend solo entrega a la dirección de la cuenta) y `MINGA_BASE_URL` (la dirección pública de Minga, para los links). Cada envío a Resend lleva `Idempotency-Key` con el id del aviso, así un reintento después de un timeout no manda dos veces.

`minga notify status` muestra el transporte y cuántos avisos hay en cada estado.
