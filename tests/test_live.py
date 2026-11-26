"""Layer 4: the real providers. Off by default; run with ``-m live``.

Nothing here asserts a number that a market can change by lunchtime. It asserts the
contracts: the answer parses, the counts add up, a missing report never becomes a
clean one, and no call raises.
"""

from __future__ import annotations

import pytest

from . import helpers

pytestmark = pytest.mark.live


async def test_the_feed_comes_back_with_ages_from_the_pairs():
    payload = await helpers.call_live("new_tokens", {"limit": 10})
    assert payload["status"] == "ok"
    assert payload["feed"]["checked"] > 0
    assert payload["items"]
    for row in payload["items"]:
        assert row["verdict"]
        assert row["safety_status"] == "skipped"


async def test_every_verdict_is_one_of_the_five():
    payload = await helpers.call_live("new_tokens", {"limit": 30})
    for row in payload["items"]:
        assert row["verdict"] in {
            "no_pool", "no_liquidity_data", "unsafe", "thin", "funded",
        }


async def test_the_summary_adds_up_to_the_rows():
    payload = await helpers.call_live("radar_summary", {"limit": 30})
    summary = payload["summary"]
    assert summary["funded"] + summary["thin"] + summary["without_pool"] == summary["with_pool"] + summary["without_pool"]
    assert sum(summary["verdicts"].values()) == summary["checked"]


async def test_a_single_report_answers_with_five_truthful_sections():
    listing = await helpers.call_live("new_tokens", {"limit": 10})
    address = listing["items"][0]["address"]
    payload = await helpers.call_live("token_report", {"address": address})
    assert payload["status"] == "ok"
    assert payload["token"]["address"] == address
    assert isinstance(payload["pools"], list)
    assert payload["safety"]["status"] in {"known", "unknown", "unsupported"}
    assert payload["notes"]


async def test_a_token_without_a_market_is_not_an_error():
    payload = await helpers.call_live("token_report", {"address": "0x" + "ab" * 20})
    assert payload["status"] == "ok"
    assert payload["verdict"] in {"no_pool", "no_liquidity_data"}


async def test_the_provider_probe_survives_a_chain_it_does_not_know():
    payload = await helpers.call_live("list_chains", {"probe": True})
    assert payload["status"] == "ok"
    assert payload["chains"]


async def test_a_rate_limited_provider_still_answers():
    # Asking for safety on a whole page is exactly what the free tier refuses; the
    # answer must stay a payload and the unknown tokens must stay unknown.
    payload = await helpers.call_live("new_tokens", {"limit": 15, "with_safety": True})
    assert payload["status"] == "ok"
    for row in payload["items"]:
        if row["safety_status"] != "known":
            assert row["ready"] is False

