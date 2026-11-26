"""Every string a caller can read, in three languages, with English as the default.

The three catalogues are kept in one place so a missing translation is a test
failure rather than a silent fallback in production: ``test_unit.py`` asserts that
the key sets are identical, so a key added to ``en`` and forgotten in ``ru``
cannot ship.
"""

from __future__ import annotations

import os
from typing import Any, Iterable

__all__ = ["DEFAULT_LOCALE", "SUPPORTED_LOCALES", "Locale", "detect_locale", "MESSAGES"]

DEFAULT_LOCALE = "en"
SUPPORTED_LOCALES = ("en", "es", "ru")


def _catalogue() -> dict[str, dict[str, str]]:
    en = {
        "server.instructions": (
            "Read-only radar for newly created tokens. Reads the two public DexScreener "
            "feeds, prices every entry against its own pools, and asks GoPlus whether the "
            "contract behind it has dangerous powers. Age is always measured from the pool's "
            "creation time, never from the feed's order, because the feed lists profiles by "
            "when they were last edited and anyone can refresh an old one to sit at the top. "
            "A token with no pool, no reported liquidity or an unchecked contract is reported "
            "as such and is never called safe. Nothing here places an order, signs anything, "
            "or needs an API key."
        ),
        # -- arguments -----------------------------------------------------
        "param.chain": (
            "Restrict to one chain, for example solana, ethereum, base or bsc. Leave empty to "
            "take the whole feed, which is what a radar is for."
        ),
        "param.chain_lookup": (
            "Restrict the lookup to one chain, for example solana, ethereum, base or bsc. Leave "
            "empty to let every chain answer, which is slower but cannot miss a pool."
        ),
        "param.limit": "How many tokens to return, newest first as the feed orders them.",
        "param.min_depth_usd": (
            "Depth in dollars below which a token is reported as thin. Thin rows stay in the "
            "answer because the number itself is the finding."
        ),
        "param.max_age_minutes": (
            "Drop tokens whose first pool is older than this many minutes. Empty keeps "
            "everything and flags the old ones instead."
        ),
        "param.sample": (
            "How many of the feed's thirty entries to inspect. Each one costs a market lookup "
            "and, on a covered chain, a safety lookup."
        ),
        "param.source": (
            "profiles shows what the exchange feed was told to display, boosts shows what "
            "somebody paid to promote, both merges them and marks the overlap."
        ),
        "param.with_safety": (
            "Ask the security provider about every contract. Off by default on the listing "
            "tools, because one free-tier call per token runs into rate limits; token_report "
            "asks anyway. An unchecked token is reported as unchecked, never as clean."
        ),
        "param.address": (
            "Contract address or Solana mint of the token to inspect, exactly as it appears "
            "on chain."
        ),
        "param.probe": (
            "Fetch one feed row from the providers to prove they answer right now. Turn it off "
            "for a fast, offline chain registry."
        ),
        # -- tools ---------------------------------------------------------
        "tool.new_tokens.title": "New tokens worth looking at",
        "tool.new_tokens.description": (
            "The newest tokens the public feed is showing, priced and checked. Age comes from "
            "the pool's creation time because the feed's order is an edit time, not a birth "
            "date. Every row carries depth, 24 hour volume, turnover, the contract's safety "
            "findings and a verdict; a token whose pool exists but reports no liquidity is "
            "reported as unknown rather than dropped or shown as zero."
        ),
        "tool.token_report.title": "One token, in full",
        "tool.token_report.description": (
            "Everything the radar knows about one contract: every pool it trades in, deepest "
            "first, with age, depth, volume and the impact of a 10,000 dollar order, plus the "
            "safety findings for that chain. A contract the provider does not know comes back "
            "as unknown, which is not the same as clean."
        ),
        "tool.radar_summary.title": "What the feed really contained",
        "tool.radar_summary.description": (
            "The honest answer to whether there is anything here: how many of the feed's "
            "entries have a pool at all, how many are thinner than the threshold, how many are "
            "flagged unsafe and how many could not be checked. Counts, medians and verdict "
            "tallies, with no ranking of what to buy."
        ),
        "tool.list_chains.title": "Chains and safety coverage",
        "tool.list_chains.description": (
            "Which chains this server can name, which of them have a contract security "
            "provider behind them, and which will answer unknown because nobody checks them."
        ),
        # -- verdicts ------------------------------------------------------
        "verdict.no_pool": "no pool",
        "verdict.no_liquidity_data": "no liquidity data",
        "verdict.unsafe": "flagged unsafe",
        "verdict.thin": "thin",
        "verdict.funded": "funded",
        "note.no_pool": (
            "no pair at all: the feed touched this token but no venue has a market for it"
        ),
        "note.no_liquidity_data": (
            "pairs exist but none carries a price or a liquidity figure, so there is nothing "
            "to measure"
        ),
        "note.unsafe": (
            "the security report found something that can cost the whole position; the market "
            "side is irrelevant until that is resolved"
        ),
        "note.thin": (
            "the pool is real but too shallow for the size you asked about; a market order "
            "would move the price"
        ),
        "note.funded": (
            "the pool carries enough depth for the bar you set; check safety_status before "
            "calling it ready"
        ),
        # -- flags ---------------------------------------------------------
        "flag.no_pair": "the token has no trading pair at all",
        "flag.liquidity_not_reported": "the pool exists but the venue reports no liquidity",
        "flag.unpriced_pairs": "some pairs carry no price and were not counted",
        "flag.no_depth": "a pair exists with no usable depth",
        "flag.thin_liquidity": "depth is below the threshold",
        "flag.single_pool": "one pool only, so there is no second market to compare",
        "flag.not_stable_quoted": "quoted in a volatile token, so dollar value is a snapshot",
        "flag.promoted": "in the feed because someone paid to promote it",
        "flag.boosted": "a paid boost is attached to this token",
        "flag.safety_unknown": "the provider returned no report, which is not clean",
        "flag.safety_unsupported": "no safety provider covers this chain",
        # -- risk ----------------------------------------------------------
        "risk.critical": "critical",
        "risk.high": "high",
        "risk.medium": "medium",
        "risk.low": "low",
        "risk.info": "note",
        "risk.clean": "no findings",
        "risk.unknown": "unchecked",
        "safety.unsupported": "no provider covers this chain",
        "safety.unknown": "the provider has no report for this contract",
        # -- notes ---------------------------------------------------------
        "msg.age_note": (
            "Age is measured from the pool's creation time. The feed orders profiles by when "
            "they were last edited, so a token first traded five days ago can sit above one "
            "launched ten minutes ago."
        ),
        "msg.promoted_note": (
            "Rows marked promoted are in the feed because somebody paid for attention. A boost "
            "is an advertisement, not a measurement."
        ),
        "msg.no_liquidity_note": (
            "A pool with no reported liquidity is normal for a bonding curve and is not the "
            "same as a pool with nothing in it. The verdict says unknown, not zero."
        ),
        "msg.safety_note": (
            "Safety covers EVM and Solana contracts the provider knows. Most new tokens are "
            "unknown to it, and unknown is reported as unchecked, never as clean."
        ),
        "msg.safety_skipped": (
            "Safety was not checked in this run, so every verdict here is unchecked, not clean. "
            "Call again with with_safety true to ask the provider."
        ),
        "msg.summary": (
            "checked {checked}: {funded} funded, {ready} ready, {thin} below {min_depth}, "
            "{without_pool} without a pool, {unsafe} flagged unsafe; safety known for {known}, "
            "unchecked for {unknown}, skipped for {skipped}"
        ),
        "msg.empty_feed": "the feed returned no usable row this time",
        "msg.chain_passthrough": (
            "chain '{chain}' is not in the built-in table and was used as given, so its safety "
            "coverage is unknown"
        ),
        "msg.chain_note": (
            "The feed also uses chain ids this table has never seen; they are passed through and "
            "reported as given, with safety unsupported unless the provider knows them."
        ),
        # -- errors --------------------------------------------------------
        "err.empty_address": "give a contract address or a token mint",
        "err.unknown_chain": "unknown chain, try one of: {available}",
        "err.invalid_limit": "limit must be a whole number between 1 and {maximum}",
        "err.invalid_sample": "sample must be a whole number between 1 and {maximum}",
        "err.invalid_number": "{field} must be a number, got {value}",
        "err.invalid_source": "source must be profiles, boosts or both",
        "err.invalid_flag": "{field} must be true or false, got {value}",
        "err.invalid_minutes": "max_age_minutes must be a positive number of minutes, got {value}",
        "err.invalid_min_depth": "min_depth_usd must be zero or a positive number of dollars, got {value}",
        "err.invalid_address": "that does not look like a contract address or a token mint",
        "err.native_placeholder": (
            "{address} is the placeholder venues use for the native coin, so it answers with "
            "every pool quoted in it rather than with one token; name the token instead"
        ),
        "err.address_too_long": "an address longer than {maximum} characters cannot be a contract",
        "err.invalid_chain": "chain must be a chain id such as solana or ethereum",
        "err.upstream_unavailable": "the upstream provider did not answer: {detail}",
        "err.no_feed": "the public feed answered but every row was unusable",
        "err.internal": "internal error while building the answer: {detail}",
    }

    es = {
        "server.instructions": (
            "Radar de solo lectura para tokens recién creados. Lee los dos canales públicos de "
            "DexScreener, valora cada entrada con sus propios pools y pregunta a GoPlus si el "
            "contrato tiene poderes peligrosos. La edad se mide siempre por la creación del "
            "pool, nunca por el orden del canal, porque el canal ordena los perfiles por su "
            "última edición y cualquiera puede refrescar uno viejo para quedar arriba. Un token "
            "sin pool, sin liquidez reportada o con contrato no comprobado se informa como tal "
            "y nunca se llama seguro. Aquí nada ejecuta órdenes ni firma, y no hace falta clave."
        ),
        "param.chain": (
            "Restringir a una cadena, por ejemplo solana, ethereum, base o bsc. Vacío toma todo "
            "el canal, que es para lo que sirve un radar."
        ),
        "param.chain_lookup": (
            "Restringir la consulta a una cadena, por ejemplo solana, ethereum, base o bsc. Vacío "
            "deja que responda cualquier cadena: más lento, pero ningún pool se escapa."
        ),
        "param.limit": "Cuántos tokens devolver, en el orden del canal.",
        "param.min_depth_usd": (
            "Profundidad en dólares por debajo de la cual un token se informa como fino. Las "
            "filas finas se quedan porque el número es el hallazgo."
        ),
        "param.max_age_minutes": (
            "Descartar tokens cuyo primer pool sea más antiguo que estos minutos. Vacío lo "
            "mantiene todo y marca los antiguos."
        ),
        "param.sample": (
            "Cuántas de las treinta entradas del canal inspeccionar. Cada una cuesta una "
            "consulta de mercado y, en una cadena cubierta, una de seguridad."
        ),
        "param.source": (
            "profiles muestra lo que el canal fue instruido a enseñar, boosts lo que alguien "
            "pagó por promocionar, both los une y marca el solapamiento."
        ),
        "param.with_safety": (
            "Preguntar al proveedor de seguridad por cada contrato. Desactivado por defecto en "
            "las herramientas de listado, porque una llamada por token agota el límite gratuito; "
            "token_report pregunta igualmente. Un token sin comprobar se informa como sin "
            "comprobar, nunca como limpio."
        ),
        "param.address": (
            "Dirección del contrato o mint de Solana del token a inspeccionar, tal como "
            "aparece en la cadena."
        ),
        "param.probe": (
            "Pedir una fila a los proveedores para demostrar que responden ahora. Desactívelo "
            "para un registro de cadenas rápido y sin red."
        ),
        "tool.new_tokens.title": "Tokens nuevos que merecen una mirada",
        "tool.new_tokens.description": (
            "Los tokens más recientes que muestra el canal público, valorados y comprobados. La "
            "edad sale de la creación del pool porque el orden del canal es una hora de "
            "edición, no una fecha de nacimiento. Cada fila lleva profundidad, volumen de 24 "
            "horas, rotación, los hallazgos de seguridad del contrato y un veredicto; un token "
            "cuyo pool existe pero no reporta liquidez se informa como desconocido, no se "
            "descarta ni se muestra como cero."
        ),
        "tool.token_report.title": "Un token, completo",
        "tool.token_report.description": (
            "Todo lo que el radar sabe de un contrato: cada pool en el que opera, del más "
            "profundo al menos, con edad, profundidad, volumen e impacto de una orden de 10.000 "
            "dólares, más los hallazgos de seguridad de esa cadena. Un contrato que el "
            "proveedor no conoce vuelve como desconocido, que no es lo mismo que limpio."
        ),
        "tool.radar_summary.title": "Qué contenía realmente el canal",
        "tool.radar_summary.description": (
            "La respuesta honesta a si aquí hay algo: cuántas entradas del canal tienen pool, "
            "cuántas son más finas que el umbral, cuántas están marcadas como inseguras y "
            "cuántas no se pudieron comprobar. Recuentos, medianas y veredictos, sin ranking de "
            "qué comprar."
        ),
        "tool.list_chains.title": "Cadenas y cobertura de seguridad",
        "tool.list_chains.description": (
            "Qué cadenas puede nombrar este servidor, cuáles tienen un proveedor de seguridad "
            "de contratos detrás y cuáles responderán desconocido porque nadie las comprueba."
        ),
        "verdict.no_pool": "sin pool",
        "verdict.no_liquidity_data": "sin datos de liquidez",
        "verdict.unsafe": "marcado inseguro",
        "verdict.thin": "fino",
        "verdict.funded": "con fondos",
        "note.no_pool": (
            "no hay ningún par: el feed tocó este token pero ninguna plataforma tiene mercado "
            "para él"
        ),
        "note.no_liquidity_data": (
            "hay pares pero ninguno trae precio ni cifra de liquidez, así que no hay nada que "
            "medir"
        ),
        "note.unsafe": (
            "el informe de seguridad encontró algo que puede costar toda la posición; el lado "
            "de mercado es irrelevante hasta resolverlo"
        ),
        "note.thin": (
            "el pool existe pero es demasiado poco profundo para el tamaño consultado; una "
            "orden a mercado movería el precio"
        ),
        "note.funded": (
            "el pool tiene profundidad suficiente para el umbral elegido; revise safety_status "
            "antes de llamarlo listo"
        ),
        "flag.no_pair": "el token no tiene ningún par de negociación",
        "flag.liquidity_not_reported": "el pool existe pero el sitio no reporta liquidez",
        "flag.unpriced_pairs": "algunos pares no traen precio y no se contaron",
        "flag.no_depth": "hay un par sin profundidad utilizable",
        "flag.thin_liquidity": "la profundidad está por debajo del umbral",
        "flag.single_pool": "un solo pool, así que no hay segundo mercado que comparar",
        "flag.not_stable_quoted": "cotiza en un token volátil, el valor en dólares es una foto",
        "flag.promoted": "está en el canal porque alguien pagó por promocionarlo",
        "flag.boosted": "el token lleva un impulso pagado",
        "flag.safety_unknown": "el proveedor no devolvió informe, que no es limpio",
        "flag.safety_unsupported": "ningún proveedor de seguridad cubre esta cadena",
        "risk.critical": "crítico",
        "risk.high": "alto",
        "risk.medium": "medio",
        "risk.low": "bajo",
        "risk.info": "nota",
        "risk.clean": "sin hallazgos",
        "risk.unknown": "sin comprobar",
        "safety.unsupported": "ningún proveedor cubre esta cadena",
        "safety.unknown": "el proveedor no tiene informe para este contrato",
        "msg.age_note": (
            "La edad se mide desde la creación del pool. El canal ordena los perfiles por su "
            "última edición, así que un token que empezó a operar hace cinco días puede quedar "
            "por encima de uno lanzado hace diez minutos."
        ),
        "msg.promoted_note": (
            "Las filas marcadas como promocionadas están en el canal porque alguien pagó por "
            "atención. Un impulso es publicidad, no una medición."
        ),
        "msg.no_liquidity_note": (
            "Un pool sin liquidez reportada es normal en una curva de emisión y no es lo mismo "
            "que un pool vacío. El veredicto dice desconocido, no cero."
        ),
        "msg.safety_note": (
            "La seguridad cubre contratos EVM y de Solana que el proveedor conoce. La mayoría "
            "de los tokens nuevos le son desconocidos, y desconocido se informa como sin "
            "comprobar, nunca como limpio."
        ),
        "msg.safety_skipped": (
            "La seguridad no se comprobó en esta ejecución, así que cada veredicto aquí está "
            "sin comprobar, no limpio. Vuelva a llamar con with_safety en true para preguntar "
            "al proveedor."
        ),
        "msg.summary": (
            "comprobados {checked}: {funded} con fondos, {ready} listos, {thin} por debajo de "
            "{min_depth}, {without_pool} sin pool, {unsafe} marcados inseguros; seguridad "
            "conocida para {known}, sin comprobar para {unknown}, omitida para {skipped}"
        ),
        "msg.empty_feed": "el canal no devolvió ninguna fila utilizable esta vez",
        "msg.chain_passthrough": (
            "la cadena '{chain}' no está en la tabla integrada y se usó tal cual, así que su "
            "cobertura de seguridad es desconocida"
        ),
        "msg.chain_note": (
            "El feed usa además identificadores de cadena que esta tabla no conoce; se pasan tal "
            "cual y se informan como vienen, con seguridad no soportada salvo que el proveedor "
            "las conozca."
        ),
        "err.empty_address": "indique una dirección de contrato o un mint del token",
        "err.unknown_chain": "cadena desconocida, pruebe una de: {available}",
        "err.invalid_limit": "limit debe ser un entero entre 1 y {maximum}",
        "err.invalid_sample": "sample debe ser un entero entre 1 y {maximum}",
        "err.invalid_number": "{field} debe ser un número, se recibió {value}",
        "err.invalid_source": "source debe ser profiles, boosts o both",
        "err.invalid_flag": "{field} debe ser true o false, se recibió {value}",
        "err.invalid_minutes": "max_age_minutes debe ser un número positivo de minutos, se recibió {value}",
        "err.invalid_min_depth": "min_depth_usd debe ser cero o un número positivo de dólares, se recibió {value}",
        "err.invalid_address": "eso no parece una dirección de contrato ni un mint de token",
        "err.native_placeholder": (
            "{address} es el marcador que las plataformas usan para la moneda nativa, así que "
            "responde con todos los pools cotizados en ella y no con un token; nombre el token"
        ),
        "err.address_too_long": "una dirección de más de {maximum} caracteres no puede ser un contrato",
        "err.invalid_chain": "chain debe ser un identificador como solana o ethereum",
        "err.upstream_unavailable": "el proveedor no respondió: {detail}",
        "err.no_feed": "el canal público respondió pero ninguna fila era utilizable",
        "err.internal": "error interno al construir la respuesta: {detail}",
    }

    ru = {
        "server.instructions": (
            "Радар только для чтения по только что созданным токенам. Читает две публичные "
            "ленты DexScreener, оценивает каждую запись по её собственным пулам и спрашивает "
            "GoPlus, есть ли у контракта опасные полномочия. Возраст всегда считается по "
            "времени создания пула, а не по позиции в ленте: лента сортирует профили по "
            "времени правки, и любой может обновить старый профиль, чтобы оказаться сверху. "
            "Токен без пула, без отчётной ликвидности или с непроверенным контрактом так и "
            "сообщается и никогда не называется безопасным. Здесь ничего не выставляет "
            "ордера, не подписывает и не требует ключа."
        ),
        "param.chain": (
            "Ограничить одной сетью, например solana, ethereum, base или bsc. Пусто — вся "
            "лента, ради чего радар и нужен."
        ),
        "param.chain_lookup": (
            "Ограничить поиск одной сетью, например solana, ethereum, base или bsc. Пусто — "
            "отвечают все сети: медленнее, зато ни один пул не теряется."
        ),
        "param.limit": "Сколько токенов вернуть, в порядке ленты.",
        "param.min_depth_usd": (
            "Глубина в долларах, ниже которой токен помечается как тонкий. Тонкие строки "
            "остаются в ответе, потому что само число и есть находка."
        ),
        "param.max_age_minutes": (
            "Отбросить токены, чей первый пул старше указанного числа минут. Пусто — "
            "оставить всё и пометить старые."
        ),
        "param.sample": (
            "Сколько из тридцати записей ленты проверить. Каждая стоит запроса к рынку и, в "
            "поддерживаемой сети, запроса к безопасности."
        ),
        "param.source": (
            "profiles показывает то, что ленте велено отображать, boosts — то, за что "
            "заплатили продвижением, both объединяет и помечает пересечение."
        ),
        "param.with_safety": (
            "Спрашивать провайдера безопасности по каждому контракту. По умолчанию выключено в "
            "списках: один запрос на токен упирается в лимит бесплатного тарифа; token_report "
            "спрашивает всё равно. Непроверенный токен так и помечается — «не проверен», а не "
            "«чисто»."
        ),
        "param.address": (
            "Адрес контракта или mint в Solana для проверки, ровно как он записан в сети."
        ),
        "param.probe": (
            "Запросить одну строку у провайдеров, чтобы доказать, что они отвечают сейчас. "
            "Выключите для быстрого реестра сетей без сети."
        ),
        "tool.new_tokens.title": "Новые токены, на которые стоит посмотреть",
        "tool.new_tokens.description": (
            "Самые свежие токены публичной ленты, оценённые и проверенные. Возраст берётся по "
            "времени создания пула, потому что порядок ленты — это время правки, а не дата "
            "рождения. В каждой строке глубина, объём за 24 часа, оборачиваемость, находки по "
            "безопасности контракта и вердикт; токен, у которого пул есть, а ликвидность не "
            "отчётна, сообщается как неизвестный, а не отбрасывается и не показывается нулём."
        ),
        "tool.token_report.title": "Один токен целиком",
        "tool.token_report.description": (
            "Всё, что радар знает о контракте: каждый его пул, от самого глубокого, с "
            "возрастом, глубиной, объёмом и влиянием ордера на 10 000 долларов, плюс находки "
            "по безопасности для этой сети. Контракт, которого провайдер не знает, "
            "возвращается как неизвестный, и это не то же самое, что чистый."
        ),
        "tool.radar_summary.title": "Что на самом деле содержала лента",
        "tool.radar_summary.description": (
            "Честный ответ на вопрос, есть ли здесь что-то: сколько записей ленты вообще "
            "имеют пул, сколько тоньше порога, сколько помечены как небезопасные и сколько "
            "проверить не удалось. Счётчики, медианы и разбивка по вердиктам, без рейтинга "
            "того, что покупать."
        ),
        "tool.list_chains.title": "Сети и покрытие безопасностью",
        "tool.list_chains.description": (
            "Какие сети этот сервер умеет называть, за какими из них стоит провайдер "
            "безопасности контрактов и какие ответят «неизвестно», потому что их никто не "
            "проверяет."
        ),
        "verdict.no_pool": "нет пула",
        "verdict.no_liquidity_data": "нет данных о ликвидности",
        "verdict.unsafe": "помечен небезопасным",
        "verdict.thin": "тонкий",
        "verdict.funded": "с глубиной",
        "note.no_pool": (
            "пары нет вообще: лента задела токен, но ни одна площадка не держит по нему рынок"
        ),
        "note.no_liquidity_data": (
            "пары есть, но ни одна не отдаёт ни цену, ни ликвидность — измерять нечего"
        ),
        "note.unsafe": (
            "проверка безопасности нашла то, что может стоить всей позиции; рыночная сторона "
            "не важна, пока это не снято"
        ),
        "note.thin": (
            "пул настоящий, но слишком мелкий для запрошенного размера; рыночный ордер сдвинет "
            "цену"
        ),
        "note.funded": (
            "глубины пула хватает для выбранной планки; проверьте safety_status, прежде чем "
            "считать токен готовым"
        ),
        "flag.no_pair": "у токена вообще нет торговой пары",
        "flag.liquidity_not_reported": "пул есть, но площадка не сообщает ликвидность",
        "flag.unpriced_pairs": "часть пар без цены и не учтена",
        "flag.no_depth": "пара есть, но пригодной глубины нет",
        "flag.thin_liquidity": "глубина ниже порога",
        "flag.single_pool": "всего один пул, второго рынка для сравнения нет",
        "flag.not_stable_quoted": "котируется в волатильном токене, долларовая оценка — снимок",
        "flag.promoted": "в ленте потому, что кто-то заплатил за продвижение",
        "flag.boosted": "к токену привязан платный буст",
        "flag.safety_unknown": "провайдер не вернул отчёт, а это не «чисто»",
        "flag.safety_unsupported": "ни один провайдер безопасности не покрывает эту сеть",
        "risk.critical": "критично",
        "risk.high": "высоко",
        "risk.medium": "средне",
        "risk.low": "низко",
        "risk.info": "заметка",
        "risk.clean": "находок нет",
        "risk.unknown": "не проверен",
        "safety.unsupported": "ни один провайдер не покрывает эту сеть",
        "safety.unknown": "у провайдера нет отчёта по этому контракту",
        "msg.age_note": (
            "Возраст считается от создания пула. Лента сортирует профили по времени правки, "
            "поэтому токен, торгующийся пятый день, может стоять выше запущенного десять "
            "минут назад."
        ),
        "msg.promoted_note": (
            "Строки с меткой «продвигается» попали в ленту потому, что кто-то заплатил за "
            "внимание. Буст — это реклама, а не измерение."
        ),
        "msg.no_liquidity_note": (
            "Пул без отчётной ликвидности — норма для кривой связывания, и это не то же "
            "самое, что пустой пул. Вердикт говорит «неизвестно», а не «ноль»."
        ),
        "msg.safety_note": (
            "Безопасность покрывает контракты EVM и Solana, которые провайдер знает. "
            "Большинство новых токенов ему неизвестны, и неизвестность сообщается как "
            "«не проверен», никогда как «чисто»."
        ),
        "msg.safety_skipped": (
            "Безопасность в этом запуске не проверялась, поэтому каждый вердикт здесь — «не "
            "проверен», а не «чисто». Повторите вызов с with_safety true, чтобы спросить "
            "провайдера."
        ),
        "msg.summary": (
            "проверено {checked}: {funded} с глубиной, {ready} готовых, {thin} ниже {min_depth}, "
            "{without_pool} без пула, {unsafe} помечены небезопасными; безопасность известна "
            "для {known}, не проверена для {unknown}, пропущена для {skipped}"
        ),
        "msg.empty_feed": "лента на этот раз не вернула ни одной пригодной строки",
        "msg.chain_passthrough": (
            "сеть '{chain}' отсутствует во встроенной таблице и использована как есть, "
            "поэтому её покрытие безопасностью неизвестно"
        ),
        "msg.chain_note": (
            "В ленте встречаются и идентификаторы сетей, которых нет в этой таблице: они "
            "передаются как есть и так и показываются, а безопасность по ним не поддерживается, "
            "если провайдер их не знает."
        ),
        "err.empty_address": "укажите адрес контракта или mint токена",
        "err.unknown_chain": "неизвестная сеть, попробуйте одну из: {available}",
        "err.invalid_limit": "limit должен быть целым числом от 1 до {maximum}",
        "err.invalid_sample": "sample должен быть целым числом от 1 до {maximum}",
        "err.invalid_number": "{field} должен быть числом, получено {value}",
        "err.invalid_source": "source должен быть profiles, boosts или both",
        "err.invalid_flag": "{field} должен быть true или false, получено {value}",
        "err.invalid_minutes": "max_age_minutes должен быть положительным числом минут, получено {value}",
        "err.invalid_min_depth": "min_depth_usd должен быть нулём или положительным числом долларов, получено {value}",
        "err.invalid_address": "это не похоже на адрес контракта или mint токена",
        "err.native_placeholder": (
            "{address} — это служебный адрес нативной монеты: по нему площадка отдаёт все пулы, "
            "котированные в ней, а не один токен; укажите сам токен"
        ),
        "err.address_too_long": "адрес длиннее {maximum} символов не может быть контрактом",
        "err.invalid_chain": "chain должен быть идентификатором сети, например solana или ethereum",
        "err.upstream_unavailable": "провайдер не ответил: {detail}",
        "err.no_feed": "публичная лента ответила, но ни одна строка не пригодна",
        "err.internal": "внутренняя ошибка при сборке ответа: {detail}",
    }

    return {"en": en, "es": es, "ru": ru}


# --------------------------------------------------------------------------- #
# The prose inside a safety report
#
# Findings and refusal reasons are sentences, not data, so they are translated
# too: the `flag` stays the stable identifier, the `detail` is what a human reads.
# --------------------------------------------------------------------------- #

_FINDINGS: dict[str, dict[str, str]] = {
    "en": {
        "finding.is_honeypot": "the contract cannot be sold",
        "finding.cannot_sell_all": "the contract cannot sell its whole balance",
        "finding.cannot_buy": "the contract cannot be bought",
        "finding.hidden_owner": "ownership can be taken back through a hidden owner",
        "finding.can_take_back_ownership": "the owner can reclaim ownership after renouncing",
        "finding.selfdestruct": "the contract can delete itself",
        "finding.transfer_pausable": "transfers can be paused for everyone",
        "finding.personal_slippage_modifiable": "the owner can raise the tax on one holder",
        "finding.is_blacklisted": "the contract can blacklist a holder",
        "finding.external_call": "transfers call code outside the contract",
        "finding.is_proxy": "the logic can be replaced behind a proxy",
        "finding.slippage_modifiable": "the tax can be changed after launch",
        "finding.trading_cooldown": "the contract enforces a cooldown between trades",
        "finding.is_airdrop_scam": "the contract has been used for an airdrop scam",
        "finding.is_open_source": "the source is not verified",
        "finding.buy_tax": "{value}% tax on every buy",
        "finding.sell_tax": "{value}% tax on every sell",
        "finding.top10_concentration": "top 10 holders own {share}%",
        "finding.owner_share": "the owner holds {share}%",
        "finding.creator_share": "the creator holds {share}%",
        "finding.trust_list": "listed on the provider's trust list",
        "finding.non_transferable": "the mint cannot be transferred at all",
        "finding.balance_mutable_authority": "an authority can rewrite any balance",
        "finding.freezable": "an authority can freeze any holder",
        "finding.mintable": "an authority can mint unlimited supply",
        "finding.closable": "the mint account can be closed",
        "finding.metadata_mutable": "the name and logo can still be changed",
        "finding.transfer_hook": "transfers run an arbitrary on-chain program",
        "finding.transfer_fee": "{value}% fee on every transfer",
        "safety.reason.no_provider": "no safety provider covers this chain",
        "safety.reason.unknown_chain": "the provider does not know this chain",
        "safety.reason.rate_limited": "the provider is rate limiting this address, try again in a minute",
        "safety.reason.no_answer": "the provider did not answer ({code})",
        "safety.reason.no_report": "the provider returns no report for this contract",
    },
    "es": {
        "finding.is_honeypot": "el contrato no se puede vender",
        "finding.cannot_sell_all": "el contrato no puede vender todo su saldo",
        "finding.cannot_buy": "el contrato no se puede comprar",
        "finding.hidden_owner": "la propiedad se puede recuperar mediante un propietario oculto",
        "finding.can_take_back_ownership": "el propietario puede recuperar la propiedad tras renunciar",
        "finding.selfdestruct": "el contrato puede borrarse a sí mismo",
        "finding.transfer_pausable": "las transferencias se pueden pausar para todos",
        "finding.personal_slippage_modifiable": "el propietario puede subir el impuesto a un solo tenedor",
        "finding.is_blacklisted": "el contrato puede vetar a un tenedor",
        "finding.external_call": "las transferencias llaman a código externo al contrato",
        "finding.is_proxy": "la lógica se puede sustituir detrás de un proxy",
        "finding.slippage_modifiable": "el impuesto se puede cambiar tras el lanzamiento",
        "finding.trading_cooldown": "el contrato impone una espera entre operaciones",
        "finding.is_airdrop_scam": "el contrato se ha usado para un airdrop scam",
        "finding.is_open_source": "el código no está verificado",
        "finding.buy_tax": "{value}% de impuesto en cada compra",
        "finding.sell_tax": "{value}% de impuesto en cada venta",
        "finding.top10_concentration": "los 10 mayores tenedores suman {share}%",
        "finding.owner_share": "el propietario tiene {share}%",
        "finding.creator_share": "el creador tiene {share}%",
        "finding.trust_list": "aparece en la lista de confianza del proveedor",
        "finding.non_transferable": "el mint no se puede transferir en absoluto",
        "finding.balance_mutable_authority": "una autoridad puede reescribir cualquier saldo",
        "finding.freezable": "una autoridad puede congelar a cualquier tenedor",
        "finding.mintable": "una autoridad puede acuñar suministro sin límite",
        "finding.closable": "la cuenta del mint se puede cerrar",
        "finding.metadata_mutable": "el nombre y el logo se pueden cambiar todavía",
        "finding.transfer_hook": "las transferencias ejecutan un programa arbitrario de la cadena",
        "finding.transfer_fee": "{value}% de comisión en cada transferencia",
        "safety.reason.no_provider": "ningún proveedor de seguridad cubre esta cadena",
        "safety.reason.unknown_chain": "el proveedor no conoce esta cadena",
        "safety.reason.rate_limited": "el proveedor está limitando esta dirección, reintenta en un minuto",
        "safety.reason.no_answer": "el proveedor no respondió ({code})",
        "safety.reason.no_report": "el proveedor no tiene informe para este contrato",
    },
    "ru": {
        "finding.is_honeypot": "контракт нельзя продать",
        "finding.cannot_sell_all": "контракт не может продать весь баланс",
        "finding.cannot_buy": "контракт нельзя купить",
        "finding.hidden_owner": "владение можно вернуть через скрытого владельца",
        "finding.can_take_back_ownership": "владелец может вернуть себе контракт после отказа",
        "finding.selfdestruct": "контракт может удалить себя",
        "finding.transfer_pausable": "переводы можно остановить для всех",
        "finding.personal_slippage_modifiable": "владелец может поднять налог одному держателю",
        "finding.is_blacklisted": "контракт может внести держателя в чёрный список",
        "finding.external_call": "при переводах вызывается код вне контракта",
        "finding.is_proxy": "логику можно подменить через прокси",
        "finding.slippage_modifiable": "налог можно изменить после запуска",
        "finding.trading_cooldown": "контракт требует паузу между сделками",
        "finding.is_airdrop_scam": "контракт использовался в airdrop-скаме",
        "finding.is_open_source": "исходный код не подтверждён",
        "finding.buy_tax": "{value}% налога на покупку",
        "finding.sell_tax": "{value}% налога на продажу",
        "finding.top10_concentration": "топ-10 держателей владеют {share}%",
        "finding.owner_share": "владелец держит {share}%",
        "finding.creator_share": "создатель держит {share}%",
        "finding.trust_list": "есть в списке доверия провайдера",
        "finding.non_transferable": "mint вообще нельзя перевести",
        "finding.balance_mutable_authority": "одна сторона может переписать любой баланс",
        "finding.freezable": "одна сторона может заморозить любого держателя",
        "finding.mintable": "одна сторона может выпускать токены без ограничений",
        "finding.closable": "счёт mint можно закрыть",
        "finding.metadata_mutable": "имя и логотип всё ещё можно изменить",
        "finding.transfer_hook": "при переводах запускается произвольная программа сети",
        "finding.transfer_fee": "{value}% комиссии при каждом переводе",
        "safety.reason.no_provider": "безопасность этой сети не покрыта ни одним провайдером",
        "safety.reason.unknown_chain": "провайдер не знает эту сеть",
        "safety.reason.rate_limited": "провайдер ограничивает запросы по этому адресу, повторите через минуту",
        "safety.reason.no_answer": "провайдер не ответил ({code})",
        "safety.reason.no_report": "у провайдера нет отчёта по этому контракту",
    },
}

MESSAGES: dict[str, dict[str, str]] = _catalogue()
for _code, _extra in _FINDINGS.items():
    MESSAGES[_code].update(_extra)


def detect_locale(candidates: Iterable[Any] | Any | None = None) -> str:
    """Pick the first supported locale among the candidates, else English.

    A bare string is one candidate, not a sequence of characters.
    """
    if candidates is None:
        candidates = [os.getenv("MCP_LOCALE")]
    elif isinstance(candidates, (str, bytes)):
        candidates = [candidates]
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        text = candidate.strip().lower().replace("_", "-")
        if not text:
            continue
        base = text.split("-")[0]
        if base in SUPPORTED_LOCALES:
            return base
    return DEFAULT_LOCALE


class Locale:
    """A resolved locale with a lookup that cannot fail."""

    def __init__(self, code: str | None = None) -> None:
        self.code = detect_locale(code)
        self._table = MESSAGES[self.code]
        self._fallback = MESSAGES[DEFAULT_LOCALE]

    def t(self, key: str, **kwargs: Any) -> str:
        template = self._table.get(key)
        if template is None:
            template = self._fallback.get(key, key)
        if not kwargs:
            return template
        try:
            return template.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            # A template that lost a placeholder must not take the tool down with it.
            return template
