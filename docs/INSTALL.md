# Installing ExcaliNMR (beta)

During the beta, the installers are shared with testers directly (for example in a Teams
channel); public versions will be on the
[Releases page](https://github.com/a-vreugdenhil/nmr-processing/releases). The beta is not yet
signed by Microsoft or Apple, so both systems warn you the first time. The steps below are
needed **once**; after that ExcaliNMR starts normally.

## Windows 10 and 11

1. Download `ExcaliNMR-<version>-windows-setup.exe` and double-click it.
2. If a blue box says **"Windows protected your PC"**: click **More info**, then
   **Run anyway**.
3. Follow the installer. It installs for your account only, so no administrator password is
   needed. Tick "Open .nmrproc session files with ExcaliNMR" (recommended).
4. Start ExcaliNMR from the Start menu.

If your computer does not allow installers (for example a managed lab PC), download
`ExcaliNMR-<version>-windows-portable.zip` instead, right-click it > **Extract All**, open the
extracted folder and double-click `ExcaliNMR.exe`.

To remove ExcaliNMR: Settings > Apps > Installed apps > ExcaliNMR > Uninstall.

## macOS (14 Sonoma or newer)

1. Check your Mac's chip: Apple menu > **About This Mac**. "Apple M1/M2/M3/M4…" →
   download the `macos-arm64.dmg`; "Intel" → download the `macos-intel.dmg`.
2. Double-click the `.dmg`. In the window that opens, drag **ExcaliNMR** onto **Applications**.
3. Open your **Applications** folder and double-click **ExcaliNMR**.
   macOS says it cannot verify ExcaliNMR. Click **Done** (not "Move to Trash").
4. Open **System Settings > Privacy & Security**, scroll down to **Security**, and next to
   "ExcaliNMR was blocked…" click **Open Anyway**.
5. Click **Open Anyway** again and enter your Mac login password.

ExcaliNMR opens, and from now on it starts normally from Applications or Launchpad. You can eject
the disk image ("ExcaliNMR" in the Finder sidebar) and delete the `.dmg`.

To remove ExcaliNMR: drag it from Applications to the Trash.

## Updating

Download and install the new version the same way. On Windows the installer replaces the old
version; on a Mac, replace ExcaliNMR in Applications when asked. Your session files are not
affected.

**The program was called nmrproc in the first betas.** On Windows, installing ExcaliNMR replaces
it (your Start-menu entry is renamed). On a Mac, install ExcaliNMR as above, then drag the old
**nmrproc** from Applications to the Trash. Saved `.nmrproc` session files open in ExcaliNMR.

## Getting started

The two-page [quick user guide](ExcaliNMR-1d-user-guide.pdf) shows how to open a
spectrum, phase it, pick peaks, integrate and measure J couplings; the
[2D quick user guide](ExcaliNMR-2d-user-guide.pdf) does the same for COSY, HSQC, HMBC and
NOESY spectra. What each version added: [What's new](../CHANGELOG.md).

## Problems?

- In ExcaliNMR, **Help > Report a problem** opens a problem-report form in your browser (a free
  GitHub account is needed) and copies your version details to paste into it.
- If ExcaliNMR shows an "unexpected error" message, the details are saved in a log file:
  **Help > Show error log folder**. Please attach `nmrproc.log` to your report.
