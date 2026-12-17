# Deploy privado del piloto en Fly.io (#51)

Hoy la demo corre en un Sprite de Fly.io: ver [Demo en un Sprite](#demo-en-un-sprite). Lo que sigue es el deploy clásico, todavía pendiente.

Una sola máquina chica en São Paulo (`gru`), con un disco (volume) para la base SQLite y los archivos. Snapshots diarios del disco como backup. Sin IP pública: se entra con `fly proxy` desde tu computadora.

La cuenta, el deploy y los secrets son tuyos. Nada de esto pide tokens ni claves a nadie.

## Qué hay en el repo

| Archivo | Para qué |
|---|---|
| `Dockerfile` | Imagen de Python 3.12 que corre `minga serve` en el puerto 8080 |
| `deploy/run.sh` | Entrada de la imagen: apunta base, archivos, publicados y outbox a `/data`, ajusta permisos del disco y baja a un usuario sin privilegios |
| `fly.toml` | Una máquina `shared-cpu-1x` de 512 MB, disco `minga_data` en `/data`, snapshots 14 días, health check en `/health`, HTTPS forzado |
| `.dockerignore` | Deja afuera bases locales, tests, docs y `.env` |

## Pasos (una vez)

1. Instalar flyctl y entrar: `fly auth login`.
2. Crear la app (el nombre es global en Fly, elegí uno libre):
   ```
   fly apps create <nombre>
   ```
   Cambiar `app = "minga-demo"` por `<nombre>` en `fly.toml`.
3. Crear el disco con 14 días de snapshots:
   ```
   fly volumes create minga_data --region gru --size 1 --snapshot-retention 14 -a <nombre>
   ```
4. Secrets: para el piloto no hace falta ninguno. El mail queda en el outbox del disco hasta tener Resend (#35). Cuando haga falta uno, va así y nunca en `fly.toml`:
   ```
   fly secrets set NOMBRE=valor -a <nombre>
   ```
5. Desplegar sin IP pública y con una sola máquina (SQLite no se comparte entre máquinas):
   ```
   fly deploy --ha=false --no-public-ips
   ```
6. Crear la instancia y el token de admin (se muestra una vez, guardalo):
   ```
   fly ssh console -a <nombre> -C "/app/run python -m minga init --name <nombre>"
   ```
7. Entrar desde tu computadora:
   ```
   fly proxy 8080:8080 -a <nombre>
   ```
   Abrir http://localhost:8080/ngo y http://localhost:8080/approve.

## Backups

Fly toma un snapshot del disco por día. Con `snapshot_retention = 14` se guardan 14 días (se puede de 1 a 60). Se cobran por tamaño guardado.

- Ver el disco: `fly volumes list -a <nombre>`
- Ver snapshots: `fly volumes snapshots list <volume id>`
- Snapshot ahora (antes de un cambio grande): `fly volumes snapshots create <volume id>`
- Cambiar la retención de un disco ya creado: `fly volumes update <volume id> --snapshot-retention 30`

Restaurar:

1. `fly volumes snapshots list <volume id>` y elegir el snapshot.
2. `fly volumes create minga_data --snapshot-id <snapshot id> --region gru --size 1 -a <nombre>` (mismo tamaño o mayor).
3. Destruir la máquina vieja: `fly machine list -a <nombre>` y `fly machine destroy <machine id> --force -a <nombre>`.
4. Destruir el disco viejo, para que el deploy no lo elija: `fly volumes destroy <volume id viejo> -a <nombre>`. Lo restaurado ya está copiado en el disco nuevo.
5. `fly deploy --ha=false --no-public-ips`. La máquina nueva monta el disco restaurado.

Después de restaurar, `curl` a `/health` por el proxy tiene que dar `"audit_chain_ok":true`.

## Qué queda expuesto y cómo cerrarlo

Con `--no-public-ips` la app no tiene dirección en internet: solo responde por la red privada de Fly, a la que entrás con `fly proxy`. Nadie más llega.

Si la abrís (por ejemplo para una demo con una ONG), queda accesible para cualquiera:

- La API entera (todo pide token, salvo `/health` y los registros).
- `/organizations/register` y `/volunteers/register`: cualquiera puede registrarse. Las ONGs igual necesitan verificación del admin antes de publicar.
- `/ngo` y `/approve`: pantallas de login, con los límites de intentos y el segundo factor.

Abrir: `fly ips allocate-v6 -a <nombre>` y `fly ips allocate-v4 --shared -a <nombre>`.
Cerrar de nuevo: `fly ips list -a <nombre>` y `fly ips release <ip> -a <nombre>` para cada una.

La IP del cliente para los límites de login se toma de `Fly-Client-IP` (`MINGA_CLIENT_IP_HEADER` en `fly.toml`), que pone el proxy de Fly. No usar `MINGA_TRUST_PROXY=1` en Fly: el último valor de `X-Forwarded-For` ahí es la IP de la propia app.

## Reglas

- Nunca más de una máquina: `fly scale count 1`. Dos máquinas tendrían dos bases distintas.
- Comandos sueltos siempre con `/app/run` adelante, para que usen la base del disco.

## Demo en un Sprite

La demo actual no usa la app de `fly.toml`: corre en un Sprite de Fly.io llamado `minga-demo`, con URL privada detrás del login de Fly. El deploy clásico de arriba sigue pendiente (#51).

- Código: `main` clonado con una deploy key de solo lectura en `/home/sprite/minga`, con un entorno virtual en `.venv`.
- Datos: `/home/sprite/minga-data` (base, archivos, publicados y outbox).
- Servicio `minga`: corre `/home/sprite/minga/sprite-run.sh serve` en el puerto 8080.
- Token de admin: `/home/sprite/ADMIN_TOKEN.txt`, con permiso 600.
- Datos de ejemplo (#97): `minga seed-demo --logins-file /home/sprite/DEMO_EJEMPLOS_LOGIN.txt` carga 4 ONGs y 5 voluntarios ficticios con proyectos en todos los estados. Corre una sola vez, no manda mails y deja los logins web en ese archivo, con permiso 600. Antes de correrlo, parar el servicio y hacer un backup de la base.

`sprite-run.sh`, tal como está en el Sprite:

```sh
#!/bin/sh
# Minga en el Sprite minga-demo: datos en /home/sprite/minga-data.
set -eu
DATA=/home/sprite/minga-data
export MINGA_DATA_DIR="$DATA"
export MINGA_DB="$DATA/minga.db"
export MINGA_STORAGE_DIR="$DATA/files"
export MINGA_PUBLISH_DIR="$DATA/published"
export MINGA_OUTBOX_DIR="$DATA/outbox"
export MINGA_MAIL_TRANSPORT=outbox
export MINGA_SWEEP_SECONDS=60
export MINGA_BASE_URL=https://minga-demo-b7zmi.sprites.app
# Clave de Resend: va solo en este archivo del Sprite (permiso 600), nunca en el repo.
# Con resend.dev los mails solo llegan a la dirección de la cuenta de Resend.
SECRETS=/home/sprite/minga-secrets.env
if [ -f "$SECRETS" ]; then
  . "$SECRETS"
  if [ -n "${RESEND_API_KEY:-}" ]; then
    export RESEND_API_KEY
    export MINGA_MAIL_TRANSPORT=resend
    export MINGA_MAIL_FROM="${MINGA_MAIL_FROM:-Minga <onboarding@resend.dev>}"
  fi
fi
mkdir -p "$DATA" "$MINGA_STORAGE_DIR" "$MINGA_PUBLISH_DIR" "$MINGA_OUTBOX_DIR"
cd /home/sprite/minga
exec .venv/bin/python -m minga "$@"
```

Comandos sueltos van por el mismo script, para que usen la misma base: `/home/sprite/minga/sprite-run.sh init --name <nombre>`.

### Lo que cambia por ser un Sprite

- **Duerme sin tráfico.** El barrido en segundo plano (`MINGA_SWEEP_SECONDS`) solo corre mientras el Sprite está despierto. Ese barrido devuelve al pool las tareas tomadas que vencieron, borra sesiones web vencidas y manda los avisos por email. Con el Sprite dormido, los avisos esperan en cola hasta el próximo pedido. Los códigos de alta no esperan: salen apenas alguien completa el formulario. Las tareas vencidas se liberan igual cuando un agente pide trabajo.
- **Mail.** Sin `minga-secrets.env`, los avisos quedan en el outbox. Con `RESEND_API_KEY=...` en ese archivo, salen por Resend desde `onboarding@resend.dev`, que solo entrega a la dirección de la cuenta de Resend de Martín. Para mandar a ONGs reales hace falta un dominio verificado (#35). La clave nunca va al repo.
- **Backups.** Los snapshots del volume de arriba no aplican. El Sprite tiene sus propios checkpoints.
- **Actualizar el código:** `git pull` en `/home/sprite/minga` y reiniciar el servicio `minga`.
