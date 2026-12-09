"""Feature A - Promotion Conflict Analyzer.

Inspects a rule set version (draft or published) and reports findings
about how its rules relate to each other. This module never modifies,
deactivates, or deletes a rule - it only reports.

Findings are explicitly classified by evidentiary strength, because a
static analysis of rule definitions can prove some things (two rules
literally share an exclusivity group) but can only ever sample others
(whether rule B is "dominated" by rule A depends on the carts a real
customer brings, which this module cannot see all of):

  * PROVEN   - true from the rule definitions alone, for every possible
               cart (e.g. same exclusivity group, identical target+type).
  * OBSERVED - demonstrated on a fixed, disclosed set of sample carts
               (dominance, unreachability). True for those carts; not a
               claim about every cart that could ever be submitted.
  * POTENTIAL - plausible from overlapping targets, but neither proven
                nor tested against a concrete cart (e.g. two rules target
                overlapping, non-identical category sets).

This module is read-only analytics; it runs separately from and has no
effect on the real quoting/redemption path.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

from app.domain.cart import Cart, CartLine
from app.pricing.compiled import CompiledRule, CompiledRuleSet
from app.pricing.rules import evaluate_rule


@dataclass(frozen=True)
class Finding:
    rule_a: str
    rule_b: str | None
    severity: str  # "HIGH" | "MEDIUM" | "LOW" | "INFO"
    type: str
    evidence: str  # "PROVEN" | "OBSERVED" | "POTENTIAL"
    explanation: str
    recommendation: str

    def to_dict(self) -> dict:
        return {
            "rule_a": self.rule_a,
            "rule_b": self.rule_b,
            "severity": self.severity,
            "type": self.type,
            "evidence": self.evidence,
            "explanation": self.explanation,
            "recommendation": self.recommendation,
        }


def _target_signature(rule: CompiledRule) -> tuple:
    definition = rule.definition
    target = definition.get("target") or definition.get("buy_target")
    if target is None:
        return ("ALL",)
    skus = tuple(sorted(target.get("skus") or []))
    categories = tuple(sorted(target.get("categories") or []))
    return (skus, categories)


def _targets_identical(a: CompiledRule, b: CompiledRule) -> bool:
    return _target_signature(a) == _target_signature(b)


def _freeze(value):
    """Recursively converts a JSON-ish value (dicts/lists from a rule's
    `definition`) into a hashable nested-tuple form, for use as a dict key
    or set member when comparing whole rule definitions for equality."""
    if isinstance(value, dict):
        return tuple(sorted((k, _freeze(v)) for k, v in value.items()))
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


def _targets_overlap(a: CompiledRule, b: CompiledRule) -> bool:
    sig_a, sig_b = _target_signature(a), _target_signature(b)
    if sig_a == ("ALL",) or sig_b == ("ALL",):
        return True
    skus_a, categories_a = sig_a
    skus_b, categories_b = sig_b
    return bool(set(skus_a) & set(skus_b)) or bool(set(categories_a) & set(categories_b))


def _find_proven_findings(rules: list[CompiledRule]) -> list[Finding]:
    findings: list[Finding] = []

    by_group: dict[str, list[CompiledRule]] = {}
    for r in rules:
        if r.exclusivity_group:
            by_group.setdefault(r.exclusivity_group, []).append(r)
    for group, members in by_group.items():
        for a, b in combinations(sorted(members, key=lambda r: r.rule_code), 2):
            findings.append(Finding(
                rule_a=a.rule_code, rule_b=b.rule_code, severity="MEDIUM",
                type="SAME_EXCLUSIVITY_GROUP", evidence="PROVEN",
                explanation=f"Both rules belong to exclusivity group '{group}': at most one can apply to any cart.",
                recommendation="Confirm this is intentional; review relative priorities within the group.",
            ))

    for a, b in combinations(sorted(rules, key=lambda r: r.rule_code), 2):
        if a.rule_code == b.rule_code:
            continue
        if a.rule_type == b.rule_type and _targets_identical(a, b) and a.rule_type != "THRESHOLD":
            findings.append(Finding(
                rule_a=a.rule_code, rule_b=b.rule_code, severity="HIGH",
                type="OVERLAPPING_TARGETS", evidence="PROVEN",
                explanation=(
                    f"Both {a.rule_type} promotions target the exact same items/categories "
                    f"({_target_signature(a)}): they always compete for the same eligible units."
                ),
                recommendation="Review priorities and exclusivity configuration, or merge the rules.",
            ))
        elif _targets_overlap(a, b) and a.rule_type == b.rule_type:
            findings.append(Finding(
                rule_a=a.rule_code, rule_b=b.rule_code, severity="LOW",
                type="OVERLAPPING_TARGETS", evidence="POTENTIAL",
                explanation=f"Both {a.rule_type} promotions have overlapping (not identical) targets.",
                recommendation="Verify whether these should stack, or be placed in an exclusivity group.",
            ))

    seen_signatures: dict[tuple, CompiledRule] = {}
    for r in sorted(rules, key=lambda r: r.rule_code):
        sig = (r.rule_type, r.definition.get("target") and _target_signature(r), _freeze(r.definition))
        prior = seen_signatures.get(sig)
        if prior is not None:
            findings.append(Finding(
                rule_a=prior.rule_code, rule_b=r.rule_code, severity="MEDIUM",
                type="REDUNDANT_RULE", evidence="PROVEN",
                explanation="These rules have identical type, target, and definition parameters.",
                recommendation="Remove the duplicate; it has no effect beyond the first rule.",
            ))
        else:
            seen_signatures[sig] = r

    return findings


def _sample_cart_corpus() -> list[Cart]:
    """A small, fixed, disclosed set of representative carts used for the
    OBSERVED checks below. Not exhaustive - see the module docstring."""
    return [
        Cart(lines=[CartLine(0, "SAMPLE_A", 1, 1000, 1), CartLine(1, "SAMPLE_B", 2, 2000, 1)]),
        Cart(lines=[CartLine(0, "SAMPLE_A", 1, 1000, 3)]),
        Cart(lines=[CartLine(0, "SAMPLE_C", 3, 5000, 1), CartLine(1, "SAMPLE_D", 1, 500, 4)]),
        Cart(lines=[CartLine(0, "SAMPLE_A", 1, 1000, 1)]),
    ]


def _find_observed_findings(rules: list[CompiledRule]) -> list[Finding]:
    """Runs each rule, in isolation, against the fixed sample cart corpus
    to find dominance (one rule's discount is always <= another's,
    wherever both apply) and unreachability (a rule never matches
    anything in the corpus) - evidence labeled OBSERVED, not PROVEN,
    because the corpus is finite and disclosed, not exhaustive."""
    findings: list[Finding] = []
    corpus = _sample_cart_corpus()

    # CompiledRule is unhashable (its `definition` field is a dict), so
    # "never matched" is tracked by rule_code, not by the rule object.
    never_matched_codes = {r.rule_code for r in rules}
    discount_by_rule_and_cart: dict[str, list[int]] = {r.rule_code: [] for r in rules}

    for cart in corpus:
        units = cart.units()
        for r in rules:
            app_ = evaluate_rule(r, units)
            if app_ is not None:
                never_matched_codes.discard(r.rule_code)
                discount_by_rule_and_cart[r.rule_code].append(app_.total_discount_minor)
            else:
                discount_by_rule_and_cart[r.rule_code].append(0)

    for code in sorted(never_matched_codes):
        findings.append(Finding(
            rule_a=code, rule_b=None, severity="LOW",
            type="POTENTIALLY_UNREACHABLE", evidence="OBSERVED",
            explanation=(
                f"Rule {code} matched none of the {len(corpus)} sample carts tested. "
                "This does not prove it can never match a real cart."
            ),
            recommendation="Verify the rule's target/conditions against real catalog data.",
        ))

    for a, b in combinations(sorted(rules, key=lambda r: r.rule_code), 2):
        da, db = discount_by_rule_and_cart[a.rule_code], discount_by_rule_and_cart[b.rule_code]
        both_matched_somewhere = any(x > 0 and y > 0 for x, y in zip(da, db))
        if not both_matched_somewhere:
            continue
        if all(x <= y for x, y in zip(da, db)) and any(x < y for x, y in zip(da, db)):
            findings.append(Finding(
                rule_a=a.rule_code, rule_b=b.rule_code, severity="LOW",
                type="CONSISTENTLY_DOMINATED", evidence="OBSERVED",
                explanation=(
                    f"On every sample cart where both rules matched, {b.rule_code} granted a "
                    f"discount >= {a.rule_code}'s. Sampled on {len(corpus)} carts, not exhaustive."
                ),
                recommendation=f"Review whether {a.rule_code} is still needed, or whether its targeting differs intentionally.",
            ))

    return findings


@dataclass(frozen=True)
class ConflictReport:
    version: int
    findings: tuple[Finding, ...]

    def to_dict(self) -> dict:
        return {"version": self.version, "findings": [f.to_dict() for f in self.findings]}


def analyze(rule_set: CompiledRuleSet) -> ConflictReport:
    rules = list(rule_set.rules)
    findings = _find_proven_findings(rules) + _find_observed_findings(rules)
    findings.sort(key=lambda f: (f.rule_a, f.rule_b or ""))
    return ConflictReport(version=rule_set.version_id, findings=tuple(findings))
