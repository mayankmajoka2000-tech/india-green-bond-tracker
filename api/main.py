"""
India Green Finance API.

Deal-level data on labelled green, ESG and sustainability-linked bonds and loans raised by Indian
issuers (Jan 2023 - Oct 2026), plus sovereign green bond auction outcomes and greenium.
"""
from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from api.ui import TimingCacheMiddleware, landing_page, mount_docs, to_csv_response, wants_html

from tracker import FX, INSTRUMENTS, ISSUER_TYPES, STATUSES, load

ROOT = Path(__file__).resolve().parents[1]
DEALS = load()
SOV = pd.read_csv(ROOT / "data" / "sovereign_auctions.csv")
VERSION = "2.0.0"
DASHBOARD_URL = "https://mayankmajoka2000-tech.github.io/india-green-bond-tracker/"
GITHUB_URL = "https://github.com/mayankmajoka2000-tech/india-green-bond-tracker"

app = FastAPI(
    title="India Green Finance API",
    version=VERSION,
    description=(
        "Green bonds, ESG bonds, green loans and sustainability-linked loans raised by Indian issuers, "
        "January 2023 to October 2026, with sovereign green bond auction results and greenium. "
        "Every deal links to its public source. Amounts are converted to USD and INR crore at fixed "
        "FX rates (see /fx). A curated sample, not a complete market database.\n\n"
        f"**Live dashboard:** {DASHBOARD_URL}"
    ),
    docs_url=None, redoc_url=None,
    contact={"name": "Mayank Majoka", "url": GITHUB_URL, "email": "mayankmajoka2000@gmail.com"},
    license_info={"name": "Open data · cite the original source_url of each deal"},
    openapi_tags=[
        {"name": "Deals", "description": "Search, filter, look up and export individual deals."},
        {"name": "Analytics", "description": "Totals, rankings, time series and KPI transparency."},
        {"name": "Sovereign", "description": "Government of India sovereign green bond auctions and greenium."},
        {"name": "Reference", "description": "Allowed filter values, dataset metadata and FX rates."},
        {"name": "System", "description": "Health and service status."},
    ],
)
app.add_middleware(TimingCacheMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=800)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"],
                   expose_headers=["X-Response-Time"])
mount_docs(app)
STARTED = date.today().isoformat()

Instrument = Literal[tuple(INSTRUMENTS)]
IssuerType = Literal[tuple(ISSUER_TYPES)]
Status = Literal[tuple(STATUSES)]


def _clean(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    if hasattr(v, "item"):
        v = v.item()
    return round(v, 2) if isinstance(v, float) else v


def _deal(row: pd.Series) -> dict:
    d = {k: _clean(v) for k, v in row.items()}
    return {
        "deal_id": d["deal_id"], "date": d["date"], "issuer": d["issuer"],
        "issuer_type": d["issuer_type"], "sector": d["sector"],
        "instrument": d["instrument"], "green_label": d["green_label"],
        "amount": {"currency": d["currency"], "millions": d["amount_mn"],
                   "usd_mn": d["usd_mn"], "inr_crore": d["inr_crore"]},
        "tenor_years": d["tenor_years"], "pricing": d["pricing"],
        "lenders_investors": d["lenders_investors"],
        "use_of_proceeds_or_kpis": d["use_of_proceeds_or_kpis"],
        "status": d["status"], "counted_in_totals": d["completed"],
        "source_url": d["source_url"],
    }


def _filter(df, instrument=None, issuer_type=None, status=None, year=None,
            since=None, until=None, issuer=None, min_usd_mn=None, completed_only=False):
    if instrument:
        df = df[df.instrument == instrument]
    if issuer_type:
        df = df[df.issuer_type == issuer_type]
    if status:
        df = df[df.status == status]
    if year:
        df = df[df.year == year]
    if since:
        df = df[df.date >= pd.Timestamp(since)]
    if until:
        df = df[df.date <= pd.Timestamp(until)]
    if issuer:
        df = df[df.issuer.str.contains(issuer, case=False, regex=False)]
    if min_usd_mn is not None:
        df = df[df.usd_mn >= min_usd_mn]
    if completed_only:
        df = df[df.completed]
    return df


def _group(df, col):
    g = (df.groupby(col).agg(deals=("deal_id", "count"), usd_mn=("usd_mn", "sum"))
         .sort_values("usd_mn", ascending=False))
    total = df.usd_mn.sum()
    return [{"key": _clean(k), "deals": int(r.deals), "usd_mn": round(float(r.usd_mn), 1),
             "share": round(float(r.usd_mn / total), 4) if total else None}
            for k, r in g.iterrows()]


# ------------------------------------------------------------------------ routes
@app.get("/", tags=["System"], summary="Service status and coverage",
         description="JSON for API clients. Browsers get a landing page instead; add ?format=json to force JSON.")
def root(request: Request):
    done = DEALS[DEALS.completed]
    if wants_html(request):
        g = SOV.dropna(subset=["greenium_bps"]).greenium_bps.mean()
        return landing_page(
            app, request, name="India Green Finance API", icon="₹",
            tagline=("Deal-level data on India's green bonds, green loans, ESG bonds and sustainability-linked "
                     "loans, plus every sovereign green bond auction and its greenium. Clean JSON, sourced and free."),
            accent="#00a888", accent2="#338ced",
            stats=[("Green & ESG debt", f"${done.usd_mn.sum() / 1000:.2f} bn", f"{len(done)} completed deals"),
                   ("In rupees", f"₹{done.usd_mn.sum() * FX['INR'] / 10:,.0f} cr", "at fixed approx. FX"),
                   ("Issuers", str(done.issuer.nunique()), "sovereign, PSU, bank, corporate, municipal"),
                   ("Avg greenium", f"{g:.1f} bps", "sovereign green G-secs"),
                   ("Coverage", f"{DEALS.date.min():%Y}–{DEALS.date.max():%Y}", f"{DEALS.date.min():%b %Y} to {DEALS.date.max():%b %Y}, source-linked")],
            examples={"/deals": "/deals?limit=5", "/deals/{deal_id}": "/deals/SOV-2301",
                      "/search": "/search?q=solar", "/timeseries": "/timeseries?freq=year&by=instrument",
                      "/export/deals.csv": "/export/deals.csv?instrument=Green%20loan", "/issuers/{issuer}": "/issuers/Larsen%20%26%20Toubro"},
            links={"Open live dashboard ↗": DASHBOARD_URL, "Interactive docs": "/docs",
                   "API reference": "/redoc", "GitHub ↗": GITHUB_URL},
            sources=["Company and bank press releases, exchange filings and IFC / ADB / World Bank announcements "
                     "(each deal carries its own source_url)",
                     "RBI auction results and market reports for sovereign green bond auctions",
                     "FX: fixed approximate October 2026 rates (GET /fx)"],
            snippet_path="/summary")
    return {
        "name": "India Green Finance API", "version": VERSION, "status": "operational", "docs": "/docs",
        "dashboard": DASHBOARD_URL,
        "coverage": {"from": DEALS.date.min().date().isoformat(), "to": DEALS.date.max().date().isoformat(),
                     "deals": len(DEALS), "completed_deals": len(done),
                     "completed_usd_mn": round(float(done.usd_mn.sum()), 1)},
        "endpoints": sorted({r.path for r in app.routes if getattr(r, "include_in_schema", False)} - {"/"}),
    }


@app.get("/health", tags=["System"])
def health():
    return {"status": "healthy", "version": VERSION, "deals_loaded": len(DEALS), "running_since": STARTED}


@app.get("/deals", tags=["Deals"], summary="Search and filter deals")
def deals(instrument: Instrument | None = None,
          issuer_type: IssuerType | None = None,
          status: Status | None = None,
          year: int | None = Query(None, ge=2023, le=2030),
          since: date | None = None, until: date | None = None,
          issuer: str | None = Query(None, description="Case-insensitive substring, e.g. 'tata'"),
          min_usd_mn: float | None = Query(None, ge=0),
          sort: Literal["date", "usd_mn"] = "date",
          limit: int = Query(100, ge=1, le=500)):
    df = _filter(DEALS, instrument, issuer_type, status, year, since, until, issuer, min_usd_mn)
    df = df.sort_values(sort, ascending=(sort == "date"), na_position="last")
    return {"count": len(df), "deals": [_deal(r) for _, r in df.head(limit).iterrows()]}


@app.get("/deals/{deal_id}", tags=["Deals"], summary="One deal by ID")
def deal(deal_id: str):
    m = DEALS[DEALS.deal_id.str.upper() == deal_id.upper()]
    if m.empty:
        raise HTTPException(404, f"No deal '{deal_id}'. List IDs via GET /deals")
    return _deal(m.iloc[0])


@app.get("/summary", tags=["Analytics"], summary="Totals by instrument, issuer type and year")
def summary(since: date | None = None, until: date | None = None):
    df = _filter(DEALS, since=since, until=until, completed_only=True)
    total = float(df.usd_mn.sum())
    return {
        "basis": "Completed deals (Priced, Signed, Devolved); USD mn at /fx rates",
        "completed_deals": len(df), "total_usd_mn": round(total, 1),
        "total_inr_crore": round(total * FX["INR"] / 10, 0),
        "largest_deal": _deal(df.loc[df.usd_mn.idxmax()]) if len(df) else None,
        "by_instrument": _group(df, "instrument"),
        "by_issuer_type": _group(df, "issuer_type"),
        "by_year": _group(df, "year"),
    }


@app.get("/issuers", tags=["Analytics"], summary="Issuers ranked by green / ESG debt raised")
def issuers(issuer_type: IssuerType | None = None):
    df = _filter(DEALS, issuer_type=issuer_type, completed_only=True)
    rows = []
    for name, g in df.groupby("issuer"):
        rows.append({"issuer": name, "issuer_type": g.issuer_type.iloc[0], "deals": len(g),
                     "usd_mn": round(float(g.usd_mn.sum()), 1),
                     "instruments": sorted(g.instrument.unique().tolist()),
                     "latest": g.date.max().date().isoformat()})
    rows.sort(key=lambda r: -r["usd_mn"])
    return {"count": len(rows), "issuers": rows}


@app.get("/sovereign/auctions", tags=["Sovereign"], summary="Every sovereign green bond auction outcome")
def sovereign_auctions():
    rows = [{k: _clean(v) for k, v in r.items()} for _, r in SOV.iterrows()]
    return {"count": len(rows), "auctions": rows,
            "outstanding_inr_bn_aug_2026": 877,
            "outstanding_source": "https://www.brecorder.com/news/amp/40434824"}


@app.get("/sovereign/greenium", tags=["Sovereign"], summary="Greenium history and what it means")
def sovereign_greenium():
    g = SOV.dropna(subset=["greenium_bps"])
    failed = SOV[SOV.outcome.str.contains("Cancelled|devolved|rejected", case=False)]
    return {
        "definition": "Yield discount of a green bond vs a comparable conventional G-sec, in basis points",
        "observations": [{"auction": r.auction, "tenor": _clean(r.tenor), "greenium_bps": int(r.greenium_bps)}
                         for r in g.itertuples()],
        "average_bps": round(float(g.greenium_bps.mean()), 2),
        "weak_auctions": [{"auction": r.auction, "outcome": r.outcome} for r in failed.itertuples()],
        "takeaway": ("Demand for 5- and 10-year green G-secs was weak in 2024-25 (cancelled, devolved and "
                     "rejected auctions). The 30-year tenor cleared in 2026 at a 4-6 bps greenium on insurer "
                     "demand, and the H2 FY27 calendar puts all green supply into 30-year bonds."),
    }


@app.get("/sll/kpis", tags=["Analytics"], summary="How transparent are sustainability-linked loan KPIs?")
def sll_kpis():
    sll = DEALS[DEALS.instrument.isin(["Sustainability-linked loan", "Sustainability-linked bond"])]
    rows = []
    for _, r in sll.iterrows():
        text = str(r.use_of_proceeds_or_kpis)
        named = "KPIs:" in text and "not disclosed" not in text.lower()
        rows.append({"deal_id": r.deal_id, "issuer": r.issuer, "usd_mn": round(float(r.usd_mn), 1),
                     "kpi_disclosure": text, "kpis_named": named, "source_url": r.source_url})
    return {"count": len(rows), "with_named_kpis": sum(r["kpis_named"] for r in rows), "deals": rows}


@app.get("/fx", tags=["Reference"], summary="FX rates used for conversion (units per USD)")
def fx():
    return {"units_per_usd": FX, "note": "Fixed approximate Oct 2026 rates; not deal-date rates."}


# ------------------------------------------------------------------ v2 additions
SEARCH_COLS = ["issuer", "sector", "instrument", "lenders_investors", "use_of_proceeds_or_kpis", "pricing", "deal_id"]


@app.get("/search", tags=["Deals"], summary="Full-text search across deals",
         description="Searches issuer, sector, instrument, investors/lenders, pricing and use of proceeds. "
                     "All words must match (AND). Results are ranked by how many fields match.")
def search(q: str = Query(..., min_length=2, description="e.g. 'solar', 'IFC', 'transmission sbi'"),
           limit: int = Query(25, ge=1, le=100)):
    words = [w.lower() for w in q.split() if w.strip()]
    text = DEALS[SEARCH_COLS].astype(str).apply(lambda r: " | ".join(r).lower(), axis=1)
    mask = pd.Series(True, index=DEALS.index)
    for w in words:
        mask &= text.str.contains(w, regex=False)
    hits = DEALS[mask].copy()
    hits["_score"] = [sum(any(w in str(v).lower() for w in words) for v in row) for row in hits[SEARCH_COLS].values]
    hits = hits.sort_values(["_score", "usd_mn"], ascending=False)
    return {"query": q, "count": len(hits), "deals": [_deal(r) for _, r in hits.head(limit).iterrows()]}


@app.get("/timeseries", tags=["Analytics"], summary="Issuance over time, optionally split by a dimension",
         description="Completed deals aggregated by year or quarter, with a running cumulative total. "
                     "Use `by` to split each period by instrument or issuer type.")
def timeseries(freq: Literal["year", "quarter"] = "year",
               by: Literal["instrument", "issuer_type"] | None = None):
    df = DEALS[DEALS.completed].copy()
    df["period"] = df.date.dt.year.astype(str) if freq == "year" else \
        df.date.dt.year.astype(str) + "-Q" + df.date.dt.quarter.astype(str)
    periods = sorted(df.period.unique())
    out, cum = [], 0.0
    for p in periods:
        g = df[df.period == p]
        usd = float(g.usd_mn.sum())
        cum += usd
        row = {"period": p, "deals": len(g), "usd_mn": round(usd, 1), "cumulative_usd_mn": round(cum, 1)}
        if by:
            row["split"] = {str(k): round(float(v), 1) for k, v in g.groupby(by).usd_mn.sum().items()}
        out.append(row)
    return {"freq": freq, "by": by, "basis": "Completed deals; USD mn at /fx rates", "series": out}


@app.get("/issuers/{issuer}", tags=["Analytics"], summary="Profile of one issuer with all its deals",
         description="Case-insensitive match on the issuer name, e.g. `REC`, `Government of India`.")
def issuer_profile(issuer: str):
    m = DEALS[DEALS.issuer.str.lower() == issuer.lower()]
    if m.empty:
        m = DEALS[DEALS.issuer.str.contains(issuer, case=False, regex=False)]
    if m.empty:
        raise HTTPException(404, f"No issuer matching '{issuer}'. See GET /issuers")
    name = m.issuer.iloc[0]
    m = DEALS[DEALS.issuer == name].sort_values("date")
    done = m[m.completed]
    return {"issuer": name, "issuer_type": m.issuer_type.iloc[0], "sectors": sorted(m.sector.unique().tolist()),
            "deals": len(m), "completed_deals": len(done), "usd_mn": round(float(done.usd_mn.sum()), 1),
            "inr_crore": round(float(done.usd_mn.sum()) * FX["INR"] / 10, 0),
            "instruments": sorted(m.instrument.unique().tolist()),
            "first_deal": m.date.min().date().isoformat(), "latest_deal": m.date.max().date().isoformat(),
            "history": [_deal(r) for _, r in m.iterrows()]}


@app.get("/export/deals.csv", tags=["Deals"], summary="Download deals as CSV",
         description="Same filters as GET /deals. Opens directly in Excel or Google Sheets.")
def export_deals(instrument: Instrument | None = None, issuer_type: IssuerType | None = None,
                 status: Status | None = None, year: int | None = Query(None, ge=2023, le=2030)):
    df = _filter(DEALS, instrument, issuer_type, status, year).sort_values("date")
    rows = []
    for _, r in df.iterrows():
        d = _deal(r)
        a = d.pop("amount")
        rows.append({**{k: d[k] for k in ("deal_id", "date", "issuer", "issuer_type", "sector", "instrument",
                                           "green_label")},
                     "currency": a["currency"], "amount_mn": a["millions"], "usd_mn": a["usd_mn"],
                     "inr_crore": a["inr_crore"],
                     **{k: d[k] for k in ("tenor_years", "pricing", "lenders_investors", "use_of_proceeds_or_kpis",
                                          "status", "counted_in_totals", "source_url")}})
    return to_csv_response(rows, "india-green-finance-deals.csv")


@app.get("/reference", tags=["Reference"], summary="Allowed values for every filter")
def reference():
    return {"instruments": INSTRUMENTS, "issuer_types": ISSUER_TYPES, "statuses": STATUSES,
            "completed_statuses": ["Priced", "Signed", "Devolved"],
            "years": sorted(int(y) for y in DEALS.year.unique()),
            "sectors": sorted(DEALS.sector.dropna().unique().tolist())}


@app.get("/meta", tags=["Reference"], summary="Dataset metadata: fields, coverage and method")
def meta():
    return {
        "dataset": "India Green Finance deals", "version": VERSION, "records": len(DEALS),
        "coverage": {"from": DEALS.date.min().date().isoformat(), "to": DEALS.date.max().date().isoformat()},
        "sources": int(DEALS.source_url.nunique()),
        "fields": {
            "deal_id": "Stable ID: issuer code + YYMM", "date": "Pricing / signing date (ISO)",
            "instrument": "Green bond, ESG bond, Sustainability-linked bond/loan, Green loan",
            "green_label": "Confirmed if the issuer or arranger labelled it green/ESG",
            "amount.usd_mn": "Amount in USD millions at /fx rates", "amount.inr_crore": "Amount in INR crore",
            "status": "Priced, Signed, Devolved (counted) · Rejected, Scheduled (not counted)",
            "source_url": "Public source for the deal"},
        "method": ("Curated from public announcements. Totals count completed deals only. "
                   "FX is a fixed approximate rate, not the deal-date rate."),
        "dashboard": DASHBOARD_URL,
    }
