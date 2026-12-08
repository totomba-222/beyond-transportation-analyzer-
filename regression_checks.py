"""Regression checks for the source files used during the Beyond Transportation fixes.
Run from this directory with: python3 regression_checks.py
"""
from pathlib import Path

from app_logic import process_uploads
from readers import read_report
from reconciliation import reconcile

UPLOAD = Path("/home/ubuntu/upload")
FIRST = UPLOAD / "FirstAllstates.xlsx"
SC_STATE = UPLOAD / "RS&AZSep28-Oct2.xlsx"


def check_oregon():
    result = process_uploads([("FirstAllstates.xlsx", FIRST.read_bytes())], [])
    oregon = result.main[result.main.state.eq("OR")]
    assert len(oregon) == 401, len(oregon)
    assert round(oregon.main_amount.sum(), 2) == 25081.75


def check_azmi():
    result = process_uploads(
        [("FirstAllstates.xlsx", FIRST.read_bytes())],
        [(SC_STATE.name, SC_STATE.read_bytes())],
        state_overrides={SC_STATE.name: "S.CA"},
    )
    row = result.rec[result.rec.main_trip_id.eq("10153960")].iloc[0]
    assert row.main_miles == 34 and row.main_revenue == 97
    assert row.state_miles == 34 and row.state_revenue == 97
    assert row.match_tier == "T4 driver+trip+miles"
    assert row.audit_status == "EXACT MATCH"

    # Reverse the state workbook rows. The result must not depend on row order.
    parsed = read_report(SC_STATE.read_bytes(), SC_STATE.name, "state", state_hint="S.CA")
    reversed_state = parsed.records.iloc[::-1].reset_index(drop=True)
    main_sc = result.main[result.main.state.eq("S.CA")].reset_index(drop=True)
    reversed_result = reconcile(main_sc, reversed_state)
    row = reversed_result[reversed_result.main_trip_id.eq("10153960")].iloc[0]
    assert row.main_miles == 34 and row.state_miles == 34
    assert row.main_revenue == 97 and row.state_revenue == 97
    assert row.audit_status == "EXACT MATCH"


if __name__ == "__main__":
    check_oregon()
    check_azmi()
    print("Oregon regression: PASS (401 trips, $25,081.75)")
    print("Azmi regression: PASS (Trip ID 10153960 -> 34 miles, $97, S.CA)")
