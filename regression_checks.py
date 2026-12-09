"""Regression checks for the source files used during the Beyond Transportation fixes.
Run from this directory with: python3 regression_checks.py
"""
from pathlib import Path

from app_logic import process_uploads
from readers import read_report
from reconciliation import reconcile
import ratebook as RB
import simple_reports as SR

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

    # Price Check is separate from reconciliation.  This exact trip must use
    # the OB-04 route price (34 miles / $97), not the IB-04 price (7 miles /
    # $52), and must not create a $45 claim.
    azmi = result.main[result.main.trip_id.eq("10153960")]
    book = RB.load()
    expected = RB.expected(book, "S.CA", azmi.iloc[0].trip_name, azmi.iloc[0].miles, azmi.iloc[0].driver_disp)
    assert expected["rev"] == 97.0, expected
    assert expected["rev_src"] == "route", expected
    _, details, _ = SR.price_check(azmi, book)
    assert details.empty, details.to_dict("records")


if __name__ == "__main__":
    check_oregon()
    check_azmi()
    print("Oregon regression: PASS (401 trips, $25,081.75)")
    print("Azmi regression: PASS (Trip ID 10153960 -> 34 miles, $97, S.CA; no $45 price claim)")
