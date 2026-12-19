"""AI worker capacity: is the queue keeping up? (pure)

Inputs are rates measured over a window: reports arriving per hour, reports finished per hour, the AI worker's
measured busy time per finished report, and how much of the worker's time went to model calls. Output is the
share of the worker's capacity the arrivals need (above 100% the backlog grows by definition), how long the
current backlog takes to drain, and a plain-language hint about where the limit is.

"GPU" figures are model-call time (sum of LLM / vision latencies), not a hardware reading: the containers cannot
see the host GPU's utilisation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

OK_BELOW = 0.8  # required share of capacity below this: comfortable
DISPATCH_HEADROOM = 0.9


@dataclass(frozen=True)
class Capacity:
    arrivals_per_hour: float
    finished_per_hour: float
    seconds_per_report: float | None  # measured worker time per finished report
    capacity_per_hour: float | None  # reports per hour at 100% worker time
    required_share: float | None  # arrivals / capacity (1.0 = exactly keeps up)
    workers_needed: float | None  # required_share * concurrency (e.g. 1.6 -> two workers)
    worker_busy_share: float | None
    model_time_share: float | None  # of wall time, model calls (GPU proxy)
    backlog: int
    backlog_trend_per_hour: float  # arrivals - finished (positive = growing)
    drain_hours: float | None  # at full capacity minus arrivals; None if it cannot drain
    status: str  # ok | tight | over | unknown
    hints: tuple[str, ...]

    def as_dict(self) -> dict:
        d = asdict(self)
        d["hints"] = list(self.hints)
        return d


def _r(x: float | None, n: int = 2) -> float | None:
    return None if x is None else round(x, n)


def assess(
    *,
    arrivals_per_hour: float,
    finished_per_hour: float,
    worker_seconds: float | None,
    reports_timed: int,
    busy_seconds: float | None,
    window_hours: float,
    model_seconds: float,
    backlog: int,
    concurrency: int = 1,
    dispatch_per_hour: float | None = None,
) -> Capacity:
    # worker_seconds: time spent on reports only; busy_seconds: all AI-worker tasks (assistant, images too)
    spr = worker_seconds / reports_timed if worker_seconds and reports_timed else None
    cap = 3600.0 * concurrency / spr if spr else None
    req = arrivals_per_hour / cap if cap else None
    wall = window_hours * 3600.0 * concurrency
    busy = min(busy_seconds / wall, 1.0) if busy_seconds is not None and wall else None
    model = min(model_seconds / wall, 1.0) if wall else None
    trend = arrivals_per_hour - finished_per_hour
    drain = backlog / (cap - arrivals_per_hour) if cap and cap > arrivals_per_hour else None
    if req is None:
        status = "unknown"
    elif req < OK_BELOW:
        status = "ok"
    elif req <= 1.0:
        status = "tight"
    else:
        status = "over"

    hints: list[str] = []
    if req is None:
        hints.append("no_timing_yet")
    elif req > 1.0:
        hints.append("needs_more_capacity")
    if busy is not None and busy < 0.6 and trend > 0 and backlog > 0:
        hints.append("worker_idle_while_backlog")  # the limit is not the model: dispatch / waiting
    if dispatch_per_hour is not None and arrivals_per_hour > dispatch_per_hour * DISPATCH_HEADROOM:
        hints.append("dispatch_limit")
    if busy is not None and model is not None and busy > 0 and model / busy < 0.5:
        hints.append("non_model_time_dominates")  # embeddings, matching, DB: more GPU would not help much
    return Capacity(
        arrivals_per_hour=_r(arrivals_per_hour, 1),
        finished_per_hour=_r(finished_per_hour, 1),
        seconds_per_report=_r(spr, 1),
        capacity_per_hour=_r(cap, 1),
        required_share=_r(req),
        workers_needed=_r(req * concurrency if req is not None else None),
        worker_busy_share=_r(busy),
        model_time_share=_r(model),
        backlog=backlog,
        backlog_trend_per_hour=_r(trend, 1),
        drain_hours=_r(drain, 1),
        status=status,
        hints=tuple(hints),
    )


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v >= 0 else None


def costs(
    *,
    tokens_by_model: list[dict],  # {model, local, input_tokens, output_tokens}
    model_seconds: float,
    reports_finished: int,
    gpu_watts,
    kwh_price,
    model_prices: dict | None,
) -> dict:
    """API cost from per-model token prices (only where an administrator entered a price) and electricity from
    model-call time x GPU power x kWh price. Nothing is guessed: a missing price or power is reported as unset."""
    prices = model_prices if isinstance(model_prices, dict) else {}
    api_total, rows, unpriced = 0.0, [], []
    for m in tokens_by_model:
        p = prices.get(m["model"]) if isinstance(prices.get(m["model"]), dict) else None
        pin = _num(p.get("input_per_mtok")) if p else None
        pout = _num(p.get("output_per_mtok")) if p else None
        cost = None
        if pin is not None and pout is not None:
            cost = m["input_tokens"] / 1e6 * pin + m["output_tokens"] / 1e6 * pout
            api_total += cost
        elif not m.get("local"):
            unpriced.append(m["model"])
        rows.append({**m, "api_cost": None if cost is None else round(cost, 4)})
    watts, price = _num(gpu_watts), _num(kwh_price)
    kwh = model_seconds * watts / 3.6e6 if watts is not None else None
    electricity = kwh * price if kwh is not None and price is not None else None
    total = api_total + (electricity or 0.0)
    # local models cost electricity, not zero: without power/price the total is unknown, never 0
    has_local = any(m.get("local") for m in tokens_by_model)
    known = (electricity is not None or not has_local) and not unpriced
    return {
        "models": rows,
        "api_cost": round(api_total, 4),
        "unpriced_external_models": unpriced,
        "kwh": None if kwh is None else round(kwh, 3),
        "electricity_cost": None if electricity is None else round(electricity, 4),
        "electricity_set": watts is not None and price is not None,
        "total_cost": round(total, 4) if known else None,
        "cost_per_1000_reports": round(1000 * total / reports_finished, 4) if known and reports_finished else None,
    }


def what_if(*, input_tokens: int, output_tokens: int, window_hours: float, reports: int, table) -> dict | None:
    """The tokens measured on the local models, priced at hosted-API list prices. Scaled to a day and a 30-day
    month from the window. Approximate by nature: other tokenizers count the same text differently and
    reasoning models add billed thinking tokens; the panel says so."""
    if not isinstance(table, dict) or not isinstance(table.get("models"), list):
        return None
    disc = _num(table.get("batch_discount"))
    day = 24.0 / window_hours if window_hours else 0.0
    rows = []
    for m in table["models"]:
        if not isinstance(m, dict):
            continue
        pin, pout = _num(m.get("input_per_mtok")), _num(m.get("output_per_mtok"))
        if pin is None or pout is None:
            continue
        cost = input_tokens / 1e6 * pin + output_tokens / 1e6 * pout
        rows.append(
            {
                "label": str(m.get("label") or "?")[:60],
                "vendor": str(m.get("vendor") or "")[:30],
                "input_per_mtok": pin,
                "output_per_mtok": pout,
                "window_cost": round(cost, 2),
                "per_day": round(cost * day, 2),
                "per_month": round(cost * day * 30, 2),
                "per_month_batch": None if disc is None else round(cost * day * 30 * (1 - disc), 2),
                "per_1000_reports": round(1000 * cost / reports, 3) if reports else None,
            }
        )
    rows.sort(key=lambda r: r["window_cost"])
    return {
        "currency": str(table.get("currency") or "USD")[:8],
        "as_of": table.get("as_of"),
        "sources": [str(s)[:200] for s in table.get("sources") or []][:5],
        "batch_discount": disc,
        "rows": rows,
    }
