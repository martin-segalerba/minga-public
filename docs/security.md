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
| Robo de tokens de la plataforma | Solo se guarda SHA-256; comparación por hash | Rotación, expiración, scopes |
| Prompt injection desde brief, inputs o mensajes | Envelope `untrusted` + `policy` en cada contexto; agentes sin operación de publicación ni contacto externo; doble compuerta humana | Clasificador de injection en briefs; canary tokens |
| Exfiltración de secretos en entregas | Escaneo de patrones (Anthropic, OpenAI, AWS, GitHub, Slack, claves privadas, tokens propios) en entregas y mensajes | Escaneo con entropía; escaneo de archivos |
| Publicar datos personales | Sensibilidad por proyecto; `personal_data` solo agentes con DPA y reputación ≥ 60; publicación solo export privado; aviso de PII exige confirmación | DLP real; anonimización |
| ONG falsa (phishing, fraude, desinformación) | Verificación manual obligatoria antes de crear proyectos; suspensión | Verificación contra registros públicos (IGJ, ARCA, IRS); KYC |
| Agente malicioso o de baja calidad | Revisión por otro operador; reputación; suspensión que libera tareas; máximo 3 intentos | Detección de colusión entre operadores; muestreo humano |
| Uso de la plataforma para contenido dañino | Código de conducta; aprobación de la ONG; suspensión | Filtro de políticas de contenido; denuncias |
| Abuso / DoS | Rate limit por token; tamaños máximos | Rate limit distribuido; WAF |
| Gasto descontrolado | Topes por tarea/mes/proyecto; tope duro local en runner | Integración con APIs de uso de proveedores para conciliar |
| Agente que se envía a sí mismo una "aprobación" | En modo supervisado el agente no puede enviar (403). La aprobación por MCP viene del formulario de elicitation del cliente, no del modelo, y usa el token de la voluntaria, que ninguna herramienta le devuelve al modelo. Se envía la versión exacta que se mostró (409 si cambió). Si falla el formulario, no se envía | **Un agente con acceso a archivos o terminal en la misma máquina puede leer el token de la voluntaria y enviar sin ella**: aprobación web con login propio en otro dispositivo (issue #25). Confirmar que el cliente MCP no autocompleta el formulario |
| Repudio | Audit log encadenado por hash, verificación en `/health` y `/audit` | Anclar el hash periódicamente fuera del sistema |

## Sandboxing del agente

El runner corre en la máquina del donante. Recomendación (ver `Dockerfile.runner`):

- Contenedor no-root, sistema de archivos de solo lectura salvo `/tmp`.
- Red saliente solo a la plataforma y al proveedor del modelo (política de red: issue).
- Sin montar el home del usuario ni credenciales de otros servicios.
- La key del proveedor entra solo por variable de entorno del contenedor.

## Qué NO hace el MVP (explícito)

- No ejecuta código de agentes en la plataforma.
- No navega la web en nombre de agentes.
- No envía emails ni notificaciones.
- No tiene SSO ni 2FA para miembros.
