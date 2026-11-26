"""Layer 2: the four tools through a real MCP session, answered from the recording."""

from __future__ import annotations

import pytest

from mcp_new_token_radar import chains, radar, safety
from mcp_new_token_radar.server import TOOL_NAMES

from . import helpers


async def test_the_four_tools_are_registered_with_their_annotations():
    server = helpers.make_server("en")
    tools = await server.list_tools()
    assert tuple(tool.name for tool in tools) == TOOL_NAMES
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.readOnlyHint is True
        assert tool.description and len(tool.description) > 40


async def test_the_instructions_are_replaced_by_the_locale():
    texts = {}
    for locale in ("en", "es", "ru"):
        tools = await helpers.make_server(locale).list_tools()
        texts[locale] = tools[0].description
    assert len(set(texts.values())) == 3, "each language needs its own tool description"


# --------------------------------------------------------------------------- #
# new_tokens
# --------------------------------------------------------------------------- #


async def test_new_tokens_returns_the_feed_with_both_axes():
    payload = await helpers.call_tool("new_tokens", {"limit": 30})
    assert payload["status"] == "ok"
    assert payload["feed"]["source"] == "profiles"
    assert payload["feed"]["checked"] == len(helpers.PROFILES)
    assert payload["items"]
    for row in payload["items"]:
        assert set(row) >= {"chain", "address", "verdict", "ready", "safety_status", "flags"}
        assert row["verdict"] in radar.VERDICT_ORDER
        assert isinstance(row["ready"], bool)


async def test_new_tokens_is_ordered_by_measured_age_and_puts_unknown_age_last():
    payload = await helpers.call_tool("new_tokens", {"limit": 30})
    ages = [row["age_minutes"] for row in payload["items"]]
    measured = [age for age in ages if age is not None]
    assert measured == sorted(measured)
    tail = ages[len(measured):]
    assert all(age is None for age in tail)


async def test_asking_for_safety_is_off_by_default_and_says_so():
    payload = await helpers.call_tool("new_tokens", {})
    assert {row["safety_status"] for row in payload["items"]} == {"skipped"}
    assert any("not checked" in note for note in payload["notes"])
    assert payload["summary"]["safety_skipped"] == payload["summary"]["checked"]


async def test_asking_for_safety_checks_the_token_and_never_calls_unknown_clean():
    feed_client = helpers.FixtureFeed()
    safety_client = helpers.FixtureSafety()
    payload = await helpers.call_tool(
        "new_tokens", {"with_safety": True, "limit": 5},
        feed_client=feed_client, safety_client=safety_client,
    )
    assert safety_client.calls, "the tool should have asked the provider"
    statuses = {row["safety_status"] for row in payload["items"]}
    assert statuses <= {"known", "unknown", "unsupported", "skipped"}
    for row in payload["items"]:
        if row["safety_status"] != "known":
            assert row["ready"] is False


async def test_a_refused_report_is_reported_as_unknown_not_as_a_failure():
    address = helpers.addresses_with_pools()[0]
    payload = await helpers.call_tool(
        "new_tokens", {"with_safety": True, "limit": 30},
        safety_client=helpers.FixtureSafety({address: "missing"}),
    )
    row = next(item for item in payload["items"] if item["address"] == address)
    assert row["safety_status"] == "unknown"
    assert "safety_unknown" in row["flags"]


async def test_a_rate_limit_does_not_turn_into_an_error():
    address = helpers.addresses_with_pools()[0]
    payload = await helpers.call_tool(
        "new_tokens", {"with_safety": True, "limit": 30},
        safety_client=helpers.FixtureSafety({address: "rate"}),
    )
    assert payload["status"] == "ok"
    row = next(item for item in payload["items"] if item["address"] == address)
    assert row["safety_status"] == "unknown"


async def test_the_boosts_feed_can_be_read_and_merged():
    boosts = await helpers.call_tool("new_tokens", {"source": "boosts", "limit": 30})
    assert boosts["feed"]["source"] == "boosts"
    assert {row["source"] for row in boosts["items"]} == {"boost"}
    both = await helpers.call_tool("new_tokens", {"source": "both", "limit": 30})
    assert "both" in {row["source"] for row in both["items"]}
    overlap = next(row for row in both["items"] if row["source"] == "both")
    assert "promoted" in overlap["flags"]


async def test_a_chain_filter_returns_only_that_chain():
    payload = await helpers.call_tool("new_tokens", {"chain": "solana", "limit": 30})
    assert payload["items"]
    assert {row["chain"] for row in payload["items"]} == {"solana"}


async def test_an_unknown_chain_is_passed_through_with_a_note():
    payload = await helpers.call_tool("new_tokens", {"chain": "robinhood", "limit": 30})
    assert payload["status"] == "ok"
    assert any("passed through" in note.lower() or "as given" in note.lower()
               for note in payload["notes"])
    assert {row["chain"] for row in payload["items"]} <= {"robinhood"}


async def test_a_chain_the_feed_never_mentions_gives_an_empty_but_valid_answer():
    payload = await helpers.call_tool("new_tokens", {"chain": "arbitrum", "limit": 30})
    assert payload["status"] == "ok"
    assert payload["items"] == []
    assert payload["summary"]["checked"] == 0
    assert payload["summary_line"]
    assert payload["notes"]


async def test_limit_is_a_cap_not_a_promise_and_out_of_range_is_an_error():
    payload = await helpers.call_tool("new_tokens", {"limit": 3})
    assert len(payload["items"]) <= 3
    rejected = await helpers.call_tool("new_tokens", {"limit": 999})
    assert rejected["error"] == "invalid_limit"


async def test_min_depth_moves_the_bar_and_changes_the_verdicts():
    deep = await helpers.call_tool("new_tokens", {"min_depth_usd": 0, "limit": 30})
    strict = await helpers.call_tool("new_tokens", {"min_depth_usd": 1e9, "limit": 30})
    assert deep["summary"]["funded"] >= strict["summary"]["funded"]
    assert strict["summary"]["thin"] >= deep["summary"]["thin"]
    assert strict["feed"]["min_depth_usd"] == pytest.approx(1e9)


async def test_max_age_filters_by_measured_age_only():
    payload = await helpers.call_tool("new_tokens", {"max_age_minutes": 60, "limit": 30})
    for row in payload["items"]:
        assert row["age_minutes"] is None or row["age_minutes"] <= 60
    assert payload["feed"]["max_age_minutes"] == 60


# --------------------------------------------------------------------------- #
# token_report
# --------------------------------------------------------------------------- #


async def test_token_report_describes_one_token_and_its_pools():
    address = helpers.addresses_with_pools()[0]
    payload = await helpers.call_tool("token_report", {"address": address})
    assert payload["status"] == "ok"
    assert payload["token"]["address"] == address
    assert payload["pools"]
    assert payload["safety"]["status"] in {"known", "unknown", "unsupported"}
    assert payload["verdict"] == payload["token"]["verdict"]


async def test_token_report_defaults_to_asking_the_provider():
    address = helpers.addresses_with_pools()[0]
    safety_client = helpers.FixtureSafety()
    await helpers.call_tool("token_report", {"address": address}, safety_client=safety_client)
    assert [call[1] for call in safety_client.calls] == [address]


async def test_token_report_can_skip_the_provider_on_request():
    address = helpers.addresses_with_pools()[0]
    safety_client = helpers.FixtureSafety()
    payload = await helpers.call_tool(
        "token_report", {"address": address, "with_safety": False}, safety_client=safety_client
    )
    assert safety_client.calls == []
    assert payload["token"]["safety_status"] == "skipped"
    assert payload["verdict"] in radar.VERDICT_ORDER


async def test_a_token_with_no_pool_is_reported_as_such_not_as_an_error():
    address = helpers.address_without_pairs()
    payload = await helpers.call_tool("token_report", {"address": address})
    assert payload["status"] == "ok"
    assert payload["verdict"] == radar.VERDICT_NO_POOL
    assert payload["pools"] == []


async def test_an_unknown_address_does_not_pretend_to_have_a_price():
    payload = await helpers.call_tool("token_report", {"address": "0x" + "ab" * 20})
    assert payload["status"] == "ok"
    # None, not 0.0: "we have no price" and "the price is zero" are different claims.
    assert payload["token"]["price_usd"] is None
    assert payload["token"]["age_minutes"] is None
    assert payload["verdict"] == radar.VERDICT_NO_POOL


async def test_a_chain_the_provider_cannot_check_is_unsupported_not_clean():
    address = helpers.addresses_with_pools()[0]
    payload = await helpers.call_tool("token_report", {"address": address, "chain": "robinhood"})
    assert payload["safety"]["status"] == "unsupported"
    assert payload["token"]["ready"] is False


# --------------------------------------------------------------------------- #
# radar_summary
# --------------------------------------------------------------------------- #


async def test_the_summary_totals_match_the_rows():
    tokens = await helpers.call_tool("new_tokens", {"limit": 30, "min_depth_usd": 10_000})
    summary = await helpers.call_tool("radar_summary", {"sample": 30})
    assert summary["summary"]["checked"] == tokens["feed"]["checked"]
    assert summary["summary"]["funded"] == tokens["summary"]["funded"]
    assert sum(summary["summary"]["verdicts"].values()) == summary["summary"]["checked"]


async def test_the_summary_examples_start_with_the_worst_and_carry_no_pools():
    payload = await helpers.call_tool("radar_summary", {"sample": 30})
    weights = [radar.VERDICT_ORDER.index(row["verdict"]) for row in payload["examples"]]
    assert weights
    assert weights == sorted(weights)
    assert all("top_pools" not in row for row in payload["examples"])


async def test_the_summary_line_mentions_both_axes():
    payload = await helpers.call_tool("radar_summary", {"sample": 30})
    line = payload["summary_line"]
    assert "funded" in line and "safety" in line


# --------------------------------------------------------------------------- #
# list_chains
# --------------------------------------------------------------------------- #


async def test_list_chains_describes_the_registry_without_the_network():
    payload = await helpers.call_tool("list_chains", {"probe": False})
    assert payload["status"] == "ok"
    assert len(payload["chains"]) == len(chains.CHAINS)
    assert all(row["name"] for row in payload["chains"])
    assert payload["safety_provider"] == "goplus"


# --------------------------------------------------------------------------- #
# bad arguments: an error code and a localised sentence, never a traceback
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("tool", "args", "code"),
    [
        ("new_tokens", {"limit": 0}, "invalid_limit"),
        ("new_tokens", {"limit": "many"}, "invalid_number"),
        ("new_tokens", {"min_depth_usd": -5}, "invalid_min_depth"),
        ("new_tokens", {"min_depth_usd": "lots"}, "invalid_number"),
        ("new_tokens", {"max_age_minutes": 0}, "invalid_minutes"),
        ("new_tokens", {"max_age_minutes": "soon"}, "invalid_number"),
        ("new_tokens", {"source": "rumours"}, "invalid_source"),
        ("new_tokens", {"with_safety": "maybe"}, "invalid_flag"),
        ("token_report", {"address": ""}, "empty_address"),
        ("token_report", {"address": "0x1"}, "invalid_address"),
        ("token_report", {"address": "x" * 400}, "address_too_long"),
        # DexScreener files native ETH under this address, so it resolves to every
        # ETH-quoted pool and once came back as a "funded" token that was not one.
        ("token_report", {"address": "0x" + "0" * 40}, "native_placeholder"),
        ("token_report", {"address": "0x" + "e" * 40}, "native_placeholder"),
        ("list_chains", {"probe": "perhaps"}, "invalid_flag"),
    ],
)
async def test_bad_arguments_come_back_as_codes(tool: str, args: dict, code: str):
    payload = await helpers.call_tool(tool, args)
    assert payload["error"] == code
    assert payload["message"]


async def test_the_error_message_is_localised_but_the_code_is_not():
    messages = {}
    for locale in ("en", "es", "ru"):
        payload = await helpers.call_tool("new_tokens", {"limit": 99}, locale=locale)
        assert payload["error"] == "invalid_limit"
        messages[locale] = payload["message"]
    assert len(set(messages.values())) == 3


async def test_a_broken_pairs_endpoint_is_an_error_not_a_fake_no_pool():
    # Saying "no pair" when the venue did not answer would be worse than saying nothing.
    class BrokenFeed(helpers.FixtureFeed):
        async def pairs(self, addresses):
            from mcp_new_token_radar.core import UpstreamError

            raise UpstreamError("upstream_timeout", "the feed did not answer")

    payload = await helpers.call_tool("new_tokens", {"limit": 5}, feed_client=BrokenFeed())
    assert payload["error"] == "upstream_timeout"
    assert payload["message"]


async def test_a_broken_security_provider_leaves_the_market_side_intact():
    class BrokenSafety(helpers.FixtureSafety):
        async def report(self, chain, address):
            raise RuntimeError("the provider fell over")

    address = helpers.addresses_with_pools()[0]
    payload = await helpers.call_tool(
        "token_report", {"address": address, "with_safety": True}, safety_client=BrokenSafety()
    )
    assert payload["status"] == "ok"
    assert payload["pools"]
    assert payload["safety"]["status"] == "unknown"


async def test_a_dead_feed_produces_an_error_code():
    class DeadFeed(helpers.FixtureFeed):
        async def latest(self, source):
            from mcp_new_token_radar.core import UpstreamError

            raise UpstreamError("upstream_unavailable", "the feed is down")

    payload = await helpers.call_tool("new_tokens", {}, feed_client=DeadFeed())
    assert payload["error"] in {"upstream_unavailable", "upstream_error"}
    assert payload["message"]


# --------------------------------------------------------------------------- #
# locales
# --------------------------------------------------------------------------- #


async def test_every_locale_answers_the_same_shape():
    shapes = {}
    for locale in ("en", "es", "ru"):
        payload = await helpers.call_tool("new_tokens", {"limit": 2}, locale=locale)
        shapes[locale] = (sorted(payload), sorted(payload["items"][0]) if payload["items"] else [])
    assert len(set(map(str, shapes.values()))) == 1

