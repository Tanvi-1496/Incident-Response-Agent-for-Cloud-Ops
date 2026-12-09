from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from aegis.logs.drain import Drain, mask, message_of
from aegis.telemetry.backends import FixtureBackend
from aegis.telemetry.catalogue import CATALOGUE, TemplateError, get_template
from aegis.telemetry.summarise import series_stats, summarise

END = datetime(2026, 12, 9, 16, 15, tzinfo=UTC)
ANCHOR = END - timedelta(minutes=10)


class TestCatalogue:
    def test_renders_with_valid_service(self) -> None:
        assert get_template("error_ratio").render({"service": "orders"}) == (
            'service:http_errors:ratio_rate1m{service="orders"}'
        )

    @pytest.mark.parametrize(
        "bad",
        ['orders"} or vector(1) or {x="', "Orders", "a" * 64, "", "orders\n", "../etc"],
    )
    def test_rejects_injection_and_invalid_names(self, bad: str) -> None:
        with pytest.raises(TemplateError):
            get_template("error_ratio").render({"service": bad})

    def test_rejects_unknown_parameters_and_templates(self) -> None:
        with pytest.raises(TemplateError):
            get_template("error_ratio").render({"service": "orders", "extra": "x"})
        with pytest.raises(TemplateError):
            get_template("drop_table")

    def test_free_text_cannot_break_out_of_logql_string(self) -> None:
        q = get_template("logs_matching").render({"service": "orders", "text": 'column "discount_code"'})
        assert q == '{service="orders"} |= "column \\"discount_code\\""'
        with pytest.raises(TemplateError):
            get_template("logs_matching").render({"service": "orders", "text": "x` | line_format `{{.}}"})

    def test_every_template_declares_its_params(self) -> None:
        for t in CATALOGUE.values():
            for p in t.params:
                assert "{" + p + "}" in t.template


class TestDrain:
    def test_masks_variables(self) -> None:
        assert mask("took 12.5ms for 10.0.0.1:8080 id 0xdeadbeef") == "took <NUM> for <IP> id <HEX>"

    def test_clusters_lines_that_differ_in_variables(self) -> None:
        d = Drain()
        for i in range(20):
            d.add(f"connection pool exhausted after {i} ms waiting for slot {i % 3}", float(i))
        d.add("user logged in")
        top = d.top()
        assert top[0].size == 20 and top[0].first_ts == 0.0 and top[0].last_ts == 19.0
        assert len(d.clusters) == 2

    def test_json_lines_use_message_fields(self) -> None:
        line = json.dumps(
            {
                "ts": "x",
                "level": "ERROR",
                "msg": "request failed",
                "error": "boom",
                "status": 500,
                "trace_id": "abc",
            }
        )
        assert message_of(line) == "ERROR request failed boom status=500"


def _series(baseline: float, current: float, n: int = 80, step: int = 15) -> list[list[float]]:
    pts = []
    for i in range(n):
        ts = (END - timedelta(seconds=(n - 1 - i) * step)).timestamp()
        pts.append([ts, (baseline if ts < ANCHOR.timestamp() else current) + (i % 3) * 0.001])
    return pts


class TestSeriesStats:
    def test_detects_degradation_and_onset(self) -> None:
        st = series_stats(_series(0.0, 0.35), ANCHOR.timestamp(), "higher", "ratio")
        assert st["verdict"] == "degraded" and st["p_value"] < 0.01
        assert st["onset"] == ANCHOR.strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_tiny_shift_on_flat_baseline_is_not_degradation(self) -> None:
        st = series_stats(_series(0.0, 0.004), ANCHOR.timestamp(), "higher", "ratio")
        assert st["verdict"] == "normal"

    def test_improvement_is_shift_not_degradation(self) -> None:
        st = series_stats(_series(0.5, 0.1), ANCHOR.timestamp(), "higher", "ratio")
        assert st["verdict"] == "shifted" and st["direction"] == "down"

    def test_insufficient_baseline(self) -> None:
        st = series_stats(_series(0.0, 0.3)[-42:], ANCHOR.timestamp(), "higher", "ratio")
        assert st["verdict"] == "no_baseline"


class TestSummarise:
    def test_series_summary_line(self) -> None:
        t = get_template("error_ratio")
        line, st = summarise(
            t,
            {"service": "orders"},
            {"type": "series", "series": [{"labels": {"service": "orders"}, "points": _series(0.0, 0.35)}]},
            ANCHOR,
        )
        assert line.startswith("orders error_ratio: 0.1% → 35.1%") and "degraded" in line and "onset" in line
        assert st["verdict"] == "degraded"

    def test_logs_summary_mines_templates(self) -> None:
        lines = [
            {
                "ts": ANCHOR.timestamp() + i,
                "line": json.dumps(
                    {
                        "level": "ERROR",
                        "msg": "request failed",
                        "error": f"timeout after {i}ms",
                        "trace_id": f"t{i}",
                    }
                ),
            }
            for i in range(30)
        ]
        line, st = summarise(
            get_template("error_logs"), {"service": "orders"}, {"type": "logs", "lines": lines}, ANCHOR
        )
        assert "30 line(s)" in line and st["templates"][0]["count"] == 30
        assert st["trace_ids"][:2] == ["t0", "t1"] and st["truncated"] is False

    def test_new_version_detected_only_when_it_appears_mid_window(self) -> None:
        old = [[p[0], 1.0] for p in _series(0, 0)[:50]]
        new = [[p[0], 1.0] for p in _series(0, 0)[50:]]
        res = {
            "type": "series",
            "series": [
                {"labels": {"version": "1.8.1"}, "points": old},
                {"labels": {"version": "1.9.0"}, "points": new},
            ],
        }
        line, st = summarise(get_template("build_info"), {"service": "orders"}, res, ANCHOR)
        assert st["new_versions"] == ["1.9.0"] and "1.9.0" in line


class TestFixtureBackend:
    async def test_relative_fixture_is_anchored_to_window_end(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        d = tmp_path / "error_ratio"
        d.mkdir()
        (d / "orders.json").write_text(
            json.dumps(
                {
                    "type": "series",
                    "rel": True,
                    "series": [{"labels": {}, "points": [[-60, 0.1], [0, 0.2], [-99999, 9]]}],
                }
            )
        )
        t = get_template("error_ratio")
        out = await FixtureBackend(tmp_path).fetch(
            t, "", {"service": "orders"}, END - timedelta(hours=1), END, 15
        )
        assert out["series"][0]["points"] == [[END.timestamp() - 60, 0.1], [END.timestamp(), 0.2]]

    async def test_missing_fixture_is_labelled_empty(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        out = await FixtureBackend(tmp_path).fetch(
            get_template("error_logs"), "", {"service": "x"}, END, END, 15
        )
        assert out["lines"] == [] and "no fixture" in out["note"]


def test_mitigated_fault_is_judged_on_its_worst_segment() -> None:
    from aegis.telemetry.summarise import series_stats

    # 30 min of steady baseline, 6 min of pool exhaustion, then 30 min of recovery below baseline.
    base = [[float(i * 15), 0.60 + 0.01 * (i % 3)] for i in range(120)]
    fault = [[float((120 + i) * 15), 1.0] for i in range(24)]
    recovery = [[float((144 + i) * 15), 0.30 + 0.01 * (i % 3)] for i in range(120)]
    st = series_stats(base + fault + recovery, anchor=120 * 15.0, worse_when="higher", unit="ratio")
    assert st["verdict"] == "degraded"
    assert st["peak_mean"] == 1.0
    assert st["recovered"] is True
    assert st["onset_ts"] == 120 * 15.0


def test_noise_alone_does_not_trip_the_worst_segment() -> None:
    import random

    from aegis.telemetry.summarise import series_stats

    rng = random.Random(7)
    pts = [[float(i * 15), 0.5 + rng.gauss(0, 0.02)] for i in range(240)]
    st = series_stats(pts, anchor=120 * 15.0, worse_when="higher", unit="ratio")
    assert st["verdict"] == "normal"
    assert "peak_mean" not in st


def test_quantised_pool_at_capacity_is_degraded_by_saturation() -> None:
    from aegis.telemetry.summarise import series_stats

    # Live pattern: a 5-slot pool idles at 40-80 % and, under a leak, sits at 100 % most of the time.
    base = [[float(t), [0.4, 0.6, 0.8, 0.6][t // 15 % 4]] for t in range(0, 1800, 15)]
    cur = [[float(t), 1.0 if t // 15 % 3 else 0.8] for t in range(1800, 2400, 15)]
    sat = series_stats(base + cur, 1800.0, "higher", "ratio", saturation=0.99)
    assert sat["verdict"] == "degraded" and sat["saturated_fraction"] > 0.6
    assert sat["baseline_saturated_fraction"] == 0.0
    healthy = series_stats(
        base + [[float(t), 0.6] for t in range(1800, 2400, 15)], 1800.0, "higher", "ratio", 0.99
    )
    assert healthy["verdict"] == "normal"


def test_onset_is_the_run_still_going_at_the_anchor_not_an_earlier_faults_tail() -> None:
    """Live INC-0023: a fault injected at 19:34:02 was reported with onset 19:28:51, the previous run's tail."""
    anchor = 200 * 15.0
    base = [[float(i * 15), 0.001] for i in range(180)]  # normal until anchor - 300 s
    old_tail = [[float((180 + i) * 15), 0.4] for i in range(6)]  # previous fault, then reset
    gap = [[float((186 + i) * 15), 0.001] for i in range(14)]  # normal right up to the anchor
    new = [[float((200 + i) * 15), 0.35] for i in range(40)]
    st = series_stats(base + old_tail + gap + new, anchor=anchor, worse_when="higher", unit="ratio")
    assert st["verdict"] == "degraded"
    assert st["onset_ts"] == anchor

    # A single fault that began before the anchor and never stopped keeps its true, earlier onset.
    continuous = base + [[float((180 + i) * 15), 0.4] for i in range(60)]
    st = series_stats(continuous, anchor=anchor, worse_when="higher", unit="ratio")
    assert st["onset_ts"] == 180 * 15.0
