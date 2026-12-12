def get_latest_outcomes(conn, delivery_ids: list[str], as_of: str) -> list[dict]:
    """Never SUM snapshots and never peek past as_of"""

    #Adding guardtrail
    if not delivery_ids:
        return []

    placeholders = ",".join("?" for _ in delivery_ids)
    sql = f"""
        WITH ranked AS (
            SELECT report_id, delivery_id, event, stage, count,
                    reported_on, settles_on, measurement_definition, 
                    ROW_NUMBER() OVER (
                        PARTITION BY delivery_id, event
                        ORDER BY reported_on DESC, report_id DESC 
                    ) AS rn
            FROM outcome_reports
            WHERE delivery_id IN ({placeholders})
                AND reported_on <= ?
        )
        SELECT * FROM ranked WHERE rn = 1;
    """

    rows = conn.execute(sql, [*delivery_ids, as_of]).fetchall()

    return [dict(r) for r in rows]


def get_latest_secondary_reports(conn, delivery_ids: list[str], as_of: str) -> list[dict]:
    """Return the latest secondary_reports snapshot per (delivery_id, metric) at or before as_of."""
    if not delivery_ids:
        return []

    placeholders = ",".join("?" for _ in delivery_ids)
    sql = f"""
        WITH ranked AS (
            SELECT report_id, delivery_id, metric, numerator, denominator,
                   window_days, reported_on, settles_on,
                   ROW_NUMBER() OVER (
                       PARTITION BY delivery_id, metric
                       ORDER BY reported_on DESC, report_id DESC
                   ) AS rn
            FROM secondary_reports
            WHERE delivery_id IN ({placeholders})
              AND reported_on <= ?
        )
        SELECT report_id, delivery_id, metric, numerator, denominator,
               window_days, reported_on, settles_on
        FROM ranked
        WHERE rn = 1;
    """
    rows = conn.execute(sql, [*delivery_ids, as_of]).fetchall()
    return [dict(r) for r in rows]


def get_active_ad_limits(conn, scope_ids: list[str], as_of: str) -> list[dict]:
    """Return the active ad_limits row per (scope_id, ad_id) where reported_on <= as_of and effective_on <= as_of."""
    if not scope_ids:
        return []

    placeholders = ",".join("?" for _ in scope_ids)
    sql = f"""
        WITH ranked AS (
            SELECT limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity,
                   effective_on, reported_on, reason,
                   ROW_NUMBER() OVER (
                       PARTITION BY scope_id, ad_id
                       ORDER BY effective_on DESC, reported_on DESC, limit_id DESC
                   ) AS rn
            FROM ad_limits
            WHERE scope_id IN ({placeholders})
              AND reported_on <= ?
              AND effective_on <= ?
        )
        SELECT limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity,
               effective_on, reported_on, reason
        FROM ranked
        WHERE rn = 1;
    """
    rows = conn.execute(sql, [*scope_ids, as_of, as_of]).fetchall()
    return [dict(r) for r in rows]

        

    