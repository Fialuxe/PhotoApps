# -*- coding: utf-8 -*-
"""写真の整理 (PhotoHub)

3つの写真ソフト (STEP 1〜3) の入口。
画面中央のロボットがあいさつし、利用者がやりたいことを1つずつ聞いて、
必要なソフトへ案内する。LLM は使わず、決まった流れで動く。
前回の作業を覚えていて、続きがあれば最初に提案する。

起動を速くするため、画面を先に出し、フォルダとスマホの確認は後から別スレッドで行う。
"""
import datetime
import html
import json
import math
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog,
                               QFormLayout, QFrame, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from words import Words

APP_TITLE = "写真の整理"
PHOTO_EXT = {".png", ".jpg", ".jpeg", ".webp"}


# ---------------------------------------------------------------------------
# パスと設定
# ---------------------------------------------------------------------------
def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = _app_dir()
BASE_DIR = APP_DIR.parent          # 4つのソフトのフォルダを並べて置く場所
CONFIG_DIR = APP_DIR / "config"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
STATE_FILE = CONFIG_DIR / "state.json"
WORDS_FILE = CONFIG_DIR / "ことば.txt"

DEFAULT_SETTINGS = {
    "version": 2,
    "robot_name": "せいりロボ",
    "step1": "PhoneImporter/PhoneImporter.exe",
    "step2": "PhotoSorter/PhotoSorter.exe",
    "step3": "FolderSorter/FolderSorter.exe",
    "newyear_months": [3, 4],
    "snooze_days": 7,
    "ui_scale": 125,
}
SCRIPTS = {"step1": "phone_importer.py", "step2": "photo_sorter.py",
           "step3": "folder_sorter.py"}
STEP_NAME = {"step1": "写真を入れるソフト（STEP 1）",
             "step2": "クラスごとに分けるソフト（STEP 2）",
             "step3": "さらに分けるソフト（STEP 3）"}
STEP_COLOR = {"step1": "#1E4FA3", "step2": "#B44A0B", "step3": "#0F6B3A"}


def load_json(p: Path, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(p: Path, data):
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    except OSError:
        pass


def load_settings() -> dict:
    s = load_json(SETTINGS_FILE, None)
    if not isinstance(s, dict):
        s = dict(DEFAULT_SETTINGS)
        save_json(SETTINGS_FILE, s)
    for k, v in DEFAULT_SETTINGS.items():
        s.setdefault(k, v)
    return s


def app_path(rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else BASE_DIR / p


EXE_NAME = {"step1": "PhoneImporter", "step2": "PhotoSorter", "step3": "FolderSorter"}


def find_exe(settings: dict, step: str):
    """ソフトの場所。設定の場所になければ、よくある置き場所を順に探す。"""
    n = EXE_NAME[step]
    cands = [app_path(settings.get(step, "")),
             BASE_DIR / n / f"{n}.exe",
             BASE_DIR / n / "dist" / n / f"{n}.exe",
             BASE_DIR.parent / n / f"{n}.exe"]
    for c in cands:
        if c.is_file():
            return c
    # 開発中: exe がなくても .py があれば、それを使う
    for c in (BASE_DIR / n / SCRIPTS[step], app_path(settings.get(step, "")).parent / SCRIPTS[step]):
        if c.is_file() and not getattr(sys, "frozen", False):
            return c
    return None


def resolve_from(base: Path, p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else base / q


def fiscal_year(d: datetime.date) -> int:
    return d.year if d.month >= 4 else d.year - 1


def is_celeron() -> bool:
    if sys.platform != "win32":
        return bool(os.environ.get("PHOTOHUB_FAKE_CELERON"))
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return "celeron" in winreg.QueryValueEx(k, "ProcessorNameString")[0].lower()
    except OSError:
        return False


# ---------------------------------------------------------------------------
# 文字の大きさ (他のソフトと同じ仕組み)
# ---------------------------------------------------------------------------
_UI = {"scale": 1.25}
_FONT_RE = re.compile(r"(font-size:\s*)(\d+)px")


def S(n: int) -> int:
    return int(round(n * _UI["scale"]))


def install_scaling(percent: int):
    _UI["scale"] = max(0.8, min(2.0, percent / 100))
    original = QWidget.setStyleSheet

    def set_scaled(self, css):
        original(self, _FONT_RE.sub(lambda m: f"{m.group(1)}{S(int(m.group(2)))}px", css))
    QWidget.setStyleSheet = set_scaled


# ---------------------------------------------------------------------------
# 状態の確認 (別スレッドで行う)
# ---------------------------------------------------------------------------
def count_photos(folder: Path) -> int:
    n = 0
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name.startswith("._"):
                    continue
                if os.path.splitext(e.name)[1].lower() in PHOTO_EXT and e.is_file():
                    n += 1
    except OSError:
        return 0
    return n


def is_target_dir(e) -> bool:
    name = e.name
    if name.startswith((".", "_", "$")) or "ゴミ箱" in name:
        return False
    try:
        if not e.is_dir():
            return False
        if getattr(e.stat(), "st_file_attributes", 0) & 0x6:
            return False
    except OSError:
        return False
    return True


def empty_scan():
    return {"tmp_count": 0, "unsorted": [], "existing": set(), "work_dir": None,
            "classes": [], "fmt": "{year}_{class}"}


def scan_state(settings: dict) -> dict:
    """仕分け前の写真と、分けていない写真があるフォルダを数える。"""
    out = empty_scan()
    e2, e3 = find_exe(settings, "step2"), find_exe(settings, "step3")
    d2 = e2.parent if e2 else app_path(settings["step2"]).parent
    s2 = load_json(d2 / "config" / "settings.json", {})
    tmp = resolve_from(d2, s2.get("TMPSAVE_PATH", "data/一時保存"))
    out["tmp_dir"] = tmp
    out["tmp_count"] = count_photos(tmp) if tmp.is_dir() else 0

    d3 = e3.parent if e3 else app_path(settings["step3"]).parent
    s3 = load_json(d3 / "config" / "settings.json", {})
    wd = resolve_from(d3, s3.get("WORK_DIR", "data/作業フォルダ"))
    out["classes"] = [str(c) for c in s3.get("classes") or []]
    out["fmt"] = s3.get("folder_name_format") or "{year}_{class}"
    out["work_dir_cfg"] = wd
    if wd.is_dir():
        out["work_dir"] = wd
        try:
            with os.scandir(wd) as it:
                for e in it:
                    if is_target_dir(e):
                        out["existing"].add(e.name)
                        n = count_photos(Path(e.path))
                        if n:
                            out["unsorted"].append((e.name, Path(e.path), n))
        except OSError:
            pass
    fy = fiscal_year(datetime.date.today())

    def key(item):
        m = re.match(r"^(\d{4})", item[0])
        y = int(m.group(1)) if m else 0
        return (0 if y == fy else 1, -y, item[0])
    out["unsorted"].sort(key=key)
    return out


def is_portable_device(dev) -> bool:
    """USB でつながった機器 (スマホなど) だけを対象にする。"""
    try:
        p = str(dev.Path).lower()
    except Exception:  # noqa: BLE001
        return False
    return "usb#" in p or "\\\\?\\" in p or "{6ac27878-a6fa-4155-ba85-f98f491d4f33}" in p


class PhoneWatcher(threading.Thread):
    """数秒ごとにスマホを確認し、結果を queue で画面に渡す。"""

    def __init__(self, q: queue.Queue):
        super().__init__(daemon=True)
        self.q = q

    def run(self):
        fake = os.environ.get("PHOTOHUB_FAKE_PHONE")
        shell = None
        if not fake and sys.platform == "win32":
            try:
                import pythoncom
                import win32com.client
                pythoncom.CoInitialize()
                shell = win32com.client.Dispatch("Shell.Application")
            except Exception:  # noqa: BLE001
                shell = None
        last = None
        while True:
            if fake:
                state = fake.split(",")[0]
                if fake.endswith(",slow") and last is None:
                    self.q.put(("looking", None))
                    time.sleep(4)
            elif shell is not None:
                state = self._detect(shell, last)
            else:
                state = "none"
            if state != last:
                last = state
                self.q.put(("phone", state))
            time.sleep(3)

    def _detect(self, shell, last):
        try:
            found = "none"
            for dev in list(shell.Namespace(17).Items()):
                try:
                    if dev.IsFileSystem or not dev.IsFolder:
                        continue
                    if not is_portable_device(dev):
                        continue  # 「PC」の中の、スマホ以外の項目
                    if last in (None, "none"):
                        self.q.put(("looking", None))
                    storages = [s for s in list(dev.GetFolder.Items()) if s.IsFolder]
                except Exception:  # noqa: BLE001
                    continue
                found = "locked"
                for st in storages:
                    try:
                        for c in list(st.GetFolder.Items()):
                            if c.IsFolder and c.Name.upper() == "DCIM":
                                return "ok"
                    except Exception:  # noqa: BLE001
                        continue
            return found
        except Exception:  # noqa: BLE001
            return "none"


# ---------------------------------------------------------------------------
# ロボット
# ---------------------------------------------------------------------------
class Robot(QWidget):
    """画面中央のロボット。表情が変わり、話している間は口が動く。

    表情: normal（ふつう）/ happy（うれしい）/ think（考え中）/ trouble（困ったな）
    怒った顔は使わない。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.expr = "normal"
        self.talking = False
        self.waving = False
        self.mouth_open = False
        self.eyes_closed = False
        self.t = 0.0
        self.setFixedSize(180, 180)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._step)
        self._anim.start(70)
        self._blink = QTimer(self)
        self._blink.timeout.connect(self._do_blink)
        self._blink.start(random.randint(2800, 4200))

    def set_size(self, px: int):
        self.setFixedSize(px, px)

    def set_expr(self, expr: str):
        self.expr = expr
        self.update()

    def set_talking(self, on: bool):
        self.talking = on
        if not on:
            self.mouth_open = False
        self.update()

    def wave(self, seconds=2.0):
        self.waving = True
        QTimer.singleShot(int(seconds * 1000), self._stop_wave)

    def _stop_wave(self):
        self.waving = False
        self.update()

    def _step(self):
        self.t += 0.07
        if self.talking and int(self.t / 0.14) % 2 == 0:
            self.mouth_open = not self.mouth_open
        if self.talking or self.waving or self.expr == "think":
            self.update()

    def _do_blink(self):
        self.eyes_closed = True
        self.update()
        QTimer.singleShot(150, self._open_eyes)

    def _open_eyes(self):
        self.eyes_closed = False
        self.update()

    def paintEvent(self, _e):
        k = self.width() / 100
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bob = math.sin(self.t * 4) * 1.5 if self.expr == "think" else 0
        p.translate(0, bob * k)
        ink = QColor("#1F2A44")
        blue = QColor("#4A7BD8")

        # 腕
        p.setPen(QPen(QColor("#3B66B8"), 5 * k, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(30 * k, 72 * k), QPointF(18 * k, 86 * k))
        if self.waving:
            ang = math.sin(self.t * 9) * 12
            end = QPointF((84 + ang * 0.3) * k, (50 - abs(ang) * 0.2) * k)
            p.drawLine(QPointF(70 * k, 70 * k), end)
            p.setPen(Qt.NoPen)
            p.setBrush(blue)
            p.drawEllipse(end, 4.5 * k, 4.5 * k)
        else:
            p.drawLine(QPointF(70 * k, 72 * k), QPointF(82 * k, 86 * k))
        # 体
        p.setPen(Qt.NoPen)
        p.setBrush(blue)
        p.drawRoundedRect(QRectF(28 * k, 62 * k, 44 * k, 32 * k), 10 * k, 10 * k)
        light = QColor("#F2A93B")
        if self.expr == "think" and int(self.t * 3) % 2:
            light = QColor("#FFE08A")
        p.setBrush(light)
        p.drawEllipse(QPointF(50 * k, 77 * k), 5 * k, 5 * k)
        # アンテナ
        p.setPen(QPen(QColor("#3B66B8"), 2.5 * k, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(50 * k, 10 * k), QPointF(50 * k, 4 * k))
        p.setPen(Qt.NoPen)
        p.setBrush(light)
        p.drawEllipse(QPointF(50 * k, 4 * k), 3.5 * k, 3.5 * k)
        # 頭と顔
        p.setBrush(blue)
        p.drawRoundedRect(QRectF(16 * k, 10 * k, 68 * k, 50 * k), 16 * k, 16 * k)
        p.setBrush(QColor("#EAF1FF"))
        p.drawRoundedRect(QRectF(22 * k, 16 * k, 56 * k, 38 * k), 12 * k, 12 * k)

        # 目
        ex = 3 * k if self.expr == "think" else 0
        ey = -3 * k if self.expr == "think" else 0
        if self.expr == "happy" and not self.eyes_closed:
            p.setPen(QPen(ink, 2.6 * k, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            for cx in (38, 62):
                path = QPainterPath(QPointF((cx - 5) * k, 32 * k))
                path.quadTo(QPointF(cx * k, 25 * k), QPointF((cx + 5) * k, 32 * k))
                p.drawPath(path)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(ink)
            eh = 1.8 * k if self.eyes_closed else 9 * k
            for cx in (38, 62):
                p.drawRoundedRect(QRectF((cx - 4) * k + ex, 30 * k - eh / 2 + ey, 8 * k, eh),
                                  3 * k, 3 * k)
        if self.expr == "trouble":
            # 困り眉: 内側を上げ、外側を下げる (怒り眉の逆)
            p.setPen(QPen(ink, 2.2 * k, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(32 * k, 24.5 * k), QPointF(42 * k, 21.5 * k))
            p.drawLine(QPointF(68 * k, 24.5 * k), QPointF(58 * k, 21.5 * k))
        # ほお
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(242, 140, 150, 140))
        p.drawEllipse(QPointF(30 * k, 40 * k), 3.5 * k, 2.4 * k)
        p.drawEllipse(QPointF(70 * k, 40 * k), 3.5 * k, 2.4 * k)
        # 口
        if self.talking and self.mouth_open:
            p.setBrush(QColor("#C2410C"))
            p.drawEllipse(QPointF(50 * k, 44 * k), 5 * k, 4 * k)
        elif self.expr == "think":
            p.setBrush(ink)
            p.drawEllipse(QPointF(53 * k, 44 * k), 2.2 * k, 2.2 * k)
        else:
            p.setPen(QPen(ink, 2.4 * k, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            if self.expr == "trouble":
                # 困ったなの口: ゆるい波線 (への字にはしない)
                path = QPainterPath(QPointF(44 * k, 44 * k))
                path.quadTo(QPointF(47 * k, 42 * k), QPointF(50 * k, 44 * k))
                path.quadTo(QPointF(53 * k, 46 * k), QPointF(56 * k, 44 * k))
            else:
                w = 8 if self.expr == "happy" else 6
                path = QPainterPath(QPointF((50 - w) * k, 42 * k))
                path.quadTo(QPointF(50 * k, (48 + (2 if self.expr == "happy" else 0)) * k),
                            QPointF((50 + w) * k, 42 * k))
            p.drawPath(path)


BTN_MAIN = ("QPushButton{background:#188038; color:#FFFFFF; font-size:21px; font-weight:bold;"
            "padding:11px 22px; border-radius:14px; border:3px solid transparent; text-align:left;}"
            "QPushButton:hover{border-color:#FFD54F;}")
BTN_SUB = ("QPushButton{background:#FFFFFF; color:#1F2328; font-size:21px;"
           "padding:11px 22px; border-radius:14px; border:2px solid #9AA0A6; text-align:left;}"
           "QPushButton:hover{border-color:#1A73E8; background:#F3F8FF;}")


def btn_step(color):
    return ("QPushButton{background:#FFFFFF; color:#1F2328; font-size:21px;"
            "padding:11px 22px; border-radius:14px; "
            f"border:3px solid {color}; border-left:16px solid {color}; text-align:left;}}"
            "QPushButton:hover{background:#F3F8FF;}")


# ---------------------------------------------------------------------------
# 設定画面 (管理者向け)
# ---------------------------------------------------------------------------
class SettingsDialog(QDialog):
    def __init__(self, settings: dict, scan, parent=None):
        super().__init__(parent)
        self.setWindowTitle("設定（管理者向け）")
        self.result_settings = None
        self.settings = dict(settings)
        outer = QVBoxLayout(self)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        area.setWidget(body)
        outer.addWidget(area, 1)
        intro = QLabel("ここは管理者向けの設定画面です。\n「保存」を押すまで、変更は反映されません。")
        intro.setStyleSheet("background:#FFF4D6; color:#5A4300; padding:10px; border-radius:6px;")
        lay.addWidget(intro)

        g1 = QGroupBox("ソフトの場所")
        f1 = QFormLayout(g1)
        self.paths = {}
        for step, label in (("step1", "STEP 1（スマホ写真取り込みツール）"),
                            ("step2", "STEP 2（写真仕分けツール）"),
                            ("step3", "STEP 3（フォルダ内仕分けツール）")):
            edit = QLineEdit(settings.get(step, ""))
            found = find_exe(settings, step)
            status = QLabel(f"見つかりました: {found}" if found else "見つかりません")
            status.setStyleSheet(f"color:{'#188038' if found else '#B3261E'};")
            status.setWordWrap(True)
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            b = QPushButton("選ぶ…")
            b.clicked.connect(lambda _c=False, e=edit: self._pick_exe(e))
            row.addWidget(b)
            box = QVBoxLayout()
            box.addLayout(row)
            box.addWidget(status)
            f1.addRow(label, box)
            self.paths[step] = edit
        note = QLabel("相対パスは、PhotoHub フォルダの1つ上からの位置です。\n"
                      "設定の場所にないときは、よくある置き場所を自動で探します。")
        note.setStyleSheet("color:#5F6368;")
        f1.addRow("", note)
        lay.addWidget(g1)

        g2 = QGroupBox("写真の場所（読み取りのみ）")
        f2 = QFormLayout(g2)
        tmp = str(scan.get("tmp_dir")) if scan and scan.get("tmp_dir") else "（確認中）"
        wd = str(scan.get("work_dir_cfg")) if scan and scan.get("work_dir_cfg") else "（確認中）"
        f2.addRow("仕分け前の写真", QLabel(tmp))
        f2.addRow("クラスのフォルダ（作業フォルダ）", QLabel(wd))
        n2 = QLabel("変更は、STEP 2 と STEP 3 のソフトの「⚙ 設定」で行います。")
        n2.setStyleSheet("color:#5F6368;")
        f2.addRow("", n2)
        lay.addWidget(g2)

        g3 = QGroupBox("ロボットと文字")
        f3 = QFormLayout(g3)
        self.name = QLineEdit(settings.get("robot_name", "せいりロボ"))
        self.scale = QComboBox()
        for val, lab in ((100, "標準"), (125, "大きめ（おすすめ）"), (150, "特大")):
            self.scale.addItem(lab, val)
        vals = [100, 125, 150]
        cur = int(settings.get("ui_scale", 125))
        self.scale.setCurrentIndex(vals.index(cur) if cur in vals else 1)
        f3.addRow("ロボットの名前", self.name)
        f3.addRow("文字の大きさ（開き直すと反映）", self.scale)
        words = QPushButton("ことばとボタンの文字を編集する…")
        words.clicked.connect(self._open_words)
        f3.addRow("", words)
        n3 = QLabel("メモ帳で開きます。保存した後、「最初にもどる」を押すと反映されます。")
        n3.setStyleSheet("color:#5F6368;")
        f3.addRow("", n3)
        lay.addWidget(g3)
        lay.addStretch(1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setStyleSheet("font-weight:bold; padding:6px 24px;")
        save.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(save)
        outer.addLayout(btns)
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(S(760), avail.width() - 40), min(S(620), avail.height() - 60))

    def _pick_exe(self, edit):
        p, _ = QFileDialog.getOpenFileName(self, "ソフトを選ぶ", str(BASE_DIR), "ソフト (*.exe)")
        if p:
            path = Path(p)
            try:
                edit.setText(path.relative_to(BASE_DIR).as_posix())
            except ValueError:
                edit.setText(str(path))

    def _open_words(self):
        if not WORDS_FILE.exists():
            Words(WORDS_FILE)
        if sys.platform == "win32":
            subprocess.Popen(["notepad.exe", str(WORDS_FILE)])
        else:
            QMessageBox.information(self, "ことば", str(WORDS_FILE))

    def _save(self):
        s = dict(self.settings)
        for step, edit in self.paths.items():
            s[step] = edit.text().strip()
        s["robot_name"] = self.name.text().strip() or "せいりロボ"
        s["ui_scale"] = self.scale.currentData()
        save_json(SETTINGS_FILE, s)
        self.result_settings = s
        self.accept()


# ---------------------------------------------------------------------------
# メイン画面
# ---------------------------------------------------------------------------
class Hub(QMainWindow):
    def __init__(self, settings: dict):
        super().__init__()
        self.settings = settings
        self.W = Words(WORDS_FILE)
        self.state = load_json(STATE_FILE, {})
        self.q = queue.Queue()
        self.phone = "unknown"
        self.scan = None
        self.scan_waiters = []
        self.wait_phone = False
        self.told_looking = False
        self.hidden = set()          # 「私の担当ではありません」(この起動の間だけ)
        self.celeron = None
        self.newyear_pick = {}
        self.turn = 0                # 話の番号。古い話の続きを止めるために使う
        self.still_timer = QTimer(self)
        self.still_timer.setSingleShot(True)
        self.still_timer.timeout.connect(self._phone_still)

        self.setWindowTitle(self.W("title"))
        scr = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1000, scr.width() - 40), min(780, scr.height() - 60))
        root = QWidget()
        root.setStyleSheet("background:#F1F3F4;")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        head = QWidget()
        head.setStyleSheet("background:#FFFFFF;")
        hh = QHBoxLayout(head)
        hh.setContentsMargins(20, 8, 20, 8)
        self.title_label = QLabel(self.W("title"))
        self.title_label.setStyleSheet("font-size:20px; font-weight:bold; color:#1F2328;")
        hh.addWidget(self.title_label)
        hh.addStretch(1)
        self.back_btn = QPushButton(self.W("btn_restart"))
        gear = QPushButton("⚙")
        gear.setToolTip("設定（管理者向け）")
        for b, slot in ((self.back_btn, self.restart), (gear, self.open_settings)):
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.setStyleSheet("QPushButton{font-size:17px; padding:7px 16px; background:#3C4043;"
                            "color:#FFFFFF; border-radius:8px; border:2px solid transparent;}"
                            "QPushButton:hover{border-color:#FFD54F;}")
            b.clicked.connect(slot)
            hh.addWidget(b)
        v.addWidget(head)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#DADCE0;")
        v.addWidget(line)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setStyleSheet("QScrollArea{background:#F1F3F4;} QScrollBar:vertical{width:16px;}")
        stage = QWidget()
        stage.setStyleSheet("background:#F1F3F4;")
        sv = QHBoxLayout(stage)
        sv.setContentsMargins(24, 14, 24, 20)
        sv.addStretch(1)
        self.col = QWidget()
        self.col.setMaximumWidth(S(760))
        self.col.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        cv = QVBoxLayout(self.col)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(12)
        # ロボットと、そのことばを1組にして、画面の中央に置く
        top = QHBoxLayout()
        top.setSpacing(16)
        rob = QVBoxLayout()
        rob.setSpacing(2)
        self.robot = Robot()
        rob.addWidget(self.robot, 0, Qt.AlignHCenter)
        self.name_label = QLabel(settings["robot_name"])
        self.name_label.setAlignment(Qt.AlignCenter)
        self.name_label.setStyleSheet("font-size:15px; color:#4B5563;")
        rob.addWidget(self.name_label)
        rob.addStretch(1)
        top.addLayout(rob)
        self.speech = QLabel()
        self.speech.setWordWrap(True)
        self.speech.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.speech.setTextFormat(Qt.RichText)
        self.speech.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.speech.setStyleSheet("font-size:26px; font-weight:bold; color:#1F2328;"
                                  "background:#FFFFFF; border:2px solid #DADCE0;"
                                  "border-radius:20px; padding:16px 22px;")
        top.addWidget(self.speech, 1)
        cv.addLayout(top)
        cv.addSpacing(4)
        self.btn_box = QVBoxLayout()
        self.btn_box.setSpacing(10)
        cv.addLayout(self.btn_box)
        cv.addStretch(1)
        sv.addWidget(self.col, 6)
        sv.addStretch(1)
        area.setWidget(stage)
        v.addWidget(area, 1)
        self.setCentralWidget(root)

        self.typer = QTimer(self)
        self.typer.timeout.connect(self._type_step)
        self.pump = QTimer(self)
        self.pump.timeout.connect(self._pump)
        self.pump.start(150)
        QTimer.singleShot(0, self._start_background)
        QTimer.singleShot(200, self.greet)

    # ===== 話す仕組み =====================================================
    def say(self, text, buttons=None, expr="normal", then=None, wave=False):
        """ロボットのことばを1つ表示する。話し終わってから、答えのボタンを出す。
        buttons は [(表示, 処理, 種類)] か、それを返す関数。"""
        self.turn += 1
        self._clear_buttons()
        self.robot.set_expr(expr)
        if wave:
            self.robot.wave()
        self._full = text
        self._pos = 0
        self._after = (buttons, then, self.turn)
        self.robot.set_talking(True)
        self._type_step()
        self.typer.start(32)

    def _type_step(self):
        self._pos += 2
        shown = html.escape(self._full[:self._pos]).replace("\n", "<br>")
        rest = html.escape(self._full[self._pos:]).replace("\n", "<br>")
        # まだ出ていない文字も透明で置き、文字が出るたびに画面が動かないようにする
        self.speech.setText(f"{shown}<span style='color:transparent'>{rest}</span>")
        if self._pos >= len(self._full):
            self.typer.stop()
            self.robot.set_talking(False)
            QTimer.singleShot(200, self._finish_turn)

    def _finish_turn(self):
        buttons, then, turn = self._after
        if turn != self.turn:
            return
        if callable(buttons):
            buttons = buttons()
        if buttons:
            self._show_buttons(buttons)
        if then:
            then()

    def _clear_buttons(self):
        while self.btn_box.count():
            it = self.btn_box.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()

    def _show_buttons(self, buttons):
        self._clear_buttons()
        for text, fn, kind in buttons:
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            if kind == "main":
                b.setStyleSheet(BTN_MAIN)
            elif kind in STEP_COLOR:
                b.setStyleSheet(btn_step(STEP_COLOR[kind]))
            else:
                b.setStyleSheet(BTN_SUB)
            b.clicked.connect(lambda _c=False, f=fn: f())
            self.btn_box.addWidget(b)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # 画面が低いときは、ロボットを小さくして、答えのボタンが見えるようにする
        self.robot.set_size(max(100, min(S(140), int(self.height() * 0.2))))

    def soft(self, step):
        return self.W(f"soft_{step}")

    # ===== あいさつと、やりたいことの一覧 =================================
    def remember(self, step, folder=None):
        self.state["last"] = {"step": step, "date": datetime.date.today().isoformat(),
                              "folder": str(folder) if folder else "",
                              "name": Path(folder).name if folder else ""}
        save_json(STATE_FILE, self.state)

    def _last_text(self):
        W = self.W
        last = self.state.get("last") or {}
        try:
            d = datetime.date.fromisoformat(last.get("date", ""))
        except ValueError:
            return ""
        days = (datetime.date.today() - d).days
        if days < 0 or days > 30:
            return ""
        when = (W("when_today") if days == 0 else W("when_yesterday") if days == 1
                else W("when_date", month=d.month, day=d.day))
        step = last.get("step")
        if step == "step3" and last.get("name"):
            what = W("last_step3_folder", folder=last["name"])
        elif step in ("step1", "step2", "step3"):
            what = W(f"last_{step}")
        else:
            return ""
        return W("greet_last", when=when, what=what)

    def _continue_button(self):
        last = self.state.get("last") or {}
        if last.get("step") == "step3" and last.get("folder"):
            p = Path(last["folder"])
            if p.is_dir() and count_photos(p):
                return [(self.W("btn_continue", folder=p.name),
                         lambda: self.open_step("step3", ["--open", str(p)], folder=p),
                         "step3")]
        return []

    def menu_buttons(self):
        W = self.W
        btns = self._continue_button()
        btns += [(W("btn_import"), self.want_import, "step1"),
                 (W("btn_sort"), self.want_sort, "step2"),
                 (W("btn_inside"), self.want_sort_inside, "step3")]
        # 新年度のフォルダは、聞く時期(3月〜4月)で、まだないときだけ出す
        if (datetime.date.today().month in self.settings["newyear_months"]
                and self._newyear_info(any_month=True)):
            btns.append((W("btn_newyear"), self.want_newyear, "sub"))
        btns.append((W("btn_help"), self.want_help, "sub"))
        return btns

    def greet(self):
        W = self.W
        hour = datetime.datetime.now().hour
        lines = [W("greet_morning") if hour < 11 else
                 W("greet_evening") if hour >= 18 else W("greet_day")]
        last = self._last_text()
        if last:
            lines.append(last)
        lines.append(W("greet_ask"))
        self.say("\n".join(lines), self.menu_buttons, expr="happy", wave=True)

    def restart(self):
        self.W.reload()  # ことばのファイルを読み直す
        self.title_label.setText(self.W("title"))
        self.back_btn.setText(self.W("btn_restart"))
        self.wait_phone = False
        self.still_timer.stop()
        self.greet()

    def anything_else(self, prefix=""):
        text = (prefix + "\n" if prefix else "") + self.W("else_ask")
        self.say(text, lambda: self.menu_buttons() + [(self.W("btn_bye"), self.bye, "sub")])

    def bye(self):
        self.say(self.W("bye"), expr="happy", wave=True,
                 then=lambda: QTimer.singleShot(1800, self.close))

    def need_scan(self, fn):
        if self.scan is not None:
            fn()
        else:
            self.say(self.W("wait_scan"), expr="think")
            self.scan_waiters.append(fn)

    def open_step(self, step, args=(), intro="", folder=None):
        text = (intro + "\n" if intro else "") + self.W("open_step", soft=self.soft(step))
        self.say(text, expr="happy",
                 then=lambda: QTimer.singleShot(1300, lambda: self.launch(step, args, folder)))

    # ===== スマホから写真を入れる (会話で1つずつ案内する) ===================
    def want_import(self):
        self.wait_phone = True
        self.told_looking = False
        if self.phone == "ok":
            return self._phone_ready(first=True)
        if self.phone == "unknown":
            return self.say(self.W("phone_checking"), expr="think")
        if self.phone in ("locked", "nodcim"):
            return self.q_unlock()
        self.q_cable()

    def _phone_ready(self, first=False):
        self.wait_phone = False
        self.still_timer.stop()
        self.open_step("step1", intro=self.W("phone_ok_first" if first else "phone_ok_now"))

    def _stop_btn(self):
        return (self.W("btn_stop"), self._stop_phone, "sub")

    def q_cable(self):
        W = self.W
        self.say(W("q_cable"), [(W("btn_yes"), self.q_unlock, "main"),
                                (W("btn_no"), self.do_cable, "sub"), self._stop_btn()])

    def do_cable(self):
        W = self.W
        self.say(W("do_cable"), [(W("btn_connected"), self.q_unlock, "main"),
                                 (W("btn_cannot_cable"), self.cannot_cable, "sub"),
                                 self._stop_btn()])

    def cannot_cable(self):
        W = self.W
        self.say(W("cannot_cable"), [(W("btn_found_cable"), self.do_cable, "main"),
                                     self._stop_btn()], expr="trouble")

    def q_unlock(self):
        W = self.W
        self.say(W("q_unlock"), [(W("btn_yes"), self.q_allow, "main"),
                                 (W("btn_no"), self.do_unlock, "sub"), self._stop_btn()])

    def do_unlock(self):
        W = self.W
        self.say(W("do_unlock"), [(W("btn_done"), self.q_allow, "main"),
                                  (W("btn_cannot_unlock"), self.cannot_unlock, "sub"),
                                  self._stop_btn()])

    def cannot_unlock(self):
        W = self.W
        self.say(W("cannot_unlock"), [(W("btn_unlocked"), self.q_allow, "main"),
                                      self._stop_btn()], expr="trouble")

    def q_allow(self):
        W = self.W
        self.say(W("q_allow"), [(W("btn_shown"), self.do_allow, "main"),
                                (W("btn_not_shown"), self.do_pull, "sub")])

    def do_allow(self):
        W = self.W
        self.say(W("do_allow"), [(W("btn_pressed"), self.wait_for_phone, "main"),
                                 (W("btn_no_allow_button"), self.cannot_allow, "sub")])

    def cannot_allow(self):
        W = self.W
        self.say(W("cannot_allow"), [(W("btn_reconnected"), self.q_allow, "main"),
                                     self._stop_btn()], expr="trouble")

    def do_pull(self):
        W = self.W
        self.say(W("do_pull"), [(W("btn_done"), self.q_usb, "main"),
                                (W("btn_cannot_pull"), self.cannot_pull, "sub")])

    def cannot_pull(self):
        W = self.W
        self.say(W("cannot_pull"), [(W("btn_done"), self.q_usb, "main"),
                                    (W("btn_still_cannot"), self.do_settings, "sub")],
                 expr="trouble")

    def q_usb(self):
        W = self.W
        self.say(W("q_usb"), [(W("btn_have"), self.do_usb, "main"),
                              (W("btn_have_not"), self.do_settings, "sub")])

    def do_usb(self):
        W = self.W
        self.say(W("do_usb"), [(W("btn_selected"), self.wait_for_phone, "main"),
                               (W("btn_no_file_transfer"), self.cannot_file_transfer, "sub")])

    def cannot_file_transfer(self):
        W = self.W
        self.say(W("cannot_file_transfer"), [(W("btn_selected"), self.wait_for_phone, "main"),
                                             (W("btn_try_settings"), self.do_settings, "sub")],
                 expr="trouble")

    def do_settings(self):
        W = self.W
        self.say(W("do_settings"), [(W("btn_selected"), self.wait_for_phone, "main"),
                                    (W("btn_not_found"), self.cannot_settings, "sub")])

    def cannot_settings(self):
        W = self.W
        self.say(W("cannot_settings"), [(W("btn_detail"), lambda: self.launch("step1"), "sub"),
                                        self._stop_btn()], expr="trouble")

    def wait_for_phone(self):
        if self.phone == "ok":
            return self._phone_ready()
        self.say(self.W("wait_phone"), expr="think")
        self.still_timer.start(12000)

    def _phone_still(self):
        if not self.wait_phone or self.phone == "ok":
            return
        W = self.W
        self.say(W("phone_still"), [(W("btn_reconnected"), self.wait_for_phone, "main"),
                                    (W("btn_from_start"), self.q_cable, "sub"),
                                    (W("btn_detail"), lambda: self.launch("step1"), "sub"),
                                    self._stop_btn()], expr="trouble")

    def _stop_phone(self):
        self.wait_phone = False
        self.still_timer.stop()
        self.anything_else(self.W("stop_phone"))

    # ===== クラスごとに分ける ==============================================
    def want_sort(self):
        self.need_scan(self._sort_reply)

    def _sort_reply(self):
        W = self.W
        n = self.scan["tmp_count"]
        if n:
            self.open_step("step2", intro=W("sort_found", count=n))
        else:
            self.say(W("sort_none"), [(W("btn_yes_import"), self.want_import, "step1"),
                                      (W("btn_no"), self.anything_else, "sub")], expr="think")

    # ===== さらに分ける ====================================================
    def want_sort_inside(self):
        self.need_scan(self._inside_reply)

    def _inside_reply(self):
        W = self.W
        items = [it for it in self.scan["unsorted"] if it[0] not in self.hidden]
        if not items:
            self.say(W("inside_none"),
                     [(W("btn_list"), lambda: self.open_step("step3"), "step3"),
                      (W("btn_other"), self.anything_else, "sub")], expr="think")
            return
        btns = [(W("inside_item", folder=name, count=n),
                 lambda p=path, nm=name: self.open_step(
                     "step3", ["--open", str(p)], intro=W("inside_pick", folder=nm), folder=p),
                 "step3")
                for name, path, n in items[:6]]
        btns.append((W("btn_not_mine"), lambda: self._not_mine(items), "sub"))
        self.say(W("inside_ask"), btns)

    def _not_mine(self, items):
        W = self.W
        self.hidden.update(it[0] for it in items[:6])
        self.say(W("not_mine"), [(W("btn_pick_list"), lambda: self.open_step("step3"), "step3"),
                                 (W("btn_other"), self.anything_else, "sub")])

    # ===== 新年度のフォルダ ================================================
    def _newyear_info(self, any_month=False):
        s = self.scan
        if not s or not s["work_dir"] or not s["classes"]:
            return None
        today = datetime.date.today()
        if not any_month:
            if today.month not in self.settings["newyear_months"]:
                return None
            until = self.state.get("newyear_snooze_until", "")
            if until and today.isoformat() < until:
                return None
        year = fiscal_year(today) if today.month == 4 else fiscal_year(today) + 1
        names = [s["fmt"].replace("{year}", str(year)).replace("{class}", c)
                 for c in s["classes"]]
        missing = [m for m in names if m not in s["existing"]]
        if not missing:
            return None
        return {"month": today.month, "year": year, "missing": missing,
                "kind": self.W("kind_this") if today.month == 4 else self.W("kind_next")}

    def want_newyear(self):
        self.need_scan(lambda: self._newyear_start())

    def _newyear_start(self, info=None, seasonal=False):
        W = self.W
        info = info or self._newyear_info(any_month=True)
        if not info:
            return self.anything_else(W("ny_ready"))
        text = (W("ny_season", month=info["month"]) + "\n" if seasonal else "") + \
            W("ny_ask", kind=info["kind"], year=info["year"])
        self.say(text, [(W("btn_ny_yes"), lambda: self._newyear_confirm(info), "main"),
                        (W("btn_later"), self._newyear_later, "sub")])

    def _newyear_confirm(self, info):
        W = self.W
        self.newyear_pick = {n: True for n in info["missing"]}
        listing = "\n".join("・" + n for n in info["missing"])
        self.say(W("ny_confirm", count=len(info["missing"])) + "\n" + listing,
                 [(W("btn_ok"), lambda: self._newyear_make(info), "main"),
                  (W("btn_change"), lambda: self._newyear_edit(info), "sub"),
                  (W("btn_cancel"), self._newyear_later, "sub")])

    def _edit_buttons(self, info):
        W = self.W
        btns = []
        for n in info["missing"]:
            on = self.newyear_pick.setdefault(n, True)
            btns.append((("☑  " if on else "☐  ") + n + "　" + (W("ny_on") if on else W("ny_off")),
                         lambda nn=n: self._toggle_pick(info, nn), "sub"))
        btns.append((W("btn_make"), lambda: self._newyear_make(info), "main"))
        return btns

    def _newyear_edit(self, info):
        self.say(self.W("ny_edit"), lambda: self._edit_buttons(info))

    def _toggle_pick(self, info, name):
        self.newyear_pick[name] = not self.newyear_pick.get(name, True)
        self._show_buttons(self._edit_buttons(info))

    def _newyear_make(self, info):
        W = self.W
        names = [n for n, on in self.newyear_pick.items() if on]
        self.state["newyear_snooze_until"] = datetime.date(
            datetime.date.today().year, 5, 1).isoformat()
        save_json(STATE_FILE, self.state)
        if not names:
            return self.anything_else(W("ny_none"))
        wd = self.scan["work_dir"]
        made, failed = [], []
        for n in names:
            try:
                (wd / n).mkdir()
                made.append(n)
                self.scan["existing"].add(n)
            except OSError:
                failed.append(n)
        if failed:
            self.say(W("ny_failed") + "\n" + "\n".join("・" + n for n in failed),
                     [(W("btn_understood"), self.anything_else, "sub")], expr="trouble")
        else:
            self.say(W("ny_made", count=len(made)) + "\n" + "\n".join("・" + n for n in made),
                     [(W("btn_next"), self.anything_else, "main")], expr="happy")

    def _newyear_later(self):
        days = int(self.settings["snooze_days"])
        until = datetime.date.today() + datetime.timedelta(days=days)
        self.state["newyear_snooze_until"] = until.isoformat()
        save_json(STATE_FILE, self.state)
        self.anything_else(self.W("ny_later", days=days))

    # ===== 何をすればいいか、わからない ======================================
    def want_help(self):
        self.say(self.W("help_start"), expr="think",
                 then=lambda: QTimer.singleShot(700, lambda: self.need_scan(self._help_reply)))

    def _help_reply(self):
        W = self.W
        if self.phone == "ok":
            self.say(W("help_phone"), [(W("btn_yes_put"), self.want_import, "step1"),
                                       (W("btn_no"), self._help_after_phone, "sub")])
            return
        self._help_after_phone()

    def _help_after_phone(self):
        W = self.W
        n = self.scan["tmp_count"]
        if n:
            self.say(W("help_tmp", count=n), [(W("btn_yes_sort"), self._sort_reply, "step2"),
                                              (W("btn_no"), self._help_after_tmp, "sub")])
            return
        self._help_after_tmp()

    def _help_after_tmp(self):
        W = self.W
        items = [it for it in self.scan["unsorted"] if it[0] not in self.hidden]
        if items:
            return self._inside_reply()
        ny = self._newyear_info()
        if ny:
            return self._newyear_start(ny, seasonal=True)
        self.say(W("help_done"),
                 [(W("btn_import"), self.want_import, "step1"),
                  (W("btn_open_step2"), lambda: self.open_step("step2"), "step2"),
                  (W("btn_list"), lambda: self.open_step("step3"), "step3"),
                  (W("btn_bye"), self.bye, "sub")], expr="happy")

    # ===== ソフトを開く ===================================================
    def launch(self, step, args=(), folder=None):
        W = self.W
        exe = find_exe(self.settings, step)
        if exe is None:
            return self.say(W("err_missing"), [(W("btn_understood"), self.anything_else, "sub")],
                            expr="trouble")
        cmd = [sys.executable, str(exe), *args] if exe.suffix == ".py" else [str(exe), *args]
        try:
            proc = subprocess.Popen(cmd, cwd=str(exe.parent))
        except OSError:
            return self.say(W("err_open"), [(W("btn_understood"), self.anything_else, "sub")],
                            expr="trouble")
        self.wait_phone = False
        self.still_timer.stop()
        self.remember(step, folder)
        self.hide()  # 画面は1つだけにする

        def wait():
            proc.wait()
            self.q.put(("closed", step))
        threading.Thread(target=wait, daemon=True).start()

    def open_settings(self):
        r = QMessageBox.question(self, "設定（管理者向け）",
                                 "この画面は管理者向けです。\n開きますか？",
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        dlg = SettingsDialog(self.settings, self.scan, self)
        if dlg.exec() == QDialog.Accepted and dlg.result_settings:
            self.settings = dlg.result_settings
            self.name_label.setText(self.settings["robot_name"])
            self.scan = None
            threading.Thread(target=self._scan_worker, daemon=True).start()
            self.restart()

    # ===== 裏で行う確認 ===================================================
    def _start_background(self):
        threading.Thread(target=self._scan_worker, daemon=True).start()
        PhoneWatcher(self.q).start()

    def _scan_worker(self):
        try:
            res = scan_state(self.settings)
        except Exception:  # noqa: BLE001
            res = empty_scan()
        self.q.put(("scan", res))

    def _pump(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "scan":
                    self.scan = data
                    waiters, self.scan_waiters = self.scan_waiters, []
                    for fn in waiters:
                        fn()
                elif kind == "looking":
                    if self.wait_phone and not self.told_looking:
                        self.told_looking = True
                        if self.celeron is None:
                            self.celeron = is_celeron()
                        text = self.W("phone_looking")
                        if self.celeron:
                            text += "\n" + self.W("phone_celeron")
                        self.say(text, expr="think")
                elif kind == "phone":
                    prev, self.phone = self.phone, data
                    if not self.wait_phone or prev == data:
                        continue
                    if data == "ok":
                        self._phone_ready(first=(prev == "unknown"))
                    elif prev == "unknown":
                        # 確認が終わったので、会話の案内を始める
                        self.q_unlock() if data in ("locked", "nodcim") else self.q_cable()
                elif kind == "closed":
                    self.show()
                    self.raise_()
                    self.activateWindow()
                    self.scan = None
                    threading.Thread(target=self._scan_worker, daemon=True).start()
                    self.anything_else(self.W("welcome_back"))
        except queue.Empty:
            pass


def main():
    settings = load_settings()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    install_scaling(int(settings.get("ui_scale", 125)))
    fams = set(QFontDatabase.families())
    fam = next((f for f in ("BIZ UDPGothic", "BIZ UDPゴシック", "Yu Gothic UI", "Meiryo")
                if f in fams), None)
    font = QFont(fam) if fam else app.font()
    font.setPointSize(S(12))
    app.setFont(font)
    w = Hub(settings)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
