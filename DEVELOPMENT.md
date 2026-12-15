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
| 2D processing | **Not implemented**; recipes proven in scratch (section 6) |
| Packaging: PyInstaller app, Windows installer, macOS DMG, release workflow | Done (unsigned beta; Mac signing ready but needs Apple credentials) |
| macOS testing on real student machines | Not started |
| User guide (`docs/ExcaliNMR-1d-user-guide.pdf`) | Done (1D) |

Test suite: about 290 tests, about 1.5 minutes. Run `pytest -ra`.

## 3. Architecture

`src/nmrproc/` (src layout, setuptools, Python >= 3.10). Dependencies: numpy,
scipy, matplotlib, nmrglue; GUI adds PySide6.

**The engine never imports the GUI.** All numerics live outside `gui/`.

| Module | Role |
|---|---|
| `data.py` | `FID`, `Spectrum` dataclasses |
| `io.py` | `load_bruker`, `load_fid_1d`, `read_proc_params`, `load_processed_1d` (TopSpin's own result, used for validation) |
| `processing.py` | apodization (`exponential`, `gaussian`, `sine`/`qsine`, `none`; `WINDOWS`), `zero_fill`, `fourier_transform`, `phase_correct`, `ppm_axis`, `process_1d(...)`, `set_reference`, `estimate_noise` |
| `phasing.py` | `auto_phase` (ACME entropy minimization), `auto_phase_mixed` (minimum absolute real intensity, sign-independent), `is_mixed_sign_experiment` |
| `baseline.py` | `find_baseline_points`, `fit_baseline` (Chebyshev), `smooth_baseline` (Whittaker), `correct_baseline(method=...)`, `baseline_noise`, `METHODS`, `FLEXIBILITY_CHOICES` |
| `peaks.py` | `Peak`, `pick_peaks` (prominence + SNR, parabolic interpolation; `negative=True` also finds downward peaks) |
| `integration.py` | `Integral`, `integrate`, `normalize_integrals`, `find_integral_regions`, `integral_trace` |
| `coupling.py` | `Coupling`, `Multiplet`, `nearest_line`, `multiplet_lines`, `analyse_multiplet` (d/t/q/quint/sext/sept and dd), `hz_per_point` |
| `export.py` | `peaks_to_csv`, `integrals_to_csv`, `couplings_to_csv`, `spectrum_to_csv` (columns `ppm,intensity`) |
| `anonymize.py` | strips names from TopSpin headers and audit trails (test data only) |
| `gui/app.py` | `main`; accepts a data folder or a `.nmrproc` file as argument; macOS Finder file-open events; `--self-test FOLDER` (used by the release workflow; also writes every image format) |
| `gui/support.py` | version details, GitHub links, error log (`nmrproc.log` in the per-user app data folder), crash dialog |
| `gui/main_window.py` | `MainWindow`: tabs, interaction modes, sessions, exports |
| `gui/session.py` | `Settings`, `Region`, `Session`, `COMMON_REFERENCES`, `snapshot()` for unsaved-change tracking |
| `gui/sessionfile.py` | `save_session`, `read_session_file`, `resolve_data_path`, `apply_session_data`, `SessionFileError` |
| `gui/widgets.py` | `SliderSpin` |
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

Session files (`.nmrproc`, JSON, `version: 1`): settings, reference value,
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

## 6. 2D findings (scratch only; implement from these)

Both reproduce TopSpin's `2rr` (Pearson correlation measured on current data).

Shared helper: `ft(x, ax) = roll(flip(fftshift(fft(x, axis=ax))), 1)`.
Window `sine(n, ssb, p) = sin(start + (pi - start)*arange(n)/n)**p`, with
`start = pi/ssb if ssb >= 2 else 0` (`p=2` is qsine).

**COSY (cosygpppqf, QF/magnitude): corr 0.9992**
1. Remove digital filter. QSINE (ssb 0, p 2) in both dims; zero-fill F2 to SI.
2. FT along F2.
3. Forward linear prediction in F1: 128 -> 256 points (SVD, order 32;
   `nmrglue.proc_lp.lp(..., mode="f", append="after", method="svd")`).
4. QSINE window on F1, zero-fill to SI1, FT along F1.
5. Magnitude, flip F1 and `roll(1)`, symmetrize with `min(m, m.T)`.

**Edited HSQC (echo-antiecho): corr 0.9954**
1. Remove digital filter. F2 sine-bell power 2 with ssb 2; zero-fill to SI2; FT.
2. Phase F2 using procs PHC0 (220.16) minus 90 deg, and PHC1 (-18.42).
3. Rows interleaved: `a = x[0::2]`, `b = x[1::2]`.
   `A = Re(a + b)`, `B = Re(exp(1j*psi)*(b - a))`, `psi = 270` (or 90 with
   F1 flip + `roll(1)`). Complex F1 signal = `A + iB`.
4. Forward LP in F1 to full row count, sine^2 window, zero-fill to SI1, FT F1.
   No extra shifts needed for `psi = 270`.

The proven scratch script is not in the repo; rebuilding it from the above
and checking correlation against `pdata/1/2rr` (via
`nmrglue.bruker.read_pdata`) is the first 2D test to write.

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

CI (`.github/workflows/ci.yml`): `ruff check .` and `pytest -ra`; ubuntu and windows x
3.10/3.12 plus macos x 3.12 only (5 jobs); runs on pull requests, and on pushes only to `main`
and `release/**` (so a PR is not tested twice); 25 minute timeout; pytest
`faulthandler_timeout=240`; keep GUI tests offscreen. GitHub's macOS arm64 runners are often
short (Dec 2026: jobs "not acquired by Runner ... capacity constraints", cancelled after 15
min): that is not a test failure; rerun later, or merge when Linux and Windows pass (the
installer build still runs `--self-test` on macOS).
Action versions (Dec 2026, for GitHub's move from Node.js 20 to 24): `actions/checkout@v6`,
`actions/setup-python@v6`, `actions/upload-artifact@v7`, `actions/download-artifact@v8`.
`download-artifact` is only used by the `release` job (on `v*` tags), so its first real test is
the first public release: if that job fails, look there first (v8 fails on a checksum mismatch
instead of warning).

## 9. Releases and installers

Quick user guide: `docs/ExcaliNMR-1d-user-guide.pdf`, built by
`python docs/make_user_guide.py` (needs the `dev` extras, which include reportlab; it
screenshots the GUI offscreen from the glycan test data and clears the status bar so no
local paths appear). Text lives in `SECTIONS`; every control it names must be listed in
`UI_LABELS`, and `tests/test_user_guide.py` fails if one of those labels disappears from
`main_window.py`. **Rebuild and commit the PDF whenever the version, a label or the layout
changes** (at the latest before tagging a release).

Files: `packaging/nmrproc.spec` (PyInstaller, one-folder build, unused Qt modules
excluded), `packaging/windows/nmrproc.iss` (Inno Setup: per-user install, no admin,
`.nmrproc` association; **never change its AppId**), `packaging/macos/` (DMG script,
first-launch text, entitlements), `packaging/icons/` (made by
`python packaging/make_icons.py`), `packaging/release-notes.md` (text on the release
page), `docs/INSTALL.md` (tester instructions), `.github/workflows/release.yml`.

The version lives **only** in `src/nmrproc/__init__.py` (`pyproject.toml` reads it).
Use `0.1.0b1`, `0.1.0b2`, ... for betas and `0.1.0` for the first release; versions with
`a`, `b` or `rc` are published as pre-releases.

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
2. 2D engine (`processing2d.py` or similar): COSY and edited HSQC from
   section 6, with tests against `pdata/1/2rr`; then contour GUI, 2D phasing,
   peak picking. Linear prediction should be a visible option, default on.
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
     TIFF LZW; the on-screen figure is resized only while writing). Same in the 2D window
     later (on main).
   - ~~Referencing from TopSpin on load; 19F/29Si standard references; per-nucleus processing
     defaults; INEPT as mixed-sign~~ (done Dec 2026; see section 4).
   - ~~Test on real 13C{1H}, 19F{1H} and 29Si data~~ (done 8 Dec: auto-phase agrees with
     TopSpin). Still wanted: DEPT-135, and a 29Si spectrum with the glass/probe hump.
   - When merging `release/0.1` into `main`: the 2D window's 1D traces come from `Session`,
     which now applies TopSpin's referencing; give the 2D axes TopSpin's referencing too (SR
     from procs and proc2s) or clear the 1D reference in `Session2D.trace_1d`, so traces and
     contours stay aligned.
   - Wishlist after beta 2: multiple 1D windows; Nanalysis benchtop JCAMP-DX FIDs.
8. **Beta 3 (0.1.0b3, Dec 2026, tag `beta-0.1.0b3`):** first build named ExcaliNMR (icon,
   splash, GPL-3.0-or-later), plus the Home-button fix: matplotlib's Home returned to the first
   view the toolbar remembered (after opening a session, the saved zoom). `gui/toolbar.py`
   `PlotToolbar` makes Home call the window's full view (`MainWindow.reset_view`; in the 2D
   window `refresh(reset_view=True)`), keeping Back/Forward history; tests in
   `tests/test_home_button.py`.
