"""Builds and compiles the LangGraph StateGraph with self-healing retry edges.

    orchestrator --data--> metadata -> sql_agent -> guard -> execute -> verify -> interpreter -> END
         |--history-----------------------------------------------------------> interpreter
         |--chat / clarify --> END          ^            |          |
                     sql_agent --empty sql--> END        |  error   |  error
                                            |____________|__________|   (attempts < MAX)
                                                  fail <-- error at MAX attempts --> END
"""

from functools import lru_cache

from langgraph.graph import END, START, StateGraph

from bi_agent.agent import nodes as N
from bi_agent.agent.orchestrator import orchestrator, route_after_orchestrator
from bi_agent.agent.state import AgentState


@lru_cache(maxsize=1)
def get_graph():
    """The compiled graph (built once)."""
    g = StateGraph(AgentState)
    g.add_node("orchestrator", orchestrator)
    for name in ["metadata", "sql_agent", "guard", "execute", "verify", "interpreter", "fail"]:
        g.add_node(name, getattr(N, name))

    g.add_edge(START, "orchestrator")
    g.add_conditional_edges("orchestrator", route_after_orchestrator,
                            {"metadata": "metadata", "interpreter": "interpreter", "end": END})
    g.add_edge("metadata", "sql_agent")
    g.add_conditional_edges("sql_agent", N.route_after_sql_agent,
                            {"guard": "guard", "end": END})
    g.add_conditional_edges("guard", N.route_after_guard,
                            {"execute": "execute", "sql_agent": "sql_agent", "fail": "fail"})
    g.add_conditional_edges("execute", N.route_after_execute,
                            {"verify": "verify", "sql_agent": "sql_agent", "fail": "fail"})
    g.add_edge("verify", "interpreter")
    g.add_edge("interpreter", END)
    g.add_edge("fail", END)
    return g.compile()
