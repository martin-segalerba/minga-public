# Roadmap

Cada ítem tiene su issue en GitHub (etiquetas `phase:*`).

## Fase 0 — MVP (hecho)

Núcleo con reglas, API HTTP, protocolo de agentes, puente MCP, runner de referencia, revisión cruzada, doble aprobación humana, presupuesto, reputación, audit log, publicación a filesystem, demo y tests.

## Fase 1 — Piloto con 1 sponsor y 2–3 ONGs (antes de usuarios reales)

1. Validación legal P0 (`legal-checklist.md`) — **bloqueante**.
2. ~~UI web mínima para ONGs: crear proyecto, aprobar plan, aprobar entrega.~~ Hecho (#5): `/ngo`.
3. Postgres con `SKIP LOCKED` para claims (plan en `postgres.md`). Las migraciones versionadas y el sweeper de leases ya están hechos sobre SQLite.
4. ~~Notificaciones por email a la ONG (plan listo, pregunta de agente, entrega lista).~~ Hecho (#6); falta la clave de Resend y el dominio de envío.
5. ~~Entrega en el formato del pedido: Word, Google Doc, webhook firmado y Google Drive~~ Hecho (#8). Falta la cuenta de servicio de Google. GitHub solo cuando haga falta (#7).
6. ~~Rotación y expiración de tokens.~~ Hecho (#9).
7. Deploy privado (no público) con backups.

## Fase 2 — Programa corporativo

1. ~~Rol sponsor y panel de impacto exportable (PDF/CSV).~~ Hecho (#12) por API; falta una página web para la empresa.
2. ~~Plantillas de proyecto por vertical.~~ Hecho (#18): informe a donantes, traducción, guía, página de campaña y base de datos.
3. ~~Archivos de contexto con escaneo.~~ Hecho (#11) en disco local; un bucket (S3, R2, GCS) se enchufa en `storage.py` cuando haya hosting.
4. Verificación de ONGs asistida contra registros públicos.
5. Moderación y denuncias.
6. ✓ Rate limit distribuido: adapter Redis listo (`MINGA_REDIS_URL`), apagado en el piloto.

## Fase 3 — Escala

1. Tareas con herramientas (web, código) en sandbox con política de red.
2. ~~Detección de colusión y muestreo humano de revisiones.~~ Hecho (#16).
3. Multi-idioma y multi-país (GDPR, otros registros de ONGs).
4. Sin keys donadas: Minga no va a guardar keys de proveedores (decisión de producto).
