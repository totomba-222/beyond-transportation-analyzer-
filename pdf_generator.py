"""Professional PDF reports (reportlab). Portrait pages for summaries, landscape for wide tables,
repeating table headers, page numbers, USD formatting with negatives in red parentheses.
Missing values print as 'n/a' (never 0). Nothing is invented: an empty scope prints a notice."""
import io
from datetime import datetime
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, BaseDocTemplate, Frame, Image, LongTable, NextPageTemplate, PageBreak,
                                PageTemplate, Paragraph, Spacer, TableStyle)
import financial_calculations as F, weekly_reports as W, monthly_reports as M
from config import STATE_NAMES

BRAND, TITLE = "Beyond Transportation", "Beyond Transportation – Financial & Operations Audit Report"
NAVY, TEAL, GOLD = colors.HexColor("#153B5B"), colors.HexColor("#0F766E"), colors.HexColor("#D39B2A")
INK, MUTED, GREY = colors.HexColor("#172B4D"), colors.HexColor("#52606D"), colors.HexColor("#F4F7FA")
try:
    pdfmetrics.registerFont(TTFont("BT-Regular", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("BT-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))
except Exception:
    pass
FONT, FONT_BOLD = ("BT-Regular", "BT-Bold") if "BT-Regular" in pdfmetrics.getRegisteredFontNames() else ("Helvetica", "Helvetica-Bold")
SS = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=SS["Heading1"], fontName=FONT_BOLD, fontSize=16, leading=20, textColor=NAVY, spaceBefore=8, spaceAfter=8)
H2 = ParagraphStyle("h2", parent=SS["Heading2"], fontName=FONT_BOLD, fontSize=11, leading=14, textColor=NAVY, spaceBefore=10, spaceAfter=5)
EXP = ParagraphStyle("exp", fontName=FONT, fontSize=7.5, leading=10, textColor=MUTED, spaceAfter=4)
BODY = ParagraphStyle("b", parent=SS["BodyText"], fontName=FONT, fontSize=8.5, leading=12, textColor=INK)
MONEY_K = ("revenue", "payment", "profit", "difference", "shortfall", "owed", "expected", "actual", "cost", "spent", "price", "paid", "adjust", "pay", "short", "total")

EXPLAIN = [
    ("=Summary by state", "One row per state for driver payments. 'Trips with a pay policy' = trips whose route has a stable usual pay; only those are judged. 'Trips paid above policy' and 'Total excess pay' show overpayment; 'above trip revenue' shows trips where the driver was paid more than the trip earns."),
    ("Totals by state and provider", "The same numbers split by state, with First and EverDriven side by side. Each state normally belongs to one company (Nebraska and Kansas are EverDriven; the others are First)."),
    ("Totals by provider", "How many trips and how much money each company (First or EverDriven) paid Beyond. Revenue/Trip = revenue divided by trips. Revenue % = that company's share of all revenue."),
    ("Totals by state", "One row per state for everything uploaded. Drivers = different drivers, Miles = total miles, Revenue = money paid by First / EverDriven. Trips % and Revenue % = the state's share of the company total."),
    ("Claim: trips short", "Trips where the provider paid the official price minus a fixed $2.50 (42.50 instead of 45, 47.50 instead of 50, 82.50 instead of 85). Shortfall per trip = official minus paid. Total owed = trips x shortfall: this is the amount to claim from the provider."),
    ("CLAIM TO FIRST", "Trips that the provider paid at the wrong (error) price instead of the official price. Total owed = trips x shortfall per trip: this is the amount to claim."),
    ("claim by driver", "The same claim split by driver, so every driver's trips and amount can be checked."),
    ("Paid price vs contract price", "Compares what the provider paid for each trip with the contract price learned from earlier state reports for the same route. 'Below' = possible underpayment, 'above' = paid more than usual. Coverage = share of trips whose contract price is known."),
    ("Trips paid below the contract price", "The individual trips behind the 'below contract price' count: the price paid, the contract price and the difference. Check them with the provider."),
    ("Estimated profit by state", "ESTIMATE for states without a state report: provider revenue minus driver pay estimated from earlier weeks. It is not actual and is replaced by real numbers when the state report arrives."),
    ("Financial performance", "Actual money for this state from its state report. Revenue = what Beyond earns. Driver Payments = paid to drivers. Monitor payments = cost of monitors (no trip revenue). Profit = revenue minus payments. Margin = profit divided by revenue."),
    ("=All states", "Actual money per state from the state reports. Revenue = what Beyond earns, Driver Payments = paid to drivers, Monitor payments = cost of monitors who ride with drivers (no trip revenue). Profit = revenue minus payments; Margin % = profit divided by revenue. n/a = no state report uploaded yet."),
    ("Driver performance", "One row per driver: trips, miles, revenue, payments, profit and margin. Use it to see which drivers earn more or less for the company."),
    ("Revenue bridge", "Explains the gap between what the provider paid and what the state report says Beyond should receive, line by line. The last column must be $0.00; any other number means part of the gap is unexplained."),
    ("Summary by state (difference", "Counts of differences per state: trips with a price difference, trips missing on one side, and monitor payments. Difference = provider revenue minus state revenue (negative = the provider paid less than the state report)."),
    ("trips in the state report but NOT in First", "Trips that appear in the state report but have no matching trip in the provider report. Check whether they were really driven and whether Beyond should claim them or remove them."),
    ("monitor (MO) payments", "Payments to monitors who ride beside the driver. They are costs with no trip revenue of their own, so they are information only, not a discrepancy."),
    ("trips in First but NOT in the state report", "Trips the provider paid Beyond for that are missing from the state report. They may be unrecorded trips or a driver listed under another state."),
    ("price differences by driver", "Price differences grouped by driver, with trips, miles and the amount."),
    ("trips paid above the pay policy", "Trips where the driver was paid more than the usual pay for the same route. Excess pay = driver pay minus the policy. Review for mistakes or approved exceptions."),
    ("paid more than the trip revenue", "Trips where the driver's pay is higher than the trip's own revenue, so Beyond loses money on that trip."),
    ("=Company - all states", "Two periods for the whole company. Difference = current minus previous; Change % = difference divided by the previous value. Payments and profit only include states that have a state report, so also read the like-for-like table."),
    ("Like-for-like", "The same comparison using only the states that have a state report in BOTH periods, so payments, profit and margin are truly comparable."),
    ("State ranking", "States ranked by revenue for the latest month (1 = highest revenue)."),
    ("=Company by month", "One row per month: trips, revenue, payments, profit, margin and averages. MoM % = change versus the previous month. Months with fewer than 4 weeks are partial."),
    ("=State by month", "The same monthly figures for each state."),
    ("=By state", "Each state's trips, revenue, profit and margin for the periods compared; the % columns show the change between them."),
]


def bi_label(text):
    return str(text or "")


def explain_for(title):
    t = str(title or "").lower()
    for key, text in EXPLAIN:
        if (key[1:].lower() == t) if key.startswith("=") else (key.lower() in t): return text
    return None


def usd(v):
    return "n/a" if pd.isna(v) else (f"(${abs(v):,.2f})" if v < -0.004 else f"${abs(v) if abs(v) < 0.005 else v:,.2f}")


def fmt_cell(col, v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return "n/a"
    low = str(col).lower()
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, (int, float, np.integer, np.floating)):
        if low.startswith("trips") and "%" not in low:
            return f"{v:,.0f}"
        if "%" in low or "margin" in low or "change" in low:
            return f"{v:,.1f}%"
        if any(k in low for k in MONEY_K):
            return usd(float(v))
        if "miles" in low:
            return f"{v:,.1f}"
        return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"
    return str(v)


def df_table(df, width, font=7, tight=False):
    df = df.reset_index(drop=True)
    data = [[Paragraph(f"<b>{c}</b>", ParagraphStyle("th", fontName=FONT_BOLD, fontSize=font, textColor=colors.white, leading=font + 2)) for c in df.columns]]
    for _, r in df.iterrows():
        data.append([Paragraph(fmt_cell(c, r[c]).replace("&", "&amp;").replace("<", "&lt;"), ParagraphStyle("td", fontName=FONT, fontSize=font, textColor=INK, leading=font + 2,
                     alignment=2 if isinstance(r[c], (int, float, np.number)) else 0)) for c in df.columns])
    lens = [max(11, max([len(str(c)) * 0.8] + [min(len(fmt_cell(c, v)), 28) for v in df[c].head(150)]) + 2) for c in df.columns]
    tot = sum(lens)
    t = LongTable(data, colWidths=[width * l / tot for l in lens], repeatRows=1)
    pad = 1.5 if tight else 4
    st = [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
          ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
          ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GREY])]
    if len(df):
        st += [("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E5EEF5")),
               ("TEXTCOLOR", (0, -1), (-1, -1), NAVY), ("LINEABOVE", (0, -1), (-1, -1), 1.0, TEAL)]
    t.setStyle(TableStyle(st))
    return t


def _chart(df, x, ys, title):
    if df.empty:
        return None
    fig, ax = plt.subplots(figsize=(7.5, 2.8)); d = df.set_index(x)[ys]
    d.plot(kind="bar", ax=ax, color=["#153B5B", "#0F766E", "#D39B2A"][:len(ys)], width=0.75)
    ax.set_title(title, fontsize=9); ax.set_xlabel(""); ax.tick_params(labelsize=7); ax.legend(fontsize=7)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
    plt.xticks(rotation=20); plt.tight_layout(); b = io.BytesIO(); fig.savefig(b, format="png", dpi=160); plt.close(fig); b.seek(0)
    return Image(b, width=170 * mm, height=63 * mm)


class Report:
    def __init__(self, subtitle, period):
        self.subtitle, self.period, self.story = subtitle, period, []
        self.pw, self.ph = A4; self.lw, self.lh = landscape(A4); self.mode = "P"; self.start = "P"
        self.generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    def _deco(self, c, doc):
        w, h = c._pagesize
        c.saveState(); c.setFillColor(NAVY); c.rect(0, h - 19 * mm, w, 19 * mm, fill=1, stroke=0)
        c.setFillColor(GOLD); c.rect(0, h - 19 * mm, 5 * mm, 19 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white); c.setFont(FONT_BOLD, 10); c.drawString(12 * mm, h - 8 * mm, BRAND)
        c.setFont(FONT, 7.5); c.drawString(12 * mm, h - 13 * mm, bi_label(self.subtitle) + f"  |  Period: {self.period}")
        c.setStrokeColor(TEAL); c.setLineWidth(1.2); c.line(12 * mm, 11 * mm, w - 12 * mm, 11 * mm)
        c.setFillColor(MUTED); c.setFont(FONT, 6.8); c.drawString(12 * mm, 6.5 * mm, f"{BRAND} | generated {self.generated} | USD | Internal use")
        c.drawRightString(w - 12 * mm, 6.5 * mm, f"Page {doc.page}"); c.restoreState()

    def portrait(self):
        if self.mode != "P": self.story += [NextPageTemplate("P"), PageBreak()]; self.mode = "P"
    def land(self):
        if self.mode != "L":
            only_text = not any(isinstance(x, (LongTable, Image, PageBreak)) for x in self.story)
            if only_text:                      # nothing but headings so far: start the document in landscape (no blank page)
                self.start = "L"
            else:
                self.story += [NextPageTemplate("L"), PageBreak()]
            self.mode = "L"
    @property
    def width(self): return (self.pw if self.mode == "P" else self.lw) - 24 * mm

    def section(self, mode):
        self.story += [NextPageTemplate(mode), PageBreak()]; self.mode = mode
    def h1(self, t): self.story.append(Paragraph(bi_label(t), H1))
    def h2(self, t): self.story.append(Paragraph(bi_label(t), H2))
    def p(self, t): self.story.append(Paragraph(t, BODY))
    def kpis(self, d):
        rows = [[k, fmt_cell(k, v)] for k, v in d.items()]
        t = df_table(pd.DataFrame(rows, columns=["KPI", "Value"]).astype(object), 90 * mm, 8)
        self.story += [t, Spacer(1, 6)]
    def table(self, df, title=None, wide=True, font=None, note=None, tight=False, add_total=True):
        (self.land if wide else self.portrait)()
        if title: self.h2(title)
        if df is None or len(df) == 0: self.p("No records in this scope."); return
        # Every numeric report table ends with a visible TOTAL row; percentages are not summed.
        total_helper = getattr(SR, "ensure_total", None)
        if callable(total_helper) and add_total:
            df = total_helper(df)
        self.story.append(df_table(df, self.width, font or (6.5 if len(df.columns) > 9 else 7.5), tight=tight))
        txt = note if note is not None else explain_for(title)
        if txt: self.story += [Spacer(1, 2), Paragraph("<i>What this table shows:</i> " + txt, EXP), Spacer(1, 4)]
    def chart(self, df, x, ys, title):
        img = _chart(df, x, ys, title)
        if img is not None: self.story += [img, Spacer(1, 6)]

    def build(self) -> bytes:
        buf = io.BytesIO()
        doc = BaseDocTemplate(buf, pagesize=A4, title=f"{TITLE} - {self.subtitle}", author=BRAND)
        fp = Frame(12 * mm, 12 * mm, self.pw - 24 * mm, self.ph - 32 * mm, id="fp")
        fl = Frame(12 * mm, 12 * mm, self.lw - 24 * mm, self.lh - 32 * mm, id="fl")
        tp = [PageTemplate("P", [fp], onPage=self._deco, pagesize=A4), PageTemplate("L", [fl], onPage=self._deco, pagesize=landscape(A4))]
        doc.addPageTemplates(tp if self.start == "P" else tp[::-1])
        self.story += [Spacer(1, 26), KeepTogether([Paragraph("_______________________________", BODY),
                       Paragraph("<b>Hatem Elalfy</b><br/>CFO", BODY)])]
        doc.build(self.story); self.pages = doc.page; return buf.getvalue()



def table_pdf(df, title, subtitle="Table", period=""):
    """One table as a PDF (used by the 'Download PDF' button under every table of the app)."""
    R_ = Report(subtitle, period); R_.land(); R_.h1(title)
    if df is None or len(df) == 0: R_.p("No records.")
    else: R_.story.append(df_table(df, R_.width, 6.5 if len(df.columns) > 9 else 7.5))
    return R_.build()


# ---------------------------------------------------------------- report builders
TRIP_COLS = {"date": "Date", "driver": "Driver", "main_trip_id": "Trip ID", "trip_name": "Trip Name", "main_miles": "Miles",
             "main_revenue": "Main Revenue", "state_revenue": "State Revenue", "driver_payment": "Driver Payment",
             "profit": "Profit", "revenue_difference": "Difference", "audit_status": "Status"}
EXC_OK = ["EXACT MATCH", "MATCHED", "STATE REPORT NOT UPLOADED", "MONITOR PAYMENT"]


def _period(rec):
    d = rec.date.dropna() if "date" in rec else []
    if len(d) > 5: d = d[(d - d.median()).abs() <= pd.Timedelta(days=45)]       # a typo'd date (e.g. 2029) must not stretch the period
    return "n/a" if len(d) == 0 else f"{d.min():%Y-%m-%d} to {d.max():%Y-%m-%d}"


def _trip_table(r):
    t = r.sort_values(["driver", "date"])[list(TRIP_COLS)].rename(columns=TRIP_COLS)
    return t


def _status_counts(rec):
    return rec.audit_status.value_counts().rename_axis("Audit Status").reset_index(name="Trips")


def consolidated(rec, main=None, verified=True):
    R_ = Report("Consolidated Company Report", _period(rec))
    R_.h1("Executive Summary"); k = F.kpis(rec, verified); R_.kpis(k)
    R_.p("Revenue = main-company report amount. Driver payments and profit come only from uploaded state reports and only for trips having both a state revenue and a driver payment; missing values are reported, never treated as zero.")
    st = F.state_table(rec, verified); R_.chart(st[st.State != "TOTAL"], "State", ["Revenue", "Driver Payments", "Profit"], "Revenue, payments and profit by state")
    R_.table(st.drop(columns=["Rows missing revenue/payment"], errors="ignore"), "State comparison")
    if "provider" in rec:
        R_.table(F.group_table(rec[rec.provider != ""], "provider").drop(columns=["Rows missing revenue/payment"]), "Revenue by transportation provider")
    R_.table(_status_counts(rec), "Audit status summary", wide=False)
    return R_.build()


def provider_audit(rec, provider, label):
    r = rec[rec.provider == provider]; R_ = Report(f"{label} Audit Report", _period(r))
    R_.h1(f"{label} Audit")
    if r.empty:
        R_.p(f"No {label} records were uploaded. No figures are shown."); return R_.build()
    R_.kpis(F.kpis(r)); R_.table(F.state_table(r).drop(columns=["Rows missing revenue/payment"]), "By state")
    R_.table(_status_counts(r), "Audit status summary", wide=False)
    R_.table(_trip_table(r[~r.audit_status.isin(EXC_OK)]), "Exceptions"); return R_.build()


def state_report(rec, code, trips=True):
    r = rec[rec.state == code]; name = STATE_NAMES.get(code, code)
    R_ = Report(f"{name} - {'Trip Details' if trips else 'Financial Report'}", _period(r))
    R_.h1(name)
    if r.empty:
        R_.p("No records for this state."); return R_.build()
    k = F.kpis(r); R_.kpis({**k, "Avg revenue/trip": k["Revenue"] / k["Trips"] if k["Trips"] else np.nan,
                            "Avg driver payment/trip": (r.driver_payment.sum(min_count=1) / r.driver_payment.notna().sum()) if r.driver_payment.notna().any() else np.nan})
    if not trips:
        R_.table(F.driver_table(r).drop(columns=["Rows missing revenue/payment"]), "Driver performance")
        R_.table(_status_counts(r), "Audit findings", wide=False)
        R_.table(_trip_table(r[~r.audit_status.isin(EXC_OK)]), "Discrepancies and exceptions")
    else:
        R_.table(_trip_table(r), "Individual trip details")
    return R_.build()


def driver_report(rec, state=None):
    r = rec[rec.state == state] if state else rec; R_ = Report("Driver Performance Report", _period(r))
    R_.h1("Driver performance"); R_.table(F.driver_table(r).drop(columns=["Rows missing revenue/payment"]), "Drivers ranked by revenue")
    return R_.build()


def weekly(rec, week=None):
    R_ = Report("Weekly Comparison Report", _period(rec)); R_.h1("Weekly performance comparison")
    t, ci, pi, warns = W.weekly_report(rec, week)
    if t is None: R_.p(warns[0]); return R_.build()
    R_.p(f"Current week: {ci['start']:%Y-%m-%d} to {ci['end']:%Y-%m-%d} (trips {ci['first_trip']:%Y-%m-%d} to {ci['last_trip']:%Y-%m-%d}). "
         f"Previous week: {pi['start']:%Y-%m-%d} to {pi['end']:%Y-%m-%d}.")
    for w in warns: R_.p(f"<b>Warning:</b> {w}")
    R_.table(t, "Company", wide=False)
    for by, lab in (("state", "By state"), ("provider", "By provider")):
        x, *_ = W.weekly_report(rec, week, by=by)
        if x is not None and len(x): R_.table(x, lab)
    return R_.build()


def monthly(rec):
    R_ = Report("Monthly Financial Report", _period(rec)); R_.h1("Monthly financial report")
    t = M.monthly_table(rec); R_.chart(t, "Month", ["Revenue", "Driver Payments", "Profit"], "Monthly revenue, payments and profit")
    R_.table(t.drop(columns=["Rows missing revenue/payment"], errors="ignore"), "Company by month")
    s = M.monthly_table(rec, by="state"); R_.table(s.drop(columns=["Rows missing revenue/payment"], errors="ignore"), "State by month")
    return R_.build()


def reconciliation(rec):
    R_ = Report("Revenue Reconciliation Report", _period(rec)); R_.h1("Revenue reconciliation")
    R_.table(pd.crosstab(rec.state, rec.audit_status).reset_index(), "Audit status by state")
    R_.table(_trip_table(rec[rec.revenue_difference.abs() > 0.005]), "Trips with a revenue difference"); return R_.build()


def exceptions(rec, excluded=None, control=None):
    R_ = Report("Exceptions and Discrepancies Report", _period(rec)); R_.h1("Exceptions and discrepancies")
    ex = rec[~rec.audit_status.isin(EXC_OK)]; R_.table(_status_counts(ex), "Exceptions by status", wide=False)
    cols = {**TRIP_COLS, "notes": "Notes", "main_source": "Main source", "state_source": "State source"}
    R_.table(ex.sort_values(["audit_status", "state"])[list(cols)].rename(columns=cols), "All exceptions (with source file#sheet!row)", font=6)
    if control is not None and len(control):
        c = control[control.difference.abs() > 0.005]
        R_.table(c.rename(columns={"src_file": "File", "src_row": "Row"}), "Source-report totals that do not match their own detail rows")
    return R_.build()


def alaska(rec, main, rate):
    R_ = Report("Alaska Rate Audit", _period(rec[rec.state == "AK"])); R_.h1("Alaska rate audit")
    a, b, by_rate, under = F.alaska_audit(rec, main, rate)
    R_.kpis(a); R_.kpis(b); R_.table(by_rate, "Shortfall by rate", wide=False)
    R_.table(_trip_table(under.assign(revenue_difference=-under.shortfall)), "Affected trips"); return R_.build()


# ---------------------------------------------------------------- simple 3-stage reports
import simple_reports as SR


def _fig_img(fig, w=250):
    b = io.BytesIO(); fig.savefig(b, format="png", dpi=150); plt.close(fig); b.seek(0)
    return Image(b, width=w * mm, height=w * mm * 0.33)


def _add_first(R_, main, label, adjustments=None, rate=None, err=None, with_book=False, states_with_report=()):
    R_.h1(f"{label}: overall and by state")
    o = SR.first_overview(main, adjustments); k = {"Total trips": o["Trips"], "Total revenue": o["Revenue"], "Drivers": o["Drivers"], "Miles": o["Miles"]}
    R_.kpis(k)
    if main.provider.nunique() > 1:
        R_.table(SR.provider_table(main), "Totals by provider")
        R_.table(SR.state_provider_table(main), "Totals by state and provider")
    t = SR.first_state_table(main); R_.table(t, "Totals by state (all providers combined)")
    R_.land(); R_.story.append(_fig_img(SR.share_figure(t, ("Trips", "Revenue"))))
    if rate:
        s, grp, drv, _ = SR.first_rate_audit(main, rate, err=err)
        if s["Trips below official rate"]:
            R_.section("L"); R_.h1(f"Alaska rate check ({label} report only)")
            R_.p(f"{s['Trips below official rate']} Alaska trips of {s['Alaska trips in report']} were paid below the official price (the state report agreed price; without it, the fixed ${rate-SR._err(err):,.2f} rule). "
                 f"Total owed by the provider: <b>{usd(s['Total owed'])}</b>. Trip-by-trip detail is in the Excel file.")
            R_.table(grp, "Claim: trips paid below the official price", font=8); R_.table(drv, "Claim by driver", font=7)
            if s["Other trips below the rate (not claimed)"]:
                R_.p(f"Note: {s['Other trips below the rate (not claimed)']} other Alaska trips were paid below the rate at a different price ({s['Other prices (not claimed)']}); "
                     f"they are not part of this claim (shortfall {usd(s['Their shortfall (not claimed)'])}).")
    if with_book:
        import ratebook as RB
        book = RB.load(); pc, _, acc = SR.price_check(main, book, SR._err(err), rate or 45.0)
        if pc.iloc[-1]["Trips paid below contract price"]:
            R_.section("L"); R_.h1("Price check against contract prices (rate book)")
            R_.p("Contract price per route learned from earlier state reports (same route, otherwise same state and miles). Alaska: only trips paid exactly the error price are claimed.")
            R_.table(pc, "Paid price vs contract price, by state", font=7)
            _, cdet, _x = SR.price_check(main, book, SR._err(err), rate or 45.0)
            for st_ in [x for x in pc.State if x != "TOTAL"]:
                dd = cdet[cdet.State == st_]
                if st_ == "Alaska" or dd.empty: continue                      # Alaska has its own claim section above
                gp, gd = SR.claim_tables(dd)
                R_.table(gp, f"{st_} - CLAIM: trips paid below the contract price (by price)", font=7.5, note="")
                R_.table(gd, f"{st_} - claim by driver (trip-by-trip detail is in the Excel file)", font=7, note="")
    un = main[main.state == "Unassigned"]
    if len(un): R_.p(f"<b>Note:</b> {len(un)} trips ({usd(un.main_amount.sum())}) of {un.driver.nunique()} drivers have no state yet (new drivers not found in any state report). "
                     "They are shown as 'Unassigned' - upload the state reports or assign the drivers in the app.")


def _add_states(R_, rec, main=None):
    R_.h1("State reports: revenue, payments, profit and margin")
    R_.p("Executive summary only: one row per state plus a TOTAL row. Trip-level rows are not included here.")
    t = SR.state_financials(rec)
    if t.empty: R_.p("No state reports uploaded."); return
    R_.table(t[["State", "Trips", "Revenue", "Driver Payments", "Profit", "Margin %"]], "State reports: revenue, payments, profit and margin")
    if main is not None and len(main):
        tabs = consolidated_summary_tables(main, rec)
        p = tabs.get("providers", pd.DataFrame()).copy()
        if len(p):
            keep = [c for c in ["Provider", "Trips", "Revenue", "Driver payments", "Profit", "Margin %"] if c in p.columns]
            R_.table(p[keep], "Totals by provider")
        s = tabs.get("states", pd.DataFrame()).copy()
        if len(s):
            keep = [c for c in ["Provider", "State", "Trips", "Revenue", "Driver payments", "Profit", "Margin %"] if c in s.columns]
            R_.table(s[keep], "Totals by state")
    # Keep the UI, Excel and PDF on one source of truth for state shares.
    share = SR.state_share_table(rec)
    R_.table(share, "Shares by state: trips, revenue and profit", font=7.5,
             note="Each percentage uses the corresponding total in the first table. The TOTAL row is a control check and must equal 100%.")
    if t["Monitor payments"].sum() > 0: R_.p("Monitor (MO) payments are costs: they are included in Driver Payments and in Profit; monitors have no trip revenue of their own.")


def _add_disc(R_, rec, rate=45.0, err=None):
    rec = SR.apply_rate_rule(rec, rate, err)
    R_.h1("Differences between First and the state reports")
    t = SR.discrepancy_summary(rec)
    if t.empty: R_.p("No state reports uploaded."); return
    R_.table(SR.revenue_bridge(rec, rate, err), "Revenue bridge: First/EverDriven revenue to state-report revenue (every dollar explained)", font=7)
    R_.table(t, "Summary by state (difference = First revenue - state revenue)", font=6.5)
    for code in rec[rec.state_source != ""].state.unique():
        nm = STATE_NAMES.get(code, code); a, s, f = SR.discrepancy_sections(rec, code)
        claim, other = SR.claim_split(rec, code, rate, err)
        if len(claim):
            R_.table(claim, f"{nm} - CLAIM TO FIRST: trips paid below the agreed price", font=8)
            d = SR.claim_by_driver(rec, code, rate, err)
            if len(d): R_.table(d, f"{nm} - claim by driver (trip-by-trip detail is in the Excel file)", font=7)
        so = SR.state_only_by_driver(rec, code)
        if len(so): R_.table(so, f"{nm} - trips in the state report but NOT in First/EverDriven, by driver (detail is in the Excel file)", font=7)
        mo = SR.monitor_by_driver(rec, code)
        if len(mo): R_.table(mo, f"{nm} - monitor (MO) payments: monitors ride next to the driver, so there is no separate trip revenue (information only, not a discrepancy)", font=7)
        n_acc, amt_acc = SR.accepted_summary(rec[rec.state == code])
        if n_acc: R_.p(f"Note: {n_acc} {nm} trips with other price differences (total {usd(abs(amt_acc))}) are treated as correct and are not part of the claim; only trips short by the fixed ${rate-SR._err(err):,.2f} are claimed.")
        if len(f): R_.table(f, f"{nm} - trips in First but NOT in the state report", font=6.5)


def first_report_long(main, label=None, adjustments=None, rate=None, err=None, with_book=False, states_with_report=()):
    label = label or SR.provider_label(main)
    R_ = Report(f"{label} Report", _period(main)); _add_first(R_, main, label, adjustments, rate, err, with_book, states_with_report); return R_.build()


def states_financial_report(rec, main=None):
    R_ = Report("State Financial Report", _period(rec)); _add_states(R_, rec, main); return R_.build()


def state_three_table_report(main, rec, book=None, rate=45.0, err=None):
    """One visible management report with exactly three tables."""
    R_ = Report("State Report - three management tables", _period(rec if rec is not None and len(rec) else main))
    R_.h1("State report: provider totals, state financials, and price differences")
    R_.p("All amounts are USD. Financial revenue uses the agreed price when available. Missing values are shown as n/a; they are not converted to zero.")

    tabs = consolidated_summary_tables(main, rec)
    providers = tabs.get("providers", pd.DataFrame()).copy()
    if len(providers):
        keep = [c for c in ["Provider", "Trips", "Revenue", "Driver payments", "Profit", "Margin %"] if c in providers.columns]
        R_.table(providers[keep], "1. Provider totals (First and EverDriven)", font=7.5,
                 note="One row per provider; this table is the provider-level total used for the state review.")
    else:
        R_.p("No provider totals were calculated.")

    fin = SR.state_financials(rec) if rec is not None and len(rec) else pd.DataFrame()
    if len(fin):
        cols = ["State", "Trips", "Revenue", "Driver Payments", "Profit", "Margin %"]
        R_.table(fin[cols], "2. State financial report", font=7.5,
                 note="State name, trips, agreed-price revenue, payments, profit, and margin. The final row is the total.")
    else:
        R_.p("No state-report financial records were uploaded.")

    diff = SR.discrepancy_summary(rec) if rec is not None and len(rec) else pd.DataFrame()
    if len(diff):
        cols = [c for c in ["State", "Trips with price difference", "Total difference (First - State)",
                            "Trips in First but not in state report", "Their First revenue",
                            "Trips in state report but not in First", "Their state revenue",
                            "Their driver payments"] if c in diff.columns]
        R_.table(diff[cols], "3. Price differences / shortages by state", font=6.5,
                 note="The difference is First/EverDriven revenue minus the agreed state-report revenue. Negative values indicate a shortage paid by the provider.")
    else:
        R_.p("No price differences were found.")
    return R_.build()


def discrepancy_report(rec, rate=45.0, err=None):
    R_ = Report("Price Discrepancy Report", _period(rec)); _add_disc(R_, rec, rate, err); return R_.build()


def combined_report(main, rec, label=None, rate=45.0, adjustments=None, err=None):
    label = label or SR.provider_label(main)
    R_ = Report("Combined Report", _period(main)); _add_first(R_, main, label, adjustments)
    if (rec.state_source != "").any():
        R_.section("L"); _add_states(R_, rec); R_.section("L"); _add_disc(R_, rec, rate, err)
    return R_.build()


# ---------------------------------------------------------------- weekly / monthly / pay-policy sections (used standalone AND inside the master / per-state reports)
import zipfile
import history as HI


def consolidated_summary_tables(main, rec, book=None, rate=45.0, err=None):
    """Return summary-only tables for company, provider, and state reporting.

    No trip-level rows are returned. Provider rows use provider revenue from
    First/EverDriven, while actual profit uses uploaded state-report revenue
    and driver payments where available.
    """
    import ratebook as RB
    import simple_pdf as SP
    book = book if book is not None else RB.load()
    main = main.copy() if main is not None else pd.DataFrame()
    rec = rec.copy() if rec is not None else pd.DataFrame()
    if "provider" in main.columns:
        main["Provider"] = main.provider.map(SR.PROVIDER_NAMES).fillna(main.provider)
    elif "Provider" not in main.columns:
        main["Provider"] = "Unknown"
    if "provider" in rec.columns:
        rec["Provider"] = rec.provider.map(SR.PROVIDER_NAMES).fillna(rec.provider)
    elif "Provider" not in rec.columns:
        rec["Provider"] = "Unknown"
    # State reports often do not carry a provider column. Assign those rows
    # from the state ownership rule so they cannot become a blank/Company row.
    if len(rec) and "state" in rec.columns:
        rec["Provider"] = rec.apply(
            lambda x: x["Provider"] if str(x["Provider"]).strip().casefold() in {"first", "everdriven"}
            else provider_of(x["state"]), axis=1
        )

    def row(label, provider, state, m, r):
        has_rep = len(r) and "state_source" in r.columns and (r.state_source != "").any()
        rr = r[r.state_source != ""] if has_rep else r.iloc[0:0]
        net_pay = m.main_amount.sum(min_count=1) if len(m) else np.nan
        spiff = m.spiff.sum(min_count=1) if len(m) and "spiff" in m.columns else np.nan
        policy_price = rr.state_revenue.sum(min_count=1) if len(rr) and rr.state_revenue.notna().any() else np.nan
        if pd.isna(policy_price) and len(m):
            a = RB.annotate(m, book)
            policy_price = a.exp_revenue.sum(min_count=1) if a.exp_revenue.notna().any() else np.nan
        price_diff = net_pay - policy_price if pd.notna(net_pay) and pd.notna(policy_price) else np.nan
        def _claim_of(m_, rr_):
            if not len(m_): return np.nan
            pp = rr_.state_revenue.sum(min_count=1) if len(rr_) and rr_.state_revenue.notna().any() else np.nan
            if pd.isna(pp):
                a_ = RB.annotate(m_, book); pp = a_.exp_revenue.sum(min_count=1) if a_.exp_revenue.notna().any() else np.nan
            npay = m_.main_amount.sum(min_count=1)
            return max(pp - npay, 0.0) if pd.notna(npay) and pd.notna(pp) else np.nan
        # Alaska: First's price differences vs the agreed price (state report, else learned from earlier reports, else estimated); other states: price book / state report
        is_ak = (m.state == "AK") if len(m) else pd.Series([], dtype=bool)
        claim = _claim_of(m[~is_ak] if len(m) else m, rr[rr.state != "AK"] if len(rr) else rr)
        if len(m) and is_ak.any():
            ak_total = SR.first_rate_audit(m[is_ak], rate, err=err)[0]["Total owed"]
            claim = (0.0 if pd.isna(claim) else claim) + ak_total
        payments = rr.driver_payment.sum(min_count=1) if len(rr) else np.nan
        profit = rr.state_revenue.sum(min_count=1) - rr.driver_payment.sum(min_count=1) if len(rr) and rr.state_revenue.notna().any() else np.nan
        base = rr.state_revenue.sum(min_count=1) if len(rr) else np.nan
        margin = profit / base * 100 if pd.notna(profit) and pd.notna(base) and base else np.nan
        shown = rr.state_revenue.sum(min_count=1) if len(rr) else np.nan
        rest = m[~m.state.isin(rr[rr.state_revenue.notna()].state.unique())].main_amount if len(m) else pd.Series(dtype=float)
        if len(rest):
            shown = (0.0 if pd.isna(shown) else shown) + rest.sum()
        above = np.nan; nonconforming = np.nan; policy_profit = np.nan; policy_margin = np.nan; loss = np.nan; not_checked = np.nan
        if has_rep:
            try:
                D = state_report_data(state, main[main.state == state], rec[rec.state == state], book, rate, err)
                S = SP.state_summary(D, rate, err)
                above, policy_profit, policy_margin, loss = S["above_trips"], S["profit_policy"], S["margin_policy"], S["above_amount"]
                not_checked = S["not_checked"]
                if D.get("paydiff") is not None and len(D.get("paydiff")):
                    cats = D["paydiff"].Category.astype(str)
                    nonconforming = int(cats.str.startswith(("ABOVE", "BELOW", "ZERO", "Long trip: needs", "Needs management approval", "City not", "No policy")).sum())
            except Exception:
                pass
        margin_diff = policy_margin - margin if pd.notna(policy_margin) and pd.notna(margin) else np.nan
        return {"Level": label, "Provider": provider or "Company (First + EverDriven)", "State": STATE_NAMES.get(state, state) if state else "All states",
                "Drivers": int(m.driver.nunique()) if len(m) else 0, "Trips": int(len(m)), "Miles": m.miles.sum(min_count=1) if len(m) and "miles" in m else np.nan,
                "Revenue paid by provider": net_pay, "Spiff": spiff,
                "Expected revenue / amount to request": policy_price, "Revenue shown": shown,
                "Price difference (paid - expected)": price_diff,
                "Amount to request from provider": claim,
                "Expected driver payments": payments,
                "Current profit": profit, "Current margin %": margin, "Profit if policy applied": policy_profit,
                "Margin % in policy": policy_margin, "Margin difference %": margin_diff,
                "Trips not matching policy": nonconforming, "Trips above policy": above,
                "Loss from not applying policy": loss, "Trips not checked": not_checked}

    states = sorted(set(main.state.dropna()) | set(rec.state.dropna())) if len(main) or len(rec) else []
    providers = [p for p in ("First", "EverDriven") if p in (set(main.Provider.dropna()) | set(rec.Provider.dropna()))]
    if not providers and (len(main) or len(rec)):
        providers = sorted((set(main.Provider.dropna()) | set(rec.Provider.dropna())) - {"", "Unknown", "Company (First + EverDriven)"})
    state_rows = [row("State", p, st, main[(main.Provider == p) & (main.state == st)], rec[(rec.Provider == p) & (rec.state == st)]) for p in providers for st in states if ((main.Provider == p) & (main.state == st)).any() or ((rec.Provider == p) & (rec.state == st)).any()]
    provider_rows = [row("Provider", p, None, main[main.Provider == p], rec[rec.Provider == p]) for p in providers]
    company = pd.DataFrame([row("Company", None, None, main, rec)])
    cols = list(company.columns)

    # Keep the executive report readable: diagnostics remain available in the
    # detailed state/Excel reports, while this table contains only management
    # KPIs and provider-relative shares.
    def compact(rows, company_row=False):
        d = pd.DataFrame(rows, columns=cols)
        if d.empty: return d
        denom_trips = float(d["Trips"].sum()) if company_row else np.nan
        denom_rev = pd.to_numeric(d["Revenue shown"], errors="coerce").sum(min_count=1) if company_row else np.nan
        if not company_row:
            p_trips = d.groupby("Provider")["Trips"].transform("sum")
            p_rev = d.groupby("Provider")["Revenue shown"].transform("sum")
        else:
            p_trips = pd.Series(denom_trips, index=d.index)
            p_rev = pd.Series(denom_rev, index=d.index)
        rev = pd.to_numeric(d["Revenue shown"], errors="coerce")
        out = pd.DataFrame({
            "Provider": d["Provider"],
            "State": d["State"],
            "Trips": d["Trips"],
            "Trips % of provider": d["Trips"] / p_trips * 100,
            "Revenue": rev,
            "Revenue % of provider": rev / p_rev * 100,
            "Driver payments": d["Expected driver payments"],
            "Profit": d["Current profit"],
            "Margin %": d["Current margin %"],
            "Amount to request from provider": d["Amount to request from provider"],
            "Policy loss": d["Loss from not applying policy"],
        })
        return out

    # Provider rows are the denominator for state percentages.
    providers_compact = compact(provider_rows, company_row=False)
    states_compact = compact(state_rows, company_row=False)
    company_compact = compact([row("Company", None, None, main, rec)], company_row=True)
    if len(company_compact):
        company_compact["State"] = "All states"
        company_compact["Trips % of provider"] = 100.0
        company_compact["Revenue % of provider"] = 100.0
    return {"company": company_compact, "providers": providers_compact, "states": states_compact}


def policy_financial_table(rec, main=None, book=None, rate=45.0, err=None):
    """One row per state: policy deviations and actual vs policy-applied financials.

    A positive excess payment is the loss caused by paying above the applicable
    policy. Profit and margin under policy are calculated without changing the
    actual state-report revenue.
    """
    import simple_pdf as SP
    import ratebook as RB
    if rec is None or rec.empty:
        return pd.DataFrame()
    if main is None:
        main = pd.DataFrame()
    book = book if book is not None else RB.load()
    rows = []
    codes = sorted(c for c in rec.state.dropna().unique() if c not in ("", "Unassigned", "NEEDS REVIEW"))
    for code in codes:
        ms = main[main.state == code] if len(main) and "state" in main.columns else pd.DataFrame()
        D = state_report_data(code, main, rec, book, rate, err)
        S = SP.state_summary(D, rate, err)
        pdiff = D.get("paydiff", pd.DataFrame())
        if len(pdiff):
            cats = pdiff.Category.astype(str)
            bad = pdiff[cats.str.startswith(("ABOVE", "BELOW", "ZERO", "Needs management approval", "Long trip: needs"))]
        else:
            bad = pd.DataFrame()
        rows.append({"State": S["name"], "Trips not matching policy": int(len(bad)),
                     "Trips paid above policy": int(S["above_trips"]), "Excess payment / loss": S["above_amount"],
                     "Actual profit": S["profit"], "Profit if policy applied": S["profit_policy"],
                     "Actual margin %": S["margin"], "Margin if policy applied": S["margin_policy"],
                     "Trips not checked": int(S["not_checked"])})
    return pd.DataFrame(rows)


def _kpi_pdf(R_, t, vcols, title, font=8):
    R_.table(HI.fmt_table(t, vcols), title, wide=False, font=font)


def _chart2(R_, df, x, ys, title):
    d = df[df[x] != "TOTAL"].copy()
    if len(d): R_.chart(d, x, ys, title)


def _add_weekly(R_, h, week=None):
    R_.h1("Weekly performance comparison")
    ws = HI.weeks(h)
    if not ws: R_.p("No dated trips in the history."); return
    wk = pd.Timestamp(week) if week is not None else ws[-1]
    t, ci, pi, warns = HI.weekly_compare(h, wk)
    R_.p((f"Current week: {ci['start']:%Y-%m-%d} to {ci['end']:%Y-%m-%d} (trips dated {ci['first']:%Y-%m-%d} to {ci['last']:%Y-%m-%d}). "
          f"Previous week: {pi['start']:%Y-%m-%d} to {pi['end']:%Y-%m-%d}.") if (ci["first"] is not None and pd.notna(ci["first"]) and pd.notna(ci["last"])) else
          (f"Current week: {ci['start']:%Y-%m-%d} to {ci['end']:%Y-%m-%d} (this state's report has no trip dates, so it is placed in the week of the other uploaded reports)." if ci["first"] is not None else "No trips in the selected week."))
    for w in warns: R_.p(f"<b>Warning:</b> {w}")
    R_.p("Revenue = amount paid by First / EverDriven. Driver payments, profit and margin exist only for states with an uploaded state report.")
    _kpi_pdf(R_, t, ["Current week", "Previous week", "Difference"], "Company - all states")
    lf, both = HI.weekly_like_for_like(h, wk)
    if lf is not None: _kpi_pdf(R_, lf, ["Current week", "Previous week", "Difference"], f"Like-for-like: states with a state report in both weeks ({', '.join(STATE_NAMES.get(s, s) for s in both)})")
    s = HI.weekly_state_summary(h, wk); R_.table(s, "By state")
    if len(s) > 0:
        rv = s[["State", "Revenue current", "Revenue previous"]].rename(columns={"Revenue current": "Current week", "Revenue previous": "Previous week"}); rv["State"] = rv.State.map(lambda c: STATE_NAMES.get(c, c))
        R_.chart(rv, "State", ["Current week", "Previous week"], "Revenue by state: current vs previous week")


def weekly_comparison_report(h, week=None):
    ws = HI.weeks(h); wk = pd.Timestamp(week) if week is not None else (ws[-1] if ws else None)
    period = f"{pd.Timestamp(wk):%Y-%m-%d} to {pd.Timestamp(wk) + pd.Timedelta(days=6):%Y-%m-%d}" if wk is not None else "n/a"
    R_ = Report("Weekly Comparison Report", period); _add_weekly(R_, h, week); return R_.build()


def _add_monthly(R_, h):
    R_.h1("Monthly financial report")
    t = HI.monthly_table(h)
    if t.empty: R_.p("No dated trips in the history."); return
    for m, w in zip(t.Month, t.Weeks):
        if w < 4: R_.p(f"<b>Note:</b> {m} has {w} week(s) of data - partial month.")
    R_.p("Revenue = paid by First / EverDriven. Payments, profit and margin cover only states with an uploaded state report. Drivers = average of the weekly driver counts.")
    R_.table(t.drop(columns=[c for c in t.columns if c.endswith("MoM %") and t[c].isna().all()]), "Company by month")
    R_.chart(t, "Month", ["Revenue", "Driver Payments", "Profit"], "Monthly revenue, driver payments and profit")
    s = HI.monthly_table(h, by="state"); s["State"] = s.state.map(lambda c: STATE_NAMES.get(c, c))
    R_.table(s[["Month", "State", "Weeks", "Trips", "Revenue", "Driver Payments", "Profit", "Margin %", "Avg revenue/trip"]], "State by month")
    if s.State.nunique() > 1:
        last = s[s.Month == s.Month.max()].sort_values("Revenue", ascending=False)[["State", "Trips", "Revenue", "Profit", "Margin %"]].reset_index(drop=True)
        last.insert(0, "Rank", range(1, len(last) + 1)); R_.table(last, f"State ranking by revenue - {s.Month.max()}", wide=False)


def monthly_report_pdf(h):
    R_ = Report("Monthly Financial Report", "all months in the history"); _add_monthly(R_, h); return R_.build()


def _add_mcomp(R_, h, m1, m2):
    R_.h1(f"Monthly comparison: {m2} vs {m1}")
    t, warns = HI.monthly_compare(h, m1, m2)
    for w in warns: R_.p(f"<b>Warning:</b> {w}")
    R_.p(f"Difference = {m2} minus {m1}. Payments, profit and margin cover only states with an uploaded state report.")
    _kpi_pdf(R_, t, [m1, m2, "Difference"], "Company - all states")
    lf, both = HI.like_for_like(h[h.month == m2], h[h.month == m1], m2, m1)
    if lf is not None:
        lf = lf[["KPI", m1, m2, "Difference", "Change %"]]; _kpi_pdf(R_, lf, [m1, m2, "Difference"], f"Like-for-like: states with a state report in both months ({', '.join(STATE_NAMES.get(s, s) for s in both)})")
    R_.table(HI.monthly_state_summary(h, m1, m2), "By state")


def monthly_comparison_report(h, m1, m2):
    R_ = Report("Monthly Comparison Report", f"{m1} vs {m2}"); _add_mcomp(R_, h, m1, m2); return R_.build()


def _add_paypol(R_, rec, book):
    R_.h1("Driver pay policy review: auditable compliance and financial impact")
    detail, summary, k = SR.policy_compliance_report(rec, book)
    if summary.empty: R_.p("No state reports with driver payments and policy inputs uploaded."); return
    R_.p("COMPLIANT requires a known policy price and equal Net Pay. NON_COMPLIANT is a real difference. NOT_VERIFIABLE means the policy or required route/mileage input is missing and is never counted as compliant. Gross Pay = state-report revenue; Net Pay = current driver payment.")
    R_.kpis({"Trips checked": k["Trips"], "Compliant": k["Compliant"], "Non-compliant": k["Non-compliant"], "Not verifiable": k["Not verifiable"], "Loss from non-compliance": k["Loss"], "Actual margin %": k.get("Actual margin %", np.nan), "Projected margin %": k.get("Projected margin %", np.nan)})
    R_.table(summary, "Policy compliance by state", font=6.5)
    non = detail[detail.Status == "NON_COMPLIANT"]
    nv = detail[detail.Status == "NOT_VERIFIABLE"]
    if len(non): R_.table(non, f"Non-compliant trips ({len(non)})", font=6.5, note="Difference = Net Pay minus Policy Trip Price. Positive differences are counted as excess payment loss.")
    if len(nv): R_.table(nv, f"Not verifiable - not counted as compliant ({len(nv)})", font=6.5)
    import pay_policy as PP
    bs, bd = PP.band_check(rec, book)
    if len(bs):
        R_.h1("Driver pay vs the official mile-band policy (Northern / Southern California, New Mexico, Oregon)")
        R_.p("Bands per city come from the price PDFs. A different pay that is listed in the price list is an approved exception; long trips and Sacramento are approved per trip by management.")
        R_.table(PP.bands_table(), "Mile bands", wide=False, font=8, note="Driver pay per trip by miles for each city. Richmond's bands are inferred from its trips.")
        R_.table(bs, "Driver pay against the mile bands, by city", font=7, note="Matches band = paid exactly the band pay. ABOVE / BELOW band = paid differently with no approval in the price list. Long trip: needs management approval = beyond the last band with no approved pay.")
        bad = bd[bd.Status.str.startswith(("ABOVE", "BELOW", "Long trip: needs", "ZERO", "Sacramento: pay NOT", "City not"))]
        if len(bad): R_.table(bad.drop(columns=["State"]).head(120), f"Trips that need review ({len(bad)}; first {min(len(bad), 120)})", font=6.5)


def consolidated_summary_report(main, rec, book=None, rate=45.0, err=None):
    """Executive summary-only report: company total, provider totals, then state totals.

    The charts deliberately use summary rows only; no trip-level detail is embedded.
    """
    tabs = consolidated_summary_tables(main, rec, book, rate, err)
    R_ = Report("Consolidated Provider and State Summary", _period(main))
    R_.h1("Consolidated provider and state summary")
    c = tabs["company"]
    if len(c):
        x = c.iloc[0]
        R_.kpis({"Trips": x.get("Trips", np.nan), "Revenue": x.get("Revenue", np.nan),
                 "Driver payments": x.get("Driver payments", np.nan),
                 "Profit": x.get("Profit", np.nan), "Margin %": x.get("Margin %", np.nan),
                 "Amount to request from provider": x.get("Amount to request from provider", np.nan),
                 "Policy loss": x.get("Policy loss", np.nan)})
    R_.p("<b>Management interpretation:</b> this report is summary-only and contains no trip-level rows. First and EverDriven are separated into clearly named provider reports. Contract price is evaluated using the matched trip/route and its reported miles where a mile-based rule applies; a route or district/address change must be reviewed as a new negotiated route rather than automatically treated as an error. Spiff is shown separately and is not added twice to provider revenue.")
    for key, title in (("providers", "First and EverDriven consolidated totals"), ("company", "Company total - First + EverDriven"), ("states", "State totals within each provider report")):
        if len(tabs[key]):
            R_.table(tabs[key].head(2) if key == "providers" else tabs[key], title, font=6.5, add_total=(key != "providers"), note="This is an executive summary, not a trip list. Revenue = state-report revenue, or what the provider paid where no state report is uploaded. Profit and margin cover only states with a state report. Driver payments = expected payments to drivers. Amount to request from provider = positive unpaid shortfall only. Trips % of provider and Revenue % of provider compare each First state with First total, and each EverDriven state with EverDriven total. Current profit = revenue minus driver payments; margin = profit divided by aggregated revenue.")
    p = tabs["providers"].copy()
    if len(p) and "Amount to request from provider" in p.columns:
        p = p[["Provider", "Amount to request from provider"]].dropna()
        if len(p): R_.chart(p, "Provider", ["Amount to request from provider"], "Amount to request from each provider")
    s = tabs["states"].copy()
    if len(s) and "Policy loss" in s.columns:
        s["Label"] = s["Provider"].astype(str) + " - " + s["State"].astype(str)
        s = s[["Label", "Policy loss"]].dropna()
        if len(s): R_.chart(s, "Label", ["Policy loss"], "Potential lost profit from paying above policy by provider/state")
    return R_.build()


def pay_policy_report(rec, book):
    R_ = Report("Driver Pay Policy Review", _period(rec)); _add_paypol(R_, rec, book); return R_.build()


# ---------------------------------------------------------------- full report of ONE state, master report, all-states zip
def state_full_report_long(code, main, rec, hist, book, rate=45.0, err=None, week=None):
    """(long version, 10+ pages, kept unchanged) Everything about one state: financial performance, price check, price + trip differences, pay policy, weekly and monthly."""
    import financial_calculations as FC
    nm = STATE_NAMES.get(code, code); ms, rs = main[main.state == code], rec[rec.state == code]
    hs = hist[hist.state == code] if hist is not None and len(hist) else None
    has_rep = bool(len(rs)) and bool((rs.state_source != "").any())
    R_ = Report(f"{nm} - Full State Report", _period(ms if len(ms) else rs)); R_.h1(f"{nm}: full report")
    k = {"Trips (provider report)": len(ms), "Drivers": ms.driver.nunique(), "Miles": ms.miles.sum(min_count=1), "Provider revenue (paid)": ms.main_amount.sum(min_count=1)}
    if has_rep:
        f = SR.state_financials(rs); row = f[f.State == nm].iloc[0]; pt = rs[rs.driver_payment.notna() & (rs.audit_status != "MONITOR PAYMENT")]
        k.update({"Trips (state report)": int(row["Trips"]), "State-report revenue": row["Revenue"], "Driver payments": row["Driver Payments"], "Monitor payments": row["Monitor payments"], "Profit": row["Profit"], "Margin %": row["Margin %"],
                  "Avg revenue/trip": k["Provider revenue (paid)"] / len(ms) if len(ms) else np.nan, "Avg driver payment/trip": pt.driver_payment.sum() / len(pt) if len(pt) else np.nan})
    R_.kpis(k)
    R_.p("This report has six parts: financial performance, price check, price and trip differences against the state report, driver pay policy, weekly comparison and monthly report."
         if has_rep else "<b>No state report was uploaded for this state yet</b>, so driver payments, profit and the differences below cannot be calculated. The estimate and the price check use earlier weeks' rates.")
    R_.section("L"); R_.h1("1. Financial performance")
    if has_rep:
        fin_view = f[f.State == nm]
        if code == "AK":
            cols = ["State", "Trips", "Paid Revenue", "Agreed Revenue", "Driver Payments", "Profit (Paid)", "Margin % (Paid)", "Profit (Agreed)", "Margin % (Agreed)"]
            R_.table(fin_view[cols], "Financial performance (Alaska: paid vs agreed)", note="Alaska only: the table compares the original paid price with the agreed price, including profit and margin under both prices.")
        else:
            R_.table(fin_view[["State", "Trips", "Revenue", "Driver Payments", "Profit", "Margin %"]], "Financial performance (state report)")
        nopay = rs[rs.state_revenue.notna() & rs.driver_payment.isna() & (rs.audit_status != "MONITOR PAYMENT")]
        if len(nopay): R_.p(f"<b>Note:</b> {len(nopay)} trips with revenue {usd(nopay.state_revenue.sum())} have no driver payment in the state report; their revenue is counted fully as profit.")
        d = FC.driver_table(rs, code).drop(columns=["Rows missing revenue/payment"], errors="ignore"); R_.table(d, "Driver performance", font=7)
    elif len(ms):
        est = SR.estimate_financials(ms, book, ()); R_.table(est[est.State == nm] if len(est) else est, "Estimated profit by state")
    else:
        R_.p("No trips for this state in the uploaded reports.")
    R_.section("L"); R_.h1("2. Price check against contract prices")
    if len(ms):
        pc, det, _ = SR.price_check(ms, book, SR._err(err), rate)
        R_.table(pc[pc.State == nm] if (pc.State == nm).any() else pc.iloc[-1:], "Paid price vs contract price, by state")
        if code in ("N.CA", "NM", "KS", "NE"):
            import pay_policy as PP
            pls, pld = PP.price_list_check(ms)
            if len(pls):
                R_.table(pls, "Price paid by First vs the agreed price list (city price PDFs, or the agreed rule of the state)", note="Below list = First paid less than the listed price for the same route (shortfall to claim). Above list = paid more than listed.")
                if len(pld): R_.table(pld.head(80), f"Trips not at the list price (first {min(len(pld), 80)} of {len(pld)})", font=6.5)
        if len(det): R_.table(det.drop(columns=["State", "Source file", "Source row"], errors="ignore").head(80), f"Trips paid below the contract price (trip by trip, first {min(len(det), 80)} of {len(det)}; full list in Excel)", font=6.5)
        if code == "AK":
            s, grp, drv, _ = SR.first_rate_audit(ms, rate, err=err)
            if s["Trips below official rate"]:
                R_.p(f"Alaska claim: {s['Trips below official rate']} trips of {s['Alaska trips in report']} were paid below the official price (the state report agreed price; without it, the fixed ${rate-SR._err(err):,.2f} rule). Total owed: <b>{usd(s['Total owed'])}</b>.")
                R_.table(grp, "Claim: trips paid below the official price", font=8); R_.table(drv, "Claim by driver", font=7)
    else:
        R_.p("No trips for this state in the uploaded reports.")
    R_.section("L")
    if has_rep: _add_disc(R_, rs, rate, err)
    else: R_.h1("3. Differences against the state report"); R_.p("No state report uploaded for this state.")
    R_.section("L")
    if has_rep: _add_paypol(R_, rs, book)
    else: R_.h1("4. Driver pay policy review"); R_.p("Needs the state report (it holds the driver payments).")
    if hs is not None and len(hs):
        R_.section("P"); _add_weekly(R_, hs, week); R_.section("P"); _add_monthly(R_, hs)
    return R_.build()



# ---------------------------------------------------------------- compact 2-page state report (long version kept as state_full_report_long)
def state_compact_report(code, main, rec, hist=None, book=None, rate=45.0, err=None, week=None):
    """Administrative state report capped at three landscape pages.

    This is the user-facing state PDF: financial totals, all-driver performance,
    and grouped exceptions/policy results. Trip-level rows and weekly/monthly
    history remain available in the Excel/detail views instead of expanding the
    management PDF into 20+ pages.
    """
    import ratebook as RB
    book = book if book is not None else RB.load()
    nm = STATE_NAMES.get(code, code)
    ms, rs = main[main.state == code], rec[rec.state == code]
    has_rep = bool(len(rs)) and bool((rs.state_source != "").any())
    R_ = Report(f"{nm} - Compact State Report", _period(ms if len(ms) else rs))
    R_.land()

    R_.h1(f"{nm}: executive summary")
    k = {"Provider trips": len(ms), "Drivers": ms.driver.nunique() if len(ms) else 0,
         "Miles": ms.miles.sum(min_count=1) if len(ms) else np.nan,
         "Provider revenue paid": ms.main_amount.sum(min_count=1) if len(ms) else np.nan}
    if has_rep:
        fin = SR.state_financials(rs)
        row = fin[fin.State == nm]
        if len(row):
            row = row.iloc[0]
            k.update({"State-report trips": row["Trips"], "Agreed revenue": row["Revenue"],
                      "Paid revenue (comparison)": row.get("Paid Revenue", np.nan),
                      "Driver payments": row["Driver Payments"], "Monitor payments": row["Monitor payments"],
                      "Profit": row["Profit"], "Margin %": row["Margin %"]})
    R_.kpis(k)
    if has_rep:
        if code == "AK":
            cols = ["State", "Trips", "Paid Revenue", "Agreed Revenue", "Driver Payments", "Profit (Paid)", "Margin % (Paid)", "Profit (Agreed)"]
            R_.table(fin[cols], "Financial reconciliation: paid vs agreed price", font=7,
                     note="Agreed Revenue is used for the financial result. Paid Revenue is retained only as a comparison value.")
        else:
            cols = ["State", "Trips", "Revenue", "Driver Payments", "Profit", "Margin %"]
            R_.table(fin[cols], "Financial result", font=7)
    ak_rep = None      # Alaska claim priced by the state report itself: it replaces the rate-book / $2.50 estimates below
    if code == "AK" and len(ms):
        ak = state_report_data(code, main, rec, book, rate, err, claims_only=True).get("ak")
        if ak and ak[0].get("From state report"): ak_rep = ak
    if ak_rep:
        R_.table(ak_rep[1], f"Claim: {len(ak_rep[3])} trips paid below the state report agreed price, {usd(ak_rep[0]['Total owed'])}", font=7)
    elif len(ms):
        pc, _, _ = SR.price_check(ms, book, SR._err(err), rate)
        pc = pc[pc.State == nm] if (pc.State == nm).any() else pc.iloc[-1:]
        pcols = [c for c in ["State", "Trips", "Trips with a known contract price", "Coverage %",
                             "Trips paid below contract price", "Total shortfall"] if c in pc.columns]
        R_.table(pc[pcols], "Price coverage and grouped shortfall", font=7,
                 note="The detailed trip list is intentionally omitted from this management PDF and remains available in Excel/detail views.")
    R_.p("This compact report contains the complete management summary for the state. It does not repeat weekly/monthly history or print every trip as a separate page.")

    R_.section("L")
    R_.h1(f"{nm}: driver performance")
    if has_rep:
        d = F.driver_table(rs, code)
        keep = [c for c in ["Driver", "Trips", "Miles", "Revenue", "State Revenue", "Driver Payments", "Profit", "Margin %"] if c in d.columns]
        R_.table(d[keep], "All drivers", font=5.5, tight=True,
                 note="One row per driver. Monitor-only entries are included in total driver payments and profit but have no trip revenue.")
    else:
        R_.p("No state report was uploaded, so driver payments and profit are not available.")

    R_.section("L")
    R_.h1(f"{nm}: differences, policy and action summary")
    if has_rep:
        rr = SR.apply_rate_rule(rs, rate, err)
        ds = SR.discrepancy_summary(rr)
        if len(ds):
            dcols = [c for c in ["State", "Trips with price difference", "Total difference (First - State)",
                                 "Trips in First but not in state report", "Trips in state report but not in First",
                                 "Their driver payments"] if c in ds.columns]
            R_.table(ds[dcols], "Reconciliation exceptions by state", font=6.5)
        claim, _ = SR.claim_split(rr, code, rate, err)
        if len(claim) and not ak_rep:
            ccols = [c for c in ["Trips", "Official price", "Price paid by First", "Shortfall per trip", "Total owed"] if c in claim.columns]
            R_.table(claim[ccols], "Grouped price shortages", font=7)
        detail, summary, pk = SR.policy_compliance_report(rs, book)
        if len(summary):
            scols = [c for c in ["State", "Trips checked", "Compliant", "Non-compliant", "Not verifiable",
                                 "Coverage %", "Non-compliant %", "Loss from non-compliance"] if c in summary.columns]
            R_.table(summary[scols], "Driver-pay policy compliance", font=6.5,
                     note="A missing policy input is NOT_VERIFIABLE, never compliant. Loss counts positive payments above policy.")
            R_.kpis({"Policy trips checked": pk["Trips"], "Compliant": pk["Compliant"],
                     "Non-compliant": pk["Non-compliant"], "Not verifiable": pk["Not verifiable"],
                     "Loss from non-compliance": pk["Loss"]})
        mo = SR.monitor_by_driver(rr, code)
        if len(mo):
            mcols = [c for c in ["Monitor", "Entries", "Driver Payment"] if c in mo.columns]
            R_.table(mo[mcols], "Monitor payments", font=7)
    else:
        R_.p("No state report was uploaded, so reconciliation and policy compliance cannot be verified.")
    return R_.build()


def provider_of(code):
    """The company that pays Beyond in this state: EverDriven (NE, KS) or First (all others)."""
    from config import EVERDRIVEN_STATES
    return "EverDriven" if code in EVERDRIVEN_STATES else "First"


_PAY_OK = ("Matches", "Approved", "Allowed")
_EXPLAIN = "state manager to explain"


def _pay_category(status):
    s = str(status)
    if s.startswith("Matches route policy (differs"): return "Negotiated route: equals the route's usual pay"
    if s.startswith(_PAY_OK) or s.startswith("Sacramento: management-approved"): return "Matches the pay policy"
    if s.startswith("Long trip (>16 mi): management-set"): return "Long trip: pay set by management"
    if s.startswith("ABOVE"): return "ABOVE policy - " + _EXPLAIN
    if s.startswith("BELOW"): return "BELOW policy - " + _EXPLAIN
    if s.startswith("ZERO") or s.startswith("No driver pay"): return "ZERO pay - " + _EXPLAIN
    if s.startswith(("Long trip: needs", "Sacramento: pay NOT")): return "Needs management approval - " + _EXPLAIN
    return "Not checked (no pay policy for this route)"



NEGOTIATED_CAT = "Negotiated with the driver (approved list)"


def _apply_negotiated(bd, diffs):
    """Trips whose driver pay was negotiated (negotiated_pay.py) leave the 'to explain' list and get their own category."""
    try:
        from negotiated_pay import NEGOTIATED
        from normalization import norm_name
        from ratebook import route_key
    except Exception:
        return bd, diffs
    if not NEGOTIATED: return bd, diffs
    def hit(state, driver, trip, pay):
        for st, dr, rt, pv, note in NEGOTIATED:
            if st not in ("*", state) or (dr != "*" and norm_name(dr) != norm_name(driver)): continue
            if pv is not None and abs(float(pv) - float(pay)) > 0.005: continue
            if rt in ("*", None) or route_key(rt).split() == route_key(trip).split()[:len(route_key(rt).split())] or route_key(rt) in route_key(trip): return note or "negotiated"
        return None
    for df in (bd, diffs):
        if df.empty: continue
        inv = {v: k for k, v in STATE_NAMES.items()}
        notes = [hit(inv.get(s, s), d, t, p) for s, d, t, p in zip(df["State"], df.Driver, df["Trip Name"], df["Driver pay"])]
        m = pd.Series([n is not None for n in notes], index=df.index)
        df.loc[m & ~df.Category.str.startswith("Matches"), "Category"] = NEGOTIATED_CAT
        df.loc[m, "Source"] = ["Negotiated: " + n for n in notes if n is not None]
    diffs = diffs[diffs.Category != NEGOTIATED_CAT].copy()
    return bd, diffs


def state_pay_differences(rs, book):
    """Driver pay in the STATE REPORT vs the agreed pay policy. Returns (summary by category, trip-level differences).
    Differences = band/rule policy + trips paid above the route's usual pay (learned from earlier weeks). Nothing from the old checks is dropped."""
    import pay_policy as PP
    bs, bd = PP.band_check(rs, book)
    if bd.empty: return pd.DataFrame(), pd.DataFrame()
    bd = bd.copy(); bd["Category"] = bd.Status.map(_pay_category); bd["Source"] = "Agreed pay policy"
    diffs = bd[bd.Category.str.endswith(_EXPLAIN)].copy()
    try:
        _, over, _ = SR.pay_check(rs, book)
        if len(over):
            o = over.rename(columns={"Pay policy": "Policy pay", "Excess pay": "Difference"}).copy()
            key = set(zip(diffs.Date, diffs.Driver, diffs["Trip Name"]))
            o = o[[(a, b, c) not in key for a, b, c in zip(o.Date, o.Driver, o["Trip Name"])]]
            o = o[[PP.route_info(t)[0] != "San Leandro" for t in o["Trip Name"]]]      # San Leandro exceptions: all approved by Mr. Abdoun
            if len(o):
                oset = set(zip(o.Date, o.Driver, o["Trip Name"]))
                o["Status"] = "ABOVE the route's usual pay"; o["Category"] = "ABOVE policy - " + _EXPLAIN; o["Source"] = "Route's usual pay (earlier weeks)"
                o["Driver pay"] = o["Driver pay"].astype(float); o["Pay % of revenue"] = np.nan; o["City"] = ""
                diffs = pd.concat([diffs, o[[c for c in diffs.columns if c in o.columns]]], ignore_index=True)
                m = pd.Series([(a, b, c) in oset for a, b, c in zip(bd.Date, bd.Driver, bd["Trip Name"])], index=bd.index) & (bd.Category != "Not checked (no pay policy for this route)")
                bd.loc[m & bd.Category.str.startswith(("Matches", "Negotiated")), "Category"] = "ABOVE policy - " + _EXPLAIN
                bd.loc[bd.Category.eq("Not checked (no pay policy for this route)") & pd.Series([(a, b, c) in oset for a, b, c in zip(bd.Date, bd.Driver, bd["Trip Name"])], index=bd.index), "Category"] = "ABOVE policy - " + _EXPLAIN
    except Exception:
        pass
    bd, diffs = _apply_negotiated(bd, diffs)
    nck = bd[bd.Category.str.startswith("Not checked")]
    if len(nck): diffs = pd.concat([diffs, nck], ignore_index=True)
    s = bd.groupby("Category").agg(Trips=("Driver pay", "size"), **{"State report pay": ("Driver pay", "sum"), "Difference vs policy": ("Difference", "sum")}).reset_index()
    order = {"Matches the pay policy": 0, "Negotiated route": 1, "Long trip": 2}
    s["_o"] = s.Category.map(lambda c: next((v for k, v in order.items() if c.startswith(k)), 3)); s = s.sort_values(["_o", "Category"]).drop(columns="_o")
    return s, diffs


def _group_pay_differences(diffs):
    """Same driver + same route + same pay + same policy -> ONE row with the number of trips (state manager explains once per row)."""
    if diffs.empty: return diffs
    from ratebook import route_key
    d = diffs.copy(); d["_rk"] = d["Trip Name"].map(route_key); d["Policy pay"] = d["Policy pay"].astype(float)
    gk = ["Driver", "_rk", "Driver pay", "Policy pay", "Status"]
    out = d.groupby(gk, dropna=False).agg(Route=("Trip Name", "first"), Miles=("Miles", "first"), Trips=("Driver pay", "size"), Revenue=("Trip revenue", "first"),
                                       Total=("Difference", "sum"), Dates=("Date", lambda x: ", ".join(sorted({pd.Timestamp(v).strftime("%m-%d") for v in x if pd.notna(v)})))).reset_index()
    out["Difference per trip"] = out["Driver pay"] - out["Policy pay"]
    out = out.rename(columns={"Driver pay": "State report pay", "Total": "Total difference"})
    out["Abs"] = out["Total difference"].abs().fillna(0); out = out.sort_values("Abs", ascending=False)
    return out[["Driver", "Route", "Miles", "Trips", "Dates", "Revenue", "State report pay", "Policy pay", "Difference per trip", "Total difference", "Status"]].reset_index(drop=True)


def _state_control(main_state, code):
    """How every trip of this state got its state: proves nothing was guessed silently (state report > route/school > driver map)."""
    g = main_state[main_state.state == code]
    if g.empty or "state_source" not in g.columns: return ""
    c = g.state_source.fillna("").map(lambda s: "state report" if s == "state report" else ("school / route" if s.startswith("trip route") or s in ("Oregon school", "region keyword") else ("main file" if s == "main file hint" else "driver map"))).value_counts()
    return "; ".join(f"{k}: {v}" for k, v in c.items())


def state_report_data(code, main, rec, book, rate=45.0, err=None, claims_only=False):
    """Every number of the compact state report (and of the state Excel) in one place.
    claims_only=True skips the reconciliation and pay-policy parts (used by the First/EverDriven report, which only needs the claims)."""
    import pay_policy as PP
    nm = STATE_NAMES.get(code, code); fp = provider_of(code)
    ms, rs = main[main.state == code], rec[rec.state == code]
    has_rep = bool(len(rs)) and bool((rs.state_source != "").any())
    D = {"name": nm, "fp": fp, "has_rep": has_rep, "ms": ms, "rs": rs, "code": code, "control": _state_control(main, code)}
    try:                                          # total of the SAME provider (First or EverDriven) over every state: the state's share is computed against it
        _pm = main.provider.map(SR.PROVIDER_NAMES).fillna(main.provider) if "provider" in main.columns else None
        _pt = main[_pm == fp] if _pm is not None else main
        if _pt.empty: _pt = main
    except Exception:
        _pt = main
    D["prov_total"] = {"trips": int(len(_pt)), "revenue": float(_pt.main_amount.sum(min_count=1)) if len(_pt) and _pt.main_amount.notna().any() else np.nan}
    D["fin"] = SR.state_financials(rs) if has_rep else pd.DataFrame()
    D["pclaim"] = (pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    if has_rep:
        rr = SR.apply_rate_rule(rs, rate, err); D["pclaim"] = SR.price_diff_claim(rr, code, rate, err)
        if not claims_only:
            a, s_only, f_only = SR.discrepancy_sections(rr, code)
            _nt = lambda d: d[~d.iloc[:, 0].astype(str).str.upper().eq("TOTAL") & ~d.iloc[:, 1].astype(str).str.upper().eq("TOTAL")] if len(d) else d   # drop the TOTAL rows: they are not trips
            a, s_only, f_only = _nt(a), _nt(s_only), _nt(f_only)
            D["recon"] = {"a": a, "state_only": s_only, "first_only": f_only, "bridge": SR.revenue_bridge(rr, rate, err), "claim": SR.claim_split(rr, code, rate, err)[0],
                          "matched": int(rr.audit_status.isin(["EXACT MATCH", "MATCHED"]).sum()), "review": int((rr.audit_status == "NEEDS MANUAL REVIEW").sum()),
                          "monitors": SR.monitor_by_driver(rr, code)}
            D["paysum"], D["paydiff"] = state_pay_differences(rs, book)
    claims, est = [], pd.DataFrame()
    if len(ms):
        pc, det, _ = SR.price_check(ms, book, SR._err(err), rate)
        D["pc"] = pc[pc.State == nm] if (pc.State == nm).any() else pc.iloc[-1:]
        if len(det):
            by_route = det[det["Price source"].astype(str).str.lower().isin(["route", "miles"])]; est = pd.DataFrame()
            if len(by_route): claims.append(by_route.assign(Basis=by_route["Price source"].map({"route": "Same route, earlier weeks", "miles": "Same state + miles (earlier weeks)"})).rename(columns={"Contract price": "Agreed price"}))
        if code in ("N.CA", "NM", "KS", "NE"):
            pls, pld = PP.price_list_check(ms)
            if len(pld):
                below = pld[pld.Status.astype(str).str.startswith("BELOW")]
                if len(below): claims.append(below.rename(columns={"List price": "Agreed price", "Paid by provider": "Paid"}).assign(Basis="Agreed price list / rule", Difference=lambda x: -x["Shortfall"]))
        if code == "AK":
            s, grp, drv, adet = SR.first_rate_audit(ms, rate, err=err); D["ak"] = (s, grp, drv, adet)
            # the state report's own agreed price, when present, replaces the fixed $2.50 estimate
            if "state_claim_price" in rec.columns:
                q = rec[(rec.state == "AK") & rec.state_claim_price.notna() & rec.main_revenue.notna()]
                if len(q):
                    q = q.assign(short=(q.state_claim_price - q.main_revenue).round(2))
                    q = q[q.short > 0.004]
                    adet = pd.DataFrame({"Date": q.date, "Driver": q.driver, "Trip ID": q.main_trip_id, "Trip Name": q.trip_name, "Miles": q.main_miles,
                                         "Official price": q.state_claim_price, "Price paid": q.main_revenue, "Shortfall": q.short})
                    grp = adet.groupby(["Official price", "Price paid", "Shortfall"]).size().reset_index(name="Trips")
                    grp["Total owed"] = grp.Trips * grp.Shortfall
                    grp = grp.rename(columns={"Shortfall": "Shortfall per trip"})[["Trips", "Official price", "Price paid", "Shortfall per trip", "Total owed"]]
                    drv = adet.groupby("Driver").agg(Trips=("Shortfall", "size"), Miles=("Miles", "sum"), Owed=("Shortfall", "sum")).reset_index().rename(columns={"Owed": "Total owed"})
                    s = {**s, "Trips below official rate": len(adet), "Total owed": adet.Shortfall.sum(), "From state report": True}
                    D["ak"] = (s, grp, drv, adet)
    D["claims"] = claims; D["estimates"] = est
    return D


def _claim_rows(D):
    """Flat table of every trip to claim from First/EverDriven: date, driver, trip, agreed price, paid, short, basis. No trip appears twice."""
    rows = []
    for c in D.get("claims", []):
        for r in c.to_dict("records"):
            agreed, paid = r.get("Agreed price"), r.get("Paid")
            try: agreed = float(str(agreed).split("/")[0].replace("$", "").replace(",", ""))
            except Exception: agreed = np.nan
            short = (agreed - paid) if (pd.notna(agreed) and pd.notna(paid)) else abs(r.get("Difference", np.nan))
            rows.append({"Date": r.get("Date"), "Driver": r.get("Driver"), "Trip ID": r.get("Trip ID", ""), "Trip Name": r.get("Trip Name"), "Agreed price": agreed, "Paid": paid, "Short": short, "Basis": r["Basis"]})
    out = pd.DataFrame(rows, columns=["Date", "Driver", "Trip ID", "Trip Name", "Agreed price", "Paid", "Short", "Basis"])
    if len(out):
        out = out[out.Short.notna() & (out.Short > 0.004)].copy()
        out["_b"] = out.Basis.map(lambda b: 0 if "list" in str(b) else 1)      # the agreed list/rule wins over the route history for the same trip
        out = out.sort_values(["_b", "Short"], ascending=[True, False]).drop_duplicates(["Date", "Driver", "Trip Name"]).drop(columns="_b")
        out = out.sort_values(["Short", "Date"], ascending=[False, True]).reset_index(drop=True)
    return out



def claims_all(D, rate=45.0, err=None):
    """EVERY trip to claim from First/EverDriven for one state, no trip twice, no TOTAL row:
    agreed price list / route history, the Alaska fixed rule, and trips paid less than the state-report price."""
    cols = ["Date", "Driver", "Trip ID", "Trip Name", "Agreed price", "Paid", "Short", "Basis"]
    parts = [_claim_rows(D)]
    ak = D.get("ak")
    if ak and len(ak[3]):
        a = ak[3]
        parts.append(pd.DataFrame({"Date": a["Date"], "Driver": a["Driver"], "Trip ID": a["Trip ID"], "Trip Name": a["Trip Name"],
                                   "Agreed price": a["Official price"], "Paid": a["Price paid"], "Short": a["Shortfall"],
                                   "Basis": "State report agreed price" if ak[0].get("From state report") else "Alaska fixed $2.50 (42.50 vs 45, 47.50 vs 50, 82.50 vs 85...)"}))
    if D["has_rep"] and D["code"] != "AK":
        rr = SR.apply_rate_rule(D["rs"], rate, err)
        g = rr[(rr.state == D["code"]) & (rr.audit_status == "REVENUE MISMATCH") & (rr.revenue_difference < -0.004)]
        if len(g):
            parts.append(pd.DataFrame({"Date": g.date, "Driver": g.driver, "Trip ID": g.main_trip_id, "Trip Name": g.trip_name, "Agreed price": g.state_revenue,
                                       "Paid": g.main_revenue, "Short": -g.revenue_difference, "Basis": "Paid less than the state report price"}))
    parts = [p for p in parts if len(p)]
    if not parts: return pd.DataFrame(columns=cols)
    return pd.concat(parts, ignore_index=True).drop_duplicates(["Date", "Driver", "Trip Name"]).sort_values(["Short", "Date"], ascending=[False, True]).reset_index(drop=True)


def manager_table(D):
    """ONE table with EVERY difference the state manager must explain before payroll: trips missing on either side, price differences,
    driver pay vs policy, routes that could not be checked. The last column is left empty for the manager's explanation."""
    fp = D["fp"]; rows = []
    def add(typ, df, drv, route, n, dates, detail, diff):
        for r in df.itertuples(): rows.append({"Type": typ, "Driver": drv(r), "Route": route(r), "Trips": n(r), "Dates": dates(r), "Detail": detail(r), "Difference": diff(r)})
    def grp(df, cols):  # group a recon frame by driver (+route) with count and dates
        if df is None or df.empty: return []
        return df
    if D["has_rep"]:
        rc = D["recon"]; fo, so, a = rc["first_only"], rc["state_only"], rc["a"]
        if len(fo):
            for (dr, rt), x in fo.groupby(["Driver", "Trip Name"]):
                rows.append({"Type": f"In {fp}, NOT in state report", "Driver": dr, "Route": rt, "Trips": len(x), "Dates": ", ".join(sorted({pd.Timestamp(v).strftime("%m-%d") for v in x["Date"] if pd.notna(v)})),
                             "Detail": f"{fp} paid {usd(x['First Revenue'].sum())}", "Difference": x["First Revenue"].sum()})
        if len(so):
            for dr, x in so.groupby("Driver"):
                rows.append({"Type": f"In state report, NOT in {fp}", "Driver": dr, "Route": "", "Trips": len(x), "Dates": "", "Detail": f"State report revenue {usd(x['State Revenue'].sum())}, driver pay {usd(x['Driver Payment'].sum())}",
                             "Difference": x["State Revenue"].sum()})
        if len(a):
            for (dr, rt), x in a.groupby(["Driver", "Trip Name"]):
                rows.append({"Type": f"Price differs: {fp} vs state report", "Driver": dr, "Route": rt, "Trips": len(x), "Dates": ", ".join(sorted({pd.Timestamp(v).strftime("%m-%d") for v in x["Date"] if pd.notna(v)})),
                             "Detail": f"{fp} {usd(x['First Revenue'].sum())} vs state {usd(x['State Revenue'].sum())}", "Difference": x["Difference (First - State)"].sum()})
        pg = _group_pay_differences(D["paydiff"])
        for r in pg.itertuples():
            nck = str(r.Status).startswith(("City not", "No policy", "No driver"))
            rows.append({"Type": "Route not checked (no pay policy)" if nck else "Driver pay vs pay policy", "Driver": r.Driver, "Route": r.Route, "Trips": r.Trips, "Dates": r.Dates,
                         "Detail": (f"Paid {usd(r._7)}/trip; no policy for this route" if nck else f"Paid {usd(r._7)} vs policy {usd(r._8)} per trip ({r.Status})"), "Difference": np.nan if nck else r._10})
    out = pd.DataFrame(rows, columns=["Type", "Driver", "Route", "Trips", "Dates", "Detail", "Difference"])
    if len(out):
        out["_a"] = out.Difference.abs().fillna(0); out = out.sort_values(["Type", "_a"], ascending=[True, False]).drop(columns="_a").reset_index(drop=True)
    return out


def _build_state_pdf(D, rate, err, rows_pay=16, rows_other=8, hs=None, week=None):
    nm, fp, ms, rs, code_ = D["name"], D["fp"], D["ms"], D["rs"], D.get("code")
    R_ = Report(f"{nm} - weekly report", _period(ms if len(ms) else rs)); R_.land()
    R_.h1(f"{nm}: weekly report  ({fp} vs state report)")
    no_first = len(ms) == 0
    k = {} if no_first else {f"{fp} trips": len(ms), "Drivers": ms.driver.nunique(), "Miles": ms.miles.sum(min_count=1), f"{fp} revenue (paid)": ms.main_amount.sum(min_count=1)}
    if D["has_rep"]:
        row = D["fin"][D["fin"].State == nm].iloc[0]
        k.update({"State report trips": int(row["Trips"]), "State report revenue": row["Revenue"], "Driver payments": row["Driver Payments"], "Monitor payments": row["Monitor payments"],
                  "Profit": row["Profit"], "Margin %": row["Margin %"]})
    R_.table(pd.DataFrame([k]), None, font=7.5, note="")
    if D.get("control"): R_.p(f"<b>How each trip got its state</b> (state report > school/route > driver map; nothing unassigned is counted): {D['control']}.")
    if not D["has_rep"]:
        R_.p(f"<b>No state report was uploaded for {nm}</b>: driver payments, profit and the comparison with the state report cannot be calculated.")
    if no_first and D["has_rep"]:
        R_.p(f"<b>No {fp} report was uploaded for {nm}.</b> Upload it to reconcile trip by trip and to check the prices {fp} paid. Below: the state report payments against the pay policy.")
    elif D["has_rep"]:
        rc = D["recon"]; a, so, fo = rc["a"], rc["state_only"], rc["first_only"]
        R_.h2(f"1. {fp} vs the {nm} state report - trip by trip")
        fr = D["fin"][D["fin"].State == nm].iloc[0]
        ok = (len(a) + len(so) + len(fo) + rc["review"] == 0)
        t = pd.DataFrame([{f"{fp} trips": len(ms), "State report trips": int(fr["Trips"]), "Matched trips": rc["matched"], f"In {fp}, NOT in state report": len(fo),
                           f"In state report, NOT in {fp}": len(so), "Trips with price difference": len(a), "Manual review": rc["review"],
                           f"{fp} revenue": ms.main_amount.sum(min_count=1), "State report revenue": float(fr["Revenue"]), "Result": "MATCHED to the cent" if ok else "DIFFERENCES - see below"}])
        R_.table(t, None, font=7.5, note="")
    cl = _claim_rows(D) if not no_first else pd.DataFrame(); est = D["estimates"] if not no_first else pd.DataFrame(); ak = D.get("ak")
    if not no_first:
        R_.h2(f"{2 if D['has_rep'] else 1}. Prices paid by {fp} vs the agreed price")
        parts = []
        if len(cl): parts.append(f"<b>Claim to {fp} (agreed price, same route or agreed list): {len(cl)} trips, {usd(cl.Short.sum())}</b>")
        if ak and ak[0].get("From state report"): parts.append(f"<b>Alaska claim (state report agreed price): {ak[0]['Trips below official rate']} trips, {usd(ak[0]['Total owed'])}</b>")
        elif ak and ak[0].get("Trips below official rate"): parts.append(f"<b>Alaska fixed $2.50 claim: {ak[0]['Trips below official rate']} of {ak[0]['Alaska trips in report']} trips, {usd(ak[0]['Total owed'])}</b> (paid 42.50 vs 45, 47.50 vs 50, 82.50 vs 85...)")
        if len(est): parts.append(f"Not claimed (price estimated from other routes with similar miles - verify first): {len(est)} trips, {usd(est['Difference'].abs().sum() if 'Difference' in est.columns else np.nan)}")
        R_.p("; ".join(parts) if parts else f"No trip was paid below the agreed price by {fp}.")
        if code_ == "N.CA": R_.p("<i>Note: Benicia routes are listed at $45 because First cut them from $50; after the N.CA manager spoke to First, it added $5 on some Richmond routes (now $55-$60). These list prices are the agreed prices, not a claim.</i>")
        if len(cl): R_.table(cl.head(rows_other), f"Trips to claim from {fp}" + (f"  [first {rows_other} of {len(cl)}; all in Excel]" if len(cl) > rows_other else ""), font=6.5, note="")
        if ak and len(ak[1]): R_.table(ak[1], "Alaska claim by price", font=7, note="")
        pcl = D["pclaim"][0]
        if len(pcl): R_.table(pcl, f"Claim to {fp}: trips paid LESS than the state report price ({int(pcl['Trips'].sum())} trips, {usd(pcl['Total owed'].sum())})", font=7, note="")
    if D["has_rep"]:
        R_.section("L"); R_.h2("3. Driver pay: state report vs the agreed pay policy - summary")
        ps, pdiff = D["paysum"], D["paydiff"]
        if ps.empty: R_.p("No driver payments to check.")
        else:
            nc = ps[ps.Category.str.startswith("Not checked")]["Trips"].sum()
            import pay_policy as _PP
            if code_ == "N.CA" and getattr(_PP, "NC_LOAD_ERROR", None): R_.p(f"<b>Warning:</b> the North California price list (nc_policy.py) could not be loaded: {_PP.NC_LOAD_ERROR}")
            R_.table(ps, None, font=7.5, note="")
            if nc and nc >= 0.5 * ps.Trips.sum():
                R_.p(f"<b>Warning:</b> {int(nc)} of {int(ps.Trips.sum())} trips could not be checked because their route has no pay policy loaded. Make sure the price list module (nc_policy.py for North California) is deployed with the app.")
    if D["has_rep"]:
        mt = manager_table(D)
        R_.h2("4. DIFFERENCES FOR THE STATE MANAGER TO EXPLAIN BEFORE PAYROLL")
        if mt.empty: R_.p("<b>No difference between this report and the state report.</b>")
        else:
            R_.table(mt.head(rows_pay), f"{len(mt)} items to explain" + (f"  [largest {rows_pay} shown; all in the Excel file, sheet 'For state manager']" if len(mt) > rows_pay else ""), font=6.5, note="")
    if hs is not None and len(hs):                      # weekly review / comparison and monthly report of THIS state (after the 2 core pages)
        R_.section("P"); _add_weekly(R_, hs, week); R_.section("P"); _add_monthly(R_, hs)
    return R_


def state_full_report_detailed(code, main, rec, hist, book, rate=45.0, err=None, week=None, max_pages=2):
    """(previous 2-page layout, kept) ONE state: 2 core pages (provider vs state report, prices, pay policy, differences for the state manager), then the weekly
    review/comparison and the monthly report of that state when history exists. The previous long report is state_full_report_long."""
    D = state_report_data(code, main, rec, book, rate, err)
    hs = hist[hist.state == code] if hist is not None and len(hist) else None
    chosen = (2, 1)
    for rp, ro in ((16, 8), (12, 6), (9, 4), (6, 3), (4, 2), (2, 1)):
        chosen = (rp, ro); R_ = _build_state_pdf(D, rate, err, rp, ro); R_.build()
        if R_.pages <= max_pages: break
    R_ = _build_state_pdf(D, rate, err, chosen[0], chosen[1], hs, week)
    return R_.build()


def state_excel(code, main, rec, hist, book, rate=45.0, err=None):
    """Full detail behind the compact report: every trip, difference and claim."""
    import excel_generator as EG, financial_calculations as FC
    D = state_report_data(code, main, rec, book, rate, err); fp = D["fp"]; fr = {}
    if D["has_rep"]:
        mt = manager_table(D); fr["For state manager"] = mt if len(mt) else pd.DataFrame({"Result": ["No difference between the provider report and the state report"]})
        fr["Summary"] = D["fin"]; rc = D["recon"]; fr["Reconciliation"] = rc["bridge"]
        for nm_, df in (("In state only", rc["state_only"]), (f"In {fp} only", rc["first_only"]), ("Price differences", rc["a"])):
            if len(df): fr[nm_] = df
        if len(D["paydiff"]): fr["Pay vs policy (trips)"] = D["paydiff"].drop(columns=["Category", "Source"], errors="ignore")
        g = _group_pay_differences(D["paydiff"])
        if len(g): fr["Pay differences (grouped)"] = g
        _ab = D["paydiff"][D["paydiff"].Category.astype(str).str.startswith("ABOVE") & (pd.to_numeric(D["paydiff"].Difference, errors="coerce") > 0.004)] if len(D["paydiff"]) else D["paydiff"]
        if len(_ab): fr["Above pay policy"] = _ab.drop(columns=["Category", "Source"], errors="ignore")          # the trips of the 'pay above the policy' section of the PDF
        if len(D["paysum"]): fr["Pay summary"] = D["paysum"]
        try: fr["Drivers"] = FC.driver_table(D["rs"], code).drop(columns=["Rows missing revenue/payment"], errors="ignore")
        except Exception: pass
    if len(D["pclaim"][0]): fr[f"Price claim to {fp}"] = D["pclaim"][0]
    if len(D["pclaim"][1]): fr["Price claim by driver"] = D["pclaim"][1]
    if len(D["pclaim"][2]): fr[f"{fp} paid more (info)"] = D["pclaim"][2]
    cl = _claim_rows(D)
    if len(cl): fr[f"Claim to {fp}"] = cl
    if len(D["estimates"]): fr["Not claimed (estimated)"] = D["estimates"]
    if D.get("ak") is not None and len(D["ak"][3]): fr["Alaska claim detail"] = D["ak"][3]
    return EG.build_workbook({k[:31]: v for k, v in fr.items()})


def master_report(main, rec, hist, book, label=None, rate=45.0, err=None, adjustments=None, week=None):
    """All combined reports in ONE file: provider + state totals, price check, state financials, differences, pay policy, weekly, monthly."""
    label = label or SR.provider_label(main); has = (rec.state_source != "").any()
    R_ = Report("Master Report - all combined reports", _period(main))
    _add_first(R_, main, label, adjustments, rate, err, True, set(rec[rec.state_source != ""].state))
    if has:
        R_.section("L"); _add_states(R_, rec); R_.section("L"); _add_disc(R_, rec, rate, err); R_.section("L"); _add_paypol(R_, rec, book)
    if hist is not None and len(hist):
        R_.section("P"); _add_weekly(R_, hist, week); R_.section("P"); _add_monthly(R_, hist)
        ms = sorted(hist.month.dropna().unique())
        if len(ms) >= 2: R_.section("P"); _add_mcomp(R_, hist, ms[-2], ms[-1])
    return R_.build()


def report_states(main, rec):
    """Every state that has a provider (First/EverDriven) report OR a state report: each one gets its own full report."""
    s = set(main.state.dropna().unique()) | set(rec[rec.state_source != ""].state.dropna().unique()) if len(rec) else set(main.state.dropna().unique())
    return sorted(c for c in s if c not in ("Unassigned", "NEEDS REVIEW", ""))


def all_states_zip(main, rec, hist, book, rate=45.0, err=None, week=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for code in report_states(main, rec):
            fn = STATE_NAMES.get(code, code).replace(' ', '_').replace('(', '').replace(')', '')
            z.writestr(f"{fn}_report.pdf", state_full_report(code, main, rec, hist, book, rate, err, week))
            try: z.writestr(f"{fn}_details.xlsx", state_excel(code, main, rec, hist, book, rate, err))
            except Exception as e: z.writestr(f"{fn}_details_ERROR.txt", str(e))
    return buf.getvalue()


# ---------------------------------------------------------------- one driver: every trip, with the check of each trip
def driver_trips(rec, main, driver, book=None, rate=45.0, err=None):
    """Every trip of ONE driver (all states) with: provider price, state-report revenue and driver pay, reconciliation status, pay policy
    and the contract-price check. Returns (trip table with TOTAL row, KPI dict)."""
    import pay_policy as PP, ratebook as _RB
    from normalization import norm_name
    key = norm_name(driver)
    r = rec[rec.driver.map(norm_name) == key].copy()
    if r.empty: return pd.DataFrame(), {}
    book = book if book is not None else _RB.load()
    t = r.sort_values("date")[["date", "state", "trip_name", "main_miles", "main_revenue", "state_revenue", "driver_payment", "profit", "audit_status"]].copy()
    t["state"] = t.state.map(lambda c: STATE_NAMES.get(c, c))
    t.columns = ["Date", "State", "Trip Name", "Miles", "Provider paid", "State report revenue", "Driver pay", "Profit", "Reconciliation"]
    try:
        _, bd = PP.band_check(r, book)
        if len(bd):
            b = bd[["Date", "Trip Name", "Policy pay", "Status"]].drop_duplicates(["Date", "Trip Name"]).rename(columns={"Status": "Pay vs policy"})
            t = t.merge(b, on=["Date", "Trip Name"], how="left")
    except Exception: pass
    try:
        m = main[main.driver.map(norm_name) == key]
        if len(m):
            _, det, _x = SR.price_check(m, book, SR._err(err), rate)
            if len(det):
                d = det[["Date", "Trip Name", "Contract price", "Difference"]].drop_duplicates(["Date", "Trip Name"]).rename(columns={"Difference": "Short vs contract"})
                t = t.merge(d, on=["Date", "Trip Name"], how="left")
    except Exception: pass
    t["Date"] = pd.to_datetime(t["Date"]).dt.strftime("%Y-%m-%d")
    k = {"Driver": driver, "Trips": len(t), "Miles": t.Miles.sum(min_count=1), "Provider paid": t["Provider paid"].sum(min_count=1), "State report revenue": t["State report revenue"].sum(min_count=1),
         "Driver pay": t["Driver pay"].sum(min_count=1), "Profit": t["Profit"].sum(min_count=1)}
    return t.reset_index(drop=True), k


def driver_trip_report(rec, main, driver, book=None, rate=45.0, err=None):
    """PDF for one driver: headline numbers + every trip."""
    t, k = driver_trips(rec, main, driver, book, rate, err)
    R_ = Report(f"Driver report - {driver}", _period(rec[rec.driver.map(lambda x: str(x).lower()) == str(driver).lower()])); R_.land()
    R_.h1(f"Driver report: {driver}")
    if t.empty: R_.p("No trips for this driver in the uploaded reports."); return R_.build()
    R_.table(pd.DataFrame([{x: v for x, v in k.items() if x != "Driver"}]), None, font=7.5, note="")
    R_.table(t, f"All trips ({len(t)})", font=6.5, note="Reconciliation = provider report vs state report. Pay vs policy = driver pay against the agreed policy. Short vs contract = provider paid less than the same route was paid before (negative = short).")
    return R_.build()


# ---------------------------------------------------------------- SIMPLE calm reports (used by the app, the per-state PDFs and the ZIP of all states)
def state_full_report(code, main, rec, hist, book, rate=45.0, err=None, week=None, max_pages=2):
    """ONE state, simple and calm: summary (+ share of the provider total), trips paid below the agreed price, driver pay above the pay policy,
    comparison with last week. Same layout for every state. The previous layouts are state_full_report_detailed / state_full_report_long."""
    import simple_pdf as SP
    D = state_report_data(code, main, rec, book, rate, err)
    return SP.state_report_pdf(D, hist, week, rate, err, max_pages)


def first_report(main, label=None, adjustments=None, rate=None, err=None, with_book=False, states_with_report=(), rec=None, all_main=None):
    """First / EverDriven report, simple and calm: totals, by state, trips paid below the agreed price. (The previous long version is first_report_long.)"""
    import simple_pdf as SP
    import ratebook as RB
    return SP.first_report_pdf(main, label, adjustments, rate if rate else 45.0, err, rec, RB.load() if (with_book or rec is not None) else None, all_main)
