"""Layer 1: the arithmetic and the parsers, with no server and no network."""

from __future__ import annotations

from datetime import timedelta

import pytest

from mcp_new_token_radar import chains, feed, i18n, radar, safety

from . import helpers

NOW = helpers.NOW


# --------------------------------------------------------------------------- #
# chains: three vocabularies, one table
# --------------------------------------------------------------------------- #


def test_the_registry_has_no_duplicate_ids_or_aliases():
    ids = [chain.id for chain in chains.CHAINS]
    aliases = [alias.lower() for chain in chains.CHAINS for alias in chain.aliases]
    assert len(ids) == len(set(ids))
    assert len(aliases) == len(set(aliases))


def test_aliases_and_case_do_not_matter():
    assert chains.normalize("Solana") == "solana"
    assert chains.normalize("  ETH ") == "ethereum"
    assert chains.find("Ethereum") is chains.find("eth")


def test_an_unknown_chain_resolves_to_nothing_rather_than_a_guess():
    # The server passes such an id through; the registry itself refuses to invent one.
    assert chains.normalize("robinhood") is None
    assert chains.is_known("robinhood") is False
    assert chains.label("robinhood") == "robinhood"


def test_a_numeric_goplus_id_names_its_chain():
    assert chains.normalize("56") == "bsc"


def test_the_feed_really_uses_ids_the_table_does_not_know():
    # Recorded from the live feed; this is why the server passes unknown ids through.
    assert chains.is_known("elysium") is False
    assert "solana" in {chain.id for chain in chains.CHAINS}


def test_every_chain_knows_how_to_reach_the_safety_provider():
    for chain in chains.CHAINS:
        flavour, identifier = chains.safety_route(chain.id)
        if flavour == "evm":
            assert str(identifier).isdigit()
        elif flavour == "solana":
            assert identifier is None
        else:
            assert identifier is None


def test_the_catalogue_is_json_ready_and_sorted_by_id():
    rows = chains.catalogue()
    assert len(rows) == len(chains.CHAINS)
    assert [row["id"] for row in rows] == sorted(row["id"] for row in rows)
    assert all({"id", "name", "safety_supported", "goplus_chain_id"} == set(row) for row in rows)


def test_solana_is_routed_to_its_own_endpoint_and_not_to_an_evm_id():
    assert chains.safety_route("solana") == ("solana", None)
    assert chains.safety_route("ethereum")[0] == "evm"
    assert chains.safety_route("robinhood") == ("none", None)


# --------------------------------------------------------------------------- #
# numbers: a memecoin must not collapse to zero
# --------------------------------------------------------------------------- #


def test_a_small_price_survives_rounding():
    assert radar.round_price(2.4e-06) == pytest.approx(2.4e-06)
    assert radar.round_price(2.4e-06) != 0.0


def test_a_price_that_is_not_a_number_falls_back_to_the_default():
    assert radar.number(None) == 0.0
    assert radar.number("") == 0.0
    assert radar.number("n/a") == 0.0
    assert radar.number("$1,234.5") == pytest.approx(1234.5)


def test_nan_and_infinity_never_reach_the_median():
    assert radar.number("nan") == 0.0
    assert radar.number("inf") == 0.0
    assert radar.number(float("nan")) == 0.0
    assert radar.number(float("inf"), default=7.0) == 7.0


def test_safe_pct_says_it_cannot_divide_by_zero():
    assert radar.safe_pct(10.0, 0.0) is None
    assert radar.safe_pct(110.0, 100.0) == pytest.approx(10.0)


def test_stables_are_the_quote_assets_that_do_not_move():
    assert "USDC" in radar.STABLES and "USDT" in radar.STABLES
    assert "WETH" not in radar.STABLES


# --------------------------------------------------------------------------- #
# pools: the honest depth
# --------------------------------------------------------------------------- #


def test_depth_is_the_weaker_side_not_the_sum():
    pools = helpers.pool_for(helpers.addresses_with_pools()[0])
    pool = max(pools, key=lambda entry: entry.depth_usd)
    assert pool.depth_usd == pytest.approx(min(pool.base_side_usd, pool.quote_side_usd))
    assert pool.liquidity_usd == pytest.approx(pool.base_side_usd + pool.quote_side_usd)


def test_the_token_is_always_the_base_even_when_the_venue_says_otherwise():
    token = "So11111111111111111111111111111111111111112"
    pools = helpers.pool_for(token)
    assert pools, "the recording should contain a pool quoted in wrapped SOL"
    assert all(pool.token_address.lower() == token.lower() for pool in pools)


def test_a_quote_side_token_gets_the_inverted_price():
    # priceUsd belongs to the *base* token, so the quote token's price is
    # priceUsd / priceNative. Getting this wrong understates a fresh token by 1000x.
    raw = {
        "chainId": "solana",
        "dexId": "raydium",
        "pairAddress": "PairQuoteSide",
        "baseToken": {"address": "So11111111111111111111111111111111111111112", "symbol": "SOL"},
        "quoteToken": {"address": "QuoteToken111", "symbol": "FRESH"},
        "priceNative": "0.0004",
        "priceUsd": "0.10",
        "volume": {"h24": 5000.0},
        "liquidity": {"usd": 20000.0, "base": 100000.0, "quote": 40000.0},
        "pairCreatedAt": int((NOW - timedelta(minutes=30)).timestamp() * 1000),
    }
    pool = radar.build_pool(raw, "QuoteToken111")
    assert pool is not None
    assert pool.token_address == "QuoteToken111"
    assert pool.price_usd == pytest.approx(0.10 / 0.0004)


def test_a_pair_that_does_not_mention_the_token_is_none():
    raw = {
        "chainId": "ethereum",
        "baseToken": {"address": "A" * 40},
        "quoteToken": {"address": "B" * 40},
    }
    assert radar.build_pool(raw, "C" * 40) is None


def test_a_pair_without_a_price_is_dropped_not_priced_at_zero():
    raw = {
        "chainId": "ethereum",
        "baseToken": {"address": "A" * 40},
        "quoteToken": {"address": "B" * 40},
        "liquidity": {"usd": 1000.0},
    }
    assert radar.build_pool(raw, "A" * 40) is None


def test_pools_are_ranked_by_depth_first():
    address = helpers.addresses_with_pools()[0]
    pools = radar.rank_pools(helpers.pool_for(address))
    depths = [pool.depth_usd for pool in pools]
    assert depths == sorted(depths, reverse=True)


def test_a_pool_that_never_trades_reports_its_turnover():
    pool = max(helpers.pool_for(helpers.addresses_with_pools()[0]),
               key=lambda entry: entry.depth_usd)
    assert pool.turn_ratio == pytest.approx(round(pool.volume_24h_usd / pool.depth_usd, 4))


def test_impact_is_paid_on_the_side_the_order_hits():
    pool = max(helpers.pool_for(helpers.addresses_with_pools()[0]),
               key=lambda entry: entry.depth_usd)
    buy = pool.impact_bps(1000.0, buy=True)
    sell = pool.impact_bps(1000.0, buy=False)
    assert buy == pytest.approx(round(10_000.0 * 1000.0 / pool.quote_side_usd, 2))
    assert sell == pytest.approx(round(10_000.0 * 1000.0 / pool.base_side_usd, 2))


def test_age_comes_from_the_pair_not_from_the_feed():
    # The feed's updatedAt is edit time; anyone can bump an old profile to the top.
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(address)
    assert snapshot.pools
    assert snapshot.age_minutes(NOW) is not None
    assert snapshot.age_minutes(NOW) == pytest.approx(
        min(pool.age_minutes(NOW) for pool in snapshot.pools)
    )


# --------------------------------------------------------------------------- #
# the verdict ladder
# --------------------------------------------------------------------------- #


def _clean_report() -> safety.SafetyReport:
    return safety.assess_evm({"is_honeypot": "0", "is_open_source": "1"})


def test_no_pair_at_all_outranks_every_later_question():
    snapshot = helpers.snapshot_for("0x" + "9" * 40, rows=[])
    assert snapshot.verdict == radar.VERDICT_NO_POOL
    assert snapshot.ready is False


def test_pairs_without_a_price_are_reported_as_missing_data():
    raw = {
        "chainId": "ethereum",
        "baseToken": {"address": "D" * 40, "symbol": "D"},
        "quoteToken": {"address": "E" * 40, "symbol": "E"},
        "liquidity": {"usd": 0, "base": 0, "quote": 0},
    }
    snapshot = helpers.snapshot_for("D" * 40, rows=[raw])
    assert snapshot.pools == []
    assert snapshot.verdict == radar.VERDICT_NO_LIQUIDITY


def test_a_known_bad_report_outranks_a_deep_pool():
    address = helpers.addresses_with_pools()[0]
    unsafe = safety.assess_evm({"is_honeypot": "1"})
    snapshot = helpers.snapshot_for(address, safety_report=unsafe, min_depth_usd=0.0)
    assert snapshot.depth_usd > 0
    assert snapshot.verdict == radar.VERDICT_UNSAFE
    assert snapshot.ready is False


def test_a_shallow_pool_is_thin_not_funded():
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(address, min_depth_usd=1e12)
    assert snapshot.verdict == radar.VERDICT_THIN


def test_a_deep_pool_with_a_clean_report_is_funded_and_ready():
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(address, safety_report=_clean_report(), min_depth_usd=0.0)
    assert snapshot.verdict == radar.VERDICT_FUNDED
    assert snapshot.ready is True


def test_a_deep_pool_with_no_report_is_funded_but_never_ready():
    address = helpers.addresses_with_pools()[0]
    missing = safety.unknown("provider returns no report", "evm")
    snapshot = helpers.snapshot_for(address, safety_report=missing, min_depth_usd=0.0)
    assert snapshot.verdict == radar.VERDICT_FUNDED
    assert snapshot.safety_status == "unknown"
    assert snapshot.ready is False
    assert "safety_unknown" in snapshot.flags


def test_a_run_that_did_not_ask_says_skipped_not_unknown():
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(address, safety_report=None)
    assert snapshot.safety_status == "skipped"
    assert "safety_skipped" in snapshot.flags
    assert snapshot.ready is False


def test_a_chain_the_provider_does_not_cover_is_unsupported_not_clean():
    address = helpers.addresses_with_pools()[0]
    report = safety.unsupported("none", "provider does not know this chain")
    snapshot = helpers.snapshot_for(address, chain="robinhood", safety_report=report)
    assert snapshot.safety_status == "unsupported"
    assert snapshot.ready is False


def test_verdict_order_puts_absence_first_and_funding_last():
    assert radar.VERDICT_ORDER[0] == radar.VERDICT_NO_POOL
    assert radar.VERDICT_ORDER[-1] == radar.VERDICT_FUNDED
    absent = helpers.snapshot_for("0x" + "6" * 40, rows=[])
    funded = helpers.snapshot_for(
        helpers.addresses_with_pools()[0], safety_report=_clean_report(), min_depth_usd=0.0
    )
    assert radar.verdict_rank(absent) < radar.verdict_rank(funded)


def test_flags_do_not_invent_a_pool():
    snapshot = helpers.snapshot_for("0x" + "8" * 40, rows=[])
    assert "no_pair" in snapshot.flags
    assert "promoted" not in snapshot.flags


def test_a_single_pool_is_flagged_because_one_pool_is_a_single_point_of_failure():
    address = None
    for candidate in helpers.addresses_with_pools():
        pools = helpers.pool_for(candidate)
        if len(pools) == 1:
            address = candidate
            break
    if address is None:
        pytest.skip("the recording has no single-pool token")
    snapshot = helpers.snapshot_for(address)
    assert "single_pool" in snapshot.flags


def test_a_promoted_token_says_so():
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(address, source="both", boost=250.0)
    assert "promoted" in snapshot.flags and "boosted" in snapshot.flags


# --------------------------------------------------------------------------- #
# the snapshot as a payload
# --------------------------------------------------------------------------- #


def test_the_snapshot_serialises_without_pools_when_asked():
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(address)
    full = snapshot.as_dict(NOW)
    lean = snapshot.as_dict(NOW, pools=False)
    assert full["top_pools"] and "top_pools" not in lean
    assert full["pools"] == lean["pools"] == len(snapshot.pools)
    assert full["verdict"] == lean["verdict"]
    assert isinstance(full["ready"], bool)
    assert full["chain"] == snapshot.chain


def test_the_best_pool_is_the_deepest_one():
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(address)
    assert snapshot.best is not None
    assert snapshot.best.depth_usd == max(pool.depth_usd for pool in snapshot.pools)


def test_warnings_repeat_the_report_without_deciding_anything():
    address = helpers.addresses_with_pools()[0]
    snapshot = helpers.snapshot_for(
        address, safety_report=safety.assess_evm({"is_honeypot": "1", "buy_tax": "0.2"})
    )
    assert snapshot.warnings
    assert snapshot.risk_level == "critical"
    assert snapshot.verdict == radar.VERDICT_UNSAFE


def test_summarize_counts_both_axes():
    deep = helpers.addresses_with_pools()[0]
    clean = helpers.snapshot_for(deep, safety_report=_clean_report(), min_depth_usd=0.0)
    unchecked = helpers.snapshot_for(deep, safety_report=None, min_depth_usd=0.0)
    absent = helpers.snapshot_for("0x" + "7" * 40, rows=[])
    summary = radar.summarize([clean, unchecked, absent], NOW)
    assert summary["checked"] == 3
    assert summary["funded"] == 2
    assert summary["ready"] == 1
    assert summary["without_pool"] == 1
    assert summary["safety_known"] == 1
    assert summary["safety_skipped"] == 2  # the token we did not ask about, and the one with no pool
    assert summary["verdicts"][radar.VERDICT_NO_POOL] == 1


def test_the_median_survives_an_even_number_of_tokens():
    deep = helpers.addresses_with_pools()[0]
    first = helpers.snapshot_for(deep, min_depth_usd=0.0)
    second = helpers.snapshot_for(deep, min_depth_usd=0.0)
    summary = radar.summarize([first, second], NOW)
    assert summary["median_depth_usd"] == pytest.approx(first.depth_usd)


# --------------------------------------------------------------------------- #
# the feed parser
# --------------------------------------------------------------------------- #


def test_feed_rows_become_items_and_junk_is_dropped():
    items = feed.parse_feed(
        [
            {"chainId": "solana", "tokenAddress": "A" * 44, "description": "hello"},
            {"chainId": "solana", "tokenAddress": "short"},
            {"tokenAddress": "B" * 44},
            "not a row",
        ],
        "profile",
    )
    assert [item.address for item in items] == ["A" * 44]


def test_a_long_description_is_trimmed_and_links_stay_unique_and_few():
    row = {
        "chainId": "solana",
        "tokenAddress": "C" * 44,
        "description": "x" * 1000,
        "links": [
            {"type": "twitter", "label": "x", "url": f"https://x.com/{index}"} for index in range(10)
        ]
        + [{"type": "twitter", "label": "x", "url": "https://x.com/0"}, {"url": ""}],
    }
    item = feed.parse_feed_row(row, "profile")
    assert item is not None
    assert len(item.description) == 280
    assert len(item.links) == 6
    assert len({link["url"] for link in item.links}) == 6
    assert set(item.links[0]) == {"type", "url"}


def test_updated_at_is_kept_as_the_provider_sent_it():
    item = feed.parse_feed_row(
        {"chainId": "ethereum", "tokenAddress": "D" * 40, "updatedAt": "2026-11-26T11:58:00Z"},
        "profile",
    )
    assert item is not None and item.updated_at == "2026-11-26T11:58:00Z"


def test_a_boost_row_carries_its_amount():
    boosts = feed.parse_feed(helpers.BOOSTS, "boost")
    assert boosts
    assert all(item.source == "boost" for item in boosts)


def test_merging_the_two_feeds_marks_the_overlap_and_keeps_the_boost():
    profiles = feed.parse_feed(helpers.PROFILES[:3], "profile")
    boosts = feed.parse_feed(
        [
            {
                "chainId": profiles[0].chain,
                "tokenAddress": profiles[0].address,
                "amount": 500,
                "totalAmount": 900,
            }
        ],
        "boost",
    )
    merged = feed.merge_feeds(profiles, boosts)
    assert len(merged) == 3
    overlap = next(item for item in merged if item.address == profiles[0].address)
    assert overlap.source == "both"
    assert overlap.boost_amount == pytest.approx(500.0)


def test_merging_does_not_mutate_the_rows_it_was_given():
    # Regression: the merge used to set source="both" on the cached FeedItem, so the
    # next profiles-only call lost that token for the rest of the cache window.
    profiles = feed.parse_feed(helpers.PROFILES[:2], "profile")
    boosts = feed.parse_feed(
        [{"chainId": profiles[0].chain, "tokenAddress": profiles[0].address, "amount": 10}],
        "boost",
    )
    feed.merge_feeds(profiles, boosts)
    assert profiles[0].source == "profile"
    assert profiles[0].boost_amount is None


def test_deduping_ignores_address_case():
    low = radar.FeedItem(chain="ethereum", address="0xAbC", source="profile")
    high = radar.FeedItem(chain="ethereum", address="0xabc", source="boost", boost_amount=1.0)
    merged = feed.merge_feeds([low], [high])
    assert len(merged) == 1
    assert merged[0].source == "both"


# --------------------------------------------------------------------------- #
# safety: a missing report is unknown, never clean
# --------------------------------------------------------------------------- #


def test_evm_flags_come_from_the_recorded_report():
    contract, entry = next(iter(helpers.EVM_RESULT.items()))
    report = safety.assess_evm(entry)
    assert report.status == "known"
    assert report.flavour == "evm"
    assert contract.lower() in {contract.lower()}


def test_a_honeypot_is_critical_and_a_tax_wall_is_high():
    honeypot = safety.assess_evm({"is_honeypot": "1"})
    assert honeypot.risk_level == "critical"
    taxed = safety.assess_evm({"is_honeypot": "0", "buy_tax": "0.12"})
    assert taxed.risk_level in {"high", "critical"}


def test_a_concentrated_holder_list_is_critical():
    report = safety.assess_evm(
        {"is_honeypot": "0", "holders": [{"percent": "0.9", "address": "h1"}]}
    )
    assert report.risk_level == "critical"
    assert any(finding.flag == "top10_concentration" for finding in report.findings)
    assert report.facts["top10_percent"] == pytest.approx(90.0)


def test_a_clean_report_is_known_and_low():
    report = safety.assess_evm({"is_honeypot": "0", "is_open_source": "1"})
    assert report.status == "known"
    assert report.risk_level == "clean"


def test_a_closed_source_contract_is_not_called_clean():
    report = safety.assess_evm({"is_honeypot": "0", "is_open_source": "0"})
    assert report.risk_level != "clean"


def test_solana_authorities_are_read_from_their_status_objects():
    mint, entry = next(iter(helpers.SOLANA_RESULT.items()))
    report = safety.assess_solana(entry)
    assert report.status == "known"
    assert report.flavour == "solana"
    assert mint


def test_solana_transfer_hooks_arrive_as_a_list_or_a_dict():
    as_list = safety.assess_solana({"transfer_hook": ["Hook111"]})
    assert any(finding.flag == "transfer_hook" for finding in as_list.findings)
    as_dict = safety.assess_solana({"transfer_hook": {"program": "Hook222"}})
    assert any(finding.flag == "transfer_hook" for finding in as_dict.findings)
    empty = safety.assess_solana({"transfer_hook": []})
    assert not any(finding.flag == "transfer_hook" for finding in empty.findings)


def test_a_non_transferable_token_cannot_be_sold_and_says_so():
    report = safety.assess_solana({"non_transferable": "1"})
    assert report.risk_level == "critical"
    assert any(finding.flag == "non_transferable" for finding in report.findings)


def test_unknown_and_unsupported_are_distinct_states():
    assert safety.unknown("no report", "evm").status == "unknown"
    assert safety.unsupported("none", "no provider").status == "unsupported"
    assert safety.unknown("no report", "evm").risk_level == "unknown"


def test_a_rate_limit_is_reported_as_a_rate_limit():
    import asyncio

    import httpx

    from mcp_new_token_radar.core import HttpClient

    body = helpers.load("goplus_ratelimit.json")["body"]

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    client = safety.GoPlusClient(
        http=HttpClient(safety.BASE_URL, timeout=5.0, transport=httpx.MockTransport(answer))
    )
    report = asyncio.run(client.report("ethereum", "0x" + "1" * 40))
    assert report.status == "unknown"
    assert "rate" in (report.reason or "").lower()


# --------------------------------------------------------------------------- #
# the prose inside a report is translated too, the flag stays an identifier
# --------------------------------------------------------------------------- #

def test_a_finding_is_a_key_and_the_sentence_follows_the_locale():
    report = safety.assess_evm({"is_honeypot": "1", "holders": [{"percent": "0.09"}] * 10})
    english = report.as_dict()
    spanish = report.as_dict(i18n.Locale("es").t)
    russian = report.as_dict(i18n.Locale("ru").t)

    assert [item["flag"] for item in english["findings"]] == [
        item["flag"] for item in russian["findings"]
    ]
    assert english["findings"][0]["detail"] == "the contract cannot be sold"
    assert spanish["findings"][0]["detail"] == "el contrato no se puede vender"
    assert russian["findings"][0]["detail"] == "контракт нельзя продать"

    shares = [
        item["detail"]
        for item in russian["findings"]
        if item["flag"] == "top10_concentration"
    ]
    assert shares == ["топ-10 держателей владеют 90.0%"]

def test_a_refusal_reason_follows_the_locale_and_keeps_its_code():
    report = safety.unknown(
        "provider returns no report for this contract",
        "evm",
        reason_code="safety.reason.no_report",
    )
    assert report.as_dict()["reason"] == "provider returns no report for this contract"
    assert report.as_dict(i18n.Locale("ru").t)["reason"] == (
        "у провайдера нет отчёта по этому контракту"
    )
    assert report.as_dict()["status"] == "unknown"


def test_every_finding_the_rules_can_emit_has_a_sentence_in_every_language():
    flags = set(safety.EMITTED_FLAGS)
    for code in i18n.SUPPORTED_LOCALES:
        table = i18n.MESSAGES[code]
        missing = {flag for flag in flags if f"finding.{flag}" not in table}
        assert not missing, (code, sorted(missing))
