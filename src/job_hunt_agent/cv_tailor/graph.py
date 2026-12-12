"""
graph.py
--------
The tailoring pipeline built with LangGraph (step 11): the same steps as
pipeline.py, so both engines give the same result. What the framework adds:

    edges    every step goes on to the next unless it stopped the run (-> END),
             and the planner loops back to itself once when its plan makes the
             CV longer. Decisions are edges you can draw (docs/cv-tailoring/graph.md)
             instead of `if`s inside a loop.
    pause    after the checks, human_review pauses the graph (interrupt) until
             the user presses Finish review. Their decisions are the value the
             graph resumes with; finish_review then checks the final CV.
    saver    a checkpointer keeps the paused graph so it can resume later, even
             after a server restart. RowSaver keeps only the latest checkpoint,
             as one JSON value the caller stores (api.py: one column), instead
             of LangGraph's Postgres saver and its 3 tables of history.

Each step still runs through pipeline.run_step, so the trace, the budget and
"never raises" work the same. The RunContext (rules, budget, progress callback)
is LangGraph's run context: available to every node, never saved in a checkpoint.

Draw the graph: uv run python -m job_hunt_agent.cv_tailor.graph
"""

import base64
from typing import Callable, Iterator, Sequence

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP, BaseCheckpointSaver, ChannelVersions, Checkpoint, CheckpointMetadata, CheckpointTuple,
    get_checkpoint_id, get_checkpoint_metadata, writes_sort_key,
)
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from job_hunt_agent.cv_tailor.jd_parser import JDProfile, Quote, Requirement
from job_hunt_agent.cv_tailor.pipeline import (
    PIPELINE, Node, RunContext, initial_trace, needs_replan, plan_once, run_step,
)
from job_hunt_agent.cv_tailor.review import finish_review as check_final_cv
from job_hunt_agent.cv_tailor.state import TailorState

# Steps that run as a smaller piece in the graph, with an edge looping back:
# name -> (one pass, go round again?)
LOOPS = {"plan_changes": (plan_once, needs_replan)}


def as_node(name: str, step: Node):
    """A pipeline step as a LangGraph node: run through run_step (trace,
    budget, errors) and handed back as an update of every state field."""
    def node(state: TailorState, runtime: Runtime[RunContext]) -> dict:
        ctx = runtime.context
        entry = next(e for e in ctx.trace if e["node"] == name)
        state = run_step(step, state, ctx, entry)
        return {field: getattr(state, field) for field in TailorState.model_fields}
    node.__name__ = name
    return node


def route(name: str, following: str | None):
    """Where the graph goes after a step: END if the run stopped; the planner
    again if it should have its second try; else the next step, or the review
    once there's a plan to review."""
    loop = LOOPS.get(name)

    def go(state: TailorState, runtime: Runtime[RunContext]) -> str:
        if state.stopped_reason:
            return END
        if loop and loop[1](state, runtime.context):
            return name
        if following:
            return following
        return "human_review" if state.plan is not None else END
    return go


def human_review(state: TailorState) -> dict:
    """Pauses the graph until the user finishes reviewing. interrupt() saves
    where the graph is and stops; resuming with Command(resume=decisions)
    runs this node again, and this time interrupt() returns the decisions."""
    decisions = interrupt({"waitingFor": "review", "changes": len(state.plan["changes"])})
    return {"review_decisions": decisions}


def finish_review(state: TailorState, runtime: Runtime[RunContext]) -> dict:
    """The final CV checked as a whole (review.finish_review), with the
    user's decisions on the change cards."""
    cards = [{**c, "decision": state.review_decisions[c["id"]]} if c["id"] in state.review_decisions else c
             for c in state.plan["changes"]]
    return {"final_check": check_final_cv(state.cv, cards, runtime.context.rules)}


def build_graph(nodes: list[Node], checkpointer=None):
    names = [n.__name__ for n in nodes]
    graph = StateGraph(TailorState, context_schema=RunContext)
    for name, node in zip(names, nodes):
        graph.add_node(name, as_node(name, LOOPS[name][0] if name in LOOPS else node))
    graph.add_node("human_review", human_review)
    graph.add_node("finish_review", finish_review)

    graph.add_edge(START, names[0])
    for i, name in enumerate(names):
        following = names[i + 1] if i + 1 < len(names) else None
        # Every place the route can lead, so the drawing shows them all
        targets = [following or "human_review", END] + ([name] if name in LOOPS else [])
        graph.add_conditional_edges(name, route(name, following), targets)
    graph.add_edge("human_review", "finish_review")
    graph.add_edge("finish_review", END)
    return graph.compile(checkpointer=checkpointer)


def thread(run_id: str) -> dict:
    # One run is one LangGraph "thread": the checkpoints of one execution
    return {"configurable": {"thread_id": run_id}}


def as_state(values: dict) -> TailorState:
    return TailorState(**{k: v for k, v in values.items() if k in TailorState.model_fields})


def run_graph(state: TailorState, nodes: list[Node], ctx: RunContext, checkpointer) -> tuple[TailorState, bool]:
    """Runs the pipeline as a graph until it ends or pauses for review.
    Returns (state, paused). Like run_pipeline, it never raises for a step's
    error, and steps after a stop show as skipped."""
    ctx.trace = initial_trace(nodes)
    # durability="exit": save a checkpoint only when the graph stops (paused or
    # done), not after every step. The trace is already saved as it goes, and
    # a run cut off midway is started again, so only the pause needs saving.
    values = build_graph(nodes, checkpointer).invoke(state, thread(state.run_id), context=ctx, durability="exit")
    for entry in ctx.trace:
        if entry["status"] == "pending":
            entry["status"] = "skipped"
    return as_state(values), bool(values.get("__interrupt__"))


def finish_with_graph(run_id: str, decisions: dict[str, dict], ctx: RunContext, checkpointer,
                      nodes: list[Node] = PIPELINE) -> dict | None:
    """Resumes a run paused for review with the user's decisions; returns the
    final check. None when there's no paused graph to resume (it was never
    saved, or already finished)."""
    graph = build_graph(nodes, checkpointer)
    if graph.get_state(thread(run_id)).next != ("human_review",):
        return None
    values = graph.invoke(Command(resume=decisions), thread(run_id), context=ctx, durability="exit")
    return values["final_check"]


# ---------------------------------------------------------------------------
# THE SAVER
# ---------------------------------------------------------------------------
def encode(serde, value) -> list[str]:
    kind, data = serde.dumps_typed(value)
    return [kind, base64.b64encode(data).decode("ascii")]


def decode(serde, pair: list[str]):
    return serde.loads_typed((pair[0], base64.b64decode(pair[1])))


class RowSaver(BaseCheckpointSaver):
    """A LangGraph checkpointer that keeps one thread's latest checkpoint and
    its pending writes (e.g. "paused here, waiting for the user") as one
    JSON-safe dict. load() and save(row) are the caller's: api.py keeps it in
    user_job_tracking.tailor_checkpoint, the tests in a variable.

    A checkpoint is the graph's state between steps: every state field, which
    steps have seen which values, and what's next. Values are packed with
    LangGraph's own serializer (msgpack), base64'd to fit in JSON."""

    def __init__(self, load: Callable[[], dict | None], save: Callable[[dict | None], None]):
        # Our Pydantic models in the state are allowed back out of a checkpoint
        super().__init__(serde=JsonPlusSerializer(allowed_msgpack_modules=[JDProfile, Requirement, Quote]))
        self.load, self.save = load, save
        self.row: dict | None = None
        self.loaded = False

    def current(self) -> dict | None:
        if not self.loaded:
            self.row, self.loaded = self.load(), True
        return self.row

    def write(self, row: dict | None) -> None:
        self.row, self.loaded = row, True
        self.save(row)

    def get_tuple(self, config) -> CheckpointTuple | None:
        row = self.current()
        wanted = config["configurable"]
        if not row or row["threadId"] != wanted["thread_id"] or row["ns"] != wanted.get("checkpoint_ns", ""):
            return None
        if get_checkpoint_id(config) not in (None, row["id"]):
            return None  # an older checkpoint: only the latest is kept

        def ref(checkpoint_id):
            return {"configurable": {"thread_id": row["threadId"], "checkpoint_ns": row["ns"],
                                     "checkpoint_id": checkpoint_id}}
        writes = sorted(row["writes"], key=lambda w: writes_sort_key(w["path"], w["task"], w["idx"]))
        return CheckpointTuple(
            config=ref(row["id"]),
            checkpoint=decode(self.serde, row["checkpoint"]),
            metadata=decode(self.serde, row["metadata"]),
            parent_config=ref(row["parentId"]) if row["parentId"] else None,
            pending_writes=[(w["task"], w["channel"], decode(self.serde, w["value"])) for w in writes],
        )

    def list(self, config, *, filter=None, before=None, limit=None) -> Iterator[CheckpointTuple]:
        found = self.get_tuple(config) if config else None
        if found:
            yield found

    def put(self, config, checkpoint: Checkpoint, metadata: CheckpointMetadata,
            new_versions: ChannelVersions) -> dict:
        wanted = config["configurable"]
        row = self.current()
        # Writes already saved against this checkpoint stay with it
        same = row and row["threadId"] == wanted["thread_id"] and row["id"] == checkpoint["id"]
        self.write({
            "threadId": wanted["thread_id"],
            "ns": wanted.get("checkpoint_ns", ""),
            "id": checkpoint["id"],
            "parentId": wanted.get("checkpoint_id"),
            "checkpoint": encode(self.serde, checkpoint),
            "metadata": encode(self.serde, get_checkpoint_metadata(config, metadata)),
            "writes": row["writes"] if same else [],
        })
        return {"configurable": {"thread_id": wanted["thread_id"], "checkpoint_ns": wanted.get("checkpoint_ns", ""),
                                 "checkpoint_id": checkpoint["id"]}}

    def put_writes(self, config, writes: Sequence[tuple[str, object]], task_id: str, task_path: str = "") -> None:
        row = self.current()
        wanted = config["configurable"]
        if not row or row["threadId"] != wanted["thread_id"] or row["id"] != wanted["checkpoint_id"]:
            return  # writes for a checkpoint that isn't kept
        saved = {(w["task"], w["idx"]) for w in row["writes"]}
        new = []
        for i, (channel, value) in enumerate(writes):
            idx = WRITES_IDX_MAP.get(channel, i)
            if idx >= 0 and (task_id, idx) in saved:
                continue
            new.append({"task": task_id, "idx": idx, "channel": channel, "path": task_path,
                        "value": encode(self.serde, value)})
        if new:
            self.write({**row, "writes": row["writes"] + new})

    def delete_thread(self, thread_id: str) -> None:
        row = self.current()
        if row and row["threadId"] == thread_id:
            self.write(None)


if __name__ == "__main__":
    print(build_graph(PIPELINE).get_graph().draw_mermaid())
