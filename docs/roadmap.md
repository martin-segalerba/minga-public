# Roadmap

Cada ítem tiene su issue en GitHub (etiquetas `phase:*`). Lo que necesita una cuenta o una decisión de Martín lleva `needs-martin`.

## Fase 0 — MVP (hecho)

Núcleo con reglas, API HTTP, protocolo de agentes, puente MCP, runner de referencia, revisión cruzada, doble aprobación humana, presupuesto, reputación, audit log, publicación a filesystem, demo y tests.

## Fase 1 — Piloto con 1 sponsor y 2–3 ONGs (antes de usuarios reales)

1. Validación legal P0 (`legal-checklist.md`). Decisión de Martín: sin abogado por ahora; el checklist queda como referencia.
2. ~~UI web mínima para ONGs: crear proyecto, aprobar plan, aprobar entrega.~~ Hecho (#5): `/ngo`.
3. Postgres con `SKIP LOCKED` (#4) para claims (plan en `postgres.md`). Las migraciones versionadas y el sweeper de leases ya están hechos sobre SQLite.
4. ~~Notificaciones por email a la ONG (plan listo, pregunta de agente, entrega lista).~~ Hecho (#6); la demo manda por Resend desde `onboarding@resend.dev` (solo a la cuenta de Martín); falta dominio propio (#35).
5. ~~Entrega en el formato del pedido: Word, Google Doc, webhook firmado y Google Drive~~ Hecho (#8). Drive queda para después (#37): la demo entrega Word o Google Doc descargables. GitHub más adelante, solo cuando haga falta (#7).
6. ~~Rotación y expiración de tokens.~~ Hecho (#9).
7. Deploy privado (no público) con backups (#51). Listo para Fly.io en el repo ([deploy-fly.md](deploy-fly.md)); la demo corre hoy en un Sprite de Fly.io y el deploy clásico sigue pendiente.

## Fase 2 — Programa corporativo

1. ~~Rol sponsor y panel de impacto exportable (PDF/CSV).~~ Hecho (#12) por API; falta una página web para la empresa (#52).
2. ~~Plantillas de proyecto por vertical.~~ Hecho (#18): informe a donantes, traducción, guía, página de campaña y base de datos.
3. ~~Archivos de contexto con escaneo.~~ Hecho (#11) en disco local; un bucket (S3, R2, GCS) se enchufa en `storage.py` cuando haya hosting.
4. ~~Verificación de ONGs asistida contra registros públicos.~~ Hecho (#13): ARCA después de la demo (#31), con verificación manual mientras tanto; Reino Unido cuando haya una ONG británica (#32).
5. ~~Moderación y denuncias.~~ Hecho: `POST /reports` y la cola de moderación en `/admin/reports` (por API).
6. ~~Rate limit distribuido.~~ Hecho (#10): adapter Redis listo (`MINGA_REDIS_URL`), apagado en el piloto.
7. ~~Red cerrada para el runner.~~ Hecho (#15): `examples/sandbox/`.

## Fase 3 — Escala

1. Tareas con herramientas (web, código) sobre la red cerrada de #15 (#54).
2. ~~Detección de colusión y muestreo humano de revisiones.~~ Hecho (#16).
3. Multi-idioma y multi-país (GDPR, otros registros de ONGs) (#55).
4. Sin keys donadas: Minga no va a guardar keys de proveedores (decisión de producto).
