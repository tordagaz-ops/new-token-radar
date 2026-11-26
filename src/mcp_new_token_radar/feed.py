"""DexScreener's two useful public feeds and the batch that prices them.

The feed is the part nobody tells you about: ``/token-profiles/latest/v1`` is not
"the newest tokens", it is "the profiles touched most recently", thirty rows, no
pagination and no creation date. Anyone can refresh an old profile and appear at
the top. The only honest way to know a token's age is ``pairCreatedAt`` on its
pools, which is why every row here is measured against that and not against its
position in the list.
"""

from __future__ import annotations

from dataclasses import replace

from .core import HttpClient, TTLCache, UpstreamError
from .radar import FeedItem

BASE_URL = "https://api.dexscreener.com"
FEED_TTL = 60.0
PAIRS_TTL = 60.0
BATCH_SIZE = 30
DESCRIPTION_LIMIT = 280
LINK_LIMIT = 6

SOURCES = ("profiles", "boosts")

_PATHS = {
    "profiles": "/token-profiles/latest/v1",
    "boosts": "/token-boosts/latest/v1",
}


def _as_list(value: object) -> list:
    return list(value) if isinstance(value, list) else []


def _trim(text: object, limit: int = DESCRIPTION_LIMIT) -> str:
    flat = " ".join(str(text or "").split())
    return flat[: limit - 1] + "\u2026" if len(flat) > limit else flat


def _links(raw: object) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for entry in _as_list(raw)[:LINK_LIMIT]:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not url:
            continue
        out.append({"type": str(entry.get("type") or "link"), "url": url[:300]})
    return out


def parse_feed_row(raw: object, source: str) -> FeedItem | None:
    """One feed entry, or None when it cannot be turned into a contract address."""
    if not isinstance(raw, dict):
        return None
    chain = str(raw.get("chainId") or "").strip()
    address = str(raw.get("tokenAddress") or "").strip()
    if not chain or not address or len(address) < 20:
        return None
    boost = raw.get("amount")
    total = raw.get("totalAmount")
    return FeedItem(
        chain=chain,
        address=address,
        source=source,
        description=_trim(raw.get("description")),
        links=_links(raw.get("links")),
        boost_amount=float(boost) if isinstance(boost, (int, float)) else None,
        boost_total=float(total) if isinstance(total, (int, float)) else None,
        updated_at=str(raw.get("updatedAt")) if raw.get("updatedAt") else None,
    )


def parse_feed(payload: object, source: str) -> list[FeedItem]:
    # ``source`` is the endpoint name ("profiles"/"boosts"); the item records it in the
    # singular, which is the word the rest of the code compares against.
    kind = "profile" if str(source).startswith("profile") else "boost"
    rows = payload if isinstance(payload, list) else _as_list((payload or {}).get("data"))
    items = [parse_feed_row(row, kind) for row in rows]
    return [item for item in items if item is not None]


def merge_feeds(profiles: list[FeedItem], boosts: list[FeedItem]) -> list[FeedItem]:
    """Profiles and boosts in one list, keeping the boost amount and saying "both"."""
    ordered: list[FeedItem] = []
    seen: dict[tuple[str, str], FeedItem] = {}
    position: dict[tuple[str, str], int] = {}
    for item in profiles:
        key = (item.chain, item.address.lower())
        if key not in seen:
            seen[key] = item
            position[key] = len(ordered)
            ordered.append(item)
    for item in boosts:
        key = (item.chain, item.address.lower())
        existing = seen.get(key)
        if existing is None:
            seen[key] = item
            position[key] = len(ordered)
            ordered.append(item)
            continue
        # replace(), never mutate: the feed rows come from a cache and are read again
        # by the next call, which would then find a "both" row missing from "profiles".
        merged = replace(
            existing,
            source="both",
            boost_amount=item.boost_amount,
            boost_total=item.boost_total,
            description=existing.description or item.description,
            links=existing.links or item.links,
        )
        seen[key] = merged
        ordered[position[key]] = merged
    return ordered


class DexFeed:
    """Cached access to the two "latest" feeds and to pairs by address."""

    def __init__(self, http: HttpClient | None = None, transport: object = None) -> None:
        self._http = http or HttpClient(BASE_URL, timeout=15.0, transport=transport)
        self._cache = TTLCache()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def latest(self, source: str) -> list[FeedItem]:
        path = _PATHS[source]

        async def _load() -> list[FeedItem]:
            payload = await self._http.get_json(path, attempts=2)
            return parse_feed(payload, source)

        return await self._cache.get_or_set(f"feed:{source}", FEED_TTL, _load)

    async def pairs(self, addresses: list[str]) -> list[dict]:
        """Every pair mentioning any of the addresses, in batches of thirty.

        The endpoint is generous with what it returns: ask about one token and it
        answers with pairs where that token is the *quote* asset too, so the result
        is only usable after filtering by address on both sides.
        """
        wanted = [address for address in dict.fromkeys(addresses) if address]
        if not wanted:
            return []
        collected: list[dict] = []
        for start in range(0, len(wanted), BATCH_SIZE):
            chunk = wanted[start : start + BATCH_SIZE]
            key = "pairs:" + ",".join(sorted(chunk))
            pairs = await self._cache.get_or_set(key, PAIRS_TTL, lambda c=chunk: self._load_pairs(c))
            collected.extend(pairs)
        return collected

    async def _load_pairs(self, chunk: list[str]) -> list[dict]:
        payload = await self._http.get_json(
            "/latest/dex/tokens/" + ",".join(chunk), attempts=2
        )
        if not isinstance(payload, dict):
            raise UpstreamError("bad_payload", "unexpected payload type")
        return [pair for pair in _as_list(payload.get("pairs")) if isinstance(pair, dict)]

    async def pairs_for(self, chain: str, address: str) -> list[dict]:
        """One token's pools, and an empty list when the chain/address is unknown."""

        async def _load() -> list[dict]:
            try:
                payload = await self._http.get_json(
                    f"/token-pairs/v1/{chain}/{address}", attempts=2
                )
            except UpstreamError as exc:
                if exc.status == 404:
                    return []
                raise
            rows = payload if isinstance(payload, list) else []
            return [pair for pair in rows if isinstance(pair, dict)]

        return await self._cache.get_or_set(f"one:{chain}:{address}", PAIRS_TTL, _load)
