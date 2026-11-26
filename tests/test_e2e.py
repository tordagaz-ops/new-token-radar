"""Layer 3: the real entry point over real stdio, no SDK and no fixtures.

These tests start ``python -m mcp_new_token_radar.server`` and speak JSON-RPC to it
line by line. Everything here stays offline: the calls are the ones that never
reach a venue, so a network outage cannot make the wire look broken.
"""

from __future__ import annotations

import json

import pytest

from .mcp_stdio import StdioServer

pytestmark = pytest.mark.e2e

EXPECTED_TOOLS = ["new_tokens", "token_report", "radar_summary", "list_chains"]


@pytest.fixture(scope="module")
def server():
    with StdioServer() as instance:
        instance.initialize()
        yield instance


def test_the_handshake_names_the_server_and_keeps_the_protocol(server: StdioServer):
    answer = server.request(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "pytest-stdio", "version": "0"},
        },
    )
    result = answer["result"]
    assert result["serverInfo"]["name"] == "new-token-radar"
    assert result["protocolVersion"]
    assert result.get("instructions")


def test_all_four_tools_are_on_the_wire(server: StdioServer):
    tools = server.list_tools()
    assert [tool["name"] for tool in tools] == EXPECTED_TOOLS
    for tool in tools:
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["inputSchema"]["type"] == "object"


def test_list_chains_answers_without_the_network(server: StdioServer):
    payload = server.payload("list_chains", {"probe": False})
    assert payload["status"] == "ok"
    assert len(payload["chains"]) == 24
    assert payload["safety_provider"] == "goplus"


def test_a_bad_argument_is_a_payload_not_a_json_rpc_error(server: StdioServer):
    payload = server.payload("new_tokens", {"limit": 0})
    assert payload["error"] == "invalid_limit"
    assert payload["message"]


def test_an_empty_address_is_an_error_code(server: StdioServer):
    payload = server.payload("token_report", {"address": ""})
    assert payload["error"] == "empty_address"


def test_an_unknown_tool_is_a_tool_error_not_a_crash(server: StdioServer):
    answer = server.call("no_such_tool", {})
    assert answer["result"]["isError"] is True
    assert "no_such_tool" in answer["result"]["content"][0]["text"]
    # and the server is still there afterwards
    assert server.payload("list_chains", {"probe": False})["status"] == "ok"


def test_a_junk_line_does_not_take_the_server_down(server: StdioServer):
    server.send_line("{this is not json")
    payload = server.payload("list_chains", {"probe": False})
    assert payload["status"] == "ok"


def test_the_locale_travels_through_the_environment():
    with StdioServer(env={"MCP_LOCALE": "ru"}) as russian:
        russian.initialize()
        payload = russian.payload("list_chains", {"probe": False})
        notes = " ".join(payload["notes"])
        assert any("сет" in note for note in payload["notes"]), notes


def test_the_names_are_stable_in_every_locale():
    with StdioServer(env={"MCP_LOCALE": "es"}) as spanish:
        spanish.initialize()
        assert [tool["name"] for tool in spanish.list_tools()] == EXPECTED_TOOLS
        payload = spanish.payload("new_tokens", {"limit": 0})
        assert payload["error"] == "invalid_limit"
        assert json.dumps(payload, ensure_ascii=False)
