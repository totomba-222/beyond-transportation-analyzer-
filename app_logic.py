"""UI-independent processing used by app.py (and tested without Streamlit)."""
from __future__ import annotations
from dataclasses import dataclass, field
import pandas as pd
import classification as C, reconciliation as R, readers
from config import BASE_DRIVER_STATE, DEFAULT_SETTINGS
from normalization import file_hash, norm_name


@dataclass
class Result:
    mains: list = field(default_factory=list)
    sts: list = field(default_factory=list)
    main: pd.DataFrame = None
    st: pd.DataFrame = None
    rec: pd.DataFrame = None
    excluded: pd.DataFrame = None
    control: pd.DataFrame = None
    warnings: list = field(default_factory=list)
    unresolved_state_files: list = field(default_factory=list)   # (filename, suggestion)
    needs_mapping: list = field(default_factory=list)            # (filename, [fields])
    duplicate_uploads: list = field(default_factory=list)
    adjustments: pd.DataFrame = None


def detect_state_by_content(records: pd.DataFrame, extra_map=None):
    """Suggest a state from the drivers' base-map states (>=80% agreement). Suggestion only."""
    base = C.base_map_normalised(extra_map)
    votes = [base[d] for d in records["driver"].unique() if d in base]
    if not votes:
        return None
    top = max(set(votes), key=votes.count)
    return top if votes.count(top) / len(votes) >= 0.8 else None


def process_uploads(main_files, state_files, settings=None, state_overrides=None, editable_map=None,
                    column_overrides=None) -> Result:
    """main_files/state_files: list of (filename, bytes). state_overrides: {filename: state code}."""
    S = {**DEFAULT_SETTINGS, **(settings or {})}
    res, seen = Result(), {}
    # files saved by a phone often lose their extension: recognise the type from the content
    def _ext(name, data):
        low = name.lower()
        if low.endswith((".pdf", ".xlsx", ".xls", ".csv")):
            return name
        if data[:4] == b"%PDF":
            return name + ".pdf"
        if data[:2] == b"PK":
            return name + ".xlsx"
        return name
    main_files = [(_ext(n, d), d) for n, d in main_files]
    state_files = [(_ext(n, d), d) for n, d in state_files]
    def take(lst, role):
        out = []
        for name, data in lst:
            h = file_hash(data)
            if h in seen:
                res.duplicate_uploads.append((name, seen[h])); continue
            seen[h] = name
            hint = None
            if role == "state":
                hint = (state_overrides or {}).get(name) or C.state_from_filename(name)
            else:
                hint = C.state_from_filename(name)       # e.g. First_Alaska.xlsx -> AK, Ever_driven_Nebraska.PDF -> NE
            p = readers.read_report(data, name, role, overrides=(column_overrides or {}).get(name), state_hint=hint)
            res.warnings += [f"{name}: {w}" for w in p.warnings]
            if p.needs_mapping:
                res.needs_mapping.append((name, p.needs_mapping)); continue
            if role == "state" and hint is None:
                # the file name has no state (e.g. 'ACK'): when at least 3 of its drivers are known and >=80% of them are in one state, use that state
                guess = detect_state_by_content(p.records, editable_map)
                if guess and p.records["driver"].nunique() >= 3:
                    p = readers.read_report(data, name, role, overrides=(column_overrides or {}).get(name), state_hint=guess)
                    res.warnings.append(f"{name}: state taken from its drivers = {guess} (the file name has no state) - verify.")
                    out.append(p); continue
                res.unresolved_state_files.append((name, detect_state_by_content(p.records, editable_map)))
                res.warnings.append(f"{name}: state could not be detected from the file name - choose it manually (suggestion: {res.unresolved_state_files[-1][1]}). File NOT included until resolved.")
                continue
            out.append(p)
        return out
    # an EverDriven receipt dropped in the state-report box is still a provider report: read it as one
    from everdriven_pdf import read_everdriven
    main_files, keep = list(main_files), []
    for name, data in state_files:
        ed = read_everdriven(data, name) if name.lower().endswith(".pdf") else None
        if ed is not None and len(ed.records):
            main_files.append((name, data))
            res.warnings.append(f"{name}: this is an EverDriven receipt, so it was read as a First/EverDriven report, not a state report.")
        else:
            keep.append((name, data))
    state_files = keep
    # a state report dropped in the First / EverDriven box has no trips as a provider report but has driver payments:
    # move it to the state reports, otherwise its agreed prices are silently lost and the claim is only an estimate
    keep = []
    for name, data in main_files:
        try:
            as_main = readers.read_report(data, name, "main", overrides=(column_overrides or {}).get(name))
            as_state = readers.read_report(data, name, "state", overrides=(column_overrides or {}).get(name)) if not len(as_main.records) else None
        except Exception:
            as_state = None
        if as_state is not None and len(as_state.records) and "driver_pay" in as_state.records and as_state.records.driver_pay.notna().any():
            state_files = list(state_files) + [(name, data)]
            res.warnings.append(f"{name}: this is a state report uploaded in the provider box - it was read as a state report.")
        else:
            keep.append((name, data))
    main_files = keep
    res.mains, res.sts = take(main_files, "main"), take(state_files, "state")
    empty = pd.DataFrame(columns=readers.CANON_COLS)
    res.main = pd.concat([p.records for p in res.mains], ignore_index=True) if res.mains else empty
    res.st = pd.concat([p.records for p in res.sts], ignore_index=True) if res.sts else empty
    if len(res.main):
        res.main = C.classify(res.main, res.st, editable_map)
        res.rec = R.reconcile_all(res.main, res.st, S)
        # copy the state report's agreed price onto the matching provider trip, so every claim uses it
        _price = {r["main_source"]: r["state_claim_price"] for r in res.rec.to_dict("records") if r.get("main_source") and pd.notna(r.get("state_claim_price"))}
        _src = res.main.src_file.astype(str) + "#" + res.main.src_sheet.astype(str) + "!" + res.main.src_row.astype(str)
        res.main["claim_price"] = _src.map(_price).astype(float)
        # remember what these state reports prove (driver -> state, school -> state) for the weeks when a report is missing
        try:
            import learned_store as LS
            learned = LS.learn(res.main, res.st, [file_hash(d) for _n, d in state_files])
            if learned and (learned[0] or learned[1]):
                res.warnings.append(f"Learned from the state reports: {learned[0]} drivers and {learned[1]} school routes (used automatically in later weeks).")
        except Exception:
            pass
        _cost = res.rec.state_source.fillna("").ne("") & res.rec.driver_payment.notna() & res.rec.profit.isna()
        res.rec.loc[_cost, "profit"] = res.rec.loc[_cost, "state_revenue"].fillna(0) - res.rec.loc[_cost, "driver_payment"]
        res.rec["region"] = [C.region_label(s, t) for s, t in zip(res.rec.state, res.rec.trip_name)]
    else:
        res.rec = pd.DataFrame()
    if len(res.main):
        from config import EVERDRIVEN_STATES as EV
        bad = res.main[((res.main.provider == "EVERDRIVEN") & ~res.main.state.isin(EV | {"Unassigned", "NEEDS REVIEW"})) | ((res.main.provider == "FIRST") & res.main.state.isin(EV))]
        if len(bad): res.warnings.append(f"{len(bad)} trips are in a state that belongs to the other provider (Nebraska and Kansas are EverDriven; all other states are First) - check the classification.")
    adjs = [p.adjustments for p in res.mains if len(p.adjustments)]
    res.adjustments = pd.concat(adjs, ignore_index=True) if adjs else pd.DataFrame(columns=["Date", "Type", "Comments", "Amount", "Source"])
    ps = res.mains + res.sts
    ex = [p.excluded for p in ps if len(p.excluded)]
    res.excluded = pd.concat(ex, ignore_index=True) if ex else pd.DataFrame()
    ct = [readers.validate_control_totals(p) for p in ps]
    res.control = pd.concat([c for c in ct if len(c)], ignore_index=True) if any(len(c) for c in ct) else pd.DataFrame()
    return res


def apply_filters(rec, date_range=None, states=None, regions=None, drivers=None, statuses=None, providers=None):
    r = rec
    if date_range and len(date_range) == 2 and date_range[0] and date_range[1]:
        d0, d1 = pd.Timestamp(date_range[0]), pd.Timestamp(date_range[1]) + pd.Timedelta(hours=23, minutes=59)
        r = r[r.date.isna() | ((r.date >= d0) & (r.date <= d1))]   # undated rows stay visible (never silently hidden)
    for col, vals in (("state", states), ("region", regions), ("driver", drivers), ("audit_status", statuses), ("provider", providers)):
        if vals:
            r = r[r[col].isin(vals)]
    return r


def editable_map_frame(extra=None):
    m = C.base_map_normalised(extra)
    return pd.DataFrame(sorted(m.items()), columns=["driver", "state"])


def peek_headers(data: bytes, filename: str):
    """Header cells of the first sheet that looks like it has a header (for the manual column-mapping panel)."""
    try:
        for _, raw in readers._sheets_from_bytes(data, filename):
            h = readers._find_header(raw.reset_index(drop=True))
            if h is not None:
                return [str(c) for c in raw.iloc[h].tolist() if str(c) != "nan"]
            return [str(c) for c in raw.iloc[0].tolist() if str(c) != "nan"]
    except Exception:
        pass
    return []
