# PhoneImporter

[日本語](README.ja.md)

A Windows app for copying camera photos and videos from an Android phone to the PC.
It prepares photos for [FolderSorter](../FolderSorter). It runs on low-end PCs (Celeron, 8 GB RAM) and needs no Python on the target PC.

<img src="../docs/images/phoneimporter.png" width="720" alt="import screen">

## Flow

1. Start the app.
2. If no phone is connected, the app shows step-by-step instructions. Step 3 branches: A if the phone asks to allow access, B if it does not (change the USB mode from the notification or from Settings). It detects the phone automatically and moves to the next screen.
3. Photos are grouped by date, newest first. Check the days to import.
4. Press "パソコンに取り込む", choose the destination folder in `WORK_DIR`, and confirm.
5. Photos are copied. The phone keeps its photos.

## Features

- Detects the phone every few seconds. Shows what to check if the phone is found but cannot be read (locked, access not allowed, or not in file transfer mode).
- Reads only the `DCIM` folder. `Camera` is selected by default. Other folders such as `Screenshots` can be selected manually.
- Photos: jpg, jpeg, png, webp. Videos: mp4, mov, 3gp, m4v, mkv, webm. HEIC is ignored.
- Dates come from the file name (for example `IMG_20261017_123456.jpg`), or from the modified date.
- Each day shows a few sample thumbnails. "この日をすべて見る" shows all of them after a confirmation, because it takes time.
- Import record (can be turned off): imported days show "✓ 取り込み済み" and are skipped next time.
- The destination is chosen each time. A new folder can be created there.
- Same file name in the destination: saved as `name_YYYYMMDD_HHMMSS.ext`. Nothing is overwritten.

## Deleting photos from the phone

"スマホから削除…" opens a separate screen. It is designed to be safe:

- Only photos whose PC copy exists and has the same size can be selected.
- Two confirmations are required.
- Each photo is first moved to the PC and its size is checked again. If it does not match, it is kept in `data/スマホから退避`.
- If the import record is off, only photos imported in the current session can be deleted.

## Notes

- The phone's USB mode cannot be changed from the PC. The user must select "File transfer" on the phone.
- Speed is a few photos per second on a Celeron PC.
- FolderSorter does not handle videos. Imported videos stay in the destination folder.

## For administrators

Open **⚙ 設定** (Settings). A confirmation dialog appears first.

- 「仕分け前の写真の置き場所」: PhotoSorter's temporary folder. It is shown at the top of the destination list and selected by default. On first launch it is read from `../PhotoSorter/config/settings.json`.
- `WORK_DIR`: set the same folder as FolderSorter. On first launch, if `../FolderSorter/config/settings.json` exists, its `WORK_DIR` is used.
- Text size: 標準 (100%), 大きめ (125%, default), 特大 (150%). Takes effect after restarting the app.
- Import record on or off, and clearing the record
- Videos on or off
- Number of sample thumbnails per day

### Folder layout

```
PhoneImporter/
  PhoneImporter.exe
  _internal/                  program files (do not edit)
  config/settings.json        settings
  data/取り込み記録.json        import record
  data/操作ログ.csv            operation log
  data/エラーログ.txt          technical details for troubleshooting
  data/スマホから退避/          photos kept for safety during deletion
  data/_一時/, data/_縮小画像/   temporary files (cleared on start and exit)
```

## Build

On a Windows PC with Python 3.10 or later:

```
build.bat
```

Copy the whole `dist/PhoneImporter` folder to the target PC and run `PhoneImporter.exe`.
Placing it next to `FolderSorter` lets it pick up the same `WORK_DIR`.

### Run from source

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python phone_importer.py
```

### Fake phone mode (for development)

Set `PHONEIMPORTER_FAKE` to a folder that contains `DCIM/Camera/...`. The app treats the folder as a phone. This works without Windows.

```
set PHONEIMPORTER_FAKE=C:\test\fakephone
python phone_importer.py
```

## License

MIT. See [LICENSE](LICENSE).
The built app includes third-party software. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
