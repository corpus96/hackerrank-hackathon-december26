"""Bounded Gemini tool-calling loop with max 1 self-correction turn and full usage telemetry."""

import json
import os
from dataclasses import dataclass, field
from typing import Any

from campaign_agent.agent.prompts import PROMPT_VERSION, SYSTEM_INSTRUCTIONS
from campaign_agent.agent.tools import CaseToolkit
from campaign_agent.agent.validator import validate_plan
from campaign_agent.config import (
    AGENT_GENERATION_TEMPERATURE,
    AGENT_THINKING_LEVEL,
    MAXIMUM_OUTPUT_TOKENS_PER_CALL,
    MAXIMUM_TOOL_ROUNDS_PER_CASE,
)
from campaign_agent.data.models import CampaignPlan, EvidenceRef, MarketingRequest
from campaign_agent.runtime.rate_limit import RateLimiter, call_with_backoff
from google import genai
from google.genai import types
from pydantic import ValidationError


@dataclass
class UsageSummary:
    model: str
    calls: int = 0
    prompt_tokens: int = 0
    candidates_tokens: int = 0
    thoughts_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0

    def add_response(self, resp: object) -> None:
        self.calls += 1
        usage = getattr(resp, "usage_metadata", None)
        if not usage:
            return
        self.prompt_tokens += getattr(usage, "prompt_token_count", 0) or 0
        self.candidates_tokens += getattr(usage, "candidates_token_count", 0) or 0
        self.thoughts_tokens += getattr(usage, "thoughts_token_count", 0) or 0
        self.cached_tokens += getattr(usage, "cached_content_token_count", 0) or 0
        self.total_tokens += getattr(usage, "total_token_count", 0) or 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "candidates_tokens": self.candidates_tokens,
            "thoughts_tokens": self.thoughts_tokens,
            "cached_tokens": self.cached_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass
class CaseRunResult:
    case_id: str
    plan: CampaignPlan
    validation_errors: list[str]
    correction_used: bool
    fallback_used: bool
    prompt_version: str
    tool_trace: list[dict] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)

    def to_checkpoint_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "prompt_version": self.prompt_version,
            "correction_used": self.correction_used,
            "fallback_used": self.fallback_used,
            "validation_errors": self.validation_errors,
            "tool_trace": self.tool_trace,
            "usage": self.usage,
            "plan": self.plan.model_dump(),
            "csv_row": self.plan.to_csv_row(),
        }


def _conservative_fallback(req: MarketingRequest, errors: list[str]) -> CampaignPlan:
    return CampaignPlan(
        case_id=req.case_id,
        allocations=[],
        unallocated_budget_usd=req.budget_usd,
        decision_metrics=[],
        creative_recommendations=[],
        comparisons=[],
        evidence_refs=[
            EvidenceRef(
                source_id=req.case_id,
                detail=f"Conservative fallback after validation errors: {'; '.join(errors[:3])}",
            )
        ],
        rationale=(
            "Left budget unallocated pending manual review because candidate plan failed "
            "deterministic verification."
        ),
    )


def _extract_function_calls(resp: object) -> list[Any]:
    fcs = getattr(resp, "function_calls", None)
    if fcs:
        return list(fcs)
    candidates = getattr(resp, "candidates", None) or []
    if not candidates:
        return []
    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) or []
    return [p.function_call for p in parts if getattr(p, "function_call", None)]


def _build_initial_context(toolkit: CaseToolkit) -> tuple[dict, dict]:
    """Pre-load the 2 reports every case needs (brief + performance) in Python ($0, ~2 ms)
    so Gemini skips wasted turns while keeping all 7 tools ready for edge cases."""
    brief = toolkit.get_campaign_brief()
    performance = toolkit.query_case_performance()
    return brief, performance


def run_agent_for_case(
    client: genai.Client,
    req: MarketingRequest,
    toolkit: CaseToolkit,
    model: str | None = None,
    limiter: RateLimiter | None = None,
    max_tool_rounds: int = MAXIMUM_TOOL_ROUNDS_PER_CASE,
) -> CaseRunResult:
    """Run bounded tool-calling loop with pre-loaded brief/performance, validation, and max 1 fix turn."""
    model_name = model or os.environ["GEMINI_REASONING_MODEL"]
    usage = UsageSummary(model=model_name)

    # Pre-load the 2 always-needed reports up front in Python to cut API calls by ~50%.
    brief, performance = _build_initial_context(toolkit)

    user_prompt = (
        f"Solve marketing budget request `{req.case_id}` (campaign `{req.campaign_id}`).\n"
        f"- as_of cutoff: {req.as_of}\n"
        f"- decision_deadline: {req.decision_deadline}\n"
        f"- budget_usd: {req.budget_usd}\n"
        f"- objective: {req.objective} (success_event: {req.success_event})\n"
        f"- outcome_value_usd: {req.outcome_value_usd}, incentive_cost_usd: {req.incentive_cost_usd}\n"
        f"- secondary limit: {req.secondary_metric} {req.secondary_operator} {req.secondary_limit_pct}%\n"
        f"- client question: {req.question}\n\n"
        "Pre-loaded Campaign Brief (as_of-safe):\n"
        f"{json.dumps(brief, ensure_ascii=False)}\n\n"
        "Pre-loaded Case Performance, Scopes, and Active Ad Limits (as_of-safe):\n"
        f"{json.dumps(performance, ensure_ascii=False)}\n\n"
        "The brief and performance numbers are already loaded above. Only call extra tools "
        "(get_ab_comparisons, inspect_creative_media, get_video_segments, get_peer_benchmarks, "
        "verify_plan_math) when needed for this question."
    )

    thinking_cfg = (
        types.ThinkingConfig(thinking_level=AGENT_THINKING_LEVEL)
        if AGENT_THINKING_LEVEL
        else None
    )
    contents: list[Any] = [types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)])]
    tools_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTIONS,
        tools=toolkit.as_functions(),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=AGENT_GENERATION_TEMPERATURE,
        thinking_config=thinking_cfg,
    )

    # Phase 1: Bounded tool-calling rounds
    for _ in range(max_tool_rounds):
        resp = call_with_backoff(
            lambda: client.models.generate_content(
                model=model_name,
                contents=contents,
                config=tools_config,
            ),
            limiter=limiter,
        )
        usage.add_response(resp)
        candidates = getattr(resp, "candidates", None) or []
        if candidates and getattr(candidates[0], "content", None):
            contents.append(candidates[0].content)

        fn_calls = _extract_function_calls(resp)
        if not fn_calls:
            break

        tool_response_parts = []
        for fc in fn_calls:
            args = dict(fc.args) if getattr(fc, "args", None) else {}
            result = toolkit.dispatch(fc.name, args)
            tool_response_parts.append(
                types.Part.from_function_response(name=fc.name, response=result)
            )
        contents.append(types.Content(role="user", parts=tool_response_parts))

    # Phase 2: Forced tools-disabled structured JSON finalization
    finalize_msg = (
        "Now emit the final CampaignPlan JSON matching the schema strictly.\n"
        f"Allowed source_ids in EvidenceCatalog: {json.dumps(toolkit.catalog.as_sorted_list())}"
    )
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=finalize_msg)]))

    final_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTIONS,
        response_mime_type="application/json",
        response_schema=CampaignPlan,
        temperature=AGENT_GENERATION_TEMPERATURE,
        max_output_tokens=MAXIMUM_OUTPUT_TOKENS_PER_CALL,
        thinking_config=thinking_cfg,
    )
    final_resp = call_with_backoff(
        lambda: client.models.generate_content(
            model=model_name,
            contents=contents,
            config=final_config,
        ),
        limiter=limiter,
    )
    usage.add_response(final_resp)

    plan: CampaignPlan | None = None
    try:
        plan = CampaignPlan.model_validate_json(final_resp.text or "")
        errors = validate_plan(
            plan,
            req,
            toolkit.snapshot["scopes"],
            toolkit.snapshot["active_limits"],
            toolkit.snapshot["metrics_by_key"],
            toolkit.catalog.valid_ids,
        )
    except ValidationError as exc:
        errors = [f"INVALID_OR_TRUNCATED_JSON: {exc.errors()[0].get('msg', 'invalid JSON')}"]

    # Phase 3: At most 1 self-correction turn if JSON parsing or deterministic validator fails
    correction_used = False
    fallback_used = False
    if errors:
        correction_used = True
        original_snippet = (
            plan.model_dump_json()
            if plan is not None
            else "(Previous JSON was truncated or malformed — keep strings brief and avoid repetition!)"
        )
        fix_prompt = (
            "Your candidate CampaignPlan failed verification with these exact errors:\n"
            + "\n".join(f"- {e}" for e in errors)
            + "\n\nFix ALL errors and return a concise, valid CampaignPlan JSON.\n"
            f"Original candidate:\n{original_snippet}\n"
            f"Allowed source_ids: {json.dumps(toolkit.catalog.as_sorted_list())}"
        )
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=fix_prompt)]))
        fix_resp = call_with_backoff(
            lambda: client.models.generate_content(
                model=model_name,
                contents=contents,
                config=final_config,
            ),
            limiter=limiter,
        )
        usage.add_response(fix_resp)
        try:
            plan = CampaignPlan.model_validate_json(fix_resp.text or "")
            errors = validate_plan(
                plan,
                req,
                toolkit.snapshot["scopes"],
                toolkit.snapshot["active_limits"],
                toolkit.snapshot["metrics_by_key"],
                toolkit.catalog.valid_ids,
            )
        except ValidationError as exc:
            plan = None
            errors = [f"INVALID_OR_TRUNCATED_JSON: {exc.errors()[0].get('msg', 'invalid JSON')}"]

        if errors or plan is None:
            fallback_used = True
            plan = _conservative_fallback(req, errors)

    return CaseRunResult(
        case_id=req.case_id,
        plan=plan,
        validation_errors=errors,
        correction_used=correction_used,
        fallback_used=fallback_used,
        prompt_version=PROMPT_VERSION,
        tool_trace=toolkit.trace,
        usage=usage.to_dict(),
    )
