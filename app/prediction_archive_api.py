"""Signed-in local archive browsing and downloads. No remote storage operations."""
import json
import zlib
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from . import auth, prediction_archive as archive

router = APIRouter(prefix="/api/prediction-data")


@router.get("")
def summary():
    return archive.summary()


@router.get("/records")
def records(dataset: str | None = None, interval: Literal["15m", "1h", "1d"] | None = None,
            symbol: Literal["XAUUSD", "EURUSD", "GBPUSD"] | None = None,
            offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    return archive.records(dataset, interval, symbol, offset, limit)


@router.post("/sync")
def sync(request: Request):
    user = auth.status(request).get("user")
    if not user or user.get("role") != "owner":
        raise HTTPException(403, "Only the workspace owner can refresh the local archive")
    # Importing historical files can be slow; the normal worker will retry source failures.
    archive.start()
    return {"started": True}


@router.get("/export")
def export(dataset: str | None = None, interval: Literal["15m", "1h", "1d"] | None = None,
           symbol: Literal["XAUUSD", "EURUSD", "GBPUSD"] | None = None):
    if not (archive.DIRECTORY / "predictions.db").exists():
        raise HTTPException(404, "Local archive has not been created yet")
    def chunks():
        compressor = zlib.compressobj(wbits=31)
        filters = [(k, v) for k, v in (("dataset", dataset), ("interval", interval), ("symbol", symbol)) if v]
        clause = " WHERE " + " AND ".join(k + "=?" for k, _ in filters) if filters else ""
        with archive.connect() as conn:
            conn.execute("BEGIN")
            for row in conn.execute("SELECT id,dataset,payload FROM records" + clause, [v for _, v in filters]):
                doc = {"_id": row["id"], "dataset": row["dataset"], "record": json.loads(row["payload"])}
                block = compressor.compress((archive.compact(doc) + "\n").encode("utf-8"))
                if block:
                    yield block
            yield compressor.flush()
    return StreamingResponse(chunks(), media_type="application/gzip", headers={
        "Content-Disposition": 'attachment; filename="candlecast-predictions.jsonl.gz"',
        "Cache-Control": "no-store"})
