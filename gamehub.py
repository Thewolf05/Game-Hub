"""GameHub — Modern Windows Game & App Launcher.
Run: pip install PySide6  |  python gamehub.py
"""
import sys
import os
import re
import json
import time
import hashlib
import subprocess
from pathlib import Path

from PySide6.QtCore import (
    Qt,
    QThread,
    Signal,
    QTimer,
    QPoint,
    QRectF,
    QSize,
    QUrl,
    QFileInfo,
    QVariantAnimation,
    QEasingCurve,
    QPropertyAnimation,
    QSequentialAnimationGroup,
)
from PySide6.QtGui import (
    QPainter,
    QPainterPath,
    QColor,
    QPen,
    QLinearGradient,
    QRadialGradient,
    QFont,
    QPixmap,
    QIcon,
    QDesktopServices,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QFrame,
    QLabel,
    QPushButton,
    QLineEdit,
    QComboBox,
    QScrollArea,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QButtonGroup,
    QMenu,
    QFileDialog,
    QFileIconProvider,
    QMessageBox,
    QInputDialog,
    QDialog,
    QListWidget,
    QListWidgetItem,
    QGraphicsOpacityEffect,
)

try:
    import winreg
except ImportError:
    winreg = None


DATA = Path.home() / ".gamehub" / "data.json"
BAD = re.compile(
    r"unins|crash|redist|dxsetup|setup|install|helper|updater|"
    r"easyanticheat|eac_launcher|beservice|dotnet|cleanup|report",
    re.I,
)
GAME_PUB = re.compile(
    r"ubisoft|electronic arts|rockstar|cd projekt|gog|activision|blizzard|"
    r"riot|mojang|valve|epic games|bethesda|square enix|bandai|capcom|"
    r"sega|2k|konami|paradox|hoyoverse|mihoyo",
    re.I,
)
SKIP_NAME = re.compile(
    r"redistributable|runtime|driver|update|sdk|\.net|visual c\+\+|^steam app",
    re.I,
)


def resource_path(*parts):
    """Resolve bundled resources for both source runs and PyInstaller builds."""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    else:
        base = Path(__file__).resolve().parent
    return base.joinpath(*parts)


def load():
    try:
        return json.loads(DATA.read_text("utf-8"))
    except Exception:
        return {}


def save(d):
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")


def item_key(it):
    return (it.get("exe") or it["name"]).lower()


def fmt_ago(ts):
    if not ts:
        return "Ready to launch"
    diff = max(0, int(time.time() - ts))
    if diff < 60:
        return "Played just now"
    if diff < 3600:
        return f"Played {diff // 60}m ago"
    if diff < 86400:
        return f"Played {diff // 3600}h ago"
    return f"Played {diff // 86400}d ago"


def dominant_accent(pm, name):
    """Extract a vivid neon accent color from the app icon, with deterministic fallback."""
    if pm and not pm.isNull():
        img = pm.toImage()
        w, h = img.width(), img.height()
        best_col, best_score = None, 0.0
        step = max(1, min(w, h) // 16)
        for y in range(0, h, step):
            for x in range(0, w, step):
                c = img.pixelColor(x, y)
                if c.alpha() < 120:
                    continue
                sat, val = c.saturationF(), c.valueF()
                if sat > 0.25 and val > 0.2:
                    score = sat * val
                    if score > best_score:
                        best_score, best_col = score, c
        if best_col is not None:
            return QColor.fromHsvF(best_col.hueF(), 0.72, 1.0)
    hue = int(hashlib.md5(name.encode("utf-8", "ignore")).hexdigest()[:4], 16) / 65536.0
    return QColor.fromHsvF(hue, 0.65, 1.0)


# ---------------------------------------------------------------- detection
def find_exe(folder, name=""):
    """Best guess for the real game exe: skip installers/crash tools, prefer name match, then size."""
    best, score, nm = "", -1, re.sub(r"\W", "", name.lower())
    base = str(folder).count(os.sep)
    for root, dirs, files in os.walk(folder):
        if root.count(os.sep) - base >= 4:
            dirs.clear()
        for f in files:
            if f.lower().endswith(".exe") and not BAD.search(f):
                p = os.path.join(root, f)
                try:
                    s = os.path.getsize(p)
                except OSError:
                    continue
                st = re.sub(r"\W", "", f[:-4].lower())
                if nm and (st in nm or nm in st):
                    s += 10**9
                if s > score:
                    best, score = p, s
    return best


def rv(k, n):
    try:
        return str(winreg.QueryValueEx(k, n)[0])
    except OSError:
        return ""


def scan_steam():
    out = []
    if not winreg:
        return out
    try:
        root = Path(rv(winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"), "SteamPath"))
    except Exception:
        return out
    libs = {root}
    try:
        txt = (root / "steamapps/libraryfolders.vdf").read_text("utf-8", "ignore")
        libs |= {Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', txt)}
    except OSError:
        pass
    for lib in libs:
        for mf in (lib / "steamapps").glob("appmanifest_*.acf"):
            t = mf.read_text("utf-8", "ignore")
            g = lambda k: (re.search(rf'"{k}"\s+"([^"]*)"', t) or [0, ""])[1]
            name, d, aid = g("name"), g("installdir"), g("appid")
            folder = lib / "steamapps/common" / d
            if name and aid != "228980" and not re.search(r"Proton|Runtime|Redistributable", name) and folder.is_dir():
                out.append(
                    dict(
                        name=name,
                        exe=find_exe(folder, name),
                        kind="game",
                        src="Steam",
                        uri=f"steam://rungameid/{aid}",
                    )
                )
    return out


def scan_epic():
    out = []
    mdir = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData"), "Epic/EpicGamesLauncher/Data/Manifests")
    if not mdir.is_dir():
        return out
    for f in mdir.glob("*.item"):
        try:
            j = json.loads(f.read_text("utf-8"))
            exe = os.path.join(j["InstallLocation"], j["LaunchExecutable"])
            if j["LaunchExecutable"] and os.path.isfile(exe):
                out.append(
                    dict(
                        name=j["DisplayName"],
                        exe=os.path.normpath(exe),
                        kind="game",
                        src="Epic",
                        uri=f"com.epicgames.launcher://apps/{j['AppName']}?action=launch&silent=true",
                    )
                )
        except Exception:
            continue
    return out


def scan_registry():
    out = []
    if not winreg:
        return out
    u = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    hives = [
        (winreg.HKEY_LOCAL_MACHINE, u),
        (winreg.HKEY_LOCAL_MACHINE, u.replace("SOFTWARE", r"SOFTWARE\WOW6432Node")),
        (winreg.HKEY_CURRENT_USER, u),
    ]
    for hive, path in hives:
        try:
            root = winreg.OpenKey(hive, path)
        except OSError:
            continue
        for i in range(winreg.QueryInfoKey(root)[0]):
            try:
                k = winreg.OpenKey(root, winreg.EnumKey(root, i))
                name = rv(k, "DisplayName")
                if not name or rv(k, "SystemComponent") == "1" or rv(k, "ParentKeyName") or SKIP_NAME.search(name):
                    continue
                exe = rv(k, "DisplayIcon").split(",")[0].strip('" ')
                loc = rv(k, "InstallLocation").strip('" ')
                if not (exe.lower().endswith(".exe") and os.path.isfile(exe) and not BAD.search(os.path.basename(exe))):
                    exe = find_exe(loc, name) if loc and os.path.isdir(loc) and len(Path(loc).parts) >= 3 else ""
                if exe:
                    game = bool(GAME_PUB.search(rv(k, "Publisher"))) or "games" in exe.lower()
                    out.append(dict(name=name, exe=os.path.normpath(exe), kind="game" if game else "app", src="PC"))
            except OSError:
                continue
    return out


class Scanner(QThread):
    done = Signal(list)

    def run(self):
        seen, out = set(), []
        for fn in (scan_steam, scan_epic, scan_registry):
            try:
                for it in fn():
                    nm = it["name"].lower()
                    if nm not in seen:
                        seen.add(nm)
                        out.append(it)
            except Exception:
                pass
        self.done.emit(out)


# ---------------------------------------------------------------- launching
def run(it):
    exe = it.get("exe")
    try:
        if exe and os.path.isfile(exe):
            try:
                subprocess.Popen(
                    [exe],
                    cwd=os.path.dirname(exe),
                    close_fds=True,
                    creationflags=0x00000208 if os.name == "nt" else 0,
                )
            except OSError as e:
                if getattr(e, "winerror", 0) == 740:
                    os.startfile(exe, "runas")
                else:
                    raise
        elif it.get("uri"):
            os.startfile(it["uri"])
        else:
            return False
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- UI
ICONS = QFileIconProvider()
SRC_COLORS = {
    "Steam": QColor(56, 189, 248),
    "Epic": QColor(168, 85, 247),
    "PC": QColor(148, 163, 184),
    "Manual": QColor(34, 211, 238),
}


class Card(QWidget):
    launch = Signal(dict)
    menu = Signal(dict, QPoint)
    toggle_fav = Signal(dict)
    W, H = 204, 264

    def __init__(self, it, fav=False, plays=0, last_ts=0):
        super().__init__()
        self.it = it
        self.fav = fav
        self.plays = plays
        self.last_ts = last_ts
        self.hv, self.ap, self.fl = 0.0, 0.0, 0.0
        self.star_hover = False
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)

        self.pm = ICONS.icon(QFileInfo(it["exe"])).pixmap(64, 64) if it.get("exe") else QPixmap()
        self.accent = dominant_accent(self.pm, it["name"])
        self.star_rect = QRectF(self.W - 44, 20, 26, 26)

        self.an = {}
        for a in ("hv", "ap", "fl"):
            an = QVariantAnimation(self)
            an.valueChanged.connect(lambda v, a=a: (setattr(self, a, v), self.update()))
            self.an[a] = an

    def go(self, a, to, ms, curve=QEasingCurve.OutCubic):
        an = self.an[a]
        an.stop()
        an.setStartValue(float(getattr(self, a)))
        an.setEndValue(float(to))
        an.setDuration(ms)
        an.setEasingCurve(curve)
        an.start()

    def play(self, delay):
        self.an["ap"].stop()
        self.ap = 0.0
        self.update()
        QTimer.singleShot(delay, self._in)

    def _in(self):
        try:
            self.go("ap", 1, 420, QEasingCurve.OutBack)
        except RuntimeError:
            pass

    def enterEvent(self, e):
        self.go("hv", 1, 180)

    def leaveEvent(self, e):
        self.star_hover = False
        self.go("hv", 0, 240)

    def mouseMoveEvent(self, e):
        sh = self.star_rect.contains(e.position())
        if sh != self.star_hover:
            self.star_hover = sh
            self.update()

    def mouseReleaseEvent(self, e):
        pt = e.position()
        if not self.rect().contains(pt.toPoint()):
            return
        if e.button() == Qt.LeftButton:
            if self.star_rect.contains(pt):
                self.toggle_fav.emit(self.it)
                return
            self.fl = 1.0
            self.go("fl", 0, 650)
            self.launch.emit(self.it)
        elif e.button() == Qt.RightButton:
            self.menu.emit(self.it, e.globalPosition().toPoint())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.setOpacity(min(1.0, max(0.0, self.ap)))

        ac, hv = self.accent, self.hv
        r = QRectF(12, 14, self.W - 24, self.H - 26).translated(0, (1 - self.ap) * 24 - hv * 6)

        # Ambient neon outer glow
        p.setPen(Qt.NoPen)
        for i in range(6):
            g = QColor(ac)
            g.setAlphaF(max(0.0, min(1.0, 0.065 * hv * (1 - i / 6))))
            p.setBrush(g)
            p.drawRoundedRect(r.adjusted(-i * 2, -i * 2, i * 2, i * 2), 18 + i * 2, 18 + i * 2)

        # Card surface gradient & edge highlight
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0, QColor(30, 24, 56))
        grad.setColorAt(0.65, QColor(20, 16, 40))
        grad.setColorAt(1, QColor(14, 11, 28))
        edge = QColor(ac)
        edge.setAlphaF(max(0.0, min(1.0, 0.22 + 0.78 * hv)))
        p.setBrush(grad)
        p.setPen(QPen(edge, 1.4))
        p.drawRoundedRect(r, 18, 18)

        # Top radial wash behind artwork
        wash = QRadialGradient(r.center().x(), r.top() + 74, r.width() * 0.78)
        c0, c1 = QColor(ac), QColor(ac)
        c0.setAlphaF(max(0.0, min(1.0, 0.26 + 0.22 * hv)))
        c1.setAlphaF(0.0)
        wash.setColorAt(0, c0)
        wash.setColorAt(1, c1)
        p.setBrush(wash)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r, 18, 18)

        # Source pill (top-left)
        src = self.it.get("src", "PC")
        src_label = {"PC": "Installed", "Manual": "Custom"}.get(src, src)
        src_col = SRC_COLORS.get(src, ac)
        p.setFont(QFont("Segoe UI Semibold", 8))
        sw = p.fontMetrics().horizontalAdvance(src_label) + 16
        spill = QRectF(r.left() + 12, r.top() + 12, sw, 20)
        sc_bg = QColor(src_col)
        sc_bg.setAlphaF(0.16)
        p.setBrush(sc_bg)
        p.setPen(QPen(QColor(src_col.red(), src_col.green(), src_col.blue(), 90), 1))
        p.drawRoundedRect(spill, 10, 10)
        p.setPen(src_col.lighter(135))
        p.drawText(spill, Qt.AlignCenter, src_label)

        # Favorite star button (top-right)
        self.star_rect = QRectF(r.right() - 36, r.top() + 9, 26, 26)
        star_alpha = 1.0 if self.fav else (0.9 if self.star_hover else 0.35 + 0.4 * hv)
        if self.star_hover or self.fav:
            sb = QColor(251, 191, 36) if self.fav else QColor(255, 255, 255)
            sb.setAlphaF(0.14 if self.fav else (0.12 if self.star_hover else 0.0))
            p.setBrush(sb)
            p.setPen(Qt.NoPen)
            p.drawEllipse(self.star_rect)
        star_col = QColor(251, 191, 36) if self.fav else QColor(220, 215, 245)
        star_col.setAlphaF(max(0.0, min(1.0, star_alpha)))
        p.setPen(star_col)
        p.setFont(QFont("Segoe UI", 12))
        p.drawText(self.star_rect, Qt.AlignCenter, "★" if self.fav else "☆")

        # Icon pedestal & artwork
        ped_size = 78
        ped = QRectF(r.center().x() - ped_size / 2, r.top() + 44, ped_size, ped_size)
        p.setBrush(QColor(12, 9, 24, 185))
        p.setPen(QPen(QColor(255, 255, 255, int(22 + 38 * hv)), 1))
        p.drawRoundedRect(ped, 20, 20)

        s = 54 * (1 + 0.10 * hv)
        ic = QRectF(ped.center().x() - s / 2, ped.center().y() - s / 2, s, s)
        if not self.pm.isNull():
            p.drawPixmap(ic.toRect(), self.pm)
        else:
            p.setBrush(ac)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(ic, 14, 14)
            p.setPen(QColor(15, 10, 30))
            p.setFont(QFont("Segoe UI", 24, QFont.Bold))
            p.drawText(ic, Qt.AlignCenter, self.it["name"][:1].upper())

        # Title & metadata
        p.setPen(QColor(242, 239, 255))
        p.setFont(QFont("Segoe UI Semibold", 11))
        nm = p.fontMetrics().elidedText(self.it["name"], Qt.ElideRight, int(r.width()) - 22)
        p.drawText(QRectF(r.left() + 11, r.top() + 136, r.width() - 22, 24), Qt.AlignCenter, nm)

        kind_txt = "Game" if self.it["kind"] == "game" else "App"
        runs_txt = f"{self.plays} run{'s' if self.plays != 1 else ''}" if self.plays else "Ready"
        meta_txt = f"{kind_txt}  •  {runs_txt}"
        p.setPen(QColor(152, 143, 194))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(QRectF(r.left() + 10, r.top() + 162, r.width() - 20, 18), Qt.AlignCenter, meta_txt)

        # Slide-up gradient action bar
        path = QPainterPath()
        path.addRoundedRect(r, 18, 18)
        p.save()
        p.setClipPath(path)
        bar_h = 40 * hv
        bar = QRectF(r.left(), r.bottom() - bar_h, r.width(), bar_h)
        if bar_h > 1:
            bg_grad = QLinearGradient(bar.topLeft(), bar.topRight())
            bg_grad.setColorAt(0, ac)
            bg_grad.setColorAt(1, ac.darker(125))
            p.fillRect(bar, bg_grad)
            p.setPen(QColor(14, 10, 28))
            p.setFont(QFont("Segoe UI", 10, QFont.Bold))
            cta = "▶  PLAY NOW" if self.it["kind"] == "game" else "↗  OPEN APP"
            p.drawText(bar, Qt.AlignCenter, cta)
        p.restore()

        # Click flash
        if self.fl > 0:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, int(90 * self.fl)))
            p.drawRoundedRect(r, 18, 18)


class HiddenDialog(QDialog):
    restored = Signal(str)

    def __init__(self, hidden_items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hidden Items")
        self.resize(440, 360)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        hdr = QLabel("Hidden Games & Apps")
        hdr.setStyleSheet("font-size:16px;font-weight:700;color:#fff")
        lay.addWidget(hdr)

        self.lst = QListWidget()
        for k, name in hidden_items:
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, k)
            self.lst.addItem(it)
        lay.addWidget(self.lst, 1)

        btns = QHBoxLayout()
        restore_btn = QPushButton("Restore Selected")
        restore_btn.setObjectName("add")
        restore_btn.clicked.connect(self.restore_one)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(restore_btn, 1)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

    def restore_one(self):
        cur = self.lst.currentItem()
        if not cur:
            return
        k = cur.data(Qt.UserRole)
        self.lst.takeItem(self.lst.row(cur))
        self.restored.emit(k)
        if self.lst.count() == 0:
            self.accept()


QSS = """
QWidget {
    background: #090713;
    color: #efeaff;
    font-family: 'Segoe UI';
    font-size: 13px;
}
#side {
    background: #110d22;
    border-right: 1px solid #241d42;
}
#brandTitle {
    font-size: 20px;
    font-weight: 700;
    color: #ffffff;
    background: transparent;
}
#brandSub {
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 2px;
    color: #8f7ee6;
    background: transparent;
}
#statsCard {
    background: #171230;
    border: 1px solid #2a2150;
    border-radius: 14px;
}
#statsTitle {
    font-size: 11px;
    font-weight: 700;
    color: #b7abeb;
    background: transparent;
}
#statsSub {
    font-size: 11px;
    color: #7d72ab;
    background: transparent;
}
QPushButton {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 12px;
    padding: 10px 14px;
    text-align: left;
    color: #a49ac9;
    font-weight: 600;
}
QPushButton:hover {
    background: #1b1536;
    color: #ffffff;
}
QPushButton:checked {
    background: #271e4e;
    border: 1px solid #4c3b8f;
    color: #ffffff;
}
#add {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c5cff, stop:1 #5b8cff);
    color: #ffffff;
    text-align: center;
    font-weight: 700;
    padding: 12px 16px;
}
#add:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #8f72ff, stop:1 #709dff);
}
#mainPane {
    background: qradialgradient(cx:0.82, cy:0.08, radius:0.9, fx:0.82, fy:0.08, stop:0 #1d1442, stop:0.45 #0e0a1d, stop:1 #090713);
}
#viewTitle {
    font-size: 22px;
    font-weight: 700;
    color: #ffffff;
    background: transparent;
}
#countPill {
    background: #1d1738;
    border: 1px solid #30265c;
    border-radius: 10px;
    padding: 4px 10px;
    color: #b9aaff;
    font-size: 11px;
    font-weight: 700;
}
QLineEdit {
    background: #15102b;
    border: 1px solid #2b2254;
    border-radius: 12px;
    padding: 10px 14px;
    color: #ffffff;
}
QLineEdit:focus {
    border-color: #7c5cff;
}
QComboBox {
    background: #15102b;
    border: 1px solid #2b2254;
    border-radius: 12px;
    padding: 9px 14px;
    color: #e6e0ff;
    min-width: 120px;
}
QComboBox:hover {
    border-color: #4f3e96;
}
QComboBox::drop-down {
    border: 0;
    width: 24px;
}
QComboBox QAbstractItemView {
    background: #17122b;
    border: 1px solid #352968;
    selection-background-color: #2b2057;
    color: #fff;
}
#hero {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #23184b, stop:0.55 #161130, stop:1 #0f2035);
    border: 1px solid #3c2e75;
    border-radius: 18px;
}
#heroTag {
    color: #22d3ee;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.8px;
    background: transparent;
}
#heroTitle {
    color: #ffffff;
    font-size: 20px;
    font-weight: 700;
    background: transparent;
}
#heroMeta {
    color: #a99fd4;
    font-size: 12px;
    background: transparent;
}
#heroPlay {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #7c5cff, stop:1 #22d3ee);
    color: #090713;
    font-weight: 700;
    padding: 11px 22px;
    border-radius: 12px;
    text-align: center;
}
#heroPlay:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #9175ff, stop:1 #4ae3fa);
}
#heroFav {
    background: #211a42;
    border: 1px solid #3a2e70;
    color: #fbbf24;
    font-size: 16px;
    padding: 9px 14px;
    border-radius: 12px;
    text-align: center;
}
#heroFav:hover {
    background: #2c2357;
}
QScrollArea, #scrollBox {
    border: 0;
    background: transparent;
}
QScrollBar:vertical {
    width: 8px;
    background: transparent;
}
QScrollBar::handle:vertical {
    background: #2f2658;
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::add-line, QScrollBar::sub-line {
    height: 0;
}
QMenu {
    background: #17122b;
    border: 1px solid #352968;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    padding: 8px 20px;
    border-radius: 6px;
}
QMenu::item:selected {
    background: #2b2057;
}
QListWidget {
    background: #141028;
    border: 1px solid #2b2254;
    border-radius: 12px;
    padding: 6px;
}
QListWidget::item {
    padding: 8px 10px;
    border-radius: 8px;
}
QListWidget::item:selected {
    background: #2b2057;
}
"""


class Hub(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("GameHub")
        self.resize(1240, 790)
        self.setMinimumSize(920, 620)
        self.setAcceptDrops(True)

        self.d = load()
        self.cards, self.vis = [], []
        self.tab, self.cols = "all", 0
        self.hero_item = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- Sidebar
        side = QFrame(objectName="side")
        side.setFixedWidth(242)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 20, 16, 16)
        sl.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(12)
        logo_lbl = QLabel()
        logo_lbl.setFixedSize(42, 42)
        logo_lbl.setStyleSheet("background:transparent")
        lp = resource_path("assets", "logo.png")
        if lp.is_file():
            logo_lbl.setPixmap(QPixmap(str(lp)).scaled(42, 42, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand.addWidget(logo_lbl)

        brand_txt = QVBoxLayout()
        brand_txt.setSpacing(1)
        brand_txt.addWidget(QLabel("GameHub", objectName="brandTitle"))
        brand_txt.addWidget(QLabel("GAME LAUNCHER", objectName="brandSub"))
        brand.addLayout(brand_txt)
        brand.addStretch()
        sl.addLayout(brand)
        sl.addSpacing(16)

        grp = QButtonGroup(self)
        self.nav_btns = {}
        nav_items = [
            ("all", "⊞  Library"),
            ("game", "▶  Games"),
            ("app", "❖  Apps"),
            ("fav", "★  Favorites"),
            ("recent", "◷  Recently Played"),
        ]
        for k, label in nav_items:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(k == "all")
            grp.addButton(b)
            b.clicked.connect(lambda _, k=k: self.set_tab(k))
            self.nav_btns[k] = b
            sl.addWidget(b)

        sl.addStretch()

        stats_card = QFrame(objectName="statsCard")
        stl = QVBoxLayout(stats_card)
        stl.setContentsMargins(14, 12, 14, 12)
        stl.setSpacing(4)
        self.stats_title = QLabel("0 items in library", objectName="statsTitle")
        self.stats_sub = QLabel("Scanning PC…", objectName="statsSub")
        stl.addWidget(self.stats_title)
        stl.addWidget(self.stats_sub)
        sl.addWidget(stats_card)
        sl.addSpacing(6)

        rb = QPushButton("↻  Rescan PC")
        rb.clicked.connect(self.rescan)
        sl.addWidget(rb)

        self.hidden_btn = QPushButton("↺  Hidden Items")
        self.hidden_btn.clicked.connect(self.show_hidden)
        sl.addWidget(self.hidden_btn)

        ab = QPushButton("+  Add Game / App", objectName="add")
        ab.clicked.connect(self.pick)
        sl.addWidget(ab)
        root.addWidget(side)

        # ---- Main Pane
        main_pane = QFrame(objectName="mainPane")
        right = QVBoxLayout(main_pane)
        right.setContentsMargins(28, 22, 18, 12)
        right.setSpacing(14)
        root.addWidget(main_pane, 1)

        # Top toolbar
        top = QHBoxLayout()
        top.setSpacing(10)
        self.view_title = QLabel("Library", objectName="viewTitle")
        self.count_pill = QLabel("0", objectName="countPill")
        top.addWidget(self.view_title)
        top.addWidget(self.count_pill)
        top.addStretch()

        self.src_filter = QComboBox()
        self.src_filter.addItem("All Sources", "all")
        self.src_filter.addItem("Steam", "Steam")
        self.src_filter.addItem("Epic Games", "Epic")
        self.src_filter.addItem("Installed PC", "PC")
        self.src_filter.addItem("Added by you", "Manual")
        self.src_filter.currentIndexChanged.connect(self.apply)
        top.addWidget(self.src_filter)

        self.sort_box = QComboBox()
        self.sort_box.addItem("Sort: A → Z", "az")
        self.sort_box.addItem("Sort: Recent", "recent")
        self.sort_box.addItem("Sort: Most Played", "plays")
        self.sort_box.addItem("Sort: Source", "source")
        self.sort_box.currentIndexChanged.connect(self.apply)
        top.addWidget(self.sort_box)

        self.search = QLineEdit(placeholderText="Search games & apps…  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(250)
        self.search.textChanged.connect(self.apply)
        top.addWidget(self.search)
        right.addLayout(top)

        # Hero Spotlight Banner
        self.hero = QFrame(objectName="hero")
        hl = QHBoxLayout(self.hero)
        hl.setContentsMargins(20, 16, 20, 16)
        hl.setSpacing(16)

        self.hero_icon = QLabel()
        self.hero_icon.setFixedSize(64, 64)
        self.hero_icon.setAlignment(Qt.AlignCenter)
        self.hero_icon.setStyleSheet("background:#120d26;border:1px solid #3c2f73;border-radius:16px")
        hl.addWidget(self.hero_icon)

        htxt = QVBoxLayout()
        htxt.setSpacing(3)
        self.hero_tag = QLabel("CONTINUE PLAYING", objectName="heroTag")
        self.hero_title = QLabel("", objectName="heroTitle")
        self.hero_meta = QLabel("", objectName="heroMeta")
        htxt.addWidget(self.hero_tag)
        htxt.addWidget(self.hero_title)
        htxt.addWidget(self.hero_meta)
        hl.addLayout(htxt, 1)

        self.hero_fav = QPushButton("☆", objectName="heroFav")
        self.hero_fav.setFixedSize(44, 42)
        self.hero_fav.setCursor(Qt.PointingHandCursor)
        self.hero_fav.clicked.connect(lambda: self.hero_item and self.toggle_fav(self.hero_item))
        hl.addWidget(self.hero_fav)

        self.hero_play = QPushButton("▶  Launch Now", objectName="heroPlay")
        self.hero_play.setCursor(Qt.PointingHandCursor)
        self.hero_play.clicked.connect(lambda: self.hero_item and self.launch(self.hero_item))
        hl.addWidget(self.hero_play)

        self.hero.hide()
        right.addWidget(self.hero)

        # Grid Scroll Area
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        right.addWidget(self.scroll, 1)

        self.box = QWidget(objectName="scrollBox")
        self.grid = QGridLayout(self.box)
        self.grid.setContentsMargins(0, 6, 0, 14)
        self.grid.setSpacing(0)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(self.box)

        self.empty = QLabel(
            "Nothing matches this view yet.\nDrop an .exe on this window or click “Add Game / App”.",
            self.scroll.viewport(),
        )
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color:#7d73a8;font-size:15px;background:transparent")

        # Animated toast
        self.tl = QLabel(self)
        self.tl.hide()
        self.tl.setStyleSheet(
            "background:#271e4f;border:1px solid #7c5cff;border-radius:14px;"
            "padding:11px 20px;color:#fff;font-weight:600"
        )
        self.fx = QGraphicsOpacityEffect(self.tl)
        self.tl.setGraphicsEffect(self.fx)
        self.ta = QSequentialAnimationGroup(self)
        for a, b in ((0.0, 1.0), (1.0, 0.0)):
            an = QPropertyAnimation(self.fx, b"opacity", self)
            an.setStartValue(a)
            an.setEndValue(b)
            an.setDuration(160 if a == 0 else 450)
            self.ta.addAnimation(an)
            if a == 0:
                self.ta.addPause(1800)
        self.ta.finished.connect(self.tl.hide)

        # Shortcuts
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.search.setFocus(), self.search.selectAll()))
        QShortcut(QKeySequence("F5"), self, activated=self.rescan)

        self.build()
        QTimer.singleShot(220, self.rescan)

    # ---- library
    def build(self):
        for c in self.cards:
            c.deleteLater()
        self.cards = []
        hidden = set(self.d.get("hidden", []))
        ov = self.d.get("ov", {})
        favs = set(self.d.get("favs", []))
        plays = self.d.get("plays", {})
        last = self.d.get("last", {})

        for it in self.d.get("cache", []) + self.d.get("manual", []):
            k = item_key(it)
            if k in hidden:
                continue
            merged = {**it, **ov.get(k, {}), "k": k}
            c = Card(merged, fav=k in favs, plays=plays.get(k, 0), last_ts=last.get(k, 0))
            c.setParent(self.box)
            c.launch.connect(self.launch)
            c.menu.connect(self.ctx)
            c.toggle_fav.connect(self.toggle_fav)
            self.cards.append(c)

        self.update_stats()
        self.apply()

    def update_stats(self):
        games = sum(1 for c in self.cards if c.it["kind"] == "game")
        apps = len(self.cards) - games
        self.stats_title.setText(f"{len(self.cards)} items in library")
        if not self.cards:
            self.stats_sub.setText("Drop .exe or click Rescan")
        else:
            self.stats_sub.setText(f"{games} games  •  {apps} apps")
        hc = len(self.d.get("hidden", []))
        self.hidden_btn.setText(f"↺  Hidden Items ({hc})" if hc else "↺  Hidden Items")
        self.hidden_btn.setVisible(hc > 0)

    def update_hero(self):
        searching = bool(self.search.text().strip())
        if not self.cards or searching or self.tab == "app":
            self.hero.hide()
            return
        last = self.d.get("last", {})
        plays = self.d.get("plays", {})
        favs = set(self.d.get("favs", []))

        played_cards = [c for c in self.cards if last.get(c.it["k"], 0) > 0]
        if played_cards:
            pick = max(played_cards, key=lambda c: last[c.it["k"]])
            self.hero_tag.setText("CONTINUE PLAYING")
        else:
            game_cards = [c for c in self.cards if c.it["kind"] == "game"]
            pick = game_cards[0] if game_cards else self.cards[0]
            self.hero_tag.setText("FEATURED IN LIBRARY")

        self.hero_item = pick.it
        k = pick.it["k"]
        src = pick.it.get("src", "PC")
        src_name = {"PC": "Installed PC", "Manual": "Added by you"}.get(src, src)
        pcount = plays.get(k, 0)
        ago = fmt_ago(last.get(k, 0))
        runs = f"{pcount} launch{'es' if pcount != 1 else ''}" if pcount else "Not launched yet"

        self.hero_title.setText(pick.it["name"])
        self.hero_meta.setText(f"{src_name}  •  {ago}  •  {runs}")
        self.hero_fav.setText("★" if k in favs else "☆")
        self.hero_play.setText("▶  Launch Now" if pick.it["kind"] == "game" else "↗  Open App")

        if not pick.pm.isNull():
            self.hero_icon.setText("")
            self.hero_icon.setPixmap(pick.pm.scaled(46, 46, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.hero_icon.setStyleSheet("background:#120d26;border:1px solid #3c2f73;border-radius:16px")
        else:
            self.hero_icon.setPixmap(QPixmap())
            self.hero_icon.setText(pick.it["name"][:1].upper())
            self.hero_icon.setStyleSheet(
                f"background:{pick.accent.name()};color:#0e0b1a;font-size:24px;font-weight:700;border-radius:16px"
            )
        self.hero.show()

    def apply(self, _=None):
        q = self.search.text().strip().lower()
        src_want = self.src_filter.currentData()
        sort_mode = self.sort_box.currentData()
        last = self.d.get("last", {})
        plays = self.d.get("plays", {})
        favs = set(self.d.get("favs", []))

        titles = {
            "all": "Library",
            "game": "Games",
            "app": "Apps",
            "fav": "Favorites",
            "recent": "Recently Played",
        }
        self.view_title.setText(titles.get(self.tab, "Library"))

        self.vis = [
            c
            for c in self.cards
            if q in c.it["name"].lower()
            and (src_want == "all" or c.it.get("src") == src_want)
            and (
                self.tab == "all"
                or (self.tab in ("game", "app") and c.it["kind"] == self.tab)
                or (self.tab == "fav" and c.it["k"] in favs)
                or (self.tab == "recent" and c.it["k"] in last)
            )
        ]

        if self.tab == "recent" or sort_mode == "recent":
            self.vis.sort(key=lambda c: (-last.get(c.it["k"], 0), c.it["name"].lower()))
        elif sort_mode == "plays":
            self.vis.sort(key=lambda c: (-plays.get(c.it["k"], 0), -last.get(c.it["k"], 0), c.it["name"].lower()))
        elif sort_mode == "source":
            self.vis.sort(key=lambda c: (c.it.get("src", ""), c.it["name"].lower()))
        else:
            self.vis.sort(key=lambda c: c.it["name"].lower())

        self.count_pill.setText(f"{len(self.vis)} title{'s' if len(self.vis) != 1 else ''}")
        for c in self.cards:
            c.setVisible(c in self.vis)
        self.update_hero()
        self.flow(True)

    def flow(self, play=False):
        self.cols = max(1, self.scroll.viewport().width() // Card.W)
        while self.grid.count():
            self.grid.takeAt(0)
        for i, c in enumerate(self.vis):
            self.grid.addWidget(c, i // self.cols, i % self.cols)
            c.show()
            if play:
                c.play(min(i, 18) * 24)
        self.empty.setGeometry(self.scroll.viewport().rect())
        self.empty.setVisible(not self.vis)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if max(1, self.scroll.viewport().width() // Card.W) != self.cols:
            self.flow()
        self.empty.setGeometry(self.scroll.viewport().rect())

    def set_tab(self, k):
        self.tab = k
        self.apply()

    # ---- actions
    def toast(self, t):
        self.ta.stop()
        self.tl.setText(t)
        self.tl.adjustSize()
        self.tl.move((self.width() - self.tl.width()) // 2 + 120, self.height() - 78)
        self.tl.show()
        self.tl.raise_()
        self.ta.start()

    def launch(self, it):
        if run(it):
            k = it["k"]
            self.d.setdefault("last", {})[k] = time.time()
            plays = self.d.setdefault("plays", {})
            plays[k] = plays.get(k, 0) + 1
            save(self.d)
            for c in self.cards:
                if c.it["k"] == k:
                    c.plays = plays[k]
                    c.last_ts = self.d["last"][k]
                    c.update()
            self.update_hero()
            self.toast(f"Launching {it['name']}…")
        else:
            self.toast(f"Couldn't start {it['name']}. Right-click and choose its .exe.")

    def toggle_fav(self, it):
        k = it["k"]
        favs = self.d.setdefault("favs", [])
        if k in favs:
            favs.remove(k)
            added = False
        else:
            favs.append(k)
            added = True
        save(self.d)
        for c in self.cards:
            if c.it["k"] == k:
                c.fav = added
                c.update()
        self.update_hero()
        if self.tab == "fav":
            self.apply()
        self.toast(f"{'Added to' if added else 'Removed from'} Favorites: {it['name']}")

    def rename_item(self, it):
        new_name, ok = QInputDialog.getText(
            self,
            "Rename Item",
            "Enter a display name:",
            QLineEdit.Normal,
            it["name"],
        )
        new_name = new_name.strip()
        if ok and new_name:
            self.override(it["k"], name=new_name)
            self.toast(f"Renamed to {new_name}")

    def ctx(self, it, pos):
        m = QMenu(self)
        m.addAction("▶  Launch").triggered.connect(lambda: self.launch(it))
        if it.get("uri"):
            m.addAction(f"↗  Launch through {it['src']}").triggered.connect(lambda: os.startfile(it["uri"]))
        is_fav = it["k"] in self.d.get("favs", [])
        m.addAction("☆  Remove from Favorites" if is_fav else "★  Add to Favorites").triggered.connect(
            lambda: self.toggle_fav(it)
        )
        m.addAction("✎  Rename…").triggered.connect(lambda: self.rename_item(it))
        m.addAction("📁  Choose .exe…").triggered.connect(lambda: self.set_exe(it))
        other = "app" if it["kind"] == "game" else "game"
        m.addAction(f"⇄  Move to {other}s").triggered.connect(lambda: self.override(it["k"], kind=other))
        if it.get("exe"):
            m.addAction("📂  Open folder").triggered.connect(
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(it["exe"])))
            )
        m.addSeparator()
        m.addAction("✕  Hide from library").triggered.connect(lambda: self.remove(it))
        m.exec(pos)

    def override(self, k, **kw):
        self.d.setdefault("ov", {}).setdefault(k, {}).update(kw)
        save(self.d)
        self.build()

    def set_exe(self, it):
        p, _ = QFileDialog.getOpenFileName(
            self, f"Choose the .exe for {it['name']}", os.path.dirname(it.get("exe") or ""), "Programs (*.exe)"
        )
        if p:
            self.override(it["k"], exe=os.path.normpath(p))

    def remove(self, it):
        hidden = self.d.setdefault("hidden", [])
        if it["k"] not in hidden:
            hidden.append(it["k"])
        save(self.d)
        self.build()

    def show_hidden(self):
        hidden_keys = self.d.get("hidden", [])
        if not hidden_keys:
            return
        ov = self.d.get("ov", {})
        lookup = {item_key(it): ov.get(item_key(it), {}).get("name", it["name"]) for it in self.d.get("cache", []) + self.d.get("manual", [])}
        items = [(k, lookup.get(k, Path(k).stem or k)) for k in hidden_keys]
        dlg = HiddenDialog(items, self)
        dlg.restored.connect(self.restore_hidden)
        dlg.exec()

    def restore_hidden(self, k):
        self.d["hidden"] = [h for h in self.d.get("hidden", []) if h != k]
        save(self.d)
        self.build()
        self.toast("Item restored to library")

    def add(self, path):
        path = QFileInfo(path).symLinkTarget() or path
        if not path.lower().endswith(".exe"):
            return
        path = os.path.normpath(path)
        k = path.lower()
        name = re.sub(r"[_\-.]+", " ", Path(path).stem).strip()
        name = name.title() if name.islower() else name
        self.d["hidden"] = [h for h in self.d.get("hidden", []) if h != k]
        if any((i.get("exe") or "").lower() == k for i in self.d.get("cache", []) + self.d.setdefault("manual", [])):
            save(self.d)
            self.build()
            return self.toast(f"{name} is already in your library")
        game = QMessageBox.question(self, "Add to library", f"Is “{name}” a game?") == QMessageBox.StandardButton.Yes
        self.d["manual"].append(dict(name=name, exe=path, kind="game" if game else "app", src="Manual"))
        save(self.d)
        self.build()

    def pick(self):
        for p in QFileDialog.getOpenFileNames(self, "Choose games or apps", "", "Programs (*.exe *.lnk)")[0]:
            self.add(p)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            self.add(u.toLocalFile())

    # ---- scanning
    def rescan(self):
        if getattr(self, "sc", None) and self.sc.isRunning():
            return
        self.stats_sub.setText("Scanning PC…")
        self.sc = Scanner()
        self.sc.done.connect(self.scanned)
        self.sc.start()

    def scanned(self, out):
        if out != self.d.get("cache"):
            self.d["cache"] = out
            save(self.d)
            self.build()
        else:
            self.update_stats()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    ico = resource_path("icon.ico")
    if ico.is_file():
        app.setWindowIcon(QIcon(str(ico)))
    else:
        lp = resource_path("assets", "logo.png")
        if lp.is_file():
            app.setWindowIcon(QIcon(str(lp)))
    w = Hub()
    w.show()
    sys.exit(app.exec())
