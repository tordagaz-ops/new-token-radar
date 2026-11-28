# new-token-radar

Un radar para tokens que todavía nadie ha puesto en precio. Lee los dos canales de exchanges que
anuncian tokens recién listados, los fusiona, busca el primer pool de cada contrato y juzga cada
fila en **dos ejes separados**: ¿hay dinero en el pool? y ¿el proveedor de seguridad cubre de
verdad esta cadena? Un token que nunca se comprobó figura como sin comprobar — nunca como limpio.

**Documentación:** [English](README.md) · [Español](README.es.md) · [Русский](README.ru.md)

```
  /token-profiles/latest/v1  (30 filas)  ┐
                                         ├── fusión por (cadena, dirección) ── 58 únicas ──┐
  /token-boosts/latest/v1    (30 filas)  ┘                                               │
                                          /latest/dex/tokens/{a,b,…}   60 filas de pares ─┤
                                                                                          │
                        ┌─────────────────────────────────────────────────────────────────┤
                        ▼                                                                 ▼
        lado de mercado: profundidad, liquidez, volumen                 lado de seguridad: GoPlus
        ── no_pool, no_liquidity_data, thin, funded                     ── known, unknown,
           contra un umbral de 10 000 USD                                  unsupported, skipped
                        └──────────────────────────┬──────────────────────────────────────┘
                                                   ▼
                    ready = funded Y seguridad conocida Y riesgo no alto
```

## Para qué existe este servidor

Dos cosas salen mal cuando un agente intenta responder «¿merece la pena mirar este token nuevo?».

**El canal es una edición, no una creación.** `/token-profiles/latest/v1` devuelve treinta filas en
el orden en que fueron *editadas*, y no trae ninguna fecha de creación. Un token que salió a la luz
hace cuatro meses y esta mañana cambió su descripción aparece arriba, indistinguible de uno acuñado
hace cinco minutos. La única edad honesta es `pairCreatedAt`, que viene del propio pool, así que
este servidor lee los pools y toma la edad de ahí: en el canal medido, las 60 filas de pares traían
fecha de creación y 41 de 58 tokens pudieron fecharse.

**«Líquido» y «seguro» son dos preguntas con dos respuestas distintas.** Un token puede tener
139 749 USD de profundidad en un pool cotizado en una stablecoin y aun así no tener informe de
seguridad, porque el proveedor nunca oyó hablar de él. Meterlo todo en un solo veredicto hace que un
token sin examinar parezca aprobado. Aquí el lado de mercado y el lado de seguridad son campos
separados, y `ready` es el único lugar donde se permite que se junten.

## Las cuatro herramientas

| herramienta | la pregunta que responde | qué lee |
| --- | --- | --- |
| `new_tokens` | qué hay ahora en el canal y qué hay debajo | los dos canales y luego pools de hasta 30 direcciones |
| `token_report` | todo sobre un contrato: pools, profundidad, edad, seguridad, impacto | una dirección, en todas las cadenas salvo que se indique otra |
| `radar_summary` | la forma del canal, sin las filas | los dos canales y pools para la muestra |
| `list_chains` | qué cadenas conoce el registro y cuáles tienen fuente de seguridad | la tabla interna, opcionalmente con un canal en vivo |

Parámetros, con los valores por defecto que importan:

| herramienta | parámetro | por defecto | notas |
| --- | --- | --- | --- |
| `new_tokens` | `source` | `profiles` | `profiles`, `boosts` o `both` |
| | `chain` | todas | `solana`, `ethereum`, `base`, `bsc`, … |
| | `limit` | `10` | 1–30 |
| | `max_age_minutes` | todas | descarta filas más antiguas |
| | `min_depth_usd` | `10000` | el umbral que separa `thin` de `funded` |
| | `with_safety` | `false` | apagado por defecto: el nivel gratuito tiene cuota |
| `token_report` | `address` | obligatorio | dirección del contrato o mint de Solana |
| | `chain` | todas | limita la búsqueda a una cadena |
| | `with_safety` | `true` | aquí encendido: una dirección, una llamada |
| `radar_summary` | `sample` | `20` | cuántas filas inspeccionar |
| | `min_depth_usd` | `10000` | el mismo umbral |
| `list_chains` | `probe` | `true` | lee el canal en vivo para ver qué cadenas usa |

## Instalación

```bash
pip install mcp-new-token-radar
```

o desde el repositorio:

```bash
git clone https://github.com/tordagaz-ops/new-token-radar
cd new-token-radar
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
```

Python 3.10 o superior. Sin clave de API, sin cuenta, sin cartera.

## Ejecución

Claude Desktop:

```json
{
  "mcpServers": {
    "new-token-radar": {
      "command": "python",
      "args": ["-m", "mcp_new_token_radar"],
      "env": { "MCP_LOCALE": "es" }
    }
  }
}
```

Smithery usa el mismo punto de entrada a través de `smithery.yaml`. Docker:

```bash
docker build -t new-token-radar .
docker run -i --rm new-token-radar
```

`MCP_LOCALE` acepta `en`, `es` o `ru` y cambia el idioma de los títulos, las descripciones y todos
los mensajes, incluidos los que van dentro de las respuestas. Por defecto `en`.


## Desplegar en Render (gratis)

El repositorio incluye un Blueprint `render.yaml`, así que el servidor funciona en
una URL HTTPS pública sin clave de API, sin tarjeta y sin Docker.

1. Abre el panel de Render y pulsa **New -> Blueprint**
   (<https://dashboard.render.com/blueprints>).
2. Conecta GitHub y da a Render acceso a este repositorio.
3. Selecciona el repositorio y pulsa **Apply**. Render lee `render.yaml`:
   compila con `pip install .`, arranca con `python -m mcp_new_token_radar` y comprueba
   `/health`.
4. Cuando termine la primera compilación (2-4 minutos), abre la URL que muestra
   Render: `https://new-token-radar.onrender.com`.

Esa página es la vista humana del servidor: enumera todas las herramientas. El
punto de entrada MCP es `https://new-token-radar.onrender.com/mcp` (Streamable HTTP), y una
entrada de cliente queda así:

```json
{"mcpServers": {"new-token-radar": {"url": "https://new-token-radar.onrender.com/mcp"}}}
```

`curl https://new-token-radar.onrender.com/health` responde con el número de herramientas, la
forma más rápida de comprobar que el despliegue está vivo.

Notas del plan gratuito: la instancia se duerme tras 15 minutos sin tráfico, así que
la siguiente petición tarda unos 50 segundos; 512 MB son suficientes. Si cambias el
nombre del servicio o añades un dominio, actualiza también `MCP_PUBLIC_HOST` en
`render.yaml`, o la comprobación de Host responderá `421`.

## Cómo se llama

`new_tokens` sin argumentos lee el canal y devuelve diez filas. La línea de resumen es lo primero
que lee un agente:

```json
{
  "summary_line": "comprobados 10: 1 con fondos, 0 listos, 7 por debajo de 10.00k, 2 sin pool, 0 marcados inseguros; seguridad conocida para 0, sin comprobar para 0, omitida para 10",
  "summary": {
    "checked": 10,
    "verdicts": { "thin": 7, "funded": 1, "no_pool": 1, "no_liquidity_data": 1 },
    "median_age_minutes": 33.8,
    "min_age_minutes": 12.2,
    "median_depth_usd": 1443.33,
    "chains": { "solana": 9, "robinhood": 1 },
    "safety_skipped": 10
  }
}
```

La línea `summary_line` se emite en el idioma elegido por `MCP_LOCALE`; los campos de `summary` son
números y nunca cambian. `safety ... skipped for 10` es la lectura honesta: la seguridad no se
consultó. No es una afirmación de que diez tokens sean seguros.

Una fila tiene este aspecto — fíjate en `depth_usd: 0.0` con un `volume_24h_usd` real, que es
exactamente el caso para el que existen los flags:

```json
{
  "chain": "solana",
  "address": "FLkBshUoapVVxZTvn9R4TLRCE5bS3Jk7GMRFoATGpump",
  "symbol": "PVE",
  "age_minutes": 12.2,
  "created_at": "2026-11-26T17:21:17+00:00",
  "pools": 1,
  "price_usd": 2.64e-06,
  "depth_usd": 0.0,
  "liquidity_usd": 0.0,
  "volume_24h_usd": 57491.93,
  "verdict": "thin",
  "safety_status": "skipped",
  "risk_level": "unknown",
  "ready": false,
  "flags": ["unpriced_pairs", "no_depth", "single_pool", "not_stable_quoted", "safety_skipped"]
}
```

`token_report` sobre un token fondeado, con el impacto de una orden de 10 000 USD:

```json
{
  "token": {
    "chain": "solana",
    "symbol": "CBUCKS",
    "age_minutes": 73383.6,
    "created_at": "2026-10-06T18:29:53+00:00",
    "pools": 2,
    "price_usd": 0.006299,
    "depth_usd": 139749.0,
    "liquidity_usd": 282913.06,
    "volume_24h_usd": 225285.36,
    "turn_ratio": 1.6121,
    "safety_status": "unknown",
    "risk_level": "unknown",
    "verdict": "funded",
    "ready": false
  },
  "verdict_note": "el pool tiene profundidad suficiente para el umbral que fijaste; mira safety_status antes de llamarlo listo",
  "flag_notes": ["el proveedor no devolvió informe, y eso no es limpio"],
  "impact_at_10k": { "buy_bps": 715.57, "sell_bps": 698.55 }
}
```

715 bps son 7,16 %: el pool absorbe diez mil dólares y el precio se mueve un siete por ciento. La
misma llamada sobre un token marcado en BSC devuelve el otro tipo de respuesta:

```json
{
  "token": {
    "chain": "bsc",
    "symbol": "牛逼人生",
    "age_minutes": 819.0,
    "price_usd": 2.814e-06,
    "depth_usd": 2366.07,
    "volume_24h_usd": 139400.32,
    "turn_ratio": 58.9165,
    "price_change_24h_pct": -90.09,
    "safety_status": "known",
    "risk_level": "critical",
    "verdict": "unsafe",
    "warnings": [{ "flag": "top10_concentration", "severity": "critical", "detail": "los 10 mayores tenedores suman 97.6%" }]
  },
  "verdict": "unsafe",
  "verdict_note": "el informe de seguridad encontró algo que puede costar toda la posición; el lado de mercado es irrelevante hasta que eso se resuelva",
  "impact_at_10k": { "buy_bps": 42258.27, "sell_bps": 42264.23 }
}
```

42 258 bps son 422 %: el pool no absorbe diez mil dólares a ningún precio sensato. El veredicto
`unsafe` vino del lado de seguridad, no de la profundidad.

Los rechazos vuelven como datos, nunca como excepciones:

```json
{ "error": "invalid_number", "message": "min_depth_usd debe ser un número, y llegó lots", "field": "min_depth_usd", "value": "lots" }
{ "error": "invalid_source", "message": "source debe ser profiles, boosts o both", "value": "nope" }
{ "error": "empty_address", "message": "da una dirección de contrato o un mint de token" }
```

## Cómo se construye un veredicto

El lado de mercado es un solo campo, `verdict`, decidido en este orden:

| veredicto | cuándo |
| --- | --- |
| `no_pool` | ninguna plataforma tiene un par para este token |
| `no_liquidity_data` | el par existe, nadie publica sus reservas |
| `unsafe` | un informe de seguridad con un hallazgo `critical` o `high` — la única excepción |
| `thin` | hay pools, la profundidad total está por debajo de `min_depth_usd` |
| `funded` | la profundidad total llega al umbral o lo supera |

El lado de seguridad es un segundo campo, `safety_status`, y nunca inventa un veredicto propio:

| safety_status | significado |
| --- | --- |
| `known` | el proveedor respondió con un informe |
| `unknown` | el proveedor cubre la cadena pero no tenía nada para este contrato |
| `unsupported` | ningún proveedor cubre esta cadena — por ejemplo, un id que el registro nunca vio |
| `skipped` | la seguridad no se consultó (`with_safety: false`) |

`ready` es verdadero solo cuando se cumplen las tres: `verdict == funded`, `safety_status == known`
y `risk_level` es `clean`, `low` o `medium`. En el canal medido lo fue para **cero** tokens, y esa
es la respuesta correcta: dieciocho filas estaban fondeadas y ninguna tenía un informe en la mano.

## Medidas

Registradas el 2026-11-26 contra el canal en vivo, con un servidor nuevo por llamada para que
ninguna caché estuviera caliente.

### los dos canales, tal como llegaron

| canal | filas | leído en |
| --- | --- | --- |
| `/token-profiles/latest/v1` | 30 | 540 ms |
| `/token-boosts/latest/v1` | 30 | 180 ms |
| fusionados | 58 | 2 direcciones en ambos |

### la búsqueda de pools

| direcciones | filas de pares | con fecha de creación | con liquidez | leído en |
| --- | --- | --- | --- | --- |
| 58 | 60 | 60 | 46 | 468 ms |

Una sola petición por lotes, sesenta filas de pares. Las catorce direcciones que no devolvieron nada
son las filas `no_pool` vistas desde fuera.

### veredictos sobre todo el canal

| veredicto | tokens |
| --- | --- |
| `no_pool` | 14 |
| `no_liquidity_data` | 3 |
| `unsafe` | 0 |
| `thin` | 23 |
| `funded` | 18 |
| `ready` | 0 |

### las filas más profundas

| # | cadena | token | veredicto | edad | profundidad | liquidez | volumen 24h |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | solana | `DtcicP…pump` | funded | 51.0 d | 139.7k | 282.9k | 225.3k |
| 2 | solana | `PgFtGG…pump` | funded | 19.5 d | 111.5k | 224.2k | 1.41M |
| 3 | solana | `4kjruq…zDnz` | funded | 112.2 d | 95.8k | 263.5k | 772.7k |
| 4 | robinhood | `0x000D…3676` | funded | 31.0 d | 91.0k | 1.31M | 53.6k |
| 5 | solana | `7HgfXf…pump` | funded | 198.8 d | 89.1k | 178.4k | 29.0k |
| 6 | solana | `AaY6Xt…pump` | funded | 45 min | 45.2k | 92.0k | 1.62M |
| 7 | solana | `38M2z4…pump` | funded | 2.8 d | 44.3k | 189.8k | 2.41M |
| 8 | solana | `6C9r2g…pump` | funded | 5.2 d | 42.3k | 86.3k | 46.6k |
| 9 | robinhood | `0x6511…7828` | funded | 24.5 d | 33.7k | 90.1k | 132.7k |
| 10 | robinhood | `0xBe02…7642` | funded | 31.2 h | 31.1k | 66.3k | 473.9k |

El canal no está ordenado por nada útil: la fila 4 lleva 1,31 millones de dólares de liquidez y
53.6k de volumen, la fila 7 lleva un cuarto de esa liquidez y cuarenta veces el volumen.

### cobertura de seguridad

| cadena | estado | riesgo | qué dijo el proveedor |
| --- | --- | --- | --- |
| solana | known | clean | 3020 tenedores, mintable false, freezable false, nombre y símbolo presentes |
| robinhood | unsupported | unknown | ningún proveedor de seguridad cubre esta cadena — desconocido, no limpio |
| elysium | unsupported | unknown | ningún proveedor de seguridad cubre esta cadena — desconocido, no limpio |

Dos de los cinco ids de cadena del canal fueron `elysium` y `robinhood`; ninguno aparece entre las
24 cadenas del registro, y ambos pasaron con seguridad `unsupported`. La lista no está cerrada a
propósito: una cadena desconocida se deja pasar tal como viene.

### latencia, en frío

| llamada | ms |
| --- | --- |
| `new_tokens {}` | 974 |
| `new_tokens {"chain": "solana"}` | 762 |
| `radar_summary {}` | 938 |
| `token_report` token solana fondeado | 1163 |
| `token_report` token BSC marcado | 1096 |
| `token_report` dirección sin mercado | 841 |
| `token_report` dirección EVM pedida en solana | 1539 |
| `list_chains {"probe": true}` | 535 |
| `list_chains {"probe": false}` | 2 |
| rechazos de validación | 2–3 |

La última fila merece una explicación: una dirección EVM apuntada a la plataforma de Solana cuesta
1539 ms y vuelve con `no_pool`. Al proveedor se le pregunta igual, porque quien llama dijo
`solana`; la respuesta es `unknown`, no una cadena adivinada.

## Lo que se niega a afirmar

**Que una fila del canal sea nueva.** No puede saberlo. El canal no trae fecha de creación, así que
la edad sale de `pairCreatedAt` o el token no tiene edad — 17 de 58 en la medición.

**Que el silencio sea seguridad.** Un informe vacío, un proveedor que limita y una cadena
desconocida producen un `safety_status` distinto de `known`, y `ready` sigue en falso. El
`token_report` registrado sobre `DtcicP…` volvió con la frase «el proveedor está limitando esta
dirección, reintenta en un minuto» — el nivel gratuito tiene cuota y el servidor lo dice en lugar de
esconderlo.

**Que un marcador sea un token.** `0x0000000000000000000000000000000000000000` y su gemelo `0xeee…`
son la forma en que algunas plataformas escriben la moneda nativa, así que una consulta por ellos
resuelve a todos los pools cotizados en ETH en lugar de a un token. Ambos se rechazan en 2 ms:

```json
{ "error": "native_placeholder", "message": "0x0000000000000000000000000000000000000000 es el marcador que usan las plataformas para la moneda nativa, así que responde con todos los pools cotizados en ella y no con un token; nombra el token" }
```

**Que un número grande sea un pool profundo.** `depth_usd` usa la parte del pool cotizada en
stablecoin y marca `unpriced_pairs` cuando el resto no se puede valorar; una fila con volumen y sin
profundidad se informa como `thin` con `no_depth`, no se suaviza.

**Que una cadena desconocida esté rota.** `new_tokens {"chain": "no-such-chain"}` devuelve un canal
vacío con una nota en vez de un error, porque el canal bien puede estar usando un id que la tabla
nunca vio.

## Idiomas

Todo lo que emite el servidor — títulos y descripciones de herramientas, descripciones de
parámetros, mensajes de error, notas de veredicto, notas de flags y las frases dentro de un informe
de seguridad — existe en inglés, español y ruso. `MCP_LOCALE` elige uno; el inglés es el valor por
defecto.

El `flag` sigue siendo un identificador en todos los idiomas, solo cambia la frase:

```json
{ "flag": "top10_concentration", "severity": "critical", "detail": "top 10 holders own 97.6%" }
{ "flag": "top10_concentration", "severity": "critical", "detail": "los 10 mayores tenedores suman 97.6%" }
{ "flag": "top10_concentration", "severity": "critical", "detail": "топ-10 держателей владеют 97.6%" }
```

Los tres catálogos se comprueban por paridad de claves y de marcadores en
`_diag/check_radar_i18n.py`, y un test unitario comprueba que cada flag que las reglas pueden emitir
tiene frase en los tres idiomas — así un idioma no puede perder un mensaje en silencio.

## Pruebas

```bash
python -m pytest tests -q          # unidad, herramientas y extremo a extremo, sin live
python -m pytest tests -m live -q  # contra el canal real
```

Cuatro capas: funciones puras sobre fixtures grabados, llamadas a herramientas a través del SDK, un
subproceso real hablando JSON-RPC por stdio, y sus contrapartes en vivo marcadas `live`. Los
fixtures son respuestas grabadas, así que la batería funciona sin red y los números que contiene son
reproducibles.

## Gratis, y se agradecen las donaciones

Este servidor es gratuito: todas las herramientas se pueden llamar sin pago, sin
registro y sin clave de API. Si te ahorra tiempo o dinero, puedes enviar una
donación -- llega directamente al desarrollador, sin plataforma de por medio.

| Red | Activo | Dirección |
| --- | --- | --- |
| Base | USDC / ETH | `0x832e9e0FC60c35A07cf80846A9eD27aa7cb4F637` |
| Ethereum | ETH | `0x832e9e0FC60c35A07cf80846A9eD27aa7cb4F637` |

Nada en el código depende de las donaciones: sin telemetría, sin comprobación de
licencia, sin demo que caduque. Todo el código está bajo licencia MIT.

## Licencia

MIT. El canal es DexScreener y los informes de seguridad son de GoPlus; ambos son de solo lectura y
ninguno necesita clave.
