"""Authorized Telegram Desktop JSON import, never dispatched to ingestion."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256

from fastapi import Request
from pydantic import Field
from sqlalchemy import select

from .calendar_nse import IST
from .db import Candle, Experiment
from .intelligence import transaction
from .lab import Strict, router
from .recommendations import extract
from .scanner import scan


class Archive(Strict):
    chat_id: int = Field(gt=0)
    source: str
    start: date
    end: date
    messages: list[dict] = Field(max_length=2000)


def analyze(db, signal, when, end, cfg):
    s = signal["symbol"]
    if signal["review"] or not signal["stop"] or min(signal["entry"], default=0) <= 0:
        return {"outcome": "Review"}
    past = list(
        db.scalars(
            select(Candle)
            .where(
                Candle.symbol == s,
                Candle.resolution == "1d",
                Candle.stamp < str(when.date()),
            )
            .order_by(Candle.stamp.desc())
            .limit(300)
        )
    )
    vcp = None
    if len(past) >= 200:
        row = scan({s: [{"time": r.stamp, **r.data} for r in reversed(past)]}, cfg)[0]
        vcp = row["status"] in ("Valid VCP", "Near breakout")
    bars = db.scalars(
        select(Candle)
        .where(
            Candle.symbol == s,
            Candle.resolution == "5m",
            Candle.stamp >= (when + timedelta(minutes=5, seconds=59)).isoformat()[:16],
            Candle.stamp <= str(end) + "T23:59",
        )
        .order_by(Candle.stamp)
    )
    sign = 1 if signal["direction"] == "BUY" else -1
    info = {"vcp": vcp, "outcome": "No data"}
    for bar in bars:
        b = bar.data
        lo, hi = signal["entry"]
        if "fill" not in info:
            info["outcome"] = "No entry"
            if not lo <= b["open"] <= hi:
                if b["high"] < lo or b["low"] > hi:
                    continue
                # An intrabar touch has unknown ordering. Never credit a same-bar target.
                info.update(
                    fill=hi if sign == 1 else lo, opened=bar.stamp, outcome="Open"
                )
                if (b["low" if sign == 1 else "high"] - signal["stop"]) * sign <= 0:
                    return {
                        **info,
                        "outcome": "Stop",
                        "exit": bar.stamp,
                        "gross_pct": round(
                            sign * (signal["stop"] / info["fill"] - 1) * 100, 3
                        ),
                    }
                continue
            info.update(fill=b["open"], opened=bar.stamp, outcome="Open")
        for level, price in [
            ("Stop", signal["stop"]),
            ("Target", signal["targets"][0]),
        ]:
            direction = sign if level == "Target" else -sign
            if (b["high" if direction == 1 else "low"] - price) * direction >= 0:
                exit_price = (
                    b["open"] if (b["open"] - price) * direction >= 0 else price
                )
                return {
                    **info,
                    "outcome": level,
                    "exit": bar.stamp,
                    "gross_pct": round(sign * (exit_price / info["fill"] - 1) * 100, 3),
                }
    return info


@router.post("/archive")
def archive(request: Request, q: Archive):
    state = request.app.state
    if q.source not in {f"-{q.chat_id}", f"-100{q.chat_id}"}:
        raise ValueError("Archive source mismatch")
    if q.start > q.end or q.end > datetime.now(IST).date():
        raise ValueError("Invalid historical range")
    with transaction(state) as (db, h, w):
        if q.source not in h.data["dialogs"] or q.source not in h.data["sources"]:
            raise ValueError("Select an authorized monitored chat")
        history = h.data.setdefault("archive", {}).setdefault(q.source, {})
        rows = []
        duplicates = 0
        for msg in q.messages:
            if msg.get("type") != "message":
                continue
            try:
                mid = str(int(msg["id"]))
                stamp = datetime.fromtimestamp(
                    int(msg.get("edited_unixtime") or msg["date_unixtime"]), IST
                )
                raw = msg["text"]
                text = (
                    raw
                    if isinstance(raw, str)
                    else "".join(x if isinstance(x, str) else x["text"] for x in raw)
                )
            except (TypeError, KeyError, OverflowError, OSError) as exc:
                raise ValueError("Expected Telegram Desktop JSON") from exc
            if not q.start <= stamp.date() <= q.end:
                continue
            digest = sha256(text.encode()).hexdigest()
            versions = history.setdefault(mid, [])
            if digest in versions:
                duplicates += 1
                continue
            for signal in extract(text[:4096])[:12]:
                rows.append(
                    {
                        **signal,
                        "source": q.source,
                        "message": mid,
                        "edited": bool(versions or msg.get("edited_unixtime")),
                        "time": stamp.isoformat(),
                        "original": text[:4096],
                        **analyze(db, signal, stamp, q.end, w.config.scanner),
                    }
                )
            versions.append(digest)
        stats = defaultdict(int)
        for r in rows:
            stats[r["outcome"]] += 1
            stats[str(r.get("vcp")) + " " + r["outcome"]] += 1
        body = {
            "source": q.source,
            "dataset": "Telegram archive · simulated gross outcomes",
            "duplicates": duplicates,
            "stats": dict(stats),
            "rows": rows,
        }
        report = Experiment(
            owner=h.owner,
            kind="Archive",
            stamp=datetime.now(IST).isoformat(),
            body=body,
        )
        db.add(report)
        db.flush()
        return {"id": report.id, **body}


@router.get("/reliability")
def reliability(request: Request):
    with transaction(request.app.state, readonly=True) as (db, h, _):
        results = defaultdict(
            lambda: {
                "calls": 0,
                "closed": 0,
                "targets": 0,
                "gross": 0.0,
                "vcp": 0,
                "non_vcp": 0,
            }
        )
        for report in db.scalars(
            select(Experiment).where(
                Experiment.owner == h.owner, Experiment.kind == "Archive"
            )
        ):
            for r in report.body["rows"]:
                item = results[r["source"]]
                item["calls"] += 1
                if "gross_pct" in r:
                    item["closed"] += 1
                    item["targets"] += int(r["outcome"] == "Target")
                    item["gross"] += r["gross_pct"]
                    if r.get("vcp") is not None:
                        item["vcp" if r["vcp"] else "non_vcp"] += r["gross_pct"]
        return {
            "rows": [
                {
                    "source": k,
                    **v,
                    "target_rate_pct": 100 * v["targets"] / v["closed"]
                    if v["closed"]
                    else None,
                    "average_pct": v["gross"] / v["closed"] if v["closed"] else None,
                }
                for k, v in results.items()
            ]
        }
