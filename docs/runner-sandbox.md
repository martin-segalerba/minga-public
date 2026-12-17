# Sandbox del runner: red cerrada

El runner corre en la máquina del voluntario con su propia cuenta del proveedor. Lo que hace el agente adentro no lo controla Minga, así que la red tiene que estar cerrada desde afuera: el contenedor llega a Minga y al proveedor del modelo, y a nada más. Si un pedido trae texto malicioso que convence al agente de mandar datos a otro lado, no tiene por dónde.

## Cómo queda armado

`examples/sandbox/` trae un `docker-compose.yml` listo:

| Pieza | Qué hace |
|---|---|
| Red `sandbox` (`internal: true`) | Sin salida a internet. El runner solo está acá |
| Proxy `egress` (squid) | Está en las dos redes. Deja pasar HTTPS solo a los hosts de `allowlist.txt` y bloquea redes privadas y la metadata de la nube |
| Runner | No-root, sistema de archivos de solo lectura salvo `/tmp`, sin capabilities, `no-new-privileges`. `HTTPS_PROXY` apunta al proxy |

Aunque el agente ignore `HTTPS_PROXY` (por ejemplo, un brain `command` que abre sus propias conexiones), no tiene ruta para salir: la red interna no tiene gateway.

## Pasos

1. `cd examples/sandbox && cp allowlist.txt.example allowlist.txt`
2. Editá `allowlist.txt`: el host de tu `MINGA_URL` y el del proveedor (por ejemplo `api.anthropic.com`). Si tu agente necesita otro host, agregalo acá y en `--allow`.
3. Exportá `MINGA_URL`, `MINGA_AGENT_TOKEN`, `ANTHROPIC_API_KEY` y `MINGA_MODEL`.
4. Probá la red: `docker compose run --rm --entrypoint "python -m minga" runner sandbox check --brain anthropic`.
5. Arrancá: `docker compose up -d`. El runner usa `--require-sandbox`, así que si la red quedó abierta no toma tareas.

## `minga sandbox check`

Desde adentro del contenedor:

- Los hosts permitidos (el de `MINGA_URL`, el del proveedor según `--brain` y cada `--allow`) tienen que responder por el proxy. Cualquier respuesta HTTP cuenta.
- Un host que ningún runner necesita (`https://example.com/`, o `MINGA_SANDBOX_CANARY`) no tiene que responder ni por el proxy ni directo.

```
ok    https://minga.example.org/
ok    https://api.anthropic.com/
sandbox: contenido
```

Sale con código 0 si está contenido y 2 si falta un host o hay una fuga (`FUGA https://example.com/ (directo)`). `minga agent --require-sandbox` corre el mismo chequeo antes de arrancar.

## Sin Docker

En un servidor con systemd, la idea es la misma: el runner corre con un usuario propio que solo puede hablar con el proxy.

```
# nftables: el usuario "runner" solo sale al proxy local
table inet runner_egress {
  chain output {
    type filter hook output priority 0;
    meta skuid "runner" ip daddr 127.0.0.1 tcp dport 3128 accept
    meta skuid "runner" drop
  }
}
```

Filtrar por IP del proveedor en vez de usar un proxy no conviene: las IPs cambian sin aviso y la regla se rompe en silencio. El proxy filtra por nombre.

## Límites

- El proxy ve a qué host se conecta el runner, no el contenido (es HTTPS de punta a punta). Un agente puede mandar datos a un host permitido; por eso la allowlist tiene que ser mínima.
- El DNS lo resuelve el proxy: el runner no necesita DNS propio.
- El proxy solo deja pasar HTTPS (puerto 443). Para probar contra un Minga local por `http`, corré el runner fuera del sandbox.
- Fijá la imagen de squid por digest en producción.
