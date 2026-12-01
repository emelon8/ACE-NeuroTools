---
status: proposed
---

# Use each recording's own frame rate in study statistics

## Context

Line numbers in this section refer to base `b487331`.

`load_for_stats` and `load_for_stats_two_channels` create the calcium data
manager with `auto_import_data=False` (`multimodal/stats_loader.py:103-109` and
`232-238`). That skips `load_attributes`
(`calcium_imaging/calcium_imaging_data_manager.py:147-148`), the only place
that loads the recording metadata and sets `fr` (line 186). The loaders then
find no `fr` and use 30.0 (`stats_loader.py:110` and `239`). As a result:

- **Wrong windows and frequencies:** windows, filters and spectra all use 30 fps
  (for example, `slice_signal` in `multimodal/signal_utils.py`).
- **UCLA gap repair adds samples:** without `frameRate`, the reader assumes
  33.3 ms per frame (`miniscope/ucla_data_manager.py:164-167`). At 10 fps, each
  normal 100 ms interval is longer than the fixed 65 ms threshold and is treated
  as two missing pulses. The ephys signal then no longer matches the calcium
  signal.
- **ONIX frame times can be wrong:** `sync_timestamps` calls `_get_timestamps`
  without first loading `AcquisitionClockHz`, so it assumes 250 MHz
  (`miniscope/onix_miniscope_data_manager.py:88`). `_get_timestamps` also uses
  30 fps when it can't measure the rate (lines 102 and 104).

This was reproduced on the base code. The test used the real readers, 4-minute
synthetic recordings and replaced ephys loading. The ephys value was the time,
and the selected window was 1-2 minutes. The ONIX recordings had a 125 MHz clock.

| Recording | Frames | Ephys samples | Ephys window used (min) |
|---|---|---|---|
| UCLA 10 fps | 2,400 | 7,198 | 1.00-2.00, but the calcium signal has 2,400 samples |
| UCLA 20 fps | 4,800 | 4,800 | 1.50-3.00 |
| UCLA 30 fps | 7,200 | 7,200 | 1.00-2.00 (correct) |
| ONIX 10 fps | 2,400 | 2,400 | 1.50-2.00 (stops at the end of the shortened clock) |
| ONIX 20 fps | 4,800 | 4,800 | 0.75-1.50 |
| ONIX 30 fps | 7,200 | 7,200 | 0.50-1.00 |

With this change, all six have one ephys sample per frame and use 1.00-2.00.

## Proposed change

- Add `CalciumImagingDataManager.load_frame_rate()`. It loads the recording
  metadata without the movie, requires `frameRate` to be a positive, finite
  number, and sets `metadata` and `fr`.
- **UCLA:** also stop if the metadata files have different rates. The reader
  merges every `metaData*.json` in the folder, so a behavior camera's rate can
  replace the miniscope's. Without this check, a 30 fps miniscope saved with a
  20 fps camera could change from right (by luck) to wrong.
- **ONIX:** load the clock speed before the frame times, then measure the rate.
  Stop if the clock speed is missing or the frame times can't give a rate. Keep
  the frame times for `sync_timestamps`.
- Both statistics loaders call this method before loading ephys. Errors become
  `PipelineExecutionError`, with the reason in the message.

## Compatibility

- **Numerical results change** for coherence and scatter when a recording's
  `frameRate` (UCLA) or measured rate (ONIX) isn't 30 fps, or its ONIX clock
  isn't 250 MHz. Even a small difference, such as a measured 29.97 fps, can
  change results slightly. Results don't change for a UCLA recording whose
  metadata says exactly 30 fps.
- Calcium, ephys and multimodal pipeline results don't change. They don't call
  `load_frame_rate()`, and `load_attributes` and `_get_timestamps` are unchanged.
  The only shared reader code that changes records the UCLA rates it finds.
- Mean-fluorescence files don't use the frame rate, so this change alone
  doesn't require making them again.
- **Some runs that used to finish will now skip experiments.** This happens when
  the rate is missing or invalid, UCLA metadata files have different rates, or
  an ONIX clock speed is missing. The statistics pipeline already records these
  errors as skipped experiments and continues. Direct Python calls to the loaders
  raise the error. There are no new options.
- At lower frame rates, a frequency band that reaches half the frame rate or
  more can now fail. For example, 4-8 Hz isn't possible at 10 fps. It used to
  run because the code assumed 30 fps.
- Custom readers must return `frameRate` from `_get_miniscope_metadata` or
  override `load_frame_rate()`. Otherwise, statistics stop with an error instead
  of using 30 fps.

## Alternatives

- **Keep 30 fps as a fallback and show a warning.** Rejected because results
  could still be wrong, and the warning is easy to miss.
- **Call `load_attributes`.** Rejected because it loads the whole movie, needs
  files that statistics don't use, and can still use ONIX's 30 fps fallback.
- **Choose the miniscope's metadata file automatically.** That affects every
  pipeline and needs its own decision. Until then, stop if the rates differ.
- **Allow the 250 MHz ONIX clock when the clock speed is missing.** Rejected
  because the measured frame rate depends on it.
- **Calculate the UCLA rate from TTL times.** Not included because missing pulses
  affect it, and it would need a separate rule.

## Risks

- A wrong `frameRate` in the metadata will now be used. This change doesn't
  compare it with the TTL times.
- Two cameras with the same rate aren't detected. Other problems from mixing
  their files, including movie selection, aren't fixed.
- The 65 ms gap threshold doesn't change. Above about 30.8 fps, one lost pulse
  can still be missed. Below about 15.4 fps, normal intervals still count as
  gaps. With the right rate, gap repair adds no extra samples for them, but it
  still lists them as low-confidence periods. The statistics loaders don't use
  that list.
- ONIX and Neuralynx clocks may not match. This change doesn't check that.
- All tests use synthetic recordings. The lab checks real recordings separately,
  as `AGENTS.md` describes.

## Tests

`tests/test_stats_frame_rate.py` uses the real readers with both loaders, unless
noted:

- UCLA and ONIX at 10, 20 and 30 fps, with a 125 MHz ONIX clock: frame rate,
  sample count and window times, without loading the movie. The two-channel
  tests also check the frequency of a 2 Hz signal.
- One lost UCLA pulse at 20 fps adds exactly one sample.
- Missing or invalid UCLA rates, missing metadata, different camera rates,
  missing ONIX clock speeds and unusable ONIX frame times all stop before ephys
  is loaded. The error includes the reason, step, experiment and what to do next.
- UCLA metadata files with the same rate, including text such as `20FPS`, are
  accepted (one-channel loader).
- Both readers work when their metadata starts empty (called directly, without
  the loaders).

`tests/test_backend_downsampling.py`: the stand-in data manager now provides
`load_frame_rate`.

## Verification

The patch below is the full `src/` and `tests/` change against base `b487331`.
The guide and changelog changes are in the PR, along with the test and docs results. This ADR stays `proposed` until a maintainer
approves it.

## Diff

```diff
diff --git a/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py b/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
index 3330f26..14eced5 100644
--- a/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
+++ b/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
@@ -10,6 +10,7 @@ from caiman.base.movies import movie
 
 import aceneurotools.shared.file_downloader as file_downloader
 from aceneurotools.shared.calcium_imaging_names import alias_attribute
+from aceneurotools.shared.exceptions import DataFormatError
 from aceneurotools.shared.experiment_data_manager import ExperimentDataManager
 from aceneurotools.shared.path_finder import PathFinder
 
@@ -185,6 +186,32 @@ class CalciumImagingDataManager(ExperimentDataManager, ABC):
         self.miniscope_events = self._get_miniscope_events()
         self.fr = float(self.metadata['frameRate']) if self.metadata else 30.0
 
+    def load_frame_rate(self) -> float:
+        """Read the recording's metadata and frame rate without loading the movie.
+
+        Updates ``metadata`` and ``fr``. Unlike ``load_attributes``, this never
+        assumes a frame rate. Readers whose metadata doesn't include
+        ``frameRate`` must override this method.
+
+        Returns:
+            Frame rate in Hz.
+
+        Raises:
+            DataFormatError: ``frameRate`` is missing or isn't a positive number.
+        """
+        if self.metadata is None:
+            self.metadata = {}
+        self.metadata.update(self._get_miniscope_metadata())
+        value: Any = self.metadata.get('frameRate')
+        try:
+            frame_rate = float(value)
+        except (TypeError, ValueError):
+            frame_rate = float('nan')
+        if isinstance(value, bool) or not np.isfinite(frame_rate) or frame_rate <= 0:
+            raise DataFormatError(f"frameRate is missing or isn't a positive number: {value!r}")
+        self.fr = frame_rate
+        return frame_rate
+
     @abstractmethod
     def sync_timestamps(
         self,
diff --git a/src/aceneurotools/miniscope/onix_miniscope_data_manager.py b/src/aceneurotools/miniscope/onix_miniscope_data_manager.py
index f7b9a52..a3e54b1 100644
--- a/src/aceneurotools/miniscope/onix_miniscope_data_manager.py
+++ b/src/aceneurotools/miniscope/onix_miniscope_data_manager.py
@@ -8,6 +8,7 @@ from typing import Any
 import numpy as np
 
 from aceneurotools.calcium_imaging.calcium_imaging_data_manager import CalciumImagingDataManager
+from aceneurotools.shared.exceptions import DataFormatError
 from aceneurotools.shared.path_finder import PathFinder
 
 
@@ -105,6 +106,27 @@ class OnixMiniscopeDataManager(CalciumImagingDataManager):
 
         return time_stamps, frame_numbers
 
+    def load_frame_rate(self) -> float:
+        """Measure the frame rate from the recording's own clock, without loading the movie.
+
+        Also sets ``time_stamps`` and ``frame_numbers``. Raises
+        ``DataFormatError`` if the clock speed is missing or the frame times
+        can't give a rate, instead of using the 250 MHz and 30 fps fallbacks in
+        ``_get_timestamps``.
+        """
+        if self.metadata is None:
+            self.metadata = {}
+        self.metadata.update(self._get_miniscope_metadata())
+        if not self.metadata.get('AcquisitionClockHz', 0) > 0:
+            raise DataFormatError("the acquisition clock speed is missing or invalid in start-time_*_miniscope.csv")
+        time_stamps, frame_numbers = self._get_timestamps()
+        if len(time_stamps) < 2 or not np.mean(np.diff(time_stamps)) > 0:
+            raise DataFormatError("can't measure a frame rate from the recording's frame times")
+        self.time_stamps = time_stamps
+        self.frame_numbers = np.array(frame_numbers)
+        self.fr = float(self.metadata['frameRate'])
+        return self.fr
+
     def _get_miniscope_events(self) -> dict[str, list[str] | np.ndarray]:
         """
         Import events, e.g. from port-status_*_miniscope.csv if necessary.
diff --git a/src/aceneurotools/miniscope/ucla_data_manager.py b/src/aceneurotools/miniscope/ucla_data_manager.py
index cec48c0..b53ff32 100644
--- a/src/aceneurotools/miniscope/ucla_data_manager.py
+++ b/src/aceneurotools/miniscope/ucla_data_manager.py
@@ -31,6 +31,7 @@ class UCLADataManager(CalciumImagingDataManager):
         """
         Imports miniscope metadata from a JSON file or multiple located at the paths returned by self._find_metadata_paths().
         """
+        self._frame_rates_found: set[float] = set()
         metadata_raw = self._find_metadata_paths()
         metadata_paths: list[str]
         if isinstance(metadata_raw, list):
@@ -65,8 +66,22 @@ class UCLADataManager(CalciumImagingDataManager):
                             metadata['frameRate'] = float(cleaned_value)
                         except ValueError:
                             raise ValueError(f"Unable to convert frameRate value '{value}' to float.")
+                self._frame_rates_found.add(metadata['frameRate'])
         return metadata
 
+    def load_frame_rate(self) -> float:
+        """Read the frame rate, and stop if the metadata files disagree.
+
+        Another camera's ``metaData.json`` in the same folder can replace the
+        miniscope's frame rate, so different rates raise ``DataFormatError``.
+        """
+        frame_rate = super().load_frame_rate()
+        if len(self._frame_rates_found) > 1:
+            raise DataFormatError(
+                f"metadata files have different frameRate values: {sorted(self._frame_rates_found)}"
+            )
+        return frame_rate
+
     def _get_timestamps(self) -> tuple[np.ndarray, list[int]]:
         """Load frame timestamps and numbers from CSV file."""
         file_path_raw = self._find_timestamps_path()
diff --git a/src/aceneurotools/multimodal/stats_loader.py b/src/aceneurotools/multimodal/stats_loader.py
index 4748926..5d01c54 100644
--- a/src/aceneurotools/multimodal/stats_loader.py
+++ b/src/aceneurotools/multimodal/stats_loader.py
@@ -7,8 +7,8 @@ detection.  It performs only the operations required to produce two
 time-aligned signals at the miniscope frame rate:
 
 1. Build a :class:`~aceneurotools.calcium_imaging.calcium_imaging_data_manager.CalciumImagingDataManager`
-   with ``auto_import_data=False`` to read frame-rate metadata and TTL events
-   without loading any movie files.
+   with ``auto_import_data=False``, then read the recording's frame rate
+   without loading any movie files. A missing or invalid rate is an error.
 2. Run :class:`~aceneurotools.pipelines.ephys.EphysPipeline` in silent mode to
    load and filter one (or two) ephys channels.
 3. Synchronise timestamps via
@@ -90,7 +90,8 @@ def load_for_stats(
 
     Raises:
         :class:`~aceneurotools.shared.exceptions.PipelineExecutionError` on any
-        loading or synchronisation failure.
+        loading or synchronisation failure, including a missing or invalid
+        frame rate.
     """
     if freq_range is None:
         freq_range = [0.5, 4.0]
@@ -107,7 +108,6 @@ def load_for_stats(
             auto_import_data=False,
             filenames=[],
         )
-        fr: float = float(miniscope_dm.fr) if hasattr(miniscope_dm, "fr") and miniscope_dm.fr else 30.0
     except Exception as exc:
         raise PipelineExecutionError(
             f"Failed to create CalciumImagingDataManager for line {line_num}.",
@@ -116,6 +116,7 @@ def load_for_stats(
             project_path=project_path,
             hint="Ensure the miniscope metadata files exist in the data directory.",
         ) from exc
+    fr = _load_frame_rate(miniscope_dm, line_num, project_path, "stats_loader_frame_rate")
 
     # 2. Load ephys via the ephys-layer loader (no pipelines/ import needed)
     try:
@@ -220,6 +221,11 @@ def load_for_stats_two_channels(
     Returns:
         ``(ch1, ch2, miniscope_dm, fr)`` — both channel signals are
         downsampled to the miniscope frame rate using the same TTL indices.
+
+    Raises:
+        :class:`~aceneurotools.shared.exceptions.PipelineExecutionError` on any
+        loading or synchronisation failure, including a missing or invalid
+        frame rate.
     """
     if freq_range is None:
         freq_range = [0.5, 4.0]
@@ -236,7 +242,6 @@ def load_for_stats_two_channels(
             auto_import_data=False,
             filenames=[],
         )
-        fr = float(miniscope_dm.fr) if hasattr(miniscope_dm, "fr") and miniscope_dm.fr else 30.0
     except Exception as exc:
         raise PipelineExecutionError(
             f"Failed to create CalciumImagingDataManager for line {line_num}.",
@@ -245,6 +250,7 @@ def load_for_stats_two_channels(
             project_path=project_path,
             hint="Ensure the miniscope metadata files exist in the data directory.",
         ) from exc
+    fr = _load_frame_rate(miniscope_dm, line_num, project_path, "stats_loader_two_ch_frame_rate")
 
     # Load both channels from the recording block in a single disk read.
     try:
@@ -363,6 +369,29 @@ def load_calcium_signal(
     return signal
 
 
+def _load_frame_rate(
+    miniscope_dm: CalciumImagingDataManager,
+    line_num: int,
+    project_path: Path,
+    stage: str,
+) -> float:
+    """Return the recording's own frame rate, or stop before ephys is loaded."""
+    try:
+        return miniscope_dm.load_frame_rate()
+    except Exception as exc:
+        raise PipelineExecutionError(
+            f"Could not read the frame rate for line {line_num}: {exc}",
+            stage=stage,
+            line_num=line_num,
+            project_path=project_path,
+            hint=(
+                "Check the frame rate in the recording's metadata (UCLA) or its clock files (ONIX). "
+                "If another camera's files are in the folder, set 'calcium imaging directory' "
+                "to the miniscope's own folder."
+            ),
+        ) from exc
+
+
 def _downsample_channels(channels: list[Channel], indices: np.ndarray, fr: float) -> None:
     """Stage aligned fields for all channels before changing any channel."""
     reference_clock = channels[0].time_vector
diff --git a/tests/test_backend_downsampling.py b/tests/test_backend_downsampling.py
index bfe2a88..e89523a 100644
--- a/tests/test_backend_downsampling.py
+++ b/tests/test_backend_downsampling.py
@@ -44,7 +44,7 @@ def test_invalid_paired_fields_do_not_partially_modify_channels(bad_field):
 @pytest.mark.parametrize('paired', [False, True])
 def test_public_loaders_use_shared_downsampling(monkeypatch, tmp_path, paired):
     selected = channels()
-    monkeypatch.setattr(loader.CalciumImagingDataManager, 'create', lambda **kw: SimpleNamespace(fr=2))
+    monkeypatch.setattr(loader.CalciumImagingDataManager, 'create', lambda **kw: SimpleNamespace(load_frame_rate=lambda: 2))
     monkeypatch.setattr(loader, 'load_ephys_for_analysis', lambda **kw: SimpleNamespace(get_channel=lambda name: selected[name == 'two']))
     monkeypatch.setattr(loader, 'sync_neuralynx_miniscope_timestamps', lambda ch, dm, ep, **kw: (np.array([100, 100.5, 101]), [], ch, dm))
     monkeypatch.setattr(loader, 'find_ephys_idx_of_TTL_events', lambda *args, **kw: (np.array([0, 5, 10]), None))
diff --git a/tests/test_stats_frame_rate.py b/tests/test_stats_frame_rate.py
new file mode 100644
index 0000000..23f8e9b
--- /dev/null
+++ b/tests/test_stats_frame_rate.py
@@ -0,0 +1,204 @@
+"""Statistics loaders use the recording's own frame rate, never an assumed one.
+
+The real UCLA and ONIX readers run on small synthetic recordings. Only the
+electrophysiology files are replaced: the first channel's value is the time in
+seconds, so a sliced window shows which part of the recording was used.
+"""
+
+from __future__ import annotations
+
+import json
+from types import SimpleNamespace
+
+import numpy as np
+import pytest
+
+pytest.importorskip("caiman")
+
+from aceneurotools.ephys.channel import Channel
+from aceneurotools.multimodal import stats_loader as loader
+from aceneurotools.multimodal.signal_utils import slice_signal
+from aceneurotools.shared.exceptions import DataFormatError, PipelineExecutionError
+
+LINE = 1
+MINUTES = 4
+EPHYS_RATE = 1000
+SINE_HZ = 2.0
+ONIX_CLOCK_HZ = 125_000_000
+
+
+def make_project(tmp_path):
+    recording = tmp_path / "raw"
+    recording.mkdir()
+    (tmp_path / "experiments.csv").write_text(
+        "line number,id,date (YYMMDD),calcium imaging directory,ephys directory\n"
+        f"{LINE},Test subject,261201,raw,\n"
+    )
+    (tmp_path / "analysis_parameters.csv").write_text(f"line number,crop\n{LINE},\n")
+    return recording
+
+
+def write_ucla(recording, metadata):
+    recording.mkdir(exist_ok=True)
+    (recording / "metaData.json").write_text(json.dumps(metadata))
+
+
+def write_onix(recording, ticks):
+    (recording / "start-time_0_miniscope.csv").write_text(f"2026-12-01T00:00:00,{ONIX_CLOCK_HZ},0,0\n")
+    np.asarray(ticks, dtype=np.uint64).tofile(recording / "ucla-miniscope-v4-clock_0.raw")
+
+
+def frame_times(fps):
+    return np.arange(MINUTES * 60 * fps) / fps
+
+
+@pytest.fixture
+def ephys(monkeypatch):
+    """Replace ephys loading; returns the state so tests can set pulses and see calls."""
+    time = np.arange(MINUTES * 60 * EPHYS_RATE) / EPHYS_RATE
+    state = SimpleNamespace(pulses=np.empty(0), calls=0)
+    signals = {"time": time, "sine": np.sin(2 * np.pi * SINE_HZ * time)}
+    channels = {
+        name: Channel(name, values.copy(), EPHYS_RATE, time.copy(), {"labels": np.array([]), "timestamps": np.array([])})
+        for name, values in signals.items()
+    }
+
+    def load(**kwargs):
+        state.calls += 1
+        return SimpleNamespace(get_channel=channels.__getitem__, get_sync_timestamps=lambda name: state.pulses.copy())
+
+    monkeypatch.setattr(loader, "load_ephys_for_analysis", load)
+    return state
+
+
+def load(tmp_path, paired):
+    """Return ({channel name: channel}, data manager, frame rate) from either loader."""
+    if paired:
+        one, two, manager, fr = loader.load_for_stats_two_channels(
+            LINE, tmp_path, tmp_path, channel_name_1="time", channel_name_2="sine"
+        )
+        return {"time": one, "sine": two}, manager, fr
+    one, manager, fr = loader.load_for_stats(LINE, tmp_path, tmp_path, channel_name="time")
+    return {"time": one}, manager, fr
+
+
+def check_alignment(channels, fr, fps):
+    assert fr == pytest.approx(fps)
+    for channel in channels.values():
+        assert channel.sampling_rate == pytest.approx(fps)
+        assert len(channel.signal) == len(channel.time_vector) == MINUTES * 60 * fps
+    control, treatment = slice_signal(channels["time"].signal, {LINE: [[1, 2], [2, 3]]}, LINE, fr)
+    for window, start in ((control, 60), (treatment, 120)):
+        assert window[0] == pytest.approx(start, abs=1 / fps)
+        assert window[-1] == pytest.approx(start + 60 - 1 / fps, abs=1 / fps)
+    if "sine" in channels:
+        signal = channels["sine"].signal
+        power = np.abs(np.fft.rfft(signal))
+        assert np.fft.rfftfreq(len(signal), 1 / fr)[power.argmax()] == pytest.approx(SINE_HZ, abs=0.01)
+
+
+@pytest.mark.parametrize("paired", [False, True])
+@pytest.mark.parametrize("fps", [10, 20, 30])
+def test_ucla_windows_and_frequencies_use_the_recorded_rate(tmp_path, ephys, fps, paired):
+    write_ucla(make_project(tmp_path), {"frameRate": fps})
+    ephys.pulses = frame_times(fps)
+    channels, manager, fr = load(tmp_path, paired)
+    check_alignment(channels, fr, fps)
+    assert manager.fr == fr
+    assert not hasattr(manager, "movie")
+
+
+@pytest.mark.parametrize("paired", [False, True])
+@pytest.mark.parametrize("fps", [10, 20, 30])
+def test_onix_windows_use_the_recorded_clock_and_rate(tmp_path, ephys, fps, paired):
+    ticks = np.arange(MINUTES * 60 * fps, dtype=np.uint64) * (ONIX_CLOCK_HZ // fps)
+    write_onix(make_project(tmp_path), ticks)
+    channels, manager, fr = load(tmp_path, paired)
+    check_alignment(channels, fr, fps)
+    assert manager.fr == fr
+    assert not hasattr(manager, "movie")
+
+
+@pytest.mark.parametrize("paired", [False, True])
+def test_one_lost_pulse_is_repaired_at_the_recorded_rate(tmp_path, ephys, paired):
+    write_ucla(make_project(tmp_path), {"frameRate": 20})
+    ephys.pulses = np.delete(frame_times(20), 500)
+    channels, _, fr = load(tmp_path, paired)
+    check_alignment(channels, fr, 20)
+
+
+def check_rejected(tmp_path, ephys, paired, reason):
+    ephys.pulses = frame_times(30)
+    with pytest.raises(PipelineExecutionError, match=reason) as caught:
+        load(tmp_path, paired)
+    assert caught.value.context.stage.endswith("frame_rate")
+    assert caught.value.context.line_num == LINE
+    assert caught.value.context.hint
+    assert ephys.calls == 0
+
+
+@pytest.mark.parametrize("paired", [False, True])
+@pytest.mark.parametrize(
+    "metadata",
+    [{}, {"frameRate": None}, {"frameRate": ""}, {"frameRate": "fast"}, {"frameRate": 0}, {"frameRate": -20},
+     {"frameRate": float("nan")}, {"frameRate": float("inf")}, {"frameRate": True}, {"frameRate": [20]}],
+)
+def test_ucla_missing_or_invalid_rate_stops_before_ephys(tmp_path, ephys, metadata, paired):
+    write_ucla(make_project(tmp_path), metadata)
+    check_rejected(tmp_path, ephys, paired, "Could not read the frame rate for line 1: .+")
+
+
+@pytest.mark.parametrize("paired", [False, True])
+def test_ucla_timestamps_without_metadata_stop_before_ephys(tmp_path, ephys, paired):
+    (make_project(tmp_path) / "timeStamps.csv").write_text("Frame Number,Time Stamp (ms),Buffer Index\n0,0,0\n")
+    check_rejected(tmp_path, ephys, paired, "metadata file")
+
+
+@pytest.mark.parametrize("paired", [False, True])
+def test_ucla_cameras_with_different_rates_stop_before_ephys(tmp_path, ephys, paired):
+    recording = make_project(tmp_path)
+    write_ucla(recording / "Miniscope", {"frameRate": "30FPS"})
+    write_ucla(recording / "BehavCam", {"frameRate": 20})
+    check_rejected(tmp_path, ephys, paired, "different frameRate")
+
+
+def test_ucla_metadata_files_that_agree_are_accepted(tmp_path, ephys):
+    recording = make_project(tmp_path)
+    write_ucla(recording, {"animalName": "Test subject"})
+    write_ucla(recording / "Miniscope", {"frameRate": "20FPS"})
+    write_ucla(recording / "BehavCam", {"frameRate": 20})
+    ephys.pulses = frame_times(20)
+    channels, _, fr = load(tmp_path, False)
+    check_alignment(channels, fr, 20)
+
+
+@pytest.mark.parametrize("paired", [False, True])
+@pytest.mark.parametrize("ticks", [[], [5], [5, 5, 5], [9, 5, 1]])
+def test_onix_rate_that_cannot_be_measured_stops_before_ephys(tmp_path, ephys, ticks, paired):
+    write_onix(make_project(tmp_path), ticks)
+    check_rejected(tmp_path, ephys, paired, "frame times")
+
+
+@pytest.mark.parametrize("paired", [False, True])
+@pytest.mark.parametrize("clock", ["", "0", "unknown"])
+def test_onix_missing_clock_speed_stops_before_ephys(tmp_path, ephys, clock, paired):
+    recording = make_project(tmp_path)
+    write_onix(recording, np.arange(100) * (ONIX_CLOCK_HZ // 30))
+    (recording / "start-time_0_miniscope.csv").write_text(f"2026-12-01T00:00:00,{clock},0,0\n")
+    check_rejected(tmp_path, ephys, paired, "clock speed")
+
+
+def test_readers_start_with_empty_metadata(tmp_path, monkeypatch):
+    from aceneurotools.miniscope.onix_miniscope_data_manager import OnixMiniscopeDataManager
+    from aceneurotools.miniscope.ucla_data_manager import UCLADataManager
+
+    write_ucla(tmp_path, {"frameRate": 20})
+    ucla = object.__new__(UCLADataManager)
+    ucla.metadata = None
+    monkeypatch.setattr(ucla, "_find_metadata_paths", lambda: [str(tmp_path / "metaData.json")], raising=False)
+    assert ucla.load_frame_rate() == ucla.metadata["frameRate"] == 20
+
+    onix = object.__new__(OnixMiniscopeDataManager)
+    onix.metadata = None
+    with pytest.raises(DataFormatError, match="clock speed"):
+        onix.load_frame_rate()
```
