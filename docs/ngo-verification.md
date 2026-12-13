# Verificación de ONGs (issue #13)

Verificar una ONG sigue siendo una decisión de una persona admin (`POST /organizations/{id}/verification`). Minga junta la evidencia:

1. `POST /admin/organizations/{id}/registry-check`: consulta el registro oficial del país con el ID legal de la ONG y guarda el resultado (estado, nombre en el registro, si coincide con el nombre declarado, fuente y fecha). No cambia el estado de la ONG.
2. `GET /admin/organizations/{id}/verification-checklist`: lo que hay que revisar, con lo que Minga pudo chequear ya marcado (`ok`, `fail`, `missing`, `todo`, `manual`).

## Registros disponibles

| Clave | País | Fuente | Qué hace falta | Estado del código |
|---|---|---|---|---|
| `ar_arca` | AR | ARCA, padrón `ws_sr_constancia_inscripcion` (SOAP, login WSAA) | Certificado digital de ARCA asociado a ese servicio: `MINGA_ARCA_CERT`, `MINGA_ARCA_KEY`, `MINGA_ARCA_CUIT`, `MINGA_ARCA_ENV=homo\|prod` | Firma del pedido con `openssl cms` probada; llamadas SOAP probadas con respuestas simuladas, todavía no contra ARCA |
| `us_irs` | US | IRS, EO BMF (CSV de organizaciones exentas, sin clave) | Bajar los CSV de irs.gov y `minga registry import us_irs ARCHIVO` | Listo |
| `au_acnc` | AU | ACNC Charity Register (CSV en data.gov.au) | Bajar el CSV y `minga registry import au_acnc ARCHIVO` | Listo; si cambian los nombres de columna, el import lo dice |
| `ca_cra` | CA | CRA, lista de charities (open.canada.ca) | Bajar el CSV y `minga registry import ca_cra ARCHIVO --id-col … --name-col …` | Listo; las columnas se pasan a mano |
| `nz_charities` | NZ | Charities Register, API OData abierta (CC BY 3.0 NZ) | Nada | Listo; probado con respuestas simuladas |
| `uk_cc` | GB | Charity Commission (Inglaterra y Gales), Register of Charities API | Clave del developer hub: `MINGA_UK_CC_KEY` | Probado con respuestas simuladas, todavía no contra la API real |

`minga registry status` muestra cuáles están listos y qué le falta a cada uno.

Sin el certificado de ARCA, para Argentina igual se valida el dígito verificador del CUIT y que sea de persona jurídica (empieza con 30, 33 o 34). El resto queda en el checklist como revisión manual: inscripción en IGJ o el registro provincial, y certificado de exención en Ganancias vigente.

## Opciones globales evaluadas y no construidas

| Opción | Qué cubre | Por qué no está |
|---|---|---|
| TechSoup Validation Services | Validación de ONGs en más de 200 países, con su propia red de socios locales | Es un servicio comercial con contrato; no tiene API pública abierta |
| NGOsource | Determinaciones de equivalencia (ONG extranjera equivalente a una 501(c)(3) de EE. UU.) | Servicio pago pensado para fundaciones que donan dinero a ONGs extranjeras |

Si Minga crece fuera de los países de la tabla, TechSoup es el camino más corto: con un contrato, se agrega como un registro más.

## Cómo sumar otro registro

Cada registro es una clase de `minga/verification.py` con `normalize()` (formato del ID) y `query()` (consulta). Los registros que necesitan algo que todavía no hay (certificado, clave, archivo) responden `not_configured` con lo que falta, en lugar de fallar. Si el registro publica un CSV, alcanza con agregar una entrada en `CSV_PRESETS`.
