"""Streamlit review screen. Owner: Siddharth.

Run with:
    python -m streamlit run patentscout/review/app.py

from the repository root. Plain `streamlit run` does not put the repository
on the import path, so `import patentscout` fails.

A thin screen over `patentscout.review.desk.ReviewDesk`, which holds all the
logic and is tested without widgets. Three pages:
- Review queue: cases paused for the reviewer, with the reason, the full case
  view, and the approve or override form.
- Finished cases: decided cases, read only.
- New case: submit an invention description and run it end to end.
"""

from __future__ import annotations

from datetime import date, datetime

import streamlit as st

from patentscout.config import load_config
from patentscout.review.desk import KIND_LABELS, ReviewDesk, ReviewError, case_sections
from patentscout.state import CaseState


@st.cache_resource
def _desk() -> ReviewDesk:
    """Open one review desk for the whole session."""
    return ReviewDesk.open(load_config())


def _show_case(state: CaseState, candidate_limit: int) -> None:
    """Show every section of a case."""
    for section in case_sections(state, candidate_limit):
        with st.expander(section.title, expanded=section.title in ("Invention", "Draft report")):
            st.markdown(section.body)


def _decision_form(desk: ReviewDesk, case_id: str) -> None:
    """The approve or override form for one paused case."""
    with st.form(f"decide-{case_id}"):
        reviewer = st.text_input("Reviewer name")
        decision = st.radio("Decision", ["approve", "override"], horizontal=True)
        notes = st.text_area("Notes (required for an override)")
        if st.form_submit_button("Save decision"):
            try:
                final = desk.decide(case_id, reviewer, decision, notes)
            except ReviewError as error:
                st.error(str(error))
                return
            st.success(f"Saved. Case {final.case_id} is {final.status}.")
            st.rerun()


def _queue_page(desk: ReviewDesk, candidate_limit: int) -> None:
    """Cases waiting for the reviewer."""
    st.header("Review queue")
    items = desk.queue()
    if not items:
        st.info("No case is waiting for review.")
        return
    labels = [f"{item.case_id}: {KIND_LABELS[item.kind]}" for item in items]
    chosen = items[labels.index(st.selectbox("Case", labels))]
    if chosen.kind == "final_report":
        st.info(chosen.reason)
    else:
        st.warning(chosen.reason)
    _show_case(chosen.state, candidate_limit)
    st.subheader("Decision")
    st.caption("Follow docs/reviewer_checklist.md before deciding.")
    _decision_form(desk, chosen.case_id)


def _finished_page(desk: ReviewDesk, candidate_limit: int) -> None:
    """Cases the reviewer has decided."""
    st.header("Finished cases")
    cases = desk.finished()
    if not cases:
        st.info("No finished cases yet.")
        return
    ids = [state.case_id for state in cases]
    _show_case(cases[ids.index(st.selectbox("Case", ids))], candidate_limit)


def _new_case_page(desk: ReviewDesk) -> None:
    """Submit an invention and run it end to end."""
    st.header("New case")
    st.caption(
        "Runs every agent on the real model and the patent collection, so it "
        "needs the .env settings and DATA_DIR. It can take a few minutes."
    )
    with st.form("new-case"):
        case_id = st.text_input("Case id", value=f"NEW-{datetime.now():%Y%m%d-%H%M%S}")
        text = st.text_area("Invention description, in plain English", height=200)
        cutoff = st.date_input(
            "Search only patents filed before", value=date.today(), max_value=date.today()
        )
        if st.form_submit_button("Run"):
            try:
                with st.spinner("Running the agents..."):
                    state = desk.submit(case_id, text, cutoff)
            except ReviewError as error:
                st.error(str(error))
                return
            st.success(
                f"Case {state.case_id} is {state.status}. It is now in the review queue."
            )


def main() -> None:
    """Draw the review screen."""
    st.set_page_config(page_title="PatentAshikk review", layout="wide")
    st.title("PatentAshikk review")
    desk = _desk()
    candidate_limit = load_config().top_k
    page = st.sidebar.radio("Page", ["Review queue", "Finished cases", "New case"])
    if page == "Review queue":
        _queue_page(desk, candidate_limit)
    elif page == "Finished cases":
        _finished_page(desk, candidate_limit)
    else:
        _new_case_page(desk)


main()
