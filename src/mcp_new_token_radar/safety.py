"""GoPlus token security, read the way a radar needs it: findings, never a score.

Two different APIs hide behind one provider. EVM chains answer
``/api/v1/token_security/{chain_id}`` with contract capabilities (honeypot, tax,
proxy, blacklist); Solana answers ``/api/v1/solana/token_security`` with mint
authorities (mintable, freezable, closable, transfer hook). Reusing the EVM rules
for Solana would report a freezable mint as clean, so the two are assessed by
separate rule tables and the payload says which one ran.

The doctrine is the same in both: **a field that is missing is ``unknown``, not
``clean``.** GoPlus knows a few thousand tokens and the feed produces thousands a
day, so most of what a radar sees comes back empty — and calling that safe is the
one mistake this app must never make.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import chains
from .core import HttpClient, TTLCache, UpstreamError

BASE_URL = "https://api.gopluslabs.io"
SAFETY_TTL = 300.0
SEVERITIES = ("critical", "high", "medium", "low", "info")
SEVERITY_ORDER = {name: index for index, name in enumerate(SEVERITIES)}

# GoPlus answer codes that mean something other than "here is the report".
_UNSUPPORTED_CODE = "2022"
_RATE_LIMIT_CODES = {"4029", "429"}


@dataclass
class Finding:
    """One rule that fired.

    ``detail`` is the English sentence; ``params`` carries the numbers so the
    caller can render the same finding in another language without re-parsing it.
    """

    flag: str
    severity: str
    detail: str = ""
    params: dict[str, object] = field(default_factory=dict)

    @property
    def detail_key(self) -> str:
        return f"finding.{self.flag}"

    def as_dict(self, t: object | None = None) -> dict[str, str]:
        detail = self.detail
        if t is not None:
            detail = t(self.detail_key, **self.params)  # type: ignore[operator]
        return {"flag": self.flag, "severity": self.severity, "detail": detail}


@dataclass
class SafetyReport:
    """What GoPlus said, in one shape for both flavours of chain."""

    status: str = "unknown"
    flavour: str = "none"
    risk_level: str = "unknown"
    findings: list[Finding] = field(default_factory=list)
    facts: dict[str, object] = field(default_factory=dict)
    reason: str | None = None
    reason_code: str | None = None
    reason_params: dict[str, object] = field(default_factory=dict)

    def warnings(self, t: object | None = None) -> list[dict[str, str]]:
        return [finding.as_dict(t) for finding in self.findings]

    @property
    def worst(self) -> str:
        if not self.findings:
            return "clean" if self.status == "known" else "unknown"
        return min((f.severity for f in self.findings), key=lambda s: SEVERITY_ORDER[s])

    def as_dict(self, t: object | None = None) -> dict[str, object]:
        reason = self.reason
        if t is not None and self.reason_code:
            reason = t(self.reason_code, **self.reason_params)  # type: ignore[operator]
        payload: dict[str, object] = {
            "status": self.status,
            "flavour": self.flavour,
            "risk_level": self.risk_level,
            "findings": self.warnings(t),
            "facts": self.facts,
        }
        if reason:
            payload["reason"] = reason
        return payload


def _flag(value: object) -> bool:
    """GoPlus sends flags as the strings "0" and "1", and sometimes as booleans."""
    if isinstance(value, bool):
        return value
    return str(value).strip() == "1"


def _percent(value: object) -> float | None:
    """A share that arrives as a fraction ("0.42") and is reported as a percent."""
    try:
        if value is None or value == "":
            return None
        return round(100.0 * float(value), 4)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Rule tables
# --------------------------------------------------------------------------- #

EVM_RULES: tuple[tuple[str, str, str], ...] = (
    ("is_honeypot", "critical", "the contract cannot be sold"),
    ("cannot_sell_all", "critical", "the contract cannot sell its whole balance"),
    ("cannot_buy", "critical", "the contract cannot be bought"),
    ("hidden_owner", "high", "ownership can be taken back through a hidden owner"),
    ("can_take_back_ownership", "high", "the owner can reclaim ownership after renouncing"),
    ("selfdestruct", "high", "the contract can delete itself"),
    ("transfer_pausable", "high", "transfers can be paused for everyone"),
    ("personal_slippage_modifiable", "high", "the owner can raise the tax on one holder"),
    ("is_blacklisted", "high", "the contract can blacklist a holder"),
    ("external_call", "high", "transfers call code outside the contract"),
    ("is_proxy", "medium", "the logic can be replaced behind a proxy"),
    ("slippage_modifiable", "medium", "the tax can be changed after launch"),
    ("trading_cooldown", "medium", "the contract enforces a cooldown between trades"),
    ("is_airdrop_scam", "medium", "the contract has been used for an airdrop scam"),
    ("is_open_source", "medium", "the source is not verified"),
)

SOLANA_RULES: tuple[tuple[str, str, str], ...] = (
    ("non_transferable", "critical", "the mint cannot be transferred at all"),
    ("balance_mutable_authority", "critical", "an authority can rewrite any balance"),
    ("freezable", "high", "an authority can freeze any holder"),
    ("mintable", "high", "an authority can mint unlimited supply"),
    ("closable", "medium", "the mint account can be closed"),
    ("metadata_mutable", "medium", "the name and logo can still be changed"),
    ("transfer_hook", "high", "transfers run an arbitrary on-chain program"),
)

# Flags whose "1" is the dangerous state; the rest are judged below.
_NEGATED = {"is_open_source"}

#: Every flag a report can carry — the rule tables plus the ones computed by hand.
#: The message catalogue is checked against this, so no flag can be left without a
#: sentence in some language.
EMITTED_FLAGS: tuple[str, ...] = tuple(
    sorted(
        {name for name, _, _ in (*EVM_RULES, *SOLANA_RULES)}
        | {
            "buy_tax",
            "sell_tax",
            "top10_concentration",
            "owner_share",
            "creator_share",
            "trust_list",
            "transfer_fee",
        }
    )
)


def assess_evm(entry: dict) -> SafetyReport:
    findings: list[Finding] = []
    for name, severity, detail in EVM_RULES:
        if name not in entry:
            continue
        present = _flag(entry.get(name))
        if name in _NEGATED:
            present = not present
        if present:
            findings.append(Finding(name, severity, detail))

    buy_tax = _percent(entry.get("buy_tax"))
    sell_tax = _percent(entry.get("sell_tax"))
    for label, value in (("buy_tax", buy_tax), ("sell_tax", sell_tax)):
        side = "buy" if label == "buy_tax" else "sell"
        if value is not None and value >= 10.0:
            findings.append(
                Finding(
                    label,
                    "high",
                    f"{value:.2f}% tax on every {side}",
                    {"value": f"{value:.2f}"},
                )
            )
        elif value is not None and value >= 5.0:
            findings.append(
                Finding(
                    label,
                    "medium",
                    f"{value:.2f}% tax on every {side}",
                    {"value": f"{value:.2f}"},
                )
            )

    holders = entry.get("holders") or []
    top10 = 0.0
    for holder in holders[:10]:
        share = _percent(holder.get("percent"))
        if share:
            top10 += share
    if top10 >= 80.0:
        findings.append(
            Finding(
                "top10_concentration",
                "critical",
                f"top 10 holders own {top10:.1f}%",
                {"share": f"{top10:.1f}"},
            )
        )
    elif top10 >= 50.0:
        findings.append(
            Finding(
                "top10_concentration",
                "high",
                f"top 10 holders own {top10:.1f}%",
                {"share": f"{top10:.1f}"},
            )
        )

    owner_share = _percent(entry.get("owner_percent"))
    if owner_share is not None and owner_share >= 10.0:
        findings.append(
            Finding(
                "owner_share",
                "high",
                f"the owner holds {owner_share:.1f}%",
                {"share": f"{owner_share:.1f}"},
            )
        )
    creator_share = _percent(entry.get("creator_percent"))
    if creator_share is not None and creator_share >= 10.0:
        findings.append(
            Finding(
                "creator_share",
                "medium",
                f"the creator holds {creator_share:.1f}%",
                {"share": f"{creator_share:.1f}"},
            )
        )

    if _flag(entry.get("trust_list")):
        findings.append(Finding("trust_list", "info", "listed on the provider's trust list"))

    facts = {
        "holder_count": _as_int(entry.get("holder_count")),
        "top10_percent": round(top10, 4) if holders else None,
        "owner_address": entry.get("owner_address") or None,
        "buy_tax_percent": buy_tax,
        "sell_tax_percent": sell_tax,
        "open_source": _flag(entry.get("is_open_source")),
        "mintable": _flag(entry.get("is_mintable")),
        "lp_holder_count": _as_int(entry.get("lp_holder_count")),
        "token_name": entry.get("token_name") or None,
        "token_symbol": entry.get("token_symbol") or None,
    }
    report = SafetyReport(status="known", flavour="evm", findings=findings, facts=facts)
    report.risk_level = report.worst
    return report


def assess_solana(entry: dict) -> SafetyReport:
    findings: list[Finding] = []
    for name, severity, detail in SOLANA_RULES:
        value = entry.get(name)
        if value is None:
            continue
        if isinstance(value, dict):
            if name in {"transfer_hook"}:
                present = bool(value.get("address") or value.get("program"))
            else:
                present = _flag(value.get("status"))
        elif isinstance(value, (list, tuple)):
            # transfer_hook arrives as [] or ["Program..."] depending on the token
            present = bool(value)
        else:
            present = _flag(value)
        if present:
            findings.append(Finding(name, severity, detail))

    transfer_fee = entry.get("transfer_fee") or {}
    if isinstance(transfer_fee, dict):
        for pair in transfer_fee.get("fee_config") or []:
            bps = pair.get("fee_bps") if isinstance(pair, dict) else None
            try:
                fee = float(bps) / 100.0 if bps is not None else None
            except (TypeError, ValueError):
                fee = None
            if fee is not None and fee > 0:
                findings.append(
                    Finding(
                        "transfer_fee",
                        "high",
                        f"{fee:.2f}% fee on every transfer",
                        {"value": f"{fee:.2f}"},
                    )
                )
                break

    creators = entry.get("creators") or []
    holder_count = _as_int(entry.get("holder_count"))
    facts = {
        "holder_count": holder_count,
        "total_supply": _as_int(entry.get("total_supply")),
        "creators": [
            {"address": c.get("address"), "percent": _percent(c.get("percent"))}
            for c in creators[:3]
            if isinstance(c, dict)
        ],
        "trusted_token": _flag(entry.get("trusted_token")),
        "mintable": _flag((entry.get("mintable") or {}).get("status"))
        if isinstance(entry.get("mintable"), dict)
        else None,
        "freezable": _flag((entry.get("freezable") or {}).get("status"))
        if isinstance(entry.get("freezable"), dict)
        else None,
        "token_name": (entry.get("metadata") or {}).get("name"),
        "token_symbol": (entry.get("metadata") or {}).get("symbol"),
    }
    report = SafetyReport(status="known", flavour="solana", findings=findings, facts=facts)
    report.risk_level = report.worst
    return report


def _as_int(value: object) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def unsupported(
    flavour: str = "none",
    reason: str = "no safety provider covers this chain",
    reason_code: str = "safety.reason.no_provider",
) -> SafetyReport:
    return SafetyReport(
        status="unsupported",
        flavour=flavour,
        risk_level="unknown",
        reason=reason,
        reason_code=reason_code,
    )


def unknown(
    reason: str,
    flavour: str = "none",
    reason_code: str = "safety.reason.no_report",
    params: dict[str, object] | None = None,
) -> SafetyReport:
    return SafetyReport(
        status="unknown",
        flavour=flavour,
        risk_level="unknown",
        reason=reason,
        reason_code=reason_code,
        reason_params=dict(params or {}),
    )


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #


class GoPlusClient:
    """One cached call per (chain, address); the free tier is 30 requests a minute."""

    def __init__(self, http: HttpClient | None = None, transport: object = None) -> None:
        self._http = http or HttpClient(BASE_URL, timeout=15.0, transport=transport)
        self._cache = TTLCache()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _fetch(self, path: str, address: str) -> dict | None:
        payload = await self._http.get_json(path, {"contract_addresses": address}, attempts=2)
        if not isinstance(payload, dict):
            raise UpstreamError("bad_payload", "unexpected payload type")
        code = str(payload.get("code"))
        if code in _RATE_LIMIT_CODES:
            raise UpstreamError("rate_limited", "provider is rate limiting", status=429,
                                retriable=True)
        if code == _UNSUPPORTED_CODE:
            raise UpstreamError("unsupported_chain", "provider does not know this chain")
        if code != "1":
            raise UpstreamError("provider_error", str(payload.get("message") or code))
        result = payload.get("result") or {}
        if not isinstance(result, dict):
            return None
        # EVM keys come back lower-cased, Solana mints keep their base58 case, so
        # a plain .get(address.lower()) silently misses every Solana report.
        for key in (address, address.lower(), address.upper()):
            if key in result:
                return result[key]
        for key, value in result.items():
            if str(key).lower() == address.lower():
                return value
        return None

    async def report(self, chain: str, address: str) -> SafetyReport:
        """Route one contract to the right provider endpoint and assess it."""
        flavour, chain_id = chains.safety_route(chain)
        if flavour == "none":
            return unsupported(flavour, "no safety provider covers this chain")

        async def _load() -> dict | None:
            if flavour == "solana":
                return await self._fetch("/api/v1/solana/token_security", address)
            return await self._fetch(f"/api/v1/token_security/{chain_id}", address)

        try:
            entry = await self._cache.get_or_set(f"{flavour}:{chain}:{address.lower()}",
                                                 SAFETY_TTL, _load)
        except UpstreamError as exc:
            if exc.code == "unsupported_chain":
                return unsupported(
                    flavour,
                    "provider does not know this chain",
                    reason_code="safety.reason.unknown_chain",
                )
            if exc.code == "rate_limited":
                return unknown(
                    "provider is rate limiting this address, try again in a minute",
                    flavour,
                    reason_code="safety.reason.rate_limited",
                )
            return unknown(
                f"provider did not answer ({exc.code})",
                flavour,
                reason_code="safety.reason.no_answer",
                params={"code": exc.code},
            )

        if not entry:
            return unknown(
                "provider returns no report for this contract",
                flavour,
                reason_code="safety.reason.no_report",
            )
        return assess_solana(entry) if flavour == "solana" else assess_evm(entry)


__all__ = [
    "Finding",
    "GoPlusClient",
    "SafetyReport",
    "assess_evm",
    "assess_solana",
    "unsupported",
    "unknown",
]
