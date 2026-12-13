# Entrega en el formato del pedido

La ONG recibe el trabajo en el formato que pidió al crear el proyecto. El agente del voluntario lo produce, el voluntario lo revisa en el formato que prefiera y la ONG lo aprueba antes de que se publique. Un repo de GitHub se usa solo cuando el entregable es código (#7).

## Formato (`deliverable_format`)

| Formato | La ONG recibe | El agente escribe |
|---------|---------------|-------------------|
| `markdown` (default) | `.md` | Markdown |
| `docx` | Word `.docx` | Markdown; Minga lo convierte |
| `google_doc` | Un Google Doc (sube un `.docx` que Drive convierte) | Markdown |
| `html` | Página `.html` | Markdown |
| `text` | `.txt` | Markdown |
| `csv` | `.csv` | CSV, o una tabla Markdown |
| `json` | `.json` | JSON |

El agente integrador recibe el formato en sus instrucciones y en `response_format`. Antes de aprobar, `GET /projects/{id}/delivery` muestra `format_error` si el contenido no se puede convertir (por ejemplo, prosa cuando se pidió CSV), para que la ONG pida cambios. En los CSV, las celdas que empiezan con `=`, `+`, `-` o `@` (salvo números) llevan un apóstrofo para que una planilla no las ejecute como fórmula.

## Revisar en otro formato

Bajar un archivo no cambia lo que recibe la ONG.

- **Voluntario por API o MCP:** `GET /volunteer/tasks/{id}/draft/file?format=docx` (también `html`, `text`, `markdown`; `version` opcional).
- **Voluntario en el teléfono:** la página `/approve/{id}` tiene links para bajar el borrador como Word, página web, texto o Markdown.
- **ONG:** `GET /projects/{id}/delivery/file?format=html` (por defecto, el formato del proyecto).

## Destino (`publish_target`)

| Destino | Cómo se configura | Notas |
|---------|-------------------|-------|
| `filesystem` | `{"kind": "filesystem"}` | Carpeta con `deliverable.<ext>`, `deliverable.md` y `manifest.json`. El único permitido para proyectos `internal` o `personal_data` |
| `webhook` | `{"kind": "webhook", "url": "https://…"}` | POST firmado, ver abajo |
| `google_drive` | `{"kind": "google_drive", "folder_id": "…"}` | La ONG comparte la carpeta (mejor si es una unidad compartida) con el email de la cuenta de servicio de Minga, como editor |
| `github` | — | Stub (#7) |

### Webhook

Al crear el proyecto, la respuesta trae `webhook_secret` una sola vez. `POST /projects/{id}/webhook-secret` lo reemplaza por uno nuevo.

Minga hace `POST` a la URL con este JSON: `event`, `project`, `format`, `file` (`name`, `mime`, `sha256`, `content_base64`), `disclosure` y `manifest`. Headers:

- `X-Minga-Timestamp`: segundos Unix.
- `X-Minga-Signature`: `sha256=` + HMAC-SHA256(secreto, timestamp + "." + cuerpo).

El receptor tiene que verificar la firma y rechazar timestamps de más de 5 minutos. Minga reintenta 3 veces ante errores de red, 429 o 5xx. No sigue redirecciones, rechaza direcciones privadas o reservadas y no manda más de 10 MB. Si falla, el proyecto queda aprobado y se puede publicar de nuevo.

### Google Drive

Minga usa una cuenta de servicio de Google con el permiso `drive.file`. La configuración es `MINGA_GOOGLE_SA_KEY=/ruta/a/la-clave.json`. Sin ella, publicar en Drive responde 501 con un mensaje claro. Firmar el token no necesita librerías de Python: usa `openssl`.

Esto no se probó todavía contra Google. El formato de las llamadas sigue la documentación pública, y los tests usan respuestas simuladas.

**Riesgo:** Google limita lo que una cuenta de servicio puede guardar en el "Mi unidad" de otra persona. Por eso conviene una unidad compartida. La alternativa es que cada ONG autorice con OAuth su propia cuenta, que es más trabajo pero no tiene ese límite. Ver el issue de configuración de Google.
