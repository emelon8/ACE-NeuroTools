import json
import os
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, TypeVar, cast

import caiman as cm
import numpy as np
from caiman.base.movies import movie

import aceneurotools.shared.file_downloader as file_downloader
from aceneurotools.shared.calcium_imaging_names import alias_attribute
from aceneurotools.shared.exceptions import DataFormatError
from aceneurotools.shared.experiment_data_manager import ExperimentDataManager
from aceneurotools.shared.path_finder import PathFinder

T = TypeVar("T", bound="CalciumImagingDataManager")

class CalciumImagingDataManager(ExperimentDataManager, ABC):
    """Manages calcium imaging data import and storage.

    Abstract base class shared by acquisition-specific data managers.

    Existing UCLA/ONIX adapters implement the historical protected
    ``_get_miniscope_metadata`` and ``_get_miniscope_events`` hooks.

    Attributes:
        line_num: Experiment line number in experiments.csv.
        time_stamps: Array of frame timestamps in seconds.
        frame_numbers: List of frame indices.
        all_movie_filepaths: All discovered .avi movie files.
        chosen_movie_filepaths: Subset selected by filenames parameter.
        movie: Loaded CaImAn movie object.
        fr: Frame rate from metadata.
    """

    miniscope_phases = alias_attribute("calcium_imaging_phases")

    _registry: list[type['CalciumImagingDataManager']] = []

    # --- Loading-only attributes (part of the declared interface) ---
    line_num: int
    time_stamps: np.ndarray | None
    frame_numbers: np.ndarray | None
    all_movie_filepaths: list[Path | str]
    chosen_movie_filepaths: list[str | Path] | None
    movie: movie
    fr: float
    miniscope_events: Any
    filenames: list[str] | None

    # --- Processing-stage attributes (set to None in __init__ for backward
    #     compatibility; no longer part of the declared class interface).
    #     Prefer accessing these via the structured result dataclasses stored
    #     on each processor instance after the stage completes:
    #       preprocessor.result  -> PreprocessingResult
    #       processor.result     -> ProcessingResult
    #       postprocessor.result -> PostprocessingResult
    # -----------------------------------------------------------------------
    # projections, preprocessed_movie_filepath, coords,
    # motion_corrected_movie_filepath, CNMFE_obj, estimates_filepath,
    # opts_caiman_filepath, dview, opts_caiman, ca_events_idx, PSD_spect,
    # t_spect, freqs_spect, p_spect, calcium_imaging_phases, filter_object

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if cls not in cls._registry:
            cls._registry.append(cls)

    @classmethod
    def create(
        cls: type[T],
        line_num: int,
        project_path: str | Path | None = None,
        data_path: str | Path | None = None,
        **kwargs: Any
    ) -> T:
        """Factory method to select the correct subclass for the directory.

        Args:
            line_num: Experiment line number.
            project_path: Optional explicit project repository path.
            data_path: Optional explicit data storage path.
            **kwargs: Additional arguments for subclass initialization.
        """
        temp_edm = ExperimentDataManager(
            line_num,
            project_path=project_path,
            data_path=data_path,
            auto_import_metadata=True,
            auto_import_analysis_params=False
        )
        directory = temp_edm.get_calcium_imaging_directory()

        if directory is None:
             raise ValueError(f"No calcium imaging directory set in metadata for line {line_num}")

        for subclass in cls._registry:
            if subclass.can_handle(directory):
                return cast(T, subclass(
                    line_num=line_num,
                    project_path=project_path,
                    data_path=data_path,
                    **kwargs
                ))

        raise ValueError(f"No CalciumImagingDataManager subclass found that can handle directory: {directory}")

    @classmethod
    @abstractmethod
    def can_handle(cls, directory: str | Path) -> bool:
        """Return True if this class can handle the format in the given directory."""
        pass

    def __init__(
        self,
        line_num: int,
        project_path: str | Path | None = None,
        data_path: str | Path | None = None,
        filenames: list[str] = [],
        auto_import_data: bool = True
    ) -> None:
        """Initialize data manager and optionally load movie data.

        Args:
            line_num: Row number in experiments.csv to load.
            project_path: Optional explicit project repository path.
            data_path: Optional explicit data storage path.
            filenames: Optional list of specific movie filenames to load.
            auto_import_data: If True, automatically load movie and metadata.
        """
        super().__init__(line_num, project_path=project_path, data_path=data_path)
        self.line_num = line_num
        self.time_stamps = None
        self.frame_numbers = None

        experiments_csv = self.project_path / "experiments.csv"
        file_downloader.verify_file_by_line(
            line_num,
            experiments_csv,
            "miniscope",
            filenames,
            base_file_path=self.data_path
        )
        self.all_movie_filepaths = cast(list[Path | str], self._find_movie_file_paths())
        self.chosen_movie_filepaths = self._get_specific_filepaths(filenames)

        if (auto_import_data):
            self.load_attributes(self.chosen_movie_filepaths if self.chosen_movie_filepaths else self.all_movie_filepaths)

        #Attributes below are filled in automatically during the calcium imaging pipeline: preprocessing->processing->postprocessing

        self.projections = None
        self.preprocessed_movie_filepath = None #Your preprocessed movie must be saved to disk and its filepath stored here before processing
        self.coords = None #contains the coordinates/shape of your cropped movie
        self.motion_corrected_movie_filepath = None
        self.motion_correction_shifts_filepath = None
        self.CNMFE_obj = None
        self.estimates_filepath = None
        self.dview = None
        self.opts_caiman = None
        self.ca_events_idx = None
        self.PSD_spect = None
        self.t_spect = None
        self.freqs_spect = None
        self.p_spect = None
        self.calcium_imaging_phases = None
        self.filter_object = None


    def load_attributes(self, filepaths: list[str | Path]) -> None:
        """Load movie data and metadata from disk.

        Populates metadata, timestamps, movie array, events, and frame rate.

        Args:
            filepaths: List of movie file paths to load.
        """
        if self.metadata is None:
            self.metadata = {}
        self.metadata.update(self._get_miniscope_metadata()) # add miniscope metadata to overall metadata
        ts, fn = self._get_timestamps()
        self.time_stamps = np.array(ts) if ts is not None else None
        self.frame_numbers = np.array(fn) if fn is not None else None
        self.movie = self._get_movies(filepaths)  # import calcium imaging data
        self.miniscope_events = self._get_miniscope_events()
        self.fr = float(self.metadata['frameRate']) if self.metadata else 30.0

    def load_frame_rate(self) -> float:
        """Read the recording's metadata and frame rate without loading the movie.

        Updates ``metadata`` and ``fr``. Unlike ``load_attributes``, this never
        assumes a frame rate. Readers whose metadata doesn't include
        ``frameRate`` must override this method.

        Returns:
            Frame rate in Hz.

        Raises:
            DataFormatError: ``frameRate`` is missing or isn't a positive number.
        """
        if self.metadata is None:
            self.metadata = {}
        self.metadata.update(self._get_miniscope_metadata())
        self.fr = self._metadata_frame_rate()
        return self.fr

    def _metadata_frame_rate(self) -> float:
        """Return frameRate from the loaded metadata, or raise DataFormatError if it isn't usable."""
        value: Any = self.metadata.get('frameRate') if self.metadata else None
        try:
            frame_rate = float(value)
        except (TypeError, ValueError):
            frame_rate = float('nan')
        if isinstance(value, bool) or not np.isfinite(frame_rate) or frame_rate <= 0:
            raise DataFormatError(f"frameRate is missing or isn't a positive number: {value!r}")
        return frame_rate

    @abstractmethod
    def sync_timestamps(
        self,
        ephys_dm: Any | None = None,
        channel_name: str | None = None,
        **kwargs: Any
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Synchronize calcium imaging frame timestamps to ephys time.

        Args:
            ephys_dm: Optional EphysDataManager to sync against.
            channel_name: Optional channel name for the ephys_dm.

        Returns:
            Tuple containing:
            - tCaIm (np.ndarray): The aligned calcium imaging frame timestamps in ephys time.
            - low_confidence_periods (np.ndarray): Array of [start, end] indices where gap interpolation occurred.
        """
        pass

    def convert_ca_movies(
        self,
        filenames: list[str] | None = None,
        new_file_type: str = '.tif',
        join_movies: bool = False,
        metadata_convert: bool = True
    ) -> None:
        """
        Convert calcium movies from one type to another. File types must be supported by CaImAn.

        The new filename(s) is based on the first filename in 'filenames', with new_file_type appended.
        'join_movies' determines whether all movie files in 'filenames' are combined into a single movie,
        or whether each file is converted separately.

        If 'filenames' is None, the method will attempt to load filenames from self.movieFilePaths.

        If 'metadata_convert' is True, each metaData.json that has an animalID is also combined with
        the one in its Miniscope folder, if there is one, and saved as metaDataTif.json next to the
        miniscope's file. Recordings without such a file, such as ONIX, only have their movies converted.
        An existing metaDataTif.json is kept if its contents are the same, so a recording can be
        converted to more than one type. No metadata is saved if every movie fails.

        Original files are never changed. Metadata and output names are checked before anything is
        written, except '.mmap' names, which CaImAn chooses when it saves. An existing '.mmap' output
        can be replaced.

        Raises:
            FileExistsError: An output file already exists (except identical metadata), or two outputs
                are the same file.
            DataFormatError: The metadata can't be converted, for example because frameRate is missing.
        """
        print("Converting movies...")
        original_filenames = filenames  # Preserve the original argument
        error_videos = []

        # If no filenames provided, try to load from self.movieFilePaths
        if filenames is None:
            filenames_list: list[str] = [str(p) for p in self.all_movie_filepaths]
        elif not isinstance(filenames, list):
            filenames_list = [filenames]
        else:
            filenames_list = filenames

        # Use the first filename as a basis for the new filename.
        base_new_filename = os.path.splitext(filenames_list[0])[0]

        # Check the metadata and every output before writing anything.
        use_loaded_movie = hasattr(self, 'movie') and original_filenames is None
        if use_loaded_movie or join_movies:
            outputs = [f"{base_new_filename}{new_file_type}"]
        else:
            filenames_list = [self._resolve_movie_path(filename) for filename in filenames_list]
            outputs = [f"{os.path.splitext(filename)[0]}{new_file_type}" for filename in filenames_list]
        # Find where CaImAn will save each movie. For a name without a folder, this can create
        # CaImAn's empty temporary folder, but no files.
        outputs = [cm.paths.fn_relocated(output) for output in outputs]
        metadata_outputs = self._convert_metadata() if metadata_convert else {}
        # Keep identical metadata from an earlier conversion, for example to another file type.
        metadata_outputs = {
            path: contents for path, contents in metadata_outputs.items()
            if not (path.is_file() and path.read_bytes().splitlines() == contents.encode().splitlines())
        }
        seen: set[str] = set()
        for output in [*outputs, *map(str, metadata_outputs)]:
            if os.path.lexists(output):
                message = f"Nothing was converted because this file already exists: {output}"
                if output not in outputs:
                    message += (
                        " (its contents are different). An earlier version may have saved the wrong frame rate in it."
                        " Move or rename it, then convert again. To leave it as it is and convert only the movies,"
                        " pass metadata_convert=False."
                    )
                raise FileExistsError(message)
            # Different paths can be the same file. normcase only ignores case on Windows,
            # but macOS usually ignores it too.
            same_file = os.path.normcase(os.path.realpath(output))
            if sys.platform == 'darwin':
                same_file = same_file.casefold()
            if same_file in seen:
                raise FileExistsError(f"Nothing was converted because two outputs are the same file: {output}")
            seen.add(same_file)

        # If self.movie exists and no filenames were explicitly provided, use the existing movie.
        if use_loaded_movie:
            new_filename = f"{base_new_filename}{new_file_type}"
            self.movie.save(new_filename, compress=0)
        else:
            if join_movies:
                # Join movies: load the movie chain and save as a single new movie.
                try:
                    movies = cm.load_movie_chain(filenames)
                    new_filename = f"{base_new_filename}{new_file_type}"
                    movies.save(new_filename)
                except Exception as e:
                    print(f"Error converting joined movies: {e}")
                    error_videos.extend(filenames_list)
            else:
                # Convert each movie separately.
                for filename in filenames_list:
                    try:
                        movie = cm.load(filename)
                        new_filename = f"{os.path.splitext(filename)[0]}{new_file_type}"
                        movie.save(new_filename, compress=0)
                    except (OSError, ValueError, MemoryError) as e:
                        print(f"Error converting movie '{filename}': {e}")
                        error_videos.append(filename)

        if len(error_videos) < len(filenames_list):
            for path, contents in metadata_outputs.items():
                with open(path, 'x') as file:  # 'x' never replaces a file
                    file.write(contents)
        elif metadata_outputs:
            print("No metadata was saved because no movies were converted.")

        if error_videos:
            print(f"ERRORS with: {error_videos}")
            print("Consider investigating")


    def _resolve_movie_path(self, filename: str) -> str:
        """Return filename if it exists; otherwise look for it in the default Miniscope folder."""
        if os.path.isfile(filename):
            return filename
        default_dir = os.path.join(self.metadata.get('calcium imaging directory', ''), 'Miniscope') if self.metadata else ''
        return os.path.join(default_dir, str(filename))

    def _convert_metadata(self) -> dict[Path, str]:
        """Return the path and contents of each new metaDataTif.json, without writing it.

        Each one combines the animal ID, frame rate, date and original metadata.
        """
        outputs: dict[Path, str] = {}
        for source in map(Path, self._find_metadata_paths()):
            if source.name != 'metaData.json':
                continue
            try:
                data = json.loads(source.read_text(encoding='utf-8'))
                if 'animalID' not in data:
                    if 'orig_meta' in data:  # only converted metadata has this
                        print(
                            f"Warning: an earlier version probably replaced {source}. Compare it with a backup. "
                            'See "Converting movies" in the calcium imaging guide.'
                        )
                    continue
                # Frame rate is in the miniscope's own file, if there is one.
                miniscope_file = source.parent / 'Miniscope' / source.name
                if not miniscope_file.is_file():
                    miniscope_file = source
                miniscope_data = json.loads(miniscope_file.read_text(encoding='utf-8'))
                frame_rate = float(str(miniscope_data['frameRate']).replace('FPS', '').strip())
                if not np.isfinite(frame_rate) or frame_rate <= 0:
                    raise ValueError(f"frameRate must be a positive number, not {frame_rate}")
                start = data['recordingStartTime']
                year, month, day, hour, minute, second = (
                    int(start[key]) for key in ('year', 'month', 'day', 'hr', 'minute', 'second')
                )
                date = f"{year}{month:02d}{day:02d}_{hour:02d}{minute:02d}{second:02d}"
            except (OSError, KeyError, TypeError, ValueError, OverflowError) as e:
                raise DataFormatError(
                    f"Nothing was converted because the metadata in {source} can't be converted "
                    f"({type(e).__name__}: {e}).",
                    hint="Fix the metadata, or pass metadata_convert=False to convert only the movies.",
                ) from e
            output = miniscope_file.with_name('metaDataTif.json')
            if output in outputs:
                raise FileExistsError(f"Nothing was converted because two metadata files would create {output}")
            originals = [data] if miniscope_file == source else [data, miniscope_data]
            outputs[output] = json.dumps(
                {'origin': data['animalID'], 'fps': frame_rate, 'date': date, 'orig_meta': originals}, indent=4
            )
        if not outputs:
            print("No metaData.json with an animalID was found, so no metadata was converted.")
        return outputs

    @abstractmethod
    def _get_miniscope_metadata(self) -> dict[str, Any]:
        pass

    @abstractmethod
    def _get_timestamps(self) -> tuple[Any, Any]:
        pass

    def _get_movies(self, filenames: str | Path | list[str | Path] | None = None) -> movie:
        """Import calcium imaging data. Not necessary if using processCaMovies().
        FILENAMES can be a single movie file or a list of movie files (in the order that you want them).
        If FILENAMES doesn't point to a file (either absolute or relative path from the PWD),
        it will append the path to the calcium imaging directory to the front of the filename."""

        print(f"Converting these filepaths into caiman movies: {filenames}")
        if filenames is None:
            filenames = self.all_movie_filepaths

        # Convert PosixPath objects to strings if necessary.
        if isinstance(filenames, list):
            f_names: list[str] = [str(f) for f in filenames]
            print(f_names)
            m: movie = cm.load_movie_chain(f_names)
        else:
            f_name: str = str(filenames)
            m = cm.load(f_name)

        return m

    def _get_specific_filepaths(self, filenames: list[str]) -> list[str | Path] | None:
        """Filter movie paths to only those matching provided filenames.

        Args:
            filenames: List of basenames to match (e.g., ['0.avi', '1.avi']).

        Returns:
            List of full paths matching the specified filenames, or None.
        """
        if filenames is None or not isinstance(filenames, list) or len(filenames) == 0:
            return None

        matched_paths: list[str | Path] = []

        for path in self.all_movie_filepaths:
            basename = os.path.basename(str(path))  # Extract basename (e.g., '0.avi' from '/path/to/0.avi')
            if basename in filenames:
                matched_paths.append(path)
        return matched_paths


    @abstractmethod
    def _get_miniscope_events(self) -> Any:
        pass

    @property
    def _calcium_imaging_directory(self) -> str:
        """Returns the directory where calcium imaging data is stored."""
        return str(self.metadata['calcium imaging directory']) if self.metadata else ""

    def _find_file_paths(self, suffix: str, prefix: str = "") -> str | list[str]:
        """Generalized helper to find files with the given suffix and prefix."""
        filepaths = PathFinder.find(directory=self._calcium_imaging_directory, suffix=suffix, prefix=prefix)

        #handle the case where filepaths is a list with only one item
        if isinstance(filepaths, list) and len(filepaths) == 1:
            return str(filepaths[0])
        elif isinstance(filepaths, list):
            return [str(f) for f in filepaths]
        return str(filepaths)

    def _find_metadata_paths(self) -> list[str]:
        """Finds and returns the metadata JSON file path."""
        res = self._find_file_paths(suffix=".json", prefix="metaData")
        return [res] if isinstance(res, str) else res

    def _find_timestamps_path(self) -> str:
        """Finds and returns the timestamps CSV file path."""
        res = self._find_file_paths(suffix=".csv", prefix="timeStamps")
        return res[0] if isinstance(res, list) and res else str(res)

    def _find_movie_file_paths(self) -> list[str]:
        """Finds and returns the list of movie file paths (.avi)."""
        res = self._find_file_paths(suffix=".avi")
        return [res] if isinstance(res, str) else res

    def _extract_numeric_suffix(self, filename: str) -> str:
        """
        Extracts and returns the substring of filename starting from the first digit.
        If no digit is found, returns the original filename.
        """
        for i, char in enumerate(filename):
            if char.isdigit():
                return filename[i:]
        return filename


# Compatibility for existing imports.
MiniscopeDataManager = CalciumImagingDataManager
