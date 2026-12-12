from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import JsonValue

from onyx.agents.tools import ToolInvocation
from onyx.llm.cancellation import CancellationSignal
from onyx.llm.models import ToolResult, UserMessage
from onyx.tools.models import ToolCallException, ToolContext
from onyx.tools.tool_implementations.search.search_tool import (
    SearchTool,
    _coerce_llm_queries,
)


def _make_tool() -> SearchTool:
    """A SearchTool with only the state that run() reads before the database."""
    tool = SearchTool.__new__(SearchTool)
    tool.user_selected_filters = None
    tool.project_id_filter = None
    tool.persona_id_filter = None
    return tool


def test_bare_string_becomes_one_query() -> None:
    assert _coerce_llm_queries("договор поставки") == ["договор поставки"]


def test_list_of_strings_is_returned_unchanged() -> None:
    queries = ["договор", "поставка"]

    assert _coerce_llm_queries(queries) is queries


def test_empty_list_keeps_its_behavior() -> None:
    assert _coerce_llm_queries([]) == []


@pytest.mark.parametrize(
    "raw",
    [
        {"query": "договор"},
        42,
        True,
        None,
        ["договор", 1],
        [["договор"]],
        [None],
        "",
        "   ",
    ],
)
def test_other_shapes_raise_with_a_format_hint(raw: Any) -> None:
    with pytest.raises(ToolCallException) as exc_info:
        _coerce_llm_queries(raw)

    hint = exc_info.value.llm_facing_message
    assert '"queries"' in hint
    assert "array" in hint


def _invocation(arguments: dict[str, JsonValue]) -> ToolInvocation:
    return ToolInvocation(
        call_id="search",
        arguments=arguments,
        cancellation=CancellationSignal(),
        update=lambda _: None,
        messages=[UserMessage(content="question")],
    )


def test_run_rejects_a_malformed_value_before_the_database() -> None:
    tool = _make_tool()

    # The runtime turns a rejected call into an error result for the model;
    # the search body (and with it the database) must stay unreached.
    with patch.object(
        SearchTool, "search", side_effect=AssertionError("search body was reached")
    ):
        outcome = tool.run(
            invocation=_invocation({"queries": 42}), context=ToolContext()
        )

    assert isinstance(outcome, ToolResult)
    assert outcome.is_error
    assert '"queries"' in outcome.content


def test_run_lets_a_bare_string_reach_the_search_body() -> None:
    tool = _make_tool()

    with patch.object(
        SearchTool, "search", return_value=MagicMock(spec=ToolResult)
    ) as search:
        tool.run(
            invocation=_invocation({"queries": "договор поставки"}),
            context=ToolContext(),
        )

    search.assert_called_once()
    assert search.call_args.args[0] == ["договор поставки"]
