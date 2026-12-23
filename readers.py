"""File readers. One public entry point: read_report().

Every parsed record keeps src_file / src_sheet / src_row (the 1-based row number
in the original sheet), so any number on any report can be traced to its source.
Rows that are not trips (Total, sub-total, blank-driver rows) are never dropped
silently: they go to `excluded` and, when they carry numbers, to `control_totals`
so they can be checked against the recomputed detail sums.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from normalization import (file_hash, is_total_label, is_total_text, norm_name, norm_trip,
                           norm_trip_id, parse_date, to_number)

# header synonyms, matched on the header with all non-alphanumerics removed
SYN = {
    "driver": {"drivername", "driver", "drivers"},
    "trip_id": {"tripcode", "tripid", "tripnumber", "tripno", "tripnum", "trip", "runid", "confirmation", "confirmationnumber"},
    "date": {"date", "tripdate", "servicedate", "pickupdate"},
    "trip_name": {"tripname", "school", "tripdescription", "description", "route", "routename"},
    "district": {"district", "schooldistrict", "districtname", "districtcode", "districtid", "servicearea"},
    "miles": {"totalmiles", "miles", "mileage", "totalmileage"},
    "net_pay": {"netpay"},
    "gross_pay": {"grosspay"},
    "deduction": {"deduction", "deductions"},
    "spiff": {"spiff"},
    "revenue": {"revenue", "contract", "contractprice", "contractrevenue", "tripprice", "price", "totalrevenue"},
    "agreed_price": {"agreedprice", "agreed", "approvedprice", "approvedtripprice", "agreedtripprice"},
    "driver_pay": {"payment", "pay", "driverpay", "driverpayment", "driverpayments", "amount"},
    "cancel": {"cancellationreason", "cancelreason"},
}
CANON_COLS = ["src_file", "src_sheet", "src_row", "provider", "role", "state_hint",
              "driver_disp", "driver", "trip_id", "date", "trip_name", "district", "trip_key",
              "miles", "main_amount", "revenue", "paid_revenue", "agreed_price", "driver_pay", "gross_pay", "spiff",
              "cancelled", "flags"]


def _key(h) -> str:
    return re.sub(r"[^a-z0-9]", "", str(h).lower())


@dataclass
class ParsedReport:
    filename: str
    sha256: str
    role: str                      # 'main' | 'state'
    provider: str                  # FIRST | EVERDRIVEN | STATE | UNKNOWN
    records: pd.DataFrame
    excluded: pd.DataFrame
    control_totals: pd.DataFrame
    mapping: dict = field(default_factory=dict)      # canonical field -> source header (what was assumed)
    warnings: list = field(default_factory=list)
    needs_mapping: list = field(default_factory=list)  # fields the user must map
    adjustments: pd.DataFrame = field(default_factory=pd.DataFrame)   # non-trip adjustments (e.g. EverDriven drug test)
    precomputed_checks: pd.DataFrame | None = None


def _find_header(raw: pd.DataFrame, max_scan=25):
    for i in range(min(max_scan, len(raw))):
        keys = [_key(v) for v in raw.iloc[i].tolist()]
        if any(k in SYN["driver"] for k in keys) and sum(any(k in s for s in SYN.values()) for k in keys) >= 2:
            return i
    return None


def _map_columns(cols, overrides=None):
    m = {}
    for c in cols:
        k = _key(c)
        for canon, syns in SYN.items():
            if k in syns and canon not in m:
                m[canon] = c
    # a typo in a header ('REVENU', 'Drivr name') must not stop a report: fuzzy match what is still unmatched (long headers only)
    import difflib
    matched = {c for c in m.values()}
    for c in cols:
        k = _key(c)
        if c in matched or len(k) < 5 or not k.isalpha():
            continue
        for canon, syns in SYN.items():
            if canon in m:
                continue
            hit = difflib.get_close_matches(k, [s for s in syns if len(s) >= 5], n=1, cutoff=0.85)
            if hit:
                m[canon] = c; matched.add(c); break
    tm = [c for c in cols if _key(c) == "totalmiles"]
    if tm:
        m["miles"] = tm[0]          # TOTAL MILES (incl. return miles) wins over MILES
    for canon, col in (overrides or {}).items():
        if col in cols:
            m[canon] = col
    return m


def _sheets_from_bytes(data: bytes, filename: str):
    low = filename.lower()
    if low.endswith(".csv"):
        yield "csv", pd.read_csv(io.BytesIO(data), header=None, dtype=object, keep_default_na=False, na_values=[""])
        return
    xl = pd.ExcelFile(io.BytesIO(data))
    for sh in xl.sheet_names:
        yield sh, xl.parse(sh, header=None, dtype=object)


def read_report(data: bytes, filename: str, role: str = "main", overrides: dict | None = None,
                state_hint: str | None = None, first_revenue_col: str = "net_pay") -> ParsedReport:
    """Parse one uploaded report. `overrides` = {canonical_field: source_header}
    is the manual column mapping supplied by the user."""
    sha = file_hash(data)
    low = filename.lower()
    if low.endswith(".pdf"):
        from everdriven_pdf import read_everdriven
        ed = read_everdriven(data, filename, state_hint) if role == "main" else None
        if ed is not None:
            return ed
        from pdf_reader import pdf_to_sheets
        sheets, pdf_warn = pdf_to_sheets(data)
    else:
        sheets, pdf_warn = list(_sheets_from_bytes(data, filename)), []
    recs, excl, ctrl, warns = [], [], [], list(pdf_warn)
    row_adj = []                                  # money lines with no driver and no trip code (e.g. "Car Seat Reimbursements"): not trips, but part of the net total
    used_map, provider = {}, "UNKNOWN"
    ocr_used = any("OCR" in w for w in pdf_warn)

    if role == "state" and len(sheets) > 1:
        # state workbooks often carry a Summary and/or copies of the same rows: import ONE trip-level sheet only
        def _score(item):
            n = str(item[0]).lower(); sc = len(item[1]) / 1000
            if any(k in n for k in ("itemized", "detail", "trip-wise", "tripwise", "trip wise")): sc += 100
            if "summary" in n: sc -= 100
            return sc
        best = max(sheets, key=_score)
        for nm, _ in sheets:
            if nm != best[0]: warns.append(f"Sheet '{nm}': not imported (the trip-level sheet '{best[0]}' is used, so nothing is counted twice).")
        sheets = [best]
    skip_summary = False
    for sheet, raw in sheets:
        if skip_summary and "summary" in str(sheet).lower():
            warns.append(f"Sheet '{sheet}': summary sheet not imported as trips (the Details sheet is used)."); continue
        raw = raw.reset_index(drop=True)
        h = _find_header(raw)
        if h is None:
            warns.append(f"Sheet '{sheet}': no recognisable header row (needs a DRIVER NAME column) - skipped.")
            continue
        cols = [str(c).strip() if not pd.isna(c) else f"unnamed_{j}" for j, c in enumerate(raw.iloc[h].tolist())]
        body = raw.iloc[h + 1:].copy()
        body.columns = cols
        m = _map_columns(cols, overrides)
        if role == "main" and "trip_id" not in m and "date" not in m:
            warns.append(f"Sheet '{sheet}': summary sheet (no trip id / date) not imported as trips - used only as reference.")
            continue
        # --- decide provider / meaning of money columns (never assume NET PAY = revenue blindly)
        is_first_layout = "net_pay" in m and "gross_pay" in m and "trip_id" in m and "revenue" not in m
        if role == "main":
            if is_first_layout:
                provider = "FIRST"
                m["main_amount"] = m.get(first_revenue_col, m["net_pay"])
            else:
                provider = "EVERDRIVEN" if "everdriven" in low or "ever driven" in low else "UNKNOWN"
                cand = m.get("revenue") or m.get("net_pay")
                if cand is None:
                    return ParsedReport(filename, sha, role, provider, pd.DataFrame(columns=CANON_COLS),
                                        pd.DataFrame(), pd.DataFrame(), m, warns + [
                                            f"Sheet '{sheet}': cannot tell which column is the company revenue."],
                                        ["main_amount"])
                m["main_amount"] = cand
                warns.append(f"Sheet '{sheet}': main revenue taken from '{cand}' (layout not a known First report) - confirm in the mapping panel.")
        else:
            provider = "STATE"
            rev = m.get("revenue") or m.get("net_pay")
            pay = m.get("driver_pay")
            if rev is None or pay is None:
                return ParsedReport(filename, sha, role, provider, pd.DataFrame(columns=CANON_COLS),
                                    pd.DataFrame(), pd.DataFrame(), m, warns,
                                    [f for f, v in (("revenue", rev), ("driver_pay", pay)) if v is None])
            m["revenue"], m["driver_pay"] = rev, pay
            if "revenue" in SYN and _key(rev) != "revenue":
                warns.append(f"'{filename}': no 'Revenue' column - using '{rev}' as state revenue.")
        used_map.update(m)
        # First workbooks commonly contain both MILES and TOTAL MILES.  The
        # latter is deliberately selected by _map_columns because it includes
        # return miles; the former is not a missing-data problem or a silent
        # parsing failure, so do not report it as an ignored numeric column.
        _lower_priority = {c for c in cols if _key(c) == "miles" and _key(m.get("miles", "")) == "totalmiles"}
        unmapped = [c for c in cols if c not in m.values() and c not in _lower_priority and not c.startswith("unnamed_")
                    and body[c].map(to_number).notna().any() and _key(c) not in ("batchid", "drivecode", "returnmiles")]
        if unmapped:
            warns.append(f"'{filename}' / '{sheet}': numeric columns ignored: {unmapped}")
        stray = [c for c in cols if c.startswith("unnamed_") and body[c].notna().any()]
        if stray:
            warns.append(f"'{filename}' / '{sheet}': unlabeled column(s) contain data and were not imported ({len(stray)}) - review source.")

        num = lambda c: body[m[c]].map(to_number) if c in m else pd.Series(np.nan, index=body.index)
        drv_raw = body[m["driver"]]
        # --- total rows must never be counted as trips (that would double every number): a total is recognised by its label in ANY text cell
        #     ("Total", "Grand total", "Total payments"...), or by being a money row with no driver / trip id / date / trip name at all
        _money0 = [m[c] for c in ("main_amount", "revenue", "driver_pay") if c in m]
        _any_money0 = pd.concat([body[c].map(to_number).notna() for c in _money0], axis=1).any(axis=1) if _money0 else pd.Series(False, index=body.index)
        _blank = lambda ser: ser.isna() | ser.astype(str).str.strip().isin(["", "nan", "None"])
        _tot_text = body.apply(lambda r_: any(is_total_text(v) for v in r_.tolist() if isinstance(v, str)), axis=1) if len(body) else pd.Series(False, index=body.index)
        _ident = [m[c] for c in ("trip_id", "date", "trip_name") if c in m]
        _no_ident = _blank(body[_ident[0]]) if _ident else pd.Series(False, index=body.index)
        for _c in _ident[1:]: _no_ident &= _blank(body[_c])
        _tot_noid = _any_money0 & _no_ident & _blank(drv_raw)
        # grouped layout (driver written only on the first row of each group, e.g. Nebraska 'Details'): forward-fill
        _hd = drv_raw.notna() & ~drv_raw.astype(str).str.strip().isin(["", "nan", "None"])
        _mc = [m[c] for c in ("main_amount", "revenue", "driver_pay") if c in m]
        _money = pd.concat([body[c].map(to_number).notna() for c in _mc], axis=1).any(axis=1) if _mc else pd.Series(False, index=body.index)
        if _money.sum() and (_money & ~_hd).sum() > 0.5 * _money.sum() and _hd.any():
            drv_raw = drv_raw.where(_hd, np.nan).ffill()
            body[m["driver"]] = drv_raw
            warns.append(f"Sheet '{sheet}': driver names carried down from the first row of each group.")
        has_driver = drv_raw.notna() & ~drv_raw.astype(str).str.strip().isin(["", "nan", "None"])
        _old_total = drv_raw.map(is_total_label) & has_driver                       # a plain 'Total' label in the driver column (the original rule)
        is_tot = _old_total | (_tot_text & (_any_money0 | has_driver)) | (_tot_noid & has_driver)      # blank-driver rows are totals only when the driver was carried down by forward fill
        money_cols = [m[c] for c in ("main_amount", "revenue", "driver_pay") if c in m]
        any_money = pd.concat([body[c].map(to_number).notna() for c in money_cols], axis=1).any(axis=1) if money_cols else pd.Series(False, index=body.index)

        # control totals + exclusions (never silent)
        for idx in body.index[is_tot | (~has_driver & any_money)]:
            kind = "TOTAL" if _old_total[idx] else "SUBTOTAL/UNLABELED"      # extra detected totals / per-driver subtotals are excluded but not compared with the whole-sheet sum
            ctrl.append({"src_file": filename, "src_sheet": sheet, "src_row": idx + 1, "kind": kind,
                         "declared_revenue": to_number(body.at[idx, m.get("agreed_price") or m.get("main_amount") or m.get("revenue")]) if (m.get("agreed_price") or m.get("main_amount") or m.get("revenue")) else np.nan,
                         "declared_driver_pay": to_number(body.at[idx, m["driver_pay"]]) if "driver_pay" in m else np.nan,
                         "declared_miles": to_number(body.at[idx, m["miles"]]) if "miles" in m else np.nan,
                         "block_start_row": None})
        for idx in body.index[~has_driver | is_tot]:
            if body.loc[idx].notna().any():
                excl.append({"src_file": filename, "src_sheet": sheet, "src_row": idx + 1,
                             "reason": "total row" if is_tot[idx] else ("subtotal / unlabeled numbers (no driver)" if any_money[idx] else "stray text, no driver")})

        if role == "main" and "main_amount" in m and "trip_name" in m:
            for idx in body.index[~has_driver & ~is_tot & any_money]:
                amt, label = to_number(body.at[idx, m["main_amount"]]), str(body.at[idx, m["trip_name"]]).strip()
                if pd.notna(amt) and label not in ("", "nan", "None") and abs(amt) > 0.0001:
                    row_adj.append({"Date": body.at[idx, m["date"]] if "date" in m else "", "Type": "First financial adjustment", "Comments": label, "Amount": float(amt),
                                    "Source": f"{filename}#{sheet}#row {idx + 1}"})
                    warns.append(f"{filename} / {sheet}: line '{label}' ({amt:,.2f}) has no driver or trip code - kept as an adjustment, not a trip.")
        det = body[has_driver & ~is_tot].copy()
        _rk = m.get("main_amount") if role == "main" else m.get("revenue"); _pk = m.get("driver_pay") if role == "state" else None
        if _rk is not None and len(det) > 2:
            _rv = body[_rk].map(to_number); _pv = body[_pk].map(to_number) if _pk else None
            for i in [i for i in det.index if pd.notna(_rv[i])][-3:]:
                prev = det.index[det.index < i]
                if len(prev) < 2: continue
                sr = _rv[prev].sum()
                same_pay = True if _pv is None else (pd.isna(_pv[i]) or abs(_pv[i] - _pv[prev].sum()) < 0.015)
                if sr > 0 and abs(_rv[i] - sr) < 0.015 and same_pay:
                    ctrl.append({"src_file": filename, "src_sheet": sheet, "src_row": i + 1, "kind": "TOTAL",
                                 "declared_revenue": _rv[i], "declared_driver_pay": _pv[i] if _pv is not None else np.nan,
                                 "declared_miles": to_number(body.at[i, m["miles"]]) if "miles" in m else np.nan, "block_start_row": None})
                    excl.append({"src_file": filename, "src_sheet": sheet, "src_row": i + 1, "reason": "total row (equals the sum of the rows above)"})
                    warns.append(f"'{filename}' / '{sheet}': row {i + 1} equals the sum of the rows above, so it is a total and was NOT counted as a trip.")
                    det = det.drop(index=i)
        # block ids so per-driver subtotals (S.CA style) can be verified later
        sub_pos = [i for i in body.index if (not has_driver[i]) and any_money[i]]
        blk_of = {}
        start = body.index[0] if len(body) else 0
        for sp in sub_pos:
            for i in det.index[(det.index >= start) & (det.index < sp)]:
                blk_of[i] = sp + 1
            start = sp + 1
        for c in ctrl:
            if c["src_file"] == filename and c["src_sheet"] == sheet and c["kind"] == "SUBTOTAL/UNLABELED":
                rows = [i for i, b in blk_of.items() if b == c["src_row"]]
                c["block_start_row"] = (min(rows) + 1) if rows else None
                c["block_end_row"] = (max(rows) + 1) if rows else None

        out = pd.DataFrame(index=det.index)
        out["src_file"], out["src_sheet"], out["src_row"] = filename, sheet, det.index + 1
        out["provider"], out["role"], out["state_hint"] = provider, role, state_hint
        out["driver_disp"] = det[m["driver"]].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
        out["driver"] = det[m["driver"]].map(norm_name)
        out["trip_id"] = det[m["trip_id"]].map(norm_trip_id) if "trip_id" in m else ""
        out["date"] = det[m["date"]].map(parse_date) if "date" in m else pd.NaT
        out["trip_name"] = det[m["trip_name"]].astype(str).str.strip().where(det[m["trip_name"]].notna(), "") if "trip_name" in m else ""
        out["district"] = det[m["district"]].astype(str).str.strip().where(det[m["district"]].notna(), "") if "district" in m else ""
        out["trip_key"] = out["trip_name"].map(norm_trip)
        out["miles"] = num("miles").loc[det.index]
        out["main_amount"] = num("main_amount").loc[det.index] if role == "main" else np.nan
        out["paid_revenue"] = num("revenue").loc[det.index] if role == "state" else np.nan
        out["agreed_price"] = num("agreed_price").loc[det.index] if role == "state" and "agreed_price" in m else np.nan
        # For state reports, the agreed price is the financial revenue used by
        # reconciliation and all summaries. The original Revenue column stays
        # available as paid_revenue for the Alaska state detail table.
        out["revenue"] = out["agreed_price"].where(out["agreed_price"].notna(), out["paid_revenue"]) if role == "state" else np.nan
        out["driver_pay"] = num("driver_pay").loc[det.index] if role == "state" else np.nan
        # per-trip agreed price with any header suffix, e.g. 'agreed price (Net 45)': used for the claim only, revenue is unchanged
        _cp = next((c for c in cols if _key(c).startswith("agreedprice") or re.fullmatch(r"gross(?:price|revenue)?net\d+", _key(c))), None)
        out["claim_price"] = body[_cp].map(to_number).loc[det.index] if role == "state" and _cp else np.nan
        out["gross_pay"] = num("gross_pay").loc[det.index] if "gross_pay" in m else np.nan
        # Keep Spiff separate for management review. main_amount remains the net amount
        # actually received, so this field is informational and is never added twice.
        out["spiff"] = num("spiff").loc[det.index] if "spiff" in m else np.nan
        out["cancelled"] = det[m["cancel"]].notna() if "cancel" in m else False
        # row-level data-quality flags (kept, never dropped)
        fl = pd.Series("", index=det.index)
        def add(mask, text):
            nonlocal fl
            fl = fl.where(~mask, fl + text + "; ")
        if role == "main":
            add(out["main_amount"].isna(), "MISSING AMOUNT")
        else:
            add(out["revenue"].isna(), "MISSING AGREED/REVENUE"); add(out["driver_pay"].isna(), "MISSING DRIVER PAYMENT")
        if "date" in m:
            raw_has = det[m["date"]].notna()
            add(raw_has & out["date"].isna(), "UNPARSEABLE DATE"); add(~raw_has, "MISSING DATE")
        if role == "main" and "trip_id" in m:
            add(out["trip_id"].eq(""), "MISSING TRIP ID")
        if role == "main" and "gross_pay" in m and "deduction" in m:
            ded = num("deduction").loc[det.index].fillna(0); sp = num("spiff").loc[det.index].fillna(0)
            diff = (out["gross_pay"] - ded + sp - out["main_amount"]).abs() > 0.005
            add(diff.fillna(False), "NET != GROSS-DEDUCTION+SPIFF")
        if role == "main" and out["date"].notna().sum() > 5:       # a date far from the rest of the report is a typo in the source (e.g. 2029)
            _dev = ((out["date"] - out["date"].median()).abs() > pd.Timedelta(days=45)).fillna(False)
            add(_dev, "DATE OUTLIER (check source)")
            if _dev.any(): warns.append(f"'{filename}': {int(_dev.sum())} trips have a date far from the reporting week (e.g. {out.loc[_dev, 'date'].iloc[0]:%Y-%m-%d}) - check the source file.")
        if ocr_used:
            add(pd.Series(True, index=det.index), "OCR SOURCE - VERIFY")
        out["flags"] = fl.str.strip("; ")
        recs.append(out)

    records = pd.concat(recs, ignore_index=True) if recs else pd.DataFrame(columns=CANON_COLS)
    if role == "main" and not records.empty:
        missing_ids = int(records["trip_id"].eq("").sum())
        duplicate_ids = int(records.loc[records["trip_id"].ne(""), "trip_id"].duplicated(keep=False).sum())
        if missing_ids:
            warns.append(f"{filename}: {missing_ids} imported trip row(s) have no Trip ID; they remain visible but require review.")
        if duplicate_ids:
            warns.append(f"{filename}: {duplicate_ids} imported row(s) share a Trip ID; they remain visible and are marked as duplicate during reconciliation.")
    # First can place a financial adjustment in the itemized sheet.  A negative
    # NET PAY row without a Trip ID is money, not a trip (Alaska has a -$80
    # example).  Keep it in adjustments so the net total remains correct while
    # removing it from trip counts and trip reconciliation.
    adjustments = pd.DataFrame(columns=["Date", "Type", "Comments", "Amount", "Source"])
    if role == "main" and not records.empty:
        adj_mask = records["main_amount"].lt(0) & records["trip_id"].fillna("").astype(str).str.strip().eq("")
        if adj_mask.any():
            adjustments = pd.DataFrame({
                "Date": records.loc[adj_mask, "date"].values,
                "Type": "First financial adjustment",
                "Comments": (
                    records.loc[adj_mask, "driver_disp"].astype(str).str.strip()
                    + " — " + records.loc[adj_mask, "trip_name"].astype(str).str.strip()
                ).values,
                "Amount": records.loc[adj_mask, "main_amount"].values,
                "Source": (
                    records.loc[adj_mask, "src_file"].astype(str)
                    + "#" + records.loc[adj_mask, "src_sheet"].astype(str)
                    + "#row " + records.loc[adj_mask, "src_row"].astype(str)
                ).values,
            })
            records = records.loc[~adj_mask].reset_index(drop=True)
    if row_adj:
        adjustments = pd.concat([adjustments, pd.DataFrame(row_adj)], ignore_index=True)
    return ParsedReport(filename, sha, role, provider, records, pd.DataFrame(excl),
                        pd.DataFrame(ctrl), used_map, warns, [], adjustments)


def validate_control_totals(p: ParsedReport) -> pd.DataFrame:
    """Compare each declared Total / sub-total against the recomputed detail sum."""
    rows = []
    r, c = p.records, p.control_totals
    if p.precomputed_checks is not None:
        return p.precomputed_checks
    if c.empty:
        return pd.DataFrame(columns=["src_file", "src_row", "kind", "field", "declared", "computed", "difference"])
    for _, t in c.iterrows():
        for fld, col, dcol in (("revenue", "main_amount" if p.role == "main" else "revenue", "declared_revenue"),
                               ("driver_pay", "driver_pay", "declared_driver_pay"), ("miles", "miles", "declared_miles")):
            decl = t[dcol]
            if pd.isna(decl) or (fld == "driver_pay" and p.role == "main"):
                continue
            sub = r[(r.src_sheet == t.src_sheet)]
            if t.kind == "SUBTOTAL/UNLABELED" and pd.notna(t.get("block_start_row")):
                sub = sub[(sub.src_row >= t.block_start_row) & (sub.src_row <= t.block_end_row)]
            elif t.kind == "SUBTOTAL/UNLABELED":
                continue
            comp = sub[col].sum(min_count=1)
            rows.append({"src_file": t.src_file, "src_row": t.src_row, "kind": t.kind, "field": fld,
                         "declared": decl, "computed": comp, "difference": round(decl - comp, 4) if pd.notna(comp) else np.nan})
    out = pd.DataFrame(rows)
    return out
