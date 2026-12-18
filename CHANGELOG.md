# What's new in ExcaliNMR

Each tester version and what it added, in plain language (suitable for passing on to
testers). Newest first. The technical record is in `DEVELOPMENT.md`.

Since December 2026 there is one program and one line of development (`main`), with 1D and 2D
together. Earlier betas came from two lines: the 1D betas (0.1) and a 2D preview (0.2.0a1).

## Next

(Add each change users will notice here.)

## 0.2.0 beta 1 (18 December 2026)

The first beta for everyone: the 1D program the 0.1 testers know, with 2D processing in the
same program.

**For 1D users (new since 0.1.0 beta 3)**

- **Several spectra at once.** File > New window (Ctrl+N) opens another window; each has its
  own spectrum, settings, integrals and session file. The new **Window** menu switches between
  windows, arranges them **stacked** (to compare spectra on the same ppm scale) or **side by
  side**, and can **link the zoom**: windows showing the same nucleus then follow each other.
  File > Close window (Ctrl+W); File > Quit closes every window and asks about unsaved work.
  Files double-clicked in the Mac Finder open in a new window rather than replacing your work.
- **Varian / Agilent data** (VnmrJ): choose the experiment's `.fid` folder with File > Open
  experiment folder. Opens with the referencing set on the spectrometer.
- **JCAMP-DX files** (`.dx`, `.jdx`, for example from a Nanalysis benchtop NMR): File > Open
  JCAMP-DX file. Raw FIDs are processed as usual; spectra already processed on the instrument
  open as they are and can still be rephased, referenced and integrated.
- **2D data** (below) open in a window of their own when you choose a 2D experiment folder;
  the 1D window stays as it is.

**For 2D users (new since the 0.2.0a1 preview)**

- Everything in the 1D list above, and the new name, icon and start-up screen of beta 3.
- **Varian 2D:** gCOSY, gHSQC (edited: CH2 negative) and gHMBC.
- **Flip 180°** in the Phase box turns the spectrum upside down: an edited HSQC whose cross
  peaks are mostly CH2 can open with CH2 positive; one click puts CH/CH3 positive again.
- **Better automatic F2 phase for HSQC-type spectra**, using the whole spectrum: weak data
  (few scans per increment) now phase correctly.
- The Window menu is in the 2D window too; a 2D window stays open when the 1D window that
  opened it is closed.
- Home in the 2D toolbar shows the whole spectrum again (as fixed for 1D in beta 3).

## 0.1.0 beta 3 (15 December 2026), 1D

- New name **ExcaliNMR** (was nmrproc), new icon and a start-up screen. Saved `.nmrproc`
  sessions still open.
- The Home button shows the whole spectrum (after opening a session it went back to the saved
  zoom).
- Licence changed to GPL-3.0-or-later.

## 0.2.0 alpha 1 (December 2026), first 2D preview

- 2D processing in its own window: COSY, HSQC (including edited), HMBC (magnitude), NOESY and
  ROESY; contour levels, axis spectra, referencing, cross-peak picking and export, sessions,
  image export, a crosshair (X) and 1D slices for phasing.
- A short 2D user guide.

## 0.1.0 beta 2 (December 2026), 1D

- Opens with TopSpin's referencing and line broadening when the data were processed there;
  standard references for 19F (CFCl3, C6F6, TFA, PhCF3) and 29Si (TMS).
- JMOD, APT, DEPT and INEPT: automatic phasing that keeps negative peaks negative, labels for
  negative peaks, Flip 180°.
- 19F spectra with rolling baselines: a new "Smooth curve" baseline correction; integrals
  much closer to the expected ratios.
- File > Export image: TIFF, PNG, PDF or SVG at 150, 300 or 600 dpi; PDF export in the
  installed program fixed.

## 0.1.0 beta 1 (November 2026), 1D

- First beta: open Bruker 1D data, window functions, zero filling, automatic and manual
  phasing, baseline correction, referencing, peak picking, integration, J couplings; save and
  reopen sessions; CSV export of spectra, peaks, integrals and couplings; quick user guide.
