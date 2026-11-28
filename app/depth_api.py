"""Read-only MCX depth feed status, file storage and delayed test report; protected by server sign-in middleware."""
import time

from fastapi import APIRouter

from . import depth_research

router = APIRouter(prefix="/api/depth")
_cache: dict = {"at": 0.0, "value": None}


@router.get("")
def view():
    # Storage stats walk the tick folders; reuse them for a few seconds while the page polls.
    if _cache["value"] is None or time.monotonic() - _cache["at"] > 10:
        _cache.update(at=time.monotonic(), value=depth_research.view())
    return _cache["value"]


@router.get("/model")
def model_view():
    """The separate MCX gold model: stage, walk-forward and shadow-forecast results, latest shadow forecasts."""
    from . import mcx_model
    return mcx_model.view()
