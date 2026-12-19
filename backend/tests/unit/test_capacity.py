from datetime import UTC, datetime

from app.domain.capacity import assess
from app.services import capacity


class HashRedis:
    def __init__(self):
        self.h: dict[str, dict[str, float]] = {}

    def pipeline(self):
        return self

    def hincrbyfloat(self, k, f, v):
        self.h.setdefault(k, {})[f] = self.h.get(k, {}).get(f, 0) + float(v)

    def hincrby(self, k, f, v):
        self.hincrbyfloat(k, f, v)

    def expire(self, *_):
        pass

    def execute(self):
        pass

    def hgetall(self, k):
        return {f.encode(): str(v).encode() for f, v in self.h.get(k, {}).items()}


def base(**kw):
    args = dict(
        arrivals_per_hour=100.0,
        finished_per_hour=100.0,
        worker_seconds=3600.0,
        reports_timed=200,  # 18 s per report -> 200/h capacity
        busy_seconds=3600.0,
        window_hours=2,
        model_seconds=2400.0,
        backlog=0,
    )
    return assess(**(args | kw))


def test_required_share_status_and_drain():
    c = base()
    assert c.seconds_per_report == 18.0 and c.capacity_per_hour == 200.0
    assert c.required_share == 0.5 and c.status == "ok" and c.workers_needed == 0.5
    assert base(arrivals_per_hour=180).status == "tight"
    over = base(arrivals_per_hour=320, backlog=3000)
    assert over.status == "over" and over.workers_needed == 1.6 and over.drain_hours is None
    assert "needs_more_capacity" in over.hints
    assert base(arrivals_per_hour=150, backlog=500).drain_hours == 10.0  # 500 / (200 - 150)


def test_hints_idle_worker_dispatch_and_non_model_time():
    idle = base(arrivals_per_hour=400, finished_per_hour=100, backlog=3000, busy_seconds=1800, worker_seconds=600)
    assert "worker_idle_while_backlog" in idle.hints
    assert "dispatch_limit" in base(arrivals_per_hour=590, dispatch_per_hour=600).hints
    assert "non_model_time_dominates" in base(model_seconds=1000).hints
    unknown = base(worker_seconds=None, reports_timed=0, busy_seconds=None)
    assert unknown.status == "unknown" and "no_timing_yet" in unknown.hints


def test_record_only_ai_tasks_into_hourly_buckets():
    r = HashRedis()
    t = datetime(2026, 12, 18, 10, 30, tzinfo=UTC)
    capacity.record("stratos.ai.process_document", 20.0, now=t, r=r)
    capacity.record("stratos.ai.process_document", 10.0, now=t, r=r)
    capacity.record("stratos.assistant.answer", 5.0, now=t, r=r)
    capacity.record("stratos.ingest.fetch_source", 99.0, now=t, r=r)  # ingest worker: not counted
    (b,) = capacity.busy_hours(1, t, r=r)
    assert b["seconds"] == 35.0 and b["report_seconds"] == 30.0 and b["reports"] == 2


def test_current_hour_counts_only_elapsed_time():
    from datetime import timedelta

    now = datetime(2026, 12, 18, 10, 15, tzinfo=UTC)
    timed = [{"hour": now.replace(minute=0) - timedelta(hours=1)}, {"hour": now.replace(minute=0)}]
    assert capacity._wall_hours(timed, now) == 1.25


def test_costs_never_invent_prices():
    from app.domain.capacity import costs

    local = [{"model": "ollama-chat-default", "local": True, "input_tokens": 2_000_000, "output_tokens": 500_000}]
    unset = costs(
        tokens_by_model=local, model_seconds=3600, reports_finished=100, gpu_watts=None, kwh_price=None, model_prices={}
    )
    assert unset["api_cost"] == 0 and unset["electricity_cost"] is None and not unset["electricity_set"]
    assert unset["cost_per_1000_reports"] is None  # nothing priced: no per-report figure
    assert unset["total_cost"] is None  # local model without power/price: unknown, not 0
    # 1 h of model time at 250 W = 0.25 kWh; x 4 per kWh = 1.0
    el = costs(
        tokens_by_model=local, model_seconds=3600, reports_finished=100, gpu_watts=250, kwh_price=4, model_prices={}
    )
    assert el["kwh"] == 0.25 and el["electricity_cost"] == 1.0 and el["cost_per_1000_reports"] == 10.0
    ext = [{"model": "paid", "local": False, "input_tokens": 1_000_000, "output_tokens": 200_000}]
    priced = costs(
        tokens_by_model=ext,
        model_seconds=0,
        reports_finished=10,
        gpu_watts=None,
        kwh_price=None,
        model_prices={"paid": {"input_per_mtok": 2, "output_per_mtok": 10}},
    )
    assert priced["api_cost"] == 4.0 and priced["models"][0]["api_cost"] == 4.0
    missing = costs(
        tokens_by_model=ext,
        model_seconds=0,
        reports_finished=10,
        gpu_watts="x",
        kwh_price=-1,
        model_prices={"paid": {"input_per_mtok": "?"}},
    )
    assert missing["unpriced_external_models"] == ["paid"] and missing["total_cost"] is None


def test_what_if_prices_tokens_and_scales_to_month():
    from app.domain.capacity import what_if

    table = {
        "currency": "USD",
        "batch_discount": 0.5,
        "as_of": "2026-12-18",
        "models": [
            {"label": "Big", "input_per_mtok": 4, "output_per_mtok": 20},
            {"label": "Small", "input_per_mtok": 0.1, "output_per_mtok": 0.5},
            {"label": "Broken", "input_per_mtok": "?"},
        ],
    }
    w = what_if(input_tokens=2_000_000, output_tokens=1_000_000, window_hours=12, reports=4000, table=table)
    assert [r["label"] for r in w["rows"]] == ["Small", "Big"]  # cheapest first, unpriced row dropped
    big = w["rows"][1]
    assert big["window_cost"] == 28.0 and big["per_day"] == 56.0 and big["per_month"] == 1680.0
    assert big["per_month_batch"] == 840.0 and big["per_1000_reports"] == 7.0
    assert what_if(input_tokens=1, output_tokens=1, window_hours=24, reports=0, table=None) is None
