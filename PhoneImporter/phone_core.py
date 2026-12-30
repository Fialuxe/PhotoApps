# -*- coding: utf-8 -*-
"""スマホ写真取り込みツールの共通処理と、スマートフォンとの通信部分。

Android は USB 接続時に MTP という方式で見えるため、ドライブ文字がない。
そのため Windows のシェル機能 (Shell.Application) を経由して読み書きする。
シェルの操作はすべて、専用の作業スレッド (Worker) の中だけで行う。
"""
import ctypes
import csv
import datetime
import hashlib
import itertools
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QSize, QThread, Signal
from PySide6.QtGui import QImage, QImageReader

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".3gp", ".m4v", ".mkv", ".webm"}


# ---------------------------------------------------------------------------
# パス
# ---------------------------------------------------------------------------
def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = _app_dir()
CONFIG_DIR = APP_DIR / "config"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
WINDOW_FILE = CONFIG_DIR / "window.ini"
DATA_DIR = APP_DIR / "data"
STAGING_DIR = DATA_DIR / "_一時"
CACHE_DIR = DATA_DIR / "_縮小画像"
RESCUE_DIR = DATA_DIR / "スマホから退避"
RECORD_FILE = DATA_DIR / "取り込み記録.json"
LOG_FILE = DATA_DIR / "操作ログ.csv"
ERROR_LOG = DATA_DIR / "エラーログ.txt"


def resolve(p: str):
    if not p:
        return None
    path = Path(p)
    return path if path.is_absolute() else (APP_DIR / path)


def to_stored(p) -> str:
    path = Path(p).resolve()
    try:
        return path.relative_to(APP_DIR).as_posix()
    except ValueError:
        return str(path)


def unique_path(folder: Path, name: str) -> Path:
    """同名があれば「名前_作業日時」にする。上書きはしない。"""
    cand = folder / name
    if not cand.exists():
        return cand
    stem, suf = Path(name).stem, Path(name).suffix
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    cand = folder / f"{stem}_{stamp}{suf}"
    n = 2
    while cand.exists():
        cand = folder / f"{stem}_{stamp}_{n}{suf}"
        n += 1
    return cand


_log_lock = threading.Lock()


def write_log(action: str, src, dst=""):
    with _log_lock:
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            new = not LOG_FILE.exists()
            with open(LOG_FILE, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["日時", "操作", "元の場所", "移動先"])
                w.writerow([datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            action, str(src), str(dst)])
        except OSError:
            pass


def log_error(text: str):
    """不具合の調査用。利用者には見せない。"""
    with _log_lock:
        try:
            ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(f"--- {datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n{text}\n")
        except OSError:
            pass


def safe_move(src: Path, dst: Path, tries: int = 20):
    """シェルのコピー直後はファイルが一瞬使用中のことがあるため、数回試す。"""
    for i in range(tries):
        try:
            shutil.move(str(src), str(dst))
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.25)


def clear_dir(d: Path):
    shutil.rmtree(d, ignore_errors=True)


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
def _sibling_work_dir():
    """隣に FolderSorter があれば、その作業フォルダを初期値にする。"""
    for name in ("FolderSorter",):
        f = APP_DIR.parent / name / "config" / "settings.json"
        if f.is_file():
            try:
                with open(f, encoding="utf-8") as fp:
                    wd = json.load(fp).get("WORK_DIR")
                if wd:
                    p = Path(wd)
                    return str(p if p.is_absolute() else (f.parent.parent / p).resolve())
            except (OSError, ValueError):
                pass
    return None


def _sibling_presort():
    """隣に PhotoSorter があれば、その一時保存先を「仕分け前の写真」の置き場所にする。"""
    f = APP_DIR.parent / "PhotoSorter" / "config" / "settings.json"
    if f.is_file():
        try:
            with open(f, encoding="utf-8") as fp:
                p = json.load(fp).get("TMPSAVE_PATH")
            if p:
                q = Path(p)
                return str(q if q.is_absolute() else (f.parent.parent / q).resolve())
        except (OSError, ValueError):
            pass
    return ""


def default_settings() -> dict:
    return {"version": 1,
            "WORK_DIR": _sibling_work_dir() or "data/作業フォルダ",
            "presort_dest": _sibling_presort(),
            "remember_imported": True,
            "include_videos": True,
            "samples_per_day": 3,
            "ui_scale": 125,
            "last_dest": ""}


def save_settings(s: dict):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if SETTINGS_FILE.exists():
        shutil.copy2(SETTINGS_FILE, SETTINGS_FILE.with_suffix(".json.bak"))
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SETTINGS_FILE)


def load_settings() -> dict:
    if not SETTINGS_FILE.exists():
        s = default_settings()
        save_settings(s)
        resolve(s["WORK_DIR"]).mkdir(parents=True, exist_ok=True)
        return s
    with open(SETTINGS_FILE, encoding="utf-8") as f:
        s = json.load(f)
    for k, v in default_settings().items():
        s.setdefault(k, v)
    return s


# ---------------------------------------------------------------------------
# WORK_DIR のフォルダ (FolderSorter と同じ規則)
# ---------------------------------------------------------------------------
_BAD_CHARS = set('\\/:*?"<>|')
_RESERVED = ({"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)}
             | {f"LPT{i}" for i in range(1, 10)})
_YEAR_RE = re.compile(r"^(\d{4})")


def name_problem(name: str):
    if not name:
        return "名前が空です。"
    if any(c in _BAD_CHARS for c in name):
        return '次の文字は使えません:  \\ / : * ? " < > |'
    if name.endswith((".", " ")):
        return "名前の最後に「.」や空白は使えません。"
    if name.split(".")[0].upper() in _RESERVED:
        return "この名前はWindowsで使えません。"
    if name.startswith((".", "_", "$")) or "ゴミ箱" in name:
        return "「.」「_」「$」で始まる名前や「ゴミ箱」を含む名前は、表示されません。"
    return None


def fiscal_year_today() -> int:
    d = datetime.date.today()
    return d.year if d.month >= 4 else d.year - 1


def folder_year(name: str):
    m = _YEAR_RE.match(name)
    if m and 1900 <= int(m.group(1)) <= 2999:
        return int(m.group(1))
    return None


def is_target_dir(p: Path) -> bool:
    name = p.name
    if name.startswith((".", "_", "$")) or "ゴミ箱" in name:
        return False
    try:
        if not p.is_dir():
            return False
        if getattr(p.stat(), "st_file_attributes", 0) & 0x6:
            return False
    except OSError:
        return False
    return True


def work_folders(work_dir: Path) -> list:
    try:
        return sorted((p for p in work_dir.iterdir() if is_target_dir(p)),
                      key=lambda p: p.name.lower())
    except OSError:
        return []


# ---------------------------------------------------------------------------
# 写真の日付
# ---------------------------------------------------------------------------
_DATE_IN_NAME = re.compile(r"(?<!\d)(20\d{2})[-_]?(0[1-9]|1[0-2])[-_]?(0[1-9]|[12]\d|3[01])(?!\d{3})")
WEEKDAYS = "月火水木金土日"


def date_from_name(name: str):
    """IMG_20261017_123456.jpg、PXL_20261017_…、20261017_123456.jpg などから日付を読む。"""
    m = _DATE_IN_NAME.search(name)
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def day_label(iso: str) -> str:
    if iso == "unknown":
        return "日付が分からない写真"
    d = datetime.date.fromisoformat(iso)
    return f"{d.year}年{d.month}月{d.day}日（{WEEKDAYS[d.weekday()]}）"


def make_file(folder: str, key: str, name: str, size, date) -> dict:
    ext = Path(name).suffix.lower()
    return {"key": key, "folder": folder, "name": name, "size": int(size or 0),
            "day": date.isoformat() if date else "unknown",
            "video": ext in VIDEO_EXT}


def is_target_file(name: str, include_videos: bool) -> bool:
    ext = Path(name).suffix.lower()
    return ext in PHOTO_EXT or (include_videos and ext in VIDEO_EXT)


def default_folder_checked(name: str) -> bool:
    """カメラの写真のフォルダだけを、最初から選んでおく。"""
    low = name.lower()
    return low == "camera" or bool(re.match(r"^\d{3}[a-z_]+$", low))


def load_thumb(path: str, size: int) -> QImage:
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    s = reader.size()
    if s.isValid() and min(s.width(), s.height()) > size:
        k = size / min(s.width(), s.height())
        reader.setScaledSize(QSize(max(1, round(s.width() * k)),
                                   max(1, round(s.height() * k))))
    return reader.read()


# ---------------------------------------------------------------------------
# 取り込み記録
# ---------------------------------------------------------------------------
class ImportRecord:
    """どの写真をどこへ取り込んだかの記録。persist が False ならメモリ上だけ。"""

    def __init__(self, persist: bool):
        self.persist = persist
        self.lock = threading.Lock()
        self.data = {}
        if persist and RECORD_FILE.exists():
            try:
                with open(RECORD_FILE, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError) as e:
                log_error(f"取り込み記録を読めません: {e}")
                bad = RECORD_FILE.with_name(
                    f"取り込み記録_読めなかったもの_{datetime.datetime.now():%Y%m%d_%H%M%S}.json")
                try:
                    RECORD_FILE.rename(bad)
                except OSError:
                    pass

    @staticmethod
    def file_key(f: dict) -> str:
        return f"{f['folder']}/{f['name']}|{f['size']}"

    def get(self, device: str, f: dict):
        with self.lock:
            return self.data.get(device, {}).get(self.file_key(f))

    def add(self, device: str, f: dict, dest: Path):
        with self.lock:
            self.data.setdefault(device, {})[self.file_key(f)] = {
                "dest": str(dest), "size": f["size"],
                "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        self.save()

    def mark_deleted(self, device: str, f: dict):
        with self.lock:
            e = self.data.get(device, {}).get(self.file_key(f))
            if e is not None:
                e["deleted_from_phone"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.save()

    def verified(self, device: str, f: dict) -> bool:
        """パソコン側のファイルがあり、サイズが一致するか。"""
        e = self.get(device, f)
        if not e:
            return False
        try:
            st = Path(e["dest"]).stat()
        except OSError:
            return False
        return f["size"] > 0 and st.st_size == f["size"]

    def save(self):
        if not self.persist:
            return
        with self.lock:
            try:
                RECORD_FILE.parent.mkdir(parents=True, exist_ok=True)
                tmp = RECORD_FILE.with_suffix(".tmp")
                with open(tmp, "w", encoding="utf-8") as fp:
                    json.dump(self.data, fp, ensure_ascii=False)
                os.replace(tmp, RECORD_FILE)
            except OSError as e:
                log_error(f"取り込み記録を保存できません: {e}")

    def clear(self):
        with self.lock:
            self.data = {}
        try:
            RECORD_FILE.unlink(missing_ok=True)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# スマートフォンとの通信
# ---------------------------------------------------------------------------
def is_portable_device(dev) -> bool:
    """USB でつながった機器 (スマホなど) だけを対象にする。"""
    try:
        p = str(dev.Path).lower()
    except Exception:  # noqa: BLE001
        return False
    return "usb#" in p or "\\\\?\\" in p or "{6ac27878-a6fa-4155-ba85-f98f491d4f33}" in p


class FakeBackend:
    """動作確認用。フォルダをスマホに見立てる。
    環境変数 PHONEIMPORTER_FAKE にフォルダを指定すると使われる。"""

    def __init__(self, root: str):
        self.root = Path(root)

    def detect(self):
        if not self.root.exists():
            return {"state": "none"}
        if not (self.root / "DCIM").is_dir():
            return {"state": "nodcim", "device": "テスト用スマホ"}
        return {"state": "ok", "device": "テスト用スマホ", "id": f"fake:{self.root}"}

    def list_folders(self):
        d = self.root / "DCIM"
        return [{"key": str(p), "name": p.name} for p in sorted(d.iterdir())
                if p.is_dir() and not p.name.startswith(".")]

    def list_files(self, folder: dict, include_videos: bool):
        out = []
        for p in sorted(Path(folder["key"]).iterdir()):
            if p.is_file() and is_target_file(p.name, include_videos):
                st = p.stat()
                date = date_from_name(p.name) or datetime.date.fromtimestamp(st.st_mtime)
                out.append(make_file(folder["name"], str(p), p.name, st.st_size, date))
        return out

    def copy_to(self, f: dict, dest_dir: Path, move=False) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        dst = dest_dir / f["name"]
        if move:
            shutil.move(f["key"], dst)
        else:
            shutil.copy2(f["key"], dst)
        return dst

    def thumbnail(self, f: dict, size: int):
        return None


class ShellBackend:
    """Windows のシェル機能でスマートフォン (MTP) を操作する。"""

    # FOF_SILENT | FOF_NOCONFIRMATION | FOF_NOCONFIRMMKDIR | FOF_NOERRORUI
    FLAGS = 4 | 16 | 512 | 1024

    def __init__(self):
        import pythoncom  # noqa: F401  pywin32
        import win32com.client
        pythoncom.CoInitialize()
        self.pythoncom = pythoncom
        self.shell = win32com.client.Dispatch("Shell.Application")
        self.items = {}
        self.dcim = None
        self._thumb_ready = None

    # ----- 検出 -----
    def detect(self):
        pc = self.shell.Namespace(17)  # PC
        found = None
        for dev in list(pc.Items()):
            try:
                if dev.IsFileSystem or not dev.IsFolder:
                    continue
                if not is_portable_device(dev):
                    continue  # 「PC」の中の、スマホ以外の項目
                name = dev.Name
                storages = [s for s in list(dev.GetFolder.Items()) if s.IsFolder]
            except Exception:  # noqa: BLE001
                continue
            if not storages:
                found = found or {"state": "locked", "device": name}
                continue
            for st in storages:
                try:
                    for c in list(st.GetFolder.Items()):
                        if c.IsFolder and c.Name.upper() == "DCIM":
                            self.dcim = c
                            return {"state": "ok", "device": name, "id": str(dev.Path)}
                except Exception:  # noqa: BLE001
                    continue
            found = found or {"state": "nodcim", "device": name}
        return found or {"state": "none"}

    # ----- 一覧 -----
    def list_folders(self):
        if self.dcim is None:
            raise RuntimeError("写真のフォルダが見つかりません")
        out = []
        for it in list(self.dcim.GetFolder.Items()):
            if it.IsFolder and not it.Name.startswith("."):
                key = str(it.Path)
                self.items[key] = it
                out.append({"key": key, "name": it.Name})
        return out

    def _prop(self, it, name):
        try:
            return it.ExtendedProperty(name)
        except Exception:  # noqa: BLE001
            return None

    def list_files(self, folder: dict, include_videos: bool):
        fi = self.items[folder["key"]]
        out = []
        for it in list(fi.GetFolder.Items()):
            try:
                if it.IsFolder:
                    continue
                name = self._prop(it, "System.FileName") or it.Name
                if not is_target_file(name, include_videos):
                    continue
                size = self._prop(it, "System.Size") or it.Size or 0
                date = date_from_name(name)
                if date is None:
                    try:
                        md = it.ModifyDate
                        if md and md.year > 1980:
                            date = datetime.date(md.year, md.month, md.day)
                    except Exception:  # noqa: BLE001
                        date = None
                key = str(it.Path)
                self.items[key] = it
                out.append(make_file(folder["name"], key, name, size, date))
            except Exception:  # noqa: BLE001
                log_error(traceback.format_exc())
        return out

    # ----- コピーと移動 -----
    def copy_to(self, f: dict, dest_dir: Path, move=False) -> Path:
        it = self.items[f["key"]]
        dest_dir.mkdir(parents=True, exist_ok=True)
        before = set(os.listdir(dest_dir))
        ns = self.shell.Namespace(str(dest_dir))
        if ns is None:
            raise RuntimeError(f"コピー先を開けません: {dest_dir}")
        if move:
            ns.MoveHere(it, self.FLAGS)
        else:
            ns.CopyHere(it, self.FLAGS)
        return self._wait_new_file(dest_dir, before, f["size"])

    def _wait_new_file(self, d: Path, before: set, expected: int) -> Path:
        """シェルのコピーは裏で進むため、ファイルが出来上がるまで待つ。"""
        timeout = 60 + expected / 1_000_000 * 3
        t0 = time.time()
        last, stable = -1, 0
        while time.time() - t0 < timeout:
            self.pythoncom.PumpWaitingMessages()
            new = [n for n in os.listdir(d) if n not in before
                   and not n.lower().endswith((".tmp", ".partial"))]
            if new:
                p = d / new[0]
                try:
                    sz = p.stat().st_size
                except OSError:
                    sz = -1
                if expected and sz == expected:
                    time.sleep(0.2)
                    if p.stat().st_size == expected:
                        return p
                elif not expected and sz > 0 and sz == last:
                    stable += 1
                    if stable >= 4:
                        return p
                else:
                    stable = 0
                last = sz
            time.sleep(0.15)
        raise TimeoutError("コピーが時間内に終わりませんでした")

    # ----- 縮小画像 -----
    def thumbnail(self, f: dict, size: int):
        """スマホが持っている縮小画像を、Windows 経由で受け取る。
        失敗したら None を返し、呼び出し側が写真をコピーして作る。"""
        if self._thumb_ready is False:
            return None
        try:
            if self._thumb_ready is None:
                self._init_thumb()
            return self._shell_thumb(str(self.items[f["key"]].Path), size)
        except Exception:  # noqa: BLE001
            if self._thumb_ready is None:
                self._thumb_ready = False
            log_error("縮小画像の取得に失敗:\n" + traceback.format_exc())
            return None

    def _init_thumb(self):
        from ctypes import (POINTER, Structure, byref, c_int, c_long, c_ushort,
                            c_void_p, c_wchar_p, wintypes)
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

        class SIZE(Structure):
            _fields_ = [("cx", c_int), ("cy", c_int)]

        class IShellItemImageFactory(IUnknown):
            _iid_ = GUID("{bcc18b79-ba16-442f-80c4-8a59c30c463b}")
            _methods_ = [COMMETHOD([], HRESULT, "GetImage",
                                   (["in"], SIZE, "size"),
                                   (["in"], c_int, "flags"),
                                   (["out"], POINTER(wintypes.HBITMAP), "phbm"))]

        class BITMAP(Structure):
            _fields_ = [("bmType", c_long), ("bmWidth", c_long), ("bmHeight", c_long),
                        ("bmWidthBytes", c_long), ("bmPlanes", c_ushort),
                        ("bmBitsPixel", c_ushort), ("bmBits", c_void_p)]

        class BITMAPINFOHEADER(Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", c_long),
                        ("biHeight", c_long), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", c_long),
                        ("biYPelsPerMeter", c_long), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]

        shell32 = ctypes.windll.shell32
        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32
        shell32.SHCreateItemFromParsingName.argtypes = [
            c_wchar_p, c_void_p, POINTER(GUID), POINTER(POINTER(IShellItemImageFactory))]
        shell32.SHCreateItemFromParsingName.restype = ctypes.HRESULT
        gdi32.GetObjectW.argtypes = [c_void_p, c_int, c_void_p]
        gdi32.GetDIBits.argtypes = [c_void_p, c_void_p, wintypes.UINT, wintypes.UINT,
                                    c_void_p, c_void_p, wintypes.UINT]
        gdi32.DeleteObject.argtypes = [c_void_p]
        user32.GetDC.argtypes = [c_void_p]
        user32.GetDC.restype = c_void_p
        user32.ReleaseDC.argtypes = [c_void_p, c_void_p]

        def shell_thumb(parsing_name: str, size: int):
            fac = POINTER(IShellItemImageFactory)()
            shell32.SHCreateItemFromParsingName(
                parsing_name, None, byref(IShellItemImageFactory._iid_), byref(fac))
            # SIIGBF_BIGGERSIZEOK(1) | SIIGBF_THUMBNAILONLY(8)
            hbmp = fac.GetImage(SIZE(size, size), 1 | 8)
            try:
                bm = BITMAP()
                gdi32.GetObjectW(hbmp, ctypes.sizeof(BITMAP), byref(bm))
                w, h = bm.bmWidth, abs(bm.bmHeight)
                bi = BITMAPINFOHEADER()
                bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bi.biWidth, bi.biHeight = w, -h  # 上から下の順
                bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
                buf = ctypes.create_string_buffer(w * h * 4)
                hdc = user32.GetDC(None)
                gdi32.GetDIBits(hdc, hbmp, 0, h, buf, byref(bi), 0)
                user32.ReleaseDC(None, hdc)
                img = QImage(buf.raw, w, h, w * 4, QImage.Format_RGB32).copy()
            finally:
                gdi32.DeleteObject(hbmp)
            return img

        self._shell_thumb = shell_thumb
        self._thumb_ready = True


# ---------------------------------------------------------------------------
# 作業スレッド
# ---------------------------------------------------------------------------
class Worker(QThread):
    """スマホとの通信をすべて1本のスレッドで行う。"""
    done = Signal(str, object)          # 仕事の種類, 結果
    progress = Signal(int, int, str)    # 何件目, 全件, ファイル名

    def __init__(self, fake_root=None):
        super().__init__()
        self.q = queue.PriorityQueue()
        self._seq = itertools.count()
        self.fake_root = fake_root
        self.cancel = False
        self.thumb_gen = 0
        self.record = None
        self.device_id = ""

    def submit(self, kind, *args, prio=1):
        self.q.put((prio, next(self._seq), kind, args))

    def stop(self):
        self.cancel = True
        self.q.put((-1, next(self._seq), "quit", ()))

    def run(self):
        try:
            self.backend = (FakeBackend(self.fake_root) if self.fake_root
                            else ShellBackend())
        except Exception as e:  # noqa: BLE001
            log_error(traceback.format_exc())
            self.done.emit("fatal", str(e))
            return
        while True:
            _p, _s, kind, args = self.q.get()
            if kind == "quit":
                break
            try:
                res = getattr(self, "_job_" + kind)(*args)
            except Exception as e:  # noqa: BLE001
                log_error(f"{kind}:\n" + traceback.format_exc())
                res = {"error": str(e)}
            if res is not None:
                self.done.emit(kind, res)

    # ----- 仕事 -----
    def _job_detect(self):
        return self.backend.detect()

    def _job_scan(self, include_videos):
        folders = self.backend.list_folders()
        files = []
        for i, fo in enumerate(folders):
            self.progress.emit(i + 1, len(folders), fo["name"])
            files.extend(self.backend.list_files(fo, include_videos))
        return {"folders": folders, "files": files}

    def _job_thumb(self, gen, f, size):
        if gen != self.thumb_gen:
            return None
        img = self.backend.thumbnail(f, size)
        if (img is None or img.isNull()) and not f["video"]:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha1(f["key"].encode("utf-8")).hexdigest()
            cached = CACHE_DIR / (h + Path(f["name"]).suffix.lower())
            if not cached.exists():
                tmp_dir = STAGING_DIR / "thumb"
                clear_dir(tmp_dir)
                p = self.backend.copy_to(f, tmp_dir)
                safe_move(p, cached)
            img = load_thumb(str(cached), size)
        return {"key": f["key"], "image": img}

    def _job_copy(self, files, dest: Path):
        self.cancel = False
        copied, failed, skipped = [], [], 0
        for i, f in enumerate(files):
            if self.cancel:
                break
            self.progress.emit(i, len(files), f["name"])
            if self.record.verified(self.device_id, f):
                skipped += 1
                continue
            stage = STAGING_DIR / "copy"
            clear_dir(stage)
            try:
                p = self.backend.copy_to(f, stage)
                if f["size"] and p.stat().st_size != f["size"]:
                    raise IOError("コピーしたファイルの大きさが一致しません")
                final = unique_path(dest, f["name"])
                safe_move(p, final)
                self.record.add(self.device_id, f, final)
                write_log("取り込み", f"スマホ:{f['folder']}/{f['name']}", final)
                copied.append(f)
            except Exception as e:  # noqa: BLE001
                log_error(f"コピー失敗 {f['name']}:\n" + traceback.format_exc())
                failed.append((f["name"], str(e)))
        self.progress.emit(len(files), len(files), "")
        clear_dir(STAGING_DIR / "copy")
        return {"copied": copied, "failed": failed, "skipped": skipped,
                "canceled": self.cancel, "dest": str(dest)}

    def _job_delete(self, files):
        """取り込み済みと確認できた写真だけを、スマホから消す。
        消す前にもう一度パソコンへ移動し、大きさを照合する。"""
        self.cancel = False
        deleted, failed, rescued = [], [], []
        for i, f in enumerate(files):
            if self.cancel:
                break
            self.progress.emit(i, len(files), f["name"])
            if not self.record.verified(self.device_id, f):
                failed.append((f["name"], "パソコン側の写真を確認できないため、消しませんでした"))
                continue
            stage = STAGING_DIR / "delete"
            clear_dir(stage)
            try:
                p = self.backend.copy_to(f, stage, move=True)
                if f["size"] and p.stat().st_size == f["size"]:
                    p.unlink()
                else:
                    RESCUE_DIR.mkdir(parents=True, exist_ok=True)
                    keep = unique_path(RESCUE_DIR, f["name"])
                    safe_move(p, keep)
                    rescued.append(f["name"])
                self.record.mark_deleted(self.device_id, f)
                write_log("スマホから削除", f"スマホ:{f['folder']}/{f['name']}",
                          self.record.get(self.device_id, f)["dest"])
                deleted.append(f)
            except Exception as e:  # noqa: BLE001
                log_error(f"削除失敗 {f['name']}:\n" + traceback.format_exc())
                failed.append((f["name"], str(e)))
                # 途中まで移動したものは消さずに退避する
                if stage.is_dir():
                    for left in stage.iterdir():
                        try:
                            RESCUE_DIR.mkdir(parents=True, exist_ok=True)
                            safe_move(left, unique_path(RESCUE_DIR, left.name))
                            rescued.append(left.name)
                        except OSError:
                            pass
        self.progress.emit(len(files), len(files), "")
        clear_dir(STAGING_DIR / "delete")
        return {"deleted": deleted, "failed": failed, "rescued": rescued,
                "canceled": self.cancel}
