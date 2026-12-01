---
status: proposed
---

# Never overwrite original files when converting movies

## Context

Line numbers in this section refer to base `b487331` and
`src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py`.

`convert_ca_movies` (line 209) saves the movies, then calls
`_meta_data_converter` (line 270). That method builds its input and output paths
by replacing text that contains Windows `\\` separators (lines 288 and 310).
Paths on Linux and macOS use `/`, so nothing is replaced. The input and output
are then both the original `metaData.json`, which is opened with mode `'w'`
(line 311).

These problems were reproduced on Linux with the base code, the real readers and
small synthetic movies:

| Case | Result |
|---|---|
| One metadata file, 20 fps | The original was overwritten and lost its top-level `frameRate`, so ACE could no longer find the frame rate |
| Two metadata files, 20 fps (number or `20FPS`) | The top-level original was overwritten, and the new contents said 30 fps |
| ONIX | The movie was saved, then conversion failed with `No such file or directory: 'None'` |
| `.avi` to `.avi` | The original movie was overwritten |

- **Wrong frame rate:** the frame rate is in the `Miniscope` file, but on Linux
  the top-level file is read twice. The 30 fps fallback (lines 304 and 306) hides
  the mistake. From the code, Windows reads the correct file but also saves
  `20FPS` as 30 fps, because `float("20FPS")` fails.
- **ONIX:** when no metadata file is found, `_find_metadata_paths` returns the
  text `'None'` as a path.
- **Movies:** nothing checks whether an output movie already exists before saving
  (lines 243, 250 and 264).

## Proposed change

- **Read the metadata first.** `_convert_metadata` replaces
  `_meta_data_converter`. It returns the new paths and contents but doesn't write
  any files.
- **Use `pathlib` for metadata paths,** so they work the same way on every system.
  When there are two metadata files, the output location is the same as on
  Windows before: `Miniscope/metaDataTif.json`. If `Miniscope` has no
  `metaData.json`, save the output next to the original.
- **Check every output before writing anything.** Stop if one already exists or
  two outputs are the same file. If a filename has no folder, CaImAn saves it in
  its own temporary folder, so check the path from `fn_relocated`. Metadata is
  also written with mode `'x'`, which can't replace a file.
- **Compare real paths.** Use `realpath` and `normcase` to find different paths to
  the same file. `normcase` only ignores case on Windows, so also ignore case on
  macOS, where most file systems do.
- **Keep identical metadata.** If `metaDataTif.json` already has the same contents
  (ignoring line endings), leave it alone. This lets users convert to a second
  file type. If it's different, stop and suggest `metadata_convert=False`.
- **Don't save metadata if every movie fails.**
- **Never assume a frame rate.** Accept a positive number or text such as `20FPS`.
  Stop if the rate is missing or invalid.
- **Skip metadata conversion when there's nothing to convert.** Print a message
  and convert only the movies. This includes ONIX.
- **Only use files named exactly `metaData.json`.** The readers still look for
  `metaData*.json`.

## Compatibility

- Analysis code and calculations don't change. Nothing else in the repository
  calls `convert_ca_movies`, and there are no new options.
- Converting to the same type again now raises `FileExistsError` until the
  earlier movies are moved or renamed. Before, they were replaced. Converting to
  another type works if any existing `metaDataTif.json` is identical.
- Invalid metadata now raises `DataFormatError` before any movie is saved. Before,
  depending on the problem, it caused an error after the movies were saved or the
  frame rate was saved as 30 fps. Pass `metadata_convert=False` to convert only
  the movies.
- With one metadata file, `orig_meta` contains one item. Before, Linux saved the
  same data twice, and from the code, Windows raised an error.
- `metaDataTif.json` matches the UCLA reader's `metaData*.json` search, as it
  already did on Windows. It has no top-level `frameRate`, so it doesn't replace
  the recording's rate. The tests reopen converted recordings to check this.
- This can't repair files that were already overwritten. If a `metaData.json`
  contains `orig_meta`, it was probably replaced. Compare it with a backup.

## Alternatives

- **Only fix the path separators.** Rejected because a same-type conversion could
  still replace the movie, and other existing outputs could still be replaced. It
  also wouldn't fix `20FPS` or the late ONIX error.
- **Stop on ONIX unless `metadata_convert=False`.** Rejected because ONIX has no
  `metaData.json` to convert, and its movies can be converted safely.
- **Add an `overwrite` option.** Not included because it adds another way to lose
  data. It can be proposed separately if needed.
- **Choose a new name when an output exists.** Rejected because it would be
  harder to tell which conversion is current.

## Risks

- Scripts that run the same conversion again must handle `FileExistsError`.
- CaImAn adds the movie's dimensions to `.mmap` names, so those outputs can't be
  checked first. An existing `.mmap` output can still be replaced.
- Another program could create a movie output between the check and CaImAn's save.
- If a movie can't be read or saved, the error is reported, and other movies can
  still be saved. This hasn't changed. Metadata is now saved only if at least one
  movie is converted. A failed save can also leave an incomplete output, which
  must be moved before trying again.
- On a macOS disk that treats uppercase and lowercase as different, names that
  differ only by case will stop conversion even though they're different files.
  Names like that aren't detected on other case-insensitive file systems, such
  as some drives connected to Linux.
- The `FPS` cleanup is also in the UCLA reader. Sharing it would change code used
  by every pipeline, so it should be a separate change.
- If both `metaData.json` files have an `animalID`, they would create the same
  output, so conversion stops.
- Problems when `join_movies=True` is used without `filenames` aren't fixed here.
- Tests use small synthetic recordings and ran on Linux. They weren't run on
  macOS or Windows.

## Tests

`tests/test_convert_ca_movies.py` uses the real readers and CaImAn:

- One or two metadata files, with numeric and text rates: originals stay exactly
  the same, the new metadata and movie are correct, and the recording loads again
  at 20 fps.
- ONIX movies convert without metadata. Metadata without an `animalID` is skipped,
  and metadata conversion can be turned off.
- Existing movies, different existing metadata, outputs that are the same file and
  same-type conversions stop before anything is written. This covers separate,
  joined and already loaded movies, relative and absolute paths, linked folders
  and CaImAn's temporary folder. The macOS name check is simulated on Linux.
- Converting to a second type keeps identical metadata, whatever its line endings.
  Different metadata gives an error that says what to do.
- Metadata is saved if at least one movie is converted, but not if every movie or
  a joined conversion fails.
- Missing or invalid frame rates, start times or JSON stop before anything is
  written. So do two metadata files that would create the same output.
- A short movie name is still found in the `Miniscope` folder.

On the base code, 53 of the 54 tests fail. The other covers
`metadata_convert=False`, which already worked.

## Verification

The patch below is the full `src/` and `tests/` change against base `b487331`.
The guide and changelog changes are in the PR, along with the test and docs
results. This ADR stays `proposed` until a maintainer approves it.

## Diff

```diff
diff --git a/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py b/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
index 3330f26..f715474 100644
--- a/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
+++ b/src/aceneurotools/calcium_imaging/calcium_imaging_data_manager.py
@@ -1,5 +1,6 @@
 import json
 import os
+import sys
 from abc import ABC, abstractmethod
 from pathlib import Path
 from typing import Any, TypeVar, cast
@@ -10,6 +11,7 @@ from caiman.base.movies import movie
 
 import aceneurotools.shared.file_downloader as file_downloader
 from aceneurotools.shared.calcium_imaging_names import alias_attribute
+from aceneurotools.shared.exceptions import DataFormatError
 from aceneurotools.shared.experiment_data_manager import ExperimentDataManager
 from aceneurotools.shared.path_finder import PathFinder
 
@@ -221,6 +223,21 @@ class CalciumImagingDataManager(ExperimentDataManager, ABC):
         or whether each file is converted separately.
 
         If 'filenames' is None, the method will attempt to load filenames from self.movieFilePaths.
+
+        If 'metadata_convert' is True, each metaData.json that has an animalID is also combined with
+        the one in its Miniscope folder, if there is one, and saved as metaDataTif.json next to the
+        miniscope's file. Recordings without such a file, such as ONIX, only have their movies converted.
+        An existing metaDataTif.json is kept if its contents are the same, so a recording can be
+        converted to more than one type. No metadata is saved if every movie fails.
+
+        Original files are never changed. Metadata and output names are checked before anything is
+        written, except '.mmap' names, which CaImAn chooses when it saves. An existing '.mmap' output
+        can be replaced.
+
+        Raises:
+            FileExistsError: An output file already exists (except identical metadata), or two outputs
+                are the same file.
+            DataFormatError: The metadata can't be converted, for example because frameRate is missing.
         """
         print("Converting movies...")
         original_filenames = filenames  # Preserve the original argument
@@ -237,8 +254,38 @@ class CalciumImagingDataManager(ExperimentDataManager, ABC):
         # Use the first filename as a basis for the new filename.
         base_new_filename = os.path.splitext(filenames_list[0])[0]
 
+        # Check the metadata and every output before writing anything.
+        use_loaded_movie = hasattr(self, 'movie') and original_filenames is None
+        if use_loaded_movie or join_movies:
+            outputs = [f"{base_new_filename}{new_file_type}"]
+        else:
+            filenames_list = [self._resolve_movie_path(filename) for filename in filenames_list]
+            outputs = [f"{os.path.splitext(filename)[0]}{new_file_type}" for filename in filenames_list]
+        outputs = [cm.paths.fn_relocated(output) for output in outputs]  # where CaImAn will save each movie
+        metadata_outputs = self._convert_metadata() if metadata_convert else {}
+        # Keep identical metadata from an earlier conversion, for example to another file type.
+        metadata_outputs = {
+            path: contents for path, contents in metadata_outputs.items()
+            if not (path.is_file() and path.read_bytes().splitlines() == contents.encode().splitlines())
+        }
+        seen: set[str] = set()
+        for output in [*outputs, *map(str, metadata_outputs)]:
+            if os.path.lexists(output):
+                message = f"Nothing was converted because this file already exists: {output}"
+                if output not in outputs:
+                    message += " (its contents are different). Pass metadata_convert=False to convert only the movies."
+                raise FileExistsError(message)
+            # Different paths can be the same file. normcase only ignores case on Windows,
+            # but macOS usually ignores it too.
+            same_file = os.path.normcase(os.path.realpath(output))
+            if sys.platform == 'darwin':
+                same_file = same_file.casefold()
+            if same_file in seen:
+                raise FileExistsError(f"Nothing was converted because two outputs are the same file: {output}")
+            seen.add(same_file)
+
         # If self.movie exists and no filenames were explicitly provided, use the existing movie.
-        if hasattr(self, 'movie') and original_filenames is None:
+        if use_loaded_movie:
             new_filename = f"{base_new_filename}{new_file_type}"
             self.movie.save(new_filename, compress=0)
         else:
@@ -255,10 +302,6 @@ class CalciumImagingDataManager(ExperimentDataManager, ABC):
                 # Convert each movie separately.
                 for filename in filenames_list:
                     try:
-                        # If the file doesn't exist, assume it might be in a default Miniscope directory.
-                        if not os.path.isfile(filename):
-                            default_dir = os.path.join(self.metadata.get('calcium imaging directory', ''), 'Miniscope') if self.metadata else ''
-                            filename = os.path.join(default_dir, str(filename))
                         movie = cm.load(filename)
                         new_filename = f"{os.path.splitext(filename)[0]}{new_file_type}"
                         movie.save(new_filename, compress=0)
@@ -266,52 +309,67 @@ class CalciumImagingDataManager(ExperimentDataManager, ABC):
                         print(f"Error converting movie '{filename}': {e}")
                         error_videos.append(filename)
 
-        if metadata_convert:
-            self._meta_data_converter()
+        if len(error_videos) < len(filenames_list):
+            for path, contents in metadata_outputs.items():
+                with open(path, 'x') as file:  # 'x' never replaces a file
+                    file.write(contents)
+        elif metadata_outputs:
+            print("No metadata was saved because no movies were converted.")
 
         if error_videos:
             print(f"ERRORS with: {error_videos}")
             print("Consider investigating")
 
 
-    def _meta_data_converter(self) -> None:
-        """Convert and merge metadata from multiple JSON files.
+    def _resolve_movie_path(self, filename: str) -> str:
+        """Return filename if it exists; otherwise look for it in the default Miniscope folder."""
+        if os.path.isfile(filename):
+            return filename
+        default_dir = os.path.join(self.metadata.get('calcium imaging directory', ''), 'Miniscope') if self.metadata else ''
+        return os.path.join(default_dir, str(filename))
 
-        Creates a unified metaDataTif.json file combining animal ID, frame rate,
-        date, and original metadata from multiple source files.
-        """
-        fileExts = self._find_metadata_paths()
-        for fileExt in fileExts:
-            with open(fileExt) as f:
-                data = json.loads(f.read())
-                if 'animalID' in data:
-                    ext = fileExt.replace('\\metaData.json', '\\Miniscope\\metaData.json')
-                    animalID = data['animalID']
-                    timeStamp = data['recordingStartTime']
-                    year = str(timeStamp['year'])
-                    month = str('%02d' % timeStamp['month'])
-                    day = str('%02d' % timeStamp['day'])
-                    second = str('%02d' % timeStamp['second'])
-                    minute = str('%02d' % timeStamp['minute'])
-                    hour = str('%02d' % timeStamp['hr'])
-                    date = year + month + day + '_' + hour + minute + second
-                    with open(ext) as d:
-                        data2 = json.loads(d.read())
-                        if 'frameRate' in data2:
-                            try:
-                                frameRate = float(data2['frameRate'])
-                            except (ValueError, KeyError):
-                                frameRate = 30.0
-                        else:
-                            frameRate = 30.0
-                        jdict = {'origin': animalID, 'fps': frameRate, 'date': date,
-                                    'orig_meta': [data, data2]}
-                        jsonFile = json.dumps(jdict, indent=4)
-                        newFileName = ext.replace('\\metaData.json', '\\metaDataTif.json')
-                        n = open(newFileName, 'w')
-                        n.write(jsonFile)
-                        n.close()
+    def _convert_metadata(self) -> dict[Path, str]:
+        """Return the path and contents of each new metaDataTif.json, without writing it.
 
+        Each one combines the animal ID, frame rate, date and original metadata.
+        """
+        outputs: dict[Path, str] = {}
+        for source in map(Path, self._find_metadata_paths()):
+            if source.name != 'metaData.json':
+                continue
+            try:
+                data = json.loads(source.read_text())
+                if 'animalID' not in data:
+                    continue
+                # Frame rate is in the miniscope's own file, if there is one.
+                miniscope_file = source.parent / 'Miniscope' / source.name
+                if not miniscope_file.is_file():
+                    miniscope_file = source
+                miniscope_data = json.loads(miniscope_file.read_text())
+                frame_rate = float(str(miniscope_data['frameRate']).replace('FPS', '').strip())
+                if not np.isfinite(frame_rate) or frame_rate <= 0:
+                    raise ValueError(f"frameRate must be a positive number, not {frame_rate}")
+                start = data['recordingStartTime']
+                date = (
+                    f"{start['year']}{start['month']:02d}{start['day']:02d}"
+                    f"_{start['hr']:02d}{start['minute']:02d}{start['second']:02d}"
+                )
+            except (OSError, KeyError, TypeError, ValueError) as e:
+                raise DataFormatError(
+                    f"Nothing was converted because the metadata in {source} can't be converted "
+                    f"({type(e).__name__}: {e}).",
+                    hint="Fix the metadata, or pass metadata_convert=False to convert only the movies.",
+                ) from e
+            output = miniscope_file.with_name('metaDataTif.json')
+            if output in outputs:
+                raise FileExistsError(f"Nothing was converted because two metadata files would create {output}")
+            originals = [data] if miniscope_file == source else [data, miniscope_data]
+            outputs[output] = json.dumps(
+                {'origin': data['animalID'], 'fps': frame_rate, 'date': date, 'orig_meta': originals}, indent=4
+            )
+        if not outputs:
+            print("No metaData.json with an animalID was found, so no metadata was converted.")
+        return outputs
 
     @abstractmethod
     def _get_miniscope_metadata(self) -> dict[str, Any]:
diff --git a/tests/test_convert_ca_movies.py b/tests/test_convert_ca_movies.py
new file mode 100644
index 0000000..488c8e6
--- /dev/null
+++ b/tests/test_convert_ca_movies.py
@@ -0,0 +1,338 @@
+"""Movie conversion never changes original files or replaces existing ones.
+
+Real readers and CaImAn convert small synthetic recordings. Paths use the
+operating system's own separator, so macOS and Linux use ``/``.
+"""
+
+from __future__ import annotations
+
+import json
+import sys
+from pathlib import Path
+
+import numpy as np
+import pytest
+
+pytest.importorskip("caiman")
+
+import caiman as cm
+import cv2
+
+import aceneurotools.miniscope.onix_miniscope_data_manager  # noqa: F401 - registers the reader
+import aceneurotools.miniscope.ucla_data_manager  # noqa: F401 - registers the reader
+from aceneurotools.calcium_imaging.calcium_imaging_data_manager import CalciumImagingDataManager
+from aceneurotools.shared.exceptions import DataFormatError
+
+SESSION = {
+    "animalID": "Test subject",
+    "recordingStartTime": {"year": 2026, "month": 1, "day": 2, "hr": 3, "minute": 4, "second": 5},
+}
+DATE = "20260102_030405"
+
+
+def write_movie(path, offset=0):
+    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"FFV1"), 20, (32, 24), False)
+    assert writer.isOpened()
+    for index in range(5):
+        writer.write(np.full((24, 32), 20 * index + offset, np.uint8))
+    writer.release()
+
+
+def write_json(path, data):
+    path.parent.mkdir(exist_ok=True)
+    path.write_text(json.dumps(data))
+
+
+@pytest.fixture
+def recording(tmp_path):
+    (tmp_path / "experiments.csv").write_text(
+        "line number,id,date (YYMMDD),calcium imaging directory,ephys directory\n1,Test subject,260102,raw,\n"
+    )
+    (tmp_path / "analysis_parameters.csv").write_text("line number,crop\n1,\n")
+    folder = tmp_path / "raw"
+    folder.mkdir()
+    return folder
+
+
+def one_file(recording, frame_rate=20):
+    write_json(recording / "metaData.json", {**SESSION, "frameRate": frame_rate})
+    write_movie(recording / "0.avi")
+    return recording
+
+
+def two_files(recording, frame_rate=20):
+    write_json(recording / "metaData.json", SESSION)
+    write_json(recording / "Miniscope" / "metaData.json", {"frameRate": frame_rate})
+    write_movie(recording / "Miniscope" / "0.avi")
+    return recording / "Miniscope"
+
+
+def onix(recording):
+    (recording / "start-time_0_miniscope.csv").write_text("2026-01-02T03:04:05,250000000,0,0\n")
+    write_movie(recording / "0.avi")
+    return recording
+
+
+def open_recording(recording):
+    return CalciumImagingDataManager.create(1, recording.parent, recording.parent, auto_import_data=False)
+
+
+def files(folder):
+    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}
+
+
+def check_only_added(recording, before, *added):
+    after = files(recording)
+    assert {name: after.get(name) for name in before} == before
+    assert set(after) - set(before) == {path.relative_to(recording) for path in added}
+
+
+def check_nothing_written(recording, error, match, manager=None, **options):
+    manager = manager or open_recording(recording)
+    before = files(recording)
+    with pytest.raises(error, match=match) as caught:
+        manager.convert_ca_movies(**options)
+    assert "Nothing was converted" in str(caught.value)
+    assert files(recording) == before
+    return caught.value
+
+
+@pytest.mark.parametrize("frame_rate", [20, 20.0, "20", "20FPS"])
+@pytest.mark.parametrize("layout", [one_file, two_files])
+def test_originals_are_kept_and_the_recording_still_loads(recording, layout, frame_rate):
+    folder = layout(recording, frame_rate)
+    manager = open_recording(recording)
+    before = files(recording)
+    manager.convert_ca_movies()
+
+    check_only_added(recording, before, folder / "0.tif", folder / "metaDataTif.json")
+    converted = json.loads((folder / "metaDataTif.json").read_text())
+    assert (converted["origin"], converted["fps"], converted["date"]) == ("Test subject", 20.0, DATE)
+    miniscope = {"frameRate": frame_rate}
+    assert converted["orig_meta"] == ([{**SESSION, **miniscope}] if layout is one_file else [SESSION, miniscope])
+    np.testing.assert_allclose(cm.load(str(folder / "0.tif")), cm.load(str(folder / "0.avi")))
+
+    (folder / "timeStamps.csv").write_text(
+        "Frame Number,Time Stamp (ms),Buffer Index\n" + "".join(f"{i},{50 * i},0\n" for i in range(5))
+    )
+    reopened = open_recording(recording)
+    reopened.load_attributes(reopened.all_movie_filepaths)
+    assert reopened.fr == 20
+    assert reopened.movie.shape == (5, 24, 32)
+
+
+def test_onix_movies_convert_without_metadata(recording, capsys):
+    onix(recording)
+    manager = open_recording(recording)
+    before = files(recording)
+    manager.convert_ca_movies()
+    check_only_added(recording, before, recording / "0.tif")
+    assert "no metadata was converted" in capsys.readouterr().out
+
+
+def test_metadata_without_an_animal_id_is_skipped(recording, capsys):
+    write_json(recording / "metaData.json", {"frameRate": 20})
+    write_movie(recording / "0.avi")
+    manager = open_recording(recording)
+    before = files(recording)
+    manager.convert_ca_movies()
+    check_only_added(recording, before, recording / "0.tif")
+    assert "no metadata was converted" in capsys.readouterr().out
+
+
+def test_metadata_conversion_can_be_turned_off(recording):
+    one_file(recording, frame_rate="unknown")
+    manager = open_recording(recording)
+    before = files(recording)
+    manager.convert_ca_movies(metadata_convert=False)
+    check_only_added(recording, before, recording / "0.tif")
+
+
+@pytest.mark.parametrize("name", ["0.tif", "metaDataTif.json"])
+@pytest.mark.parametrize("layout", [one_file, two_files])
+def test_existing_outputs_stop_before_anything_is_written(recording, layout, name):
+    (layout(recording) / name).write_text("keep")
+    check_nothing_written(recording, FileExistsError, name)
+
+
+@pytest.mark.parametrize("join", [False, True])
+def test_converting_to_the_same_type_never_replaces_the_movie(recording, join):
+    movie = str(one_file(recording) / "0.avi")
+    options = {"filenames": [movie], "new_file_type": ".avi", "join_movies": join}
+    check_nothing_written(recording, FileExistsError, "0.avi", **options)
+
+
+def test_a_loaded_movie_never_replaces_its_original(recording):
+    one_file(recording)
+    manager = open_recording(recording)
+    manager.movie = cm.load(str(recording / "0.avi"))
+    check_nothing_written(recording, FileExistsError, "0.avi", manager=manager, new_file_type=".avi")
+
+    before = files(recording)
+    manager.convert_ca_movies()
+    check_only_added(recording, before, recording / "0.tif", recording / "metaDataTif.json")
+
+
+def test_one_existing_output_stops_every_movie(recording):
+    one_file(recording)
+    write_movie(recording / "1.avi", offset=5)
+    (recording / "1.tif").write_text("keep")
+    check_nothing_written(recording, FileExistsError, "1.tif")
+
+
+def test_movies_that_would_share_an_output_stop(recording):
+    movie = str(one_file(recording) / "0.avi")
+    check_nothing_written(recording, FileExistsError, "same file", filenames=[movie, movie])
+
+
+def test_different_paths_to_one_output_stop(recording, monkeypatch):
+    movie = one_file(recording) / "0.avi"
+    monkeypatch.chdir(recording.parent)
+    names = [str(Path("raw") / "0.avi"), str(movie)]
+    check_nothing_written(recording, FileExistsError, "same file", filenames=names, metadata_convert=False)
+
+
+def test_a_linked_folder_to_one_output_stops(recording):
+    movie = one_file(recording) / "0.avi"
+    link = recording.parent / "link"
+    try:
+        link.symlink_to(recording, target_is_directory=True)
+    except OSError:
+        pytest.skip("This computer doesn't allow symbolic links.")
+    check_nothing_written(recording, FileExistsError, "same file", filenames=[str(movie), str(link / "0.avi")])
+
+
+def test_names_that_differ_only_by_case_stop_on_macos(recording, monkeypatch):
+    one_file(recording)
+    # Different movie types, so both originals can exist on any file system.
+    (recording / "A.avi").write_bytes((recording / "0.avi").read_bytes())
+    (recording / "a.mkv").write_bytes((recording / "0.avi").read_bytes())
+    manager = open_recording(recording)
+    monkeypatch.setattr(sys, "platform", "darwin")
+    names = [str(recording / "A.avi"), str(recording / "a.mkv")]
+    check_nothing_written(recording, FileExistsError, "same file", manager=manager, filenames=names)
+
+
+@pytest.mark.parametrize("newline", ["\n", "\r\n"])
+@pytest.mark.parametrize("layout", [one_file, two_files])
+def test_a_second_file_type_keeps_identical_metadata(recording, layout, newline):
+    folder = layout(recording)
+    manager = open_recording(recording)
+    manager.convert_ca_movies()
+    metadata = folder / "metaDataTif.json"
+    metadata.write_bytes(newline.join(metadata.read_text().splitlines()).encode())
+    before = files(recording)
+    manager.convert_ca_movies(new_file_type=".hdf5")
+    check_only_added(recording, before, folder / "0.hdf5")
+
+
+def test_different_existing_metadata_stops_and_says_what_to_do(recording):
+    one_file(recording)
+    manager = open_recording(recording)
+    manager.convert_ca_movies()
+    write_json(recording / "metaData.json", {**SESSION, "frameRate": 30})
+    error = check_nothing_written(recording, FileExistsError, "contents are different", new_file_type=".hdf5")
+    assert "metadata_convert=False" in str(error)
+
+    before = files(recording)
+    manager.convert_ca_movies(new_file_type=".hdf5", metadata_convert=False)
+    check_only_added(recording, before, recording / "0.hdf5")
+
+
+def test_an_existing_movie_error_does_not_suggest_skipping_metadata(recording):
+    (one_file(recording) / "0.tif").write_text("keep")
+    error = check_nothing_written(recording, FileExistsError, "0.tif")
+    assert "metadata_convert" not in str(error)
+
+
+def fail_to_load(monkeypatch, *names):
+    real_load = cm.load
+
+    def load(path, *args, **kwargs):
+        if Path(path).name in names:
+            raise OSError("cannot read")
+        return real_load(path, *args, **kwargs)
+
+    monkeypatch.setattr(cm, "load", load)
+
+
+def test_no_metadata_is_saved_when_every_movie_fails(recording, monkeypatch, capsys):
+    one_file(recording)
+    manager = open_recording(recording)
+    before = files(recording)
+    fail_to_load(monkeypatch, "0.avi")
+    manager.convert_ca_movies()
+    assert files(recording) == before
+    assert "No metadata was saved" in capsys.readouterr().out
+
+
+def test_no_metadata_is_saved_when_joining_fails(recording, monkeypatch):
+    movie = str(one_file(recording) / "0.avi")
+    manager = open_recording(recording)
+    before = files(recording)
+
+    def fail(*args, **kwargs):
+        raise OSError("cannot read")
+
+    monkeypatch.setattr(cm, "load_movie_chain", fail)
+    manager.convert_ca_movies(filenames=[movie], join_movies=True)
+    assert files(recording) == before
+
+
+def test_metadata_is_saved_when_one_movie_converts(recording, monkeypatch):
+    one_file(recording)
+    write_movie(recording / "1.avi", offset=5)
+    manager = open_recording(recording)
+    before = files(recording)
+    fail_to_load(monkeypatch, "0.avi")
+    manager.convert_ca_movies()
+    check_only_added(recording, before, recording / "1.tif", recording / "metaDataTif.json")
+
+
+def test_short_names_are_found_in_the_miniscope_folder(recording):
+    folder = two_files(recording)
+    manager = open_recording(recording)
+    before = files(recording)
+    manager.convert_ca_movies(filenames=["0.avi"])
+    check_only_added(recording, before, folder / "0.tif", folder / "metaDataTif.json")
+
+
+def test_joined_short_names_are_checked_in_caimans_folder(recording, tmp_path, monkeypatch):
+    one_file(recording)
+    caiman_temp = tmp_path / "caiman_temp"
+    caiman_temp.mkdir()
+    monkeypatch.setenv("CAIMAN_TEMP", str(caiman_temp))
+    (caiman_temp / "0.tif").write_text("keep")
+    check_nothing_written(recording, FileExistsError, "caiman_temp", filenames=["0.avi"], join_movies=True)
+    assert (caiman_temp / "0.tif").read_text() == "keep"
+
+
+@pytest.mark.parametrize("frame_rate", [None, "", "fast", 0, -20, float("nan"), float("inf")])
+@pytest.mark.parametrize("layout", [one_file, two_files])
+def test_an_invalid_frame_rate_stops_before_anything_is_written(recording, layout, frame_rate):
+    layout(recording, frame_rate)
+    error = check_nothing_written(recording, DataFormatError, "metaData.json")
+    assert "metadata_convert=False" in error.context.hint
+
+
+@pytest.mark.parametrize(
+    "contents",
+    [
+        json.dumps(SESSION),
+        json.dumps({"animalID": "Test subject", "frameRate": 20}),
+        json.dumps({**SESSION, "frameRate": 20, "recordingStartTime": {"year": 2026}}),
+        json.dumps({**SESSION, "frameRate": 20, "recordingStartTime": "today"}),
+        "not JSON",
+    ],
+    ids=["no frame rate", "no start time", "incomplete start time", "start time is text", "not JSON"],
+)
+def test_unusable_metadata_stops_before_anything_is_written(recording, contents):
+    one_file(recording)
+    (recording / "metaData.json").write_text(contents)
+    check_nothing_written(recording, DataFormatError, "metaData.json")
+
+
+def test_two_metadata_files_that_would_share_an_output_stop(recording):
+    folder = two_files(recording)
+    write_json(folder / "metaData.json", {**SESSION, "frameRate": 20})
+    check_nothing_written(recording, FileExistsError, "two metadata files")
```
