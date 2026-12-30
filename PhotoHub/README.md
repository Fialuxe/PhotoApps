# PhotoHub

[日本語](README.ja.md)

The single entry point for the three photo apps (STEP 1 to 3).
It looks at the state of the PC and suggests one next action. The user only presses "Yes" and the right app opens.
No AI (LLM) is used. It follows fixed rules.

<img src="../docs/images/photohub_menu.png" width="720" alt="main menu">

<img src="../docs/images/photohub_guide.png" width="720" alt="phone connection guide">

## Conversation

A robot (default name: せいりロボ) stands at the center of the screen and asks one question at a time.
When the question changes, the whole screen content is replaced.
It remembers the last task ("On Oct 15 you were sorting 2026_Aぐみ") and offers "Continue last time" first when there is something left.
The user answers with buttons that use the same wording as the A4 quick guide.
The robot's face changes with the situation: thinking, happy, worried.

| Answer | What the robot does |
|---|---|
| Copy photos from the phone to the PC | Opens STEP 1 if the phone is readable. If access is not allowed yet, explains how and notices when it is allowed. If no phone is connected, explains how to connect and waits |
| Sort mixed photos by class | Opens STEP 2 if there are photos waiting. Otherwise asks whether to import from the phone first |
| Sort a class's photos further, for example by event | Lists folders with unsorted photos and asks "Which one is yours?". Opens STEP 3 with that folder |
| Create folders for the new school year | Confirms the folder list, lets the user turn items on or off, then creates them (shown only in March and April when folders are missing) |
| I don't know what to do | Checks the PC and suggests, in order: phone, waiting photos, unsorted folders, new-year folders. Otherwise "Good work!" |

- "None of these is mine" shows those folders again on the next launch.
- "Later" on the new-year question waits 7 days.
- When the opened app closes, the robot comes back and asks what else to do. Only one window is shown at a time.
- While the phone is being read, the robot asks the user to wait, with a short remark on Celeron PCs.
- "最初にもどる" (top right) restarts from the greeting.

## Phone connection guide

"Copy photos from the phone" starts a step-by-step Q&A: cable connected? screen unlocked? "Allow access?" shown? If not, pull down the notification shade and look for the "USB" notification; if none, search "USB" in the phone's Settings and choose "File transfer". Every step also offers "I can't" / "Not found", which leads to help for that step. The robot moves on as soon as the phone becomes readable, and suggests reconnecting the cable if it is still not found.

## Editing the wording

All robot lines and button labels are in `config\ことば.txt`. Edit the text to the right of "=" in Notepad, save, and press 「最初にもどる」. Delete the file to restore the defaults.

## Settings (for administrators)

Open with the ⚙ button: app locations (with found / not found), the photo folders in use (read-only; change them in each app's settings), robot name and text size. If an app is not at the configured path, PhotoHub searches the sibling folders and their `dist` folders.

## Fast startup

- The window appears first. Folder and phone checks run later on threads.
- Opening the app at Windows startup hides the startup time.

## Setup (for administrators)

1. Place the four apps side by side:

```
PhotoApps\
  PhotoHub\PhotoHub.exe          <- the only icon on the desktop
  PhoneImporter\PhoneImporter.exe
  PhotoSorter\PhotoSorter.exe
  FolderSorter\FolderSorter.exe
```

2. Put only a shortcut to `PhotoHub.exe` on the desktop, named 「写真の整理」.
3. To open it at startup, press `Win + R`, open `shell:startup`, and put the same shortcut there.
4. Turn off AutoPlay (Settings → Bluetooth & devices → AutoPlay) so that Windows does not show its own screen when the phone is connected. This is per Windows user.
5. Check that PhoneImporter's 「仕分け前の写真の置き場所」 matches PhotoSorter's temporary folder. It matches automatically when the apps are placed side by side.

### Settings file

`config\settings.json` sets the location of each app, the months for the new-year question, the robot's name and the text size. Relative paths start from the folder above `PhotoHub`. The temporary folder, work folder and class list are read from the PhotoSorter and FolderSorter settings.

## Build

On a Windows PC with Python 3.10 or later:

```
build.bat
```

### Test variables (for development)

| Variable | Value | Effect |
|---|---|---|
| `PHOTOHUB_FAKE_PHONE` | `ok` / `locked` / `none` / `ok,slow` | Simulate the phone state |
| `PHOTOHUB_FAKE_CELERON` | `1` | Show the Celeron remark (non-Windows) |

## License

MIT. See [LICENSE](LICENSE).
The built app includes third-party software. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
