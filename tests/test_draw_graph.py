"""Tests for the generated agent-graph page: structure, routes, and that the committed page is current."""

from __future__ import annotations

import scripts.draw_graph as draw

AGENTS = ["feature_parser", "search", "comparison", "red_team", "report_writer"]


def test_graph_has_five_agents_a_gate_and_a_reviewer() -> None:
    """The compiled graph has exactly the pipeline's nodes."""
    nodes, _, _ = draw.graph_structure()
    assert nodes == ["__start__", *AGENTS, "gate", "review", "__end__"]


def test_agents_run_in_order_with_early_stops_from_the_first_four() -> None:
    """Each agent routes to the next; the first four can also stop early to the gate."""
    _, edges, _ = draw.graph_structure()
    for current, following in zip(AGENTS, AGENTS[1:]):
        assert (current, following, True) in edges
        assert (current, "gate", True) in edges
    assert ("report_writer", "gate", False) in edges
    assert ("gate", "review", False) in edges
    assert ("review", "__end__", False) in edges


def test_graph_pauses_before_the_human_reviewer() -> None:
    """The only interrupt is before the review node."""
    _, _, interrupts = draw.graph_structure()
    assert interrupts == ["review"]


def test_mermaid_marks_early_stops_and_the_pause() -> None:
    """The diagram labels early-stop routes and the reviewer pause."""
    text = draw.to_mermaid(*draw.graph_structure())
    assert text.startswith("flowchart TD")
    assert "feature_parser -.->|early stop| gate" in text
    assert "report_writer --> gate" in text
    assert "graph pauses here" in text
    assert "end" not in [line.split()[0] for line in text.splitlines()[1:]]


def test_committed_page_matches_the_code() -> None:
    """docs/langgraph.md is exactly what the script writes now."""
    committed = draw.DEFAULT_OUT.read_text(encoding="utf-8")
    assert committed == draw.render_page(*draw.graph_structure())
