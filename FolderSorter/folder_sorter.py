# -*- coding: utf-8 -*-
"""フォルダ内仕分けツール (FolderSorter)

作業フォルダ(WORK_DIR)の中のフォルダを選び、
そのフォルダ直下の写真を、直下のサブフォルダへ仕分ける。
対応形式: png / jpg / jpeg / webp
"""
import csv
import datetime
import json
import math
import os
import re
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
from PySide6.QtCore import (QObject, QPoint, QRectF, QRunnable, QSettings, QSize, Qt, QTimer,
                            QThreadPool, Signal)
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetrics, QImage,
                           QImageReader, QKeySequence, QPainter, QPainterPath,
                           QPen, QPixmap, QShortcut, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup,
                               QColorDialog, QDialog, QFileDialog, QFormLayout,
                               QFrame, QGraphicsPixmapItem, QGraphicsScene,
                               QGraphicsView, QGridLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox,
                               QStackedWidget, QToolButton, QVBoxLayout,
                               QWidget)

APP_TITLE = "フォルダ内仕分けツール"
SUPPORTED_EXT = {".png", ".jpg", ".jpeg", ".webp"}
SLOTS = 8
ENH_LABEL = {"none": "なし", "light": "軽め", "heavy": "しっかり"}


# ---------------------------------------------------------------------------
# パスと設定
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
TRASH_DIR = DATA_DIR / "ゴミ箱"
BACKUP_DIR = DATA_DIR / "退避" / "編集前の元画像"
LOG_FILE = DATA_DIR / "操作ログ.csv"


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


def default_settings() -> dict:
    return {"version": 1,
            "WORK_DIR": "data/作業フォルダ",
            "button_height": 120,
            "button_font_size": 20,
            "button_text_color": "#FFFFFF",
            "light_strength": 100,
            "heavy_strength": 100,
            "save_quality": 95,
            "classes": ["Aぐみ", "Bぐみ", "Cぐみ", "Dぐみ"],
            "folder_name_format": "{year}_{class}"}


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
    s["classes"] = [str(c) for c in s.get("classes") or []]
    return s


# ---------------------------------------------------------------------------
# フォルダ名
# ---------------------------------------------------------------------------
_BAD_CHARS = set('\\/:*?"<>|')
_RESERVED = ({"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)}
             | {f"LPT{i}" for i in range(1, 10)})
_YEAR_RE = re.compile(r"^(\d{4})")


def name_problem(name: str):
    """フォルダ名として使えない理由を返す。使えるなら None。"""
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


def make_class_folder_name(fmt: str, year: int, cls: str) -> str:
    return fmt.replace("{year}", str(year)).replace("{class}", cls)


def count_tree(folder: Path):
    """フォルダの中(下の階層を含む)の写真の枚数とフォルダの数。"""
    photos = dirs = 0
    for _root, dnames, fnames in os.walk(folder):
        dirs += len(dnames)
        photos += sum(1 for f in fnames if Path(f).suffix.lower() in SUPPORTED_EXT)
    return photos, dirs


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
# フォルダと写真の検出
# ---------------------------------------------------------------------------
_HIDDEN_SYSTEM = 0x2 | 0x4  # FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM


def is_target_dir(p: Path) -> bool:
    name = p.name
    if name.startswith((".", "_")) or "ゴミ箱" in name or name.startswith("$"):
        return False
    try:
        if not p.is_dir():
            return False
        if getattr(p.stat(), "st_file_attributes", 0) & _HIDDEN_SYSTEM:
            return False
    except OSError:
        return False
    return True


def _is_apple_double(p: Path) -> bool:
    """Mac が作る「._名前」の付属ファイル(写真ではない)を見分ける。"""
    if not p.name.startswith("._"):
        return False
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"\x00\x05\x16\x07"
    except OSError:
        return True


def list_photos(folder: Path) -> list:
    """フォルダ直下の写真。「.」で始まる写真も対象にする。"""
    out = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return out
    for p in entries:
        try:
            if (p.suffix.lower() in SUPPORTED_EXT and p.is_file()
                    and not _is_apple_double(p)):
                out.append(p)
        except OSError:
            continue
    out.sort(key=lambda p: p.name.lower())
    return out


def list_subdirs(folder: Path, by_name=False) -> list:
    try:
        dirs = [p for p in folder.iterdir() if is_target_dir(p)]
    except OSError:
        return []
    if by_name:
        dirs.sort(key=lambda p: p.name.lower())
    else:
        def created(p):
            st = p.stat()
            return getattr(st, "st_birthtime", None) or st.st_ctime
        dirs.sort(key=lambda p: (created(p), p.name.lower()))  # 新しいものは後ろ
    return dirs


def latest_photo(folder: Path):
    best, best_t = None, -1.0
    for p in list_photos(folder):
        try:
            t = p.stat().st_mtime
        except OSError:
            continue
        if t > best_t:
            best, best_t = p, t
    return best


# ---------------------------------------------------------------------------
# 画像処理
# ---------------------------------------------------------------------------
def pil_to_qimage(im: Image.Image) -> QImage:
    if im.mode == "RGBA":
        data = im.tobytes("raw", "RGBA")
        q = QImage(data, im.width, im.height, im.width * 4, QImage.Format_RGBA8888)
    else:
        im = im.convert("RGB")
        data = im.tobytes("raw", "RGB")
        q = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888)
    return q.copy()


def open_oriented(path) -> Image.Image:
    with Image.open(path) as im:
        im.load()
        return ImageOps.exif_transpose(im)


def load_qimage(path: str) -> QImage:
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    img = reader.read()
    if not img.isNull():
        return img
    im = open_oriented(path)
    return pil_to_qimage(im.convert("RGBA") if "A" in im.mode else im.convert("RGB"))


def load_thumb(path: str, size: int) -> QImage:
    """短い辺が size 以上になるよう縮小して読む。"""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    s = reader.size()
    if s.isValid() and min(s.width(), s.height()) > size:
        k = size / min(s.width(), s.height())
        reader.setScaledSize(QSize(max(1, round(s.width() * k)),
                                   max(1, round(s.height() * k))))
    img = reader.read()
    if not img.isNull():
        return img
    with Image.open(path) as im:
        im.draft("RGB", (size * 2, size * 2))
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((size * 3, size * 3))
        return pil_to_qimage(im)


_LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)


def _levels(im: Image.Image, s: float):
    """輝度の 0.3% と 99.7% から黒と白の位置を決める。伸ばしすぎない上限付き。"""
    hist = im.convert("L").histogram()
    total = sum(hist)
    acc, lo, hi = 0, 0, 255
    for i, c in enumerate(hist):
        acc += c
        if acc >= total * 0.003:
            lo = i
            break
    acc = 0
    for i in range(255, -1, -1):
        acc += hist[i]
        if acc >= total * 0.003:
            hi = i
            break
    lo, hi = min(lo / 255, 0.06), max(hi / 255, 0.85)
    k = min(s, 1.0)
    return lo * k, 1 - (1 - hi) * k


def _enhance_light(im: Image.Image, s: float) -> Image.Image:
    """軽め: 明るさの幅を整え、彩度を少し上げる。"""
    lo, hi = _levels(im, s)
    lut = [min(255, max(0, round((v / 255 - lo) / (hi - lo) * 255))) for v in range(256)]
    im = im.point(lut * 3)
    im = ImageEnhance.Color(im).enhance(1 + 0.20 * s)
    return ImageEnhance.Contrast(im).enhance(1 + 0.04 * s)


def _enhance_heavy(im: Image.Image, s: float) -> Image.Image:
    """しっかり: 印刷向け。各段階に上限を設けて、破綻を防ぐ。
    メモリと速度のため、色ごとの平面(r, g, b)で計算する。"""
    k = min(s, 1.0)
    # 1. 黒と白の位置(色相は変えない)。8bit の表引きで高速に行う
    lo, hi = _levels(im, s)
    lut = [min(255, max(0, round((v / 255 - lo) / (hi - lo) * 255))) for v in range(256)]
    im = im.point(lut * 3)

    src = np.asarray(im)
    h, w = src.shape[:2]
    step = max(1, int(math.sqrt(h * w / 250_000)))
    smp = src[::step, ::step].reshape(-1, 3).astype(np.float32) / 255
    r, g, b = (src[..., i].astype(np.float32) for i in range(3))
    del src
    for c in (r, g, b):
        c *= 1 / 255

    # 2. ホワイトバランス: 無彩色に近い画素だけで判断する
    #    (鮮やかな紫やオレンジに引っ張られないようにする)
    lum_s = smp @ _LUMA
    chroma = smp.max(1) - smp.min(1)
    neutral = (chroma < 0.08) & (lum_s > 0.25) & (lum_s < 0.95)
    if neutral.mean() > 0.02:
        m = smp[neutral].mean(0)
        gain = np.clip(m.mean() / np.maximum(m, 1e-4), 0.92, 1.08)
        gain = 1 + (gain - 1) * k
        for c, gn in zip((r, g, b), gain):
            c *= gn
        smp = smp * gain.astype(np.float32)
        lum_s = smp @ _LUMA

    def luma():
        y = r * 0.299
        y += g * 0.587
        y += b * 0.114
        return y

    # 3. 暗い写真だけ、暗部を持ち上げる
    med = float(np.median(lum_s))
    if med < 0.42:
        gm = float(np.clip(math.log(0.45) / math.log(max(med, 0.05)), 0.7, 1.0))
        gm = 1 - (1 - gm) * k
        y = luma()
        np.maximum(y, 1e-4, out=y)
        ratio = np.power(y, gm - 1)  # = y**gm / y
        np.minimum(ratio, 3.0, out=ratio)
        for c in (r, g, b):
            c *= ratio
            np.clip(c, 0, 1, out=c)
        del y, ratio

    # 4. 局所コントラスト(中間調だけに効かせる)
    y = luma()
    y8 = Image.fromarray(np.clip(y * 255 + 0.5, 0, 255).astype(np.uint8), "L")
    blur = np.asarray(y8.filter(ImageFilter.GaussianBlur(max(h, w) / 80)),
                      dtype=np.float32)
    blur *= 1 / 255
    wgt = y * 2 - 1
    np.square(wgt, out=wgt)
    np.subtract(1, wgt, out=wgt)            # 中間調で1、両端で0
    delta = y - blur
    delta *= wgt
    delta *= 0.35 * s
    del blur, wgt
    for c in (r, g, b):
        c += delta
    del delta

    # 5. 自然な彩度アップ(彩度の低い色ほど強く、鮮やかな色は控えめ)
    y = luma()
    sat = np.maximum(np.maximum(r, g), b)
    sat -= np.minimum(np.minimum(r, g), b)
    sat *= 1.5
    np.clip(sat, 0, 1, out=sat)
    f = 1 - sat
    f *= 0.35 * s
    f += 1
    del sat
    out = np.empty((h, w, 3), dtype=np.uint8)
    for i, c in enumerate((r, g, b)):
        c -= y
        c *= f
        c += y
        c *= 255
        c += 0.5
        np.clip(c, 0, 255, out=c)
        out[..., i] = c
    del r, g, b, y, f
    img = Image.fromarray(out, "RGB")
    del out

    # 6. 印刷向けの軽いシャープ
    rad = max(0.8, max(h, w) / 3000)
    return img.filter(ImageFilter.UnsharpMask(radius=rad, percent=int(50 * s),
                                              threshold=3))


def enhance_image(im: Image.Image, mode: str, strength: int) -> Image.Image:
    alpha = None
    if "A" in im.mode or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
    rgb = im.convert("RGB")
    s = strength / 100.0
    out = _enhance_light(rgb, s) if mode == "light" else _enhance_heavy(rgb, s)
    if alpha is not None:
        out = out.convert("RGBA")
        out.putalpha(alpha)
    return out


def save_edited(src: Path, dst: Path, edited, angle: int, quality: int):
    """edited: 補正済み画像(None なら元画像)。angle: 時計回りの角度。"""
    with Image.open(src) as orig:
        icc = orig.info.get("icc_profile")
        exif = orig.getexif()
        im = edited if edited is not None else ImageOps.exif_transpose(orig)
    ops = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
           270: Image.Transpose.ROTATE_90}
    if angle:
        im = im.transpose(ops[angle])
    kw = {}
    if exif:
        exif[0x0112] = 1
        kw["exif"] = exif.tobytes()
    if icc:
        kw["icc_profile"] = icc
    ext = dst.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(dst, "JPEG", quality=quality, subsampling=0, **kw)
    elif ext == ".webp":
        im.save(dst, "WEBP", quality=quality, **kw)
    else:
        im.save(dst, "PNG", **kw)
    shutil.copystat(src, dst)


class _Signals(QObject):
    done = Signal(str, object, object, str)  # key, QImage, 付加データ, エラー


class _Task(QRunnable):
    def __init__(self, key, fn, signals):
        super().__init__()
        self.key, self.fn, self.signals = key, fn, signals

    def run(self):
        try:
            img, extra = self.fn()
            err = "" if not img.isNull() else "画像として読み込めません"
        except Exception as e:  # noqa: BLE001
            img, extra, err = QImage(), None, str(e)
        self.signals.done.emit(self.key, img, extra, err)


def cover_pixmap(pm: QPixmap, w: int, h: int) -> QPixmap:
    """枠いっぱいに広げて、はみ出した部分を切る。"""
    if pm.isNull() or w <= 0 or h <= 0:
        return QPixmap()
    s = pm.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return s.copy((s.width() - w) // 2, (s.height() - h) // 2, w, h)


def elide_lines(text: str, font: QFont, width: int, lines: int = 2) -> str:
    fm = QFontMetrics(font)
    out, cur = [], ""
    for ch in text:
        if fm.horizontalAdvance(cur + ch) > width:
            out.append(cur)
            cur = ch
            if len(out) == lines:
                break
        else:
            cur += ch
    else:
        out.append(cur)
        return "\n".join(out)
    last = fm.elidedText(out[-1] + cur, Qt.ElideRight, width)
    return "\n".join(out[:-1] + [last])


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
        self.overlay.setStyleSheet("color:#D8D8D8; font-size:22px;")
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.overlay.hide()

        self.badge = QLabel(self)
        self.badge.setStyleSheet("background:rgba(0,0,0,170); color:#FFE082;"
                                 "font-size:18px; padding:6px 12px;"
                                 "border-radius:6px;")
        self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.badge.move(12, 12)
        self.badge.hide()

        nav_css = ("QToolButton{background:rgba(0,0,0,120); color:#FFFFFF;"
                   "font-size:34px; border:none; border-radius:14px;}"
                   "QToolButton:hover{background:rgba(26,115,232,210);}"
                   "QToolButton:disabled{background:rgba(0,0,0,40); color:#555;}")
        self.nav_prev = QToolButton(self)
        self.nav_prev.setText("◀")
        self.nav_prev.setToolTip("前の写真 (←)")
        self.nav_next = QToolButton(self)
        self.nav_next.setText("▶")
        self.nav_next.setToolTip("次の写真 (→)")
        for b in (self.nav_prev, self.nav_next):
            b.setStyleSheet(nav_css)
            b.setFocusPolicy(Qt.NoFocus)
            b.setCursor(QCursor(Qt.PointingHandCursor))
            b.setFixedSize(70, 150)

    def set_badge(self, text: str):
        if text:
            self.badge.setText(text)
            self.badge.adjustSize()
            self.badge.show()
        else:
            self.badge.hide()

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

    def replace_pixmap(self, pm: QPixmap):
        """同じ大きさなら、拡大位置を保ったまま差し替える。"""
        old = self.item.pixmap()
        if not old.isNull() and old.size() == pm.size():
            self.item.setPixmap(pm)
        else:
            self.set_image(pm, int(self.item.rotation()))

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

    def wheelEvent(self, e):
        self.zoom(1.25 if e.angleDelta().y() > 0 else 0.8, e.position().toPoint())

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
            elif (self._press_pos is not None
                  and (pos - self._press_pos).manhattanLength() < 6):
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
        self.overlay.setGeometry(self.rect().adjusted(90, 40, -90, -40))
        y = (self.height() - self.nav_prev.height()) // 2
        self.nav_prev.move(10, y)
        self.nav_next.move(self.width() - self.nav_next.width() - 10, y)
        if self._fit_mode:
            self.fit()


# ---------------------------------------------------------------------------
# 部品
# ---------------------------------------------------------------------------
BTN_CSS = ("QPushButton,QToolButton{font-size:17px; padding:8px 14px;"
           "background:#3C4043; color:#FFFFFF; border:2px solid transparent;"
           "border-radius:8px;}"
           "QPushButton:hover,QToolButton:hover{border-color:#FFD54F;}"
           "QPushButton:disabled,QToolButton:disabled{color:#777;"
           "background:#2E3134;}"
           "QToolButton:checked{background:#1A73E8;}")


def make_button(text: str, tip: str = "", cls=QPushButton):
    b = cls()
    b.setText(text)
    b.setToolTip(tip)
    b.setFocusPolicy(Qt.NoFocus)
    b.setCursor(QCursor(Qt.PointingHandCursor))
    return b


class DestButton(QAbstractButton):
    """分類先フォルダのボタン。最新の写真を背景に、フォルダ名を文字で表示する。"""
    enter_requested = Signal()

    def __init__(self, number: int, path: Path, settings: dict, parent=None):
        super().__init__(parent)
        self.number = number
        self.path = path
        self.settings = settings
        self.thumb = QPixmap()
        self._scaled = QPixmap()
        self._hover = False
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(int(settings["button_height"]))
        self.setMinimumWidth(90)
        self.setToolTip(f"{path.name}（キー {number}）\nクリックで、この写真を移動します")
        self.enter_btn = QToolButton(self)
        self.enter_btn.setText("中へ ▸")
        self.enter_btn.setToolTip(f"「{path.name}」の中を仕分けます")
        self.enter_btn.setFocusPolicy(Qt.NoFocus)
        self.enter_btn.setCursor(QCursor(Qt.PointingHandCursor))
        self.enter_btn.setStyleSheet(
            "QToolButton{background:rgba(255,255,255,215); color:#202124;"
            "font-size:13px; font-weight:bold; border-radius:6px;"
            "padding:0;}"
            "QToolButton:hover{background:#FFD54F;}")
        self.enter_btn.clicked.connect(self.enter_requested.emit)

    def set_thumb(self, pm: QPixmap):
        self.thumb = pm
        self._scaled = QPixmap()
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def resizeEvent(self, e):
        self._scaled = QPixmap()
        self.enter_btn.setGeometry(8, self.height() - 34, self.width() - 16, 26)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(2, 2, -2, -2)
        if self.isDown():
            r.translate(0, 2)
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 10, 10)
        p.setClipPath(path)
        p.fillRect(r, QColor("#46566A"))
        if not self.thumb.isNull():
            if self._scaled.isNull() or self._scaled.size() != r.size():
                self._scaled = cover_pixmap(self.thumb, r.width(), r.height())
            p.drawPixmap(r.topLeft(), self._scaled)
            p.fillRect(r, QColor(0, 0, 0, 125))
        p.setClipping(False)

        font = QFont(self.font())
        font.setPixelSize(int(self.settings["button_font_size"]))
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(self.settings["button_text_color"]))
        tr = r.adjusted(8, 30, -8, -34)
        lines = max(1, tr.height() // QFontMetrics(font).lineSpacing())
        p.drawText(tr, Qt.AlignCenter,
                   elide_lines(self.path.name, font, tr.width(), min(lines, 3)))

        bf = QFont(self.font())
        bf.setPixelSize(14)
        bf.setBold(True)
        p.setFont(bf)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 215))
        p.drawEllipse(r.left() + 6, r.top() + 6, 24, 24)
        p.setPen(QColor("#202124"))
        p.drawText(QRectF(r.left() + 6, r.top() + 6, 24, 24), Qt.AlignCenter,
                   str(self.number))

        if self._hover:
            p.setPen(QPen(QColor("#FFD54F"), 3))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(r).adjusted(1.5, 1.5, -1.5, -1.5), 10, 10)


class PlusSlot(QToolButton):
    def __init__(self, height: int, parent=None):
        super().__init__(parent)
        self.setText("＋\n追加")
        self.setToolTip("新しい分類先フォルダを作ります (Ctrl+N)")
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(height)
        self.setMinimumWidth(90)
        self.setStyleSheet(
            "QToolButton{background:transparent; color:#9AD0A0; font-size:20px;"
            "font-weight:bold; border:3px dashed #5C8A62; border-radius:10px;}"
            "QToolButton:hover{border-color:#FFD54F; color:#FFFFFF;}")


class EmptySlot(QFrame):
    def __init__(self, height: int, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(height)
        self.setMinimumWidth(90)
        self.setStyleSheet("QFrame{border:2px dashed #44474B; border-radius:10px;}")


class FolderCard(QFrame):
    clicked = Signal(object)
    delete_requested = Signal(object)

    W, IMG_H = 280, 180

    def __init__(self, path: Path, photos: int, subs: int, sorted_count: int = 0,
                 parent=None):
        super().__init__(parent)
        self.path = path
        self.done = photos == 0 and sorted_count > 0
        self.setObjectName("card")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFixedWidth(self.W)
        self.setStyleSheet(
            "QFrame#card{background:#FFFFFF; border:3px solid #D5D8DC;"
            "border-radius:14px;}"
            "QFrame#card:hover{border-color:#1A73E8; background:#F3F8FF;}")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 12)
        v.setSpacing(6)
        self.img = QLabel()
        self.img.setFixedSize(self.W - 26, self.IMG_H)
        self.img.setAlignment(Qt.AlignCenter)
        self.img.setStyleSheet("background:#E8EAED; color:#80868B; font-size:16px;"
                               "border-radius:8px;")
        self.img.setText("読み込み中…" if photos or sorted_count else "写真がありません")
        v.addWidget(self.img)
        if self.done:
            badge = QLabel("✓ 分類済み", self.img)
            badge.setStyleSheet("background:#188038; color:#FFFFFF; font-size:16px;"
                                "font-weight:bold; padding:4px 10px;"
                                "border-radius:6px;")
            badge.adjustSize()
            badge.move(8, 8)

        name = QLabel()
        nf = QFont(self.font())
        nf.setPixelSize(24)
        nf.setBold(True)
        name.setFont(nf)
        name.setStyleSheet("color:#202124; background:transparent; border:none;")
        name.setText(elide_lines(path.name, nf, self.W - 30))
        name.setFixedHeight(QFontMetrics(nf).lineSpacing() * 2 + 4)
        name.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        name.setToolTip(path.name)
        v.addWidget(name)

        if photos:
            text, color = f"未分類の写真　{photos} 枚", "#0B57D0"
        elif sorted_count:
            text, color = f"✓ すべて分類済み（{sorted_count} 枚）", "#188038"
        else:
            text, color = "写真はまだありません", "#5F6368"
        cnt = QLabel(text)
        cnt.setStyleSheet(
            f"color:{color}; font-size:19px;"
            "font-weight:bold; background:transparent; border:none;")
        v.addWidget(cnt)
        sub = QLabel(f"分類先フォルダ　{subs} 個")
        sub.setStyleSheet("color:#5F6368; font-size:16px; background:transparent;"
                          "border:none;")
        v.addWidget(sub)
        for w in (self.img, name, cnt, sub):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        dele = QToolButton(self)
        dele.setText("削除")
        dele.setToolTip(f"「{path.name}」を削除します（確認があります）")
        dele.setFocusPolicy(Qt.NoFocus)
        dele.setCursor(QCursor(Qt.PointingHandCursor))
        dele.setStyleSheet(
            "QToolButton{background:rgba(255,255,255,235); color:#B3261E;"
            "font-size:15px; font-weight:bold; border:2px solid #E0E0E0;"
            "border-radius:8px; padding:4px 10px;}"
            "QToolButton:hover{border-color:#B3261E;}")
        dele.adjustSize()
        dele.move(self.W - dele.width() - 18, 18)
        dele.clicked.connect(lambda: self.delete_requested.emit(self.path))

    def set_thumb(self, pm: QPixmap):
        self.img.setPixmap(cover_pixmap(pm, self.img.width(), self.img.height()))

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.path)


# ---------------------------------------------------------------------------
# 設定画面
# ---------------------------------------------------------------------------
class ColorButton(QPushButton):
    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self._color = color
        self.clicked.connect(self._pick)
        self._refresh()

    def color(self) -> str:
        return self._color

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._color), self, "色を選ぶ")
        if c.isValid():
            self._color = c.name().upper()
            self._refresh()

    def _refresh(self):
        self.setText(self._color)
        fg = "#000000" if QColor(self._color).lightness() > 140 else "#FFFFFF"
        self.setStyleSheet(f"background:{self._color}; color:{fg}; padding:6px 14px;")


class BulkCreateDialog(QDialog):
    """年度を選び、クラスのフォルダをまとめて作る。"""

    def __init__(self, settings: dict, work_dir: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新年度用フォルダ作成")
        self.resize(520, 560)
        self.fmt = settings["folder_name_format"]
        self.work_dir = work_dir
        self.result_names = []
        lay = QVBoxLayout(self)
        intro = QLabel("年度を選び、作成するクラスにチェックを入れてください。\n"
                       "すでにあるフォルダは作成しません。")
        intro.setWordWrap(True)
        intro.setStyleSheet("font-size:16px;")
        lay.addWidget(intro)
        row = QHBoxLayout()
        lab = QLabel("年度")
        lab.setStyleSheet("font-size:18px;")
        self.year = QSpinBox()
        self.year.setRange(1900, 2999)
        self.year.setValue(fiscal_year_today() + 1)
        self.year.setStyleSheet("font-size:20px; padding:4px;")
        self.year.setMinimumWidth(120)
        row.addWidget(lab)
        row.addWidget(self.year)
        row.addStretch(1)
        lay.addLayout(row)
        self.list = QListWidget()
        self.list.setStyleSheet("font-size:18px;")
        lay.addWidget(self.list, 1)
        for c in settings["classes"]:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, c)
            self.list.addItem(it)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton()
        self.ok.setStyleSheet("font-weight:bold; padding:6px 20px;")
        self.ok.clicked.connect(self._create)
        btns.addWidget(cancel)
        btns.addWidget(self.ok)
        lay.addLayout(btns)
        self.year.valueChanged.connect(self._refresh)
        self.list.itemChanged.connect(lambda _it: self._update_ok())
        self._refresh()

    def _refresh(self):
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            it = self.list.item(i)
            name = make_class_folder_name(self.fmt, self.year.value(),
                                          it.data(Qt.UserRole))
            exists = (self.work_dir / name).exists()
            bad = name_problem(name)
            it.setText(name + ("　（作成済み）" if exists else "")
                       + (f"　（{bad}）" if bad and not exists else ""))
            if exists or bad:
                it.setFlags(Qt.ItemIsEnabled)
                it.setData(Qt.CheckStateRole, None)
                it.setForeground(QColor("#9AA0A6"))
            else:
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                if it.data(Qt.CheckStateRole) is None:
                    it.setCheckState(Qt.Checked)
                it.setForeground(QColor("#202124"))
        self.list.blockSignals(False)
        self._update_ok()

    def _checked(self):
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.flags() & Qt.ItemIsUserCheckable and it.checkState() == Qt.Checked:
                out.append(make_class_folder_name(self.fmt, self.year.value(),
                                                  it.data(Qt.UserRole)))
        return out

    def _update_ok(self):
        n = len(self._checked())
        self.ok.setText(f"作成する（{n} 個）")
        self.ok.setEnabled(n > 0)

    def _create(self):
        names = self._checked()
        r = QMessageBox.question(self, "確認", "次のフォルダを作成します。\n\n"
                                 + "\n".join(names))
        if r == QMessageBox.Yes:
            self.result_names = names
            self.accept()


class ClassListEditor(QWidget):
    """一括作成するクラスの一覧を編集する。"""

    def __init__(self, classes: list, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setMinimumHeight(150)
        for c in classes:
            self._add_item(c)
        h.addWidget(self.list, 1)
        v = QVBoxLayout()
        for text, slot in (("追加", self._add), ("名前を変更", self._edit),
                           ("削除", self._remove), ("上へ", lambda: self._move(-1)),
                           ("下へ", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            v.addWidget(b)
        v.addStretch(1)
        h.addLayout(v)

    def _add_item(self, text):
        it = QListWidgetItem(text)
        it.setFlags(it.flags() | Qt.ItemIsEditable)
        self.list.addItem(it)
        return it

    def _add(self):
        it = self._add_item("新しいクラス")
        self.list.setCurrentItem(it)
        self.list.editItem(it)

    def _edit(self):
        it = self.list.currentItem()
        if it:
            self.list.editItem(it)

    def _remove(self):
        row = self.list.currentRow()
        if row >= 0:
            self.list.takeItem(row)

    def _move(self, d):
        row = self.list.currentRow()
        new = row + d
        if row < 0 or not (0 <= new < self.list.count()):
            return
        it = self.list.takeItem(row)
        self.list.insertItem(new, it)
        self.list.setCurrentRow(new)

    def classes(self) -> list:
        return [self.list.item(i).text().strip() for i in range(self.list.count())]


class SettingsDialog(QDialog):
    def __init__(self, s: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("設定（管理者向け）")
        self.result_settings = None
        outer = QVBoxLayout(self)
        # 画面が小さくても「保存」「キャンセル」が隠れないよう、
        # 設定項目だけをスクロールさせる
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 8, 0)
        area.setWidget(body)
        outer.addWidget(area, 1)
        intro = QLabel(
            "ここは管理者向けの設定画面です。\n"
            "「保存」を押すまで、変更は反映されません。\n"
            "迷ったときは「キャンセル」を押してください。\n"
            "相対パスは、このアプリのフォルダからの位置です。")
        intro.setWordWrap(True)
        intro.setStyleSheet("background:#FFF4D6; color:#5A4300; padding:10px;"
                            "border-radius:6px;")
        lay.addWidget(intro)

        g1 = QGroupBox("作業フォルダ")
        f1 = QFormLayout(g1)
        self.work = QLineEdit(s["WORK_DIR"])
        row = QHBoxLayout()
        row.addWidget(self.work, 1)
        b = QPushButton("フォルダを選ぶ…")
        b.clicked.connect(self._pick_work)
        row.addWidget(b)
        f1.addRow("WORK_DIR", row)
        lay.addWidget(g1)

        g2 = QGroupBox("分類先ボタン")
        f2 = QFormLayout(g2)
        self.height = QSpinBox()
        self.height.setRange(60, 300)
        self.height.setSuffix(" px")
        self.height.setValue(int(s["button_height"]))
        self.font_size = QSpinBox()
        self.font_size.setRange(10, 96)
        self.font_size.setSuffix(" px")
        self.font_size.setValue(int(s["button_font_size"]))
        self.text_color = ColorButton(s["button_text_color"])
        f2.addRow("ボタンの高さ", self.height)
        f2.addRow("文字サイズ", self.font_size)
        f2.addRow("文字色", self.text_color)
        lay.addWidget(g2)

        g3 = QGroupBox("色補正と保存")
        f3 = QFormLayout(g3)
        self.light = QSpinBox()
        self.light.setRange(20, 200)
        self.light.setSuffix(" %")
        self.light.setValue(int(s["light_strength"]))
        self.heavy = QSpinBox()
        self.heavy.setRange(20, 200)
        self.heavy.setSuffix(" %")
        self.heavy.setValue(int(s["heavy_strength"]))
        self.quality = QSpinBox()
        self.quality.setRange(60, 100)
        self.quality.setValue(int(s["save_quality"]))
        f3.addRow("「軽め」の強さ（標準 100%）", self.light)
        f3.addRow("「しっかり」の強さ（標準 100%）", self.heavy)
        f3.addRow("編集した写真の保存画質 (jpg/webp)", self.quality)
        lay.addWidget(g3)

        g4 = QGroupBox("新年度用フォルダ作成")
        f4 = QFormLayout(g4)
        self.class_edit = ClassListEditor(s["classes"])
        self.fmt = QLineEdit(s["folder_name_format"])
        self.fmt_preview = QLabel()
        self.fmt_preview.setStyleSheet("color:#5F6368;")
        self.fmt.textChanged.connect(self._update_preview)
        self.class_edit.list.itemChanged.connect(lambda _i: self._update_preview())
        f4.addRow("クラス", self.class_edit)
        f4.addRow("フォルダ名の形式", self.fmt)
        f4.addRow("", self.fmt_preview)
        lay.addWidget(g4)
        lay.addStretch(1)
        self._update_preview()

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

        # 画面に収まる大きさで開く
        avail = QApplication.primaryScreen().availableGeometry()
        self.resize(min(780, avail.width() - 40), min(880, avail.height() - 60))

    def _update_preview(self):
        cls = self.class_edit.classes()
        ex = make_class_folder_name(self.fmt.text(), fiscal_year_today() + 1,
                                    cls[0] if cls else "Aぐみ")
        self.fmt_preview.setText("{year} は年度、{class} はクラス名になります。"
                                 f"\n例: {ex}")

    def _pick_work(self):
        p = QFileDialog.getExistingDirectory(
            self, "作業フォルダを選ぶ", str(resolve(self.work.text()) or APP_DIR))
        if p:
            self.work.setText(to_stored(p))

    def _save(self):
        s = {"version": 1, "WORK_DIR": self.work.text().strip(),
             "button_height": self.height.value(),
             "button_font_size": self.font_size.value(),
             "button_text_color": self.text_color.color(),
             "light_strength": self.light.value(),
             "heavy_strength": self.heavy.value(),
             "save_quality": self.quality.value(),
             "classes": self.class_edit.classes(),
             "folder_name_format": self.fmt.text().strip()}
        problems = []
        if "{class}" not in s["folder_name_format"]:
            problems.append("フォルダ名の形式に {class} を入れてください。")
        seen = set()
        for c in s["classes"]:
            if not c:
                problems.append("名前が空のクラスがあります。")
            elif c in seen:
                problems.append(f"クラス「{c}」が重複しています。")
            seen.add(c)
            if c and "{class}" in s["folder_name_format"]:
                bad = name_problem(make_class_folder_name(
                    s["folder_name_format"], 2027, c))
                if bad:
                    problems.append(f"クラス「{c}」: {bad}")
        if problems:
            QMessageBox.warning(self, "保存できません", "\n".join(problems))
            return
        if not s["WORK_DIR"]:
            QMessageBox.warning(self, "保存できません", "作業フォルダが空です。")
            return
        wd = resolve(s["WORK_DIR"])
        if not wd.is_dir():
            r = QMessageBox.question(self, "フォルダがありません",
                                     f"次のフォルダがありません。作成しますか？\n\n{wd}")
            if r != QMessageBox.Yes:
                return
            try:
                wd.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                QMessageBox.critical(self, "作成できません", str(e))
                return
        r = QMessageBox.question(self, "確認", "設定を保存します。よろしいですか？\n"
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


# ---------------------------------------------------------------------------
# メイン画面
# ---------------------------------------------------------------------------
_HELP_CSS = ("<style>td{padding:4px 14px 4px 0; vertical-align:top;}"
             "th{text-align:left; padding:10px 0 4px 0; font-size:16px;}</style>")


def _help_table(sections):
    rows = []
    for title, items in sections:
        rows.append(f"<tr><th colspan=2>{title}</th></tr>")
        for want, how in items:
            rows.append(f"<tr><td>{want}</td><td><b>{how}</b></td></tr>")
    return _HELP_CSS + "<table>" + "".join(rows) + "</table>"


HELP_HOME = _help_table([
    ("やりたいこと → やりかた", [
        ("写真を仕分けたい", "フォルダのカードを押す"),
        ("ほかの年度のフォルダを見たい", "上の「年度へ移動」の年度ボタンを押す"),
        ("フォルダを1つ作りたい", "「＋ 新しいフォルダ」を押す"),
        ("来年度のフォルダをまとめて作りたい", "「新年度用フォルダ作成」を押す"),
        ("フォルダを消したい", "カードの右上の「削除」を押す"),
        ("間違えた操作を取り消したい", "「↶ 戻す」を押す"),
        ("一覧を最新にしたい", "「再読み込み」を押す"),
    ]),
    ("カードの見方", [
        ("未分類の写真 ○枚", "まだ仕分けていない写真があります"),
        ("✓ すべて分類済み", "写真は分類先のフォルダに入っています"),
        ("写真はまだありません", "フォルダの中に写真がありません"),
    ]),
])

HELP_SORT = _help_table([
    ("写真を見る", [
        ("次の写真へ進みたい", "写真の右の ▶ を押す（キー: →）"),
        ("前の写真に戻りたい", "写真の左の ◀ を押す（キー: ←）"),
        ("写真を大きくしたい", "写真をクリックする（クリックした場所が中心）"),
        ("写真を小さくしたい", "写真を右クリックする"),
        ("写真全体を見たい", "写真をダブルクリックする"),
        ("大きくした写真を動かしたい", "写真をつかんで動かす（ドラッグ）"),
        ("写真の向きを直したい", "上の ⟲ ⟳ を押す"),
    ]),
    ("仕分ける", [
        ("写真をフォルダへ移したい", "下のフォルダ名のボタンを押す（キー: 1〜8）"),
        ("今は仕分けないで次へ", "「分類せず 次へ ▶」を押す"),
        ("写真を消したい", "「削除」を押す（ゴミ箱へ移ります）"),
        ("間違えた操作を取り消したい", "上の「↶ 戻す」を押す（キー: Ctrl+Z）"),
        ("移動先のフォルダを増やしたい", "下の「＋ 追加」を押す"),
        ("ボタンが9個以上ある", "下の左右の ◀ ▶ でボタンのページを切り替える"),
        ("移動先のフォルダの中を仕分けたい", "ボタンの「中へ ▸」を押す"),
        ("前のフォルダに戻りたい", "上の「作業フォルダ › …」の名前を押す"),
        ("フォルダの一覧に戻りたい", "左上の「◀ フォルダ一覧」を押す"),
    ]),
    ("色を鮮やかにする", [
        ("少し鮮やかにしたい", "上の「軽め」を押す"),
        ("印刷用にきれいにしたい", "上の「しっかり」を押す（少し時間がかかります）"),
        ("補正前と比べたい", "「補正前を見る」を押し続ける"),
        ("補正をやめたい", "「なし」を押す"),
        ("補正はいつ保存される？", "フォルダへ移したときに保存されます"),
    ]),
])



class MainWindow(QMainWindow):
    def __init__(self, settings: dict):
        super().__init__()
        self.settings = settings
        self.cur_dir = None
        self.queue = []
        self.pos = 0
        self.dests = []
        self.page = 0
        self.undo_stack = []
        self.rotations = {}
        self.cache = {}      # path -> QPixmap
        self.enh_cache = {}  # (mode, path) -> (PIL画像, QPixmap)
        self.errors = {}
        self.pending = set()
        self.thumbs = {}     # thumbキー -> QPixmap
        self.thumb_targets = {}  # thumbキー -> [ウィジェット]
        self.shown_key = None
        self.enh_mode = "none"
        self.show_before = False
        self.cards = []
        self.home_items = []
        self.section_heads = {}

        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.signals = _Signals()
        self.signals.done.connect(self._on_done)

        self.setWindowTitle(APP_TITLE)
        self.resize(1280, 860)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_home())
        self.pages.addWidget(self._build_sort())
        self.setCentralWidget(self.pages)
        self.statusBar().setStyleSheet("font-size:15px;")
        self._build_shortcuts()
        self._restore_window()
        self.go_home()

    # ===== ホーム画面 =====================================================
    def _build_home(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:#F1F3F4;")
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 18, 24, 12)
        head = QHBoxLayout()
        tv = QVBoxLayout()
        title = QLabel("仕分けるフォルダを選んでください")
        title.setStyleSheet("font-size:28px; font-weight:bold; color:#202124;")
        self.home_path = QLabel()
        self.home_path.setStyleSheet("font-size:15px; color:#5F6368;")
        tv.addWidget(title)
        tv.addWidget(self.home_path)
        head.addLayout(tv, 1)
        for text, tip, slot in (
                ("↶ 戻す", "直前の操作を取り消す (Ctrl+Z)", self.undo),
                ("＋ 新しいフォルダ", "フォルダを1つ作る", self.home_new_folder),
                ("新年度用フォルダ作成", "年度とクラスを選んで、フォルダをまとめて作る",
                 self.bulk_create),
                ("再読み込み", "F5", self.go_home),
                ("使い方", "F1", self.show_help),
                ("⚙ 設定", "管理者向けの設定", self.open_settings)):
            b = make_button(text, tip)
            b.setStyleSheet(BTN_CSS)
            b.clicked.connect(slot)
            head.addWidget(b)
        v.addLayout(head)
        v.addSpacing(6)

        yb = QWidget()
        self.year_bar = QHBoxLayout(yb)
        self.year_bar.setContentsMargins(0, 0, 0, 0)
        self.year_bar.setSpacing(8)
        v.addWidget(yb)
        v.addSpacing(6)

        self.home_msg = QLabel()
        self.home_msg.setAlignment(Qt.AlignCenter)
        self.home_msg.setWordWrap(True)
        self.home_msg.setStyleSheet("font-size:22px; color:#5F6368;")
        hint = QLabel("仕分けるフォルダのカードを押してください。"
                      "困ったときは右上の「使い方」を押してください。")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size:18px; color:#174EA6; background:#E8F0FE;"
                           "padding:8px 12px; border-radius:8px;")
        v.insertWidget(1, hint)
        v.addWidget(self.home_msg)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;}"
                                  "QScrollBar:vertical{width:18px;}")
        holder = QWidget()
        holder.setStyleSheet("background:transparent;")
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(4, 4, 4, 4)
        hh = QHBoxLayout()
        hh.addStretch(1)
        self.grid_widget = QWidget()
        self.grid = QGridLayout(self.grid_widget)
        self.grid.setSpacing(20)
        self.grid.setContentsMargins(0, 0, 0, 0)
        hh.addWidget(self.grid_widget)
        hh.addStretch(1)
        hv.addLayout(hh)
        hv.addStretch(1)
        self.scroll.setWidget(holder)
        v.addWidget(self.scroll, 1)
        self._grid_cols = 0
        self.scroll.viewport().installEventFilter(self)
        return w

    def eventFilter(self, obj, e):
        if obj is self.scroll.viewport() and e.type() == e.Type.Resize:
            self._reflow_grid()
        return super().eventFilter(obj, e)

    def go_home(self, scroll_to=None):
        """フォルダ一覧を作り直す。scroll_to: 表示したいフォルダか年度の見出し名。"""
        keep_scroll = self.scroll.verticalScrollBar().value() \
            if self.pages.currentIndex() == 0 else 0
        self.pages.setCurrentIndex(0)
        self.cur_dir = None
        self._clear_photo_state()
        wd = resolve(self.settings["WORK_DIR"])
        self.home_path.setText(f"作業フォルダ: {wd}")
        for kind, w in self.home_items:
            w.hide()
            w.deleteLater()
        self.home_items = []
        self.cards = []
        self.section_heads = {}
        while self.year_bar.count():
            it = self.year_bar.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self.thumb_targets.clear()
        if not wd or not wd.is_dir():
            self.home_msg.setText("作業フォルダが見つかりません。\n管理者に連絡してください。")
            self.home_msg.show()
            return
        folders = list_subdirs(wd, by_name=True)
        if not folders:
            self.home_msg.setText("作業フォルダの中にフォルダがありません。\n"
                                  "「＋ 新しいフォルダ」か「新年度用フォルダ作成」で作れます。")
            self.home_msg.show()
            return
        self.home_msg.hide()

        # 年度ごとに分ける。新しい年度を上に、年度のないものは最後に
        classes = self.settings["classes"]

        def class_rank(name):
            rest = name[4:].lstrip("_-　 ")
            return classes.index(rest) if rest in classes else len(classes)

        groups = {}
        for f in folders:
            groups.setdefault(folder_year(f.name), []).append(f)
        years = sorted((y for y in groups if y is not None), reverse=True)
        order = years + ([None] if None in groups else [])

        lab = QLabel("年度へ移動:")
        lab.setStyleSheet("font-size:16px; color:#5F6368;")
        self.year_bar.addWidget(lab)
        for y in order:
            items = sorted(groups[y], key=lambda p: (class_rank(p.name), p.name.lower())) \
                if y is not None else groups[y]
            title = f"{y}年度" if y is not None else "その他"
            head = QLabel(f"{title}　（{len(items)}）")
            head.setStyleSheet("font-size:24px; font-weight:bold; color:#3C4043;"
                               "padding:8px 0 0 4px; border-bottom:2px solid #DADCE0;")
            self.home_items.append(("head", head))
            self.section_heads[title] = head
            jb = make_button(title, f"{title}のフォルダへ移動")
            jb.setStyleSheet(BTN_CSS.replace("#3C4043", "#5F6368"))
            jb.clicked.connect(lambda _=False, t=title: self._scroll_to_widget(
                self.section_heads.get(t)))
            self.year_bar.addWidget(jb)
            for f in items:
                photos = list_photos(f)
                subs = list_subdirs(f)
                sorted_count, preview = 0, (photos[0] if photos else None)
                if not photos:
                    # 未分類の写真がなくても、分類先の写真を見本として表示する
                    sorted_count = count_tree(f)[0]
                    for d in subs:
                        ph = list_photos(d)
                        if ph:
                            preview = ph[0]
                            break
                card = FolderCard(f, len(photos), len(subs), sorted_count)
                card.clicked.connect(self.enter_folder)
                card.delete_requested.connect(self.delete_folder)
                self.home_items.append(("card", card))
                self.cards.append(card)
                if preview:
                    self._request_thumb(preview, card, 260)
        self.year_bar.addStretch(1)
        self._grid_cols = 0
        self._reflow_grid()
        QApplication.processEvents()
        if scroll_to is not None:
            target = self.section_heads.get(scroll_to)
            if target is None:
                target = next((c for c in self.cards if c.path.name == scroll_to), None)
            self._scroll_to_widget(target)
        else:
            self.scroll.verticalScrollBar().setValue(keep_scroll)

    def _scroll_to_widget(self, w):
        if w is None:
            return
        y = w.mapTo(self.scroll.widget(), QPoint(0, 0)).y()
        self.scroll.verticalScrollBar().setValue(max(0, y - 10))

    def _reflow_grid(self):
        if not self.home_items:
            return
        avail = self.scroll.viewport().width() - 16
        cols = max(1, (avail + 20) // (FolderCard.W + 20))
        if cols == self._grid_cols:
            return
        self._grid_cols = cols
        for _k, w in self.home_items:
            self.grid.removeWidget(w)
        row, col = 0, 0
        for kind, w in self.home_items:
            if kind == "head":
                if col:
                    row += 1
                self.grid.addWidget(w, row, 0, 1, cols)
                row, col = row + 1, 0
            else:
                self.grid.addWidget(w, row, col, Qt.AlignTop)
                col += 1
                if col == cols:
                    row, col = row + 1, 0

    # ----- フォルダ選択画面の操作 -----
    def home_new_folder(self):
        wd = resolve(self.settings["WORK_DIR"])
        if not wd or not wd.is_dir():
            return
        name, ok = QInputDialog.getText(self, "新しいフォルダ",
                                        "作るフォルダの名前を入力してください。\n"
                                        f"例: {fiscal_year_today() + 1}_Aぐみ")
        if not ok:
            return
        name = name.strip()
        msg = name_problem(name)
        if not msg and (wd / name).exists():
            msg = "同じ名前のフォルダがすでにあります。"
        if msg:
            QMessageBox.warning(self, "作れません", msg)
            return
        try:
            (wd / name).mkdir()
        except OSError as e:
            QMessageBox.warning(self, "作れません", str(e))
            return
        self.undo_stack.append({"type": "mkdirs", "paths": [str(wd / name)]})
        write_log("フォルダ作成", wd / name)
        self.go_home(scroll_to=name)
        self.statusBar().showMessage(f"フォルダ「{name}」を作りました（戻す: Ctrl+Z）", 5000)

    def bulk_create(self):
        wd = resolve(self.settings["WORK_DIR"])
        if not wd or not wd.is_dir():
            return
        if not self.settings["classes"]:
            QMessageBox.information(self, "新年度用フォルダ作成",
                                    "クラスが登録されていません。\n管理者に連絡してください。")
            return
        dlg = BulkCreateDialog(self.settings, wd, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_names:
            return
        made, failed = [], []
        for n in dlg.result_names:
            try:
                (wd / n).mkdir()
                made.append(str(wd / n))
                write_log("フォルダ作成(新年度用)", wd / n)
            except OSError as e:
                failed.append(f"{n}: {e}")
        if made:
            self.undo_stack.append({"type": "mkdirs", "paths": made})
        if failed:
            QMessageBox.warning(self, "一部を作れませんでした", "\n".join(failed))
        self.go_home(scroll_to=f"{dlg.year.value()}年度")
        self.statusBar().showMessage(
            f"フォルダを {len(made)} 個作りました（戻す: Ctrl+Z）", 5000)

    def delete_folder(self, folder):
        folder = Path(folder)
        photos, dirs = count_tree(folder)
        detail = []
        if photos:
            detail.append(f"写真 {photos} 枚")
        if dirs:
            detail.append(f"フォルダ {dirs} 個")
        inner = ("中にある" + "と".join(detail) + "も、一緒に移動します。\n") if detail else ""
        r = QMessageBox.question(
            self, "フォルダの削除",
            f"「{folder.name}」を削除しますか？\n\n"
            f"フォルダはゴミ箱へ移動します。\n{inner}"
            "「戻す」で元に戻せます。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        try:
            TRASH_DIR.mkdir(parents=True, exist_ok=True)
            dst = unique_path(TRASH_DIR, folder.name)
            shutil.move(str(folder), str(dst))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "削除できません",
                                f"{folder.name}\n\n{e}\n\n"
                                "フォルダ内の写真を開いているアプリがあれば、閉じてください。")
            return
        self.undo_stack.append({"type": "deldir", "src": str(folder), "dst": str(dst)})
        write_log("フォルダ削除", folder, dst)
        self.go_home()
        self.statusBar().showMessage(f"フォルダ「{folder.name}」を削除しました（戻す: Ctrl+Z）",
                                     5000)

    # ===== 仕分け画面 =====================================================
    def _build_sort(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:#2B2D31; color:#E8EAED;")
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        bar = QWidget()
        bar.setStyleSheet(BTN_CSS)
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(8, 8, 8, 4)
        hb.setSpacing(6)

        def btn(text, tip, slot, cls=QPushButton):
            b = make_button(text, tip, cls)
            b.clicked.connect(slot)
            hb.addWidget(b)
            return b

        btn("◀ フォルダ一覧", "最初の画面へ戻る", self.go_home)
        btn("↶ 戻す", "直前の操作を取り消す (Ctrl+Z)", self.undo)
        hb.addSpacing(10)
        btn("⟲", "左に90°回転 (L)", lambda: self.rotate(-90))
        btn("⟳", "右に90°回転 (R)", lambda: self.rotate(90))
        btn("＋", "拡大 (+)", lambda: self.view.zoom(1.5))
        btn("－", "縮小 (-)", lambda: self.view.zoom(1 / 1.5))
        btn("全体", "全体を表示 (F)", lambda: self.view.fit())
        hb.addSpacing(10)
        lab = QLabel("色補正")
        lab.setStyleSheet("font-size:16px; padding:0 4px; background:transparent;")
        hb.addWidget(lab)
        self.enh_group = QButtonGroup(self)
        self.enh_group.setExclusive(True)
        self.enh_buttons = {}
        for mode in ("none", "light", "heavy"):
            b = make_button(ENH_LABEL[mode], "", QToolButton)
            b.setCheckable(True)
            self.enh_group.addButton(b)
            self.enh_buttons[mode] = b
            b.clicked.connect(lambda _=False, m=mode: self.set_enh_mode(m))
            hb.addWidget(b)
        self.enh_buttons["none"].setChecked(True)
        self.enh_buttons["light"].setToolTip("すばやく、少し鮮やかにします")
        self.enh_buttons["heavy"].setToolTip("印刷向けに、明るさ・色・くっきり感を整えます。"
                                             "1枚に数秒から10秒ほどかかります")
        self.before_btn = make_button("補正前を見る", "押している間、補正前を表示 (H)",
                                      QToolButton)
        self.before_btn.pressed.connect(lambda: self._set_before(True))
        self.before_btn.released.connect(lambda: self._set_before(False))
        hb.addWidget(self.before_btn)
        hb.addStretch(1)
        btn("使い方", "F1", self.show_help)
        v.addWidget(bar)

        row2 = QWidget()
        h2 = QHBoxLayout(row2)
        h2.setContentsMargins(12, 2, 12, 6)
        self.crumb_box = QHBoxLayout()
        self.crumb_box.setSpacing(2)
        h2.addLayout(self.crumb_box)
        h2.addStretch(1)
        self.info = QLabel()
        self.info.setStyleSheet("font-size:16px; background:transparent;")
        h2.addWidget(self.info)
        v.addWidget(row2)

        self.center = QStackedWidget()
        self.view = ImageView()
        self.view.nav_prev.clicked.connect(self.prev_photo)
        self.view.nav_next.clicked.connect(self.next_photo)
        self.center.addWidget(self.view)
        self.center.addWidget(self._build_done())
        v.addWidget(self.center, 1)

        bottom = QWidget()
        bottom.setStyleSheet("background:#202124;")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(8, 10, 8, 10)
        bl.setSpacing(8)
        self.prev_page = make_button("◀", "前のページ (PageUp)", QToolButton)
        self.next_page = make_button("▶", "次のページ (PageDown)", QToolButton)
        for b in (self.prev_page, self.next_page):
            b.setStyleSheet(BTN_CSS + "QToolButton{font-size:20px; padding:0;}")
        self.prev_page.clicked.connect(lambda: self.change_page(-1))
        self.next_page.clicked.connect(lambda: self.change_page(1))
        bl.addWidget(self.prev_page)
        self.slot_box = QHBoxLayout()
        self.slot_box.setSpacing(8)
        bl.addLayout(self.slot_box, 1)
        bl.addWidget(self.next_page)
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color:#555;")
        bl.addWidget(sep)
        self.btn_skip = make_button("分類せず\n次へ ▶", "分類しないで次の写真へ (→ / スペース)",
                                    QToolButton)
        self.btn_delete = make_button("削除", "ゴミ箱へ移動 (Delete)", QToolButton)
        for b, color in ((self.btn_skip, "#5F6368"), (self.btn_delete, "#B3261E")):
            b.setStyleSheet(
                f"QToolButton{{background:{color}; color:#FFFFFF; font-size:19px;"
                "font-weight:bold; border:3px solid transparent; border-radius:10px;}"
                "QToolButton:hover{border-color:#FFD54F;}"
                "QToolButton:disabled{background:#3A3B3E; color:#777;}")
        self.btn_skip.clicked.connect(self.skip)
        self.btn_delete.clicked.connect(self.delete)
        bl.addWidget(self.btn_skip)
        bl.addWidget(self.btn_delete)
        hint = QLabel("下のボタンを押すと、写真がそのフォルダへ移動します。"
                      "　◀ ▶ で前後の写真へ。　写真をクリックで拡大。"
                      "　困ったときは右上の「使い方」。")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size:16px; color:#FFE082; background:#202124;"
                           "padding:6px 12px;")
        v.addWidget(hint)
        v.addWidget(bottom)
        return w

    def _build_done(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:#1E1F22;" + BTN_CSS)
        v = QVBoxLayout(w)
        v.addStretch(1)
        self.done_title = QLabel()
        self.done_title.setAlignment(Qt.AlignCenter)
        self.done_title.setStyleSheet("font-size:28px; font-weight:bold;")
        self.done_detail = QLabel()
        self.done_detail.setAlignment(Qt.AlignCenter)
        self.done_detail.setWordWrap(True)
        self.done_detail.setStyleSheet("font-size:18px; color:#B0B0B0;")
        v.addWidget(self.done_title)
        v.addSpacing(8)
        v.addWidget(self.done_detail)
        v.addSpacing(24)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_back = make_button("◀ 前の写真に戻る", "←")
        self.btn_back.clicked.connect(self.prev_photo)
        self.btn_review = make_button("", "")
        self.btn_review.clicked.connect(self.review_skipped)
        self.btn_up = make_button("一つ上のフォルダへ", "Alt+↑")
        self.btn_up.clicked.connect(self.go_up)
        home = make_button("フォルダ一覧へ", "")
        home.clicked.connect(self.go_home)
        for b in (self.btn_back, self.btn_review, self.btn_up, home):
            row.addWidget(b)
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

        for i in range(SLOTS):
            n = str(i + 1)
            sc([n, QKeySequence(Qt.KeypadModifier | getattr(Qt, f"Key_{n}"))],
               lambda i=i: self.on_sort_page() and self.move_to_slot(i))
        sc(["Right", "S", "Space"], lambda: self.on_sort_page() and self.next_photo())
        sc(["Left"], lambda: self.on_sort_page() and self.prev_photo())
        sc(["Delete"], lambda: self.on_sort_page() and self.delete())
        sc(["Ctrl+Z", "Backspace"], self.undo)
        sc(["R"], lambda: self.on_sort_page() and self.rotate(90))
        sc(["L"], lambda: self.on_sort_page() and self.rotate(-90))
        sc(["F", "0"], lambda: self.on_sort_page() and self.view.fit())
        sc(["+", "=", QKeySequence(Qt.KeypadModifier | Qt.Key_Plus)],
           lambda: self.on_sort_page() and self.view.zoom(1.5))
        sc(["-", QKeySequence(Qt.KeypadModifier | Qt.Key_Minus)],
           lambda: self.on_sort_page() and self.view.zoom(1 / 1.5))
        sc(["PgUp"], lambda: self.on_sort_page() and self.change_page(-1))
        sc(["PgDown"], lambda: self.on_sort_page() and self.change_page(1))
        sc(["Ctrl+N"], lambda: self.on_sort_page() and self.create_folder())
        sc(["Alt+Up"], lambda: self.on_sort_page() and self.go_up())
        sc(["F5"], self.reload)
        sc(["F1"], self.show_help)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_H and not e.isAutoRepeat() and self.on_sort_page():
            self._set_before(True)
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_H and not e.isAutoRepeat():
            self._set_before(False)
        super().keyReleaseEvent(e)

    def on_sort_page(self) -> bool:
        return self.pages.currentIndex() == 1 and self.cur_dir is not None

    # ===== フォルダ移動 ===================================================
    def _clear_photo_state(self):
        self.queue, self.pos = [], 0
        self.cache.clear()
        self.enh_cache.clear()
        self.errors.clear()
        self.shown_key = None

    def enter_folder(self, folder, select=None):
        folder = Path(folder)
        if not folder.is_dir():
            QMessageBox.warning(self, "開けません", f"フォルダが見つかりません。\n{folder}")
            return
        self.cur_dir = folder
        self._clear_photo_state()
        self.queue = [str(p) for p in list_photos(folder)]
        if select in self.queue:
            self.pos = self.queue.index(select)
        self.page = 0
        self.pages.setCurrentIndex(1)
        self._build_crumbs()
        self.refresh_dests()
        self.show_current()

    def go_up(self):
        if self.cur_dir is None:
            return
        wd = resolve(self.settings["WORK_DIR"]).resolve()
        parent = self.cur_dir.parent
        if parent.resolve() == wd:
            self.go_home()
        else:
            self.enter_folder(parent)

    def reload(self):
        if self.on_sort_page():
            cur = self.current_path()
            self.enter_folder(self.cur_dir, select=cur)
        else:
            self.go_home()

    def _build_crumbs(self):
        while self.crumb_box.count():
            it = self.crumb_box.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        wd = resolve(self.settings["WORK_DIR"]).resolve()
        try:
            parts = self.cur_dir.resolve().relative_to(wd).parts
        except ValueError:
            parts = (self.cur_dir.name,)
        css = ("QPushButton{font-size:17px; color:#8AB4F8; background:transparent;"
               "border:none; padding:2px 6px;}"
               "QPushButton:hover{text-decoration:underline;}"
               "QPushButton:disabled{color:#FFFFFF; font-weight:bold;}")
        root = make_button("作業フォルダ", "フォルダ一覧へ戻る")
        root.setStyleSheet(css)
        root.clicked.connect(self.go_home)
        self.crumb_box.addWidget(root)
        acc = wd
        for i, name in enumerate(parts):
            acc = acc / name
            sep = QLabel("›")
            sep.setStyleSheet("font-size:18px; color:#9AA0A6; background:transparent;")
            self.crumb_box.addWidget(sep)
            b = make_button(name, str(acc))
            b.setStyleSheet(css)
            if i == len(parts) - 1:
                b.setEnabled(False)
            else:
                b.clicked.connect(lambda _=False, p=acc: self.enter_folder(p))
            self.crumb_box.addWidget(b)

    # ===== 分類先ボタン ===================================================
    def refresh_dests(self, focus: Path = None):
        self.dests = list_subdirs(self.cur_dir)
        pages = len(self.dests) // SLOTS + 1  # 最後のページには必ず＋の場所がある
        if focus is not None and focus in self.dests:
            self.page = self.dests.index(focus) // SLOTS
        self.page = max(0, min(self.page, pages - 1))
        while self.slot_box.count():
            it = self.slot_box.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        h = int(self.settings["button_height"])
        start = self.page * SLOTS
        shown = self.dests[start:start + SLOTS]
        for i, d in enumerate(shown):
            b = DestButton(i + 1, d, self.settings)
            b.clicked.connect(lambda _=False, p=d: self.move_to(p))
            b.enter_requested.connect(lambda p=d: self.enter_folder(p))
            self.slot_box.addWidget(b, 1)
            lp = latest_photo(d)
            if lp:
                self._request_thumb(lp, b, 200)
        for i in range(len(shown), SLOTS):
            if i == len(shown):
                plus = PlusSlot(h)
                plus.clicked.connect(self.create_folder)
                self.slot_box.addWidget(plus, 1)
            else:
                self.slot_box.addWidget(EmptySlot(h), 1)
        self.prev_page.setEnabled(self.page > 0)
        self.next_page.setEnabled(self.page < pages - 1)
        for b in (self.prev_page, self.next_page):
            b.setFixedSize(46, h)
            b.setVisible(pages > 1)
        for b in (self.btn_skip, self.btn_delete):
            b.setFixedSize(110, h)
        self._update_info()

    def change_page(self, delta: int):
        pages = len(self.dests) // SLOTS + 1
        np_ = self.page + delta
        if 0 <= np_ < pages:
            self.page = np_
            self.refresh_dests()

    def move_to_slot(self, i: int):
        idx = self.page * SLOTS + i
        if idx < len(self.dests):
            self.move_to(self.dests[idx])

    def create_folder(self):
        if self.cur_dir is None:
            return
        name, ok = QInputDialog.getText(
            self, "新しいフォルダ",
            f"「{self.cur_dir.name}」の中に作るフォルダの名前を入力してください。")
        if not ok:
            return
        name = name.strip()
        msg = name_problem(name)
        if not msg and (self.cur_dir / name).exists():
            msg = "同じ名前のフォルダがすでにあります。"
        if msg:
            QMessageBox.warning(self, "作れません", msg)
            return
        try:
            (self.cur_dir / name).mkdir()
        except OSError as e:
            QMessageBox.warning(self, "作れません", str(e))
            return
        write_log("フォルダ作成", self.cur_dir / name)
        self.refresh_dests(focus=self.cur_dir / name)
        self.statusBar().showMessage(f"フォルダ「{name}」を作りました", 5000)

    # ===== 写真の表示 =====================================================
    def current_path(self):
        if 0 <= self.pos < len(self.queue):
            return self.queue[self.pos]
        return None

    def _strength(self, mode):
        return int(self.settings["light_strength" if mode == "light"
                                 else "heavy_strength"])

    def show_current(self):
        p = self.current_path()
        self.btn_skip.setEnabled(p is not None)
        self.btn_delete.setEnabled(p is not None)
        self.view.nav_prev.setVisible(p is not None and self.pos > 0)
        self.view.nav_next.setVisible(p is not None)
        self._update_info()
        if p is None:
            self._show_done()
            return
        self.center.setCurrentIndex(0)
        rot = self.rotations.get(p, 0)
        mode = self.enh_mode
        if p in self.errors:
            self.view.show_message("この写真は開けませんでした。\n"
                                   "スキップか削除を選んでください。\n\n" + self.errors[p])
            self.view.set_badge("")
            self.shown_key = ("err", p)
        else:
            want = (mode, p) if mode != "none" and not self.show_before else ("none", p)
            if want != self.shown_key:
                if want[0] != "none" and want in self.enh_cache:
                    self._display(self.enh_cache[want][1], p, rot)
                    self.shown_key = want
                elif p in self.cache:
                    self._display(self.cache[p], p, rot)
                    self.shown_key = ("none", p)
                else:
                    self.view.show_message("読み込み中…")
                    self.shown_key = None
            if mode != "none" and (mode, p) not in self.enh_cache:
                self.view.set_badge(f"補正中（{ENH_LABEL[mode]}）…")
                self._request_enh(mode, p)
            elif self.show_before and mode != "none":
                self.view.set_badge("補正前")
            elif mode != "none":
                self.view.set_badge(f"補正後（{ENH_LABEL[mode]}）")
            else:
                self.view.set_badge("")
            self._request_full(p)
        nxt = self.queue[self.pos + 1:self.pos + 3]
        for q in nxt:
            self._request_full(q)
        if mode != "none" and nxt:
            self._request_enh(mode, nxt[0])
        self._trim_cache()

    def _display(self, pm, p, rot):
        if self.shown_key and self.shown_key[1] == p and self.view.has_image():
            self.view.replace_pixmap(pm)
        else:
            self.view.set_image(pm, rot)

    def _update_info(self):
        p = self.current_path()
        parts = []
        if p:
            rot = self.rotations.get(p, 0)
            rtxt = {90: "　右に90°回転", 180: "　180°回転", 270: "　左に90°回転"}.get(rot, "")
            parts.append(f"{Path(p).name}　{self.pos + 1} / {len(self.queue)} 枚{rtxt}")
        pages = len(self.dests) // SLOTS + 1
        if pages > 1:
            parts.append(f"分類先 {len(self.dests)} 個（{self.page + 1} / {pages} ページ）")
        self.info.setText("　｜　".join(parts))

    def _show_done(self):
        self.view.show_message("")
        self.view.set_badge("")
        self.shown_key = None
        self.center.setCurrentIndex(1)
        if self.queue:
            self.done_title.setText("最後の写真まで見ました")
            self.done_detail.setText(f"まだ分類していない写真が {len(self.queue)} 枚あります。")
        elif count_tree(self.cur_dir)[0]:
            self.done_title.setText("✓ このフォルダの写真は、すべて分類済みです")
            self.done_detail.setText("分類した写真は、下のボタンの「中へ ▸」で見られます。")
        else:
            self.done_title.setText("このフォルダには、まだ写真がありません")
            self.done_detail.setText("写真を入れてから、もう一度開いてください。")
        self.btn_back.setVisible(bool(self.queue))
        self.btn_review.setVisible(bool(self.queue))
        self.btn_review.setText(f"最初の写真から見直す（{len(self.queue)} 枚）")

    def review_skipped(self):
        self.pos = 0
        self.show_current()

    def set_enh_mode(self, mode: str):
        if mode == "heavy" and self.enh_mode != "heavy":
            r = QMessageBox.question(
                self, "しっかり補正",
                "「しっかり」は印刷向けの補正です。\n"
                "1枚あたり数秒から10秒ほどかかります。\n"
                "補正は、分類したときに写真へ保存されます。\n"
                "元の写真は退避フォルダに残ります。\n\n使いますか？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                self.enh_buttons[self.enh_mode].setChecked(True)
                return
        self.enh_mode = mode
        self.enh_buttons[mode].setChecked(True)
        self.shown_key = None if self.shown_key is None else ("?", self.shown_key[1])
        self.show_current()
        if mode != "none":
            self.statusBar().showMessage(
                f"色補正（{ENH_LABEL[mode]}）は、分類した写真に保存されます", 6000)

    def _set_before(self, on: bool):
        if self.show_before == on:
            return
        self.show_before = on
        if self.on_sort_page():
            self.show_current()

    # ===== 読み込み =======================================================
    def _request(self, key, fn):
        if key in self.pending:
            return
        self.pending.add(key)
        self.pool.start(_Task(key, fn, self.signals))

    def _request_full(self, p):
        if p in self.cache or p in self.errors:
            return
        self._request(f"full|{p}", lambda: (load_qimage(p), None))

    def _request_enh(self, mode, p):
        if (mode, p) in self.enh_cache or p in self.errors:
            return
        strength = self._strength(mode)

        def fn():
            im = enhance_image(open_oriented(p), mode, strength)
            return pil_to_qimage(im), im
        self._request(f"enh|{mode}|{p}", fn)

    def _request_thumb(self, photo: Path, widget, size: int):
        try:
            key = f"thumb|{size}|{photo}|{photo.stat().st_mtime}"
        except OSError:
            return
        if key in self.thumbs:
            widget.set_thumb(self.thumbs[key])
            return
        self.thumb_targets.setdefault(key, []).append(widget)
        self._request(key, lambda: (load_thumb(str(photo), size), None))

    def _on_done(self, key, img, extra, err):
        self.pending.discard(key)
        kind, rest = key.split("|", 1)
        if kind == "thumb":
            if img.isNull():
                return
            pm = QPixmap.fromImage(img)
            self.thumbs[key] = pm
            if len(self.thumbs) > 300:
                self.thumbs.pop(next(iter(self.thumbs)))
            for w in self.thumb_targets.pop(key, []):
                try:
                    w.set_thumb(pm)
                except RuntimeError:  # 画面が作り直されて部品が消えている
                    pass
            return
        keep = set(self.queue[max(0, self.pos - 1):self.pos + 3])
        if kind == "full":
            p = rest
            if p not in keep:
                return
            if img.isNull():
                self.errors[p] = err
            else:
                self.cache[p] = QPixmap.fromImage(img)
        else:
            mode, p = rest.split("|", 1)
            if p not in keep or mode != self.enh_mode:
                return
            if img.isNull():
                self.statusBar().showMessage(f"補正できませんでした: {err}", 8000)
                return
            self.enh_cache[(mode, p)] = (extra, QPixmap.fromImage(img))
        if p == self.current_path() and self.on_sort_page():
            self.show_current()

    def _trim_cache(self):
        keep = set(self.queue[max(0, self.pos - 1):self.pos + 3])
        for k in list(self.cache):
            if k not in keep:
                del self.cache[k]
        for k in list(self.enh_cache):
            if k[1] not in keep or k[0] != self.enh_mode:
                del self.enh_cache[k]

    # ===== 操作 ===========================================================
    def _check_current(self):
        p = self.current_path()
        if p is None:
            return None
        if not Path(p).exists():
            self.queue.pop(self.pos)
            self.statusBar().showMessage(f"{Path(p).name} が見つからないため、一覧から外しました", 6000)
            self.shown_key = None
            self.show_current()
            return None
        return p

    def _after_remove(self, p):
        self.queue.pop(self.pos)
        self.cache.pop(p, None)
        self.rotations.pop(p, None)
        for k in [k for k in self.enh_cache if k[1] == p]:
            del self.enh_cache[k]
        self.shown_key = None
        self.show_current()

    def move_to(self, folder: Path):
        p = self._check_current()
        if p is None:
            return
        if not folder.is_dir():
            QMessageBox.warning(self, "移動できません", f"フォルダが見つかりません。\n{folder}")
            self.refresh_dests()
            return
        src = Path(p)
        dst = unique_path(folder, src.name)
        rot = self.rotations.get(p, 0) % 360
        mode = self.enh_mode
        backup = None
        thumb = self.cache.get(p)
        try:
            if rot or mode != "none":
                edited = None
                if mode != "none":
                    entry = self.enh_cache.get((mode, p))
                    if entry:
                        edited, thumb = entry
                    else:
                        self.statusBar().showMessage("補正して保存しています…")
                        QApplication.setOverrideCursor(Qt.WaitCursor)
                        QApplication.processEvents()
                        try:
                            edited = enhance_image(open_oriented(src), mode,
                                                   self._strength(mode))
                        finally:
                            QApplication.restoreOverrideCursor()
                save_edited(src, dst, edited, rot, int(self.settings["save_quality"]))
                BACKUP_DIR.mkdir(parents=True, exist_ok=True)
                backup = unique_path(BACKUP_DIR, src.name)
                shutil.move(str(src), str(backup))
            else:
                shutil.move(str(src), str(dst))
        except Exception as e:  # noqa: BLE001
            if (rot or mode != "none") and dst.exists() and src.exists():
                dst.unlink(missing_ok=True)
            QMessageBox.warning(self, "移動できません", f"{src.name}\n\n{e}")
            return
        self.undo_stack.append({"type": "move", "src": str(src), "dst": str(dst),
                                "backup": str(backup) if backup else None,
                                "pos": self.pos, "rotation": rot})
        extra = []
        if mode != "none":
            extra.append(f"色補正:{ENH_LABEL[mode]}")
        if rot:
            extra.append(f"回転:{rot}°")
        write_log(f"移動({folder.name}{' ' + ' '.join(extra) if extra else ''})", src, dst)
        self._set_dest_thumb(folder, thumb, rot)
        self._after_remove(p)
        self.statusBar().showMessage(
            f"{src.name} を「{folder.name}」に移動しました（戻す: Ctrl+Z）", 5000)

    def _set_dest_thumb(self, folder, pm, rot):
        if pm is None or pm.isNull():
            return
        small = pm.scaled(400, 400, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if rot:
            small = small.transformed(QTransform().rotate(rot), Qt.SmoothTransformation)
        for i in range(self.slot_box.count()):
            w = self.slot_box.itemAt(i).widget()
            if isinstance(w, DestButton) and w.path == folder:
                w.set_thumb(small)

    def delete(self):
        p = self._check_current()
        if p is None:
            return
        src = Path(p)
        try:
            TRASH_DIR.mkdir(parents=True, exist_ok=True)
            dst = unique_path(TRASH_DIR, src.name)
            shutil.move(str(src), str(dst))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "削除できません", f"{src.name}\n\n{e}")
            return
        self.undo_stack.append({"type": "delete", "src": str(src), "dst": str(dst),
                                "backup": None, "pos": self.pos,
                                "rotation": self.rotations.get(p, 0)})
        write_log("削除", src, dst)
        self._after_remove(p)
        self.statusBar().showMessage(f"{src.name} を削除しました（戻す: Ctrl+Z）", 5000)

    def next_photo(self):
        if self.current_path() is None:
            return
        self.pos += 1
        self.show_current()

    def prev_photo(self):
        if not self.queue or self.pos <= 0:
            return
        self.pos = min(self.pos, len(self.queue)) - 1
        self.show_current()

    skip = next_photo

    def undo(self):
        if not self.undo_stack:
            self.statusBar().showMessage("戻せる操作はありません", 3000)
            return
        e = self.undo_stack.pop()
        if e["type"] in ("mkdirs", "deldir"):
            self._undo_folder_op(e)
            return
        src = Path(e["src"])
        if e["type"] == "skip":
            if self.cur_dir is None or src.parent != self.cur_dir:
                self.enter_folder(src.parent, select=e["src"])
            elif e["src"] in self.queue:
                self.pos = self.queue.index(e["src"])
                self.shown_key = None
                self.show_current()
            self.statusBar().showMessage("スキップを取り消しました", 3000)
            return
        dst = Path(e["dst"])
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
        if e.get("rotation"):
            self.rotations[rp] = e["rotation"]
        write_log("戻す", dst, restore)
        if self.cur_dir is None or restore.parent != self.cur_dir:
            self.enter_folder(restore.parent, select=rp)
        else:
            if rp not in self.queue:
                self.queue.insert(min(e["pos"], len(self.queue)), rp)
            self.pos = self.queue.index(rp)
            self.shown_key = None
            self.refresh_dests()
            self.show_current()
        self.statusBar().showMessage(f"{restore.name} を元に戻しました", 4000)

    def _undo_folder_op(self, e):
        if e["type"] == "deldir":
            src, dst = Path(e["src"]), Path(e["dst"])
            if not dst.exists():
                QMessageBox.warning(self, "戻せません", f"ゴミ箱にフォルダが見つかりません。\n{dst}")
                return
            restore = src if not src.exists() else unique_path(src.parent, src.name)
            try:
                shutil.move(str(dst), str(restore))
            except Exception as ex:  # noqa: BLE001
                QMessageBox.warning(self, "戻せません", str(ex))
                return
            write_log("戻す(フォルダ削除)", dst, restore)
            self.go_home(scroll_to=restore.name)
            self.statusBar().showMessage(f"フォルダ「{restore.name}」を元に戻しました", 4000)
            return
        kept = []
        for p in map(Path, e["paths"]):
            try:
                if p.is_dir() and not any(p.iterdir()):
                    p.rmdir()
                    write_log("戻す(フォルダ作成)", p)
                elif p.exists():
                    kept.append(p.name)
            except OSError:
                kept.append(p.name)
        self.go_home()
        if kept:
            QMessageBox.information(self, "戻す",
                                    "次のフォルダは中身があるため、残しました。\n\n"
                                    + "\n".join(kept))
        else:
            self.statusBar().showMessage("フォルダの作成を取り消しました", 4000)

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
            self.statusBar().showMessage("回転は、分類したときに写真へ保存されます", 4000)

    # ===== その他 =========================================================
    def show_help(self):
        box = QMessageBox(self)
        box.setWindowTitle("使い方")
        box.setTextFormat(Qt.RichText)
        box.setText(HELP_SORT if self.on_sort_page() else HELP_HOME)
        box.setStyleSheet("QLabel{font-size:16px;}")
        box.exec()

    def open_settings(self):
        r = QMessageBox.question(
            self, "設定（管理者向け）",
            "この画面は管理者向けです。\n"
            "変更すると、作業フォルダや補正の強さが変わります。\n\n開きますか？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QDialog.Accepted and dlg.result_settings:
            self.settings = dlg.result_settings
            self.go_home()
            self.statusBar().showMessage("設定を保存しました", 4000)

    def _restore_window(self):
        geo = QSettings(str(WINDOW_FILE), QSettings.IniFormat).value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)

    def closeEvent(self, e):
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            QSettings(str(WINDOW_FILE), QSettings.IniFormat).setValue(
                "geometry", self.saveGeometry())
        except OSError:
            pass
        self.pool.clear()
        super().closeEvent(e)


# ---------------------------------------------------------------------------
def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_TITLE)
    if sys.platform == "win32":
        app.setFont(QFont("Yu Gothic UI", 12))
    QImageReader.setAllocationLimit(1024)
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
    # 入口アプリ（写真の整理）から「--open フォルダ」で呼ばれたら、そのフォルダを開く
    if "--open" in sys.argv:
        i = sys.argv.index("--open")
        if i + 1 < len(sys.argv) and Path(sys.argv[i + 1]).is_dir():
            target = Path(sys.argv[i + 1])
            QTimer.singleShot(0, lambda: w.enter_folder(target))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
