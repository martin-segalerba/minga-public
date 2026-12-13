# Plan para pasar a Postgres (issue #4)

Estado: las migraciones versionadas y el sweeper de leases ya existen sobre SQLite. Falta elegir dónde corre la base (Supabase, Neon, RDS u otro). Hasta tener esa decisión no se agrega el driver ni se cambia el motor.

## Qué ya está listo

| Pieza | Dónde | Cómo se traslada |
|---|---|---|
| Migraciones numeradas, una transacción por paso, tabla `schema_migrations` | `minga/db.py` (`MIGRATIONS`) | Misma tabla y mismo orden. En Postgres el paso 1 es el esquema traducido; los pasos siguientes se repiten con SQL de Postgres |
| Rechazo de una base migrada por una versión más nueva | `SchemaTooNew` | Igual |
| Sweeper de leases y sesiones web | `Platform.sweep()`; hilo en el server (`MINGA_SWEEP_SECONDS`) o `minga sweep` | Con varios procesos web, apagar el hilo (`MINGA_SWEEP_SECONDS=0`) y correr `minga sweep` como job único |
| Expiración segura frente a carreras | `expire_leases` reverifica `claimed_by` y vencimiento dentro de la transacción | Igual |

## Qué cambia en Postgres

1. **Claim sin bloqueos largos.** Hoy el claim usa concurrencia optimista (`version`). En Postgres el listado para un agente pasa a:

   ```sql
   SELECT id FROM tasks
   WHERE status = 'open' AND project_id = ANY($1)
   ORDER BY created_at
   FOR UPDATE SKIP LOCKED
   LIMIT 1;
   ```

   seguido del mismo `UPDATE … SET status='claimed'` en la misma transacción. La columna `version` se mantiene para el resto de las escrituras.
2. **Tipos.** Fechas a `timestamptz` (hoy son ISO 8601 en texto), JSON a `jsonb`, booleanos a `boolean`.
3. **Placeholders.** `?` pasa a `$1…$n`. La capa `Database` se vuelve una interfaz con dos implementaciones (`SqliteDatabase`, `PostgresDatabase`) para que los tests sigan corriendo en SQLite y una suite extra corra contra Postgres en CI.
4. **Auditoría encadenada.** El hash de cada fila depende de la anterior: la inserción toma `pg_advisory_xact_lock` para serializar solo esa tabla.

## Lo que hace falta de Martín

- Dónde corre la base y quién la paga.
- Una URL de conexión para un entorno de prueba (no de producción) para la suite de CI.
