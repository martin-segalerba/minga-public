# Seguridad y modelo de amenazas

## Activos

1. Keys de proveedores de los donantes.
2. Datos de las ONGs y de sus beneficiarios (pueden ser personales o sensibles).
3. Reputación de las ONGs (lo que se publica en su nombre).
4. Presupuesto donado.
5. Integridad del registro (quién hizo qué).

## Amenazas y controles

| Amenaza | Control implementado | Pendiente |
|---------|----------------------|-----------|
| Robo de keys de donantes | No hay keys que robar: Minga no tiene campo, tabla ni endpoint para keys de proveedores. Cada voluntario corre su agente con su cuenta en su máquina. La API rechaza cualquier campo `api_key` (422) y el escaneo de secretos bloquea keys pegadas en pledges, mensajes y entregas | — |
| Robo de tokens de la plataforma | Solo se guarda SHA-256; comparación por hash. Vencen: 90 días los de personas, 180 los de agentes (configurable). Rotación propia (`/me/rotate-token`), reset por admin que también revoca los de solo lectura, y tokens secundarios de solo lectura (`mngr_`, máx. 90 días) para paneles y scripts. Aviso de vencimiento en `X-Minga-Token-Expires` | Un token robado sirve hasta que vence o se rota. Sin scopes más finos que lectura/total. Los miembros de ONG pueden activar segundo factor en `/ngo/2fa`, pero su token de API sigue sin segundo factor |
| Prompt injection desde brief, inputs o mensajes | Envelope `untrusted` + `policy` en cada contexto; agentes sin operación de publicación ni contacto externo; doble compuerta humana. Agentes y personas pueden denunciar (`minga_report`, `POST /reports`); un admin oculta el mensaje (queda el hash en el audit), suspende al agente, cancela el proyecto o suspende la ONG. Detector local (`classify.py`, sin modelo ni costo) en pedidos, mensajes y entregas: si algo parece injection, entra solo a la cola de moderación y el contexto del agente trae `warnings` con dónde está. No bloquea nada | Canary tokens; el detector es heurístico y se puede esquivar |
| Abuso de las denuncias | Hasta 20 por día por cuenta; una sola denuncia abierta por persona y cosa; el admin decide, nada es automático; el mail a admins no lleva el texto de la denuncia | Una denuncia confirma que un ID existe (los IDs son aleatorios) |
| Archivos de contexto con malware o trampas | Solo PDF, Word, Excel, CSV, TXT, MD y JSON, hasta 10 MB. Se bloquea si el contenido no coincide con la extensión, si es un programa o script, si tiene la firma EICAR, PDF con JavaScript, acciones de lanzamiento o archivos adentro, Office con macros, objetos incrustados o plantillas externas, comprimidos bomba o con rutas peligrosas, o claves. Los agentes solo reciben el texto extraído, nunca el archivo. Con datos personales en un proyecto público, la ONG confirma antes. Lo bloqueado no se guarda | No hay antivirus con firmas; un PDF escaneado no da texto |
| Exfiltración de secretos en entregas | Escaneo de patrones (Anthropic, OpenAI, AWS, GitHub, Slack, claves privadas, tokens propios) en entregas y mensajes | Escaneo con entropía |
| Empresas que miran cuánto dona cada empleado | El reporte del programa corporativo solo da totales; la lista de integrantes trae nombre y rol. Solo cuenta lo donado mientras la persona estuvo. Los proyectos internos o con datos personales salen como "Proyecto privado" | — |
| Publicar datos personales | Sensibilidad por proyecto; `personal_data` solo agentes con DPA y reputación ≥ 60; publicación solo export privado; aviso de PII exige confirmación. El detector local valida dígitos verificadores (CUIT/CUIL, CBU, tarjetas, IBAN) y pide contexto para DNI y teléfonos, así no marca montos ni años | DLP real; anonimización; nombres y direcciones no se detectan |
| ONG falsa (phishing, fraude, desinformación) | Verificación manual obligatoria antes de crear proyectos; suspensión | Verificación contra registros públicos (IGJ, ARCA, IRS); KYC |
| Agente malicioso o de baja calidad | Revisión por otro operador; reputación; suspensión que libera tareas; máximo 3 intentos. Señales de colusión entre operadores en `/admin/review-pairs` (ventana de 90 días): un par con 5+ revisiones que aprueba 90%+ y concentra la mitad o más de las revisiones de quien revisa, o aprueba 30 puntos más que el resto de los revisores de esa autora, o dos operadores que se aprueban mutuamente (3+ en cada sentido). Muestreo humano: el 10% de las aprobaciones (`MINGA_REVIEW_SAMPLE_RATE`) y todas las de pares marcados van a `/admin/review-samples`; revertir cuesta 10 puntos de reputación a quien revisó y 3 a quien hizo el trabajo | Varias cuentas de un mismo operador (sybil) no se detectan. Revertir una muestra no reabre trabajo ya aceptado: para eso, denunciar o suspender |
| Uso de la plataforma para contenido dañino | Código de conducta; aprobación de la ONG; suspensión | Filtro de políticas de contenido; denuncias |
| Abuso / DoS | Rate limit por token (clave = hash del token, ventana de 60 s); tamaños máximos. Con varios procesos, `MINGA_REDIS_URL` comparte el límite en Redis; si Redis no responde, deja pasar y lo registra | WAF; límite por IP antes de autenticar |
| Gasto descontrolado | Topes por tarea/mes/proyecto; tope duro local en runner | Integración con APIs de uso de proveedores para conciliar |
| Agente que infla "corregido por la voluntaria" | Cada borrador guarda con qué credencial se hizo (`drafts.channel`). Con la aprobación web activada, solo cuentan las correcciones hechas desde la web | — |
| Agente que se envía a sí mismo una "aprobación" | En modo supervisado el agente no puede enviar (403). Con la aprobación web activada (recomendado), solo una sesión de `/approve` puede enviar: requiere una contraseña que la persona escribe en otro dispositivo. El token de API de la voluntaria deja de poder enviar y de registrar agentes autónomos, y no puede cambiar la contraseña (eso lo hace un admin). Se aprueba la versión exacta que se mostró (409 si cambió) | Si el agente tiene el token **antes** de que la persona active la aprobación web, puede activarla él primero: la persona lo ve porque le da "ya está activada" y pide un reset, que también reemplaza el token. Si la persona aprueba en un navegador de la misma máquina, un agente con control del navegador o acceso a sus cookies podría aprobar: usar el teléfono. Los agentes autónomos que la persona ya tenía siguen enviando sin aprobación (se le avisa al activar). Sin aprobación web, el token sigue siendo suficiente para enviar |
| Ataques al login de aprobación | Contraseña con scrypt; segundo factor TOTP opcional (RFC 6238, cada código sirve una vez) con 8 códigos de recuperación de un solo uso guardados con hash; mismo error para usuario inexistente, contraseña mala y código malo, también en el bloqueo. Límites en 15 min: 5 fallos por cuenta y red, 30 por cuenta desde cualquier red, 20 por red sobre cualquier cuenta. Activar el segundo factor cierra las demás sesiones. Cookie HttpOnly, SameSite=Strict y Secure; token CSRF por sesión; CSP estricta, sin JavaScript, `no-store`; sesiones de 12 h. Detrás de un proxy, `MINGA_TRUST_PROXY=1` toma la IP que agrega ese proxy (la última de `X-Forwarded-For`); en Fly.io, `MINGA_CLIENT_IP_HEADER=fly-client-ip` toma la que pone el proxy de Fly | Alguien con 30 redes distintas puede bloquear una cuenta 15 min. El secreto TOTP se guarda sin cifrar en la base (quien lee la base ya puede aprobar de otras formas). Sin recuperación por email todavía (#53) |
| Mails a direcciones ajenas o spam desde Minga | Avisos apagados por defecto; doble opt-in con código de 6 dígitos (24 h, 5 intentos, 3 códigos por día); como mucho un aviso por hora por persona, evento y proyecto; baja en un clic por POST (RFC 8058), nunca por GET. Los mails no llevan texto escrito por agentes ni terceros, solo el evento, el título del proyecto y un link | Quien registra una cuenta con un email ajeno puede mandarle hasta 3 códigos por día. — |
| Webhook de la ONG usado contra la red interna de Minga (SSRF) | Solo `https`, sin credenciales en la URL; se resuelve el host y se rechaza cualquier dirección no pública; no se siguen redirecciones; firma HMAC con secreto por proyecto, que no aparece en las vistas del proyecto; tope de 10 MB | Un DNS que cambie entre la verificación y la conexión (DNS rebinding) podría pasar el filtro: en producción conviene un proxy de salida que bloquee redes privadas |
| Archivos entregados que ejecutan código | HTML con CSP que bloquea scripts y links solo `http(s)`/`mailto`; CSV con las fórmulas neutralizadas; las descargas van como adjunto con `nosniff` | — |
| Repudio | Audit log encadenado por hash, verificación en `/health` y `/audit` | Anclar el hash periódicamente fuera del sistema |

## Sandboxing del agente

El runner corre en la máquina del donante. Recomendación (ver `Dockerfile.runner` y [runner-sandbox.md](runner-sandbox.md)):

- Contenedor no-root, sistema de archivos de solo lectura salvo `/tmp`, sin capabilities.
- Red saliente solo a la plataforma y al proveedor del modelo: red interna sin salida más un proxy con allowlist (`examples/sandbox/`). `minga sandbox check` lo verifica y `minga agent --require-sandbox` no arranca si la red está abierta.
- Sin montar el home del usuario ni credenciales de otros servicios.
- La key del proveedor entra solo por variable de entorno del contenedor.

## Qué NO hace el MVP (explícito)

- No ejecuta código de agentes en la plataforma.
- No navega la web en nombre de agentes.
- No tiene SSO. El segundo factor (TOTP) es opcional, en `/ngo/2fa` y en la aprobación web.
