import pytest

from app.market import DEMO_DATE, demo, intraday


def test_daily_and_replay_fixtures():
    history, replay = demo()
    assert len(history) >= 40
    for stock, bars in history.items():
        assert len(bars) == 600
        assert len(replay[stock]) == 75
        assert bars[-1]["time"] < DEMO_DATE
        assert replay[stock][0]["time"] == f"{DEMO_DATE}T09:20"
        assert replay[stock][-1]["time"] == f"{DEMO_DATE}T15:30"
        for stream in [bars, replay[stock]]:
            stamps = [b["time"] for b in stream]
            assert sorted(set(stamps)) == stamps
            for b in stream:
                assert b["volume"] > 0
                assert 0 < b["low"] <= min(b["open"], b["close"])
                assert max(b["open"], b["close"]) <= b["high"]


@pytest.mark.parametrize("index", [0, 100, 265, 499, 599])
def test_synthetic_intraday_rolls_up_and_is_prefix_invariant(index):
    history, _ = demo()
    bars = history["RELIANCE"]
    expected = bars[index]
    stream = intraday(bars, index, "RELIANCE")
    assert stream == intraday(bars[: index + 1], index, "RELIANCE")
    assert stream[0]["open"] == expected["open"]
    assert max(b["high"] for b in stream) == expected["high"]
    assert min(b["low"] for b in stream) == expected["low"]
    assert stream[-1]["close"] == expected["close"]
    assert sum(b["volume"] for b in stream) == expected["volume"]


def test_rvol_uses_prior_same_time_samples():
    history, replay = demo()
    bars = history["INFY"]
    previous = [intraday(bars, i, "INFY") for i in range(len(bars) - 20, len(bars))]
    for current in replay["INFY"]:
        matched = [
            b["volume"]
            for day in previous
            for b in day
            if b["time"][11:] == current["time"][11:]
        ]
        assert current["rvol"] == round(
            current["volume"] * len(matched) / sum(matched), 3
        )
