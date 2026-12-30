# -*- coding: utf-8 -*-
"""写真仕分けツール (PhotoSorter)

一時保存先の写真を1枚ずつ表示し、下のボタンで移動先フォルダへ仕分ける。
対応形式: png / jpg / jpeg / webp
"""
import csv
import datetime
import json
import os
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import (QObject, QRunnable, QSettings, QSize, Qt,
                            QThreadPool, Signal)
from PySide6.QtGui import (QAction, QColor, QIcon, QImage, QImageReader,
                           QKeySequence, QPainter, QPixmap, QShortcut)
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog,
                               QDialog, QFileDialog, QFormLayout, QFrame,
                               QGraphicsPixmapItem, QGraphicsScene,
                               QGraphicsView, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QMessageBox,
                               QPushButton, QSizePolicy, QSpinBox,
                               QStackedWidget, QTabWidget, QToolBar,
                               QToolButton, QVBoxLayout, QWidget)

try:
    from PIL import Image, ImageOps
except ImportError:  # Pillow が無くても表示と移動は動く
    Image = None
    ImageOps = None

APP_TITLE = "写真仕分けツール"
SUPPORTED_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MAX_SLOTS = 8


# ---------------------------------------------------------------------------
# パスと設定
# ---------------------------------------------------------------------------
def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = _app_dir()
CONFIG_DIR = APP_DIR / "config"
ICON_DIR = CONFIG_DIR / "icons"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
WINDOW_FILE = CONFIG_DIR / "window.ini"
LOG_FILE = APP_DIR / "data" / "操作ログ.csv"


def resolve(p: str):
    """設定値のパスを絶対パスにする。相対パスはアプリのフォルダが基準。"""
    if not p:
        return None
    path = Path(p)
    return path if path.is_absolute() else (APP_DIR / path)


def to_stored(p) -> str:
    """アプリのフォルダ内なら相対パスで保存する。"""
    path = Path(p).resolve()
    try:
        return path.relative_to(APP_DIR).as_posix()
    except ValueError:
        return str(path)


def default_settings() -> dict:
    presets = [
        ("Aぐみ", "#6A3D9A"),
        ("Bぐみ", "#E8730C"),
        ("Cぐみ", "#8A7350"),
        ("Dぐみ", "#6B4226"),
    ]
    dests = []
    for i in range(MAX_SLOTS):
        if i < len(presets):
            name, bg = presets[i]
            dests.append({"enabled": True, "label": name,
                          "folder": f"data/仕分け済み/{name}", "icon": "",
                          "text_color": "#FFFFFF", "bg_color": bg,
                          "font_size": 22})
        else:
            dests.append({"enabled": False, "label": "", "folder": "",
                          "icon": "", "text_color": "#FFFFFF",
                          "bg_color": "#555555", "font_size": 22})
    return {
        "version": 1,
        "TMPSAVE_PATH": "data/一時保存",
        "TRASH_PATH": "data/ゴミ箱",
        "button_height": 90,
        "save_quality": 95,
        "destinations": dests,
    }


def _normalize(s: dict) -> dict:
    base = default_settings()
    for k, v in base.items():
        if k != "destinations":
            s.setdefault(k, v)
    dests = list(s.get("destinations") or [])[:MAX_SLOTS]
    blank = base["destinations"][-1]
    while len(dests) < MAX_SLOTS:
        dests.append(dict(blank))
    for d in dests:
        for k, v in blank.items():
            d.setdefault(k, v)
    s["destinations"] = dests
    return s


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
        # 初回のみ、既定のフォルダを作る
        for key in ("TMPSAVE_PATH", "TRASH_PATH"):
            resolve(s[key]).mkdir(parents=True, exist_ok=True)
        for d in s["destinations"]:
            if d["enabled"] and d["folder"]:
                resolve(d["folder"]).mkdir(parents=True, exist_ok=True)
        ICON_DIR.mkdir(parents=True, exist_ok=True)
        return s
    with open(SETTINGS_FILE, encoding="utf-8") as f:
        return _normalize(json.load(f))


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


def write_log(action: str, src, dst=""):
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


# ---------------------------------------------------------------------------
# 画像の読み込みと回転保存
# ---------------------------------------------------------------------------
def load_qimage(path: str) -> QImage:
    reader = QImageReader(path)
    reader.setAutoTransform(True)  # 写真の回転情報を反映
    img = reader.read()
    if not img.isNull():
        return img
    if Image is None:
        raise RuntimeError(reader.errorString())
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGBA")
        data = im.tobytes("raw", "RGBA")
        q = QImage(data, im.width, im.height, im.width * 4,
                   QImage.Format_RGBA8888)
        return q.copy()


def save_rotated(src: Path, dst: Path, angle: int, quality: int):
    """angle は時計回りの角度(90/180/270)。"""
    if Image is None:
        raise RuntimeError("回転の保存に必要な Pillow がありません")
    ops = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
           270: Image.Transpose.ROTATE_90}
    with Image.open(src) as im:
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        im = im.transpose(ops[angle])
        kw = {}
        exif = im.getexif()
        if exif:
            exif[0x0112] = 1  # 向きは画素に反映済み
            kw["exif"] = exif.tobytes()
        if icc:
            kw["icc_profile"] = icc
        ext = dst.suffix.lower()
        if ext in (".jpg", ".jpeg"):
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            im.save(dst, "JPEG", quality=quality, **kw)
        elif ext == ".webp":
            im.save(dst, "WEBP", quality=quality, **kw)
        else:
            im.save(dst, "PNG", **kw)
    shutil.copystat(src, dst)


class _Signals(QObject):
    loaded = Signal(str, QImage, str)


class _LoadTask(QRunnable):
    def __init__(self, path: str, signals: _Signals):
        super().__init__()
        self.path = path
        self.signals = signals

    def run(self):
        try:
            img = load_qimage(self.path)
            err = "" if not img.isNull() else "画像として読み込めません"
        except Exception as e:  # noqa: BLE001
            img, err = QImage(), str(e)
        self.signals.loaded.emit(self.path, img, err)


# ---------------------------------------------------------------------------
# 画像ビュー
# ---------------------------------------------------------------------------
class ImageView(QGraphicsView):
    """左クリック: その位置を中心に2倍 / 右クリック: 半分 /
    ホイール: 拡大縮小 / ドラッグ: 移動 / ダブルクリック: 全体表示"""

    MAX_SCALE = 8.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setRenderHint(QPainter.SmoothPixmapTransform, True)
        self.setBackgroundBrush(QColor("#1E1F22"))
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setFocusPolicy(Qt.NoFocus)
        self._fit_mode = True
        self._fit_scale = 1.0
        self._press_pos = None
        self._ignore_release = False

        self.overlay = QLabel(self)
        self.overlay.setAlignment(Qt.AlignCenter)
        self.overlay.setWordWrap(True)
        self.overlay.setStyleSheet("color:#D8D8D8; font-size:20px;")
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.overlay.hide()

    # --- 表示 -----------------------------------------------------------
    def has_image(self) -> bool:
        return not self.item.pixmap().isNull()

    def show_message(self, text: str):
        self.item.setPixmap(QPixmap())
        self.overlay.setText(text)
        self.overlay.show()

    def set_image(self, pm: QPixmap, rotation: int):
        self.overlay.hide()
        self.item.setPixmap(pm)
        self.item.setTransformOriginPoint(self.item.boundingRect().center())
        self.set_rotation(rotation)

    def set_rotation(self, rotation: int):
        self.item.setRotation(rotation)
        self.scene().setSceneRect(self.item.sceneBoundingRect())
        self.fit()

    def fit(self):
        if not self.has_image():
            return
        self.resetTransform()
        self.fitInView(self.item.sceneBoundingRect(), Qt.KeepAspectRatio)
        self._fit_scale = self.transform().m11()
        self._fit_mode = True

    def zoom(self, factor: float, view_pos=None, center=False):
        if not self.has_image():
            return
        cur = self.transform().m11()
        target = min(cur * factor, max(self.MAX_SCALE, self._fit_scale))
        if target <= self._fit_scale * 1.001:
            self.fit()
            return
        f = target / cur
        if center and view_pos is not None:
            pt = self.mapToScene(view_pos)
            self.scale(f, f)
            self.centerOn(pt)
        elif view_pos is None:
            old = self.transformationAnchor()
            self.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
            self.scale(f, f)
            self.setTransformationAnchor(old)
        else:
            self.scale(f, f)
        self._fit_mode = False

    # --- マウス -----------------------------------------------------------
    def wheelEvent(self, e):
        self.zoom(1.25 if e.angleDelta().y() > 0 else 0.8,
                  e.position().toPoint())

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_pos = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        pos = e.position().toPoint()
        if e.button() == Qt.LeftButton:
            if self._ignore_release:
                self._ignore_release = False
            elif (self._press_pos is not None and
                  (pos - self._press_pos).manhattanLength() < 6):
                self.zoom(2.0, pos, center=True)
            self._press_pos = None
        elif e.button() == Qt.RightButton:
            self.zoom(0.5, pos, center=True)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._ignore_release = True
            self.fit()
        else:
            super().mouseDoubleClickEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.overlay.setGeometry(self.rect().adjusted(40, 40, -40, -40))
        if self._fit_mode:
            self.fit()


# ---------------------------------------------------------------------------
# 設定画面 (管理者向け)
# ---------------------------------------------------------------------------
class ColorButton(QPushButton):
    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self._color = color
        self.clicked.connect(self._pick)
        self._refresh()

    def color(self) -> str:
        return self._color

    def set_color(self, c: str):
        self._color = c
        self._refresh()

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._color), self, "色を選ぶ")
        if c.isValid():
            self.set_color(c.name().upper())
            p = self.parent()
            if hasattr(p, "update_preview"):
                p.update_preview()

    def _refresh(self):
        self.setText(self._color)
        fg = "#000000" if QColor(self._color).lightness() > 140 else "#FFFFFF"
        self.setStyleSheet(f"background:{self._color}; color:{fg};"
                           "padding:6px 14px;")


def style_category_button(btn: QToolButton, d: dict, height: int):
    """メイン画面と設定画面のプレビューで同じ見た目にする。"""
    btn.setFixedHeight(height)
    btn.setMinimumWidth(height)
    btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    btn.setText("")
    btn.setIcon(QIcon())
    icon_path = resolve(d.get("icon", ""))
    pm = QPixmap(str(icon_path)) if icon_path and icon_path.is_file() else QPixmap()
    bg = d.get("bg_color", "#555555")
    if not pm.isNull():
        btn.setIcon(QIcon(pm))
        btn.setIconSize(QSize(height - 14, height - 14))
        btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
    else:
        btn.setText(d.get("label", ""))
        btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
    btn.setStyleSheet(
        f"QToolButton{{background:{bg}; color:{d.get('text_color', '#FFFFFF')};"
        f"font-size:{int(d.get('font_size', 22))}px; font-weight:bold;"
        "border:3px solid transparent; border-radius:10px;}"
        "QToolButton:hover{border-color:#FFD54F;}"
        "QToolButton:pressed{padding-top:4px;}")


class SlotEditor(QWidget):
    def __init__(self, index: int, d: dict, height_spin: QSpinBox, parent=None):
        super().__init__(parent)
        self.index = index
        self.height_spin = height_spin
        form = QFormLayout(self)

        self.enabled = QCheckBox("このボタンを表示する")
        self.label = QLineEdit()
        self.label.setPlaceholderText("例: Aぐみ")
        self.folder = QLineEdit()
        browse = QPushButton("フォルダを選ぶ…")
        browse.clicked.connect(self._browse_folder)
        frow = QHBoxLayout()
        frow.addWidget(self.folder, 1)
        frow.addWidget(browse)

        self.icon = QLineEdit()
        self.icon.setReadOnly(True)
        self.icon.setPlaceholderText("(画像なし: 文字で表示します)")
        pick = QPushButton("画像を選ぶ…")
        pick.clicked.connect(self._pick_icon)
        clear = QPushButton("画像をはずす")
        clear.clicked.connect(lambda: (self.icon.setText(""), self.update_preview()))
        irow = QHBoxLayout()
        irow.addWidget(self.icon, 1)
        irow.addWidget(pick)
        irow.addWidget(clear)

        self.text_color = ColorButton(d["text_color"], self)
        self.bg_color = ColorButton(d["bg_color"], self)
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 96)
        self.font_size.setSuffix(" px")

        self.preview = QToolButton()
        self.preview.setFocusPolicy(Qt.NoFocus)

        form.addRow("", self.enabled)
        form.addRow("表示名", self.label)
        form.addRow("移動先フォルダ", frow)
        form.addRow("ボタンの画像", irow)
        form.addRow("文字色", self.text_color)
        form.addRow("背景色", self.bg_color)
        form.addRow("文字サイズ", self.font_size)
        note = QLabel(f"キーボードの「{index + 1}」でもこのボタンを押せます。"
                      "画像を選ぶと、文字の代わりに画像を表示します。")
        note.setStyleSheet("color:#666;")
        note.setWordWrap(True)
        form.addRow("", note)
        form.addRow("見た目の確認", self.preview)

        self.enabled.setChecked(bool(d["enabled"]))
        self.label.setText(d["label"])
        self.folder.setText(d["folder"])
        self.icon.setText(d["icon"])
        self.font_size.setValue(int(d["font_size"]))

        for w in (self.label, self.folder):
            w.textChanged.connect(self.update_preview)
        self.font_size.valueChanged.connect(self.update_preview)
        self.enabled.toggled.connect(self.update_preview)
        self.height_spin.valueChanged.connect(self.update_preview)
        self.update_preview()

    def _browse_folder(self):
        start = str(resolve(self.folder.text()) or APP_DIR)
        p = QFileDialog.getExistingDirectory(self, "移動先フォルダを選ぶ", start)
        if p:
            self.folder.setText(to_stored(p))

    def _pick_icon(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "ボタンの画像を選ぶ", str(ICON_DIR),
            "画像 (*.png *.jpg *.jpeg *.webp *.bmp *.ico)")
        if not p:
            return
        src = Path(p)
        ICON_DIR.mkdir(parents=True, exist_ok=True)
        if src.resolve().parent != ICON_DIR.resolve():
            dst = unique_path(ICON_DIR, src.name)
            shutil.copy2(src, dst)  # 画像を config/icons にまとめる
            src = dst
        self.icon.setText(to_stored(src))
        self.update_preview()

    def data(self) -> dict:
        return {"enabled": self.enabled.isChecked(),
                "label": self.label.text().strip(),
                "folder": self.folder.text().strip(),
                "icon": self.icon.text().strip(),
                "text_color": self.text_color.color(),
                "bg_color": self.bg_color.color(),
                "font_size": self.font_size.value()}

    def tab_title(self) -> str:
        d = self.data()
        name = d["label"] if d["enabled"] and d["label"] else "(未使用)"
        return f"{self.index + 1}: {name}"

    def update_preview(self):
        d = self.data()
        style_category_button(self.preview, d, self.height_spin.value())
        self.preview.setFixedWidth(max(self.height_spin.value() * 2, 160))
        tabs = self.window().findChild(QTabWidget)
        if tabs is not None:
            i = tabs.indexOf(self)
            if i >= 0:
                tabs.setTabText(i, self.tab_title())


class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("設定（管理者向け）")
        self.resize(860, 720)
        self.result_settings = None
        lay = QVBoxLayout(self)

        intro = QLabel(
            "ここは管理者向けの設定画面です。\n"
            "変更すると、写真の読み込み元や移動先が変わります。\n"
            "「保存」を押すまで、変更は反映されません。"
            "迷ったときは「キャンセル」を押してください。\n"
            "相対パスは、このアプリのフォルダからの位置です。")
        intro.setWordWrap(True)
        intro.setStyleSheet("background:#FFF4D6; color:#5A4300; padding:10px;"
                            "border-radius:6px;")
        lay.addWidget(intro)

        g = QGroupBox("フォルダ")
        gf = QFormLayout(g)
        self.tmp = QLineEdit(settings["TMPSAVE_PATH"])
        self.trash = QLineEdit(settings["TRASH_PATH"])
        gf.addRow("一時保存先（仕分ける写真）", self._folder_row(self.tmp))
        gf.addRow("ゴミ箱（削除した写真）", self._folder_row(self.trash))
        lay.addWidget(g)

        g2 = QGroupBox("表示と保存")
        g2f = QFormLayout(g2)
        self.height = QSpinBox()
        self.height.setRange(40, 300)
        self.height.setSuffix(" px")
        self.height.setValue(int(settings["button_height"]))
        self.quality = QSpinBox()
        self.quality.setRange(60, 100)
        self.quality.setValue(int(settings["save_quality"]))
        g2f.addRow("仕分けボタンの高さ", self.height)
        g2f.addRow("回転して保存するときの画質 (jpg/webp)", self.quality)
        lay.addWidget(g2)

        self.tabs = QTabWidget()
        self.slots = []
        for i, d in enumerate(settings["destinations"]):
            ed = SlotEditor(i, d, self.height, self)
            self.slots.append(ed)
            self.tabs.addTab(ed, ed.tab_title())
        box = QGroupBox(f"仕分けボタン（最大{MAX_SLOTS}個）")
        QVBoxLayout(box).addWidget(self.tabs)
        lay.addWidget(box, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.clicked.connect(self._save)
        save.setStyleSheet("font-weight:bold; padding:6px 24px;")
        row.addWidget(cancel)
        row.addWidget(save)
        lay.addLayout(row)

    def _folder_row(self, edit: QLineEdit) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        b = QPushButton("フォルダを選ぶ…")

        def pick():
            p = QFileDialog.getExistingDirectory(
                self, "フォルダを選ぶ", str(resolve(edit.text()) or APP_DIR))
            if p:
                edit.setText(to_stored(p))
        b.clicked.connect(pick)
        o = QPushButton("開く")
        o.clicked.connect(lambda: _open_folder(resolve(edit.text()), self))
        h.addWidget(b)
        h.addWidget(o)
        return w

    def _save(self):
        s = {"version": 1,
             "TMPSAVE_PATH": self.tmp.text().strip(),
             "TRASH_PATH": self.trash.text().strip(),
             "button_height": self.height.value(),
             "save_quality": self.quality.value(),
             "destinations": [ed.data() for ed in self.slots]}
        problems, missing = [], []
        if not s["TMPSAVE_PATH"]:
            problems.append("一時保存先が空です。")
        if not s["TRASH_PATH"]:
            problems.append("ゴミ箱が空です。")
        tmp = resolve(s["TMPSAVE_PATH"])
        for key in ("TMPSAVE_PATH", "TRASH_PATH"):
            if s[key] and not resolve(s[key]).is_dir():
                missing.append(resolve(s[key]))
        used = 0
        for i, d in enumerate(s["destinations"]):
            if not d["enabled"]:
                continue
            used += 1
            if not d["label"]:
                problems.append(f"ボタン{i + 1}: 表示名が空です。")
            if not d["folder"]:
                problems.append(f"ボタン{i + 1}: 移動先フォルダが空です。")
                continue
            f = resolve(d["folder"])
            if tmp and f.resolve() == tmp.resolve():
                problems.append(f"ボタン{i + 1}: 移動先が一時保存先と同じです。")
            elif not f.is_dir():
                missing.append(f)
        if used == 0:
            problems.append("表示する仕分けボタンが1つもありません。")
        if problems:
            QMessageBox.warning(self, "保存できません", "\n".join(problems))
            return
        if missing:
            r = QMessageBox.question(
                self, "フォルダがありません",
                "次のフォルダがありません。作成しますか？\n\n" +
                "\n".join(str(m) for m in missing))
            if r != QMessageBox.Yes:
                return
            try:
                for m in missing:
                    m.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                QMessageBox.critical(self, "作成できません", str(e))
                return
        r = QMessageBox.question(self, "確認",
                                 "設定を保存します。よろしいですか？\n"
                                 "（元の設定は settings.json.bak に残ります）")
        if r != QMessageBox.Yes:
            return
        try:
            save_settings(s)
        except OSError as e:
            QMessageBox.critical(self, "保存できません", str(e))
            return
        self.result_settings = s
        self.accept()


def _open_folder(path, parent):
    if path and path.is_dir():
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606
    else:
        QMessageBox.information(parent, "フォルダがありません", str(path))


# ---------------------------------------------------------------------------
# メイン画面
# ---------------------------------------------------------------------------
HELP_TEXT = """
<b>写真の見方</b><br>
クリック: その場所を2倍に拡大<br>
右クリック: 縮小<br>
ダブルクリック: 全体を表示<br>
ホイール: 拡大・縮小<br>
ドラッグ: 拡大中の写真を動かす<br><br>
<b>キーボード</b><br>
1〜8: 仕分けボタン<br>
S / スペース: スキップ<br>
Delete: 削除<br>
Ctrl+Z / BackSpace: 戻す<br>
R: 右に回転　L: 左に回転<br>
F / 0: 全体を表示　+ / -: 拡大・縮小<br>
F5: 再読み込み　F1: この説明
"""


class MainWindow(QMainWindow):
    def __init__(self, settings: dict):
        super().__init__()
        self.settings = settings
        self.queue: list[str] = []
        self.pos = 0
        self.undo_stack: list[dict] = []
        self.rotations: dict[str, int] = {}
        self.cache: dict[str, QPixmap] = {}
        self.errors: dict[str, str] = {}
        self.pending: set[str] = set()
        self.shown_path = None
        self.tmp_missing = False

        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.signals = _Signals()
        self.signals.loaded.connect(self._on_loaded)

        self.setWindowTitle(APP_TITLE)
        self.resize(1200, 820)
        self._build_ui()
        self._build_shortcuts()
        self._restore_window()
        self.rebuild_buttons()
        self.rescan()

    # --- UI -------------------------------------------------------------
    def _build_ui(self):
        tb = QToolBar()
        tb.setMovable(False)
        tb.setIconSize(QSize(20, 20))
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        tb.setStyleSheet("QToolBar{spacing:6px; padding:4px;}"
                         "QToolButton{font-size:15px; padding:5px 7px;}")
        self.addToolBar(tb)

        def act(text, slot, tip):
            a = QAction(text, self)
            a.setToolTip(tip)
            a.triggered.connect(slot)
            tb.addAction(a)
            return a

        self.act_undo = act("↶ 戻す", self.undo, "直前の操作を取り消す (Ctrl+Z)")
        tb.addSeparator()
        act("⟲ 左に回転", lambda: self.rotate(-90), "左に90°回転 (L)")
        act("⟳ 右に回転", lambda: self.rotate(90), "右に90°回転 (R)")
        tb.addSeparator()
        act("＋ 拡大", lambda: self.view.zoom(1.5), "拡大 (+)")
        act("－ 縮小", lambda: self.view.zoom(1 / 1.5), "縮小 (-)")
        act("全体を表示", lambda: self.view.fit(), "全体を表示 (F)")
        tb.addSeparator()
        self.info = QLabel()
        self.info.setStyleSheet("font-size:15px; padding:0 8px;")
        tb.addWidget(self.info)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        act("再読み込み", lambda: self.rescan(), "一時保存先を読み直す (F5)")
        act("使い方", self.show_help, "操作の説明 (F1)")
        act("⚙ 設定", self.open_settings, "管理者向けの設定")

        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self.stack = QStackedWidget()
        self.view = ImageView()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self._build_done_page())
        v.addWidget(self.stack, 1)

        bottom = QWidget()
        bottom.setStyleSheet("background:#2B2D31;")
        hb = QHBoxLayout(bottom)
        hb.setContentsMargins(10, 10, 10, 10)
        hb.setSpacing(10)
        self.cat_area = QHBoxLayout()
        self.cat_area.setSpacing(10)
        hb.addLayout(self.cat_area, 1)

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color:#555;")
        hb.addWidget(sep)

        self.btn_skip = self._fixed_button("スキップ", "#5F6368",
                                           "仕分けずに次へ (S / スペース)")
        self.btn_skip.clicked.connect(self.skip)
        self.btn_delete = self._fixed_button("削除", "#B3261E",
                                             "ゴミ箱へ移動 (Delete)")
        self.btn_delete.clicked.connect(self.delete)
        hb.addWidget(self.btn_skip)
        hb.addWidget(self.btn_delete)
        v.addWidget(bottom)

        self.setCentralWidget(central)
        self.statusBar().setStyleSheet("font-size:14px;")

    def _fixed_button(self, text, color, tip) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.setStyleSheet(
            f"QToolButton{{background:{color}; color:#FFFFFF; font-size:18px;"
            "font-weight:bold; border:3px solid transparent;"
            "border-radius:10px;}"
            "QToolButton:hover{border-color:#FFD54F;}")
        return b

    def _build_done_page(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:#1E1F22; color:#E8E8E8;")
        v = QVBoxLayout(w)
        v.addStretch(1)
        self.done_title = QLabel()
        self.done_title.setAlignment(Qt.AlignCenter)
        self.done_title.setStyleSheet("font-size:28px; font-weight:bold;")
        self.done_detail = QLabel()
        self.done_detail.setAlignment(Qt.AlignCenter)
        self.done_detail.setWordWrap(True)
        self.done_detail.setStyleSheet("font-size:16px; color:#B0B0B0;")
        v.addWidget(self.done_title)
        v.addSpacing(10)
        v.addWidget(self.done_detail)
        v.addSpacing(24)
        row = QHBoxLayout()
        row.addStretch(1)
        btn_css = ("QPushButton{font-size:17px; padding:12px 26px;"
                   "background:#3C4043; color:#FFFFFF; border-radius:8px;}"
                   "QPushButton:hover{background:#4A4E52;}")
        self.btn_review = QPushButton()
        self.btn_review.setStyleSheet(btn_css)
        self.btn_review.setFocusPolicy(Qt.NoFocus)
        self.btn_review.clicked.connect(self.review_skipped)
        reload_btn = QPushButton("再読み込み")
        reload_btn.setStyleSheet(btn_css)
        reload_btn.setFocusPolicy(Qt.NoFocus)
        reload_btn.clicked.connect(lambda: self.rescan())
        row.addWidget(self.btn_review)
        row.addWidget(reload_btn)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(2)
        return w

    def _build_shortcuts(self):
        def sc(keys, slot):
            for k in keys:
                s = QShortcut(QKeySequence(k), self)
                s.setContext(Qt.WindowShortcut)  # ダイアログ表示中は反応しない
                s.activated.connect(slot)

        for i in range(MAX_SLOTS):
            n = str(i + 1)
            sc([n, QKeySequence(Qt.KeypadModifier | getattr(Qt, f"Key_{n}"))],
               lambda i=i: self.move_to(i))
        sc(["S", "Space"], self.skip)
        sc(["Delete"], self.delete)
        sc(["Ctrl+Z", "Backspace"], self.undo)
        sc(["R"], lambda: self.rotate(90))
        sc(["L"], lambda: self.rotate(-90))
        sc(["F", "0"], lambda: self.view.fit())
        sc(["+", "=", QKeySequence(Qt.KeypadModifier | Qt.Key_Plus)],
           lambda: self.view.zoom(1.5))
        sc(["-", QKeySequence(Qt.KeypadModifier | Qt.Key_Minus)],
           lambda: self.view.zoom(1 / 1.5))
        sc(["F5"], lambda: self.rescan())
        sc(["F1"], self.show_help)

    def rebuild_buttons(self):
        while self.cat_area.count():
            it = self.cat_area.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        h = int(self.settings["button_height"])
        for i, d in enumerate(self.settings["destinations"]):
            if not (d["enabled"] and d["label"] and d["folder"]):
                continue
            b = QToolButton()
            b.setFocusPolicy(Qt.NoFocus)
            style_category_button(b, d, h)
            b.setToolTip(f"{d['label']}（キー {i + 1}）\n移動先: {resolve(d['folder'])}")
            b.clicked.connect(lambda _=False, i=i: self.move_to(i))
            self.cat_area.addWidget(b)
        for b in (self.btn_skip, self.btn_delete):
            b.setFixedSize(int(h * 1.4), h)

    # --- 一覧と表示 -------------------------------------------------------
    def current_path(self):
        if 0 <= self.pos < len(self.queue):
            return self.queue[self.pos]
        return None

    def rescan(self):
        folder = resolve(self.settings["TMPSAVE_PATH"])
        cur = self.current_path()
        self.tmp_missing = not (folder and folder.is_dir())
        files = []
        if not self.tmp_missing:
            try:
                files = sorted(
                    (str(p) for p in folder.iterdir()
                     if p.is_file() and p.suffix.lower() in SUPPORTED_EXT),
                    key=lambda s: Path(s).name.lower())
            except OSError as e:
                self.statusBar().showMessage(f"読み込めませんでした: {e}", 8000)
        self.queue = files
        self.pos = files.index(cur) if cur in files else 0
        self.errors.clear()
        self.shown_path = None
        self.show_current()

    def show_current(self):
        p = self.current_path()
        self.btn_skip.setEnabled(p is not None)
        self.btn_delete.setEnabled(p is not None)
        if p is None:
            self._show_done()
            return
        self.stack.setCurrentIndex(0)
        self._update_info()
        if p != self.shown_path:
            if p in self.cache:
                self.view.set_image(self.cache[p], self.rotations.get(p, 0))
                self.shown_path = p
            elif p in self.errors:
                self.view.show_message(
                    "この写真は開けませんでした。\n"
                    "スキップか削除を選んでください。\n\n" + self.errors[p])
                self.shown_path = p
            else:
                self.view.show_message("読み込み中…")
                self._request(p)
        for q in self.queue[self.pos + 1:self.pos + 3]:
            self._request(q)
        self._trim_cache()

    def _update_info(self):
        p = self.current_path()
        if p is None:
            self.info.setText("")
            return
        rot = self.rotations.get(p, 0)
        rtxt = {90: "　右に90°回転", 180: "　180°回転", 270: "　左に90°回転"}.get(rot, "")
        self.info.setText(f"{Path(p).name}　{self.pos + 1} / {len(self.queue)} 枚{rtxt}")

    def _show_done(self):
        self.view.show_message("")
        self.shown_path = None
        self.stack.setCurrentIndex(1)
        self.info.setText("")
        folder = resolve(self.settings["TMPSAVE_PATH"])
        if self.tmp_missing:
            self.done_title.setText("一時保存先のフォルダが見つかりません")
            self.done_detail.setText(f"{folder}\n管理者に連絡してください。")
        elif self.queue:
            self.done_title.setText("最後の写真まで確認しました")
            self.done_detail.setText(f"スキップした写真が {len(self.queue)} 枚あります。")
        else:
            self.done_title.setText("仕分ける写真はありません")
            self.done_detail.setText(f"一時保存先: {folder}")
        self.btn_review.setVisible(bool(self.queue))
        self.btn_review.setText(f"スキップした写真を見直す（{len(self.queue)} 枚）")

    def review_skipped(self):
        self.pos = 0
        self.show_current()

    def _request(self, path):
        if path in self.cache or path in self.pending or path in self.errors:
            return
        self.pending.add(path)
        self.pool.start(_LoadTask(path, self.signals))

    def _on_loaded(self, path, img, err):
        self.pending.discard(path)
        keep = set(self.queue[max(0, self.pos - 1):self.pos + 3])
        if path not in keep:
            return
        if img.isNull():
            self.errors[path] = err
        else:
            self.cache[path] = QPixmap.fromImage(img)
        if path == self.current_path():
            self.shown_path = None
            self.show_current()

    def _trim_cache(self):
        keep = set(self.queue[max(0, self.pos - 1):self.pos + 3])
        for k in list(self.cache):
            if k not in keep:
                del self.cache[k]

    # --- 操作 -------------------------------------------------------------
    def _check_current(self):
        p = self.current_path()
        if p is None:
            return None
        if not Path(p).exists():
            self.queue.pop(self.pos)
            self.statusBar().showMessage(
                f"{Path(p).name} が見つからないため、一覧から外しました", 6000)
            self.shown_path = None
            self.show_current()
            return None
        return p

    def _advance_after_remove(self, p):
        self.queue.pop(self.pos)
        self.cache.pop(p, None)
        self.rotations.pop(p, None)
        self.shown_path = None
        self.show_current()

    def move_to(self, idx: int):
        d = self.settings["destinations"][idx]
        if not (d["enabled"] and d["label"] and d["folder"]):
            return
        p = self._check_current()
        if p is None:
            return
        folder = resolve(d["folder"])
        if not folder.is_dir():
            QMessageBox.warning(self, "移動できません",
                                f"移動先フォルダが見つかりません。\n{folder}\n\n"
                                "管理者に連絡してください。")
            return
        src = Path(p)
        dst = unique_path(folder, src.name)
        rot = self.rotations.get(p, 0) % 360
        backup = None
        try:
            if rot:
                save_rotated(src, dst, rot, int(self.settings["save_quality"]))
                bdir = resolve(self.settings["TRASH_PATH"]) / "回転前の元画像"
                bdir.mkdir(parents=True, exist_ok=True)
                backup = unique_path(bdir, src.name)
                shutil.move(str(src), str(backup))
            else:
                shutil.move(str(src), str(dst))
        except Exception as e:  # noqa: BLE001
            if rot and dst.exists() and src.exists():
                dst.unlink(missing_ok=True)
            QMessageBox.warning(self, "移動できません", f"{src.name}\n\n{e}")
            return
        self.undo_stack.append({"type": "move", "src": str(src), "dst": str(dst),
                                "backup": str(backup) if backup else None,
                                "pos": self.pos, "rotation": rot,
                                "label": d["label"]})
        write_log(f"移動({d['label']})", src, dst)
        self._advance_after_remove(p)
        self.statusBar().showMessage(
            f"{src.name} を「{d['label']}」に移動しました（戻す: Ctrl+Z）", 5000)

    def delete(self):
        p = self._check_current()
        if p is None:
            return
        src = Path(p)
        trash = resolve(self.settings["TRASH_PATH"])
        try:
            trash.mkdir(parents=True, exist_ok=True)
            dst = unique_path(trash, src.name)
            shutil.move(str(src), str(dst))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "削除できません", f"{src.name}\n\n{e}")
            return
        self.undo_stack.append({"type": "delete", "src": str(src), "dst": str(dst),
                                "backup": None, "pos": self.pos,
                                "rotation": self.rotations.get(p, 0)})
        write_log("削除", src, dst)
        self._advance_after_remove(p)
        self.statusBar().showMessage(f"{src.name} を削除しました（戻す: Ctrl+Z）", 5000)

    def skip(self):
        p = self.current_path()
        if p is None:
            return
        self.undo_stack.append({"type": "skip", "src": p, "pos": self.pos})
        self.pos += 1
        self.show_current()

    def undo(self):
        if not self.undo_stack:
            self.statusBar().showMessage("戻せる操作はありません", 3000)
            return
        e = self.undo_stack.pop()
        if e["type"] == "skip":
            self.pos = (self.queue.index(e["src"]) if e["src"] in self.queue
                        else min(e["pos"], len(self.queue)))
            self.shown_path = None
            self.show_current()
            self.statusBar().showMessage("スキップを取り消しました", 3000)
            return
        src, dst = Path(e["src"]), Path(e["dst"])
        try:
            src.parent.mkdir(parents=True, exist_ok=True)
            restore = src if not src.exists() else unique_path(src.parent, src.name)
            if e["backup"]:
                backup = Path(e["backup"])
                if not backup.exists():
                    raise FileNotFoundError(f"元の写真が見つかりません: {backup}")
                shutil.move(str(backup), str(restore))
                dst.unlink(missing_ok=True)
            else:
                if not dst.exists():
                    raise FileNotFoundError(f"写真が見つかりません: {dst}")
                shutil.move(str(dst), str(restore))
        except Exception as ex:  # noqa: BLE001
            QMessageBox.warning(self, "戻せません", str(ex))
            return
        rp = str(restore)
        if rp not in self.queue:
            i = min(e["pos"], len(self.queue))
            self.queue.insert(i, rp)
        self.pos = self.queue.index(rp)
        if e.get("rotation"):
            self.rotations[rp] = e["rotation"]
        write_log("戻す", dst, restore)
        self.shown_path = None
        self.show_current()
        self.statusBar().showMessage(f"{restore.name} を元に戻しました", 4000)

    def rotate(self, delta: int):
        p = self.current_path()
        if p is None:
            return
        r = (self.rotations.get(p, 0) + delta) % 360
        self.rotations[p] = r
        if self.view.has_image():
            self.view.set_rotation(r)
        self._update_info()
        if r:
            self.statusBar().showMessage("回転は、仕分けたときに写真へ保存されます", 4000)

    # --- その他 -----------------------------------------------------------
    def show_help(self):
        QMessageBox.information(self, "使い方", HELP_TEXT)

    def open_settings(self):
        r = QMessageBox.question(
            self, "設定（管理者向け）",
            "この画面は管理者向けです。\n"
            "変更すると、写真の移動先が変わります。\n\n開きますか？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QDialog.Accepted and dlg.result_settings:
            self.settings = _normalize(dlg.result_settings)
            self.rebuild_buttons()
            self.rescan()
            self.statusBar().showMessage("設定を保存しました", 4000)

    def _restore_window(self):
        qs = QSettings(str(WINDOW_FILE), QSettings.IniFormat)
        geo = qs.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)

    def closeEvent(self, e):
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            qs = QSettings(str(WINDOW_FILE), QSettings.IniFormat)
            qs.setValue("geometry", self.saveGeometry())
        except OSError:
            pass
        self.pool.clear()
        super().closeEvent(e)


# ---------------------------------------------------------------------------
def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_TITLE)
    QImageReader.setAllocationLimit(1024)  # 大きな写真も読めるように (MB)
    try:
        settings = load_settings()
    except Exception as e:  # noqa: BLE001
        r = QMessageBox.critical(
            None, APP_TITLE,
            f"設定ファイルを読み込めませんでした。\n{SETTINGS_FILE}\n\n{e}\n\n"
            "初期設定に戻しますか？（今のファイルは別名で残します）",
            QMessageBox.Yes | QMessageBox.No)
        if r != QMessageBox.Yes:
            return 1
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        SETTINGS_FILE.rename(SETTINGS_FILE.with_name(f"settings_broken_{stamp}.json"))
        settings = load_settings()
    w = MainWindow(settings)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
