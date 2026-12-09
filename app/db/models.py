from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.domain.clock import utcnow


class RuleStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


class RuleType(str, enum.Enum):
    PERCENTAGE = "PERCENTAGE"
    FIXED = "FIXED"
    BOGO = "BOGO"
    BUNDLE = "BUNDLE"
    THRESHOLD = "THRESHOLD"


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    price_minor: Mapped[int] = mapped_column(Integer)
    cost_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)


rule_set_version_members = Table(
    "rule_set_version_members",
    Base.metadata,
    Column("rule_set_version_id", ForeignKey("rule_set_versions.id"), primary_key=True),
    Column("promotion_rule_id", ForeignKey("promotion_rules.id"), primary_key=True),
)
"""Many-to-many membership: which immutable PromotionRule rows make up a
given RuleSetVersion snapshot. A rule row is NEVER mutated after it is
first published - "replacing" a rule on a later publish just means the new
version's membership points at a newer row instead; the old row still
belongs to every older version it was ever part of, which is exactly what
historical replay needs. Carrying a rule forward unchanged into a new
version is simply adding another membership row for the same rule row -
no duplication of the rule itself, no mutation."""


class RuleSetVersion(Base):
    """A published, immutable snapshot. The id IS the version number used
    throughout the system (quotes reference it for historical replay)."""

    __tablename__ = "rule_set_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    published_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


class PromotionRule(Base):
    """One immutable version row per edit of a logical promotion
    (identified by rule_code). A row's `status` is set exactly once, when
    it moves from DRAFT to PUBLISHED at publish time; a published row is
    never mutated again. Editing a published rule always inserts a new
    DRAFT row with version_number + 1, which later becomes its own
    PUBLISHED row."""

    __tablename__ = "promotion_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_code: Mapped[str] = mapped_column(String(64), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[RuleStatus] = mapped_column(SAEnum(RuleStatus), default=RuleStatus.DRAFT)
    name: Mapped[str] = mapped_column(String(200))
    rule_type: Mapped[RuleType] = mapped_column(SAEnum(RuleType))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    exclusivity_group: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stackable: Mapped[bool] = mapped_column(Boolean, default=False)
    # Targets/conditions/action parameters specific to rule_type, e.g.:
    #   PERCENTAGE: {"target": {"categories": [...], "skus": [...]}, "percent_bps": 1500}
    #   FIXED:      {"target": {...}, "amount_off_minor": 500}
    #   BOGO:       {"buy_target": {...}, "get_target": {...}, "buy_qty": 2, "get_qty": 1, "get_discount_bps": 10000}
    #   BUNDLE:     {"components": [{"sku": "...", "qty": 1}, ...], "bundle_price_minor": 1999}
    #   THRESHOLD:  {"min_subtotal_minor": 5000, "discount_bps": 1000} or {"amount_off_minor": 500}
    definition: Mapped[dict] = mapped_column(JSON)
    nth_visit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cooldown_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_uses_per_customer: Mapped[int | None] = mapped_column(Integer, nullable=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("rule_code", "version_number", name="uq_rule_code_version"),
    )


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_ref: Mapped[str] = mapped_column(String(100), unique=True)


class CustomerMonthlyVisit(Base):
    """One counter row per (customer, month). visit_count is incremented
    atomically (UPSERT + UPDATE ... RETURNING) when a quote is created, so
    concurrent replicas can never hand out the same visit number twice -
    this backs the 'Nth visit in a month' eligibility condition."""

    __tablename__ = "customer_monthly_visits"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    month_key: Mapped[str] = mapped_column(String(7))  # "YYYY-MM"
    visit_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint("customer_id", "month_key", name="uq_customer_month"),
    )


class CustomerRedemption(Base):
    """One row per (customer, rule_code). Eligibility for cooldown/max-use
    promotions is granted via an atomic `UPDATE ... WHERE last_redeemed_at
    <= cutoff AND use_count < max_uses` (a compare-and-swap at the database
    row level). This is correct across replicas: concurrent writers racing
    on the same row serialize on the DB's row lock, and only one can see the
    WHERE clause still hold after the first commits."""

    __tablename__ = "customer_redemptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    rule_code: Mapped[str] = mapped_column(String(64), index=True)
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    last_redeemed_at: Mapped[datetime] = mapped_column(DateTime)
    last_quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint("customer_id", "rule_code", name="uq_customer_rule"),
    )


class Quote(Base):
    """Immutable pricing record. Stores the exact rule_set_version used so
    replay can reproduce the same result even after new rules publish."""

    __tablename__ = "quotes"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True)
    rule_set_version_id: Mapped[int] = mapped_column(ForeignKey("rule_set_versions.id"))
    cart_snapshot: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    subtotal_minor: Mapped[int] = mapped_column(Integer)
    discount_minor: Mapped[int] = mapped_column(Integer)
    total_minor: Mapped[int] = mapped_column(Integer)
    is_preview: Mapped[bool] = mapped_column(Boolean, default=False)
    # Pinned at creation time so replay is exactly reproducible without
    # depending on "what visit number would this be now" (visit counts are
    # monotonically increasing wall-clock state, not reconstructable later).
    visit_number_in_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pricing_now: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OptimizerDiagnostics(Base):
    """One row per (non-preview) quote, written at quote-creation time so
    GET /quotes/{id}/diagnostics is a single-row lookup, never a recompute."""

    __tablename__ = "optimizer_diagnostics"

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), unique=True)
    candidate_count: Mapped[int] = mapped_column(Integer)
    valid_combinations_considered: Mapped[int] = mapped_column(Integer)
    nodes_explored: Mapped[int] = mapped_column(Integer)
    branches_pruned: Mapped[int] = mapped_column(Integer)
    pruning_percentage: Mapped[float] = mapped_column(Float)
    duration_ms: Mapped[float] = mapped_column(Float)
    search_budget: Mapped[int] = mapped_column(Integer)
    budget_exhausted: Mapped[bool] = mapped_column(Boolean)
    optimal_proven: Mapped[bool] = mapped_column(Boolean)
    runner_up: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ReturnRecord(Base):
    """A partial (or full) return against a quote. Never mutates the
    original Quote row; recomputes allocation over the remaining units."""

    __tablename__ = "return_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey("quotes.id"), index=True)
    returned_unit_refs: Mapped[list] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
    refund_minor: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
