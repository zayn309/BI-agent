"""Tests for the graph's conditional edges. No database or LLM needed.

    pytest tests/test_routing.py -v
"""

import pytest

from bi_agent import config
from bi_agent.agent.nodes import (
    fail,
    route_after_execute,
    route_after_guard,
    route_after_sql_agent,
)
from bi_agent.agent.orchestrator import route_after_orchestrator

LAST = config.MAX_REPAIR_ATTEMPTS


@pytest.mark.parametrize("route, expected", [
    ("data", "metadata"), ("history", "interpreter"), ("chat", "end"), ("clarify", "end"),
])
def test_after_orchestrator(route, expected):
    assert route_after_orchestrator({"route": route}) == expected


def test_after_sql_agent():
    assert route_after_sql_agent({"sql": "SELECT 1"}) == "guard"
    assert route_after_sql_agent({"sql": ""}) == "end"   # the data can't answer


@pytest.mark.parametrize("route, ok_next", [(route_after_guard, "execute"),
                                            (route_after_execute, "verify")])
def test_errors_go_back_for_a_fix_until_the_last_attempt(route, ok_next):
    assert route({"error": None, "attempts": 0}) == ok_next
    assert route({"error": "bad column", "attempts": 0}) == "sql_agent"
    assert route({"error": "bad column", "attempts": LAST - 1}) == "sql_agent"
    assert route({"error": "bad column", "attempts": LAST}) == "fail"


def test_fail_message_names_attempts_and_error():
    answer = fail({"attempts": LAST, "error": "column x does not exist"})["answer"]
    assert f"after {LAST} attempts" in answer and "column x does not exist" in answer
