# Third-party notices

The built application (`dist/PhoneImporter`) bundles the following software.
The source code in this repository is MIT licensed. These components keep their own licenses.

| Component | License | URL |
|---|---|---|
| Qt for Python (PySide6, shiboken6) and Qt 6 | LGPL-3.0 | https://www.qt.io/qt-for-python |
| pywin32 | PSF License | https://github.com/mhammond/pywin32 |
| comtypes | MIT | https://github.com/enthought/comtypes |
| Python | PSF License | https://www.python.org |
| PyInstaller bootloader | GPL-2.0 with bootloader exception | https://pyinstaller.org |

## LGPL notes for PySide6 / Qt

- The app is built in one-folder mode. Qt and PySide6 are shipped as separate replaceable DLLs and Python modules inside `_internal/`.
- Users may replace these libraries with modified versions.
- The full license texts are included in the PySide6 package (`_internal/PySide6/` after build) and at https://www.gnu.org/licenses/lgpl-3.0.html
- The Qt source code is available at https://download.qt.io/official_releases/qt/
