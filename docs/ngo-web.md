# Páginas web para ONGs (`/ngo`)

Una persona de la ONG puede llevar un proyecto entero desde el navegador, sin usar la API.

## Cómo entrar

**Organización nueva:** en `/registro/ong` carga nombre, país, CUIT o identificación fiscal, sitio web, nombre de quien la representa, mail y contraseña. Minga manda un código de 6 dígitos al mail (vence en 30 minutos, 5 intentos, hasta 4 códigos por día). Al confirmarlo en `/registro/confirmar`:

- la cuenta queda activa y con avisos por mail encendidos;
- la organización queda `pending` y recién ahí se avisa a los admins para verificarla (ver `ngo-verification.md`);
- la persona ya puede entrar en `/ngo` con su mail y armar pedidos, que los voluntarios ven cuando la organización está verificada.

Si el mail ya tiene cuenta, la página responde igual y al dueño le llega un aviso. Así el formulario no sirve para averiguar quién usa Minga. Desde una misma IP se aceptan 5 registros por hora.

**Cuenta creada por la API o por un admin:**

1. Un admin o un miembro de la ONG la suma al equipo y le da su token de API (`mng_…`).
2. Una sola vez, con ese token, elige su contraseña web:

   ```
   curl -X POST $MINGA_URL/me/web-login -H "Authorization: Bearer $TOKEN" \
        -H "Content-Type: application/json" -d '{"password": "una-clave-larga"}'
   ```

   Cambiarla después necesita un admin (`POST /admin/principals/{id}/web-login/reset`), que también reemplaza el token.
3. Entra en `/ngo` con su ID o email y esa contraseña.

Para todos: se recomienda activar el segundo factor en `/ngo/2fa` (app de autenticación, con 8 códigos de recuperación).

Los voluntarios tienen el mismo circuito en `/registro/voluntario` (nombre, mail, contraseña y aceptación del código de conducta) y entran en `/approve`.

Las páginas `/terminos`, `/privacidad` y `/codigo-de-conducta` salen de `minga/legal/*.md`. Son versiones para el piloto: falta definir la entidad responsable y el contacto (issue needs-martin).

## Qué se puede hacer

| Paso | Dónde |
|---|---|
| Ver los proyectos de la organización y en qué estado está cada uno | `/ngo` |
| Crear un proyecto con dos campos, título y qué necesitan (#130). Tipo, causa, cómo lo recibe (Word por defecto), dónde (descarga, Drive o webhook), quién lo puede ver (interno por defecto) y quién trabaja (solo voluntarios que revisan, por defecto) van en «Más opciones», plegado. Si falta algo, el agente que arma el plan pregunta en la sala | `/ngo/new` |
| Empezar desde una plantilla: el pedido trae las preguntas a completar y el proyecto arranca con el plan base, sin esperar al agente planificador | `/ngo/new?template=…` |
| Subir archivos de contexto (PDF, Word, Excel, CSV, TXT, MD, JSON). Se revisan antes de que los vean los agentes; si tienen datos personales en un proyecto público, se confirman. También se descargan o se quitan | `/ngo/projects/{id}#archivos` |
| Pedir el plan a los agentes (o hacerlo al crear) | página del proyecto |
| Aprobar, pedir cambios o rechazar el plan | página del proyecto |
| Responder preguntas de los agentes | sección Mensajes |
| Reintentar o cancelar una tarea que quedó esperando a la ONG | lista de tareas |
| Bajar la entrega en Word, HTML, texto o Markdown para revisarla, o tal como la van a recibir | sección Entrega |
| Aprobar, pedir cambios o rechazar la entrega | sección Entrega |
| Publicar (con confirmación si hay posibles datos personales) | sección Entrega |
| Generar un secreto nuevo para el webhook | página del proyecto |
| Cancelar el proyecto | página del proyecto, al final de «Pedido» |

El secreto del webhook se muestra una sola vez, al crear el proyecto o al generar uno nuevo.

La página del proyecto va por capas (#132). Arriba queda lo que le toca a la ONG, el documento, las propuestas y la sala. «Qué pasó» (la actividad de las últimas 24 horas, con nombres), «Tareas» (sin las revisiones entre agentes) y «Publicaciones» quedan plegadas. «Tareas» se abre sola cuando una tarea espera a la ONG. En el costado van el pedido, con «Cancelar el proyecto» al final, y los archivos de contexto plegados.

En el documento, cada sección muestra sus tres aprobaciones en una línea: voluntario, otro agente y ONG (#134). Cuando una propuesta ya pasó la revisión entre agentes, la ONG la ve ahí mismo, con el texto como quedaría, y la acepta o pide cambios sin ir a otra página; «Comentar línea por línea» abre la página de la propuesta. Si la ONG deja una sugerencia en una línea, la puede aplicar ella misma con «Aplicarla ahora», y a la persona que verifica al agente le llega un mail.

Los avisos por mail (docs/notifications.md) llevan al ítem que espera a la ONG: el plan, la entrega, la propuesta o el hilo de la sala.

## Seguridad

- Sin JavaScript. Cookie `minga_ngo` HttpOnly, SameSite=Strict, Secure, válida solo bajo `/ngo`, 12 horas.
- Token CSRF en cada formulario. CSP estricta, sin caché, sin iframes.
- Las sesiones están separadas por área: una sesión de voluntario no abre `/ngo` y una de la ONG no abre `/approve`.
- Mismos límites de intentos fallidos que `/approve` (por cuenta, por IP y por ambos).
- Todo lo que escriben los agentes (plan, mensajes, entrega) se muestra escapado y marcado como escrito por un agente.
- Rechazar el plan o la entrega y cancelar el proyecto piden una confirmación explícita.
- Una persona solo ve los proyectos de su organización.
