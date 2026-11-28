"""Authenticated paper automation endpoints. No real execution endpoint exists."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import auth, auto_market, auto_trader, auto_calendar

router = APIRouter(prefix="/api/auto-trader", tags=["Automatic paper trading"])


def owner(request):
    user = auth.status(request).get("user")
    if not user or user.get("role") != "owner":
        raise HTTPException(403, "Only the workspace owner can change automatic paper trading.")


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capital: float = Field(ge=1000, le=10_000_000, allow_inf_nan=False)
    strategies: list[str] = Field(min_length=1, max_length=7)
    use_claude: bool = True


class TrainingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: str
    strategy: str
    capital: float = Field(default=10_000, ge=1000, le=10_000_000, allow_inf_nan=False)


class EvaluationIn(TrainingIn):
    end_date: str


class CalendarIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: str
    content: str = Field(max_length=2_000_000)


@router.post("/costs")
def costs(body: dict, request: Request):
    owner(request)
    try:
        return auto_trader.save_cost_profile(body)
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(422,str(exc)) from None


@router.get("/calendar")
def calendar():
    with auto_trader.connect() as conn:
        return auto_calendar.view(conn)


@router.post("/calendar/refresh",status_code=202)
def calendar_refresh(request: Request):
    owner(request)
    if not auto_trader.launch("calendar"):
        raise HTTPException(409,"A check is already running.")
    return {"state":"queued"}


@router.post("/calendar/import")
def calendar_import(body: CalendarIn, request: Request):
    owner(request)
    try:
        with auto_trader.connect() as conn:
            return auto_calendar.import_calendar(conn,body.content,body.format)
    except (ValueError,TypeError,KeyError) as exc:
        raise HTTPException(422,str(exc)) from None


@router.post("/evaluation", status_code=202)
def evaluate(body: EvaluationIn, request: Request):
    owner(request)
    try:
        return auto_trader.start_evaluation(body.date,body.end_date,body.strategy,body.capital)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None


@router.get("")
@router.get("/flow")
def dashboard():
    return auto_trader.view()


@router.post("/start")
def start(body: StartIn, request: Request):
    owner(request)
    try:
        return auto_trader.start_session(body.capital, body.strategies, body.use_claude)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/stop")
def stop(request: Request):
    owner(request)
    return auto_trader.stop_session()


@router.post("/scan", status_code=202)
def scan(request: Request):
    owner(request)
    if not auto_trader.launch("scan"):
        raise HTTPException(409, "A market check or test is already in progress.")
    return auto_trader.view()


@router.post("/catalog/sync", status_code=202)
def catalog(request: Request):
    owner(request)
    if not auto_trader.launch("catalog"):
        raise HTTPException(409, "A market check or test is already in progress.")
    return auto_trader.view()


@router.get("/stocks")
def stocks(q: str = "", kind: str = ""):
    if len(q) > 100 or kind not in ("", "stock", "option", "future", "commodity", "forex"):
        raise HTTPException(400, "Choose a valid search and market type.")
    rows = auto_market.search(q, kind or None, 100)
    return {"items": rows, "total": auto_market.catalog_status()["count"]}


@router.get("/training")
def training():
    return auto_trader.training_view()


@router.post("/training", status_code=202)
def train(body: TrainingIn, request: Request):
    owner(request)
    try:
        return auto_trader.start_training(body.date, body.strategy, body.capital)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
