"""The three systems compared on every case (proposal section 5.2). Owner: Kapil.

Each system is a function CaseState -> CaseState. One Retriever is loaded
once and shared, so a 60-run evaluation does not reload the index for every
search. PatentAshikk runs the real graph up to the reviewer checkpoint; the
evaluation scores what the reviewer would see.
"""

from __future__ import annotations

import functools
from contextlib import contextmanager
from typing import Callable, Iterator

from langgraph.checkpoint.memory import MemorySaver

from patentscout.agents import red_team, search
from patentscout.baselines import keyword, single_model
from patentscout.config import Config
from patentscout.graph import build_graph
from patentscout.state import CaseState
from patentscout.tools.retrieval import Retriever

SystemRunner = Callable[[CaseState], CaseState]


@contextmanager
def shared_retriever(retriever: Retriever) -> Iterator[None]:
    """Give the Search and Red Team agents the already-loaded retriever, then restore them."""
    originals = (search.run, red_team.run)
    search.run = functools.partial(search.run, retriever=retriever)  # type: ignore[assignment]
    red_team.run = functools.partial(red_team.run, retriever=retriever)  # type: ignore[assignment]
    try:
        yield
    finally:
        search.run, red_team.run = originals  # type: ignore[assignment]


def run_patentscout(state: CaseState, retriever: Retriever) -> CaseState:
    """Run the full graph fresh (nothing reused) until it pauses for the reviewer."""
    graph = build_graph(MemorySaver())
    with shared_retriever(retriever):
        values = graph.invoke(state, {"configurable": {"thread_id": state.case_id}})
    return CaseState.model_validate(values)


def default_systems(config: Config, retriever: Retriever) -> dict[str, SystemRunner]:
    """The keyword baseline, the single-model baseline and PatentAshikk."""
    return {
        "keyword": lambda s: keyword.run(s, retriever=retriever, config=config),
        "single_model": lambda s: single_model.run(s, retriever=retriever, config=config),
        "patentscout": lambda s: run_patentscout(s, retriever),
    }
