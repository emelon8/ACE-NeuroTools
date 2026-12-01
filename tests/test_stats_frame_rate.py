"""Statistics loaders use the recording's own frame rate, never an assumed one.

The real UCLA and ONIX readers run on small synthetic recordings. Only the
electrophysiology files are replaced: the first channel's value is the time in
seconds, so a sliced window shows which part of the recording was used.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("caiman")

from aceneurotools.ephys.channel import Channel
from aceneurotools.multimodal import stats_loader as loader
from aceneurotools.multimodal.signal_utils import slice_signal
from aceneurotools.shared.exceptions import DataFormatError, PipelineExecutionError

LINE = 1
MINUTES = 4
EPHYS_RATE = 1000
SINE_HZ = 2.0
ONIX_CLOCK_HZ = 125_000_000


def make_project(tmp_path):
    recording = tmp_path / "raw"
    recording.mkdir()
    (tmp_path / "experiments.csv").write_text(
        "line number,id,date (YYMMDD),calcium imaging directory,ephys directory\n"
        f"{LINE},Test subject,261201,raw,\n"
    )
    (tmp_path / "analysis_parameters.csv").write_text(f"line number,crop\n{LINE},\n")
    return recording


def write_ucla(recording, metadata):
    recording.mkdir(exist_ok=True)
    (recording / "metaData.json").write_text(json.dumps(metadata))


def write_onix(recording, ticks):
    (recording / "start-time_0_miniscope.csv").write_text(f"2026-12-01T00:00:00,{ONIX_CLOCK_HZ},0,0\n")
    np.asarray(ticks, dtype=np.uint64).tofile(recording / "ucla-miniscope-v4-clock_0.raw")


def frame_times(fps):
    return np.arange(MINUTES * 60 * fps) / fps


@pytest.fixture
def ephys(monkeypatch):
    """Replace ephys loading; returns the state so tests can set pulses and see calls."""
    time = np.arange(MINUTES * 60 * EPHYS_RATE) / EPHYS_RATE
    state = SimpleNamespace(pulses=np.empty(0), calls=0)
    signals = {"time": time, "sine": np.sin(2 * np.pi * SINE_HZ * time)}
    channels = {
        name: Channel(name, values.copy(), EPHYS_RATE, time.copy(), {"labels": np.array([]), "timestamps": np.array([])})
        for name, values in signals.items()
    }

    def load(**kwargs):
        state.calls += 1
        return SimpleNamespace(get_channel=channels.__getitem__, get_sync_timestamps=lambda name: state.pulses.copy())

    monkeypatch.setattr(loader, "load_ephys_for_analysis", load)
    return state


def load(tmp_path, paired):
    """Return ({channel name: channel}, data manager, frame rate) from either loader."""
    if paired:
        one, two, manager, fr = loader.load_for_stats_two_channels(
            LINE, tmp_path, tmp_path, channel_name_1="time", channel_name_2="sine"
        )
        return {"time": one, "sine": two}, manager, fr
    one, manager, fr = loader.load_for_stats(LINE, tmp_path, tmp_path, channel_name="time")
    return {"time": one}, manager, fr


def check_alignment(channels, fr, fps):
    assert fr == pytest.approx(fps)
    for channel in channels.values():
        assert channel.sampling_rate == pytest.approx(fps)
        assert len(channel.signal) == len(channel.time_vector) == MINUTES * 60 * fps
    control, treatment = slice_signal(channels["time"].signal, {LINE: [[1, 2], [2, 3]]}, LINE, fr)
    for window, start in ((control, 60), (treatment, 120)):
        assert window[0] == pytest.approx(start, abs=1 / fps)
        assert window[-1] == pytest.approx(start + 60 - 1 / fps, abs=1 / fps)
    if "sine" in channels:
        signal = channels["sine"].signal
        power = np.abs(np.fft.rfft(signal))
        assert np.fft.rfftfreq(len(signal), 1 / fr)[power.argmax()] == pytest.approx(SINE_HZ, abs=0.01)


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("fps", [10, 20, 30])
def test_ucla_windows_and_frequencies_use_the_recorded_rate(tmp_path, ephys, fps, paired):
    write_ucla(make_project(tmp_path), {"frameRate": fps})
    ephys.pulses = frame_times(fps)
    channels, manager, fr = load(tmp_path, paired)
    check_alignment(channels, fr, fps)
    assert manager.fr == fr
    assert not hasattr(manager, "movie")


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("fps", [10, 20, 30])
def test_onix_windows_use_the_recorded_clock_and_rate(tmp_path, ephys, fps, paired):
    ticks = np.arange(MINUTES * 60 * fps, dtype=np.uint64) * (ONIX_CLOCK_HZ // fps)
    write_onix(make_project(tmp_path), ticks)
    channels, manager, fr = load(tmp_path, paired)
    check_alignment(channels, fr, fps)
    assert manager.fr == fr
    assert not hasattr(manager, "movie")


@pytest.mark.parametrize("paired", [False, True])
def test_one_lost_pulse_is_repaired_at_the_recorded_rate(tmp_path, ephys, paired):
    write_ucla(make_project(tmp_path), {"frameRate": 20})
    ephys.pulses = np.delete(frame_times(20), 500)
    channels, _, fr = load(tmp_path, paired)
    check_alignment(channels, fr, 20)


def check_rejected(tmp_path, ephys, paired, reason):
    ephys.pulses = frame_times(30)
    with pytest.raises(PipelineExecutionError, match=reason) as caught:
        load(tmp_path, paired)
    assert caught.value.context.stage.endswith("frame_rate")
    assert caught.value.context.line_num == LINE
    assert caught.value.context.hint
    assert ephys.calls == 0


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize(
    "metadata",
    [{}, {"frameRate": None}, {"frameRate": ""}, {"frameRate": "fast"}, {"frameRate": 0}, {"frameRate": -20},
     {"frameRate": float("nan")}, {"frameRate": float("inf")}, {"frameRate": True}, {"frameRate": [20]}],
)
def test_ucla_missing_or_invalid_rate_stops_before_ephys(tmp_path, ephys, metadata, paired):
    write_ucla(make_project(tmp_path), metadata)
    check_rejected(tmp_path, ephys, paired, "Could not read the frame rate for line 1: .+")


@pytest.mark.parametrize("paired", [False, True])
def test_ucla_timestamps_without_metadata_stop_before_ephys(tmp_path, ephys, paired):
    (make_project(tmp_path) / "timeStamps.csv").write_text("Frame Number,Time Stamp (ms),Buffer Index\n0,0,0\n")
    check_rejected(tmp_path, ephys, paired, "metadata file")


@pytest.mark.parametrize("paired", [False, True])
def test_ucla_cameras_with_different_rates_stop_before_ephys(tmp_path, ephys, paired):
    recording = make_project(tmp_path)
    write_ucla(recording / "Miniscope", {"frameRate": "30FPS"})
    write_ucla(recording / "BehavCam", {"frameRate": 20})
    check_rejected(tmp_path, ephys, paired, "different frameRate")


def test_ucla_metadata_files_that_agree_are_accepted(tmp_path, ephys):
    recording = make_project(tmp_path)
    write_ucla(recording, {"animalName": "Test subject"})
    write_ucla(recording / "Miniscope", {"frameRate": "20FPS"})
    write_ucla(recording / "BehavCam", {"frameRate": 20})
    ephys.pulses = frame_times(20)
    channels, _, fr = load(tmp_path, False)
    check_alignment(channels, fr, 20)


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("ticks", [[], [5], [5, 5, 5], [9, 5, 1]])
def test_onix_rate_that_cannot_be_measured_stops_before_ephys(tmp_path, ephys, ticks, paired):
    write_onix(make_project(tmp_path), ticks)
    check_rejected(tmp_path, ephys, paired, "frame times")


@pytest.mark.parametrize("paired", [False, True])
@pytest.mark.parametrize("clock", ["", "0", "unknown"])
def test_onix_missing_clock_speed_stops_before_ephys(tmp_path, ephys, clock, paired):
    recording = make_project(tmp_path)
    write_onix(recording, np.arange(100) * (ONIX_CLOCK_HZ // 30))
    (recording / "start-time_0_miniscope.csv").write_text(f"2026-12-01T00:00:00,{clock},0,0\n")
    check_rejected(tmp_path, ephys, paired, "clock speed")


def test_readers_start_with_empty_metadata(tmp_path, monkeypatch):
    from aceneurotools.miniscope.onix_miniscope_data_manager import OnixMiniscopeDataManager
    from aceneurotools.miniscope.ucla_data_manager import UCLADataManager

    write_ucla(tmp_path, {"frameRate": 20})
    ucla = object.__new__(UCLADataManager)
    ucla.metadata = None
    monkeypatch.setattr(ucla, "_find_metadata_paths", lambda: [str(tmp_path / "metaData.json")], raising=False)
    assert ucla.load_frame_rate() == ucla.metadata["frameRate"] == 20

    onix = object.__new__(OnixMiniscopeDataManager)
    onix.metadata = None
    with pytest.raises(DataFormatError, match="clock speed"):
        onix.load_frame_rate()
