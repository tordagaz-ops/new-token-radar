"""The MCP surface: four tools over the public feeds, no key, no order, no advice.

Every tool returns a dict, never raises, and answers partial results rather than
nothing. The one thing no tool will do is call a token safe: a contract the
provider does not know comes back as ``unchecked``, and a pool that reports no
liquidity comes back as ``no liquidity data``, because both of those are facts
and "clean" would be a guess.
"""

import asyncio
import math
import re
from datetime import datetime, timezone
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from . import chains, radar
from .core import HttpClient, UpstreamError, err
from .feed import SOURCES, DexFeed, merge_feeds
from .i18n import Locale, detect_locale
from .safety import GoPlusClient, unknown

SERVER_NAME = "new-token-radar"
DEFAULT_LIMIT = 10
MAX_LIMIT = 30
DEFAULT_SAMPLE = 20
DEFAULT_MIN_DEPTH_USD = radar.DEFAULT_MIN_DEPTH_USD
MAX_DEPTH_USD = 1e12
MAX_MINUTES = 60.0 * 24.0 * 365.0
ADDRESS_LIMIT = 200
CHAIN_LIMIT = 32
DESCRIPTION_LIMIT = 280

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

# Native ETH lives at these placeholder addresses on some venues, so they resolve to
# every pool quoted in ETH rather than to a token.
_NATIVE_PLACEHOLDERS = re.compile(r"^0x(?:0{40}|e{40})$")

TOOL_NAMES = ("new_tokens", "token_report", "radar_summary", "list_chains")


class _BadInput(Exception):
    """A caller mistake, carried to the edge as our own JSON error."""

    def __init__(
        self,
        code: str,
        params: dict[str, Any] | None = None,
        payload_params: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.params = params or {}
        self.payload_params = payload_params or {}

    def payload(self, loc: Locale) -> dict[str, Any]:
        merged = dict(self.params)
        merged.update(self.payload_params)
        return err(self.code, loc.t(f"err.{self.code}", **self.params), **merged)


def _trim(text: Any) -> str:
    return text.strip() if isinstance(text, str) else ""


def _number_arg(raw: Any, field: str, default: float | None) -> float | None:
    """A number from a caller who may have sent a string, or nothing."""
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise _BadInput("invalid_number", {"field": field, "value": raw})
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        text = raw.strip().replace(",", "").replace("_", "").replace("$", "")
        if not text:
            return default
        try:
            value = float(text)
        except ValueError:
            raise _BadInput("invalid_number", {"field": field, "value": raw}) from None
    else:
        raise _BadInput("invalid_number", {"field": field, "value": raw})
    if not math.isfinite(value):
        raise _BadInput("invalid_number", {"field": field, "value": raw})
    return value


def _count_arg(raw: Any, field: str, default: int, maximum: int) -> int:
    value = _number_arg(raw, field, float(default))
    if value is None:
        return default
    if value != int(value) or not 1 <= value <= maximum:
        code = "invalid_sample" if field == "sample" else "invalid_limit"
        raise _BadInput(code, {"maximum": maximum, "value": raw})
    return int(value)


def _depth_arg(raw: Any) -> float:
    if raw is None:
        return DEFAULT_MIN_DEPTH_USD
    value = _number_arg(raw, "min_depth_usd", DEFAULT_MIN_DEPTH_USD)
    if value is None or value < 0 or value > MAX_DEPTH_USD:
        raise _BadInput("invalid_min_depth", {"value": raw})
    return value


def _minutes_arg(raw: Any) -> float | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    value = _number_arg(raw, "max_age_minutes", None)
    if value is None or value <= 0 or value > MAX_MINUTES:
        raise _BadInput("invalid_minutes", {"value": raw})
    return value


def _source_arg(raw: Any) -> str:
    if raw is None:
        return "profiles"
    if not isinstance(raw, str):
        raise _BadInput("invalid_source", {"value": raw})
    text = raw.strip().lower()
    if not text:
        return "profiles"
    if text not in (*SOURCES, "both"):
        raise _BadInput("invalid_source", {"value": text})
    return text


def _flag_arg(raw: Any, default: bool = True, field: str = "with_safety") -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        text = raw.strip().lower()
        if text in ("1", "true", "yes", "on", "y"):
            return True
        if text in ("0", "false", "no", "off", "n", ""):
            return False
        raise _BadInput("invalid_flag", {"value": raw, "field": field})
    raise _BadInput("invalid_flag", {"value": raw, "field": field})


def _chain_arg(raw: Any, loc: Locale) -> tuple[str | None, list[str]]:
    """A chain filter, canonicalised when we know it and passed through when we do not.

    The feed invents networks faster than any table can follow (``robinhood`` and
    ``elysium`` both appeared in a single snapshot), so an unknown but well-formed
    id is used as given and flagged in the notes instead of rejected.
    """
    if raw is None:
        return None, []
    if not isinstance(raw, str):
        raise _BadInput(
            "unknown_chain",
            {"available": ", ".join(chain.id for chain in chains.CHAINS)},
            {"available": [chain.id for chain in chains.CHAINS]},
        )
    text = raw.strip().lower()
    if not text:
        return None, []
    known = chains.normalize(text)
    if known:
        return known, []
    if len(text) <= CHAIN_LIMIT and all(ch.isalnum() or ch in "-_" for ch in text):
        return text, [loc.t("msg.chain_passthrough", chain=text)]
    raise _BadInput(
        "unknown_chain",
        {"available": ", ".join(chain.id for chain in chains.CHAINS)},
        {"available": [chain.id for chain in chains.CHAINS]},
    )


def _address_arg(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise _BadInput("empty_address")
    text = raw.strip()
    if len(text) > ADDRESS_LIMIT:
        raise _BadInput("address_too_long", {"maximum": ADDRESS_LIMIT})
    if len(text) < 20:
        # a base58 mint is 32+ characters and an EVM address is 42, so a short
        # string is a typo rather than an empty argument
        raise _BadInput("invalid_address", {"value": text})
    if _NATIVE_PLACEHOLDERS.match(text.lower()):
        # DexScreener files native ETH under 0x000…0 and 0xeee…e, so asking for one of
        # those returns the pools of every token quoted in ETH, not a token at all.
        raise _BadInput("native_placeholder", {"address": text})
    return text


def _upstream(loc: Locale, exc: UpstreamError) -> dict[str, Any]:
    key = f"err.{exc.code}"
    message = loc.t(key, detail=exc.detail or exc.code)
    if message == key:
        message = loc.t("err.upstream_unavailable", detail=exc.detail or exc.code)
    payload = err(exc.code, message, detail=exc.detail or "")
    payload["retriable"] = bool(exc.retriable)
    if exc.status is not None:
        payload["status"] = exc.status
    return payload


def _internal(loc: Locale, exc: Exception) -> dict[str, Any]:
    detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return err("internal_error", loc.t("err.internal", detail=detail), detail=detail)


def _money(value: float | None) -> str | None:
    if value is None:
        return None
    if abs(value) >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if abs(value) >= 1_000:
        return f"{value / 1_000:.2f}k"
    return f"{value:.2f}"


def _flag_notes(loc: Locale, snapshot: Any, min_depth_usd: float) -> list[str]:
    notes: list[str] = []
    for flag in snapshot.flags:
        key = f"flag.{flag}"
        if flag == "thin_liquidity":
            notes.append(
                loc.t(key, depth=_money(snapshot.depth_usd), min_depth=_money(min_depth_usd))
            )
        else:
            text = loc.t(key)
            notes.append(text if text != key else flag)
    return notes


def _safety_note(loc: Locale, checked: bool) -> str:
    """A skipped check and an empty report are different things and say so."""
    return loc.t("msg.safety_note" if checked else "msg.safety_skipped")


async def _safety_for(
    safety: GoPlusClient, items: list[Any], with_safety: bool
) -> list[Any]:
    """One report per item, and an exception never loses the row."""
    if not with_safety:
        return [None] * len(items)
    tasks = [safety.report(item.chain, item.address) for item in items]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out: list[Any] = []
    for item, result in zip(items, results):
        out.append(unknown(str(result)) if isinstance(result, BaseException) else result)
    return out


def _snapshots(
    items: list[Any],
    pairs: list[dict],
    reports: list[Any],
    min_depth_usd: float,
) -> list[Any]:
    snapshots = []
    for item, report in zip(items, reports):
        raw = radar.pairs_of(pairs, item.address)
        pools = radar.rank_pools(radar.pools_for(raw, item.address))
        snapshots.append(
            radar.Snapshot(
                item=item,
                pairs_total=len(raw),
                pairs_unpriced=max(0, len(raw) - len(pools)),
                pools=pools,
                safety=report,
                min_depth_usd=min_depth_usd,
            )
        )
    return snapshots


def _ordered(snapshots: list[Any], now: datetime) -> list[Any]:
    """Freshest measured market first; rows with no measurable age go last."""
    def key(snapshot: Any) -> tuple[int, float]:
        age = snapshot.age_minutes(now)
        return (0, age) if age is not None else (1, 0.0)

    return sorted(snapshots, key=key)


def _thin_count(snapshots: list[Any], min_depth_usd: float) -> int:
    """Pools shallower than the bar, whatever the safety verdict above them says."""
    return sum(1 for snapshot in snapshots if snapshot.pools and snapshot.depth_usd < min_depth_usd)


def _summary_line(loc: Locale, snapshots: list[Any], summary: dict, min_depth_usd: float) -> str:
    return loc.t(
        "msg.summary",
        checked=summary["checked"],
        funded=summary["funded"],
        ready=summary["ready"],
        thin=_thin_count(snapshots, min_depth_usd),
        min_depth=_money(min_depth_usd),
        without_pool=summary["without_pool"],
        unsafe=summary["unsafe"],
        known=summary["safety_known"],
        unknown=summary["safety_unknown"],
        skipped=summary["safety_skipped"],
    )


def build_server(
    locale: str | Locale | None = None,
    data: dict[str, Any] | None = None,
    clock: Any = None,
) -> FastMCP:
    """Wire the tools over either the real feeds or a recorded fixture."""
    loc = locale if isinstance(locale, Locale) else Locale(locale or detect_locale())
    spec = data or {}
    transport = spec.get("transport")
    feed = spec.get("feed") or DexFeed(transport=transport)
    safety = spec.get("safety") or GoPlusClient(transport=transport)
    now = clock or (lambda: datetime.now(timezone.utc))

    mcp = FastMCP(SERVER_NAME, instructions=loc.t("server.instructions"))

    def described(key: str) -> Any:
        return Field(description=loc.t(key))

    async def _radar(
        chain_raw: Any,
        limit: int,
        min_depth_usd: float,
        max_age_minutes: float | None,
        source: str,
        with_safety: bool,
        loc: Locale,
    ) -> tuple[list[Any], list[str], list[Any], datetime]:
        chain, notes = _chain_arg(chain_raw, loc)
        if source == "both":
            items = merge_feeds(await feed.latest("profiles"), await feed.latest("boosts"))
        else:
            items = list(await feed.latest(source))
        if chain:
            items = [item for item in items if item.chain == chain]
        items = items[:limit]
        if not items:
            return [], notes, [], now()
        pairs = await feed.pairs([item.address for item in items])
        reports = await _safety_for(safety, items, with_safety)
        snapshots = _snapshots(items, pairs, reports, min_depth_usd)
        moment = now()
        if max_age_minutes is not None:
            kept = []
            for snapshot in snapshots:
                age = snapshot.age_minutes(moment)
                if age is None or age <= max_age_minutes:
                    kept.append(snapshot)
            snapshots = kept
        return _ordered(snapshots, moment), notes, items, moment

    @mcp.tool(
        name="new_tokens",
        description=loc.t("tool.new_tokens.description"),
        annotations=READ_ONLY,
    )
    async def new_tokens(
        chain: Annotated[str | None, described("param.chain")] = None,
        limit: Annotated[int | str, described("param.limit")] = DEFAULT_LIMIT,
        min_depth_usd: Annotated[float | str, described("param.min_depth_usd")] = (
            DEFAULT_MIN_DEPTH_USD
        ),
        max_age_minutes: Annotated[float | str | None, described("param.max_age_minutes")] = None,
        source: Annotated[str, described("param.source")] = "profiles",
        with_safety: Annotated[bool | str, described("param.with_safety")] = False,
    ) -> dict[str, Any]:
        """The newest tokens the public feed shows, priced, age-checked and safety-flagged."""
        try:
            limit_value = _count_arg(limit, "limit", DEFAULT_LIMIT, MAX_LIMIT)
            depth = _depth_arg(min_depth_usd)
            age_limit = _minutes_arg(max_age_minutes)
            source_value = _source_arg(source)
            check = _flag_arg(with_safety)
            snapshots, notes, items, moment = await _radar(
                chain, limit_value, depth, age_limit, source_value, check, loc
            )
            if not items:
                notes = [*notes, loc.t("msg.empty_feed")]
                empty = radar.summarize([], moment)
                return {
                    "status": "ok",
                    "now": moment.isoformat(),
                    "feed": {
                        "source": source_value,
                        "checked": 0,
                        "carried": 0,
                        "min_depth_usd": depth,
                        "max_age_minutes": age_limit,
                    },
                    "summary": empty,
                    "summary_line": _summary_line(loc, [], empty, depth),
                    "items": [],
                    "notes": notes,
                }
            summary = radar.summarize(snapshots, moment)
            notes.extend([loc.t("msg.age_note"), _safety_note(loc, check)])
            if source_value != "profiles":
                notes.append(loc.t("msg.promoted_note"))
            if any(snapshot.verdict == radar.VERDICT_NO_LIQUIDITY for snapshot in snapshots):
                notes.append(loc.t("msg.no_liquidity_note"))
            return {
                "status": "ok",
                "now": moment.isoformat(),
                "feed": {
                    "source": source_value,
                    "checked": len(items),
                    "carried": len(snapshots),
                    "min_depth_usd": depth,
                    "max_age_minutes": age_limit,
                },
                "summary": summary,
                "summary_line": _summary_line(loc, snapshots, summary, depth),
                "items": [snapshot.as_dict(moment, t=loc.t) for snapshot in snapshots],
                "notes": notes,
            }
        except _BadInput as exc:
            return exc.payload(loc)
        except UpstreamError as exc:
            return _upstream(loc, exc)
        except Exception as exc:  # noqa: BLE001 - a tool must not raise
            return _internal(loc, exc)

    @mcp.tool(
        name="token_report",
        description=loc.t("tool.token_report.description"),
        annotations=READ_ONLY,
    )
    async def token_report(
        address: Annotated[str, described("param.address")],
        chain: Annotated[str | None, described("param.chain_lookup")] = None,
        with_safety: Annotated[bool | str, described("param.with_safety")] = True,
    ) -> dict[str, Any]:
        """One contract in full: every pool, its age and depth, and the safety findings."""
        try:
            target = _address_arg(address)
            chain_value, notes = _chain_arg(chain, loc)
            check = _flag_arg(with_safety)
            if chain_value:
                raw = await feed.pairs_for(chain_value, target)
            else:
                raw = radar.pairs_of(await feed.pairs([target]), target)
            item = radar.FeedItem(
                chain=chain_value or (str(raw[0].get("chainId") or "") if raw else "unknown"),
                address=target,
                source="lookup",
            )
            report = (await _safety_for(safety, [item], check))[0]
            snapshot = _snapshots([item], raw, [report], DEFAULT_MIN_DEPTH_USD)[0]
            moment = now()
            payload: dict[str, Any] = {
                "status": "ok",
                "now": moment.isoformat(),
                "token": snapshot.as_dict(moment, pools=False, t=loc.t),
                "pools": [pool.as_dict(moment) for pool in snapshot.ranked[:5]],
                "safety": snapshot.safety.as_dict(loc.t) if snapshot.safety is not None else None,
                "verdict": snapshot.verdict,
                "verdict_note": loc.t(f"note.{snapshot.verdict}"),
                "flag_notes": _flag_notes(loc, snapshot, DEFAULT_MIN_DEPTH_USD),
                "notes": [*notes, _safety_note(loc, check)],
            }
            if snapshot.best is not None:
                payload["impact_at_10k"] = {
                    "buy_bps": snapshot.best.impact_bps(10_000, buy=True),
                    "sell_bps": snapshot.best.impact_bps(10_000, buy=False),
                }
            return payload
        except _BadInput as exc:
            return exc.payload(loc)
        except UpstreamError as exc:
            return _upstream(loc, exc)
        except Exception as exc:  # noqa: BLE001
            return _internal(loc, exc)

    @mcp.tool(
        name="radar_summary",
        description=loc.t("tool.radar_summary.description"),
        annotations=READ_ONLY,
    )
    async def radar_summary(
        chain: Annotated[str | None, described("param.chain")] = None,
        sample: Annotated[int | str, described("param.sample")] = DEFAULT_SAMPLE,
        min_depth_usd: Annotated[float | str, described("param.min_depth_usd")] = (
            DEFAULT_MIN_DEPTH_USD
        ),
        with_safety: Annotated[bool | str, described("param.with_safety")] = False,
    ) -> dict[str, Any]:
        """What the feed really contained: counts, medians and verdict tallies."""
        try:
            size = _count_arg(sample, "sample", DEFAULT_SAMPLE, radar.MAX_SAMPLE)
            depth = _depth_arg(min_depth_usd)
            check = _flag_arg(with_safety)
            snapshots, notes, items, moment = await _radar(
                chain, size, depth, None, "profiles", check, loc
            )
            if not items:
                notes = [*notes, loc.t("msg.empty_feed")]
                return {
                    "status": "ok",
                    "now": moment.isoformat(),
                    "summary": radar.summarize([], moment),
                    "examples": [],
                    "notes": notes,
                }
            summary = radar.summarize(snapshots, moment)
            worst = sorted(snapshots, key=radar.verdict_rank)[:5]
            notes.extend([loc.t("msg.age_note"), _safety_note(loc, check)])
            return {
                "status": "ok",
                "now": moment.isoformat(),
                "summary": summary,
                "summary_line": _summary_line(loc, snapshots, summary, depth),
                "examples": [snapshot.as_dict(moment, pools=False) for snapshot in worst],
                "notes": notes,
            }
        except _BadInput as exc:
            return exc.payload(loc)
        except UpstreamError as exc:
            return _upstream(loc, exc)
        except Exception as exc:  # noqa: BLE001
            return _internal(loc, exc)

    @mcp.tool(
        name="list_chains",
        description=loc.t("tool.list_chains.description"),
        annotations=READ_ONLY,
    )
    async def list_chains(
        probe: Annotated[bool | str, described("param.probe")] = True,
    ) -> dict[str, Any]:
        """Which chains we can name, and which of them can be safety-checked."""
        try:
            check = _flag_arg(probe, True, "probe")
            payload: dict[str, Any] = {
                "status": "ok",
                "chains": chains.catalogue(),
                "safety_provider": "goplus",
                "feed": "dexscreener",
                "notes": [loc.t("msg.chain_note")],
            }
            if check:
                try:
                    items = await feed.latest("profiles")
                    present: dict[str, int] = {}
                    for item in items:
                        present[item.chain] = present.get(item.chain, 0) + 1
                    payload["probe"] = {
                        "ok": True,
                        "rows": len(items),
                        "chains_in_feed": present,
                    }
                except UpstreamError as exc:
                    payload["probe"] = {"ok": False, "error": _upstream(loc, exc)}
            return payload
        except _BadInput as exc:
            return exc.payload(loc)
        except Exception as exc:  # noqa: BLE001
            return _internal(loc, exc)

    return mcp


def main() -> None:
    import os

    transport = (os.environ.get("MCP_TRANSPORT") or "stdio").strip().lower()
    server = build_server()
    if transport in ("stdio", ""):
        server.run("stdio")
    elif transport == "sse":
        server.run("sse")
    elif transport in ("http", "streamable-http", "streamable_http"):
        server.run("streamable-http")
    else:
        server.run("stdio")


if __name__ == "__main__":
    main()
