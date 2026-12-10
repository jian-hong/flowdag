"""Directed acyclic graph validation, cycle detection, and topological sorting."""

from __future__ import annotations

import heapq

from flowdag.models import Plan, StepSpec


class DAGValidationError(ValueError):
    """Base error raised when an execution plan violates DAG invariants."""


class DuplicateStepError(DAGValidationError):
    """Raised when two steps share the same step ID."""


class UnknownDependencyError(DAGValidationError):
    """Raised when a step references a dependency ID not present in the plan."""


class CycleDetectedError(DAGValidationError):
    """Raised when dependencies form a directed cycle."""

    def __init__(self, cycle: list[str]) -> None:
        self.cycle = cycle
        cycle_path = " -> ".join(cycle)
        super().__init__(f"Cycle detected in execution plan: {cycle_path}")


class ExecutionDAG:
    """Validated DAG view over a Plan with deterministic topological ordering."""

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self._steps_by_id: dict[str, StepSpec] = {}
        self._index_by_id: dict[str, int] = {}
        self._dependents: dict[str, list[str]] = {}
        self._validate_and_index()
        self._detect_cycles()

    def _validate_and_index(self) -> None:
        for idx, step in enumerate(self.plan.steps):
            if step.id in self._steps_by_id:
                raise DuplicateStepError(f"Duplicate step id in plan: {step.id!r}")
            self._steps_by_id[step.id] = step
            self._index_by_id[step.id] = idx
            self._dependents[step.id] = []

        for step in self.plan.steps:
            seen_deps: set[str] = set()
            for dep in step.depends_on:
                if dep not in self._steps_by_id:
                    raise UnknownDependencyError(
                        f"Step {step.id!r} depends on unknown step {dep!r}."
                    )
                if dep not in seen_deps:
                    self._dependents[dep].append(step.id)
                    seen_deps.add(dep)

    def _detect_cycles(self) -> None:
        # 0 = unvisited, 1 = on active recursion stack, 2 = verified acyclic
        state: dict[str, int] = {step.id: 0 for step in self.plan.steps}
        stack: list[str] = []
        pos_in_stack: dict[str, int] = {}

        def dfs(node_id: str) -> None:
            state[node_id] = 1
            pos_in_stack[node_id] = len(stack)
            stack.append(node_id)

            for nxt in self._dependents[node_id]:
                if state[nxt] == 1:
                    cycle = stack[pos_in_stack[nxt] :] + [nxt]
                    raise CycleDetectedError(cycle)
                if state[nxt] == 0:
                    dfs(nxt)

            stack.pop()
            pos_in_stack.pop(node_id, None)
            state[node_id] = 2

        for step in self.plan.steps:
            if state[step.id] == 0:
                dfs(step.id)

    def get_step(self, step_id: str) -> StepSpec:
        return self._steps_by_id[step_id]

    def topological_order(self) -> list[StepSpec]:
        """Return steps in topological order, breaking ties by declaration order."""
        in_degree: dict[str, int] = {step.id: len(set(step.depends_on)) for step in self.plan.steps}
        ready_heap: list[tuple[int, str]] = [
            (self._index_by_id[step.id], step.id)
            for step in self.plan.steps
            if in_degree[step.id] == 0
        ]
        heapq.heapify(ready_heap)

        ordered: list[StepSpec] = []
        while ready_heap:
            _, step_id = heapq.heappop(ready_heap)
            ordered.append(self._steps_by_id[step_id])
            for dependent_id in self._dependents[step_id]:
                in_degree[dependent_id] -= 1
                if in_degree[dependent_id] == 0:
                    heapq.heappush(ready_heap, (self._index_by_id[dependent_id], dependent_id))

        if len(ordered) != len(self.plan.steps):
            raise DAGValidationError("Topological sort failed to visit all steps.")
        return ordered
