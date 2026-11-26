"""Chain identifiers on both sides of the wire, and the names a model can read.

Three vocabularies meet in this app and none of them matches the others:

* **DexScreener** speaks lower-case string ids (``ethereum``, ``bsc``, ``solana``).
* **GoPlus** speaks numeric ids for EVM chains (``1``, ``56``, ``8453``) and a
  separate endpoint with no id at all for Solana.
* **A person** types ``eth``, ``bnb``, ``arb`` or ``SOL``.

The feed is the authority on what a chain is called: whatever string arrives in
``chainId`` is accepted as-is, and a chain that is missing from this table is
reported as *unknown* rather than rejected. That matters because the feed keeps
adding networks (``robinhood``, ``elysium``) that no table would predict, and a
radar that refuses to show a token because its network is new is a broken radar.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Chain:
    """One network as the three vocabularies know it."""

    id: str
    name: str
    goplus: str | None
    flavour: str
    aliases: tuple[str, ...] = ()

    @property
    def safety_supported(self) -> bool:
        return self.flavour in {"evm", "solana"}


CHAINS: tuple[Chain, ...] = (
    Chain("ethereum", "Ethereum", "1", "evm", ("eth", "erc20", "mainnet")),
    Chain("bsc", "BNB Smart Chain", "56", "evm", ("bnb", "binance", "bep20", "bnbchain")),
    Chain("solana", "Solana", None, "solana", ("sol", "spl")),
    Chain("base", "Base", "8453", "evm", ("basechain",)),
    Chain("polygon", "Polygon", "137", "evm", ("matic", "polygon-pos")),
    Chain("arbitrum", "Arbitrum", "42161", "evm", ("arb", "arbitrum-one")),
    Chain("optimism", "Optimism", "10", "evm", ("op", "optimism-mainnet")),
    Chain("avalanche", "Avalanche", "43114", "evm", ("avax",)),
    Chain("fantom", "Fantom", "250", "evm", ("ftm",)),
    Chain("cronos", "Cronos", "25", "evm", ("cro",)),
    Chain("gnosis", "Gnosis", "100", "evm", ("xdai",)),
    Chain("linea", "Linea", "59144", "evm", ()),
    Chain("mantle", "Mantle", "5000", "evm", ()),
    Chain("zksync", "zkSync Era", "324", "evm", ("zksync-era",)),
    Chain("scroll", "Scroll", "534352", "evm", ()),
    Chain("blast", "Blast", "81457", "evm", ()),
    Chain("sonic", "Sonic", "146", "evm", ()),
    Chain("moonbeam", "Moonbeam", "1284", "evm", ()),
    Chain("celo", "Celo", "42220", "evm", ()),
    Chain("pulsechain", "PulseChain", None, "other", ("pls",)),
    Chain("tron", "Tron", None, "other", ("trx",)),
    Chain("sui", "Sui", None, "other", ()),
    Chain("ton", "TON", None, "other", ("the-open-network",)),
    Chain("hyperliquid", "HyperEVM", None, "other", ("hyperevm",)),
)

BY_ID = {chain.id: chain for chain in CHAINS}
BY_ALIAS = {chain.id: chain for chain in CHAINS}
for _chain in CHAINS:
    for _alias in _chain.aliases:
        BY_ALIAS[_alias] = _chain

GOPLUS_NAMES = {chain.goplus: chain.name for chain in CHAINS if chain.goplus}


def find(raw: str | None) -> Chain | None:
    """Resolve a user-supplied chain name, or return ``None`` for anything unknown."""
    if not raw:
        return None
    key = str(raw).strip().lower().replace(" ", "").replace("_", "-")
    found = BY_ALIAS.get(key)
    if found is not None:
        return found
    # A numeric GoPlus id is a legitimate way to name an EVM chain.
    for chain in CHAINS:
        if chain.goplus and str(chain.goplus) == key:
            return chain
    return None


def normalize(raw: str | None) -> str | None:
    """The canonical DexScreener id for a user-supplied chain, if we recognise it."""
    chain = find(raw)
    return chain.id if chain else None


def chain_name(chain_id: str | None) -> str | None:
    """A human name for a GoPlus chain id, for the safety payload."""
    if not chain_id:
        return None
    return GOPLUS_NAMES.get(str(chain_id))


def label(chain_id: str | None) -> str:
    """A human name for a DexScreener chain id, falling back to the raw id."""
    if not chain_id:
        return "unknown"
    chain = BY_ID.get(str(chain_id))
    return chain.name if chain else str(chain_id)


def is_known(chain_id: str | None) -> bool:
    return bool(chain_id) and str(chain_id) in BY_ID


def safety_route(chain_id: str | None) -> tuple[str, str | None]:
    """How to ask GoPlus about a chain: ``(flavour, id)``.

    ``flavour`` is ``evm``, ``solana`` or ``none``. The Solana API takes no chain
    id at all, and an unknown EVM chain has no id either, so both come back with
    ``None`` in the second slot.
    """
    chain = BY_ID.get(str(chain_id)) if chain_id else None
    if chain is None:
        return "none", None
    if chain.flavour == "solana":
        return "solana", None
    if chain.goplus:
        return "evm", chain.goplus
    return "none", None


def catalogue() -> list[dict[str, object]]:
    """Every chain we can name, for the ``list_chains`` tool."""
    return [
        {
            "id": chain.id,
            "name": chain.name,
            "safety_supported": chain.safety_supported,
            "goplus_chain_id": chain.goplus,
        }
        for chain in sorted(CHAINS, key=lambda entry: entry.id)
    ]
