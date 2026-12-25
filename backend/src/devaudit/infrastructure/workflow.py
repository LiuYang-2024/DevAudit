from threading import Lock
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context


class AuditState(TypedDict, total=False):
    batch_id: str
    project_id: str
    mode: str
    strict_offline: bool
    ai_mode: str
    current_stage: str
    ai_stage: str
    privacy_decision: str
    human_action: str
    confirm_mutating: bool


def privacy_consent_gate(state: AuditState):
    return {"privacy_decision": interrupt("WAITING_PRIVACY")}


def human_review_gate(state: AuditState):
    return {"human_action": interrupt("WAITING_HUMAN")}


NODES = {
    "WAITING_PRIVACY": "privacy_consent_gate",
    "WAITING_HUMAN": "human_review_gate",
    "AI_ANALYZING": "ai_analyze_and_gen",
    "DYNAMIC_TESTING": "execute_dynamic",
    "REPORT_GENERATING": "report",
}


def build(service, saver):
    def refresh(state):
        return service.cursor(state["batch_id"])

    def route(state):
        if state["current_stage"] == "AI_ANALYZING" and state.get("ai_stage") == "cross_verify":
            return "cross_verify_candidates"
        return NODES.get(state["current_stage"], END)

    def ai_analyze_and_gen(state):
        service.analyze(state["batch_id"])
        return refresh(state)

    def cross_verify_candidates(state):
        service.cross_verify(state["batch_id"])
        return refresh(state)

    def execute_dynamic(state):
        service.execute(state["batch_id"])
        return refresh(state)

    def report(state):
        service.complete(state["batch_id"])
        return refresh(state)

    graph = StateGraph(AuditState)
    graph.add_node(privacy_consent_gate)
    graph.add_node(human_review_gate)
    graph.add_node(refresh)
    graph.add_node(ai_analyze_and_gen)
    graph.add_node(cross_verify_candidates)
    graph.add_node(execute_dynamic)
    graph.add_node(report)
    graph.add_conditional_edges(START, route)
    graph.add_edge("privacy_consent_gate", "refresh")
    graph.add_edge("human_review_gate", "refresh")
    graph.add_conditional_edges("refresh", route)
    graph.add_conditional_edges("ai_analyze_and_gen", route)
    graph.add_conditional_edges("cross_verify_candidates", route)
    graph.add_conditional_edges(
        "execute_dynamic",
        lambda state: (
            "report" if state["current_stage"] == "REPORT_GENERATING" else END
        ),
    )
    graph.add_edge("report", END)
    return graph.compile(checkpointer=saver)


class Workflow:
    """A lost cursor is reconstructed from business state, never by replaying I/O."""

    def __init__(self, path):
        self.path = path
        self.locks = [Lock() for _ in range(64)]

    def discard(self, thread_id):
        with self.locks[hash(thread_id) % 64]:
            if self.path.exists():
                with SqliteSaver.from_conn_string(str(self.path)) as saver:
                    saver.delete_thread(thread_id)

    def run(self, service, bid):
        with (
            self.locks[hash(bid) % 64],
            tracing_context(enabled=False),
            SqliteSaver.from_conn_string(str(self.path)) as saver,
        ):
            self.path.chmod(0o600)
            graph = build(service, saver)
            config = {"configurable": {"thread_id": bid}}
            current = service.cursor(bid)
            previous = graph.get_state(config)
            if previous.interrupts:
                gate = previous.interrupts[0].value
                if current["current_stage"] == gate:
                    return
                decision = current.get(
                    "privacy_decision" if gate == "WAITING_PRIVACY" else "human_action"
                )
                if decision:
                    current = Command(resume=decision)
            graph.invoke(current, config)
