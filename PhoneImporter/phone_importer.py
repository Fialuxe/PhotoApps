# -*- coding: utf-8 -*-
"""スマホ写真取り込みツール (PhoneImporter)

Android スマートフォンのカメラの写真と動画を、パソコンの作業フォルダへコピーする。
取り込みが確認できた写真だけを、スマートフォンから削除する機能もある。
"""
import datetime
import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
                               QFormLayout, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QProgressBar, QPushButton,
                               QScrollArea, QSpinBox, QStackedWidget,
                               QVBoxLayout, QWidget)

import phone_core as core
from phone_core import (DATA_DIR, SETTINGS_FILE, STAGING_DIR, CACHE_DIR,
                        WINDOW_FILE, CONFIG_DIR, ImportRecord, Worker, day_label,
                        default_folder_checked, fiscal_year_today, folder_year,
                        name_problem, resolve, to_stored, work_folders)

APP_TITLE = "スマホ写真取り込みツール"
THUMB = 150  # 縮小画像の大きさ (px)

# ---------------------------------------------------------------------------
# 文字の大きさ
# 利用者は40代以上を想定する。画面の文字は、設定の倍率でまとめて拡大する。
# ---------------------------------------------------------------------------
SCALE_CHOICES = [(100, "標準"), (125, "大きめ（おすすめ）"), (150, "特大")]
_UI = {"scale": 1.25}
_FONT_RE = re.compile(r"(font-size:\s*)(\d+)px")
_IND_RE = re.compile(r"(::indicator\{width:)(\d+)(px; height:)(\d+)px")


def S(n: int) -> int:
    """寸法を文字の倍率に合わせる。"""
    return int(round(n * _UI["scale"]))


def scale_css(css: str) -> str:
    css = _FONT_RE.sub(lambda m: f"{m.group(1)}{S(int(m.group(2)))}px", css)
    return _IND_RE.sub(lambda m: f"{m.group(1)}{S(int(m.group(2)))}{m.group(3)}"
                                 f"{S(int(m.group(4)))}px", css)


def install_scaling(percent: int):
    """すべての部品のスタイルシートの文字の大きさを、倍率に合わせて書き換える。"""
    _UI["scale"] = max(0.8, min(2.0, percent / 100))
    if getattr(QWidget, "_scaled_css", False):
        return
    original = QWidget.setStyleSheet

    def set_scaled(self, css):
        original(self, scale_css(css))
    QWidget.setStyleSheet = set_scaled
    QWidget._scaled_css = True


# ---------------------------------------------------------------------------
# 部品
# ---------------------------------------------------------------------------
BTN_CSS = ("QPushButton{font-size:17px; padding:8px 16px; background:#3C4043;"
           "color:#FFFFFF; border:2px solid transparent; border-radius:8px;}"
           "QPushButton:hover{border-color:#FFD54F;}"
           "QPushButton:disabled{color:#9AA0A6; background:#DADCE0;}")
BIG_GREEN = ("QPushButton{font-size:22px; font-weight:bold; padding:14px 30px;"
             "background:#188038; color:#FFFFFF; border:3px solid transparent;"
             "border-radius:10px;}"
             "QPushButton:hover{border-color:#FFD54F;}"
             "QPushButton:disabled{background:#A8C7B0;}")
BIG_RED = BIG_GREEN.replace("#188038", "#B3261E").replace("#A8C7B0", "#E6B8B5")
CHECK_ICON = DATA_DIR / "_ui" / "check.png"


def indicator_css(size: int) -> str:
    """はっきり見えるチェック欄。チェックすると緑に白い印。"""
    return (f"QCheckBox::indicator{{width:{size}px; height:{size}px;"
            "border:3px solid #5F6368; border-radius:6px; background:#FFFFFF;}"
            "QCheckBox::indicator:hover{border-color:#1A73E8;}"
            "QCheckBox::indicator:checked{background:#188038; border-color:#188038;"
            f"image:url({CHECK_ICON.as_posix()});}}"
            "QCheckBox::indicator:disabled{background:#E8EAED; border-color:#BDC1C6;}")


def make_check_icon():
    from PySide6.QtGui import QPainter, QPen
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#FFFFFF"), 9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline([QPointF(14, 34), QPointF(27, 47), QPointF(51, 19)])
    p.end()
    CHECK_ICON.parent.mkdir(parents=True, exist_ok=True)
    pm.save(str(CHECK_ICON))


CHECK_CSS = ("QCheckBox{font-size:21px; font-weight:bold; color:#202124; spacing:12px;}"
             + indicator_css(30))


def make_button(text, tip="", css=BTN_CSS):
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.NoFocus)
    b.setCursor(QCursor(Qt.PointingHandCursor))
    b.setStyleSheet(css)
    return b


def cover_pixmap(pm: QPixmap, w: int, h: int) -> QPixmap:
    if pm.isNull():
        return QPixmap()
    s = pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return s.copy((s.width() - w) // 2, (s.height() - h) // 2, w, h)


def thumb_label() -> QLabel:
    lab = QLabel("読み込み中…")
    lab.setFixedSize(S(THUMB), S(int(THUMB * 0.75)))
    lab.setAlignment(Qt.AlignCenter)
    lab.setStyleSheet("background:#E8EAED; color:#80868B; font-size:16px;"
                      "border-radius:6px;")
    return lab


def video_label(lab: QLabel):
    lab.setText("▶\n動画")
    lab.setStyleSheet("background:#3C4043; color:#FFFFFF; font-size:20px;"
                      "border-radius:6px;")


def count_text(files) -> str:
    n_v = sum(1 for f in files if f["video"])
    n_p = len(files) - n_v
    parts = []
    if n_p:
        parts.append(f"写真 {n_p} 枚")
    if n_v:
        parts.append(f"動画 {n_v} 本")
    return "・".join(parts) or "なし"


def estimate_minutes(files) -> int:
    """Celeron と USB の速さを考えた、おおよその時間。"""
    sec = len(files) * 0.6 + sum(f["size"] for f in files) / 8_000_000
    return max(1, round(sec / 60))


def ask(parent, title, text, yes="はい", no="いいえ", default_no=True) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Question)
    box.setStyleSheet("QLabel{font-size:17px;} QPushButton{font-size:16px; padding:6px 18px;}")
    by = box.addButton(yes, QMessageBox.YesRole)
    bn = box.addButton(no, QMessageBox.NoRole)
    box.setDefaultButton(bn if default_no else by)
    box.exec()
    return box.clickedButton() is by


def inform(parent, title, text, warn=False):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Warning if warn else QMessageBox.Information)
    box.setStyleSheet("QLabel{font-size:17px;} QPushButton{font-size:16px; padding:6px 18px;}")
    box.exec()


class DayRow(QFrame):
    """1日分の写真をまとめた行。チェックで選ぶ。"""
    changed = Signal()
    show_all = Signal(object)

    def __init__(self, day: str, files: list, note: str, note_color: str,
                 checked: bool, samples: int, enabled=True, parent=None):
        super().__init__(parent)
        self.day = day
        self.files = files
        self.requested = False
        self.setObjectName("row")
        self.setStyleSheet("QFrame#row{background:#FFFFFF; border:2px solid #DADCE0;"
                           "border-radius:12px;}"
                           "QFrame#row:hover{border-color:#1A73E8;}")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 12)
        top = QHBoxLayout()
        self.check = QCheckBox(day_label(day))
        self.check.setStyleSheet(CHECK_CSS)
        self.check.setChecked(checked)
        self.check.setEnabled(enabled)
        self.check.setFocusPolicy(Qt.NoFocus)
        self.check.toggled.connect(lambda _c: self.changed.emit())
        top.addWidget(self.check)
        top.addSpacing(16)
        cnt = QLabel(count_text(files))
        cnt.setStyleSheet("font-size:18px; color:#3C4043;")
        top.addWidget(cnt)
        if note:
            nl = QLabel(note)
            nl.setStyleSheet(f"font-size:17px; font-weight:bold; color:{note_color};")
            top.addSpacing(12)
            top.addWidget(nl)
        top.addStretch(1)
        allb = make_button("この日をすべて見る", "この日の写真をすべて縮小画像で見る")
        allb.clicked.connect(lambda: self.show_all.emit(self))
        top.addWidget(allb)
        v.addLayout(top)
        self.thumbs = []
        if samples > 0:
            h = QHBoxLayout()
            h.setSpacing(8)
            for f in files[:samples]:
                lab = thumb_label()
                lab.setAttribute(Qt.WA_TransparentForMouseEvents)
                if f["video"]:
                    video_label(lab)
                else:
                    self.thumbs.append((f, lab))
                h.addWidget(lab)
            more = len(files) - samples
            if more > 0:
                m = QLabel(f"ほか {more} 件")
                m.setStyleSheet("font-size:16px; color:#5F6368;")
                h.addWidget(m)
            h.addStretch(1)
            v.addLayout(h)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.check.isEnabled():
            self.check.toggle()


class DayDialog(QDialog):
    """1日分の写真をすべて縮小画像で表示する。"""

    def __init__(self, title: str, files: list, request, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1100, avail.width() - 60), min(800, avail.height() - 60))
        v = QVBoxLayout(self)
        head = QLabel(f"{title}　{count_text(files)}")
        head.setStyleSheet("font-size:22px; font-weight:bold;")
        v.addWidget(head)
        area = QScrollArea()
        area.setWidgetResizable(True)
        body = QWidget()
        grid = QGridLayout(body)
        grid.setSpacing(10)
        cols = max(1, (self.width() - 60) // (S(THUMB) + 14))
        for i, f in enumerate(files):
            box = QVBoxLayout()
            lab = thumb_label()
            if f["video"]:
                video_label(lab)
            else:
                request(f, lab)
            name = QLabel(f["name"])
            name.setStyleSheet("font-size:15px; color:#5F6368;")
            name.setFixedWidth(S(THUMB))
            w = QWidget()
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(lab)
            box.addWidget(name)
            w.setLayout(box)
            grid.addWidget(w, i // cols, i % cols)
        area.setWidget(body)
        v.addWidget(area, 1)
        close = make_button("閉じる")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        v.addLayout(row)


class DestPickerDialog(QDialog):
    """取り込み先のフォルダを選ぶ。"""

    def __init__(self, work_dir: Path, last: str, presort: str = "", parent=None):
        super().__init__(parent)
        self.work_dir = work_dir
        self.presort = presort
        self.result_path = None
        self.setWindowTitle("取り込み先を選ぶ")
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(S(560), avail.width() - 40), min(S(700), avail.height() - 60))
        v = QVBoxLayout(self)
        intro = QLabel("写真を入れるフォルダを選んで、「このフォルダに取り込む」を押してください。")
        intro.setWordWrap(True)
        intro.setStyleSheet("font-size:18px;")
        v.addWidget(intro)
        self.list = QListWidget()
        self.list.setStyleSheet("QListWidget{font-size:20px;}"
                                "QListWidget::item{padding:8px;}"
                                "QListWidget::item:selected{background:#1A73E8; color:white;}")
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        new = make_button("＋ 新しいフォルダ")
        new.clicked.connect(self._new)
        row.addWidget(new)
        row.addStretch(1)
        cancel = make_button("キャンセル")
        cancel.clicked.connect(self.reject)
        self.ok = make_button("このフォルダに取り込む", css=BIG_GREEN)
        self.ok.clicked.connect(self._ok)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        v.addLayout(row)
        self.list.itemSelectionChanged.connect(
            lambda: self.ok.setEnabled(self._selected() is not None))
        self.list.itemDoubleClicked.connect(lambda _i: self._ok())
        # 仕分け前の写真の置き場所があれば、それを初めから選んでおく
        self._fill(presort or last)

    def _fill(self, select: str):
        self.list.clear()
        target = None
        if self.presort:
            head = QListWidgetItem("まだクラスに分けていない写真")
            head.setFlags(Qt.NoItemFlags)
            f = head.font()
            f.setBold(True)
            head.setFont(f)
            head.setForeground(QColor("#5F6368"))
            self.list.addItem(head)
            it = QListWidgetItem("　仕分け前の写真（次に STEP 2 で分けます）")
            it.setData(Qt.UserRole, self.presort)
            self.list.addItem(it)
            if select == self.presort:
                target = it
        groups = {}
        for p in work_folders(self.work_dir):
            groups.setdefault(folder_year(p.name), []).append(p)
        years = sorted((y for y in groups if y is not None), reverse=True)
        for y in years + ([None] if None in groups else []):
            head = QListWidgetItem(f"{y}年度" if y else "その他")
            head.setFlags(Qt.NoItemFlags)
            f = head.font()
            f.setBold(True)
            head.setFont(f)
            head.setForeground(QColor("#5F6368"))
            self.list.addItem(head)
            for p in groups[y]:
                it = QListWidgetItem("　" + p.name)
                it.setData(Qt.UserRole, str(p))
                self.list.addItem(it)
                if str(p) == select:
                    target = it
        if target:
            self.list.setCurrentItem(target)
            self.list.scrollToItem(target)
        self.ok.setEnabled(self._selected() is not None)

    def _selected(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it and it.data(Qt.UserRole) else None

    def _new(self):
        name, ok = QInputDialog.getText(self, "新しいフォルダ",
                                        "作るフォルダの名前を入力してください。\n"
                                        f"例: {fiscal_year_today()}_Aぐみ")
        if not ok:
            return
        name = name.strip()
        msg = name_problem(name)
        if not msg and (self.work_dir / name).exists():
            msg = "同じ名前のフォルダがすでにあります。"
        if msg:
            inform(self, "作れません", msg, warn=True)
            return
        try:
            (self.work_dir / name).mkdir()
        except OSError as e:
            inform(self, "作れません", str(e), warn=True)
            return
        core.write_log("フォルダ作成", self.work_dir / name)
        self._fill(str(self.work_dir / name))

    def _ok(self):
        sel = self._selected()
        if sel:
            self.result_path = Path(sel)
            try:
                self.result_path.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                inform(self, "選べません", str(e), warn=True)
                return
            self.accept()


class ProgressDialog(QDialog):
    def __init__(self, title: str, verb: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self.setModal(True)
        self.resize(S(560), S(240))
        self.verb = verb
        v = QVBoxLayout(self)
        self.label = QLabel("準備しています…")
        self.label.setStyleSheet("font-size:22px; font-weight:bold;")
        self.name = QLabel("")
        self.name.setStyleSheet("font-size:15px; color:#5F6368;")
        self.bar = QProgressBar()
        self.bar.setStyleSheet("QProgressBar{height:30px; font-size:16px;}")
        note = QLabel("終わるまで、スマホのケーブルを抜かないでください。")
        note.setStyleSheet("font-size:17px; color:#B3261E;")
        self.cancel = make_button("中止する", "今の写真が終わったところで止めます")
        v.addWidget(self.label)
        v.addWidget(self.name)
        v.addWidget(self.bar)
        v.addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel)
        v.addLayout(row)

    def update_progress(self, i, n, name):
        self.bar.setMaximum(max(n, 1))
        self.bar.setValue(i)
        self.label.setText(f"{self.verb}しています…　{min(i + 1, n)} / {n}")
        self.name.setText(name)

    def keyPressEvent(self, e):
        if e.key() != Qt.Key_Escape:
            super().keyPressEvent(e)


class SettingsDialog(QDialog):
    def __init__(self, s: dict, record: ImportRecord, parent=None):
        super().__init__(parent)
        self.setWindowTitle("設定（管理者向け）")
        self.record = record
        self.result_settings = None
        outer = QVBoxLayout(self)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        area.setWidget(body)
        outer.addWidget(area, 1)
        intro = QLabel("ここは管理者向けの設定画面です。\n"
                       "「保存」を押すまで、変更は反映されません。\n"
                       "迷ったときは「キャンセル」を押してください。")
        intro.setWordWrap(True)
        intro.setStyleSheet("background:#FFF4D6; color:#5A4300; padding:10px;"
                            "border-radius:6px;")
        lay.addWidget(intro)

        g1 = QGroupBox("取り込み先")
        f1 = QFormLayout(g1)
        self.work = QLineEdit(s["WORK_DIR"])
        r = QHBoxLayout()
        r.addWidget(self.work, 1)
        b = QPushButton("フォルダを選ぶ…")
        b.clicked.connect(self._pick)
        r.addWidget(b)
        f1.addRow("作業フォルダ (WORK_DIR)", r)
        tip = QLabel("フォルダ内仕分けツールと同じフォルダを指定してください。")
        tip.setStyleSheet("color:#5F6368;")
        f1.addRow("", tip)
        self.presort = QLineEdit(s.get("presort_dest", ""))
        r2 = QHBoxLayout()
        r2.addWidget(self.presort, 1)
        b2 = QPushButton("フォルダを選ぶ…")
        b2.clicked.connect(lambda: self._pick_into(self.presort))
        r2.addWidget(b2)
        f1.addRow("仕分け前の写真の置き場所", r2)
        tip2 = QLabel("写真仕分けツールの一時保存先を指定します。取り込み先の一覧の一番上に表示し、"
                      "初めから選んでおきます。空にすると表示しません。")
        tip2.setWordWrap(True)
        tip2.setStyleSheet("color:#5F6368;")
        f1.addRow("", tip2)
        lay.addWidget(g1)

        g0 = QGroupBox("画面")
        f0 = QFormLayout(g0)
        self.scale = QComboBox()
        for val, label in SCALE_CHOICES:
            self.scale.addItem(label, val)
        idx = [v for v, _l in SCALE_CHOICES].index(int(s.get("ui_scale", 125))) \
            if int(s.get("ui_scale", 125)) in [v for v, _l in SCALE_CHOICES] else 1
        self.scale.setCurrentIndex(idx)
        f0.addRow("文字の大きさ", self.scale)
        sn = QLabel("変更は、アプリを開き直すと反映されます。")
        sn.setStyleSheet("color:#5F6368;")
        f0.addRow("", sn)
        lay.addWidget(g0)

        g2 = QGroupBox("取り込み")
        f2 = QFormLayout(g2)
        self.remember = QCheckBox("取り込んだ写真を記録し、次回は「取り込み済み」と表示する")
        self.remember.setChecked(bool(s["remember_imported"]))
        self.videos = QCheckBox("動画も取り込む")
        self.videos.setChecked(bool(s["include_videos"]))
        self.samples = QSpinBox()
        self.samples.setRange(0, 8)
        self.samples.setValue(int(s["samples_per_day"]))
        self.samples.setSuffix(" 枚")
        f2.addRow("", self.remember)
        f2.addRow("", self.videos)
        f2.addRow("1日ごとに表示する縮小画像", self.samples)
        note = QLabel("記録がオフの場合、スマホからの削除は、そのとき取り込んだ写真だけが対象です。")
        note.setWordWrap(True)
        note.setStyleSheet("color:#5F6368;")
        f2.addRow("", note)
        clear = QPushButton("取り込み記録を消す…")
        clear.clicked.connect(self._clear_record)
        f2.addRow("", clear)
        lay.addWidget(g2)
        lay.addStretch(1)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        outer.addWidget(line)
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
        self.resize(min(S(720), avail.width() - 40), min(S(600), avail.height() - 60))

    def _pick(self):
        self._pick_into(self.work)

    def _pick_into(self, edit):
        p = QFileDialog.getExistingDirectory(self, "フォルダを選ぶ",
                                             str(resolve(edit.text()) or core.APP_DIR))
        if p:
            edit.setText(p if edit is self.presort else to_stored(p))

    def _clear_record(self):
        if ask(self, "取り込み記録を消す",
               "取り込み記録を消します。\n"
               "次回から、取り込み済みの写真も「まだ取り込んでいない」と表示されます。\n"
               "写真そのものは消えません。\n\n消しますか？", yes="消す", no="やめる"):
            self.record.clear()
            inform(self, "取り込み記録を消す", "取り込み記録を消しました。")

    def _save(self):
        s = dict(self.parent().settings) if self.parent() else {}
        s.update({"WORK_DIR": self.work.text().strip(),
                  "remember_imported": self.remember.isChecked(),
                  "include_videos": self.videos.isChecked(),
                  "samples_per_day": self.samples.value(),
                  "ui_scale": self.scale.currentData(),
                  "presort_dest": self.presort.text().strip()})
        wd = resolve(s["WORK_DIR"])
        if not s["WORK_DIR"]:
            inform(self, "保存できません", "作業フォルダが空です。", warn=True)
            return
        if not wd.is_dir():
            if not ask(self, "フォルダがありません",
                       f"次のフォルダがありません。作成しますか？\n\n{wd}", default_no=False):
                return
            try:
                wd.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                inform(self, "作成できません", str(e), warn=True)
                return
        if not ask(self, "確認", "設定を保存します。よろしいですか？", default_no=False):
            return
        try:
            core.save_settings(s)
        except OSError as e:
            inform(self, "保存できません", str(e), warn=True)
            return
        self.result_settings = s
        self.accept()


# ---------------------------------------------------------------------------
# 使い方
# ---------------------------------------------------------------------------
def _help(sections):
    rows = []
    for title, items in sections:
        rows.append(f"<tr><th colspan=2 align=left style='padding-top:10px'>{title}</th></tr>")
        for want, how in items:
            rows.append(f"<tr><td style='padding-right:14px'>{want}</td><td><b>{how}</b></td></tr>")
    return "<table>" + "".join(rows) + "</table>"


HELP_CONNECT = _help([("やりたいこと → やりかた", [
    ("スマホをつなぎたい", "画面の手順 1〜3 を順に行う"),
    ("「許可しますか」が出ない", "手順 3 の B に進む"),
    ("通知に「USB」が出ない", "設定アプリの検索欄に「USB」と入力する（手順 3 の B-2）"),
    ("「ファイル転送」が見つからない", "機種により「ファイルを転送」「ファイル転送 / Android Auto」"),
    ("それでも見つからない", "別のUSBケーブルを試す（充電専用のケーブルでは見えません）"),
    ("次の画面に進まない", "スマホのロックを解除したまま、少し待つ"),
])])

HELP_IMPORT = _help([
    ("取り込む", [
        ("取り込みたい日を選びたい", "日付の行を押して、チェックを入れる"),
        ("まとめて選びたい", "左の「まだ取り込んでいない日をすべて選ぶ」を押す"),
        ("選ぶのをやめたい", "左の「選ぶのをすべてやめる」を押す"),
        ("写真をパソコンに入れたい", "右下の「パソコンに取り込む」を押す"),
        ("写真をよく見て決めたい", "行の「この日をすべて見る」を押す（少し時間がかかります）"),
        ("スクリーンショットなども入れたい", "左のフォルダにチェックを入れる"),
    ]),
    ("表示の見方", [
        ("✓ 取り込み済み", "この日の写真は、すべてパソコンに入っています"),
        ("一部取り込み済み", "この日の写真の一部が、パソコンに入っています"),
    ]),
    ("スマホの空き容量を増やす", [
        ("取り込んだ写真をスマホから消したい", "右上の「スマホから削除…」を押す"),
    ]),
])

HELP_DELETE = _help([("やりたいこと → やりかた", [
    ("消す日を選びたい", "日付の行を押して、チェックを入れる"),
    ("スマホから消したい", "右下の「選んだ写真をスマホから削除」を押す"),
    ("消すのをやめたい", "左上の「◀ 取り込み画面に戻る」を押す"),
    ("消せる写真の条件", "パソコンに入っていて、大きさが一致した写真だけです"),
    ("消した写真はどこ？", "取り込み先のフォルダに入っています"),
])])


# ---------------------------------------------------------------------------
# メイン画面
# ---------------------------------------------------------------------------
def _ex(key: str, text: str = "表示の例") -> str:
    """押すと例を表示するリンク。本文の流れを止めないよう、例は別画面に出す。"""
    joined = "\u2060".join(f"（{text}）")  # 途中で改行させない
    return (f" <a href='ex:{key}' style='color:#1A73E8; font-size:18px;'>"
            f"{joined}</a>")


EXAMPLES = {
    "cable": ("ケーブルについて",
              "充電専用のケーブルでは、パソコンからスマホが見えません。\n\n"
              "スマホを買ったときに付いていたケーブルなど、"
              "データ通信ができるケーブルを使ってください。"),
    "allow": ("許可の画面の例",
              "スマホに、次のような画面が出ます。\n\n"
              "・このデバイスのデータへのアクセスを許可しますか？\n"
              "・接続したデバイスに、このデバイスのデータへのアクセスを許可しますか？\n\n"
              "「許可」を押してください。"),
    "usb_notice": ("通知の例",
                   "機種によって言葉が違います。\n\n"
                   "・このデバイスを USB で充電中\n"
                   "・USB 充電中\n"
                   "・USB の設定\n\n"
                   "「USB」の文字が入った通知を押してください。"),
    "file_transfer": ("選ぶ項目の例",
                      "機種によって言葉が違います。\n\n"
                      "・ファイル転送\n"
                      "・ファイルを転送\n"
                      "・ファイル転送 / Android Auto\n\n"
                      "「ファイル」と書かれた項目を選んでください。"),
    "usb_settings": ("開く項目の例",
                     "機種によって言葉が違います。\n\n"
                     "・USB の設定\n"
                     "・USB 接続\n"
                     "・USB の接続先\n\n"
                     "Pixel の場合: 設定 → 接続済みのデバイス → USB"),
}

# 手順。("branch", 説明, [(見出し, 本文), ...]) は「どちらかの場合」に分かれる手順。
CONNECT_STEPS = [
    "スマホとパソコンを、USBケーブルでつなぎます。" + _ex("cable", "ケーブルについて"),
    "スマホの画面のロックを解除します。",
    ("branch", "スマホの画面を見てください。<b>AとBのどちらか</b>に進みます。", [
        ("A　「許可しますか？」が出たとき",
         "<b>「許可」</b>を押します。" + _ex("allow") + "<br>"
         "これで終わりです。<br><br>"
         "10秒ほど待っても次の画面に進まないときは、B に進みます。"),
        ("B　何も出ないとき",
         "<b>B-1　通知から変える</b><br>"
         "①　画面のいちばん上から、下へ指でなぞります。<br>"
         "②　「USB」と書かれた通知を押します。" + _ex("usb_notice") + "<br>"
         "③　<b>「ファイル転送」</b>を選びます。" + _ex("file_transfer") + "<br><br>"
         "<b>B-2　通知に「USB」がないとき</b><br>"
         "①　スマホの<b>「設定」</b>アプリを開きます。<br>"
         "②　いちばん上の検索欄に<b>「USB」</b>と入力します。<br>"
         "③　「USB の設定」を開きます。" + _ex("usb_settings") + "<br>"
         "④　<b>「ファイル転送」</b>を選びます。<br><br>"
         "そのあと「許可しますか？」が出たら、<b>「許可」</b>を押します。"),
    ]),
]


class MainWindow(QMainWindow):
    def __init__(self, settings: dict):
        super().__init__()
        self.settings = settings
        self.record = ImportRecord(bool(settings["remember_imported"]))
        self.device = None
        self.folders = []
        self.files = []
        self.rows = []
        self.del_rows = []
        self.thumb_cache = {}
        self.thumb_wait = {}
        self.detecting = False
        self.busy = False
        self.progress_dlg = None
        self.session_copied = set()
        self.folder_checks = []
        self._ticks = 0

        self.setWindowTitle(APP_TITLE)
        self.resize(1200, 820)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_connect())
        self.pages.addWidget(self._build_import())
        self.pages.addWidget(self._build_delete())
        self.setCentralWidget(self.pages)
        self.statusBar().setStyleSheet("font-size:15px;")
        for k, slot in (("F1", self.show_help), ("F5", self.reload)):
            s = QShortcut(QKeySequence(k), self)
            s.setContext(Qt.WindowShortcut)
            s.activated.connect(slot)
        geo = QSettings(str(WINDOW_FILE), QSettings.IniFormat).value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)

        core.clear_dir(STAGING_DIR)
        core.clear_dir(CACHE_DIR)
        self.worker = Worker(os.environ.get("PHONEIMPORTER_FAKE") or None)
        self.worker.record = self.record
        self.worker.done.connect(self._on_done)
        self.worker.progress.connect(self._on_progress)
        self.worker.start()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(2500)
        self._poll()

    # ===== 接続の案内 =====================================================
    def _build_connect(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:#F1F3F4;")
        v = QVBoxLayout(w)
        v.setContentsMargins(40, 24, 40, 20)
        head = QHBoxLayout()
        title = QLabel("スマホをパソコンにつないでください")
        title.setStyleSheet("font-size:30px; font-weight:bold; color:#202124;")
        head.addWidget(title, 1)
        for text, slot in (("使い方", self.show_help), ("⚙ 設定", self.open_settings)):
            b = make_button(text)
            b.clicked.connect(slot)
            head.addWidget(b)
        v.addLayout(head)
        v.addSpacing(8)

        self.conn_status = QLabel()
        self.conn_status.setWordWrap(True)
        v.addWidget(self.conn_status)
        v.addSpacing(8)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setStyleSheet("background:transparent;")
        sv = QVBoxLayout(body)
        sv.setSpacing(10)
        for i, step in enumerate(CONNECT_STEPS, 1):
            branches = None
            if isinstance(step, tuple):
                _kind, text, branches = step
            else:
                text = step
            row = QFrame()
            row.setStyleSheet("QFrame{background:#FFFFFF; border-radius:12px;}")
            h = QHBoxLayout(row)
            h.setContentsMargins(14, 12, 14, 12)
            num = QLabel(str(i))
            num.setFixedSize(S(46), S(46))
            num.setAlignment(Qt.AlignCenter)
            num.setStyleSheet("background:#1A73E8; color:#FFFFFF; font-size:24px;"
                              f"font-weight:bold; border-radius:{S(23)}px;")
            lab = QLabel(scale_css(text))  # 文中の文字も倍率に合わせる
            lab.setWordWrap(True)
            lab.setTextFormat(Qt.RichText)
            lab.linkActivated.connect(self.show_example)
            lab.setStyleSheet("font-size:21px; color:#202124;")
            h.addWidget(num, 0, Qt.AlignTop)
            h.addSpacing(10)
            if branches:
                col = QVBoxLayout()
                col.addWidget(lab)
                bh = QHBoxLayout()
                for (title, body_html), color in zip(branches, ("#188038", "#B06000")):
                    box = QFrame()
                    box.setStyleSheet(f"QFrame{{border:3px solid {color}; border-radius:10px;"
                                      "background:#FFFFFF;}")
                    bv = QVBoxLayout(box)
                    t = QLabel(title)
                    t.setWordWrap(True)
                    t.setStyleSheet(f"font-size:20px; font-weight:bold; color:#FFFFFF;"
                                    f"background:{color}; border:none; border-radius:6px;"
                                    "padding:6px 10px;")
                    bl = QLabel(scale_css(body_html))
                    bl.linkActivated.connect(self.show_example)
                    bl.setWordWrap(True)
                    bl.setTextFormat(Qt.RichText)
                    bl.setStyleSheet("font-size:19px; color:#202124; border:none;")
                    bv.addWidget(t)
                    bv.addWidget(bl)
                    bv.addStretch(1)
                    bh.addWidget(box, 1)
                col.addLayout(bh)
                h.addLayout(col, 1)
            else:
                h.addWidget(lab, 1)
            sv.addWidget(row)
        last = QLabel("A でも B でも、最後は自動で次の画面に進みます。"
                      "パソコンの操作は必要ありません。")
        last.setWordWrap(True)
        last.setStyleSheet("font-size:21px; font-weight:bold; color:#188038; padding:8px;")
        sv.addWidget(last)
        sv.addStretch(1)
        area.setWidget(body)
        v.addWidget(area, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        again = make_button("もう一度さがす", "スマホをもう一度さがします")
        again.clicked.connect(self._poll)
        row.addWidget(again)
        v.addLayout(row)
        self._set_conn_status("searching")
        return w

    def show_example(self, link: str):
        title, text = EXAMPLES.get(link.split(":", 1)[-1], ("", ""))
        if text:
            inform(self, title, text)

    def _set_conn_status(self, state, device=""):
        texts = {
            "searching": ("スマホをさがしています…", "#E8F0FE", "#174EA6"),
            "none": ("スマホが見つかりません。下の手順 1〜3 を確認してください。",
                     "#FCE8E6", "#A50E0E"),
            "locked": (f"「{device}」が見つかりましたが、中を見ることができません。\n"
                       "手順 2（ロック解除）と、手順 3 の A または B を確認してください。",
                       "#FEF7E0", "#7A4D00"),
            "nodcim": (f"「{device}」の中に、写真のフォルダが見つかりません。\n"
                       "手順 2（ロック解除）と、手順 3 の B（ファイル転送）を確認してください。",
                       "#FEF7E0", "#7A4D00"),
            "lost": ("スマホとの接続が切れました。もう一度つないでください。",
                     "#FCE8E6", "#A50E0E"),
            "error": ("スマホを確認できませんでした。ケーブルを一度抜いて、"
                      "もう一度つないでください。", "#FCE8E6", "#A50E0E"),
        }
        text, bg, fg = texts.get(state, texts["none"])
        self.conn_status.setText(text)
        self.conn_status.setStyleSheet(f"font-size:21px; font-weight:bold; color:{fg};"
                                       f"background:{bg}; padding:12px 16px;"
                                       "border-radius:10px;")

    def _poll(self):
        """接続の確認。作業中は行わない。"""
        if self.detecting or self.busy:
            return
        if self.pages.currentIndex() != 0:
            # 取り込み画面では、接続が切れていないかを数回に1回だけ確かめる
            self._ticks += 1
            if self._ticks % 3 or self.worker.q.qsize() > 0:
                return
        self.detecting = True
        self.worker.submit("detect", prio=1)

    # ===== 取り込み画面 ===================================================
    def _build_import(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:#F1F3F4;")
        v = QVBoxLayout(w)
        v.setContentsMargins(20, 14, 20, 10)
        head = QHBoxLayout()
        self.imp_title = QLabel()
        self.imp_title.setStyleSheet("font-size:26px; font-weight:bold; color:#202124;")
        head.addWidget(self.imp_title, 1)
        for text, tip, slot in (("もう一度読み込む", "F5", self.reload),
                                ("スマホから削除…", "取り込み済みの写真をスマホから消す",
                                 self.open_delete),
                                ("使い方", "F1", self.show_help),
                                ("⚙ 設定", "管理者向けの設定", self.open_settings)):
            b = make_button(text, tip)
            b.clicked.connect(slot)
            head.addWidget(b)
        v.addLayout(head)
        hint = QLabel("取り込みたい日の行を押してチェックを入れ、右下の「パソコンに取り込む」を"
                      "押してください。スマホの写真は消えません。")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size:18px; color:#174EA6; background:#E8F0FE;"
                           "padding:8px 12px; border-radius:8px;")
        v.addWidget(hint)

        body = QHBoxLayout()
        left = QFrame()
        left.setFixedWidth(S(290))
        left.setStyleSheet("QFrame{background:#FFFFFF; border-radius:12px;}")
        lv = QVBoxLayout(left)
        lt = QLabel("写真のフォルダ")
        lt.setStyleSheet("font-size:20px; font-weight:bold;")
        lv.addWidget(lt)
        ln = QLabel("「Camera」は、カメラで撮った写真です。")
        ln.setWordWrap(True)
        ln.setStyleSheet("font-size:16px; color:#5F6368;")
        lv.addWidget(ln)
        self.folder_box = QVBoxLayout()
        lv.addLayout(self.folder_box)
        lv.addSpacing(16)
        self.btn_sel_new = make_button("まだ取り込んでいない日を\nすべて選ぶ")
        self.btn_sel_new.clicked.connect(self.select_not_imported)
        self.btn_sel_none = make_button("選ぶのをすべてやめる")
        self.btn_sel_none.clicked.connect(self.select_none)
        lv.addWidget(self.btn_sel_new)
        lv.addWidget(self.btn_sel_none)
        lv.addStretch(1)
        body.addWidget(left)

        right = QVBoxLayout()
        self.imp_msg = QLabel()
        self.imp_msg.setAlignment(Qt.AlignCenter)
        self.imp_msg.setWordWrap(True)
        self.imp_msg.setStyleSheet("font-size:22px; color:#5F6368; padding:40px;")
        right.addWidget(self.imp_msg)
        self.imp_scroll = QScrollArea()
        self.imp_scroll.setWidgetResizable(True)
        self.imp_scroll.setFrameShape(QFrame.NoFrame)
        self.imp_scroll.setStyleSheet("QScrollBar:vertical{width:18px;}")
        holder = QWidget()
        holder.setStyleSheet("background:transparent;")
        self.row_box = QVBoxLayout(holder)
        self.row_box.setSpacing(10)
        self.row_box.addStretch(1)
        self.imp_scroll.setWidget(holder)
        self.imp_scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: self.sample_timer.start(250))
        right.addWidget(self.imp_scroll, 1)
        body.addLayout(right, 1)
        v.addLayout(body, 1)

        foot = QHBoxLayout()
        self.sel_label = QLabel()
        self.sel_label.setStyleSheet("font-size:20px; font-weight:bold; color:#202124;")
        foot.addWidget(self.sel_label, 1)
        self.btn_import = make_button("パソコンに取り込む ▶", css=BIG_GREEN)
        self.btn_import.clicked.connect(self.start_import)
        foot.addWidget(self.btn_import)
        v.addLayout(foot)

        self.sample_timer = QTimer(self)
        self.sample_timer.setSingleShot(True)
        self.sample_timer.timeout.connect(self._load_visible_samples)
        return w

    def _device_id(self):
        return (self.device or {}).get("id", "")

    def _status(self, f):
        """取り込み済みかどうか。"""
        if f["key"] in self.session_copied:
            return True
        return self.record.verified(self._device_id(), f)

    def _checked_folders(self):
        return {cb.property("folder") for cb in self.folder_checks if cb.isChecked()}

    def _build_folder_checks(self):
        while self.folder_box.count():
            it = self.folder_box.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self.folder_checks = []
        counts = {}
        for f in self.files:
            counts[f["folder"]] = counts.get(f["folder"], 0) + 1
        for fo in self.folders:
            n = counts.get(fo["name"], 0)
            if n == 0:
                continue
            cb = QCheckBox(f"{fo['name']}（{n}）")
            cb.setProperty("folder", fo["name"])
            cb.setChecked(default_folder_checked(fo["name"]))
            cb.setStyleSheet("QCheckBox{font-size:19px; spacing:10px;}" + indicator_css(26))
            cb.setFocusPolicy(Qt.NoFocus)
            cb.toggled.connect(lambda _c: self.rebuild_rows())
            self.folder_box.addWidget(cb)
            self.folder_checks.append(cb)
        if self.folder_checks and not any(cb.isChecked() for cb in self.folder_checks):
            self.folder_checks[0].setChecked(True)

    def _days(self, files):
        days = {}
        for f in files:
            days.setdefault(f["day"], []).append(f)
        order = sorted((d for d in days if d != "unknown"), reverse=True)
        if "unknown" in days:
            order.append("unknown")
        return [(d, sorted(days[d], key=lambda f: f["name"])) for d in order]

    def rebuild_rows(self):
        self.worker.thumb_gen += 1
        self.thumb_wait.clear()
        keep = {r.day: r.check.isChecked() for r in self.rows}
        for r in self.rows:
            r.hide()
            r.deleteLater()
        self.rows = []
        folders = self._checked_folders()
        files = [f for f in self.files if f["folder"] in folders]
        has_history = bool(self.record.data.get(self._device_id()))
        for day, fs in self._days(files):
            done = sum(1 for f in fs if self._status(f))
            if done == len(fs):
                note, color, default = "✓ 取り込み済み", "#188038", False
            elif done:
                note, color, default = f"一部取り込み済み（{done} / {len(fs)}）", "#B06000", True
            else:
                note, color, default = "", "", has_history
            checked = False if done == len(fs) else keep.get(day, default)
            row = DayRow(day, fs, note, color, checked,
                         int(self.settings["samples_per_day"]))
            row.changed.connect(self._update_selection)
            row.show_all.connect(self.show_day)
            self.row_box.insertWidget(self.row_box.count() - 1, row)
            self.rows.append(row)
        if not self.files:
            self.imp_msg.setText("スマホのカメラのフォルダに、写真がありません。")
            self.imp_msg.show()
        elif not self.rows:
            self.imp_msg.setText("左で写真のフォルダにチェックを入れてください。")
            self.imp_msg.show()
        else:
            self.imp_msg.hide()
        self._update_selection()
        self.sample_timer.start(100)

    def _selected_files(self, rows):
        return [f for r in rows if r.check.isChecked() for f in r.files]

    def _update_selection(self):
        files = self._selected_files(self.rows)
        new = [f for f in files if not self._status(f)]
        if files:
            text = f"選んだもの: {count_text(files)}"
            if len(new) != len(files):
                text += f"（うち取り込み済み {len(files) - len(new)} 件は飛ばします）"
        else:
            text = "取り込みたい日を選んでください"
        self.sel_label.setText(text)
        self.btn_import.setEnabled(bool(new))

    def select_not_imported(self):
        for r in self.rows:
            r.check.setChecked(any(not self._status(f) for f in r.files))

    def select_none(self):
        for r in self.rows:
            r.check.setChecked(False)

    # ----- 縮小画像 -----
    def _load_visible_samples(self):
        for r in self.rows + self.del_rows:
            if r.requested or r.visibleRegion().isEmpty():
                continue
            r.requested = True
            for f, lab in r.thumbs:
                self.request_thumb(f, lab, prio=5)

    def request_thumb(self, f, lab, prio=4):
        key = f["key"]
        if key in self.thumb_cache:
            lab.setPixmap(self.thumb_cache[key])
            return
        waiting = self.thumb_wait.setdefault(key, [])
        waiting.append(lab)
        if len(waiting) == 1:
            self.worker.submit("thumb", self.worker.thumb_gen, f, S(THUMB), prio=prio)

    def show_day(self, row):
        photos = [f for f in row.files if not f["video"]]
        missing = [f for f in photos if f["key"] not in self.thumb_cache]
        if len(missing) > 6:
            sec = max(5, round(len(missing) * 1.0))
            t = f"約 {sec} 秒" if sec < 90 else f"約 {round(sec / 60)} 分"
            if not ask(self, "すべて見る",
                       f"この日の写真 {len(photos)} 枚の縮小画像を、スマホから読み込みます。\n"
                       f"時間がかかります（{t}）。\n\nよろしいですか？",
                       yes="表示する", no="やめる", default_no=False):
                return
        dlg = DayDialog(day_label(row.day), row.files,
                        lambda f, lab: self.request_thumb(f, lab, prio=3), self)
        dlg.exec()

    # ----- 取り込み -----
    def start_import(self):
        files = [f for f in self._selected_files(self.rows) if not self._status(f)]
        if not files:
            return
        wd = resolve(self.settings["WORK_DIR"])
        if not wd or not wd.is_dir():
            inform(self, "取り込めません", f"作業フォルダが見つかりません。\n{wd}\n\n"
                   "管理者に連絡してください。", warn=True)
            return
        dlg = DestPickerDialog(wd, self.settings.get("last_dest", ""),
                               str(resolve(self.settings["presort_dest"]))
                               if self.settings.get("presort_dest") else "", self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_path:
            return
        dest = dlg.result_path
        if not ask(self, "取り込みの確認",
                   f"{count_text(files)}を、\n「{dest.name}」にコピーします。\n\n"
                   "スマホの写真は消えません。\n"
                   f"目安の時間: 約 {estimate_minutes(files)} 分\n\n始めますか？",
                   yes="始める", no="やめる", default_no=False):
            return
        self.settings["last_dest"] = str(dest)
        try:
            core.save_settings(self.settings)
        except OSError:
            pass
        self._start_job("copy", "取り込み中", "コピー", files, dest)

    def _start_job(self, kind, title, verb, *args):
        self.busy = True
        self.progress_dlg = ProgressDialog(title, verb, self)
        self.progress_dlg.cancel.clicked.connect(self._cancel_job)
        self.worker.thumb_gen += 1
        self.worker.submit(kind, *args, prio=0)
        self.progress_dlg.show()

    def _cancel_job(self):
        self.worker.cancel = True
        self.progress_dlg.cancel.setEnabled(False)
        self.progress_dlg.cancel.setText("止めています…")

    def _finish_job(self):
        self.busy = False
        if self.progress_dlg:
            self.progress_dlg.close()
            self.progress_dlg = None

    def _after_copy(self, res):
        for f in res["copied"]:
            self.session_copied.add(f["key"])
        dest = Path(res["dest"])
        lines = [f"「{dest.name}」に {count_text(res['copied'])}をコピーしました。"
                 if res["copied"] else "コピーした写真はありません。"]
        if res["skipped"]:
            lines.append(f"取り込み済みの {res['skipped']} 件は飛ばしました。")
        if res["canceled"]:
            lines.append("途中で中止しました。")
        if res["failed"]:
            lines.append(f"\nコピーできなかったもの: {len(res['failed'])} 件")
            lines += [f"・{n}" for n, _e in res["failed"][:8]]
            if len(res["failed"]) > 8:
                lines.append("・…")
        self.rebuild_rows()
        inform(self, "取り込みが終わりました", "\n".join(lines), warn=bool(res["failed"]))
        if res["copied"]:
            if ask(self, "スマホから削除",
                   "取り込んだ写真を、スマホから削除して空き容量を増やしますか？\n\n"
                   "「削除の画面へ」を押すと、削除する日を選ぶ画面に進みます。\n"
                   "この時点では、まだ何も削除しません。",
                   yes="削除の画面へ", no="今はしない"):
                self.open_delete(preselect={f["key"] for f in res["copied"]})

    # ===== スマホからの削除 ===============================================
    def _build_delete(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:#FBF3F2;")
        v = QVBoxLayout(w)
        v.setContentsMargins(20, 14, 20, 10)
        head = QHBoxLayout()
        back = make_button("◀ 取り込み画面に戻る")
        back.clicked.connect(lambda: self.pages.setCurrentIndex(1))
        head.addWidget(back)
        t = QLabel("スマホの写真を削除して、空き容量を増やす")
        t.setStyleSheet("font-size:24px; font-weight:bold; color:#202124; padding-left:12px;")
        head.addWidget(t, 1)
        hb = make_button("使い方")
        hb.clicked.connect(self.show_help)
        head.addWidget(hb)
        v.addLayout(head)
        warn = QLabel("パソコンに取り込み済みで、大きさが一致した写真だけを削除できます。\n"
                      "削除した写真は、スマホでは元に戻せません。パソコンの取り込み先には残っています。")
        warn.setWordWrap(True)
        warn.setStyleSheet("font-size:18px; color:#7A4D00; background:#FEF7E0;"
                           "padding:10px 14px; border-radius:8px;")
        v.addWidget(warn)
        self.del_msg = QLabel()
        self.del_msg.setAlignment(Qt.AlignCenter)
        self.del_msg.setWordWrap(True)
        self.del_msg.setStyleSheet("font-size:22px; color:#5F6368; padding:40px;")
        v.addWidget(self.del_msg)
        self.del_scroll = QScrollArea()
        self.del_scroll.setWidgetResizable(True)
        self.del_scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        holder.setStyleSheet("background:transparent;")
        self.del_box = QVBoxLayout(holder)
        self.del_box.setSpacing(10)
        self.del_box.addStretch(1)
        self.del_scroll.setWidget(holder)
        self.del_scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: self.sample_timer.start(250))
        v.addWidget(self.del_scroll, 1)
        foot = QHBoxLayout()
        self.del_label = QLabel()
        self.del_label.setStyleSheet("font-size:20px; font-weight:bold;")
        foot.addWidget(self.del_label, 1)
        self.btn_delete = make_button("選んだ写真をスマホから削除", css=BIG_RED)
        self.btn_delete.clicked.connect(self.start_delete)
        foot.addWidget(self.btn_delete)
        v.addLayout(foot)
        return w

    def open_delete(self, preselect=None):
        if self.busy or not self.files:
            return
        for r in self.del_rows:
            r.hide()
            r.deleteLater()
        self.del_rows = []
        dev = self._device_id()
        deletable = [f for f in self.files if self.record.verified(dev, f)]
        for day, fs in self._days(deletable):
            total = sum(1 for f in self.files if f["day"] == day)
            checked = bool(preselect) and all(f["key"] in preselect for f in fs)
            row = DayRow(day, fs, f"（この日のスマホの写真: {total} 件）", "#5F6368",
                         checked, int(self.settings["samples_per_day"]))
            row.changed.connect(self._update_del_selection)
            row.show_all.connect(self.show_day)
            self.del_box.insertWidget(self.del_box.count() - 1, row)
            self.del_rows.append(row)
        if self.del_rows:
            self.del_msg.hide()
        else:
            self.del_msg.setText("削除できる写真はありません。\n"
                                 "先に「パソコンに取り込む」で写真を取り込んでください。")
            self.del_msg.show()
        self._update_del_selection()
        self.pages.setCurrentIndex(2)
        self.sample_timer.start(150)

    def _update_del_selection(self):
        files = self._selected_files(self.del_rows)
        self.del_label.setText(f"選んだもの: {count_text(files)}" if files
                               else "削除する日を選んでください")
        self.btn_delete.setEnabled(bool(files))

    def start_delete(self):
        files = self._selected_files(self.del_rows)
        if not files:
            return
        if not ask(self, "スマホから削除",
                   f"{count_text(files)}を、スマホから削除します。\n\n"
                   "パソコンに取り込み済みであることを確認した写真だけです。\n"
                   "続けますか？", yes="続ける", no="やめる"):
            return
        if not ask(self, "最終確認",
                   "最終確認です。\n\n"
                   "スマホから削除した写真は、スマホでは元に戻せません。\n"
                   "（パソコンの取り込み先には残っています）\n\n"
                   "本当に削除しますか？", yes="削除する", no="やめる"):
            return
        self._start_job("delete", "削除中", "削除", files)

    def _after_delete(self, res):
        lines = [f"スマホから {count_text(res['deleted'])}を削除しました。"
                 if res["deleted"] else "削除した写真はありません。"]
        if res["canceled"]:
            lines.append("途中で中止しました。")
        if res["rescued"]:
            lines.append(f"\n念のため、{len(res['rescued'])} 件をパソコンの"
                         "「スマホから退避」フォルダに残しました。")
        if res["failed"]:
            lines.append(f"\n削除しなかったもの: {len(res['failed'])} 件")
            lines += [f"・{n}" for n, _e in res["failed"][:8]]
        inform(self, "削除が終わりました", "\n".join(lines), warn=bool(res["failed"]))
        self.pages.setCurrentIndex(1)
        self.reload()

    # ===== 作業スレッドからの結果 =========================================
    def _on_progress(self, i, n, name):
        if self.progress_dlg:
            self.progress_dlg.update_progress(i, n, name)
        elif self.pages.currentIndex() == 1 and not self.rows:
            self.imp_msg.setText(f"スマホの写真を読み込んでいます…（{i} / {n} フォルダ）\n"
                                 f"写真が多いと、数分かかります。")

    def _on_done(self, kind, res):
        if kind == "fatal":
            inform(self, APP_TITLE, "スマホと通信する準備ができませんでした。\n\n" + res, warn=True)
            return
        if kind == "detect":
            self.detecting = False
            self._on_detect(res)
            return
        if kind == "thumb":
            img = res.get("image")
            labs = self.thumb_wait.pop(res.get("key"), [])
            if img is None or img.isNull():
                for lab in labs:
                    try:
                        lab.setText("表示\nできません")
                    except RuntimeError:
                        pass
                return
            pm = cover_pixmap(QPixmap.fromImage(img), S(THUMB), S(int(THUMB * 0.75)))
            self.thumb_cache[res["key"]] = pm
            for lab in labs:
                try:
                    lab.setPixmap(pm)
                except RuntimeError:  # 画面が作り直されて部品が消えている
                    pass
            return
        if "error" in res:
            self._finish_job()
            if kind == "scan":
                self.imp_msg.setText("スマホの写真を読み込めませんでした。\n"
                                     "ケーブルを抜き差しして、「もう一度読み込む」を押してください。")
                self.imp_msg.show()
            else:
                inform(self, APP_TITLE, f"エラーが起きました。\n\n{res['error']}", warn=True)
            return
        if kind == "scan":
            self.folders, self.files = res["folders"], res["files"]
            self._build_folder_checks()
            self.rebuild_rows()
        elif kind == "copy":
            self._finish_job()
            self._after_copy(res)
        elif kind == "delete":
            self._finish_job()
            self._after_delete(res)

    def _on_detect(self, res):
        state = res.get("state", "error") if "error" not in res else "error"
        if state == "ok":
            new_id = res["id"]
            if self.device is None or self.device.get("id") != new_id \
                    or self.pages.currentIndex() == 0:
                self.device = res
                self.worker.device_id = new_id
                self.imp_title.setText(f"📱 {res['device']} の写真")
                self.pages.setCurrentIndex(1)
                self.reload()
            return
        if self.pages.currentIndex() != 0:
            if self.busy:
                return
            self.device = None
            self.pages.setCurrentIndex(0)
            self._set_conn_status("lost")
            return
        self._set_conn_status(state, res.get("device", ""))

    def reload(self):
        if self.busy or self.device is None:
            return
        for r in self.rows:
            r.hide()
            r.deleteLater()
        self.rows = []
        self.thumb_cache.clear()
        self.worker.thumb_gen += 1
        self.imp_msg.setText("スマホの写真を読み込んでいます…\n写真が多いと、数分かかります。")
        self.imp_msg.show()
        self.sel_label.setText("")
        self.btn_import.setEnabled(False)
        self.worker.submit("scan", bool(self.settings["include_videos"]), prio=1)

    # ===== その他 =========================================================
    def show_help(self):
        page = self.pages.currentIndex()
        text = (HELP_CONNECT, HELP_IMPORT, HELP_DELETE)[page]
        box = QMessageBox(self)
        box.setWindowTitle("使い方")
        box.setTextFormat(Qt.RichText)
        box.setText(text)
        box.setStyleSheet("QLabel{font-size:16px;}")
        box.exec()

    def open_settings(self):
        if self.busy:
            return
        if not ask(self, "設定（管理者向け）",
                   "この画面は管理者向けです。\n変更すると、取り込み先などが変わります。\n\n"
                   "開きますか？", yes="開く", no="やめる"):
            return
        dlg = SettingsDialog(self.settings, self.record, self)
        if dlg.exec() == QDialog.Accepted and dlg.result_settings:
            self.settings = dlg.result_settings
            self.record.persist = bool(self.settings["remember_imported"])
            self.record.save()
            if self.device:
                self.reload()

    def closeEvent(self, e):
        if self.busy:
            if not ask(self, APP_TITLE, "作業中です。中止して終了しますか？",
                       yes="終了する", no="続ける"):
                e.ignore()
                return
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            QSettings(str(WINDOW_FILE), QSettings.IniFormat).setValue(
                "geometry", self.saveGeometry())
        except OSError:
            pass
        self.timer.stop()
        self.worker.stop()
        self.worker.wait(5000)
        core.clear_dir(STAGING_DIR)
        core.clear_dir(CACHE_DIR)
        super().closeEvent(e)


# ---------------------------------------------------------------------------
def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_TITLE)
    try:
        settings = core.load_settings()
    except Exception as e:  # noqa: BLE001
        if not ask(None, APP_TITLE,
                   f"設定ファイルを読み込めませんでした。\n{SETTINGS_FILE}\n\n{e}\n\n"
                   "初期設定に戻しますか？（今のファイルは別名で残します）",
                   default_no=False):
            return 1
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        SETTINGS_FILE.rename(SETTINGS_FILE.with_name(f"settings_broken_{stamp}.json"))
        settings = core.load_settings()
    install_scaling(int(settings.get("ui_scale", 125)))
    make_check_icon()
    font = QFont("Yu Gothic UI") if sys.platform == "win32" else app.font()
    font.setPointSize(S(12))
    app.setFont(font)
    w = MainWindow(settings)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
