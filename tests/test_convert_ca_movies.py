"""Movie conversion never changes original files or replaces existing ones.

Real readers and CaImAn convert small synthetic recordings. Paths use the
operating system's own separator, so macOS and Linux use ``/``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("caiman")

import caiman as cm
import cv2

import aceneurotools.miniscope.onix_miniscope_data_manager  # noqa: F401 - registers the reader
import aceneurotools.miniscope.ucla_data_manager  # noqa: F401 - registers the reader
from aceneurotools.calcium_imaging.calcium_imaging_data_manager import CalciumImagingDataManager
from aceneurotools.shared.exceptions import DataFormatError

SESSION = {
    "animalID": "Test subject",
    "recordingStartTime": {"year": 2026, "month": 1, "day": 2, "hr": 3, "minute": 4, "second": 5},
}
DATE = "20260102_030405"


def write_movie(path, offset=0):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"FFV1"), 20, (32, 24), False)
    if not writer.isOpened():
        pytest.skip("This OpenCV build can't write FFV1 movies, so movie conversion wasn't tested.")
    for index in range(5):
        writer.write(np.full((24, 32), 20 * index + offset, np.uint8))
    writer.release()


def write_json(path, data):
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data))


@pytest.fixture
def recording(tmp_path):
    (tmp_path / "experiments.csv").write_text(
        "line number,id,date (YYMMDD),calcium imaging directory,ephys directory\n1,Test subject,260102,raw,\n"
    )
    (tmp_path / "analysis_parameters.csv").write_text("line number,crop\n1,\n")
    folder = tmp_path / "raw"
    folder.mkdir()
    return folder


def one_file(recording, frame_rate=20):
    write_json(recording / "metaData.json", {**SESSION, "frameRate": frame_rate})
    write_movie(recording / "0.avi")
    return recording


def two_files(recording, frame_rate=20):
    write_json(recording / "metaData.json", SESSION)
    write_json(recording / "Miniscope" / "metaData.json", {"frameRate": frame_rate})
    write_movie(recording / "Miniscope" / "0.avi")
    return recording / "Miniscope"


def onix(recording):
    (recording / "start-time_0_miniscope.csv").write_text("2026-01-02T03:04:05,250000000,0,0\n")
    write_movie(recording / "0.avi")
    return recording


def open_recording(recording):
    return CalciumImagingDataManager.create(1, recording.parent, recording.parent, auto_import_data=False)


def files(folder):
    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def check_only_added(recording, before, *added):
    after = files(recording)
    assert {name: after.get(name) for name in before} == before
    assert set(after) - set(before) == {path.relative_to(recording) for path in added}


def check_nothing_written(recording, error, match, manager=None, **options):
    manager = manager or open_recording(recording)
    before = files(recording)
    with pytest.raises(error, match=match) as caught:
        manager.convert_ca_movies(**options)
    assert "Nothing was converted" in str(caught.value)
    assert files(recording) == before
    return caught.value


@pytest.mark.parametrize("frame_rate", [20, 20.0, "20", "20FPS"])
@pytest.mark.parametrize("layout", [one_file, two_files])
def test_originals_are_kept_and_the_recording_still_loads(recording, layout, frame_rate):
    folder = layout(recording, frame_rate)
    manager = open_recording(recording)
    before = files(recording)
    manager.convert_ca_movies()

    check_only_added(recording, before, folder / "0.tif", folder / "metaDataTif.json")
    converted = json.loads((folder / "metaDataTif.json").read_text())
    assert (converted["origin"], converted["fps"], converted["date"]) == ("Test subject", 20.0, DATE)
    miniscope = {"frameRate": frame_rate}
    assert converted["orig_meta"] == ([{**SESSION, **miniscope}] if layout is one_file else [SESSION, miniscope])
    np.testing.assert_allclose(cm.load(str(folder / "0.tif")), cm.load(str(folder / "0.avi")))

    (folder / "timeStamps.csv").write_text(
        "Frame Number,Time Stamp (ms),Buffer Index\n" + "".join(f"{i},{50 * i},0\n" for i in range(5))
    )
    reopened = open_recording(recording)
    reopened.load_attributes(reopened.all_movie_filepaths)
    assert reopened.fr == 20
    assert reopened.movie.shape == (5, 24, 32)


def test_onix_movies_convert_without_metadata(recording, capsys):
    onix(recording)
    manager = open_recording(recording)
    before = files(recording)
    manager.convert_ca_movies()
    check_only_added(recording, before, recording / "0.tif")
    assert "no metadata was converted" in capsys.readouterr().out


def test_metadata_without_an_animal_id_is_skipped(recording, capsys):
    write_json(recording / "metaData.json", {"frameRate": 20})
    write_movie(recording / "0.avi")
    manager = open_recording(recording)
    before = files(recording)
    manager.convert_ca_movies()
    check_only_added(recording, before, recording / "0.tif")
    assert "no metadata was converted" in capsys.readouterr().out


@pytest.mark.parametrize("layout", [one_file, two_files])
def test_metadata_replaced_by_an_earlier_version_is_reported(recording, layout, capsys):
    folder = layout(recording)
    replaced = recording / "metaData.json"
    write_json(replaced, {"origin": "Test subject", "fps": 30.0, "date": DATE, "orig_meta": [SESSION, SESSION]})
    manager = open_recording(recording)
    before = files(recording)
    manager.convert_ca_movies()
    check_only_added(recording, before, folder / "0.tif")
    printed = capsys.readouterr().out
    assert f"earlier version probably replaced {replaced}" in printed
    assert "Converting movies" in printed


@pytest.mark.parametrize("layout", [one_file, two_files])
def test_metadata_is_read_as_utf8_whatever_the_system_default(recording, layout, monkeypatch):
    folder = layout(recording)
    for path in {recording / "metaData.json", folder / "metaData.json"}:
        data = {**json.loads(path.read_text()), "note": "Zoé"}
        if "animalID" in data:
            data["animalID"] = "Zoé"
        path.write_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    manager = open_recording(recording)
    real_read_text = Path.read_text

    def read_text(path, encoding=None, errors=None):
        return real_read_text(path, encoding=encoding or "cp1252", errors=errors)  # a common Windows default

    monkeypatch.setattr(Path, "read_text", read_text)
    manager.convert_ca_movies()
    converted = json.loads((folder / "metaDataTif.json").read_bytes())
    assert converted["origin"] == "Zoé"
    assert {original["note"] for original in converted["orig_meta"]} == {"Zoé"}


def test_start_times_can_be_whole_number_floats(recording):
    one_file(recording)
    start = {key: float(value) for key, value in SESSION["recordingStartTime"].items()}
    write_json(recording / "metaData.json", {**SESSION, "recordingStartTime": start, "frameRate": 20})
    open_recording(recording).convert_ca_movies()
    assert json.loads((recording / "metaDataTif.json").read_text())["date"] == DATE


def test_metadata_conversion_can_be_turned_off(recording):
    one_file(recording, frame_rate="unknown")
    manager = open_recording(recording)
    before = files(recording)
    manager.convert_ca_movies(metadata_convert=False)
    check_only_added(recording, before, recording / "0.tif")


@pytest.mark.parametrize("name", ["0.tif", "metaDataTif.json"])
@pytest.mark.parametrize("layout", [one_file, two_files])
def test_existing_outputs_stop_before_anything_is_written(recording, layout, name):
    (layout(recording) / name).write_text("keep")
    check_nothing_written(recording, FileExistsError, name)


@pytest.mark.parametrize("join", [False, True])
def test_converting_to_the_same_type_never_replaces_the_movie(recording, join):
    movie = str(one_file(recording) / "0.avi")
    options = {"filenames": [movie], "new_file_type": ".avi", "join_movies": join}
    check_nothing_written(recording, FileExistsError, "0.avi", **options)


def test_a_loaded_movie_never_replaces_its_original(recording):
    one_file(recording)
    manager = open_recording(recording)
    manager.movie = cm.load(str(recording / "0.avi"))
    check_nothing_written(recording, FileExistsError, "0.avi", manager=manager, new_file_type=".avi")

    before = files(recording)
    manager.convert_ca_movies()
    check_only_added(recording, before, recording / "0.tif", recording / "metaDataTif.json")


def test_one_existing_output_stops_every_movie(recording):
    one_file(recording)
    write_movie(recording / "1.avi", offset=5)
    (recording / "1.tif").write_text("keep")
    check_nothing_written(recording, FileExistsError, "1.tif")


def test_movies_that_would_share_an_output_stop(recording):
    movie = str(one_file(recording) / "0.avi")
    check_nothing_written(recording, FileExistsError, "same file", filenames=[movie, movie])


def test_different_paths_to_one_output_stop(recording, monkeypatch):
    movie = one_file(recording) / "0.avi"
    monkeypatch.chdir(recording.parent)
    names = [str(Path("raw") / "0.avi"), str(movie)]
    check_nothing_written(recording, FileExistsError, "same file", filenames=names, metadata_convert=False)


def test_a_linked_folder_to_one_output_stops(recording):
    movie = one_file(recording) / "0.avi"
    link = recording.parent / "link"
    try:
        link.symlink_to(recording, target_is_directory=True)
    except OSError:
        pytest.skip("This computer doesn't allow symbolic links.")
    check_nothing_written(recording, FileExistsError, "same file", filenames=[str(movie), str(link / "0.avi")])


def test_names_that_differ_only_by_case_stop_on_macos(recording, monkeypatch):
    one_file(recording)
    # Different movie types, so both originals can exist on any file system.
    (recording / "A.avi").write_bytes((recording / "0.avi").read_bytes())
    (recording / "a.mkv").write_bytes((recording / "0.avi").read_bytes())
    manager = open_recording(recording)
    monkeypatch.setattr(sys, "platform", "darwin")
    names = [str(recording / "A.avi"), str(recording / "a.mkv")]
    check_nothing_written(recording, FileExistsError, "same file", manager=manager, filenames=names)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("layout", [one_file, two_files])
def test_a_second_file_type_keeps_identical_metadata(recording, layout, newline):
    folder = layout(recording)
    manager = open_recording(recording)
    manager.convert_ca_movies()
    metadata = folder / "metaDataTif.json"
    metadata.write_bytes(newline.join(metadata.read_text().splitlines()).encode())
    before = files(recording)
    manager.convert_ca_movies(new_file_type=".hdf5")
    check_only_added(recording, before, folder / "0.hdf5")


def test_different_existing_metadata_stops_and_says_what_to_do(recording):
    one_file(recording)
    manager = open_recording(recording)
    manager.convert_ca_movies()
    write_json(recording / "metaData.json", {**SESSION, "frameRate": 30})
    error = check_nothing_written(recording, FileExistsError, "contents are different", new_file_type=".hdf5")
    # Keeping the old file could keep a wrong frame rate, so replacing it comes first.
    assert 0 < str(error).find("Move or rename") < str(error).find("metadata_convert=False")
    assert "wrong frame rate" in str(error)

    before = files(recording)
    manager.convert_ca_movies(new_file_type=".hdf5", metadata_convert=False)
    check_only_added(recording, before, recording / "0.hdf5")


def test_an_existing_movie_error_does_not_suggest_skipping_metadata(recording):
    (one_file(recording) / "0.tif").write_text("keep")
    error = check_nothing_written(recording, FileExistsError, "0.tif")
    assert "metadata_convert" not in str(error)


def fail_to_load(monkeypatch, *names):
    real_load = cm.load

    def load(path, *args, **kwargs):
        if Path(path).name in names:
            raise OSError("cannot read")
        return real_load(path, *args, **kwargs)

    monkeypatch.setattr(cm, "load", load)


def test_no_metadata_is_saved_when_every_movie_fails(recording, monkeypatch, capsys):
    one_file(recording)
    manager = open_recording(recording)
    before = files(recording)
    fail_to_load(monkeypatch, "0.avi")
    manager.convert_ca_movies()
    assert files(recording) == before
    assert "No metadata was saved" in capsys.readouterr().out


def test_no_metadata_is_saved_when_joining_fails(recording, monkeypatch):
    movie = str(one_file(recording) / "0.avi")
    manager = open_recording(recording)
    before = files(recording)

    def fail(*args, **kwargs):
        raise OSError("cannot read")

    monkeypatch.setattr(cm, "load_movie_chain", fail)
    manager.convert_ca_movies(filenames=[movie], join_movies=True)
    assert files(recording) == before


def test_metadata_is_saved_when_one_movie_converts(recording, monkeypatch):
    one_file(recording)
    write_movie(recording / "1.avi", offset=5)
    manager = open_recording(recording)
    before = files(recording)
    fail_to_load(monkeypatch, "0.avi")
    manager.convert_ca_movies()
    check_only_added(recording, before, recording / "1.tif", recording / "metaDataTif.json")


def test_short_names_are_found_in_the_miniscope_folder(recording):
    folder = two_files(recording)
    manager = open_recording(recording)
    before = files(recording)
    manager.convert_ca_movies(filenames=["0.avi"])
    check_only_added(recording, before, folder / "0.tif", folder / "metaDataTif.json")


def test_joined_short_names_are_checked_in_caimans_folder(recording, tmp_path, monkeypatch):
    one_file(recording)
    caiman_temp = tmp_path / "caiman_temp"
    caiman_temp.mkdir()
    monkeypatch.setenv("CAIMAN_TEMP", str(caiman_temp))
    (caiman_temp / "0.tif").write_text("keep")
    check_nothing_written(recording, FileExistsError, "caiman_temp", filenames=["0.avi"], join_movies=True)
    assert (caiman_temp / "0.tif").read_text() == "keep"


@pytest.mark.parametrize("frame_rate", [None, "", "fast", 0, -20, float("nan"), float("inf")])
@pytest.mark.parametrize("layout", [one_file, two_files])
def test_an_invalid_frame_rate_stops_before_anything_is_written(recording, layout, frame_rate):
    layout(recording, frame_rate)
    error = check_nothing_written(recording, DataFormatError, "metaData.json")
    assert "metadata_convert=False" in error.context.hint


@pytest.mark.parametrize(
    "contents",
    [
        json.dumps(SESSION),
        json.dumps({"animalID": "Test subject", "frameRate": 20}),
        json.dumps({**SESSION, "frameRate": 20, "recordingStartTime": {"year": 2026}}),
        json.dumps({**SESSION, "frameRate": 20, "recordingStartTime": "today"}),
        json.dumps(
            {**SESSION, "frameRate": 20, "recordingStartTime": {**SESSION["recordingStartTime"], "day": float("inf")}}
        ),
        "not JSON",
    ],
    ids=["no frame rate", "no start time", "incomplete start time", "start time is text", "infinite day", "not JSON"],
)
def test_unusable_metadata_stops_before_anything_is_written(recording, contents):
    one_file(recording)
    (recording / "metaData.json").write_text(contents)
    check_nothing_written(recording, DataFormatError, "metaData.json")


def test_two_metadata_files_that_would_share_an_output_stop(recording):
    folder = two_files(recording)
    write_json(folder / "metaData.json", {**SESSION, "frameRate": 20})
    check_nothing_written(recording, FileExistsError, "two metadata files")
