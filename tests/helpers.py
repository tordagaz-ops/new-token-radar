"""Shared fixtures: recorded wire payloads, a pinned clock and a wired server.

The JSON under ``fixtures/`` was recorded once from the live providers by
``_diag/record_radar.py`` and then trimmed to the keys the code reads. Ages are
rebased on ``NOW`` so a test written today still means the same thing next year;
everything else is exactly what the provider sent.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from mcp.shared.memory import create_connected_server_and_client_session

from mcp_new_token_radar import chains, feed, radar, safety
from mcp_new_token_radar.core import UpstreamError
from mcp_new_token_radar.server import build_server

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)

# Rebased pool ages, in minutes, in fixture order; None keeps the recorded value.
REBASED_AGES: tuple[int | None, ...] = (
    7, 19, 45, 130, 600, 1440, 4320, None, 3, 90, 2880, None, 10, 300, 5760, None,
)


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


PROFILES: list[dict] = load("feed_profiles.json")
BOOSTS: list[dict] = load("feed_boosts.json")
PAIRS: list[dict] = load("pairs.json")["pairs"]
EVM_RESULT: dict = load("goplus_evm.json").get("result") or {}
SOLANA_RESULT: dict = load("goplus_solana.json").get("result") or {}


def rebased_pairs() -> list[dict]:
    """The recorded pairs with their creation times moved onto the pinned clock."""
    rows = copy.deepcopy(PAIRS)
    for index, pair in enumerate(rows):
        age = REBASED_AGES[index % len(REBASED_AGES)]
        if age is None:
            continue
        stamp = int((NOW - timedelta(minutes=age)).timestamp() * 1000)
        pair["pairCreatedAt"] = stamp
    return rows


def feed_items(source: str = "profiles") -> list[radar.FeedItem]:
    rows = PROFILES if source == "profiles" else BOOSTS
    return feed.parse_feed(rows, source)


class FixtureFeed:
    """The two feeds and the pairs endpoint, answered from the recording."""

    def __init__(self, pairs: list[dict] | None = None) -> None:
        self.rows = rebased_pairs() if pairs is None else [copy.deepcopy(p) for p in pairs]
        self.calls: list[tuple[str, Any]] = []

    async def latest(self, source: str) -> list[radar.FeedItem]:
        self.calls.append(("latest", source))
        if source == "both":
            return feed.merge_feeds(feed_items("profiles"), self._boosts())
        if source == "boosts":
            return self._boosts()
        return feed_items(source)

    def _boosts(self) -> list[radar.FeedItem]:
        items = feed_items("boosts")
        # Synthetic: the recording's top twelve of each feed do not overlap, so add one
        # boost for a token that is already in the profiles feed. Without it the merge
        # path (source="both") would never be exercised offline.
        overlap = radar.FeedItem(
            chain=feed_items("profiles")[0].chain,
            address=feed_items("profiles")[0].address,
            source="boost",
            boost_amount=250.0,
            boost_total=900.0,
        )
        if overlap.address.lower() not in {item.address.lower() for item in items}:
            items = [*items, overlap]
        return items

    async def pairs(self, addresses: list[str]) -> list[dict]:
        self.calls.append(("pairs", tuple(addresses)))
        wanted = {address.lower() for address in addresses}
        out = []
        for pair in self.rows:
            base = str((pair.get("baseToken") or {}).get("address") or "").lower()
            quote = str((pair.get("quoteToken") or {}).get("address") or "").lower()
            if base in wanted or quote in wanted:
                out.append(copy.deepcopy(pair))
        return out

    async def pairs_for(self, chain: str, address: str) -> list[dict]:
        self.calls.append(("pairs_for", (chain, address)))
        wanted = address.lower()
        return [
            copy.deepcopy(pair)
            for pair in self.rows
            if wanted
            in {
                str((pair.get("baseToken") or {}).get("address") or "").lower(),
                str((pair.get("quoteToken") or {}).get("address") or "").lower(),
            }
        ]


class FixtureSafety:
    """GoPlus answers from the recording, with named failures available on demand.

    ``refusals`` maps an address to one of ``rate``, ``unsupported`` or ``missing``
    so a test can prove how each refusal is reported.
    """

    def __init__(self, refusals: dict[str, str] | None = None) -> None:
        self.refusals = {key.lower(): value for key, value in (refusals or {}).items()}
        self.calls: list[tuple[str, str]] = []

    async def report(self, chain: str, address: str) -> safety.SafetyReport:
        self.calls.append((chain, address))
        flavour, _ = chains.safety_route(chain)
        mode = self.refusals.get(address.lower())
        if mode == "rate":
            raise UpstreamError("rate_limited", "too many requests", status=429)
        if mode == "missing":
            return safety.unknown("provider returns no report", flavour)
        if mode == "unsupported" or flavour == "none":
            return safety.unsupported(flavour, "provider does not know this chain")
        if flavour == "solana":
            for mint, entry in SOLANA_RESULT.items():
                if mint.lower() == address.lower():
                    return safety.assess_solana(entry)
            return safety.unknown("provider returns no report", flavour)
        for contract, entry in EVM_RESULT.items():
            if contract.lower() == address.lower():
                return safety.assess_evm(entry)
        return safety.unknown("provider returns no report", flavour)


def pool_for(address: str, rows: list[dict] | None = None) -> list[radar.Pool]:
    source = rebased_pairs() if rows is None else rows
    return radar.pools_for(radar.pairs_of(source, address), address)


def snapshot_for(
    address: str,
    *,
    chain: str | None = None,
    source: str = "profile",
    safety_report: Any | None = None,
    min_depth_usd: float = radar.DEFAULT_MIN_DEPTH_USD,
    rows: list[dict] | None = None,
    name: str | None = None,
    symbol: str | None = None,
    boost: float | None = None,
    item: radar.FeedItem | None = None,
) -> radar.Snapshot:
    items = {entry.address.lower(): entry for entry in feed_items("profiles")}
    found = items.get(address.lower())
    if item is None:
        item = radar.FeedItem(
            chain=chain or (found.chain if found else "ethereum"),
            address=address,
            source=source,
            name=name if name is not None else (found.name if found else None),
            symbol=symbol if symbol is not None else (found.symbol if found else None),
            boost_amount=boost,
        )
    source_rows = rebased_pairs() if rows is None else rows
    raw = radar.pairs_of(source_rows, address)
    return radar.Snapshot(
        item=item,
        pairs_total=len(raw),
        pairs_unpriced=sum(1 for pair in raw if radar.build_pool(pair, address) is None),
        pools=radar.pools_for(raw, address),
        safety=safety_report,
        min_depth_usd=min_depth_usd,
    )


def make_server(
    locale: str = "en",
    *,
    feed_client: Any | None = None,
    safety_client: Any | None = None,
    clock: Any | None = None,
) -> Any:
    return build_server(
        locale,
        data={
            "feed": feed_client or FixtureFeed(),
            "safety": safety_client or FixtureSafety(),
        },
        clock=clock or (lambda: NOW),
    )


async def call_tool(
    name: str,
    args: dict[str, Any] | None = None,
    *,
    locale: str = "en",
    feed_client: Any | None = None,
    safety_client: Any | None = None,
) -> dict[str, Any]:
    """Call one tool through a real in-process MCP session and return its payload."""
    server = make_server(locale, feed_client=feed_client, safety_client=safety_client)
    async with create_connected_server_and_client_session(server) as client:
        result = await client.call_tool(name, args or {})
        if result.isError:  # pragma: no cover - the tools must never raise
            raise AssertionError(f"{name} raised: {result.content}")
        return json.loads(result.content[0].text)


async def call_live(
    name: str,
    args: dict[str, Any] | None = None,
    *,
    locale: str = "en",
) -> dict[str, Any]:
    """Call one tool against the real providers (layer 4 only)."""
    server = build_server(locale)
    async with create_connected_server_and_client_session(server) as client:
        result = await client.call_tool(name, args or {})
        if result.isError:  # pragma: no cover - the tools must never raise
            raise AssertionError(f"{name} raised: {result.content}")
        return json.loads(result.content[0].text)


def addresses_with_pools() -> list[str]:
    """Feed addresses that the recording actually has pairs for, best depth first."""
    ranked: list[tuple[float, str]] = []
    rows = rebased_pairs()
    for item in feed_items("profiles"):
        pools = radar.pools_for(radar.pairs_of(rows, item.address), item.address)
        if pools:
            ranked.append((max(pool.depth_usd for pool in pools), item.address))
    return [address for _, address in sorted(ranked, reverse=True)]


def address_without_pairs() -> str:
    """A feed address the pairs endpoint does not know."""
    covered = {address.lower() for address in addresses_with_pools()}
    for item in feed_items("profiles") + feed_items("boosts"):
        if item.address.lower() not in covered:
            return item.address
    raise AssertionError("the recording covers every feed address; nothing to test absence with")
