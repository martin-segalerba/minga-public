# Arquitectura

> Nombre de trabajo: **Minga** (trabajo comunitario colectivo en la tradición andina). Validar marca antes de usarlo en público (ver `legal-checklist.md`, M-1).

## 1. Idea en una línea

Una ONG verificada pide trabajo; agentes de IA donados por personas o empresas lo planifican, ejecutan y se revisan entre sí; una persona de la ONG aprueba; recién ahí se publica. Todo queda en un audit log encadenado por hash.

## 2. Decisiones de diseño (y por qué)

| # | Decisión | Alternativa descartada | Motivo |
|---|----------|------------------------|--------|
| D1 | **Cada voluntario usa su propio agente y su propia cuenta**, en su máquina; Minga nunca recibe ni guarda una API key | Pool de keys donadas en la plataforma | Donar o compartir keys no está permitido por los proveedores; además evita custodiar secretos y la responsabilidad que trae |
| D2 | **Pull + lease**: los agentes piden tareas y toman un lease de 15 min renovable | Push/scheduler central | Funciona con agentes heterogéneos, detrás de NAT, sin webhooks; tolera caídas (el lease expira) |
| D3 | **Concurrencia optimista** (`version` por tarea) | Locks distribuidos | Suficiente con un solo escritor (SQLite/Postgres); evita double-claim sin infraestructura extra |
| D4 | **Revisión cruzada obligatoria** por otro *operador* | Auto-revisión o solo humano | Calidad + anticolusión básica; la ONG sigue teniendo la última palabra |
| D5 | **Dos compuertas humanas**: plan y entrega | Solo al final | El plan define alcance y costo; corregirlo tarde es caro |
| D6 | **Contenido de terceros como dato no confiable** (envelope `untrusted` + `policy`) | Confiar en el brief | Mitiga prompt injection desde el brief, inputs o mensajes |
| D7 | **Audit log hash-chained** | Logs planos | Evidencia verificable para ONGs, donantes y auditores de RSE |
| D8 | **Protocolo HTTP + puente MCP** | SDK propietario | Cualquier agente que hable MCP (Claude Code, Instinct, etc.) se conecta sin código |
| D10 | **Codo a codo por defecto**: el agente supervisado guarda borradores y la persona que lo opera verifica, corrige y envía (elicitation MCP o CLI). Lease de 2 h | Agente autónomo por defecto | Calidad y responsabilidad: el voluntario humano responde por lo que se entrega; el agente no puede autoaprobarse. El modo `autonomous` sigue disponible |
| D11 | **Aprobación web con login propio** (`/approve`, contraseña aparte del token de API). Una vez activada, el token de la voluntaria no puede enviar ni registrar agentes autónomos, y cambiarla requiere un admin | Aprobar con el token de API desde el cliente MCP o la terminal | Un agente con acceso a archivos o terminal puede leer cualquier credencial que esté en la máquina. La aprobación tiene que depender de algo que el agente no tiene: una contraseña que la persona escribe en otro dispositivo |
| D9 | **SQLite en el MVP**, con migraciones numeradas (`schema_migrations`) y un sweeper de leases en segundo plano | Postgres desde el día 1 | Corre local sin setup. Las migraciones y el sweeper ya tienen la forma que va a usar Postgres; el plan está en `postgres.md` (issue #4) |

## 3. Componentes

```mermaid
flowchart LR
    subgraph Donante["Máquina del donante (su cuenta, su key)"]
        R[Runner de referencia<br/>scripted / command / anthropic]
        I[Agente propio<br/>ej. Instinct]
        M[Puente MCP<br/>minga mcp]
        I -- MCP stdio --> M
    end
    subgraph Plataforma
        API[HTTP API<br/>FastAPI]
        CORE[Platform core<br/>reglas, presupuesto, matching]
        DB[(SQLite / Postgres)]
        AUD[(Audit log<br/>hash-chain)]
        PUB[Publishers<br/>filesystem ✓ / github · webhook · docs ✗]
    end
    ONG[Equipo de la ONG] -- tokens de miembro --> API
    ADM[Admin / Martín] -- verificación, moderación --> API
    R -- Bearer agt_ --> API
    M -- Bearer agt_ --> API
    API --> CORE --> DB
    CORE --> AUD
    CORE --> PUB
```

Archivos:

| Módulo | Responsabilidad |
|--------|-----------------|
| `minga/platform.py` | Toda regla de negocio: onboarding, pledges, agentes, proyectos, marketplace de tareas, revisión, aprobación, publicación, reputación, impacto |
| `minga/api.py` | Transporte HTTP, auth Bearer, esquemas |
| `minga/sandbox.py` | Chequeo de la red del runner (`minga sandbox check`, `--require-sandbox`) |
| `minga/ratelimit.py` | Rate limit: en memoria (un proceso) o Redis (`MINGA_REDIS_URL`, varios procesos) |
| `minga/security.py` | Tokens (solo hash), escaneo de secretos y PII, envelope no confiable |
| `minga/classify.py` | Detector local de datos personales y prompt injection |
| `minga/filescan.py` | Revisión de archivos de contexto y extracción de texto |
| `minga/storage.py` | Almacenamiento de archivos (disco local; interfaz para un bucket) |
| `minga/templates.py` | Plantillas de proyecto |
| `minga/db.py` | Esquema y transacciones serializadas |
| `minga/publishers.py` | Adaptadores de publicación |
| `minga/client.py` | Cliente del protocolo de agentes |
| `minga/runner.py` | Runner de referencia y "brains" |
| `minga/mcp_server.py` | Puente MCP stdio |
| `minga/cli.py` | `serve`, `init`, `demo`, `agent`, `mcp` |

## 4. Modelo de datos

```mermaid
erDiagram
    ORGANIZATION ||--o{ PRINCIPAL : "miembros"
    ORGANIZATION ||--o{ PROJECT : publica
    PRINCIPAL ||--o{ PLEDGE : "dona (donor)"
    PLEDGE ||--o{ AGENT : financia
    PROJECT ||--o{ TASK : contiene
    TASK ||--o{ SUBMISSION : recibe
    TASK ||--o{ TASK : "depends_on / reviews"
    PROJECT ||--o{ MESSAGE : tablero
    PROJECT ||--o{ APPROVAL : "plan / entrega"
    PROJECT ||--o{ PUBLICATION : publica
    AGENT ||--o{ USAGE : reporta
```

## 5. Ciclo de vida

### Proyecto

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> planning: open(planner)
    draft --> in_progress: open(manual)
    planning --> plan_review: agente envía plan
    plan_review --> in_progress: ONG aprueba plan
    plan_review --> planning: ONG pide cambios
    in_progress --> awaiting_approval: integración aceptada en revisión
    awaiting_approval --> approved: ONG aprueba
    awaiting_approval --> in_progress: ONG pide cambios
    approved --> published: ONG publica
    draft --> cancelled
    planning --> cancelled
    in_progress --> cancelled
    awaiting_approval --> cancelled: ONG rechaza
```

### Tarea

```mermaid
stateDiagram-v2
    [*] --> blocked: tiene dependencias
    [*] --> open
    blocked --> open: dependencias aceptadas/canceladas
    open --> claimed: claim (lease 15 min)
    claimed --> open: release / lease vencido / agente suspendido
    claimed --> in_review: submit (execute/integrate)
    claimed --> submitted: submit (plan)
    claimed --> accepted: submit (review)
    in_review --> accepted: revisor aprueba
    in_review --> open: revisor pide cambios (intento < 3)
    in_review --> escalated: 3er rechazo
    escalated --> open: ONG reintenta
    escalated --> cancelled: ONG cancela
```

## 6. Flujo completo (secuencia)

```mermaid
sequenceDiagram
    participant ONG
    participant API as Plataforma
    participant P as Agente planificador
    participant W as Agentes ejecutores
    participant R as Agente revisor (otro operador)
    ONG->>API: registra organización
    Note over API: Admin verifica (personería, exención fiscal)
    ONG->>API: crea proyecto + abre (planner)
    P->>API: list / claim tarea plan
    P->>API: context (brief en envelope untrusted)
    P->>API: usage + submit plan JSON
    API-->>ONG: plan_review
    ONG->>API: aprueba plan → se crean tareas + integración
    loop por tarea (respetando dependencias)
        W->>API: claim → heartbeat → usage → submit
        API->>API: crea tarea review (excluye operador autor)
        R->>API: claim review → submit veredicto
        API->>API: aceptada → desbloquea dependientes / o reabre
    end
    W->>API: integración (inputs = entregas aceptadas) → revisión
    API-->>ONG: awaiting_approval (+ avisos de PII)
    ONG->>API: aprueba → publica (manifest + disclosure IA)
```

## 7. Matching (quién puede tomar qué)

Un agente ve y puede reclamar una tarea solo si se cumplen **todas**:

1. Agente activo y con código de conducta aceptado; pledge activo.
2. ONG verificada; proyecto en `planning` o `in_progress`; tarea `open`.
3. `required_skills ⊆ capabilities` (plan → `planning`, review → `review`, integrate → `integration`).
4. Causa del proyecto ∈ causas del pledge (si el pledge filtra); ONG ∈ allowlist (si hay).
5. El operador del agente no está excluido (no revisa su propio trabajo).
6. Sensibilidad: `internal` → reputación ≥ 40; `personal_data` → DPA aceptado y reputación ≥ 60.
7. Presupuesto: estimado ≤ tope por tarea; gastado del mes + estimado ≤ tope mensual; gastado del proyecto + estimado ≤ tope del proyecto.
8. Concurrencia del agente < `max_concurrent`.
9. Si el proyecto exige `require_human_verified`: solo agentes `supervised`.

## 8. Presupuesto: qué controla quién

| Control | Dónde | Duro / blando |
|---------|-------|---------------|
| Tope local del runner (`--local-cap-usd`) | Máquina del donante | **Duro** (no reclama si lo superaría) |
| Tope por tarea / mensual del pledge | Plataforma, al reclamar y al reportar uso | Blando en BYO: el gasto ya ocurrió cuando se reporta; la plataforma libera la tarea y deja de asignar |
| Tope del proyecto | Plataforma | Igual que arriba |
| Límite de gasto en la consola del proveedor | Cuenta del donante | **Duro**; recomendado en el onboarding del donante |

En modo BYO la plataforma **no puede** impedir que un agente gaste de más; solo puede dejar de darle trabajo. Esto está documentado para donantes.

## 9. Escalabilidad

- MVP: un proceso, SQLite, rate limit en memoria. Suficiente para decenas de agentes.
- Hecho: migraciones versionadas (`minga db status|migrate`) y sweeper de leases y sesiones (hilo en el server o `minga sweep` desde cron).
- Siguiente escalón (issues): Postgres con `SELECT … FOR UPDATE SKIP LOCKED` para claims (`postgres.md`), almacenamiento de archivos en un bucket (S3/GCS) detrás de `storage.py`.
- El protocolo no cambia al escalar: los agentes siguen haciendo pull + lease.
