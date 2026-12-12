"""Streamlit chat UI: question input, live progress, answer, SQL and result table.

    streamlit run app/streamlit_app.py
"""

import logging
import time

import streamlit as st

from bi_agent.config import PROJECT_ROOT
from bi_agent.service import AnswerResult, StepEvent, ask_stream
from bi_agent.viz.charts import make_chart

# One log line per agent step in logs/agent.log (set up once, not on every rerun).
_log = logging.getLogger("bi_agent")
if not _log.handlers:
    (PROJECT_ROOT / "logs").mkdir(exist_ok=True)
    _handler = logging.FileHandler(PROJECT_ROOT / "logs" / "agent.log", encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    _log.addHandler(_handler)
    _log.setLevel(logging.INFO)

st.set_page_config(page_title="BI Agent", page_icon="📊", layout="wide")

STEP_ICONS = {"orchestrator": "🧭", "metadata": "📚", "sql_agent": "🧠", "guard": "🛡️",
              "execute": "🔍", "verify": "✅", "interpreter": "📊", "fail": "⚠️"}
EXAMPLES = ["Which regions missed their 2026 revenue target?",
            "What is the churn rate for each subscription plan?",
            "Monthly sales revenue in 2026 by region"]

if "messages" not in st.session_state:
    st.session_state.messages = []   # {"role", "content", "result"?, "steps"?}


def show_details(result: AnswerResult, steps: list[tuple[str, float]], index: int) -> None:
    """SQL, table, warnings and step timings under an answer. index: the message's
    position in the chat, so each chart gets its own key."""
    for w in result.warnings:
        st.warning(w, icon="⚠️")
    if result.df is not None and not result.df.empty:
        fig = make_chart(result.df, dark=getattr(st.context.theme, "type", None) == "dark",
                         kind=result.kind)
        if fig is not None:
            st.plotly_chart(fig, theme=None, config={"displayModeBar": False}, key=f"chart_{index}")
        st.dataframe(result.df, hide_index=True, width="stretch")
        if result.truncated:
            st.caption(f"Showing the first {len(result.df)} rows; the full result is larger.")
    if result.sql or steps:
        with st.expander("How I got this"):
            if result.question:
                st.markdown(f"**Question understood as:** {result.question}")
            if result.sql:
                st.code(result.sql, language="sql")
            if steps:
                st.caption(" → ".join(f"{STEP_ICONS.get(n, '')} {n} {s:.1f}s" for n, s in steps))


# --- sidebar ------------------------------------------------------------------

with st.sidebar:
    st.header("📊 BI Agent")
    st.caption("Ask questions about sales, customers, subscriptions, marketing, "
               "expenses and budgets. Data runs to 30 Nov 2026.")
    if st.button("New chat", width="stretch"):
        st.session_state.messages = []
        st.rerun()
    st.subheader("Try asking")
    for ex in EXAMPLES:
        if st.button(ex, width="stretch"):
            st.session_state.pending = ex

# --- chat history -------------------------------------------------------------

st.title("Ask your data")
for i, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("result"):
            show_details(msg["result"], msg.get("steps", []), i)

# --- new question -------------------------------------------------------------

question = st.chat_input("Ask a question about the business...") or st.session_state.pop("pending", None)
if question:
    history = [m["result"].as_turn(m["question"]) for m in st.session_state.messages
               if m["role"] == "assistant" and m.get("result")]
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        status_slot = st.empty()   # live progress; cleared once the answer is shown
        status = status_slot.status("Starting...", expanded=False)
        steps: list[tuple[str, float]] = []
        result = None
        t0 = started = time.perf_counter()
        try:
            for event in ask_stream(question, history):
                if isinstance(event, StepEvent) and event.status == "start":
                    started = time.perf_counter()
                    status.update(label=f"{STEP_ICONS.get(event.node, '')} {event.label}...")
                elif isinstance(event, StepEvent):
                    secs = time.perf_counter() - started
                    steps.append((event.node, secs))
                    status.write(f"{STEP_ICONS.get(event.node, '')} {event.label} ({secs:.1f}s)")
                else:
                    result = event
            status.update(label=f"Done in {time.perf_counter() - t0:.0f}s", state="complete")
        except Exception as e:  # noqa: BLE001 - LLM or database down: show it, keep the app alive
            status.update(label="Something went wrong", state="error")
            st.error(f"I couldn't finish this question: {e}")

        if result:
            status_slot.empty()    # the steps and timings live in "How I got this" now
            index = len(st.session_state.messages)
            st.markdown(result.answer)
            show_details(result, steps, index)
            st.session_state.messages.append({"role": "assistant", "content": result.answer,
                                              "result": result, "steps": steps,
                                              "question": question})
