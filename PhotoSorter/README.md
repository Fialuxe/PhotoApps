# PhotoSorter
<img width="1100" height="750" alt="preview" src="https://github.com/user-attachments/assets/c54330fa-32d3-4275-b539-08e6c9fd2158" />


[日本語](README.ja.md)

A simple Windows app for sorting photos into folders with one click.
It runs on low-end PCs (Celeron, 8 GB RAM) and needs no Python on the target PC.

## Features

- Shows every photo in the temporary folder (`TMPSAVE_PATH`), one at a time.
- Supported formats: png, jpg, jpeg, webp. HEIC is not supported.
- Up to 8 sort buttons. Each button shows an image, or text if no image is set.
- Skip, delete, rotate, and undo.
- Zoom with the mouse only. Keyboard shortcuts are also available.
- Resizable window.

## For users

| Action | Mouse | Keyboard |
|---|---|---|
| Zoom in 2x at a point | Left click | `+` |
| Zoom out | Right click | `-` |
| Fit to window | Double click | `F` / `0` |
| Zoom | Wheel | |
| Pan | Drag | |
| Sort | Sort button | `1` to `8` |
| Skip | Skip button | `S` / `Space` |
| Delete | Delete button | `Delete` |
| Undo | Undo button | `Ctrl+Z` / `Backspace` |
| Rotate right / left | Rotate buttons | `R` / `L` |
| Reload | Reload button | `F5` |
| Help | Help button | `F1` |

## Behavior

- If a file with the same name exists in the destination, the photo is saved as `name_YYYYMMDD_HHMMSS.ext`. Nothing is overwritten.
- Delete moves the photo to the trash folder. It is not erased.
- Rotation is written to the file when the photo is sorted. The original is kept in `trash/回転前の元画像`.
- Undo works any number of times until the app is closed.
- All moves, deletes and undos are recorded in `data/操作ログ.csv`.

## For administrators

Open **⚙ 設定** (Settings) at the top right. A confirmation dialog appears first.

You can set:

- Temporary folder and trash folder
- Label, destination folder, image, text color, background color and font size of each button
- Button height
- Image quality used when saving rotated photos

Relative paths are relative to the app folder.
Selected button images are copied into `config/icons`.

### Folder layout

Created automatically on first launch.

```
PhotoSorter/
  PhotoSorter.exe
  _internal/                 program files (do not edit)
  config/settings.json       settings
  config/settings.json.bak   previous settings
  config/icons/              button images
  config/window.ini          window size
  data/一時保存/              photos to sort (TMPSAVE_PATH)
  data/仕分け済み/<label>/    destinations
  data/ゴミ箱/                deleted photos
  data/操作ログ.csv           operation log
```

## Build

On a Windows PC with Python 3.10 or later:

```
build.bat
```

Copy the whole `dist/PhotoSorter` folder to the target PC and run `PhotoSorter.exe`.
Do not run the exe inside `build/`. That folder contains intermediate files only.

On first launch, Windows SmartScreen may show a blue warning. Click "More info", then "Run anyway".

### Run from source

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python photo_sorter.py
```

## License

MIT. See [LICENSE](LICENSE).
The built app includes third-party software. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
