"""Strict Pydantic v2 models matching the December 2026 input and output.csv contracts."""

import json
from typing import Literal

from pydantic import BaseModel, Field

MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]
SecondaryOperator = Literal["<=", ">="]
ComparisonStatus = Literal["analyzed", "proposed"]


class MarketingRequest(BaseModel):
    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: Literal["cost_per_outcome", "net_value", "max_confirmed_outcomes"]
    success_event: str
    outcome_value_usd: float | None = None
    incentive_cost_usd: float | None = None
    secondary_metric: str
    secondary_operator: SecondaryOperator
    secondary_limit_pct: float


class ScopeRef(BaseModel):
    scope_id: str


class AllocationItem(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: float


class PrimaryMetric(BaseModel):
    name: str
    value: float | None
    unit: str
    status: MetricStatus


class SecondaryMetric(BaseModel):
    name: str
    value: float | None
    unit: str
    status: MetricStatus
    operator: SecondaryOperator
    limit: float
    meets_limit: bool | None


class DecisionMetricItem(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    spend_usd: float | None = None
    qualifying_outcomes: int | None = None
    primary: PrimaryMetric
    secondary: SecondaryMetric


class CreativeRecommendation(BaseModel):
    ad_variant_id: str | None = None
    element: str
    proposed_change: str
    reference: str | None = None
    reason: str | None = None
    source_id: str | None = None


class ComparisonItem(BaseModel):
    status: ComparisonStatus
    comparison_id: str | None = None
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: float | None = None
    available_for_test_usd: float | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None


class EvidenceRef(BaseModel):
    source_id: str
    detail: str


class CampaignPlan(BaseModel):
    case_id: str
    allocations: list[AllocationItem] = Field(default_factory=list)
    unallocated_budget_usd: float
    decision_metrics: list[DecisionMetricItem] = Field(default_factory=list)
    creative_recommendations: list[CreativeRecommendation] = Field(default_factory=list)
    comparisons: list[ComparisonItem] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    rationale: str

    def to_csv_row(self) -> dict[str, object]:
        """Serialize into the exact 8-column output.csv row with compact single-line JSON."""
        unalloc = (
            int(self.unallocated_budget_usd)
            if float(self.unallocated_budget_usd).is_integer()
            else round(self.unallocated_budget_usd, 2)
        )
        return {
            "case_id": self.case_id,
            "allocations_json": json.dumps(
                [a.model_dump(exclude_none=True) for a in self.allocations],
                separators=(",", ":"),
                ensure_ascii=False,
            ),
            "unallocated_budget_usd": unalloc,
            "decision_metrics_json": json.dumps(
                [m.model_dump(exclude_none=True) for m in self.decision_metrics],
                separators=(",", ":"),
                ensure_ascii=False,
            ),
            "creative_recommendations_json": json.dumps(
                [c.model_dump(exclude_none=True) for c in self.creative_recommendations],
                separators=(",", ":"),
                ensure_ascii=False,
            ),
            "comparisons_json": json.dumps(
                [
                    c.model_dump(exclude_none=False)
                    if c.status == "proposed"
                    else c.model_dump(exclude_none=True)
                    for c in self.comparisons
                ],
                separators=(",", ":"),
                ensure_ascii=False,
            ),
            "evidence_refs_json": json.dumps(
                [e.model_dump(exclude_none=True) for e in self.evidence_refs],
                separators=(",", ":"),
                ensure_ascii=False,
            ),
            "rationale": " ".join(self.rationale.split()),
        }
