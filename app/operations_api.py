"""Read-only operational status and daily report downloads; protected by server sign-in middleware."""
from datetime import date

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from . import operations

router = APIRouter(prefix="/api/operations")


@router.get("")
def status():
    return operations.status()


@router.get('/gate')
def model_gate():
    return operations.read(operations.directory()/'model-gate.json')


@router.get("/report/{day}")
def report(day: str, format: str = "markdown"):
    try:
        if date.fromisoformat(day).isoformat() != day or format not in ("markdown", "json"):
            raise ValueError()
    except ValueError:
        raise HTTPException(400, "Use a YYYY-MM-DD date and markdown or json format")
    extension = ".json" if format == "json" else ".md"
    path = operations.directory() / "reports" / (day + extension)
    if not path.is_file():
        raise HTTPException(404, "Report has not been generated yet")
    return FileResponse(path, media_type="application/json" if format == "json" else "text/markdown",
                        filename="candlecast-" + day + extension)
