"""Pure arithmetic for the radar: pools in, verdicts out. No network, no clock.

The rule this module exists to keep: **a new token is not a signal, and a missing
field is not a clean one.** Every ordering and every verdict here is a fact about
reported numbers, never a prediction, and ``no data`` is its own answer rather
than a zero that happens to sort last.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from statistics import median
from typing import Any

STABLES = frozenset({
    "USDC", "USDT", "DAI", "BUSD", "TUSD", "FDUSD", "USDE", "USDS", "PYUSD",
    "USDD", "USD1", "USDG", "USD+", "CRVUSD", "GHO", "LUSD", "FRAX", "USDP",
})

# A pool this old was not launched by the profile that advertises it.
OLD_POOL_MINUTES = 24 * 60.0

DEFAULT_MIN_DEPTH_USD = 10_000.0
DEFAULT_FRESH_MINUTES = 24 * 60.0
DEFAULT_SAMPLE = 20
MAX_SAMPLE = 30

VERDICT_NO_POOL = "no_pool"
VERDICT_NO_LIQUIDITY = "no_liquidity_data"
VERDICT_UNSAFE = "unsafe"
VERDICT_THIN = "thin"
VERDICT_FUNDED = "funded"

# Worst first: a honeypot holding a million dollars is still a honeypot.
VERDICT_ORDER = (
    VERDICT_NO_POOL,
    VERDICT_NO_LIQUIDITY,
    VERDICT_UNSAFE,
    VERDICT_THIN,
    VERDICT_FUNDED,
)

RISK_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "clean": 4, "unknown": 5}


def number(value: object, default: float = 0.0) -> float:
    """DexScreener sends numbers as strings, and sometimes as nothing at all.

    "nan" and "inf" are refused as well: one of them reaching the median would
    poison every figure in the answer.
    """
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        result = float(value)
        return result if result == result and result not in (float("inf"), float("-inf")) else default
    text = str(value).strip().replace(",", "").replace("_", "").replace("$", "")
    if not text or text.lower() in {"none", "null", "nan", "inf", "-inf", "n/a", "-"}:
        return default
    try:
        result = float(text)
    except ValueError:
        return default
    return result if result == result and abs(result) != float("inf") else default


def round_price(value: float | None) -> float | None:
    """Ten significant digits: a memecoin at 2.4e-06 must not collapse to 0.0."""
    if value is None:
        return None
    return float(f"{value:.10g}")


def safe_pct(numerator: float, denominator: float) -> float | None:
    if not denominator:
        return None
    return round(100.0 * (numerator / denominator - 1.0), 4)


# --------------------------------------------------------------------------- #
# Pools
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Pool:
    """One liquidity pool, normalised so the radar's token is always the base."""

    chain: str
    dex: str
    pair_address: str
    token_symbol: str
    token_address: str
    other_symbol: str
    other_address: str
    price_usd: float
    base_side_usd: float
    quote_side_usd: float
    volume_24h_usd: float
    price_change_24h_pct: float | None
    created_at: datetime | None
    labels: tuple[str, ...]
    url: str

    @property
    def depth_usd(self) -> float:
        """Real money either side of the pool: the side that cannot be inflated."""
        return min(self.base_side_usd, self.quote_side_usd)

    @property
    def liquidity_usd(self) -> float:
        return self.base_side_usd + self.quote_side_usd

    @property
    def stable_quote(self) -> bool:
        return self.other_symbol.upper() in STABLES

    @property
    def turn_ratio(self) -> float | None:
        """24 h volume over real depth: a pool claiming depth it never trades."""
        if not self.depth_usd:
            return None
        return round(self.volume_24h_usd / self.depth_usd, 4)

    def impact_bps(self, size_usd: float, *, buy: bool) -> float | None:
        reserve = self.quote_side_usd if buy else self.base_side_usd
        if reserve <= 0:
            return None
        return round(10_000.0 * size_usd / reserve, 2)

    def age_minutes(self, now: datetime) -> float | None:
        if self.created_at is None:
            return None
        return max(0.0, (now - self.created_at).total_seconds() / 60.0)

    def as_dict(self, now: datetime | None = None) -> dict[str, object]:
        moment = now or datetime.now(timezone.utc)
        return {
            "chain": self.chain,
            "dex": self.dex,
            "pair_address": self.pair_address,
            "token_symbol": self.token_symbol,
            "token_address": self.token_address,
            "quoted_in": self.other_symbol,
            "price_usd": round_price(self.price_usd),
            "depth_usd": round(self.depth_usd, 2),
            "liquidity_usd": round(self.liquidity_usd, 2),
            "volume_24h_usd": round(self.volume_24h_usd, 2),
            "turn_ratio": self.turn_ratio,
            "price_change_24h_pct": self.price_change_24h_pct,
            "age_minutes": (
                round(self.age_minutes(moment), 1)
                if self.age_minutes(moment) is not None
                else None
            ),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "stable_quote": self.stable_quote,
            "labels": list(self.labels),
            "url": self.url,
        }


def build_pool(raw: dict, token_address: str) -> Pool | None:
    """Normalise one DexScreener pair, or return None if it is not about us.

    ``priceUsd`` is the *base* token's price, so when the requested token sits on
    the quote side its price is ``priceUsd / priceNative``. The batch endpoint
    happily returns pairs where the requested address is the quote asset — one
    pumpfun launch mint came back as the quote side of twelve unrelated pairs —
    so the caller must always filter through this function.
    """
    base = raw.get("baseToken") or {}
    quote = raw.get("quoteToken") or {}
    base_address = str(base.get("address") or "")
    quote_address = str(quote.get("address") or "")
    wanted = token_address.lower()

    if base_address.lower() == wanted:
        token_is_base = True
        token_symbol = str(base.get("symbol") or "")
        other_symbol = str(quote.get("symbol") or "")
        other_address = quote_address
    elif quote_address.lower() == wanted:
        token_is_base = False
        token_symbol = str(quote.get("symbol") or "")
        other_symbol = str(base.get("symbol") or "")
        other_address = base_address
    else:
        return None

    price_usd = number(raw.get("priceUsd"))
    price_native = number(raw.get("priceNative"))
    if not token_is_base:
        if price_native <= 0:
            return None
        price_usd = price_usd / price_native
    if price_usd <= 0:
        return None

    liquidity = raw.get("liquidity") or {}
    base_units = number(liquidity.get("base"))
    quote_units = number(liquidity.get("quote"))
    base_price = number(raw.get("priceUsd"))
    quote_price = base_price / price_native if price_native else 0.0
    base_side = base_units * base_price
    quote_side = quote_units * quote_price

    volume = raw.get("volume") or {}
    change = raw.get("priceChange") or {}
    created = number(raw.get("pairCreatedAt"))
    created_at = (
        datetime.fromtimestamp(created / 1000.0, tz=timezone.utc) if created > 0 else None
    )
    labels = raw.get("labels") or []
    chain = str(raw.get("chainId") or "")
    pair_address = str(raw.get("pairAddress") or "")
    url = str(raw.get("url") or f"https://dexscreener.com/{chain}/{pair_address}")

    return Pool(
        chain=chain,
        dex=str(raw.get("dexId") or ""),
        pair_address=pair_address,
        token_symbol=token_symbol,
        token_address=base_address if token_is_base else quote_address,
        other_symbol=other_symbol,
        other_address=other_address,
        price_usd=price_usd,
        base_side_usd=base_side,
        quote_side_usd=quote_side,
        volume_24h_usd=number(volume.get("h24")),
        price_change_24h_pct=(
            round(number(change.get("h24")), 2) if change.get("h24") is not None else None
        ),
        created_at=created_at,
        labels=tuple(str(label) for label in labels),
        url=url,
    )


def pools_for(raw_pairs: list[dict], token_address: str) -> list[Pool]:
    pools = [build_pool(pair, token_address) for pair in raw_pairs]
    return [pool for pool in pools if pool is not None]


def rank_pools(pools: list[Pool]) -> list[Pool]:
    """Deepest first, with a stablecoin quote winning ties."""
    return sorted(pools, key=lambda pool: (pool.depth_usd, pool.stable_quote), reverse=True)


def pairs_of(pairs: list[dict], token_address: str) -> list[dict]:
    """The raw pairs that actually mention the token on either side."""
    wanted = token_address.lower()
    kept = []
    for pair in pairs:
        base = str((pair.get("baseToken") or {}).get("address") or "").lower()
        quote = str((pair.get("quoteToken") or {}).get("address") or "").lower()
        if wanted in (base, quote):
            kept.append(pair)
    return kept


# --------------------------------------------------------------------------- #
# Snapshots
# --------------------------------------------------------------------------- #


@dataclass
class FeedItem:
    """One row of the "latest" feed, before any market data is attached."""

    chain: str
    address: str
    source: str = "profile"
    name: str | None = None
    symbol: str | None = None
    description: str = ""
    links: list[dict[str, str]] = field(default_factory=list)
    boost_amount: float | None = None
    boost_total: float | None = None
    updated_at: str | None = None


@dataclass
class Snapshot:
    """One feed row joined with its pools and, when available, its safety report."""

    item: FeedItem
    pairs_total: int = 0
    pairs_unpriced: int = 0
    pools: list[Pool] = field(default_factory=list)
    safety: Any | None = None
    min_depth_usd: float = DEFAULT_MIN_DEPTH_USD

    # ---------------------------------------------------------------- market
    @property
    def chain(self) -> str:
        return self.item.chain

    @property
    def address(self) -> str:
        return self.item.address

    @property
    def symbol(self) -> str:
        if self.item.symbol:
            return self.item.symbol
        if self.pools:
            return self.pools[0].token_symbol
        return ""

    @property
    def name(self) -> str | None:
        return self.item.name

    @property
    def ranked(self) -> list[Pool]:
        return rank_pools(self.pools)

    @property
    def best(self) -> Pool | None:
        ranked = self.ranked
        return ranked[0] if ranked else None

    @property
    def depth_usd(self) -> float:
        best = self.best
        return best.depth_usd if best else 0.0

    @property
    def liquidity_usd(self) -> float:
        return float(sum(pool.liquidity_usd for pool in self.pools))

    @property
    def volume_24h_usd(self) -> float:
        return float(sum(pool.volume_24h_usd for pool in self.pools))

    @property
    def price_usd(self) -> float | None:
        best = self.best
        return best.price_usd if best else None

    @property
    def price_change_24h_pct(self) -> float | None:
        best = self.best
        return best.price_change_24h_pct if best else None

    @property
    def created_at(self) -> datetime | None:
        """When the token started trading: the oldest pool, not the newest."""
        stamps = [pool.created_at for pool in self.pools if pool.created_at]
        return min(stamps) if stamps else None

    def age_minutes(self, now: datetime) -> float | None:
        if self.created_at is None:
            return None
        return max(0.0, (now - self.created_at).total_seconds() / 60.0)

    @property
    def turn_ratio(self) -> float | None:
        if not self.depth_usd:
            return None
        return round(self.volume_24h_usd / self.depth_usd, 4)

    # ---------------------------------------------------------------- safety
    @property
    def safety_status(self) -> str:
        if self.safety is None:
            # not asked is not the same as asked and not covered
            return "skipped"
        return str(getattr(self.safety, "status", "unknown") or "unknown")

    @property
    def risk_level(self) -> str:
        if self.safety is None:
            return "unknown"
        return str(getattr(self.safety, "risk_level", "unknown") or "unknown")

    def warnings(self, t: object | None = None) -> list[dict[str, str]]:
        """The safety findings that fired, rendered in the caller's language."""
        if self.safety is None:
            return []
        return self.safety.warnings(t)

    @property
    def verdict(self) -> str:
        return decide_verdict(self)

    @property
    def ready(self) -> bool:
        """Both axes clear: the market side funded and the safety side actually known.

        A funded pool with no safety report is deliberately not ready — unknown is
        never clean.
        """
        return (
            self.verdict == VERDICT_FUNDED
            and self.safety_status == "known"
            and self.risk_level in {"clean", "low", "medium"}
        )

    @property
    def flags(self) -> list[str]:
        found: list[str] = []
        if not self.pools:
            found.append("no_pair" if not self.pairs_total else "liquidity_not_reported")
        if self.pairs_unpriced:
            found.append("unpriced_pairs")
        if self.pools and self.depth_usd <= 0:
            found.append("no_depth")
        if self.pools and 0 < self.depth_usd < self.min_depth_usd:
            found.append("thin_liquidity")
        if len(self.pools) == 1:
            found.append("single_pool")
        if self.pools and not any(pool.stable_quote for pool in self.pools):
            found.append("not_stable_quoted")
        if self.item.source in {"boost", "both"}:
            found.append("promoted")
        if self.item.boost_amount:
            found.append("boosted")
        if self.safety_status in {"unsupported", "unknown", "skipped"}:
            found.append(f"safety_{self.safety_status}")
        return found

    def as_dict(
        self, now: datetime, *, pools: bool = True, t: object | None = None
    ) -> dict[str, object]:
        age = self.age_minutes(now)
        row: dict[str, object] = {
            "chain": self.chain,
            "address": self.address,
            "symbol": self.symbol,
            "name": self.name,
            "source": self.item.source,
            "age_minutes": round(age, 1) if age is not None else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "pools": len(self.pools),
            "price_usd": round_price(self.price_usd),
            "depth_usd": round(self.depth_usd, 2),
            "liquidity_usd": round(self.liquidity_usd, 2),
            "volume_24h_usd": round(self.volume_24h_usd, 2),
            "turn_ratio": self.turn_ratio,
            "price_change_24h_pct": self.price_change_24h_pct,
            "boost_amount": self.item.boost_amount,
            "safety_status": self.safety_status,
            "risk_level": self.risk_level,
            "verdict": self.verdict,
            "ready": self.ready,
            "flags": self.flags,
            "url": self.best.url if self.best else None,
        }
        if self.item.description:
            row["description"] = self.item.description
        if self.item.links:
            row["links"] = list(self.item.links)
        found = self.warnings(t)
        if found:
            row["warnings"] = found
        if pools:
            row["top_pools"] = [pool.as_dict(now) for pool in self.ranked[:3]]
        return row


def decide_verdict(snapshot: Snapshot) -> str:
    """The market side, with a known-bad safety report as the one override.

    Unknown safety does not become a verdict: it stays visible in safety_status and
    in the safety_unknown flag, and it keeps ready false. A token is never called
    safe because the report was missing; it is simply not called unsafe either.
    """
    if not snapshot.pools:
        return VERDICT_NO_POOL if not snapshot.pairs_total else VERDICT_NO_LIQUIDITY
    if snapshot.risk_level in {"critical", "high"}:
        return VERDICT_UNSAFE
    if snapshot.depth_usd < snapshot.min_depth_usd:
        return VERDICT_THIN
    return VERDICT_FUNDED


def verdict_rank(snapshot: Snapshot) -> int:
    try:
        return VERDICT_ORDER.index(snapshot.verdict)
    except ValueError:
        return len(VERDICT_ORDER)


def summarize(snapshots: list[Snapshot], now: datetime) -> dict[str, object]:
    """What the whole feed really contained, in counting words.

    This is the honest answer to "show me new tokens": most of a "latest" feed is
    not tradable, and the summary is where that becomes a number instead of a
    feeling.
    """
    verdicts: dict[str, int] = {}
    for snapshot in snapshots:
        verdicts[snapshot.verdict] = verdicts.get(snapshot.verdict, 0) + 1
    ages = [age for age in (s.age_minutes(now) for s in snapshots) if age is not None]
    depths = [s.depth_usd for s in snapshots if s.pools]
    chains: dict[str, int] = {}
    for snapshot in snapshots:
        chains[snapshot.chain] = chains.get(snapshot.chain, 0) + 1
    sources: dict[str, int] = {}
    for snapshot in snapshots:
        key = "both" if snapshot.item.source == "both" else snapshot.item.source
        sources[key] = sources.get(key, 0) + 1

    return {
        "checked": len(snapshots),
        "verdicts": verdicts,
        "with_pool": sum(1 for s in snapshots if s.pools),
        "without_pool": sum(1 for s in snapshots if not s.pools),
        "funded": sum(1 for s in snapshots if s.verdict == VERDICT_FUNDED),
        "ready": sum(1 for s in snapshots if s.ready),
        "unsafe": sum(1 for s in snapshots if s.verdict == VERDICT_UNSAFE),
        "thin": sum(1 for s in snapshots if s.pools and s.depth_usd < s.min_depth_usd),
        "safety_known": sum(1 for s in snapshots if s.safety_status == "known"),
        "safety_unknown": sum(1 for s in snapshots if s.safety_status == "unknown"),
        "safety_skipped": sum(1 for s in snapshots if s.safety_status == "skipped"),
        "safety_unsupported": sum(1 for s in snapshots if s.safety_status == "unsupported"),
        "median_age_minutes": round(median(ages), 1) if ages else None,
        "min_age_minutes": round(min(ages), 1) if ages else None,
        "median_depth_usd": round(median(depths), 2) if depths else None,
        "chains": chains,
        "sources": sources,
        "promoted": sum(1 for s in snapshots if s.item.source != "profile"),
    }
