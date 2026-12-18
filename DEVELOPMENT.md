# Development notes

Working notes for anyone (human or Claude) continuing work on ExcaliNMR (Python package
`nmrproc`).

**Name:** users see **ExcaliNMR** (`nmrproc.APP_NAME`): window titles, About box, dialogs,
installers, app bundle, docs. Everything internal keeps `nmrproc`: the package and imports, the
`python -m nmrproc` / `nmrproc` commands (`excalinmr` also works), `.nmrproc` session files and
their format name, the error-log folder and `nmrproc.log`, the macOS bundle identifier and file
type, the Windows AppId and file association, and the packaging file names
(`nmrproc.spec`, `nmrproc.iss`, `packaging/icons/nmrproc.*`). Keep it that way so upgrades,
settings and file associations carry over.

**Branding:** concept "Peak Blade" (a sword whose blade is an NMR peak and whose crossguard is
the baseline), Trent Green `#003e2d` (Pantone 3435C) and white. Masters in
`packaging/branding/*.svg` (splash text is outlined, so no fonts are needed; wordmark fonts were
Outfit and IBM Plex Mono). `python packaging/make_icons.py` rebuilds `packaging/icons/` and
`src/nmrproc/gui/resources/` (window icon, `splash.png`, `splash@2x.png`). The splash
(`gui/app.py`, `QSplashScreen`) shows before the heavy imports and draws its status line
("Loading…", version) itself.
Read this first, then `README.md` and `CONTRIBUTING.md`.

## 1. Project goal

An open-source, cross-platform (Windows first, then macOS, Linux works too)
Python replacement for SpinWorks, aimed at undergraduates processing simple
**Bruker 1D and 2D** data. Out of scope: simulation, complex or exotic
experiments. Priorities: matches TopSpin output, simple GUI, sustainable code.

Repo: https://github.com/a-vreugdenhil/nmr-processing (public, GPL-3.0-or-later since 14 Dec 2026; MIT before).
Maintainer: Andrew (GitHub `a-vreugdenhil`): comfortable with Python, **not
fluent in git**, so git instructions must be explicit, step by step.

## 2. Status

| Area | State |
|---|---|
| 1D engine (FT, windows, phasing, referencing, baseline, peaks, integration) | Done, validated against TopSpin |
| GUI (PySide6 + matplotlib): Process and Analyze tabs, sessions, exports | Done |
| 1D adjustments round 1 (pivot line, slider feel, height fit, integral display, J tool) | Done |
| Mixed-sign auto-phase (JMOD/APT, DEPT), negative peak labels, Flip 180° | Done |
| Smooth-curve baseline (default), auto-phase checked against peak groups (19F backgrounds) | Done (beta 2) |
| CI (ubuntu/windows/macos x Python 3.10/3.12) | Green |
| Test data anonymizer | Done |
| Varian / Agilent reader (`varian.py`): 1D, and 2D gCOSY / gHSQC (edited) / gHMBC | Done (Dec 2026, `main`), checked on Inova 500 data against literature shifts (section 11) |
| JCAMP-DX reader (`jcamp.py`): 1D FID (NTUPLES) and processed spectrum (XYDATA) | Done (Dec 2026, `main`), from Nanalysis 60 files; FID orientation to confirm (section 11) |
| 2D processing engine (`processing2d.py`): COSY (QF) and echo-antiecho HSQC, F2 auto-phase, fast LP | Done, validated against TopSpin (section 6) |
| 2D window (`gui/window2d.py`): contours, levels, per-dimension processing, phase, 1D traces, referencing, cursor readout | Done (first version) |
| 2D session files and cross-peak picking/export | Done |
| 2D crosshair (drop lines to the axis spectra) and File > Export image | Done |
| 2D row/column slices for phasing | Done |
| 2D user guide (`docs/ExcaliNMR-2d-user-guide.pdf`, built by `docs/make_user_guide_2d.py`) | Done (first version) |
| Packaging: PyInstaller app, Windows installer, macOS DMG, release workflow | Done (unsigned beta; Mac signing ready but needs Apple credentials) |
| macOS testing on real student machines | Not started |
| User guide (`docs/ExcaliNMR-1d-user-guide.pdf`) | Done (1D) |

Test suite: about 490 tests, about 5 minutes. Run `pytest -ra`.

## 3. Architecture

`src/nmrproc/` (src layout, setuptools, Python >= 3.10). Dependencies: numpy,
scipy, matplotlib, nmrglue; GUI adds PySide6.

**The engine never imports the GUI.** All numerics live outside `gui/`.

| Module | Role |
|---|---|
| `data.py` | `FID`, `Spectrum`; 2D: `Axis`, `FID2D`, `Spectrum2D` dataclasses |
| `varian.py` | Varian/Agilent `.fid` folders: `read_procpar`, `load_fid_1d`, `load_fid_2d`, `dimensions`; conjugates the FIDs (Varian's frequency sense), removes the DC offset (`dcg='cdc'`), applies `lsfid`, VnmrJ referencing (`rfl`/`rfp` give `bf_mhz` = 0 ppm), combines each increment's FIDs with `f1coef` into States pairs and applies `rp1` |
| `jcamp.py` | JCAMP-DX: `is_jcamp_file`, `read_jcamp`, `load_fid_1d` (FID, or processed spectrum turned back into an FID by `fid_from_real_spectrum`, `FID.processed=True`), `processing_parameters` ($WDW, $LB, $SF) |
| `io.py` | `data_format` ('bruker', 'varian', 'jcamp'), and these dispatch on it: `load_fid_1d`, `load_fid_2d`, `dimensions`, `read_procs_file` (JCAMP: the file's $ labels; Varian: None). Bruker only: `load_bruker`, `read_proc_params`, `load_processed_1d` (TopSpin's own result, used for validation); 2D: `dimensions` (1 or 2), `load_fid_2d`, `read_proc_params_2d`, `load_processed_2d` |
| `peaks2d.py` | `Peak2D`, `pick_peaks_2d` (local maxima above a threshold, `maximum_filter` neighbourhood, parabolic refinement, optional region and diagonal skipping), `peak_near`, `neighbourhood` |
| `processing2d.py` | `DimSettings`, `Settings2D`, `default_settings`, `settings_from_topspin`, `encoding_from_parameters`, `linear_predict` (vectorized), `combine_f1`, `symmetrize`, `process_f2`, `process_f1`, `process_2d`, `auto_phase_f2` |
| `processing.py` | apodization (`exponential`, `gaussian`, `sine`/`qsine`, `none`; `WINDOWS`), `zero_fill`, `fourier_transform`, `phase_correct`, `ppm_axis`, `process_1d(...)`, `set_reference`, `estimate_noise` |
| `phasing.py` | `auto_phase` (ACME entropy minimization), `auto_phase_mixed` (minimum absolute real intensity, sign-independent), `is_mixed_sign_experiment` |
| `baseline.py` | `find_baseline_points`, `fit_baseline` (Chebyshev), `smooth_baseline` (Whittaker), `correct_baseline(method=...)`, `baseline_noise`, `METHODS`, `FLEXIBILITY_CHOICES` |
| `peaks.py` | `Peak`, `pick_peaks` (prominence + SNR, parabolic interpolation; `negative=True` also finds downward peaks) |
| `integration.py` | `Integral`, `integrate`, `normalize_integrals`, `find_integral_regions`, `integral_trace` |
| `coupling.py` | `Coupling`, `Multiplet`, `nearest_line`, `multiplet_lines`, `analyse_multiplet` (d/t/q/quint/sext/sept and dd), `hz_per_point` |
| `export.py` | `peaks_to_csv`, `integrals_to_csv`, `couplings_to_csv`, `spectrum_to_csv` (columns `ppm,intensity`), `cross_peaks_to_csv` (`number,f2_<nuc>_ppm,f1_<nuc>_ppm,intensity,percent_of_tallest`) |
| `anonymize.py` | strips names from TopSpin headers and audit trails (test data only) |
| `gui/app.py` | `main`; accepts a data folder or a `.nmrproc` file as argument; macOS Finder file-open events; `--self-test FOLDER` (used by the release workflow; also writes every image format) |
| `gui/support.py` | version details, GitHub links, error log (`nmrproc.log` in the per-user app data folder), crash dialog |
| `gui/main_window.py` | `MainWindow`: tabs, interaction modes, sessions, exports |
| `gui/session.py` | `Settings`, `Region`, `Session`, `COMMON_REFERENCES`, `snapshot()` for unsaved-change tracking |
| `gui/sessionfile.py` | `save_session`, `read_session_file`, `resolve_data_path`, `apply_session_data`, `SessionFileError` |
| `gui/widgets.py` | `SliderSpin` |
| `gui/session2d.py` | `Session2D` (load with defaults + auto-phase, cached `spectrum()`, referencing, `nearest_peak`, `projection`, `partner_1d_folders`, `trace_1d`, `default_lowest_level`), `reduce_for_display`, `skyline`, `SIZE_CHOICES`, `LEVEL_FACTOR` |
| `gui/window2d.py` | `Window2D` (separate top-level window per 2D data set) |
| `gui/sessionfile2d.py` | `save_session_2d`, `apply_session_2d` (checks everything before changing anything, returns display settings), `checked_display`, `resolve_trace` |
| `gui/image_export.py` | `ImageOptions`, `save_figure_image`, `ExportImageDialog`, `FORMATS` |

Run: `python -m nmrproc [folder-or-session]`.

## 4. Conventions (do not break)

Cross-platform rules:
- `pathlib` everywhere; no hard-coded separators; no Windows-only libraries.
- Engine has no GUI imports.
- Tests run offscreen (`QT_QPA_PLATFORM=offscreen`, `QT_API=pyside6` set in
  `tests/conftest.py`).

Bruker/TopSpin conventions (all validated against TopSpin output):
- Remove the digital filter with `nmrglue.bruker.remove_digital_filter`.
- After FFT: `fftshift`, reverse so highest ppm is first, then `np.roll(x, 1)`.
- Phase: `exp(-1j*deg2rad(PHC0 + PHC1*x))`, `x` = 0 at the **left edge**
  (0..1); pivot is a 0-1 fraction. Sign is opposite to naive nmrglue `ps`.
- ppm axis left edge = `(O1 + SW/2)/BF1` (equals procs `OFFSET`). Unreferenced
  0 ppm is at `BF1`.
- On load (`Session._start_from_topspin`, from `pdata/1/procs` via `io.read_procs_file`):
  window (WDW 0-4), LB, GB (Gaussian only if LB < 0 and 0 < GB <= 1, else exponential), SSB,
  and the referencing: SR = (SF - BF1) x 1e6 Hz, reference_shift = -SR/BF1 ppm (same as
  OFFSET minus our left edge on every test set; SR used because OFFSET moves with TopSpin's
  plot region). `Session.topspin_reference` keeps it; the Analyze tab says "Referenced as in
  TopSpin"; Clear returns to unreferenced. Without procs: LB 0.3 Hz for 1H, 1 Hz for every
  other nucleus (`DEFAULT_LB_HZ`), unreferenced. Session files keep their own saved
  reference. Facility data (Dec 2026): 1H LB 0.3, 13C/31P/29Si LB 1, 19F LB 0.3; only 2 of 13
  1D sets referenced in TopSpin (glycan 1H -0.078, silanol 1H -0.211 ppm = C6D6 at 7.16).
- Gaussian = TopSpin `GM`: negative LB plus GB fraction. Sine/qsine: start =
  `pi/ssb` if `ssb >= 2` else 0. Default zero-fill = 2x next power of two.
- Auto-phase: ACME + negative-penalty (gamma=20, p1_weight=0.5, p1_max=720),
  pivot on tallest peak.
- Mixed-sign auto-phase (`Settings.mixed_sign`, switched on at load when PULPROG starts with
  `jmod`, `apt`, `dept` or `inept`; GUI box "Mixed-sign peaks"): minimise sum |Re|, multi-start p1
  (0, +/-180, +/-360) on a copy thinned to ~16k points, then polish on the full spectrum; sign
  chosen so strong peaks are mostly positive (JMOD: CH/CH3 up, C/CH2 and CDCl3 down, as TopSpin).
  JMOD corr vs TopSpin 0.9992 and stable across LB/SI. On ordinary spectra it also works but
  ACME is slightly closer to TopSpin, so ACME stays the default. Our JMOD result differs from
  the stored PHC0/PHC1 by ~10 deg at the carbonyls; per-peak phases suggest ours may be closer.
- In mixed-sign mode peak labels and reference picking include negative peaks (labels drawn
  underneath; extra headroom below in height fit).
- The program's auto-phase is `phasing.auto_phase_checked`: ACME (or the mixed-sign method),
  then a check against the phases of the individual groups of sharp peaks (phase of each
  group's area after removing the broad background with a running median of the complex
  spectrum and a local linear baseline; groups closer than n/400 merged). Only if >= 3 groups
  agree with each other (>= 0.95) and >= 0.10 better than with the first result is the group
  fit used. All earlier test spectra are unchanged; it rescues the 19F PFOA/TFE set (large
  probe background, p1 about -450 deg, where ACME was up to ~50 deg off at the peaks).
- Baseline: `Settings.baseline_method` "smooth" (program default) or "polynomial";
  `baseline_flexibility` stiff/normal/flexible = shortest followed feature 10/3/1% of the
  spectrum (Whittaker second-difference penalty, lambda = (f n / 2 pi)^4, fitted to the
  detected baseline points with 3-sigma clipping). `correct_baseline()` itself still defaults
  to "polynomial". Session files without `baseline_method` (saved by beta 1) reopen with
  "polynomial" so they give exactly what was saved. On the earlier test spectra the smooth
  curve changes integrals by < 0.5% of the largest; on the 19F set it gives the PFOA ratios
  3 : 2.01 : 7.82 : 1.99 (expected 3 : 2 : 8 : 2) where the polynomial gave nonsense.

Session files (`.nmrproc`, JSON; 1D files `version: 1`, 2D files `version: 2` with
`dimensions: 2`, so the 1D-only beta refuses 2D files with its "newer version" message): settings, reference value,
regions, couplings (optional key; older files without it still open), view limits,
`data_path` (absolute) and `data_path_relative`.
Validated before applying; written atomically. Relative path must not be
computed across Windows drives (this caused a CI failure; see tests).

GUI behaviour: modes (pivot / reference / integrate / coupling / multiplet) show
a yellow banner; Esc cancels; toolbar zoom/pan is auto-released when a mode
starts; integral edges are draggable; peak picking has a pixel tolerance.
- Pivot line is visible only in pivot mode or for 2 s after the phase last
  changed (longer while a slider is held).
- Phase sliders span the full panel width (spin box beside the label): about
  20% less sensitive than before, same range.
- Height fit runs in the `xlim_changed` callback **and** again from a 0 ms
  timer, because matplotlib's zoom/pan/home set the y range after the x range.
- Integral range boxes are drawn only in integrate mode; `show_integrals`
  hides curves and values. `integral_snr` is used only by "Suggest ranges"
  (changing it does not replace existing ranges).
- J in Hz = delta ppm x BF1 (the ppm axis is built from BF1).

2D window behaviour:
- `MainWindow.load_path`, `open_dialog` and drag-and-drop send 2D folders (`io.dimensions`)
  to `open_2d`, which opens a new `Window2D` (kept in `_windows_2d`, removed when closed). The
  folder is chosen *before* the unsaved-work question, which is only asked for 1D data, so
  opening a 2D set never disturbs 1D work.
- Layout as TopSpin: F2 decreasing to the right, F1 axis on the right with ppm **increasing
  downwards** (diagonal bottom-left to top-right), F2 trace above, F1 trace on the left
  (sideways). Traces default to a 1D experiment of the same nucleus in the same sample folder
  (`partner_1d_folders`: numbered sibling folders), else the skyline projection; also None or
  any chosen 1D folder. 1D traces are auto-phased (mixed-sign if JMOD/DEPT) with baseline
  correction and get the 2D referencing of their dimension.
- Contours are drawn only for the visible region, reduced to <= 700 points per axis by
  keeping the largest-magnitude point of each block (`reduce_for_display`), and redrawn on
  zoom/pan (0 ms timer, since zoom sets x then y). Full HSQC redraw about 0.1 s.
- Levels: lowest level in % of the tallest point, 12 levels a factor 1.4 apart; Lower/Higher
  buttons step by 1.4. Default lowest level: 99th percentile of the column with the tallest
  point (just above its t1-noise streak), at least 6x noise, clipped to 1-20%.
- Processing changes are collected for 150 ms then reprocessed once (`_reprocess_timer`).
  Phase controls (F2 and F1, PHC0/PHC1 at the left/top edge) appear only for phase-sensitive
  data; "Auto phase F2" uses `auto_phase_f2`. Symmetrize appears only for homonuclear data.
- Referencing: click mode picks the strongest point within 6 points of the click, a dialog
  asks for the true F2 and F1 shifts; the view moves with the axes. On load the 2D axes start
  from TopSpin's referencing of each dimension (`io.topspin_reference_ppm`: SR = SF - BF1
  from procs and proc2s), as the 1D window does; "Referenced as in TopSpin" in the panel,
  Clear returns to unreferenced; 2D session files keep their own saved reference. Glycan
  COSY: -0.0784 ppm in both dimensions; HSQC: not referenced in TopSpin.
- 1D traces along the axes (`Session2D.trace_1d`) drop the 1D spectrum's own referencing and
  take the 2D axis's, so they always line up with the contours (same sample and
  spectrometer, so the unreferenced axes agree; checked to within ~2-4 Hz, about one 2D
  point).
- Cross peaks: "Pick peaks in view" picks all local maxima above the lowest contour level in
  the visible region (negative ones too if negative contours are shown), replacing peaks
  already picked there. Neighbourhood: 20 Hz in F2; in F1 max(20 Hz, 2 x acquired resolution
  after LP). Homonuclear: diagonal peaks (within 20 Hz of F1 = F2) skipped unless "Include
  diagonal peaks" is ticked. "Add peak: click" stays on for several clicks (nearest maximum,
  never duplicated). Peaks are stored unreferenced and shown with the current referencing,
  sorted by F2 then F1 (high to low); numbered markers, selected rows in orange.
- 2D sessions (File > Save session, Ctrl+S): settings, referencing, skip-diagonal choice and
  peaks decide "unsaved work" (title `*`, question on close); contour levels, axis spectra
  and view are saved too but do not count as unsaved work. Opening a `.nmrproc` from the 1D
  window (menu, drag-and-drop, command line, Finder) sends 2D files to a new 2D window without
  touching the 1D work.

## 5. Test data (`testdata/`, all anonymized)

| Folder | Content |
|---|---|
| `dppe-31P/10` | 31P 1D |
| `triphenylphosphine-1H/10` | 1H 1D |
| `glycan-1d-2d/10` | 1H (zg30) |
| `glycan-1d-2d/11` | COSY (cosygpppqf, magnitude), raw shape (128, 954) |
| `glycan-1d-2d/13` | edited HSQC (hsqcedetgpsp.3, echo-antiecho), raw (256, 946), SI 1024 x 2048 |
| `glycan-1d-2d/14` | 13C JMOD |
| `dimethylphenylsilanol/10, 11, 12` | 1H; 29Si INEPT (`ineptrd`); 1H-1H NOESY (`noesygpphpp`, States-TPPI, TopSpin F1 phase 90/-180, no LP). TopSpin's 2ri/2ir/2ii removed to save space (tests use 2rr) |
| `PFOA-TFE-F-19-80ppm/10` | 19F (zg, 90.9 kHz SW, 4096 scans): PFOA plus a huge TFE CF3 peak at -76.4 ppm and a large probe background (hump near -170 ppm, rolling baseline). TopSpin's stored phase is not correct; good phase about -18.9 / -453.2 deg |
| `glycan-1d-2d/glycan-1d-2d.nmrproc` | example session (`data_path` null, relative `10`) |

Each has TopSpin's own `pdata/1` result, used as ground truth.
`testdata/** -text` in `.gitattributes` keeps binary files byte-exact.

**Anonymization rule:** new test data must be run through `nmrproc.anonymize`
before commit. It replaces user/host/sample/group names in headers and audit
trails. Numeric files are never edited. Audit-trail MD5 hashes cannot be
recomputed, so TopSpin's integrity check will flag anonymized copies.
Vendor (bruker.com, bruker.de, bruker-biospin.com) addresses are allowed (they appear in
TopSpin's own AU program sources). Never commit a session file
with an absolute local path.

## 6. 2D processing (`processing2d.py`)

Order as TopSpin's `xfb`: F2 window, zero fill, FT and phase every row (`process_f2`); combine
rows into complex F1 interferograms (`combine_f1`); F1 forward LP, window, zero fill, FT, phase
(`process_f1`); real part (phase-sensitive) or magnitude (QF); optional symmetrization.
Axes: rows F1, columns F2, both highest ppm first; unreferenced like 1D (left edge =
`(O1 + SW/2)/BF`). TopSpin's COSY here was referenced (SF != BF1), the HSQC not.

F1 encoding from acqu2s `FnMODE` (1 QF, 4 States, 5 States-TPPI, 6 echo-antiecho; 2 QSEQ and
3 TPPI not supported), falling back to proc2s `MC2` when FnMODE = 0.

| Encoding | F1 interferogram | Status |
|---|---|---|
| QF (COSY) | `conj(rows)`, magnitude after F1 FT | vs TopSpin 2rr corr 0.9992 (symmetrized) |
| echo-antiecho (HSQC) | `1j * (antiecho - conj(echo))` after F2 phasing with TopSpin's own PHC0/PHC1 | corr 0.9955 |
| States | `Re(first) + 1j*Re(second)` | synthetic test only (same code path as States-TPPI) |
| States-TPPI | as States, every second increment negated | NOESY (dimethylphenylsilanol) vs TopSpin 2rr corr 0.9995 with TopSpin's settings |

(The old scratch recipe's "PHC0 - 90" and "psi = 270" are exactly the echo-antiecho formula
above; F1 PHC0 = 0 then matches TopSpin.)

Linear prediction: `linear_predict` reimplements `nmrglue.proc_lp.lp(mode="f",
method="svd")` (roots outside the unit circle moved onto it) for all columns at once, and
`process_f1` predicts only columns whose maximum exceeds 3x the median column maximum
(`LP_COLUMN_THRESHOLD`); the rest are zero filled. Same result, 5-30x faster (HSQC 1.6 s ->
0.05 s). Default: extend to 2x the increments (`lp_factor`), order 32 (TopSpin NCOEF).

Defaults (`default_settings`): QF: QSINE SSB 0 both dims, square SI (TopSpin-like), symmetrize
when homonuclear. Phase-sensitive: QSINE SSB 2, SI2 = 2 x next pow2, SI1 = 1024 (max 2048).
These reproduce TopSpin's sizes for both test sets and give corr 0.9992 (COSY) and 0.9953
(HSQC) with no TopSpin parameters at all. `settings_from_topspin(procs, proc2s)` reproduces
TopSpin's own choices (it cannot know about symmetrization: pass it).

F2 auto-phase (`auto_phase_f2`): FT of the first row pair (echo + antiecho), sign-independent
1D method (`auto_phase_mixed`, suits edited HSQC), +90 deg for echo-antiecho, then the overall
sign so the strongest cross peaks are mostly positive (edited HSQC: CH/CH3 positive, CH2
negative, as TopSpin). HSQC: 219.0/-14.8 vs TopSpin 220.2/-18.4. QF returns (0, 0). F1 phase
defaults to 0/0 (correct for these pulse programs).

`hypercomplex_f1(rows, encoding)` gives the cosine/sine F1 components (R, I), complex in F2
(echo-antiecho: R = i(echo + antiecho), I = antiecho - echo; States: R = first, I = second;
States-TPPI: both with every second increment negated). `combine_f1` = Re R + i Re I.

Magnitude in F2 (`Settings2D.magnitude_f2`, TopSpin PH_mod = 2 "mc" in F2, standard for HMBC):
sqrt(rr^2 + ir^2) with rr = F1-FT(Re R + i Re I).real and ir = F1-FT(Im R + i Im I).real.
HMBC (`hmbcetgpl3nd`, echo-antiecho, 4096 x 2048) vs TopSpin corr 0.9959; |F1 complex| gave
0.65, full four-quadrant magnitude 0.79. Defaults: pulse program starting with `hmbc` ->
magnitude, F2 SINE SSB 0, no F2 phase. Not in testdata (50 MB); validated on the
maintainer's Dec 2026 set. Heteronuclear SI1 default = 4 x next pow2(number of FIDs), 1024 to
4096 (HSQC 256 FIDs -> 1024, HMBC 512 -> 2048, as TopSpin).

F1 auto-phase (`auto_phase_f1`), homonuclear phase-sensitive only (NOESY/ROESY/TOCSY): each of
the 8 strongest F2 columns (diagonal + cross peaks along F1) phased with `auto_phase_mixed`,
median p1, then the diagonal made positive. NOESY: 89.5 / -180.0 vs TopSpin 90 / -180 (every
column agrees). Heteronuclear (one peak per column cannot fix p1) keeps its F1 phase. Defaults
for the NOESY then match TopSpin at 0.9994 with LP off (TopSpin used none; ours defaults to LP
on, corr 0.88 from the sharper F1 only). NOE cross peaks come out negative (opposite to the
diagonal), as expected for a small molecule. Session2D.auto_phase does F2 then F1.
The window has "Magnitude in F2 (HMBC style)" for any phase-sensitive data; it hides the phase
box and negative contours.

Symmetrization: keep the smaller (in size) of each point and its mirror (TopSpin `syma`); only
when homonuclear, square and both axes identical.

## 7. Known limitations

- Mixed-sign mode is chosen from the pulse program name only; a JMOD/DEPT run under an
  unusual name needs the box ticked by hand.
- Session `data_path` is absolute; a session moved to another machine relies
  on `data_path_relative`. Possible option: portable mode storing only the
  relative path (offered, undecided).
- Anonymized test data fail TopSpin's audit-trail integrity check (expected).
- Installers are unsigned (beta): Windows SmartScreen and macOS Gatekeeper warn on first
  launch (see `docs/INSTALL.md`). Installed Mac builds need macOS 14+ (numpy, scipy and
  PySide6 wheels require it).

## 8. Git and CI workflow

One-time: `git clone https://github.com/a-vreugdenhil/nmr-processing`, then
create a venv and `pip install -e ".[dev]"` (check `pyproject.toml` for the
exact extras name).

Per change (Windows cmd; **use double quotes** in commit messages):
1. `git checkout main`, `git pull`
2. `git checkout -b feature/short-name` (spelling matters; rename a wrong
   branch with `git branch -m new-name`)
3. Make or extract changes **into the repo folder**; check `git status`
4. `pytest -ra` and `ruff check .`
5. `git add -A`, `git commit -m "Message"`, `git push -u origin feature/short-name`
6. GitHub -> Pull requests tab (or the yellow "Compare & pull request"
   banner) -> create PR -> wait for the five CI checks to be green -> merge
7. Locally: `git checkout main`, `git pull`, `git branch -d feature/short-name`,
   `git fetch --prune`

If `git commit` says "nothing to commit", the files were probably extracted
to the wrong folder.

**After the version changes** (a new `__version__` in `src/nmrproc/__init__.py`, including
after pulling one), run `pip install -e ".[dev]"` again in the venv. The installed package
metadata keeps the old version until then, and `test_one_version_number_everywhere` fails
locally (CI installs fresh, so it passes there).

**One line since 17 Dec 2026:** all work goes to `main` (1D and 2D together), through a
feature branch and a pull request as above; tester builds are made from `main`. `release/0.1`
(the 1D-only beta line, Nov - Dec 2026) is **frozen** at beta 3 and receives nothing more; only
a serious bug found by a 0.1 tester before 0.2.0 beta 1 ships would justify a fix there (and
then the same fix on `main`). History: from beta 1 to beta 3 `release/0.1` held the 1D betas
while 2D was built on `main`, and every 1D fix had to be merged across; that is no longer
needed. Tags `beta-0.1.0b1`, `b2`, `b3` mark the 1D beta installers, `beta-0.2.0a1` the 2D
preview (tag names starting with `v` would trigger a public GitHub Release, so testers'
builds use `beta-...` tags and Actions -> "Run workflow" on `main`).
**What each tester version contains: `CHANGELOG.md`** (plain language; add a line there with
every user-visible change, under "Next").
PR checks: the CI runs when a PR is opened or updated, not when its base is changed; after
changing the base (Edit next to the title), close and reopen the PR to start the checks. Mistakes seen so far
(easy to fix): forgetting `git checkout -b` before committing (fix: `git checkout -b <name>`,
then `git branch -f <base> origin/<base>`), and the PR base defaulting to `main`.

CI (`.github/workflows/ci.yml`): `ruff check .` and `pytest -ra`; ubuntu and windows x
3.10/3.12 plus macos x 3.12 only (5 jobs); runs on pull requests, and on pushes only to `main`
and `release/**` (so a PR is not tested twice); 25 minute timeout; pytest
`faulthandler_timeout=240`; keep GUI tests offscreen. GitHub's macOS arm64 runners are often
short (Dec 2026: jobs "not acquired by Runner ... capacity constraints", cancelled after 15
min): that is not a test failure; rerun later, or merge when Linux and Windows pass (the
installer build still runs `--self-test` on macOS).

## 9. Releases and installers

Quick user guide: `docs/ExcaliNMR-1d-user-guide.pdf`, built by
`python docs/make_user_guide.py` (needs the `dev` extras, which include reportlab; it
screenshots the GUI offscreen from the glycan test data and clears the status bar so no
local paths appear). Text lives in `SECTIONS`; every control it names must be listed in
`UI_LABELS`, and `tests/test_user_guide.py` fails if one of those labels disappears from
`main_window.py`. **Rebuild and commit the PDF whenever the version, a label or the layout
changes** (at the latest before tagging a release).

2D quick user guide: `docs/ExcaliNMR-2d-user-guide.pdf`, built by
`python docs/make_user_guide_2d.py` in the same way (screenshot of the glycan edited HSQC,
`testdata/glycan-1d-2d/13`, zoomed, peaks picked at a 4 % lowest level and the crosshair on).
Its `UI_LABELS` are checked against `gui/window2d.py`, `MAIN_WINDOW_LABELS` against
`main_window.py`. Rebuild it whenever the 2D window or the version changes. Both guides print the version, so after a version bump
rebuild both.

Files: `packaging/nmrproc.spec` (PyInstaller, one-folder build, unused Qt modules
excluded), `packaging/windows/nmrproc.iss` (Inno Setup: per-user install, no admin,
`.nmrproc` association; **never change its AppId**), `packaging/macos/` (DMG script,
first-launch text, entitlements), `packaging/icons/` (made by
`python packaging/make_icons.py`), `packaging/release-notes.md` (text on the release
page), `docs/INSTALL.md` (tester instructions), `.github/workflows/release.yml`.

The version lives **only** in `src/nmrproc/__init__.py` (`pyproject.toml` reads it).
Versions with `a`, `b` or `rc` are published as pre-releases. History: `0.1.0b1`-`b3` (1D
betas, from `release/0.1`), `0.2.0a1` (2D preview) and **`0.2.0b1` (18 Dec 2026), the first
beta for all testers (1D and 2D), from `main`**. Next: `0.2.0b2`, ... and `0.2.0` for the first
public release (the first one published on the Releases page, with a `v` tag).
An installer replaces any earlier ExcaliNMR or nmrproc beta (same app). Rebuild both user
guides and the install guide PDF after every version change, since they print the version:
`python docs/make_user_guide.py`, `python docs/make_user_guide_2d.py`,
`python docs/make_install_guide.py`.

Tester build (as for every beta so far; nothing appears on the Releases page): merge the
version change, Actions -> "Build installers" -> "Run workflow" on `main`, download the
installers from the run's Artifacts, `git tag beta-<version>` on that commit and
`git push origin beta-<version>`, then share the installers, `CHANGELOG.md` and the three
PDFs (1D guide, 2D guide, install guide) with the testers.

Trial build (nothing published): GitHub -> Actions -> "Build installers" -> "Run
workflow" (on main). When it is green, the installers are under "Artifacts" at the
bottom of the run page. Each build runs `--self-test` on the frozen app first.

Publishing a release:
1. Set the new version in `src/nmrproc/__init__.py` via a normal branch + PR, merge.
2. `git checkout main`, `git pull`
3. `git tag v0.1.0b1` (must match the version exactly, with a `v` in front)
4. `git push origin v0.1.0b1`
5. Actions builds everything (~15 min) and creates the release with all files.
A tag that does not match `__init__.py` fails the build on purpose. If a release goes
wrong: delete it on GitHub, `git tag -d v0.1.0b1`, `git push origin --delete v0.1.0b1`,
fix, and tag again.

Builds: Windows x64, macOS arm64 (`macos-latest`) and macOS Intel (`macos-15-intel`,
optional: its failure does not block a release; GitHub supports that runner until
about August 2027).

macOS signing (later): when these repository secrets exist (Settings -> Secrets and
variables -> Actions), the Mac builds are signed with the Developer ID, notarized and
stapled automatically, and the first-launch text is left out of the DMG:
`APPLE_SIGNING_IDENTITY` ("Developer ID Application: Name (TEAMID)"),
`APPLE_CERTIFICATE_P12` (the exported .p12, base64), `APPLE_CERTIFICATE_PASSWORD`,
`APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD` (app-specific password). These steps
are untested until credentials exist; do a trial build first.

## 10. To-do (suggested order)

1. ~~1D feature adjustments, round 1~~ (done: pivot line, slider sensitivity,
   height fit, integral show/hide and boxes, J tool, integral threshold).
2. 2D: ~~engine for COSY and edited HSQC~~ and ~~first 2D window~~ (done). Next, after
   the maintainer tries the window: ~~2D session files~~, ~~cross-peak picking and export~~
   (done), ~~F1 auto-phase~~, ~~HMBC magnitude mode~~, ~~States-TPPI validated (NOESY)~~
   (done Dec 2026), ~~crosshair~~ (done Dec 2026, asked for by a 2D user: "Crosshair (X)"
   checkbox under Reference and view; grey lines from the pointer through the contour plot and
   the top and side spectra; **on** at start (2D users asked for that), then remembers the last choice while the program
   runs, and is saved in 2D sessions as `display.crosshair`; the lines are matplotlib
   `animated` artists drawn by blitting over a saved background (`draw_event`), so mouse
   moves never redraw contours; never in exported images), ~~slice (row/column) display for
   phasing~~ (done Dec 2026: "Slices: click a peak" in the Phase box; the axis spectra are
   replaced by the row and column through the nearest peak, orange, scaled symmetrically about
   zero, with dashed markers on the plot; they are redrawn from the reprocessed spectrum as the
   phase changes; slice mode stays on for further clicks until Esc; "Hide slices", choosing an
   axis spectrum or switching to magnitude brings the axis spectra back; referencing moves the
   slice position with the axes; slices are not saved in sessions), pivoted 2D phasing, ~~a short 2D user guide~~ (done Dec 2026: separate two-page
   PDF, so the 1D guide stays short for 1D-only students). A ROESY or TOCSY would still be useful. DOSY is separate
   (diffusion fitting, not 2D FT).
   Experiments (decided by maintainer): **HSQC and COSY are essential**; ROESY and
   NOESY occasionally (phase-sensitive homonuclear, States/States-TPPI, so they
   follow from a generic F1-encoding layer); DOSY occasionally (pseudo-2D: needs
   diffusion fitting, not 2D FT; plan separately). 2D opens in its own window so
   the 1D window stays uncluttered; one program, not separate 1D and 2D apps.
   Freeze a stable 1D release (0.1.x) before 2D lands (0.2).
3. ~~Better auto-phase for JMOD / mixed-sign spectra~~ (done).
4. Portable session option.
5. ~~Packaging~~ (done). Run the beta; collect feedback via GitHub issues. Get an
   Apple Developer ID (university account or fee waiver) and add the secrets.
6. ~~Short user guide for students.~~ (done)
7. **Beta 2 round (on `release/0.1`), from the maintainer's own testing (Dec 2026) and the
   release-0.1 list agreed 30 Nov - 2 Dec:**
   - ~~19F rolling baseline gave negative, variable integrals~~ (done: smooth baseline and
     checked auto-phase).
   - ~~PDF save fails in the installed app~~ (done: "No module named
     matplotlib.backends.backend_pdf"; SVG and EPS were missing too, TIFF/PNG worked.
     PyInstaller only bundled the qtagg backend. The pdf/svg/ps/agg backends and PIL TIFF/PNG
     plugins are now hidden imports in `packaging/nmrproc.spec`; a test checks the recipe, and
     `--self-test` writes TIFF, PNG, PDF and SVG, exit code 5 if any fails. Reproduced and
     verified with a local Linux PyInstaller build.)
   - ~~File > Export image...~~ (done: `gui/image_export.py`, Ctrl+E; TIFF/PNG/PDF/SVG,
     150/300/600 dpi or custom, size in cm or inches (default 17 x 10 cm), plot only on white,
     TIFF LZW; the on-screen figure is resized only while writing). ~~Same in the 2D window~~
     (done on main, Dec 2026: File > Export image, Ctrl+E, default 17 x 15 cm; contours and
     axis spectra as zoomed).
   - ~~Referencing from TopSpin on load; 19F/29Si standard references; per-nucleus processing
     defaults; INEPT as mixed-sign~~ (done Dec 2026; see section 4).
   - ~~Test on real 13C{1H}, 19F{1H} and 29Si data~~ (done 8 Dec: auto-phase agrees with
     TopSpin). Still wanted: DEPT-135, and a 29Si spectrum with the glass/probe hump.
   - ~~When merging `release/0.1` into `main`: align the 2D window's 1D traces with the new
     1D referencing~~ (done: 2D axes start from TopSpin's referencing; traces follow the 2D
     axes).
   - Wishlist after beta 2: multiple 1D windows. ~~Nanalysis benchtop JCAMP-DX FIDs~~ and
     ~~Varian data~~ (done on `main`, Dec 2026; see section 11).
8. **Beta 3 (0.1.0b3, Dec 2026, tag `beta-0.1.0b3`):** first build named ExcaliNMR (icon,
   splash, GPL-3.0-or-later), plus the Home-button fix: matplotlib's Home returned to the first
   view the toolbar remembered (after opening a session, the saved zoom). `gui/toolbar.py`
   `PlotToolbar` makes Home call the window's full view (`MainWindow.reset_view`; in the 2D
   window `refresh(reset_view=True)`), keeping Back/Forward history; tests in
   `tests/test_home_button.py` (1D and 2D). Merged into `main` locally (version line and 1D
   guide PDF conflict: kept `main`'s 0.2.0a1, rebuilt the guide).

9. **One line and 0.2.0 beta 1 (Dec 2026).** ~~Varian and JCAMP-DX reading~~ (#34).
   ~~Multiple 1D windows~~ (`gui/windows.py`: File > New window / Close window, Window menu with
   arrange stacked / side by side and linked zoom for the same nucleus, Quit asks every window,
   Finder and extra command-line files open in an empty or new window; the registry keeps
   windows it opened and every 2D window alive, others are listed by weak reference).
   ~~2D Flip 180°~~ (F2 zero order; for edited HSQC that opens upside down). ~~CHANGELOG.md~~
   and the one-line workflow (section 8). Next: build 0.2.0b1 from `main` and check the
   installers by hand on Windows and a Mac (open 1D, 2D, Varian and JCAMP data; New window;
   Quit with unsaved work), then publish to the testers.
10. Later: pivoted 2D phasing; ROESY, TOCSY, DEPT-135, 31P{1H} and 29Si (glass hump) from the
    16 Dec data checked against TopSpin; portable sessions; Mac signing; arrayed experiments
    (T1, `multi_zgvd`, DOSY), first recognised, then fitted; overlaid or stacked spectra in one
    plot if testers ask.

## 11. Varian / Agilent and JCAMP-DX data (Dec 2026)

Moved up from the wishlist once real data arrived (maintainer's `Testdata` folder, kept out of
the repository: Inova 500, VnmrJ, 2021: ethyl benzoate, butyl iodide and 2-chloropyridine with
PROTON, CARBON, gCOSY, gHSQC, gHMBC; a 19F; two Nanalysis 60 19F JCAMP-DX files).
`tests/test_varian_jcamp.py` builds synthetic files with known peaks; with
`NMRPROC_EXTRA_TESTDATA` pointing at the `Testdata` folder it also checks the real data.

Opening: File > Open experiment folder takes a Varian `.fid` folder like a Bruker one; File >
Open JCAMP-DX file (or drag and drop, or the command line) takes `.dx`/`.jdx`. Sessions may
point to a JCAMP-DX file. The 2D window lists the other `.fid` folders beside a Varian 2D
experiment as axis spectra.

Varian, what was found and how it is handled:
- **Frequency sense:** Varian FIDs give a spectrum mirrored about the carrier with the Bruker
  transform (CDCl3 at 143 instead of 77 ppm), so they are conjugated on reading.
- **Referencing:** VnmrJ's `rfl`/`rfp` give the frequency of 0 ppm (equal to `reffrq`); it
  becomes `bf_mhz`, so data open as referenced in VnmrJ (this facility: CDCl3 13C at 77.0).
- **`lsfid`** (negative on 13C and 19F: zeros put in front) is applied, leaving little first-order
  phase. VnmrJ's `rp`/`lp` are not used: they do not map onto the TopSpin convention after
  conjugation and `lsfid`; auto-phase does better.
- **DC offset:** removed when `dcg='cdc'` (VnmrJ's default), from the last 1/16 of the FIDs,
  averaged over all increments for 2D (each phase-cycle step separately). Per-FID correction put a
  stripe at the carrier in short gHSQC FIDs whose tails still hold signal. The gCOSY offset is
  large (single scan per increment). A small spike at the carrier remains in the 1D spectra: a
  transmitter glitch in the data, not a DC offset.
- **2D:** the FIDs of each increment (`phase=1,2`, arrayed fastest) are combined with VnmrJ's
  `f1coef` (complex coefficients: first half makes the cosine component, second half the sine)
  into a States pair; `rp1` (180 for gHSQC) is applied as a rotation of the pair. gCOSY
  (`phase=1`) is magnitude ("qf"). F1 nucleus and carrier from `refsource1`.
- **Second decoupler:** on this Inova `dn2` = `dn` = C13, and the gHSQC/gHMBC pulse 13C on the
  second decoupler. In the June 2021 ethyl benzoate runs `dof2` was 0 while `dof` was not, and
  VnmrJ's F1 axis (from `dfrq`) is off by the difference (HSQC -19.8 ppm, HMBC +10.3 ppm); with
  `dfrq2` as carrier every cross peak matches the 1D 13C within 0.1 ppm. Rule
  (`_second_decoupler_carrier`): when `dn2` = `dn` and `dfrq2` differs from `dfrq`, the F1
  carrier is `dfrq2` (0 ppm kept). Worth confirming with the facility.
- **Edited gHSQC** (`mult=2`): CH2 negative. The overall sign comes from the existing rule
  (strongest cross peaks positive), which fails for butyl iodide (three CH2, one CH3): it opens
  upside down; F2 zero order +180 fixes it. Same limitation for Bruker data.

F2 auto-phase for heteronuclear 2D (`auto_phase_f2`, all vendors): the first increment of a
gradient HSQC with 4 scans is mostly noise, and the old method gave p1 of -174, +375 and -274
for three near-identical Varian runs. Now `f2_phase_from_cross_peaks` transforms F1 first,
sums rr + i*ir over the points inside cross peaks (10 % of the tallest, dilated) into one F2
trace with the signal to noise of the whole spectrum, and phases that with the mixed-sign 1D
method (p1 -82, -100, -72; glycan HSQC within 5 degrees of TopSpin). Homonuclear data keep the
first-increment method. `is_hmbc` now matches "hmbc" anywhere in the name (gHMBC).

JCAMP-DX: Nanalysis writes TopSpin-style labels ($BF1 = $SF = 0 ppm frequency, $SFO1, $O1,
$SWH, $WDW, $LB, $PHC0/1); standard labels (.OBSERVE FREQUENCY, $O1P, FACTOR/DELTAX for the
dwell) also work, and a Bruker digital filter ($GRPDLY or $DECIM/$DSPFVS) is removed. A
processed spectrum (real part only) is rebuilt into its FID (causal inverse FT: exact), so the
1D window can rephase, reference, integrate and pick it; it opens with no window function.
The FID is read as stored (Bruker sense, no conjugation): the two files available are of
different samples, so this is not yet confirmed; the next Nanalysis set should include the
instrument's processed spectrum of the same FID. Only 1D; no Varian or JCAMP arrays (refused
with a message).

