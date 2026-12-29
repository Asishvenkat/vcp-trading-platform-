"""Authenticated exports with formula-safe spreadsheet cells."""

import csv
import json
import time
from datetime import date
from io import BytesIO, StringIO
from typing import Literal

import xlsxwriter
from fastapi import Request, Response
from pydantic import Field
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import select

from .db import Experiment
from .intelligence import analytics, audit, records, transaction
from .lab import Strict, portfolio, result, router


def cell(v):
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + v
    return v


def export(rows, fmt):
    keys = list(dict.fromkeys(k for row in rows for k in row)) or [
        "No matching records"
    ]
    values = [keys] + [[cell(row.get(k)) for k in keys] for row in rows]
    stream = BytesIO()
    if fmt == "csv":
        buf = StringIO()
        csv.writer(buf).writerows(values)
        return buf.getvalue().encode("utf-8-sig"), "text/csv"
    if fmt == "xlsx":
        with xlsxwriter.Workbook(
            stream,
            {"in_memory": True, "strings_to_urls": False, "strings_to_formulas": False},
        ) as book:
            sheet = book.add_worksheet("Simulation")
            sheet.freeze_panes(1, 0)
            for i, row in enumerate(values):
                sheet.write_row(i, 0, row)
        return (
            stream.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=595, height=842)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F"): font})}
    )
    lines = [f"PivotFlow | Simulated research | {len(rows)} rows"]
    for row in rows[:35]:
        lines.append(
            "  ".join(
                f"{k} {str(v)[:22]}"
                for k, v in row.items()
                if isinstance(v, (int, float, str))
            )[:105]
        )
    lines.append(
        "Preview only. Download CSV for details. Simulations do not predict future performance."
    )
    content = DecodedStreamObject()
    # Hexadecimal PDF strings keep untrusted text out of content operators.
    content.set_data(
        "\n".join(
            f"BT /F 9 Tf 30 {800 - i * 20} Td <{line.encode('ascii', 'replace').hex()}> Tj ET"
            for i, line in enumerate(lines)
        ).encode()
    )
    page[NameObject("/Contents")] = content
    pdf.write(stream)
    return stream.getvalue(), "application/pdf"


@router.get("/export/{kind}")
def report(
    request: Request,
    kind: Literal[
        "signals",
        "sources",
        "journal",
        "orders",
        "trades",
        "portfolio",
        "risk",
        "periods",
        "study",
        "replay",
    ],
    fmt: Literal["xlsx", "csv", "pdf"] = "csv",
    start: date | None = None,
    end: date | None = None,
    source: str = "",
    rid: int = 0,
):
    def include(r):
        day = r.get("time", r.get("opened_at", ""))[:10]
        return (
            (not source or r.get("source") == source)
            and (not start or day >= str(start))
            and (not end or day <= str(end))
        )

    if kind == "study":
        body = result(request, rid)
        rows = body.get("rows", body.get("runs", [body]))
        if "runs" in body:
            rows = [
                {
                    "strategy": run["strategy"],
                    "slippage": run["risk"]["slippage_bps"],
                    **{
                        k: v
                        for k, v in run["metrics"].items()
                        if not isinstance(v, list)
                    },
                }
                for run in body["runs"]
            ]
        else:
            rows = [r for r in rows if include(r)]
    elif kind in ("orders", "trades", "portfolio", "periods"):
        a = portfolio(request)
        if kind == "periods":
            rows = [
                {"time": k, "period": p, "pnl": v}
                for p, items in a["period_pnl"].items()
                for k, v in items.items()
                if include({"time": k})
            ]
        elif kind == "portfolio":
            rows = [a["summary"]]
        else:
            origins = {o["id"]: o["source"] for o in a["orders"]}
            items = [
                {"source": origins.get(o.get("position_id")), **o} for o in a[kind]
            ]
            rows = [r for r in items if include(r)]
    else:
        with transaction(request.app.state, readonly=True) as (db, h, w):
            if kind == "replay":
                rows = [r for r in w.account.trades if include(r)]
            elif kind == "risk":
                rows = [
                    r
                    for r in h.data["outbox"] + w.logs
                    if (r.get("event") in ("Risk", "Error") or r.get("kind") == "risk")
                    and include(r)
                ]
            else:
                rows = [r.data for r in db.scalars(records(db, h)) if include(r.data)]
                if kind == "sources":
                    rows = [
                        {"source": s, **metrics}
                        for s, metrics in analytics(rows).items()
                    ]
    payload, mime = export(rows, fmt)
    return Response(
        payload,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="pivot-{kind}.{fmt}"'},
    )


class Preferences(Strict):
    summary_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    widgets: list[str] = Field(max_length=12)
    timezone: Literal["Asia/Kolkata", "UTC"] = "Asia/Kolkata"


@router.post("/preferences")
def preferences(request: Request, q: Preferences):
    with transaction(request.app.state) as (_, h, _w):
        h.data["preferences"] = q.model_dump()
        audit(h.data, "Updated preferences")


@router.post("/read")
def read_all(request: Request):
    with transaction(request.app.state) as (_, h, _w):
        for item in h.data["outbox"]:
            item["read"] = True


@router.get("/health")
async def health(request: Request):
    state = request.app.state
    queue = state.queue
    info = {"redis": "Not connected"}
    if queue:
        try:
            info = {
                "redis": bool(await queue.ping()),
                "queued": await queue.zcard("arq:queue"),
                "worker": bool(await queue.exists("arq:queue:health-check")),
            }
        except Exception:  # noqa: BLE001
            info = {"redis": "Unavailable"}
    cfg = state.settings
    with transaction(state, readonly=True) as (db, h, w):
        d = h.data
        return {
            **info,
            "database": "Connected",
            "backend": "Online",
            "uptime_seconds": round(time.monotonic() - state.started),
            "scheduler": cfg.enable_scheduler,
            "heartbeat": getattr(state, "heartbeat", {}),
            "telegram": d["connection"],
            "last_message": max(
                (m["time"] for m in d["messages"].values()), default=None
            ),
            "FYERS_configured": bool(cfg.fyers_access_token),
            "AI_configured": bool(cfg.ai_key and cfg.ai_model),
            "last_sync": db.scalar(
                select(Experiment.stamp)
                .where(Experiment.owner == h.owner, Experiment.kind == "FYERS")
                .order_by(Experiment.id.desc())
                .limit(1)
            ),
            "failed_deliveries": sum(x["status"] == "Failed" for x in d["outbox"]),
            "failed_jobs": d.get("failures", 0),
            "preferences": d.get("preferences", {}),
            "halted": w.account.halted,
        }
