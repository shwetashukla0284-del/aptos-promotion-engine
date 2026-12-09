"""Partitions candidates into independent conflict components before
Branch & Bound search, then merges the per-component results.

Two candidates can only possibly conflict if they share an exclusivity
group or touch at least one of the same cart units (see `_conflicts` in
branch_and_bound.py). Candidates that share neither are provably
independent: the optimal choice for one never constrains the other, so
searching the whole candidate set as one combinatorial problem is wasted
work. With a real catalog of hundreds of rules typically targeting
disjoint items/categories, this turns an otherwise near-exponential search
into many small, fast, independently-optimal searches - which is what
keeps quoting fast at the 500-rule scale instead of exhausting the search
budget on every request.

A useful side effect: because independent components never interact, the
GLOBAL second-best combination (Feature B's counterfactual) is exactly
"swap the one component that is cheapest to swap for its own runner-up" -
not a heuristic, but the provably optimal answer, since de-optimizing any
other combination of components can only cost strictly more.
"""
from __future__ import annotations

from app.pricing.optimizer.branch_and_bound import OptimizerResult, optimize
from app.pricing.rules.base import RuleApplication


def _find(parent: dict[int, int], x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def _union(parent: dict[int, int], a: int, b: int) -> None:
    ra, rb = _find(parent, a), _find(parent, b)
    if ra != rb:
        parent[ra] = rb


def partition_candidates(candidates: list[RuleApplication]) -> list[list[RuleApplication]]:
    n = len(candidates)
    parent = {i: i for i in range(n)}

    by_group: dict[str, list[int]] = {}
    by_unit: dict[str, list[int]] = {}
    for i, c in enumerate(candidates):
        if c.exclusivity_group:
            by_group.setdefault(c.exclusivity_group, []).append(i)
        for ref in c.affected_unit_refs:
            by_unit.setdefault(ref, []).append(i)

    for indices in [*by_group.values(), *by_unit.values()]:
        for j in indices[1:]:
            _union(parent, indices[0], j)

    components: dict[int, list[RuleApplication]] = {}
    for i, c in enumerate(candidates):
        root = _find(parent, i)
        components.setdefault(root, []).append(c)
    return list(components.values())


def _split_free_candidates(
    candidates: list[RuleApplication],
) -> tuple[list[RuleApplication], list[RuleApplication]]:
    """A candidate is "free" - safe to include unconditionally, with no
    search - iff it has no exclusivity group AND is stackable AND none of
    its units are ever touched by a non-stackable candidate. Such a
    candidate never participates in any real exclusion decision, and
    because per-unit allocation capping is monotonic (adding a non-negative
    contribution can never lower the capped total - see module docstring
    reasoning), including every free candidate can only ever help, never
    hurt, the final discount. This is what keeps a catalog dominated by
    ordinary independent percentage/fixed promotions fast even at hundreds
    of rules: only the genuinely contested candidates need Branch & Bound.
    """
    contested_units: set[str] = set()
    for c in candidates:
        if not c.stackable:
            contested_units.update(c.affected_unit_refs)

    free, contested = [], []
    for c in candidates:
        if (
            c.exclusivity_group is None
            and c.stackable
            and contested_units.isdisjoint(c.affected_unit_refs)
        ):
            free.append(c)
        else:
            contested.append(c)
    return free, contested


def optimize_decomposed(candidates: list[RuleApplication], *, node_budget: int) -> OptimizerResult:
    if not candidates:
        return optimize(candidates, node_budget=node_budget)

    free, contested = _split_free_candidates(candidates)

    components = partition_candidates(contested)
    results = [optimize(group, node_budget=node_budget) for group in components]

    selected: list[RuleApplication] = list(free)
    for r in results:
        selected.extend(r.selected)
    total_discount = sum(c.total_discount_minor for c in free) + sum(
        r.selected_discount_minor for r in results
    )

    if not results:
        return OptimizerResult(
            selected=tuple(selected),
            selected_discount_minor=total_discount,
            runner_up=None,
            runner_up_discount_minor=None,
            candidate_count=len(candidates),
            valid_combinations_considered=1,
            nodes_explored=0,
            branches_pruned=0,
            duration_ms=0.0,
            search_budget=node_budget,
            budget_exhausted=False,
            optimal_proven=True,
        )

    best_runner_up: tuple[list[RuleApplication], int] | None = None
    best_loss: int | None = None
    for r in results:
        if r.runner_up is None or r.runner_up_discount_minor is None:
            continue
        loss = r.selected_discount_minor - r.runner_up_discount_minor
        if best_loss is None or loss < best_loss:
            swapped = [a for a in selected if a not in r.selected]
            swapped.extend(r.runner_up)
            best_loss = loss
            best_runner_up = (swapped, total_discount - loss)

    return OptimizerResult(
        selected=tuple(selected),
        selected_discount_minor=total_discount,
        runner_up=tuple(best_runner_up[0]) if best_runner_up else None,
        runner_up_discount_minor=best_runner_up[1] if best_runner_up else None,
        candidate_count=len(candidates),
        valid_combinations_considered=sum(r.valid_combinations_considered for r in results),
        nodes_explored=sum(r.nodes_explored for r in results),
        branches_pruned=sum(r.branches_pruned for r in results),
        duration_ms=sum(r.duration_ms for r in results),
        search_budget=node_budget,
        budget_exhausted=any(r.budget_exhausted for r in results),
        optimal_proven=all(r.optimal_proven for r in results),
    )
