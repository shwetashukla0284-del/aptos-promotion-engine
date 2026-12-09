"""Branch & Bound search over candidate rule applications.

Each candidate is a (rule, specific units it would touch, discount) triple
produced independently by a rule evaluator (see app/pricing/rules). This
module decides which *subset* of candidates to keep - the actual
"best-price stacking" optimization - subject to:

  * exclusivity groups: at most one included candidate per group.
  * non-stackable unit allocation: a cart unit claimed by a non-stackable
    candidate cannot be touched by any other included candidate; units may
    be shared only among candidates that are ALL stackable.

Objective: maximize total discount granted (equivalently, minimize final
price). The search only branches on "decision" candidates - those that are
non-stackable or in an exclusivity group, i.e. the ones a real choice can
ever be made about. A stackable candidate with no exclusivity group ("auto")
can only ever be excluded by a decision candidate claiming one of its units
(allocation capping is monotonic - see app/pricing/allocation.py) - never by
its own choice - so including every auto candidate not blocked by whatever
decision candidates are chosen is resolved directly, not branched on. This
keeps the branching factor tied to the handful of genuinely contested rules
in a catalog, however many ordinary independent stackable promotions exist
alongside them. Which auto candidates are currently blocked is tracked
incrementally (as decision candidates are included/excluded during the
recursion, not rescanned per node), so a leaf costs O(1), not O(len(auto)).

The search uses a classic 0/1 branch-and-bound over `decision` candidates:

  * Candidates are ordered by discount value descending (tie-break by
    rule_code ascending) - a greedy value order that tends to find strong
    solutions early, which sharpens the bound for later pruning. This
    ordering affects only search speed, never correctness.
  * The pruning bound at each node sums the remaining decision candidates'
    discount values (deduplicated by exclusivity group / exact non-stackable
    unit-set - see `signature` below) plus the *current* available auto
    total (shrinking as decision choices block auto candidates, not a
    static constant) - always >= the true achievable discount from that
    node, so it is an admissible upper bound: pruning on it never discards
    the true optimum. A branch is cut as soon as its bound cannot beat the
    current best - the full strength of the original pruning rule.
  * Deterministic tie-breaking: when multiple distinct rule-code subsets
    achieve the identical best discount, the one with the higher sum of
    included rules' `priority` wins (this is what gives the priority field
    real effect, separate from exclusivity groups); if that still ties,
    the lexicographically smallest sorted rule-code tuple wins. This is a
    total order, so the chosen combination is always reproducible given
    the same candidates.
  * A node budget bounds total work. If exhausted, `optimal_proven` is
    reported False and `budget_exhausted` True - diagnostics are never
    silently approximated as exact.
  * The best *distinct* alternative combination (the runner-up Feature B's
    counterfactual explanation uses) is not found by loosening the pruning
    above - that would reintroduce the blowup it exists to prevent, since a
    second-best combination is, by definition, usually not competitive
    with the best on this bound, so almost every branch that could lead to
    one would otherwise have to stay unpruned. Instead, after the main
    search picks a winner, the best *single-swap* neighbor of it is
    computed directly: for each exclusivity group / exact non-stackable
    unit-set the winner's choices touch, the best other member of that
    group is substituted in its place and re-validated against everything
    else the winner chose. This is O(number of contested groups), not
    exponential, and is exact within that one-swap neighborhood - not a
    second unbounded search, and not a claim that no better *multi-swap*
    alternative could ever exist.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from app.pricing.rules.base import RuleApplication


@dataclass(frozen=True)
class OptimizerResult:
    selected: tuple[RuleApplication, ...]
    selected_discount_minor: int
    runner_up: tuple[RuleApplication, ...] | None
    runner_up_discount_minor: int | None
    candidate_count: int
    valid_combinations_considered: int
    nodes_explored: int
    branches_pruned: int
    duration_ms: float
    search_budget: int
    budget_exhausted: bool
    optimal_proven: bool


def _conflicts(app_: RuleApplication, used_units: dict[str, bool], used_groups: set[str]) -> bool:
    if app_.exclusivity_group and app_.exclusivity_group in used_groups:
        return True
    for unit_ref in app_.affected_unit_refs:
        if unit_ref in used_units:
            existing_is_stackable = used_units[unit_ref]
            if not app_.stackable or not existing_is_stackable:
                return True
    return False


def optimize(candidates: list[RuleApplication], *, node_budget: int) -> OptimizerResult:
    start = time.perf_counter()
    candidate_count = len(candidates)

    # Candidates with no exclusivity group that are stackable are never
    # themselves the subject of a real choice - excluding one can only
    # ever lose achievable discount, never gain any (allocation capping is
    # monotonic: see app/pricing/allocation.py). The only way such a
    # candidate can fail to be included is if a conflicting non-stackable
    # or exclusivity-grouped candidate ends up claiming one of its units.
    # So only the latter ("decision") candidates need to be branched on at
    # all; "auto" candidates are resolved once per leaf by a direct
    # compatibility check against whatever the decision candidates at that
    # leaf actually claimed - never a combinatorial choice of their own.
    # This is what keeps the search fast even at catalog scale: a 500-rule
    # mix where most rules are ordinary independent stackable promotions
    # reduces the branching factor to just the handful of truly contested
    # (exclusive or non-stackable) rules, however many "auto" rules exist.
    decision = [a for a in candidates if not a.stackable or a.exclusivity_group]
    auto = [a for a in candidates if a.stackable and not a.exclusivity_group]
    auto_total = sum(a.total_discount_minor for a in auto)

    # Resolving "which auto candidates survive" by rescanning the whole
    # `auto` list at every leaf (as a first version of this split did) costs
    # O(len(auto)) per leaf - and splitting decision/auto shrinks the tree's
    # *depth* so much that leaves become a large fraction of every node
    # budget, which made that rescan the new bottleneck. Instead, an auto
    # candidate can only ever be blocked by a non-stackable decision
    # candidate that claims one of its units (two stackable candidates never
    # conflict - see _conflicts), so blocking/unblocking is tracked
    # incrementally, in lockstep with the include/exclude recursion below:
    # O(units touched) when a non-stackable decision candidate is
    # included/excluded, O(1) to read the running total at every leaf.
    auto_by_unit: dict[str, list[RuleApplication]] = {}
    for a in auto:
        for u in a.affected_unit_refs:
            auto_by_unit.setdefault(u, []).append(a)

    blocked_codes: set[str] = set()

    ordered = sorted(decision, key=lambda a: (-a.total_discount_minor, a.rule_code))

    # The pruning bound at each node is an admissible (never too low)
    # upper estimate of the remaining achievable discount. The loosest
    # valid version just sums every remaining candidate's discount,
    # ignoring all conflicts - always safe, but very weak: a catalog where
    # many non-stackable rules happen to target the exact same units (a
    # common real pattern - several "whole order X% off" promotions all
    # competing for the same cart) is a near-clique the naive bound can't
    # see through, forcing the search to explore far more of it than
    # necessary.
    #
    # Tightened version: candidates that are definitely combinable with
    # everything else (stackable, no exclusivity group) are summed as
    # before - that's always safe. Candidates that are mutually exclusive
    # with an IDENTICAL restriction (same exclusivity group, or
    # non-stackable with the exact same affected units) can contribute at
    # most their single best value, not their sum - because at most one
    # of them could ever be chosen together. Candidates with merely
    # overlapping (not identical) restrictions are still summed
    # independently, which stays admissible (only loose, never an
    # underestimate) without needing full overlap analysis.
    def signature(a: RuleApplication):
        if a.exclusivity_group:
            return ("GROUP", a.exclusivity_group)
        if not a.stackable:
            return ("UNITS", a.affected_unit_refs)
        return None  # "auto": always safely summable

    suffix_bound = [0] * (len(ordered) + 1)
    stackable_sum = 0
    sig_best: dict[object, int] = {}
    running_sig_total = 0
    for i in range(len(ordered) - 1, -1, -1):
        a = ordered[i]
        sig = signature(a)
        if sig is None:
            stackable_sum += a.total_discount_minor
        else:
            prior = sig_best.get(sig, 0)
            if a.total_discount_minor > prior:
                running_sig_total += a.total_discount_minor - prior
                sig_best[sig] = a.total_discount_minor
        suffix_bound[i] = stackable_sum + running_sig_total

    # `suffix_bound` deliberately excludes auto candidates: the current,
    # shrinking `available_auto_total` (updated incrementally as
    # non-stackable decision candidates are included) is added at
    # check-time instead - a tighter, still-admissible bound than a
    # constant auto_total would give, since it already reflects whatever
    # auto candidates this path's choices have blocked so far.

    state = {
        "nodes_explored": 0,
        "branches_pruned": 0,
        "valid_combinations_considered": 0,
        "best_discount": -1,
        "best_priority_sum": 0,
        "best_codes": None,
        "best_apps": None,
        "runner_up_discount": None,
        "runner_up_apps": None,
        "budget_exhausted": False,
        "available_auto_total": auto_total,
    }

    def block_auto_for(app_: RuleApplication) -> list[RuleApplication]:
        if app_.stackable:
            return []
        newly: list[RuleApplication] = []
        for u in app_.affected_unit_refs:
            for cand in auto_by_unit.get(u, ()):
                if cand.rule_code not in blocked_codes:
                    blocked_codes.add(cand.rule_code)
                    state["available_auto_total"] -= cand.total_discount_minor
                    newly.append(cand)
        return newly

    def unblock_auto(newly: list[RuleApplication]) -> None:
        for cand in newly:
            blocked_codes.discard(cand.rule_code)
            state["available_auto_total"] += cand.total_discount_minor

    def consider_complete(included_apps: list[RuleApplication], discount: int) -> None:
        # Deterministic total order over complete solutions, highest wins:
        #   1. discount (the actual best-price objective)
        #   2. sum of included rules' priority (higher priority preferred
        #      when two combinations otherwise tie on price - this is what
        #      gives the "priority" field real effect, separate from
        #      exclusivity groups)
        #   3. lexicographically smallest rule-code tuple (final tiebreak,
        #      guarantees full determinism even if priorities also tie)
        state["valid_combinations_considered"] += 1
        codes = tuple(sorted(a.rule_code for a in included_apps))
        priority_sum = sum(a.priority for a in included_apps)

        if state["best_codes"] is None:
            is_new_best = True
        else:
            best_priority_sum = state["best_priority_sum"]
            if discount != state["best_discount"]:
                is_new_best = discount > state["best_discount"]
            elif priority_sum != best_priority_sum:
                is_new_best = priority_sum > best_priority_sum
            else:
                is_new_best = codes < state["best_codes"]

        if is_new_best:
            if state["best_codes"] is not None and state["best_codes"] != codes:
                old_discount = state["best_discount"]
                if state["runner_up_discount"] is None or old_discount > state["runner_up_discount"]:
                    state["runner_up_discount"] = old_discount
                    state["runner_up_apps"] = state["best_apps"]
            state["best_discount"] = discount
            state["best_priority_sum"] = priority_sum
            state["best_codes"] = codes
            state["best_apps"] = tuple(included_apps)
        elif codes != state["best_codes"]:
            if state["runner_up_discount"] is None or discount > state["runner_up_discount"]:
                state["runner_up_discount"] = discount
                state["runner_up_apps"] = tuple(included_apps)

    def is_interesting(total: int) -> bool:
        """Whether a leaf's total is even worth the cost of materializing
        its full combination (decision + auto apps) for consider_complete -
        skips that cost for leaves that plainly cannot improve the best or
        the runner-up, which is most of them once both are established."""
        if state["best_codes"] is None:
            return True
        if total >= state["best_discount"]:
            return True
        return state["runner_up_discount"] is None or total > state["runner_up_discount"]

    def recurse(
        i: int,
        included: list[RuleApplication],
        discount: int,
        used_units: dict[str, bool],
        used_groups: set[str],
    ) -> None:
        if state["nodes_explored"] >= node_budget:
            state["budget_exhausted"] = True
            return
        state["nodes_explored"] += 1

        if i == len(ordered):
            total = discount + state["available_auto_total"]
            state["valid_combinations_considered"] += 1
            if is_interesting(total):
                auto_included = [a for a in auto if a.rule_code not in blocked_codes]
                consider_complete(included + auto_included, total)
            return

        upper_bound = discount + suffix_bound[i] + state["available_auto_total"]
        if upper_bound < state["best_discount"]:
            state["branches_pruned"] += 1
            return

        app_ = ordered[i]

        if not _conflicts(app_, used_units, used_groups):
            new_units = dict(used_units)
            for ref in app_.affected_unit_refs:
                new_units[ref] = app_.stackable
            new_groups = set(used_groups)
            if app_.exclusivity_group:
                new_groups.add(app_.exclusivity_group)
            newly_blocked = block_auto_for(app_)
            included.append(app_)
            recurse(i + 1, included, discount + app_.total_discount_minor, new_units, new_groups)
            included.pop()
            unblock_auto(newly_blocked)
            if state["budget_exhausted"]:
                return

        recurse(i + 1, included, discount, used_units, used_groups)

    recurse(0, [], 0, {}, set())

    if state["best_codes"] is None:
        consider_complete([], 0)

    # The runner-up found incidentally above (if any) only ever comes from
    # a leaf the tight, best_discount-only pruning happened not to cut -
    # which, for a decisively-better winner, can be none at all (e.g. two
    # mutually exclusive rules, one clearly better: the loser's branch is
    # pruned before it ever becomes a complete solution). Rather than loosen
    # that pruning - which would reintroduce the combinatorial blowup it
    # exists to prevent - the best *single-swap* neighbor of the winner is
    # computed directly and cheaply here: for each exclusivity group / exact
    # non-stackable unit-set the winner touches (or doesn't), try the best
    # other member of that same group in its place, re-validate it against
    # everything else the winner chose, and keep the best such swap found.
    # This is O(number of contested groups), not exponential, and is exact
    # within that one-swap neighborhood even though it is not a second
    # unbounded search over every possible combination.
    decision_codes = {d.rule_code for d in decision}
    best_decision_apps = [a for a in (state["best_apps"] or ()) if a.rule_code in decision_codes]
    chosen_by_sig: dict[object, RuleApplication] = {}
    for a in best_decision_apps:
        sig = signature(a)
        if sig is not None:
            chosen_by_sig[sig] = a

    candidates_by_sig: dict[object, list[RuleApplication]] = {}
    for a in ordered:
        sig = signature(a)
        if sig is not None:
            candidates_by_sig.setdefault(sig, []).append(a)

    for sig, members in candidates_by_sig.items():
        current = chosen_by_sig.get(sig)
        alternatives = [m for m in members if m is not current]
        if not alternatives:
            continue
        alt = max(alternatives, key=lambda m: m.total_discount_minor)

        new_decision_set = [d for d in best_decision_apps if d is not current] + [alt]
        swapped_units: dict[str, bool] = {}
        swapped_groups: set[str] = set()
        valid = True
        for d in new_decision_set:
            if _conflicts(d, swapped_units, swapped_groups):
                valid = False
                break
            for u in d.affected_unit_refs:
                swapped_units[u] = d.stackable
            if d.exclusivity_group:
                swapped_groups.add(d.exclusivity_group)
        if not valid:
            continue

        auto_included = [a for a in auto if not _conflicts(a, swapped_units, swapped_groups)]
        swapped_apps = new_decision_set + auto_included
        swapped_codes = tuple(sorted(a.rule_code for a in swapped_apps))
        if swapped_codes == state["best_codes"]:
            continue
        swapped_total = sum(a.total_discount_minor for a in swapped_apps)

        if state["runner_up_discount"] is None or swapped_total > state["runner_up_discount"]:
            state["runner_up_discount"] = swapped_total
            state["runner_up_apps"] = tuple(swapped_apps)

    duration_ms = (time.perf_counter() - start) * 1000
    exhausted = state["budget_exhausted"]

    return OptimizerResult(
        selected=state["best_apps"] or tuple(),
        selected_discount_minor=max(state["best_discount"], 0),
        runner_up=state["runner_up_apps"],
        runner_up_discount_minor=state["runner_up_discount"],
        candidate_count=candidate_count,
        valid_combinations_considered=state["valid_combinations_considered"],
        nodes_explored=state["nodes_explored"],
        branches_pruned=state["branches_pruned"],
        duration_ms=duration_ms,
        search_budget=node_budget,
        budget_exhausted=exhausted,
        optimal_proven=not exhausted,
    )
