# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Use the macOS system chooser, asked to open in front, instead of a Tk window
  that could open behind the browser, and add **Browse in ACE instead** to close
  a hidden picker and use the built-in folder browser. A picker left open by a
  reloaded page is closed the next time a picker is requested (reported by a lab
  tester on an M1 MacBook Air). Analysis results are unchanged.
- Remove the duplicate dark-mode switch from the bottom of the GUI navigation;
  the top-bar toggle remains (reported by @Aathok-Git).
- Stop CaImAn's worker pool when a calcium run fails, so later runs in the same
  Python session no longer fail with "A cluster is already running".
- The calcium + ephys movie export finds movies by exact name (movie 1 is never
  `10.avi` or a behavior camera's movie), no longer fails on recordings without a
  "start" event, closes its figure when playing or saving fails, and saves each
  selection under its own name (`miniscope_ephys_movie3.mp4`,
  `miniscope_ephys_0.25-1.5s.mp4`) instead of overwriting
  `miniscope_ephys_animation.mp4`. A missing or ambiguous movie now raises an
  error instead of printing a message, and a missing ffmpeg is reported before
  the movie is loaded. `find_ca_movie_filenums` likewise raises for a missing or
  ambiguous movie instead of returning the matches it found. Saved MP4s still
  play at the `playback_interval` speed. Analysis results are unchanged.
- **Changes results:** coherence and scatter statistics use each recording's own
  frame rate. Before, they always used 30 fps, so at other rates they could use
  the wrong time windows and frequencies. UCLA gap repair could also add samples
  that don't match the calcium frames. ONIX statistics now use the recorded clock
  speed instead of always assuming 250 MHz. Recheck results from recordings with
  a different frame rate or ONIX clock speed. An experiment is now skipped, with
  a reason, if its frame rate is missing or invalid, its UCLA metadata files have
  different rates, or its ONIX clock speed is missing. Custom readers must
  provide `frameRate` or override the new `load_frame_rate()` method.
- **Can change results:** UCLA TTL gap detection uses the recording's frame rate.
  A gap is now more than 1.95 frames between events, instead of always 65 ms. At
  30 fps, the limit is the same. ACE no longer treats normal intervals below
  about 15.4 fps as gaps, and it can now find one lost event above about 30.8
  fps. Below 30 fps, gap repair could also add events where none were missing.
  Recheck results and low-confidence periods from UCLA recordings at any rate
  other than 30 fps. Alignment now stops if `frameRate` is missing
  or invalid, instead of assuming 30 fps. Missing events at the start or end
  still can't be found.
- Align bundled CSV example rows with their headers and allow local recording
  checks when optional Box columns are absent.
- `convert_ca_movies` no longer overwrites original `metaData.json` files on Linux
  and macOS. Metadata is saved separately as `metaDataTif.json`, with the recorded
  frame rate (including text such as `20FPS`) instead of an assumed 30 fps.
  Conversion now stops before saving anything if an output already exists, two
  outputs are the same file, or the metadata can't be converted. This also
  protects original movies when converting to the same file type. Identical
  existing metadata is kept, so you can convert to more than one file type. If
  every movie fails, no metadata is saved. CaImAn chooses
  `.mmap` names when it saves, so they can't be checked first. ONIX movies now
  convert without a metadata error. Metadata is read as UTF-8, and a warning
  names any `metaData.json` that an earlier version probably replaced. Analysis
  code is unchanged, but check the metadata of recordings converted with earlier
  versions on any system: Windows could also save the wrong frame rate.
- Report a missing explicit CLI configuration as an error without launching setup.
- Apply statistics frequency overrides consistently without modifying caller
  settings; preserve condition labels in summaries and report output failures.
- Treat zero or invalid spectral power as missing in dB averages and plots,
  instead of reporting a fabricated -300 dB floor.

- Correct per-bin peri-event SEM, eigenvalue multitaper normalization, circular
  phase averages and aligned downsampling of every channel field.
- Exclude long scatter gaps and adjacent filter margins before normalization and
  regression; extend leading NaNs from the first acquired value.
- Read multimodal crops from the calcium recording; wait for workers to exit
  before reporting a successful stop, with force-kill fallback.
- Preserve CSV quoting, multiline fields, BOM and line endings when editing or
  adding columns; retain backups after rollback.

### Added

- Save motion-correction shifts, templates and patch settings to
  `saved_movies/motion_correction_shifts.npz` whenever motion correction runs, and
  report the file in `ProcessingResult.motion_correction_shifts_filepath` and in
  the GUI's output inventory and run review. Analysis results are unchanged. If
  the file cannot be written, the run prints a warning and continues.
- `aceneurotools.calcium_imaging.cnmfe_tuning` computes the CNMF-E tuning images,
  patch layout and display limits shown by `plot_params` without opening windows,
  for example in a notebook. Analysis results are unchanged. With `plot_params`
  on, unusable `rf`/`stride` settings now stop the run with a clear error.
- `--line-nums` (and `--fail-fast`) for the calcium imaging, ephys and multimodal
  commands: run several experiments in one command, continue past failures, print
  a summary with each failure's cause, and exit 1 if any failed or was not run.
  `--line-num` is unchanged, and analysis results are unchanged. The CaImAn worker
  pool is now stopped when calcium processing fails, too.
- `create_ca_ephys_movie(..., headless=True, save_movie=True)` exports without
  opening windows and returns the saved path; `output_path` chooses where it is
  saved. Movie numbers may be NumPy integers or whole-number floats, and time
  ranges tuples or NumPy arrays. With `play_movie=False`, an interactive call
  closes its figure after saving. `find_numbered_movies` finds `<n>.avi` movies by
  exact name.
- Installed `ace-gui` workbench with per-launch API authentication and shared
  CLI/GUI defaults. CSVs remain the settings source of truth.
- GUI feature registry and run plans: new workbench screens register their own
  routes and scripts, and reviewed runs describe themselves as a portable plan
  with equivalent command-line and Python calls. No visible change yet.
- A noarch conda recipe, menuinst shortcuts and native package smoke checks for
  Windows, Intel Mac, Apple silicon and Linux.
- Git-tag-derived versions and lab-first conda publishing. EVC, the Box setup
  wizard and cluster export remain separate follow-ups.

Representative recording validation is deferred by request. No pilot has been
published yet; a lab channel and scoped publishing credential must be configured.

### Added
- **Olympus edition** capabilities merged from `ace-neurotools-olympus-edition`: master CLI (`ace-neuro` console script), `python -m aceneurotools.init` project bootstrap, compute and stats pipelines (`pipelines.compute`, `pipelines.stats`), miniscope pipeline results and projections helpers, multimodal stats stack (lab config, stats config/loader, coherence, scatter, signal utilities), ephys loader, shared plotting and signal-processing helpers, and example `configs/*.json` plus `run_stats.bat` for Windows stats runs.

### Changed
- Keep the install guide to user steps; package-channel status and lock
  platform coverage now live on the packaging page.
- Renamed project and Python module from `ace-neuro` / `ace_neuro` to **ACE-NeuroTools** (display) and `aceneurotools` (Python module / distribution name). Source tree moved from `src/ace_neuro/` to `src/aceneurotools/`; all imports, CLI entry points (e.g. `python -m aceneurotools.pipelines.miniscope`), docs, and tutorial notebooks updated.
- Renamed the optional path-fallback environment variable from `ACE_NEURO_DATA` to `ACE_NEUROTOOLS_DATA` (hard cutover, no backward-compat shim). HPC submit scripts, shell profiles, and CI configuration that previously exported `ACE_NEURO_DATA` must be updated.
- Resolved env-var docstring contradiction in `src/aceneurotools/shared/paths.py` and `src/aceneurotools/shared/experiment_data_manager.py`: both now correctly document `ACE_NEUROTOOLS_DATA` as a last-resort default for HPC submit scripts (no `.env` lookup).
- Documentation cleanup: consistent install instructions, license/authorship placeholders, reduced duplicate README content, new `examples/` and `scripts/` helpers, expanded API reference (multimodal, ephys processors, config helpers).

### Removed
- `scripts/create_test_data.py`, a placeholder that only raised `NotImplementedError`.

## [0.1.0] - 2024-03-16

### Added
- Modern `pyproject.toml` with full dependency specification.
- `src` layout for better package isolation.
- `ace_neuro` package name.
- Integrated pipelines for Miniscope, Ephys, and Multimodal analysis.
- MkDocs documentation site.
- Automated CI for Python 3.10.

### Changed
- Reorganized source tree from `src2/` to `src/ace_neuro/`.
- Updated all internal imports to use the new package name.
- Simplified path management (removing explicit `.env` dependency).

### Removed
- Obsolete `src/` directory.
- Legacy `setup.py`.
- Stale root scripts and temporary README files.
