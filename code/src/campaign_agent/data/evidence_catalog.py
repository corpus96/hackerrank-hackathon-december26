"""Closed EvidenceCatalog and read-only SQLite/CSV/brief store enforcing as_of cutoffs."""

import csv
import re
import sqlite3
from pathlib import Path

from campaign_agent.data.models import MarketingRequest
from data.repository import (
    get_active_ad_limits,
    get_latest_outcomes,
    get_latest_secondary_reports,
)


def _opt_float(val: str) -> float | None:
    s = (val or "").strip()
    return float(s) if s else None


def format_ms_range(start_ms: int, end_ms: int) -> str:
    """Format millisecond video bounds into MM:SS–MM:SS (preserving tenths if non-integer)."""

    def _fmt(ms: int) -> str:
        total_sec = ms / 1000.0
        mins = int(total_sec // 60)
        secs = total_sec - mins * 60
        if abs(secs - round(secs)) < 1e-6:
            return f"{mins:02d}:{round(secs):02d}"
        return f"{mins:02d}:{secs:04.1f}"

    return f"{_fmt(start_ms)}–{_fmt(end_ms)}"


def check_secondary_limit(rate_pct: float | None, operator: str, limit_pct: float) -> bool | None:
    if rate_pct is None:
        return None
    if operator == "<=":
        return rate_pct <= limit_pct + 1e-9
    if operator == ">=":
        return rate_pct >= limit_pct - 1e-9
    raise ValueError(f"Unsupported secondary operator: {operator}")


class EvidenceCatalog:
    """Closed registry of valid source_ids exposed to the agent for a single case."""

    def __init__(self, case_id: str, campaign_id: str) -> None:
        self._sources: dict[str, str] = {
            case_id: "request",
            campaign_id: "campaign_brief",
        }

    def register(self, source_id: str | None, kind: str) -> None:
        if source_id:
            self._sources[source_id] = kind

    @property
    def valid_ids(self) -> set[str]:
        return set(self._sources.keys())

    def as_sorted_list(self) -> list[str]:
        return sorted(self._sources.keys())


class CampaignDataStore:
    """Read-only access to dataset/ SQLite DBs, CSVs, and campaign briefs."""

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = dataset_dir
        self._briefs_by_campaign = self._index_briefs()

    def _connect(self, db_name: str) -> sqlite3.Connection:
        conn = sqlite3.connect(self.dataset_dir / db_name)
        conn.row_factory = sqlite3.Row
        return conn

    def _index_briefs(self) -> dict[str, tuple[str, str]]:
        briefs: dict[str, tuple[str, str]] = {}
        briefs_dir = self.dataset_dir / "campaign_briefs"
        for md_path in sorted(briefs_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8")
            m = re.search(r"`(campaign_\d+)`", text)
            if m:
                briefs[m.group(1)] = (md_path.name, text)
        return briefs

    def load_requests(self, filename: str = "marketing_requests.csv") -> list[MarketingRequest]:
        rows: list[MarketingRequest] = []
        with open(self.dataset_dir / filename, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rows.append(
                    MarketingRequest(
                        case_id=r["case_id"],
                        campaign_id=r["campaign_id"],
                        question=r["question"],
                        as_of=r["as_of"],
                        decision_deadline=r["decision_deadline"],
                        budget_usd=float(r["budget_usd"]),
                        objective=r["objective"],  # type: ignore[arg-type]
                        success_event=r["success_event"],
                        outcome_value_usd=_opt_float(r.get("outcome_value_usd", "")),
                        incentive_cost_usd=_opt_float(r.get("incentive_cost_usd", "")),
                        secondary_metric=r["secondary_metric"],
                        secondary_operator=r["secondary_operator"],  # type: ignore[arg-type]
                        secondary_limit_pct=float(r["secondary_limit_pct"]),
                    )
                )
        return rows

    def get_brief(self, campaign_id: str) -> dict:
        filename, text = self._briefs_by_campaign.get(campaign_id, ("", ""))
        return {"campaign_id": campaign_id, "file": filename, "content": text}

    def get_case_scopes(self, case_id: str) -> dict[str, dict]:
        with self._connect("case_scopes.sqlite") as conn:
            rows = conn.execute(
                "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
                (case_id,),
            ).fetchall()
        return {r["scope_id"]: dict(r) for r in rows}

    def get_deliveries_for_scopes(self, scope_ids: list[str], as_of: str) -> list[dict]:
        if not scope_ids:
            return []
        ph = ",".join("?" for _ in scope_ids)
        with self._connect("delivery_report.sqlite") as conn:
            rows = conn.execute(
                f"SELECT * FROM delivery_report WHERE scope_id IN ({ph}) AND delivery_date <= ? ORDER BY delivery_id",
                [*scope_ids, as_of],
            ).fetchall()
        return [dict(r) for r in rows]

    def get_ads(self, ad_ids: list[str]) -> dict[str, dict]:
        if not ad_ids:
            return {}
        ph = ",".join("?" for _ in ad_ids)
        with self._connect("ads.sqlite") as conn:
            rows = conn.execute(
                f"SELECT * FROM ads WHERE ad_id IN ({ph}) ORDER BY ad_id",
                ad_ids,
            ).fetchall()
        return {r["ad_id"]: dict(r) for r in rows}

    def get_campaign_ads(self, campaign_id: str, ad_source: str | None = None) -> list[dict]:
        with self._connect("ads.sqlite") as conn:
            if ad_source:
                rows = conn.execute(
                    "SELECT * FROM ads WHERE campaign_id = ? AND ad_source = ? ORDER BY ad_id",
                    (campaign_id, ad_source),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ads WHERE campaign_id = ? ORDER BY ad_id",
                    (campaign_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def get_case_snapshot(self, req: MarketingRequest) -> dict:
        """Build the full temporally-clean case snapshot used by both tools and validator."""
        scopes = self.get_case_scopes(req.case_id)
        scope_ids = list(scopes.keys())
        deliveries = self.get_deliveries_for_scopes(scope_ids, req.as_of)
        delivery_ids = [d["delivery_id"] for d in deliveries]

        with (
            self._connect("outcome_reports.sqlite") as conn_or,
            self._connect("secondary_reports.sqlite") as conn_sr,
            self._connect("ad_limits.sqlite") as conn_al,
        ):
            outcomes = get_latest_outcomes(conn_or, delivery_ids, req.as_of)
            secondaries = get_latest_secondary_reports(conn_sr, delivery_ids, req.as_of)
            active_limits_list = get_active_ad_limits(conn_al, scope_ids, req.as_of)

        active_limits = {(r["scope_id"], r["ad_id"]): r for r in active_limits_list}
        outcomes_by_deliv: dict[str, list[dict]] = {}
        for o in outcomes:
            outcomes_by_deliv.setdefault(o["delivery_id"], []).append(o)
        sec_by_deliv: dict[str, list[dict]] = {}
        for s in secondaries:
            sec_by_deliv.setdefault(s["delivery_id"], []).append(s)

        # Aggregate per (scope_id, ad_id) so multi-delivery pairs are handled cleanly.
        grouped: dict[tuple[str, str], list[dict]] = {}
        for d in deliveries:
            grouped.setdefault((d["scope_id"], d["ad_id"]), []).append(d)

        metrics_by_key: dict[tuple[str, str], dict] = {}
        for (sid, aid), deliv_list in grouped.items():
            total_spend = sum(d["spend_usd"] for d in deliv_list)
            qual_count: int | None = 0
            qual_status = "confirmed"
            sec_num: int | None = 0
            sec_den = 0
            sec_status = "confirmed"
            outcome_report_ids: list[str] = []
            secondary_report_ids: list[str] = []
            funnel_events: list[dict] = []

            for d in deliv_list:
                did = d["delivery_id"]
                matched_outcome = None
                for o in outcomes_by_deliv.get(did, []):
                    if o["stage"] == "outcome" and (
                        o["event"] == req.success_event or matched_outcome is None
                    ):
                        matched_outcome = o
                    elif o["stage"] == "funnel":
                        funnel_events.append(
                            {
                                "delivery_id": did,
                                "report_id": o["report_id"],
                                "event": o["event"],
                                "count": o["count"],
                            }
                        )
                if matched_outcome is None:
                    qual_count = None
                    qual_status = "unavailable"
                else:
                    outcome_report_ids.append(matched_outcome["report_id"])
                    if matched_outcome["count"] is None:
                        qual_count = None
                        qual_status = "pending"
                    elif qual_count is not None:
                        qual_count += int(matched_outcome["count"])

                matched_sec = None
                for s in sec_by_deliv.get(did, []):
                    if s["metric"] == req.secondary_metric:
                        matched_sec = s
                        break
                if matched_sec is None and sec_by_deliv.get(did):
                    matched_sec = sec_by_deliv[did][0]

                if matched_sec is None:
                    sec_num = None
                    sec_status = "unavailable"
                else:
                    secondary_report_ids.append(matched_sec["report_id"])
                    if matched_sec["numerator"] is None:
                        sec_num = None
                        sec_status = "pending"
                    elif sec_num is not None:
                        sec_num += int(matched_sec["numerator"])
                        sec_den += int(matched_sec["denominator"] or 0)

            sec_rate: float | None = None
            if sec_status == "confirmed":
                if sec_den > 0 and sec_num is not None:
                    sec_rate = round((sec_num / sec_den) * 100.0, 2)
                else:
                    sec_status = "unavailable"

            meets = (
                check_secondary_limit(sec_rate, req.secondary_operator, req.secondary_limit_pct)
                if sec_status == "confirmed"
                else None
            )

            cpo: float | None = None
            if qual_status == "confirmed" and qual_count and qual_count > 0:
                cpo = round(total_spend / qual_count, 2)

            metrics_by_key[(sid, aid)] = {
                "scope_id": sid,
                "ad_id": aid,
                "delivery_ids": [d["delivery_id"] for d in deliv_list],
                "spend_usd": round(total_spend, 2),
                "qualifying_outcomes": qual_count,
                "outcome_status": qual_status,
                "cost_per_outcome": cpo,
                "secondary_metric": req.secondary_metric,
                "secondary_numerator": sec_num,
                "secondary_denominator": sec_den if sec_status == "confirmed" else None,
                "secondary_rate_pct": sec_rate,
                "secondary_status": sec_status,
                "secondary_operator": req.secondary_operator,
                "secondary_limit_pct": req.secondary_limit_pct,
                "meets_limit": meets,
                "outcome_report_ids": outcome_report_ids,
                "secondary_report_ids": secondary_report_ids,
                "funnel_events": funnel_events,
            }

        return {
            "scopes": scopes,
            "deliveries": deliveries,
            "outcomes": outcomes,
            "secondaries": secondaries,
            "active_limits": active_limits,
            "metrics_by_key": metrics_by_key,
        }

    def get_ab_tests_for_deliveries(self, delivery_ids: list[str], as_of: str) -> list[dict]:
        if not delivery_ids:
            return []
        ph = ",".join("?" for _ in delivery_ids)
        with self._connect("ab_tests.sqlite") as conn:
            comp_ids = [
                r["comparison_id"]
                for r in conn.execute(
                    f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({ph}) AND reported_on <= ?",
                    [*delivery_ids, as_of],
                ).fetchall()
            ]
            if not comp_ids:
                return []
            ph2 = ",".join("?" for _ in comp_ids)
            rows = conn.execute(
                f"SELECT * FROM ab_tests WHERE comparison_id IN ({ph2}) AND reported_on <= ? ORDER BY comparison_id, arm_id, delivery_id",
                [*comp_ids, as_of],
            ).fetchall()
        return [dict(r) for r in rows]

    def get_video_segments(self, delivery_id: str, as_of: str) -> list[dict]:
        with self._connect("video_segment_metrics.sqlite") as conn:
            rows = conn.execute(
                "SELECT * FROM video_segment_metrics WHERE delivery_id = ? AND reported_on <= ? ORDER BY segment_start_ms",
                (delivery_id, as_of),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            starts = d["playbacks_at_start"]
            clicks = d["cta_clicks"]
            d["timestamp_range"] = format_ms_range(d["segment_start_ms"], d["segment_end_ms"])
            d["cta_clicks_per_100_starts"] = (
                round((clicks / starts) * 100.0, 2) if starts and clicks is not None else None
            )
            out.append(d)
        return out

    def get_peer_benchmarks(self, campaign_id: str, as_of: str) -> list[dict]:
        peer_ads = self.get_campaign_ads(campaign_id, ad_source="peer")
        if not peer_ads:
            return []
        ad_ids = [a["ad_id"] for a in peer_ads]
        ph = ",".join("?" for _ in ad_ids)
        with self._connect("delivery_report.sqlite") as conn_dr:
            deliveries = [
                dict(r)
                for r in conn_dr.execute(
                    f"SELECT * FROM delivery_report WHERE ad_id IN ({ph}) AND delivery_date <= ? ORDER BY delivery_id",
                    [*ad_ids, as_of],
                ).fetchall()
            ]
        scope_ids = sorted({d["scope_id"] for d in deliveries})
        deliv_ids = [d["delivery_id"] for d in deliveries]
        scopes = {}
        if scope_ids:
            ph_s = ",".join("?" for _ in scope_ids)
            with self._connect("case_scopes.sqlite") as conn_cs:
                scopes = {
                    r["scope_id"]: dict(r)
                    for r in conn_cs.execute(
                        f"SELECT * FROM case_scopes WHERE scope_id IN ({ph_s})", scope_ids
                    ).fetchall()
                }
        with (
            self._connect("outcome_reports.sqlite") as conn_or,
            self._connect("secondary_reports.sqlite") as conn_sr,
        ):
            outcomes = get_latest_outcomes(conn_or, deliv_ids, as_of)
            secondaries = get_latest_secondary_reports(conn_sr, deliv_ids, as_of)

        return [
            {
                "peer_ads": peer_ads,
                "peer_scopes": list(scopes.values()),
                "peer_deliveries": deliveries,
                "peer_outcomes": outcomes,
                "peer_secondaries": secondaries,
            }
        ]
