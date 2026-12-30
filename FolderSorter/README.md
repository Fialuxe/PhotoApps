# FolderSorter

[日本語](README.ja.md)

A Windows app for sorting the photos in a folder into its subfolders.
It runs on low-end PCs (Celeron, 8 GB RAM) and needs no Python on the target PC.

<img src="../docs/images/foldersorter_home.png" width="720" alt="folder list">

<img src="../docs/images/foldersorter_sort.png" width="720" alt="sorting screen">

## How it works

```
WORK_DIR\                       depth 0
  2026_Aぐみ\                   depth 1 (the folder you choose)
    IMG_001.jpg                  <- photos to sort
    巨峰\                        depth 2 (destination)
      IMG_002.jpg                <- not sorted here
```

1. Choose a folder from the cards on the first screen.
2. Photos directly inside it are shown one at a time.
3. Click a destination button to move the photo into that subfolder.
4. Click "中へ ▸" on a button to sort inside that subfolder. The path at the top shows where you are. Click any part of it to go back.

## Features

### Folder screen

- Folders are grouped by fiscal year (the 4 digits at the start of the name). The newest year is shown first.
- Within a year, folders follow the class order set in Settings.
- The year buttons at the top jump to each year.
- "＋ 新しいフォルダ" creates one folder.
- "新年度用フォルダ作成" creates class folders for a chosen year at once, for example `2027_Aぐみ`, `2027_Bぐみ`. Existing folders are skipped.
- Folders whose photos are all sorted show "✓ 分類済み" with a preview from their subfolders.
- "削除" on a card moves the folder to the trash after confirmation. Undo restores it.

### Sort screen

- Supported formats: png, jpg, jpeg, webp. Photos whose names start with "." are included.
- Destination buttons are detected automatically. Each shows the folder name over its newest photo.
- 8 buttons per page. Use ◀ ▶ to switch pages.
- The "＋ 追加" slot creates a new subfolder. New folders are added at the end.
- Skip, delete, rotate, and undo.
- Color correction: "軽め" (light, fast) and "しっかり" (thorough, for printing). Hold "補正前を見る" to compare.
- Zoom with the mouse only. Keyboard shortcuts are also available.
- Each screen shows a one-line hint. "使い方" opens a help table organized by what the user wants to do.

## Controls

| Action | Mouse | Keyboard |
|---|---|---|
| Zoom in 2x at a point | Left click | `+` |
| Zoom out | Right click | `-` |
| Fit to window | Double click | `F` / `0` |
| Zoom | Wheel | |
| Pan | Drag | |
| Next photo | ▶ on the right of the photo, or "分類せず 次へ ▶" | `→` / `Space` / `S` |
| Previous photo | ◀ on the left of the photo | `←` |
| Sort | Destination button | `1` to `8` |
| Switch button page | ◀ ▶ | `PageUp` / `PageDown` |
| New folder | ＋ 追加 | `Ctrl+N` |
| Up one folder | Path at the top | `Alt+Up` |
| Delete | Delete button | `Delete` |
| Undo | Undo button | `Ctrl+Z` / `Backspace` |
| Rotate right / left | Rotate buttons | `R` / `L` |
| Show before correction | Hold "補正前を見る" | Hold `H` |
| Reload | Reload button | `F5` |
| Help | Help button | `F1` |

## Behavior

- If a file with the same name exists in the destination, the photo is saved as `name_YYYYMMDD_HHMMSS.ext`. Nothing is overwritten.
- Delete moves the photo to `data/ゴミ箱` next to the app. It is not erased.
- Rotation and color correction are written to the file when the photo is sorted. The original is kept in `data/退避/編集前の元画像`.
- "しっかり" asks for confirmation before it is turned on. It takes a few seconds per photo.
- Undo works any number of times until the app is closed, across folders. It also covers folder creation and deletion.
- Undoing a folder creation removes the folder only if it is still empty.
- All operations are recorded in `data/操作ログ.csv`.

### Excluded folders

Folders are not shown as destinations or on the first screen if:

- the name starts with `.`, `_` or `$`
- the name contains `ゴミ箱`
- the folder has the hidden or system attribute

Mac resource files (`._name`) are skipped. Other photos whose names start with `.` are included.

## Color correction

| Mode | Time (12 MP, Celeron) | Steps |
|---|---|---|
| 軽め | about 1 s | levels, saturation, slight contrast |
| しっかり | several seconds | levels, white balance from neutral pixels, shadow lift for dark photos, local contrast on midtones, vibrance, print sharpening |

Every step has an upper limit so that photos are not broken.
White balance uses only near-neutral pixels, so photos full of vivid purple or orange objects keep their colors.
Strength can be changed in Settings.

## For administrators

Open **⚙ 設定** (Settings) on the first screen. A confirmation dialog appears first.

You can set:

- `WORK_DIR`
- Classes for "新年度用フォルダ作成" (add, rename, delete, reorder)
- Folder name format. `{year}` becomes the year and `{class}` becomes the class name. Default: `{year}_{class}`
- Button height, font size and text color
- Strength of "軽め" and "しっかり"
- Image quality used when saving edited photos

Relative paths are relative to the app folder.

### Folder layout

Created automatically on first launch.

```
FolderSorter/
  FolderSorter.exe
  _internal/                    program files (do not edit)
  config/settings.json          settings
  config/settings.json.bak      previous settings
  config/window.ini             window size
  data/作業フォルダ/             default WORK_DIR
  data/ゴミ箱/                   deleted photos and folders
  data/退避/編集前の元画像/       originals of rotated or corrected photos
  data/操作ログ.csv              operation log
```

## Build

On a Windows PC with Python 3.10 or later:

```
build.bat
```

Copy the whole `dist/FolderSorter` folder to the target PC and run `FolderSorter.exe`.
Do not run the exe inside `build/`. That folder contains intermediate files only.

On first launch, Windows SmartScreen may show a blue warning. Click "More info", then "Run anyway".

### Command-line option

`FolderSorter.exe --open <folder>` opens that folder directly. PhotoHub uses this.

### Run from source

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python folder_sorter.py
```

## License

MIT. See [LICENSE](LICENSE).
The built app includes third-party software. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
