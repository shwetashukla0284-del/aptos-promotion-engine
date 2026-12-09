# Algorithm Explanation — Branch & Bound Best-Price Optimizer

Source: `app/pricing/optimizer/branch_and_bound.py` (per-component search) and
`app/pricing/optimizer/decompose.py` (splits the full candidate set before searching).

## Problem

Given a set of candidate rule applications (each: a rule, the specific cart units it would
touch, and the exact discount it would grant), choose the subset that maximizes total
discount, subject to:

- **Exclusivity groups** — at most one included candidate per group.
- **Non-stackable unit allocation** — a unit claimed by a non-stackable candidate cannot be
  touched by any other included candidate; units may be shared only among candidates that
  are all stackable.

This is a 0/1 selection problem with pairwise conflict constraints — branch-and-bound over
the candidate set is the natural exact approach, and importantly a Pydantic/REST layer can
report *when* the search had to stop short of proving optimality, rather than silently
returning a locally-greedy answer.

## Step 1 — decomposition (`decompose.py`)

Before any search, candidates are split:

1. **Free candidates** — stackable, no exclusivity group, and touch no unit that any
   non-stackable candidate also touches. These can never be excluded by anything (including
   all of them is always at least as good), so they're included directly with zero search.
2. **Contested candidates** — everything else — are partitioned into independent connected
   components via union-find, where two candidates are connected if they share an
   exclusivity group or a cart unit. Each component is solved by `optimize()` completely
   independently (a choice in one component can never affect another), and an exact global
   runner-up is derived by finding the single cheapest per-component swap across all
   components (see "Runner-up" below).

## Step 2 — decision/auto split inside one component (`branch_and_bound.py`)

Within one connected component, candidates split further:

- **Decision candidates** — non-stackable, or in an exclusivity group: a real choice can be
  made about them, so they are what the search branches on.
- **Auto candidates** — stackable and in no exclusivity group: by the monotonicity of
  allocation capping, an auto candidate can only ever be excluded by a decision candidate
  claiming one of its units — never by its own choice. So the search never branches on them;
  at every leaf, exactly the auto candidates not blocked by whatever decision candidates were
  chosen are included, tracked incrementally (O(1) per leaf) rather than rescanned.

This keeps the branching factor tied to the handful of genuinely contested rules in a
catalog, independent of how many ordinary independent stackable promotions exist alongside
them.

## Step 3 — the search

- **Ordering.** Decision candidates are sorted by discount value descending, tie-break by
  `rule_code` ascending — a greedy-first order that tends to find a strong solution early,
  sharpening the pruning bound for everything explored afterward. This affects search speed
  only, never correctness.
- **Pruning bound.** At each node, the admissible upper bound on remaining achievable
  discount is: the sum of remaining decision candidates' values, **deduplicated** by
  signature (same exclusivity group, or the exact same non-stackable unit set, can
  contribute at most their single best value — not their sum, since at most one can ever be
  chosen), plus the **current** available auto total (which shrinks as decision choices block
  auto candidates — a tighter, still-admissible bound than a static constant). A branch is
  cut the instant this bound cannot beat the current best.
- **Tie-breaking** (a total order, so results are always reproducible): discount, then sum of
  included rules' `priority` (the only place `priority` has an effect, separate from
  exclusivity groups), then the lexicographically smallest sorted rule-code tuple.
- **Node budget.** The search stops after `node_budget` recursive calls (default from
  `app.config.settings.optimizer_node_budget`) and reports `budget_exhausted=True`,
  `optimal_proven=False` rather than ever silently returning a non-optimal answer as if it
  were exact.

## Runner-up (for Feature B — Counterfactual Explanation)

Loosening the pruning bound so the search also proves the exact second-best combination would
reintroduce the same blowup the bound exists to prevent — a second-best combination is, by
definition, usually *not* competitive with the best on this bound, so almost every branch
that could lead to one would have to stay unpruned. Instead, after the winner is found, the
best **single-swap neighbor** of it is computed directly and cheaply: for each exclusivity
group / exact non-stackable unit-set the winner's choices touch, the best other member of
that group is substituted in, re-validated against everything else the winner chose, and the
resulting total compared across all such swaps. This is `O(number of contested groups)`, not
exponential — exact within that one-swap neighborhood, honestly not a claim that no better
multi-swap alternative could ever exist (see `app/pricing/optimizer/branch_and_bound.py`'s
module docstring).

## Known limitation (measured, not assumed)

When many non-stackable decision candidates have **near-identical** discount values (e.g. a
cluster of category promotions all in the 1.00%-1.29% range) *and* a small number of
cart-wide exclusive candidates (e.g. competing sitewide sales) merge all of those
otherwise-independent categories into one connected component, the pruning bound loses
discriminating power: excluding the best member of a near-tied cluster barely lowers the
bound, so the search can't quickly rule out trying every other member. See
`docs/testing_report.md` for the measured effect (budget exhaustion on the benchmark's
500-rule catalog) and why this is a safe, honestly-reported degradation rather than a
correctness bug: the node budget still bounds total work, and `optimal_proven=False` is
reported rather than hidden.
