import csv
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_SRC = REPO_ROOT / "code" / "src"
if str(CODE_SRC) not in sys.path:
    sys.path.insert(0, str(CODE_SRC))

from data.repository import (
    get_active_ad_limits,
    get_latest_outcomes,
    get_latest_secondary_reports,
)

DATASET_DIR = REPO_ROOT / "dataset"


def _connect(db_name: str) -> sqlite3.Connection:
    conn = sqlite3.connect(DATASET_DIR / db_name)
    conn.row_factory = sqlite3.Row
    return conn


def test_empty_inputs_return_empty() -> None:
    with _connect("outcome_reports.sqlite") as conn:
        assert get_latest_outcomes(conn, [], "2026-12-31") == []
    with _connect("secondary_reports.sqlite") as conn:
        assert get_latest_secondary_reports(conn, [], "2026-12-31") == []
    with _connect("ad_limits.sqlite") as conn:
        assert get_active_ad_limits(conn, [], "2026-12-31") == []


def test_all_181_future_rows_locked_out_for_scored_cases() -> None:
    with open(DATASET_DIR / "marketing_requests.csv", encoding="utf-8") as f:
        scored_as_of = {row["case_id"]: row["as_of"] for row in csv.DictReader(f)}

    with _connect("case_scopes.sqlite") as conn_cs:
        case_scopes: dict[str, list[str]] = {}
        scope_to_case: dict[str, str] = {}
        for row in conn_cs.execute(
            "SELECT scope_id, case_id FROM case_scopes WHERE case_id IS NOT NULL"
        ):
            case_scopes.setdefault(row["case_id"], []).append(row["scope_id"])
            scope_to_case[row["scope_id"]] = row["case_id"]

    with _connect("delivery_report.sqlite") as conn_dr:
        case_deliveries: dict[str, list[str]] = {}
        delivery_to_case: dict[str, str] = {}
        for row in conn_dr.execute("SELECT delivery_id, scope_id FROM delivery_report"):
            cid = scope_to_case.get(row["scope_id"])
            if cid:
                case_deliveries.setdefault(cid, []).append(row["delivery_id"])
                delivery_to_case[row["delivery_id"]] = cid

    with (
        _connect("outcome_reports.sqlite") as conn_or,
        _connect("secondary_reports.sqlite") as conn_sr,
        _connect("ad_limits.sqlite") as conn_al,
    ):
        future_outcomes_in_db = sum(
            1
            for r in conn_or.execute("SELECT delivery_id, reported_on FROM outcome_reports")
            if (cid := delivery_to_case.get(r["delivery_id"])) in scored_as_of
            and r["reported_on"] > scored_as_of[cid]
        )
        future_secondary_in_db = sum(
            1
            for r in conn_sr.execute("SELECT delivery_id, reported_on FROM secondary_reports")
            if (cid := delivery_to_case.get(r["delivery_id"])) in scored_as_of
            and r["reported_on"] > scored_as_of[cid]
        )
        future_ad_limits_in_db = sum(
            1
            for r in conn_al.execute("SELECT scope_id, reported_on FROM ad_limits")
            if (cid := scope_to_case.get(r["scope_id"])) in scored_as_of
            and r["reported_on"] > scored_as_of[cid]
        )

        assert future_outcomes_in_db == 54
        assert future_secondary_in_db == 11
        assert future_ad_limits_in_db == 116
        assert future_outcomes_in_db + future_secondary_in_db + future_ad_limits_in_db == 181

        for case_id, as_of in scored_as_of.items():
            d_ids = case_deliveries.get(case_id, [])
            s_ids = case_scopes.get(case_id, [])

            outcomes = get_latest_outcomes(conn_or, d_ids, as_of)
            for r in outcomes:
                assert r["reported_on"] <= as_of
            assert len({(r["delivery_id"], r["event"]) for r in outcomes}) == len(outcomes)

            secondaries = get_latest_secondary_reports(conn_sr, d_ids, as_of)
            for r in secondaries:
                assert r["reported_on"] <= as_of
            assert len({(r["delivery_id"], r["metric"]) for r in secondaries}) == len(secondaries)

            limits = get_active_ad_limits(conn_al, s_ids, as_of)
            for r in limits:
                assert r["reported_on"] <= as_of
                assert r["effective_on"] <= as_of
            assert len({(r["scope_id"], r["ad_id"]) for r in limits}) == len(limits)


def test_scope_1017_ad_50_sees_dec_16_zero_stop() -> None:
    with _connect("ad_limits.sqlite") as conn_al:
        dec_11 = {
            r["ad_id"]: r
            for r in get_active_ad_limits(conn_al, ["scope_1017"], "2026-12-11")
        }
        assert dec_11["ad_50"]["limit_id"] == "ad-limit_428"
        assert dec_11["ad_50"]["max_spend_usd"] == 125.0

        dec_16 = {
            r["ad_id"]: r
            for r in get_active_ad_limits(conn_al, ["scope_1017"], "2026-12-16")
        }
        assert dec_16["ad_50"]["limit_id"] == "ad-limit_429"
        assert dec_16["ad_50"]["max_spend_usd"] == 0.0
        assert dec_16["ad_50"]["remaining_capacity"] == 0
        assert dec_16["ad_50"]["effective_on"] == "2026-12-16"

        # Even on Dec 18 (after Dec 17 reported_on), Dec 21 effective_on is not active yet.
        dec_18 = {
            r["ad_id"]: r
            for r in get_active_ad_limits(conn_al, ["scope_1017"], "2026-12-18")
        }
        assert dec_18["ad_50"]["limit_id"] == "ad-limit_429"
        assert dec_18["ad_50"]["max_spend_usd"] == 0.0

        dec_21 = {
            r["ad_id"]: r
            for r in get_active_ad_limits(conn_al, ["scope_1017"], "2026-12-21")
        }
        assert dec_21["ad_50"]["limit_id"] == "ad-limit_430"
        assert dec_21["ad_50"]["max_spend_usd"] == 125.0
