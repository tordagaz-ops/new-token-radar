# new-token-radar

A radar for tokens nobody has priced yet. It reads the two exchange feeds that list freshly
announced tokens, merges them, probes every contract for its first pool, and judges each row on
**two separate axes**: is there money in the pool, and does the security provider actually cover
this chain. A token that was never checked is reported as unchecked — never as clean.

**Documentation:** [English](README.md) · [Español](README.es.md) · [Русский](README.ru.md)

```
  /token-profiles/latest/v1  (30 rows)  ┐
                                        ├── merge by (chain, address) ── 58 unique ──┐
  /token-boosts/latest/v1    (30 rows)  ┘                                          │
                                          /latest/dex/tokens/{a,b,…}  60 pair rows ─┤
                                                                                    │
                        ┌───────────────────────────────────────────────────────────┤
                        ▼                                                           ▼
        market side: depth, liquidity, volume                    safety side: GoPlus
        ── no_pool, no_liquidity_data, thin, funded              ── known, unknown,
           against a 10 000 USD bar                                  unsupported, skipped
                        └───────────────────────┬───────────────────────────────────┘
                                                ▼
                    ready = funded AND safety known AND risk not high
```

## The problem this server exists for

Two things go wrong when an agent tries to answer "is this new token worth looking at".

**The feed is an edit, not a creation.** `/token-profiles/latest/v1` returns thirty rows in the
order they were *edited*, with no creation date in them at all. A token that went live four months
ago and changed its description this morning arrives at the top of the list, indistinguishable from
one minted five minutes ago. The only honest age is `pairCreatedAt` from the pool itself, so this
server fetches pools and takes the age from there: on the measured feed, 60 of 60 pair rows carried
a creation time, and 41 of 58 tokens could be dated.

**"Liquid" and "safe" are two questions with two different answers.** A token can hold 139 749 USD
of depth in a pool quoted in a stablecoin and still have no security report, because the provider
has never heard of it. Collapsing that into one verdict makes an unexamined token look approved.
Here the market side and the safety side are separate fields, and `ready` is the only place they
are allowed to meet.

## The four tools

| tool | the question it answers | reads |
| --- | --- | --- |
| `new_tokens` | what is in the feed right now, and what is under it | both feeds, then pools for up to 30 addresses |
| `token_report` | everything about one contract: pools, depth, age, safety, impact | one address, every chain unless told otherwise |
| `radar_summary` | the shape of the feed, without the rows | both feeds, pools for the sample |
| `list_chains` | which chains the registry knows and which have a security source | the built-in table, optionally one live feed |

Parameters, with the defaults that matter:

| tool | parameter | default | notes |
| --- | --- | --- | --- |
| `new_tokens` | `source` | `profiles` | `profiles`, `boosts`, or `both` |
| | `chain` | all | `solana`, `ethereum`, `base`, `bsc`, … |
| | `limit` | `10` | 1–30 |
| | `max_age_minutes` | all | drops rows older than this |
| | `min_depth_usd` | `10000` | the bar that separates `thin` from `funded` |
| | `with_safety` | `false` | off by default: the free tier is metered |
| `token_report` | `address` | required | contract address or Solana mint |
| | `chain` | all | restrict the lookup to one chain |
| | `with_safety` | `true` | on by default here: one address, one call |
| `radar_summary` | `sample` | `20` | how many rows to inspect |
| | `min_depth_usd` | `10000` | same bar as above |
| `list_chains` | `probe` | `true` | read the live feed to see which chains it is using |

## Install

```bash
pip install mcp-new-token-radar
```

or from the repository:

```bash
git clone https://github.com/tordagaz-ops/new-token-radar
cd new-token-radar
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
```

Python 3.10 or newer. No API key, no account, no wallet.

## Run

Claude Desktop:

```json
{
  "mcpServers": {
    "new-token-radar": {
      "command": "python",
      "args": ["-m", "mcp_new_token_radar"],
      "env": { "MCP_LOCALE": "en" }
    }
  }
}
```

Smithery uses the same entry point through `smithery.yaml`. Docker:

```bash
docker build -t new-token-radar .
docker run -i --rm new-token-radar
```

`MCP_LOCALE` takes `en`, `es` or `ru` and changes the language of tool titles, descriptions and
every message, including the ones inside payloads. Defaults to `en`.


## Deploy to Render (free)

The repository ships a `render.yaml` Blueprint, so the server runs on a public
HTTPS URL with no API key, no card and no Docker step.

1. Open the Render dashboard and press **New -> Blueprint**
   (<https://dashboard.render.com/blueprints>).
2. Connect GitHub and give Render access to this repository.
3. Select the repository and press **Apply**. Render reads `render.yaml`:
   build `pip install .`, start `python -m mcp_new_token_radar`, health check `/health`.
4. When the first build finishes (2-4 minutes), open the URL Render shows:
   `https://new-token-radar.onrender.com`.

That page is the human view of the server: it lists every tool. The MCP endpoint is
`https://new-token-radar.onrender.com/mcp` (Streamable HTTP), so a client entry looks like:

```json
{"mcpServers": {"new-token-radar": {"url": "https://new-token-radar.onrender.com/mcp"}}}
```

`curl https://new-token-radar.onrender.com/health` answers with the tool count, which is the
quickest way to prove the deployment is alive.

Free-plan notes: the instance sleeps after 15 minutes without traffic, so the next
request takes about 50 seconds; 512 MB is enough for this server. If you rename the
service or attach a domain, also update `MCP_PUBLIC_HOST` in `render.yaml`, or the
Host check answers `421`.

## Calling it

`new_tokens` with no arguments reads the feed and returns ten rows. The summary line is the part
an agent reads first:

```json
{
  "summary_line": "checked 10: 1 funded, 0 ready, 7 below 10.00k, 2 without a pool, 0 flagged unsafe; safety known for 0, unchecked for 0, skipped for 10",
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

`safety ... skipped for 10` is the honest reading: safety was not asked for. It is not a claim that
ten tokens are safe.

A row looks like this — note `depth_usd: 0.0` with a real `volume_24h_usd`, which is exactly the
case the flags exist for:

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

`token_report` on a funded token, with the impact of a 10 000 USD order:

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
  "verdict_note": "the pool carries enough depth for the bar you set; check safety_status before calling it ready",
  "flag_notes": ["the provider returned no report, which is not clean"],
  "impact_at_10k": { "buy_bps": 715.57, "sell_bps": 698.55 }
}
```

715 bps is 7.16 %: the pool absorbs ten thousand dollars and the price moves seven percent. The
same call on a flagged BSC token returns the other kind of answer:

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
    "warnings": [{ "flag": "top10_concentration", "severity": "critical", "detail": "top 10 holders own 97.6%" }]
  },
  "verdict": "unsafe",
  "verdict_note": "the security report found something that can cost the whole position; the market side is irrelevant until that is resolved",
  "impact_at_10k": { "buy_bps": 42258.27, "sell_bps": 42264.23 }
}
```

42 258 bps is 422 %: the pool cannot absorb ten thousand dollars at any sensible price. The
`unsafe` verdict came from the safety side, not from the depth.

Rejections are returned as data, never as exceptions:

```json
{ "error": "invalid_number", "message": "min_depth_usd must be a number, got lots", "field": "min_depth_usd", "value": "lots" }
{ "error": "invalid_source", "message": "source must be profiles, boosts or both", "value": "nope" }
{ "error": "empty_address", "message": "give a contract address or a token mint" }
```

## How a verdict is built

The market side is one field, `verdict`, decided in this order:

| verdict | when |
| --- | --- |
| `no_pool` | no venue has a pair for this token at all |
| `no_liquidity_data` | a pair exists, nobody publishes its reserves |
| `unsafe` | a security report with a `critical` or `high` finding — the one override |
| `thin` | pools exist, total depth is under `min_depth_usd` |
| `funded` | total depth is at or above the bar |

The safety side is a second field, `safety_status`, and it never invents a verdict of its own:

| safety_status | meaning |
| --- | --- |
| `known` | the provider answered with a report |
| `unknown` | the provider covers this chain but had nothing for this contract |
| `unsupported` | no provider covers this chain — a chain id the registry has never seen, for instance |
| `skipped` | safety was not asked for (`with_safety: false`) |

`ready` is true only when all three hold: `verdict == funded`, `safety_status == known`, and
`risk_level` is `clean`, `low` or `medium`. On the measured feed it was true for **zero** tokens,
and that is the correct answer: eighteen rows were funded, none of them had a report in hand.

## Measurements

Recorded on 2026-11-26 against the live feed, one fresh server per call so no cache is warm.

### the two feeds, as they arrived

| feed | rows | read in |
| --- | --- | --- |
| `/token-profiles/latest/v1` | 30 | 540 ms |
| `/token-boosts/latest/v1` | 30 | 180 ms |
| merged | 58 | 2 addresses in both |

### the pool probe

| addresses | pair rows | with a creation time | with liquidity | read in |
| --- | --- | --- | --- | --- |
| 58 | 60 | 60 | 46 | 468 ms |

One batched request, sixty pair rows. The fourteen addresses that got nothing back are the
`no_pool` rows seen from the outside.

### verdicts over the whole feed

| verdict | tokens |
| --- | --- |
| `no_pool` | 14 |
| `no_liquidity_data` | 3 |
| `unsafe` | 0 |
| `thin` | 23 |
| `funded` | 18 |
| `ready` | 0 |

### the deepest rows

| # | chain | token | verdict | age | depth | liquidity | volume 24h |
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

The feed is not sorted by anything useful: row 4 carries 1.31 million dollars of liquidity and
53.6k of volume, row 7 carries a quarter of that liquidity and forty times the volume.

### safety coverage

| chain | status | risk | what the provider said |
| --- | --- | --- | --- |
| solana | known | clean | holders 3020, mintable false, freezable false, name and symbol present |
| robinhood | unsupported | unknown | no safety provider covers this chain — unknown, not clean |
| elysium | unsupported | unknown | no safety provider covers this chain — unknown, not clean |

Two of the five chain ids in the feed were `elysium` and `robinhood`; neither appears in the
registry's 24 chains, and both went through with safety `unsupported`. The list is not closed on
purpose: an unknown chain is passed through as given.

### latency, cold

| call | ms |
| --- | --- |
| `new_tokens {}` | 974 |
| `new_tokens {"chain": "solana"}` | 762 |
| `radar_summary {}` | 938 |
| `token_report` funded solana token | 1163 |
| `token_report` flagged BSC token | 1096 |
| `token_report` address with no market | 841 |
| `token_report` EVM address asked for on solana | 1539 |
| `list_chains {"probe": true}` | 535 |
| `list_chains {"probe": false}` | 2 |
| validation refusals | 2–3 |

The last row is worth explaining: an EVM address pointed at the Solana venue costs 1539 ms and
comes back `no_pool`. The provider is asked anyway, because the caller said `solana`; the answer
is `unknown`, not a guessed chain.

## What it refuses to claim

**That a feed row is new.** It cannot know. The feed has no creation date, so the age comes from
`pairCreatedAt` or the token has no age at all — 17 of 58 in the measured run.

**That silence is safety.** An empty report, a rate-limited provider and an unknown chain all
produce `safety_status` other than `known`, and `ready` stays false. The recorded `token_report`
on `DtcicP…` came back with `"reason": "provider is rate limiting this address, try again in a
minute"` — the free tier is metered, and the server says so instead of hiding it.

**That a placeholder is a token.** `0x0000000000000000000000000000000000000000` and its `0xeee…`
twin are how some venues write the native coin, so a lookup for them resolves to every pool quoted
in ETH rather than to one token. Both are rejected in 2 ms:

```json
{ "error": "native_placeholder", "message": "0x0000000000000000000000000000000000000000 is the placeholder venues use for the native coin, so it answers with every pool quoted in it rather than with one token; name the token instead" }
```

**That a big number is a deep pool.** `depth_usd` uses the stable-quoted part of the pool and is
flagged `unpriced_pairs` when the rest cannot be valued; a row with volume and no depth is reported
as `thin` with `no_depth`, not smoothed over.

**That an unknown chain is broken.** `new_tokens {"chain": "no-such-chain"}` returns an empty feed
with a note rather than an error, because the feed may well be using an id the table has never seen.

## Languages

Every string the server emits — tool titles, tool descriptions, parameter descriptions, error
messages, verdict notes, flag notes, and the sentences inside a safety report — exists in English,
Spanish and Russian. `MCP_LOCALE` selects one; English is the default.

The `flag` stays an identifier in every language, only the sentence changes:

```json
{ "flag": "top10_concentration", "severity": "critical", "detail": "top 10 holders own 97.6%" }
{ "flag": "top10_concentration", "severity": "critical", "detail": "los 10 mayores tenedores suman 97.6%" }
{ "flag": "top10_concentration", "severity": "critical", "detail": "топ-10 держателей владеют 97.6%" }
```

The three catalogues are checked for key parity and placeholder parity in
`_diag/check_radar_i18n.py`, and a unit test checks that every flag the rules can emit has a
sentence in all three — so a language cannot silently lose a message.

## Tests

```bash
python -m pytest tests -q          # unit, tools and end-to-end, live excluded
python -m pytest tests -m live -q  # against the real feed
```

Four layers: pure functions on recorded fixtures, tool calls through the SDK, a real subprocess
speaking raw JSON-RPC over stdio, and the live counterparts marked `live`. Fixtures are recorded
payloads, so the suite runs offline and the numbers in it are reproducible.

## Free, and donations welcome

This server is free: every tool can be called without payment, registration or
an API key. If it saves you time or money, you can send a donation -- it goes
straight to the developer, with no platform in between.

| Network | Asset | Address |
| --- | --- | --- |
| Base | USDC / ETH | `0x832e9e0FC60c35A07cf80846A9eD27aa7cb4F637` |
| Ethereum | ETH | `0x832e9e0FC60c35A07cf80846A9eD27aa7cb4F637` |

Nothing in the code is gated on donations: no telemetry, no licence check, no
expiring demo. The whole source is MIT-licensed.

## Licence

MIT. The feed is DexScreener, the security reports are GoPlus; both are read-only and neither
needs a key.
