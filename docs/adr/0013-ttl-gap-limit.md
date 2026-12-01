---
status: proposed
---

# Find missing TTL events at any frame rate

## Context

Line numbers in this section refer to base `7e0e4ae`.

`UCLADataManager.sync_timestamps` treats more than 65 ms between TTL events as a
gap, whatever the frame rate (`miniscope/ucla_data_manager.py:162` and `169`).
Each HIGH or LOW event marks one frame. With evenly spaced synthetic events:

| Frame rate | 65 ms in frames | Complete recording, gap repair off | One event lost in the middle |
|---|---|---|---|
| 10 fps | 0.65 | Stops | Stops, but so does a complete recording |
| 15 fps | 0.98 | Stops | Stops, but so does a complete recording |
| 20 fps | 1.30 | Passes | Found |
| 30 fps | 1.95 | Passes | Found |
| 60 fps | 3.90 | Passes | Missed, even with gap repair on |

With gap repair on, normal intervals at 10 and 15 fps are marked as low
confidence. If `frameRate` is missing, repair assumes 0.0333 seconds per frame
(line 182). Missing events at the start or end aren't found at any rate.

## Evidence for the limit

Event times from five real 30 fps recordings (about 1.23 million events) were
measured. The recordings aren't in this repository.

- The mean interval was 33.607 ms (29.76 fps). Its standard deviation was about
  2% of a frame.
- Apart from the two disturbances below, every interval was 0.94-1.05 frames at
  30 fps. For each pair of neighboring normal intervals (0.9-1.1 frames), losing
  the event between them would leave at least 1.977 frames (65.9 ms).
- One recording had eight extra events in a burst, with intervals of 1.72 and
  1.75 frames (using the measured rate) on either side. The burst and those
  intervals lasted about 4 frames in total, so no time seemed to be missing.
  Another recording had two short intervals but no gaps.

| Limit | False gaps | Simulated single lost events missed |
|---|---|---|
| 1.5 frames | 2, both beside the burst | 0% |
| 1.95 frames | 0 | 0% |
| 2 frames | 0 | 25-27% |

With this change, all five recordings gave exactly the same times as with the
65 ms limit. Removing one event at 200 random places in each recording, then
repairing it, restored the right number of events in all 1,000 tests.

## Proposed change

- **Use a limit of 1.95 frames** at the recorded `frameRate`. At 30 fps, this is
  exactly 65 ms. A `threshold` in seconds still overrides it.
- **Stop if `frameRate` is missing or invalid,** even if `threshold` is passed.
  Share the check in `load_frame_rate` (from ADR 0010) through a new private
  method, `_metadata_frame_rate`. `load_frame_rate` behaves the same.
- **Use that rate for gap repair too,** with no 30 fps fallback.
- Correct a comment that said only HIGH events are used.

## Compatibility

- **30 fps:** the limit is exactly the same. The estimated number of missing
  events could only differ if `frameRate` was missing, which now stops.
- **Other rates:** results can change. Below 15.4 fps, normal intervals are no
  longer gaps. Below 30 fps, intervals longer than 65 ms but no longer than 1.95
  frames are no longer gaps. Before, gap repair marked them as low confidence and
  added an event if they were 1.5 frames or longer. Above 30 fps, shorter
  intervals now count as gaps, so runs with gap repair off can now stop.
- Python callers without a valid `frameRate` now get `DataFormatError`. There are
  no new CLI options or parameters. ONIX doesn't use this method.

## Alternatives

- **1.5 frames.** This is halfway between no lost events and one, and allows more
  timing variation. Rejected because repair would add two events to a real
  recording that didn't seem to be missing any. It would also change 30 fps results.
- **A limit based on the median interval.** This wouldn't rely on `frameRate`, but
  it could hide wrong metadata and would change the limit at 30 fps.
- **Check HIGH/LOW order here.** Not included. The reader gets event times without
  labels, so this needs its own change to how ephys readers pass on events.

## Risks

- Only 30 fps recordings were measured. If the same variation in milliseconds
  happens at a higher rate, it's a larger part of a frame, so ACE could miss some
  lost events. Check real recordings at other rates.
- If the real rate is more than about 2.5% faster than `frameRate`, one lost
  event can be missed even without timing variation.
- Missing events at the start or end still aren't found. Extra events aren't
  found either, and HIGH/LOW order isn't checked. The guide says so.
- The low-confidence positions and the order of repairs and deletions don't
  change. They need a separate change.
- The unused `_correct_tCaIm` still uses 65 ms. Nothing in the repository calls it.

## Tests

`tests/test_ttl_gap_detection.py` covers 10, 15, 20, 30 and 60 fps:

- Complete recordings don't change. One or three events lost in the middle stop
  the run, or are repaired at the right times.
- Events lost at the start or end aren't found. This is a known limit.
- Small timing variation and a rate slightly slower than `frameRate` don't cause
  false gaps or hide a lost event.
- Synthetic times based on the burst above don't change.
- The limit at 30 fps is still 65 ms, and `threshold` still overrides it.
- A missing or invalid `frameRate` stops alignment, with gap repair on or off.

On the base code, 26 of the 49 tests fail. The others cover behavior that
doesn't change.

## Verification

The patch below is the full `src/` and `tests/` change against base `7e0e4ae`.
The guide and changelog changes are in the PR, along with the test and docs
results. This ADR stays `proposed` until a maintainer approves it.

## Diff

```diff
diff --git a/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py b/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
index 14eced5..ba7726c 100644
--- a/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
+++ b/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
@@ -202,14 +202,18 @@ class CalciumImagingDataManager(ExperimentDataManager, ABC):
         if self.metadata is None:
             self.metadata = {}
         self.metadata.update(self._get_miniscope_metadata())
-        value: Any = self.metadata.get('frameRate')
+        self.fr = self._metadata_frame_rate()
+        return self.fr
+
+    def _metadata_frame_rate(self) -> float:
+        """Return frameRate from the loaded metadata, or raise DataFormatError if it isn't usable."""
+        value: Any = self.metadata.get('frameRate') if self.metadata else None
         try:
             frame_rate = float(value)
         except (TypeError, ValueError):
             frame_rate = float('nan')
         if isinstance(value, bool) or not np.isfinite(frame_rate) or frame_rate <= 0:
             raise DataFormatError(f"frameRate is missing or isn't a positive number: {value!r}")
-        self.fr = frame_rate
         return frame_rate
 
     @abstractmethod
diff --git a/src/aceneurotools/miniscope/ucla_data_manager.py b/src/aceneurotools/miniscope/ucla_data_manager.py
index b53ff32..1554574 100644
--- a/src/aceneurotools/miniscope/ucla_data_manager.py
+++ b/src/aceneurotools/miniscope/ucla_data_manager.py
@@ -143,9 +143,18 @@ class UCLADataManager(CalciumImagingDataManager):
         Args:
             ephys_dm: EphysDataManager instance to extract TTL sync pulses from.
             channel_name: Optional specific channel name from ephys_dm (defaults to first available).
-            
+            **kwargs: ``fix_TTL_gaps`` (default False) estimates missing events instead of
+                stopping. ``delete_TTLs`` (default True) deletes the events listed in the
+                analysis parameters. ``threshold`` is the longest interval, in seconds, that
+                isn't a gap. By default, it's 1.95 frames at the recorded frame rate, or 65 ms
+                at 30 fps. Missing events at the start or end can't be found.
+
         Returns:
             Tuple of synced calcium timestamps and low confidence periods.
+
+        Raises:
+            DataFormatError: ``frameRate`` is missing or invalid, or there are gaps and
+                ``fix_TTL_gaps`` is False.
         """
         if ephys_dm is None:
             raise ValueError("UCLADataManager requires an ephys_dm to sync timestamps (e.g. NeuralynxDataManager).")
@@ -159,28 +168,26 @@ class UCLADataManager(CalciumImagingDataManager):
 
         print("Checking for missing TTL pulses in V3 data...")
         low_confidence_periods = np.empty((0, 2))
-        threshold = kwargs.get('threshold', 0.065)
+        frame_rate = self._metadata_frame_rate()
+        # One lost event leaves about 2 frames between events. 1.95 frames is 65 ms at 30 fps.
+        threshold = kwargs.get('threshold', 1.95 / frame_rate)
         fix_TTL_gaps = kwargs.get('fix_TTL_gaps', False)
         delete_TTLs = kwargs.get('delete_TTLs', True)
 
-        # Check for gaps between TTLs. Since we only extracted the ON pulses,
-        # consecutive pulses should be separated by ~1/fps seconds.
+        # Check for gaps between TTL events. Each one, HIGH or LOW, marks a frame,
+        # so consecutive events should be about 1 / frame_rate seconds apart.
         dtCaIm = np.diff(tCaIm)
         idx_TTL_gap = np.where(dtCaIm > threshold)[0]
 
         if len(idx_TTL_gap) == 0:
-            print(f"No gaps were found with a threshold of {threshold * 1000} ms.")
+            print(f"No gaps were found with a threshold of {threshold * 1000:.1f} ms.")
         elif fix_TTL_gaps:
             print("Fixing gaps in the TTL events...")
             # Reverse order so insertions don't shift subsequent indices
             flippedidx_TTL_gap = np.flip(idx_TTL_gap)
             for gap_idx in flippedidx_TTL_gap:
                 gap_duration = dtCaIm[gap_idx]
-                if self.metadata is not None and 'frameRate' in self.metadata:
-                    expected_frame_duration = 1.0 / float(self.metadata['frameRate'])
-                else:
-                    expected_frame_duration = 0.0333  # default 30 fps
-                gap_length = int(np.round(gap_duration / expected_frame_duration))
+                gap_length = int(np.round(gap_duration * frame_rate))
                 print(f"{gap_length - 1} TTL event(s) missing between indices {gap_idx} and {gap_idx + 1}.")
 
                 # Interpolate estimated event times
diff --git a/tests/test_ttl_gap_detection.py b/tests/test_ttl_gap_detection.py
new file mode 100644
index 0000000..570a195
--- /dev/null
+++ b/tests/test_ttl_gap_detection.py
@@ -0,0 +1,107 @@
+"""UCLA TTL gaps are found relative to the recording's own frame rate.
+
+Every TTL event (HIGH or LOW) marks one frame, so tests count events, not pulse pairs.
+"""
+
+from __future__ import annotations
+
+from types import SimpleNamespace
+
+import numpy as np
+import pytest
+
+pytest.importorskip("caiman")
+
+from aceneurotools.miniscope.ucla_data_manager import UCLADataManager
+from aceneurotools.shared.exceptions import DataFormatError
+
+EVENTS = 600
+RATES = [10, 15, 20, 30, 60]
+
+
+def frame_times(frame_rate):
+    return 5 + np.arange(EVENTS) / frame_rate
+
+
+def sync(times, metadata, **options):
+    manager = object.__new__(UCLADataManager)
+    manager.metadata = metadata
+    manager.analysis_params = {}
+    ephys = SimpleNamespace(get_sync_timestamps=lambda channel_name: np.array(times))
+    return manager.sync_timestamps(ephys, "channel", **options)
+
+
+@pytest.mark.parametrize("fix", [False, True])
+@pytest.mark.parametrize("frame_rate", RATES)
+def test_complete_recordings_are_unchanged(frame_rate, fix):
+    times = frame_times(frame_rate)
+    synced, low_confidence = sync(times, {"frameRate": frame_rate}, fix_TTL_gaps=fix)
+    np.testing.assert_array_equal(synced, times)
+    assert len(low_confidence) == 0
+
+
+@pytest.mark.parametrize("lost", [1, 3])
+@pytest.mark.parametrize("frame_rate", RATES)
+def test_lost_events_in_the_middle_are_found_and_repaired(frame_rate, lost):
+    times = frame_times(frame_rate)
+    damaged = np.delete(times, range(300, 300 + lost))
+    with pytest.raises(DataFormatError, match="Gaps were found"):
+        sync(damaged, {"frameRate": frame_rate})
+    synced, low_confidence = sync(damaged, {"frameRate": frame_rate}, fix_TTL_gaps=True)
+    np.testing.assert_allclose(synced, times)
+    np.testing.assert_array_equal(low_confidence, [[299, 300 + lost]])
+
+
+@pytest.mark.parametrize("kept", [slice(1, None), slice(None, -1)], ids=["first", "last"])
+@pytest.mark.parametrize("frame_rate", RATES)
+def test_lost_events_at_the_start_or_end_are_not_detected(frame_rate, kept):
+    """A known limit, described in the multimodal guide: there's no interval to measure."""
+    times = frame_times(frame_rate)[kept]
+    synced, low_confidence = sync(times, {"frameRate": frame_rate}, fix_TTL_gaps=True)
+    np.testing.assert_array_equal(synced, times)
+    assert len(low_confidence) == 0
+
+
+@pytest.mark.parametrize("frame_rate", RATES)
+def test_normal_timing_variation_is_not_a_gap_and_does_not_hide_one(frame_rate):
+    # Real 30 fps recordings ran about 1% slow, and their intervals varied by up to 5%.
+    period = 1.008 / frame_rate
+    times = 5 + np.arange(EVENTS) * period + np.tile([0, 0.02], EVENTS // 2) * period
+    synced, _ = sync(times, {"frameRate": frame_rate})
+    np.testing.assert_array_equal(synced, times)
+    for index in (300, 301):
+        repaired, _ = sync(np.delete(times, index), {"frameRate": frame_rate}, fix_TTL_gaps=True)
+        assert len(repaired) == EVENTS
+
+
+def test_extra_events_between_long_intervals_are_not_filled():
+    """From a real 30 fps recording: eight extra events, but no missing time."""
+    burst = np.cumsum([1.722, 0.069, 0.076, 0.074, 0.077, 0.074, 0.083, 0.1, 1.751])
+    frames = np.concatenate([np.arange(100), 99 + burst, 99 + burst[-1] + np.arange(1, 100)])
+    times = frames * 0.0336
+    synced, low_confidence = sync(times, {"frameRate": 30}, fix_TTL_gaps=True)
+    np.testing.assert_array_equal(synced, times)
+    assert len(low_confidence) == 0
+
+
+@pytest.mark.parametrize("interval, is_gap", [(0.0649, False), (0.0651, True)])
+def test_the_limit_at_30_fps_is_still_65_ms(interval, is_gap):
+    times = np.cumsum([0, 1 / 30, interval, 1 / 30])
+    synced, low_confidence = sync(times, {"frameRate": 30}, fix_TTL_gaps=True)
+    assert len(low_confidence) == is_gap
+    assert len(synced) == len(times) + is_gap
+
+
+def test_a_threshold_in_seconds_still_overrides_the_limit():
+    damaged = np.delete(frame_times(30), 300)
+    synced, _ = sync(damaged, {"frameRate": 30}, threshold=0.1)
+    np.testing.assert_array_equal(synced, damaged)
+    with pytest.raises(DataFormatError, match="Gaps were found"):
+        sync(damaged, {"frameRate": 30}, threshold=0.05)
+
+
+@pytest.mark.parametrize("fix", [False, True])
+@pytest.mark.parametrize("metadata", [None, {}, {"frameRate": 0}, {"frameRate": float("nan")}, {"frameRate": "fast"}])
+def test_a_missing_or_invalid_frame_rate_stops(metadata, fix):
+    with pytest.raises(DataFormatError, match="frameRate"):
+        sync(frame_times(30), metadata, fix_TTL_gaps=fix)
```
