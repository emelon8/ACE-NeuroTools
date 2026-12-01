"""UCLA TTL gaps are found relative to the recording's own frame rate.

Every TTL event (HIGH or LOW) marks one frame, so tests count events, not pulse pairs.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("caiman")

from aceneurotools.miniscope.ucla_data_manager import UCLADataManager
from aceneurotools.shared.exceptions import DataFormatError

EVENTS = 600
RATES = [10, 15, 20, 30, 60]


def frame_times(frame_rate):
    return 5 + np.arange(EVENTS) / frame_rate


def sync(times, metadata, **options):
    manager = object.__new__(UCLADataManager)
    manager.metadata = metadata
    manager.analysis_params = {}
    ephys = SimpleNamespace(get_sync_timestamps=lambda channel_name: np.array(times))
    return manager.sync_timestamps(ephys, "channel", **options)


@pytest.mark.parametrize("fix", [False, True])
@pytest.mark.parametrize("frame_rate", RATES)
def test_complete_recordings_are_unchanged(frame_rate, fix):
    times = frame_times(frame_rate)
    synced, low_confidence = sync(times, {"frameRate": frame_rate}, fix_TTL_gaps=fix)
    np.testing.assert_array_equal(synced, times)
    assert len(low_confidence) == 0


@pytest.mark.parametrize("lost", [1, 3])
@pytest.mark.parametrize("frame_rate", RATES)
def test_lost_events_in_the_middle_are_found_and_repaired(frame_rate, lost):
    times = frame_times(frame_rate)
    damaged = np.delete(times, range(300, 300 + lost))
    with pytest.raises(DataFormatError, match="Gaps were found"):
        sync(damaged, {"frameRate": frame_rate})
    synced, low_confidence = sync(damaged, {"frameRate": frame_rate}, fix_TTL_gaps=True)
    np.testing.assert_allclose(synced, times)
    np.testing.assert_array_equal(low_confidence, [[299, 300 + lost]])


@pytest.mark.parametrize("kept", [slice(1, None), slice(None, -1)], ids=["first", "last"])
@pytest.mark.parametrize("frame_rate", RATES)
def test_lost_events_at_the_start_or_end_are_not_detected(frame_rate, kept):
    """A known limit, described in the multimodal guide: there's no interval to measure."""
    times = frame_times(frame_rate)[kept]
    synced, low_confidence = sync(times, {"frameRate": frame_rate}, fix_TTL_gaps=True)
    np.testing.assert_array_equal(synced, times)
    assert len(low_confidence) == 0


@pytest.mark.parametrize("frame_rate", RATES)
def test_normal_timing_variation_is_not_a_gap_and_does_not_hide_one(frame_rate):
    # Real 30 fps recordings ran about 1% slow, and their intervals varied by up to 5%.
    period = 1.008 / frame_rate
    times = 5 + np.arange(EVENTS) * period + np.tile([0, 0.02], EVENTS // 2) * period
    synced, _ = sync(times, {"frameRate": frame_rate})
    np.testing.assert_array_equal(synced, times)
    for index in (300, 301):
        repaired, _ = sync(np.delete(times, index), {"frameRate": frame_rate}, fix_TTL_gaps=True)
        assert len(repaired) == EVENTS


def test_extra_events_between_long_intervals_are_not_filled():
    """From a real 30 fps recording: eight extra events, but no missing time."""
    burst = np.cumsum([1.722, 0.069, 0.076, 0.074, 0.077, 0.074, 0.083, 0.1, 1.751])
    frames = np.concatenate([np.arange(100), 99 + burst, 99 + burst[-1] + np.arange(1, 100)])
    times = frames * 0.0336
    synced, low_confidence = sync(times, {"frameRate": 30}, fix_TTL_gaps=True)
    np.testing.assert_array_equal(synced, times)
    assert len(low_confidence) == 0


@pytest.mark.parametrize("interval, is_gap", [(0.0649, False), (0.0651, True)])
def test_the_limit_at_30_fps_is_still_65_ms(interval, is_gap):
    times = np.cumsum([0, 1 / 30, interval, 1 / 30])
    synced, low_confidence = sync(times, {"frameRate": 30}, fix_TTL_gaps=True)
    assert len(low_confidence) == is_gap
    assert len(synced) == len(times) + is_gap


def test_a_threshold_in_seconds_still_overrides_the_limit():
    damaged = np.delete(frame_times(30), 300)
    synced, _ = sync(damaged, {"frameRate": 30}, threshold=0.1)
    np.testing.assert_array_equal(synced, damaged)
    with pytest.raises(DataFormatError, match="Gaps were found"):
        sync(damaged, {"frameRate": 30}, threshold=0.05)


@pytest.mark.parametrize("fix", [False, True])
@pytest.mark.parametrize("metadata", [None, {}, {"frameRate": 0}, {"frameRate": float("nan")}, {"frameRate": "fast"}])
def test_a_missing_or_invalid_frame_rate_stops(metadata, fix):
    with pytest.raises(DataFormatError, match="frameRate"):
        sync(frame_times(30), metadata, fix_TTL_gaps=fix)
