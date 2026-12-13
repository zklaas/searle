"""Searle: a Chinese Room you can watch.

Left: the text (hanzi, simplified or traditional).  Select a word, sentence
or paragraph and press Enter the room (Ctrl+Return).  Right: what the room
did with it, with the evidence.
"""
import html
import json
import math
import os
import threading
import traceback

from PyQt6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (QAction, QBrush, QColor, QFont, QIcon, QKeySequence,
                         QPainter, QPen, QTextCursor)
from PyQt6.QtWidgets import (QApplication, QComboBox, QGroupBox, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QMainWindow, QScrollArea,
                             QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                             QSplitter, QTabWidget, QTextBrowser, QToolBar,
                             QToolTip, QVBoxLayout, QWidget)

from . import cedict, claude_writer, engine, phonetics
from . import rulebook as rb

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
from .paths import CJK_FONTS, CONFIG_DIR, MACOS

CONFIG = str(CONFIG_DIR)
ENTER_KEY = "⌘Return" if MACOS else "Ctrl+Return"     # Qt's Ctrl is ⌘ on a Mac
SETTINGS = os.path.join(CONFIG, "settings.json")
TEXTFILE = os.path.join(CONFIG, "text.txt")
CJK = CJK_FONTS[0]          # replaced in main() by the first one this system has
CJK_CSS = ", ".join(f"'{f}'" for f in CJK_FONTS) + ", sans-serif"

SAMPLE = ("我吃了饭了。你去过北京吗？他把书放在桌子上了。\n"
          "她高兴地唱着歌呢。這是我昨天買的書。他跑得很快。我们明天去看电影吧！\n\n"
          "我很好，你呢？下雨了，我们别出去了。他是坐飞机来的。")


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_settings(d):
    os.makedirs(CONFIG, exist_ok=True)
    with open(SETTINGS, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1)


def esc(s):
    return html.escape(str(s))


# ====================================================================== work
class Job(QObject):
    """Runs fn(report, cancel) in a thread; report(kind, payload) -> signal."""
    signal = pyqtSignal(str, object)
    finished = pyqtSignal(object, str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            res = self.fn(lambda k, p=None: self.signal.emit(k, p), self._cancel.is_set)
            self.finished.emit(res, "")
        except engine.NotEnoughMemory as exc:
            self.finished.emit(None, str(exc))
        except Exception as exc:
            self.finished.emit(None, f"{exc}\n\n{traceback.format_exc()}")


def start_job(owner, fn, on_signal, on_done):
    th = QThread(owner)
    job = Job(fn)
    job.moveToThread(th)
    th.started.connect(job.run)
    job.signal.connect(on_signal)
    job.finished.connect(on_done)
    job.finished.connect(lambda *_: th.quit())
    th.finished.connect(th.deleteLater)
    owner._jobs = getattr(owner, "_jobs", []) + [(th, job)]
    th.start()
    return job


# ================================================================ painters
def label_lines(text, reading, show_py, show_bp):
    out = [text]
    if reading and show_py:
        out.append(phonetics.pinyin_marks(reading))
    if reading and show_bp:
        out.append(phonetics.bopomofo(reading))
    return out


class AlignmentView(QWidget):
    """Chinese order on top, English order below.  Hovering a symbol tile
    highlights it and the English block(s) it supplied; hovering an English
    block highlights it and the tile(s) behind it.  Sizes itself to its
    contents and sits in a scroll area, so nothing is cut off."""

    SLOT = 62

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.an = None
        self._layout = None
        self._hover = None          # ("tile", i) | ("box", j) | None
        self.setMouseTracking(True)

    def set_analysis(self, an):
        if an is not self.an:
            self._hover = None
            QToolTip.hideText()
        self.an = an
        self.relayout()

    def shown(self):
        """The item under the mouse."""
        return self._hover

    def links(self):
        return self._geom()[2] if self.an is not None and self.an.symbols else []

    def relayout(self):
        self._layout = None
        self._measure()
        self.update()

    def _avail_width(self):
        """Width to wrap at: the scroll area's viewport, else our own."""
        par = self.parentWidget()
        w = par.width() if par is not None else self.width()
        return max(int(w), self.SLOT + 40, 300)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self._layout is None or self._layout["W"] != self._avail_width():
            self._layout = None
            self._measure()

    def _syms(self):
        return [y for y in self.an.symbols if y.focus] if self.an else []

    def _chunks(self):
        an = self.an
        al = an.answer.get("alignment") if an and isinstance(an.answer, dict) else None
        return [c for c in (al or []) if isinstance(c, dict)]

    def _measure(self):
        """Lay everything out for the current width: tiles wrap onto new rows
        like words, English blocks wrap too, and a block wider than the page
        word-wraps inside itself."""
        from PyQt6.QtGui import QFontMetrics
        W = self._avail_width()
        S = self.SLOT
        syms = self._syms()
        n_sub = int(self.win.show_py) + int(self.win.show_bp)
        row_h = 16 + 48 + 16 * n_sub + 14 + 12     # category label, tile, readings, rule, gap
        per_row = max(1, (W - 40) // S)
        tiles = []
        for i in range(len(syms)):
            r, c = divmod(i, per_row)
            tiles.append(QRectF(20 + S * c + 4, 18 + 16 + row_h * r, S - 8, 48))
        n_rows = max(1, math.ceil(len(syms) / per_row))
        y = 18 + row_h * n_rows + 24                 # English starts here
        # measure with the widest face a block is drawn in (bold when lit,
        # italic when supplied), on this widget's own device, so text always fits
        from PyQt6.QtGui import QFontMetricsF
        bf = QFont("Sans", 11)
        bf.setBold(True)
        bf.setItalic(True)
        fm = QFontMetricsF(bf, self)
        maxw = W - 40
        boxes, x, line_h = [], 20, 0
        self._wrapped = set()
        for c in self._chunks():
            text = c.get("en", "")
            w = math.ceil(fm.horizontalAdvance(text)) + 28
            h = max(30, math.ceil(fm.height()) + 10)
            if w > maxw:                              # word-wrap inside the block
                br = fm.boundingRect(QRectF(0, 0, maxw - 28, 4000), int(Qt.TextFlag.TextWordWrap), text)
                w, h = maxw, math.ceil(br.height()) + 12
                self._wrapped.add(len(boxes))
            if x > 20 and x + w > W - 20:             # next line of blocks
                x, y = 20, y + line_h + 10
                line_h = 0
            boxes.append(QRectF(x, y, w, h))
            x += w + 10
            line_h = max(line_h, h)
        en_bottom = y + (line_h or 30)
        lit_h = 0
        lit_text = ""
        if self.an and isinstance(self.an.answer, dict) and self.an.answer.get("literal"):
            lit_text = "Literal, in Chinese order:  " + self.an.answer["literal"]
            fm10 = QFontMetrics(QFont("Sans", 10))
            lit_h = fm10.boundingRect(0, 0, W - 40, 4000, int(Qt.TextFlag.TextWordWrap), lit_text).height() + 10
        lit_rect = QRectF(20, en_bottom + 12, W - 40, lit_h)
        cap_rect = QRectF(20, lit_rect.bottom() + 6, W - 40, 60)
        self._layout = dict(W=W, tiles=tiles, boxes=boxes, chip_bottom=18 + row_h * n_rows,
                            lit_text=lit_text, lit_rect=lit_rect, cap_rect=cap_rect)
        h = int(cap_rect.bottom() + 10)
        self.setMinimumSize(self.SLOT + 40, h)
        return W, h

    def _geom(self):
        """Tile rects, English box rects, and the links between them
        (box index -> list of tile indices)."""
        if self._layout is None:
            self._measure()
        L = self._layout
        syms = self._syms()
        if L.get("links") is None:
            L["links"] = self._link(syms, self._chunks())
        return L["tiles"], L["boxes"], L["links"]

    def pairs(self):
        """[(i, j, pair)]: paired words (在…中, 任何…都) among the tiles."""
        if self._layout is None:
            self._measure()
        L = self._layout
        if L.get("pairs") is None:
            norm = (self.win.cedict or cedict.shared()).simplified
            L["pairs"] = rb.find_pairs([norm(y.text) for y in self._syms()])
        return L["pairs"]

    def partners(self, i):
        return [(b if a == i else a, p) for a, b, p in self.pairs() if i in (a, b)]

    def _link(self, syms, chunks):
        """Box index -> tile indices.  Each block's Chinese is found at its place
        in the sentence (the first occurrence not yet used, so a repeated word
        goes to the right block) and takes the tiles it covers.  Script (國/国),
        spaces and gaps (在…中) are allowed for."""
        import re as _re
        dic = self.win.cedict or cedict.shared()
        norm = dic.simplified
        text = norm(self.an.vec_text) if self.an is not None else ""
        lo = min((y.seg.start for y in syms), default=0)
        hi = max((y.seg.end for y in syms), default=0)
        used = []                                   # spans already taken
        links = []
        for c in chunks:
            src = (c.get("zh") or "").strip()
            hits = set()
            for part in _re.split(r"[\s…\.。，,、·]+", norm(src)):
                if not part:
                    continue
                k = text.find(part, lo)
                while 0 <= k < hi and any(a < k + len(part) and k < b for a, b in used):
                    k = text.find(part, k + 1)
                if 0 <= k < hi:
                    used.append((k, k + len(part)))
                    hits |= {i for i, y in enumerate(syms) if y.seg.start < k + len(part) and k < y.seg.end}
                else:                               # not found as written: match by shape
                    sh = [i for i, y in enumerate(syms) if norm(y.text) in part]
                    # 書 is inside 書店: when a longer tile also matches, it is the source
                    hits |= {i for i in sh if not any(syms[i].text != syms[j].text
                                                      and syms[i].text in syms[j].text for j in sh)}
            links.append(sorted(hits))
        # a block the room gave no source, whose English is the meaning of a
        # tile left without a block: that tile is its source
        linked = {i for h in links for i in h}
        stop = {"the", "and", "for", "with", "abbr", "also", "used", "one", "sth", "someone", "his", "her"}
        for j, c in enumerate(chunks):
            if links[j]:
                continue
            en = _re.findall(r"[a-z]{3,}", (c.get("en") or "").lower())
            for i, y in enumerate(syms):
                if i in linked or y.is_instruction:
                    continue
                words = {w for _p, s_ in y.seg.senses(8)
                         for w in _re.findall(r"[a-z]{3,}", _re.sub(r"\([^)]*\)", "", s_).lower())} - stop
                if any(e.startswith(w) or w.startswith(e) for e in en for w in words if len(e) > 3 or e == w):
                    links[j] = [i]
                    linked.add(i)
                    break
        return links

    def _lit(self):
        """(set of tile indices, set of box indices) highlighted by the hover."""
        if not self.shown() or self.an is None:
            return set(), set()
        _tiles, _boxes, links = self._geom()
        kind, k = self.shown()
        if kind == "tile":
            tiles = {k} | {o for o, _p in self.partners(k)}      # and its partner word
            return tiles, {j for j, hits in enumerate(links) if k in hits}
        tiles = set(links[k]) if k < len(links) else set()
        return tiles | {o for t in tiles for o, _p in self.partners(t)}, {k}

    def _hit(self, pos):
        if self.an is None or not self.an.symbols:
            return None
        tiles, boxes, _links = self._geom()
        for i, r in enumerate(tiles):
            if r.contains(pos):
                return ("tile", i), r
        for j, r in enumerate(boxes):
            if r.contains(pos):
                return ("box", j), r
        return None

    def mouseMoveEvent(self, ev):
        hit = self._hit(ev.position())
        hover = hit[0] if hit else None
        if hover == self._hover:
            return
        self._hover = hover
        self.update()
        if hover is None:
            QToolTip.hideText()
            return
        # the rulebook instructions for it, as a tooltip that goes when the
        # mouse leaves the tile or block
        html = self.win.align_tip_html(hover)
        r = hit[1].toRect()
        QToolTip.showText(ev.globalPosition().toPoint() + QPoint(14, 18), html, self, r, 600000)

    def leaveEvent(self, _ev):
        QToolTip.hideText()
        if self._hover is not None:
            self._hover = None
            self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), self.palette().base())
        text_col = self.palette().text().color()
        an = self.an
        if an is None or not an.symbols:
            p.setPen(text_col)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Select a sentence and enter the room.")
            return
        if self._layout is None:
            self._measure()
        L = self._layout
        chip_bottom = L["chip_bottom"]
        syms = self._syms()
        S = self.SLOT
        tiles, boxes, links = self._geom()
        lit_tiles, lit_boxes = self._lit()
        hl = self.palette().highlight().color()
        cur = self.shown()
        hover_col = (QColor(rb.colour(syms[cur[1]].label))
                     if cur and cur[0] == "tile" else hl)
        for i, (y, r) in enumerate(zip(syms, tiles)):
            x = r.center().x()
            col = QColor(rb.colour(y.label))
            on = i in lit_tiles
            if on:
                glow = QColor(col)
                glow.setAlpha(90)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(glow)
                p.drawRoundedRect(r.adjusted(-4, -4, 4, 4), 9, 9)
            p.setPen(QPen(col, 4 if on else 2))
            base = self.palette().base().color()
            lit = QColor.fromRgbF(*(0.3 * c1 + 0.7 * c2 for c1, c2 in
                                    zip(col.getRgbF()[:3], base.getRgbF()[:3])))
            p.setBrush(QBrush(lit if on else
                              col.lighter(175) if y.is_instruction else Qt.GlobalColor.transparent))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(text_col)
            f = QFont(CJK, 20 if len(y.text) <= 2 else max(10, 40 // len(y.text)))
            p.setFont(f)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, y.text)
            sub = label_lines("", y.reading(), self.win.show_py, self.win.show_bp)[1:]
            p.setFont(QFont(CJK, 8))
            fm = p.fontMetrics()
            for k, t in enumerate(sub):
                p.drawText(QRectF(x - S / 2, r.bottom() + 2 + 16 * k, S, 15),
                           Qt.AlignmentFlag.AlignCenter, fm.elidedText(t, Qt.TextElideMode.ElideRight, S - 2))
            cap = rb.tile_caption(y.label) if y.is_instruction else ""
            if cap:                                   # the card's rule, in brief
                f = QFont("Sans", 7)
                f.setItalic(True)
                p.setFont(f)
                fm = p.fontMetrics()
                p.setPen(col.darker(140))
                p.drawText(QRectF(x - S / 2, r.bottom() + 2 + 16 * len(sub), S, 14),
                           Qt.AlignmentFlag.AlignCenter, fm.elidedText(cap, Qt.TextElideMode.ElideRight, S - 2))
                p.setPen(text_col)
            if y.is_instruction:
                p.setFont(QFont("Sans", 7))
                fm = p.fontMetrics()
                p.setPen(col.darker(130))
                p.drawText(QRectF(x - S / 2, r.top() - 16, S, 14), Qt.AlignmentFlag.AlignCenter,
                           fm.elidedText(rb.category_of(y.label), Qt.TextElideMode.ElideRight, S - 2))
        W = self.width()
        p.setPen(text_col)
        if L["lit_text"]:
            p.setFont(QFont("Sans", 10))
            p.drawText(L["lit_rect"], int(Qt.TextFlag.TextWordWrap), L["lit_text"])
        chunks = self._chunks()
        if not chunks:
            p.setFont(QFont("Sans", 10))
            msg = ("The alignment appears when the room has answered." if an.scope == "sentence"
                   else "Alignment is drawn for single sentences: select one sentence.")
            p.drawText(QRectF(20, chip_bottom + 20, W - 40, 60), int(Qt.TextFlag.TextWordWrap), msg)
            return
        for j, (c, r, hits) in enumerate(zip(chunks, boxes, links)):
            supplied = not hits
            on = j in lit_boxes
            if on:
                fill = QColor(hover_col)
                fill.setAlpha(80)
                p.setBrush(fill)
                p.setPen(QPen(hover_col, 3, Qt.PenStyle.DashLine if supplied else Qt.PenStyle.SolidLine))
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor("#888") if supplied else text_col, 1,
                              Qt.PenStyle.DashLine if supplied else Qt.PenStyle.SolidLine))
            p.drawRoundedRect(r, 5, 5)
            f = QFont("Sans", 11)
            f.setItalic(supplied)
            f.setBold(on)
            p.setFont(f)
            p.setPen(text_col)
            flags = int(Qt.AlignmentFlag.AlignCenter)
            if j in getattr(self, "_wrapped", ()):
                flags |= int(Qt.TextFlag.TextWordWrap)
            p.drawText(r.adjusted(12, 0, -12, 0) if j in getattr(self, "_wrapped", ()) else r, flags,
                       c.get("en", ""))
        p.setFont(QFont("Sans", 9))
        p.setPen(QColor("#888"))
        p.drawText(L["cap_rect"], int(Qt.TextFlag.TextWordWrap),
                   "English order below.  Hover over a symbol to light up the English it supplied, or over "
                   "an English block to light up the symbols behind it; a tooltip gives the rulebook "
                   "instructions the room followed for it.  Dashed boxes are English words no symbol supplied "
                   "(articles, do-support, tense).")


class MatrixView(QWidget):
    """Heat map of a cosine matrix with hover values.  Margins are measured
    from the labels, and the widget sits in a scroll area."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.rows, self.cols, self.m, self.pairs = [], [], None, set()
        self.title = ""
        self.setMouseTracking(True)
        self._g = (110, 110, 30)

    def set_matrix(self, rows, cols, m, title, pairs=()):
        self.rows = [(self._short(n), c) for n, c in rows]
        self.cols = [(self._short(n), c) for n, c in cols]
        self.m, self.title = m, title
        self.pairs = set(pairs)
        self._fit()
        self.update()

    @staticmethod
    def _short(s, n=22):
        return s if len(s) <= n else s[:n - 1] + "…"

    def _fit(self):
        from PyQt6.QtGui import QFontMetrics
        fm = QFontMetrics(QFont(CJK, 11))
        left = max([fm.horizontalAdvance(n) for n, _ in self.rows] + [40]) + 16
        colw = max([fm.horizontalAdvance(n) for n, _ in self.cols] + [40])
        top = 50 + int(colw * 0.87) + 12          # two-line title + labels rotated 60°
        cell = 34
        self._g = (left, top, cell)
        w = left + cell * len(self.cols) + int(colw * 0.5) + 30
        h = top + cell * len(self.rows) + 50
        self.setMinimumSize(max(w, 300), max(h, 200))

    def _geom(self):
        return self._g

    @staticmethod
    def colour(v):
        v = max(-1.0, min(1.0, v))
        if v >= 0:
            t = v
            return QColor(int(255 - t * 255), int(255 - t * (255 - 121)), int(255 - t * (255 - 140)))
        t = -v
        return QColor(255, int(255 - t * (255 - 73)), int(255 - t * (255 - 91)))

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().base())
        text_col = self.palette().text().color()
        if self.m is None or not len(self.rows):
            p.setPen(text_col)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No matrix yet.")
            return
        left, top, cell = self._geom()
        p.setFont(QFont("Sans", 10, QFont.Weight.Bold))
        p.setPen(text_col)
        p.drawText(QRectF(10, 4, max(self.width() - 20, 280), 40),
                   int(Qt.AlignmentFlag.AlignLeft) | int(Qt.TextFlag.TextWordWrap), self.title)
        lab = QFont(CJK, 11)
        p.setFont(lab)
        for i, (name, col) in enumerate(self.rows):
            p.setPen(QColor(col))
            p.drawText(QRectF(4, top + i * cell, left - 10, cell),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, name)
        for j, (name, col) in enumerate(self.cols):
            p.save()
            p.translate(left + j * cell + cell / 2, top - 6)
            p.rotate(-60)
            p.setPen(QColor(col))
            p.drawText(QRectF(0, -cell / 2, 400, cell), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            p.restore()
        for i in range(len(self.rows)):
            for j in range(len(self.cols)):
                v = float(self.m[i, j])
                r = QRectF(left + j * cell, top + i * cell, cell - 1, cell - 1)
                p.fillRect(r, self.colour(v))
                if (i, j) in self.pairs:
                    p.setPen(QPen(QColor("#222"), 2))
                    p.drawRect(r.adjusted(1, 1, -1, -1))
                p.setFont(QFont("Sans", 7))
                p.setPen(QColor("#fff") if v > 0.6 else QColor("#333"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"{v:.2f}")
        y = top + len(self.rows) * cell + 14
        for k in range(11):
            p.fillRect(QRectF(left + k * 22, y, 22, 10), self.colour(-1 + k * 0.2))
        p.setPen(text_col)
        p.setFont(QFont("Sans", 8))
        p.drawText(QRectF(left, y + 12, 260, 14), Qt.AlignmentFlag.AlignLeft,
                   "−1        cosine (centred)        +1")

    def mouseMoveEvent(self, ev):
        if self.m is None:
            return
        left, top, cell = self._geom()
        j = int((ev.position().x() - left) // cell)
        i = int((ev.position().y() - top) // cell)
        if 0 <= i < len(self.rows) and 0 <= j < len(self.cols):
            QToolTip.showText(ev.globalPosition().toPoint(),
                              f"{self.rows[i][0]} × {self.cols[j][0]}:  {self.m[i, j]:.3f}", self)
        else:
            QToolTip.hideText()


class MapView(QWidget):
    """A UMAP map: labelled reference points, the selection's symbols placed
    among them, and membership-weighted edges to the chosen symbol's
    neighbours."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.space = None
        self.points = []      # [(xy, text, label, Symbol)]
        self.focus = None     # index into points
        self.which = "context"
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self._drag = None
        self.setMouseTracking(True)
        self.setMinimumSize(300, 300)

    def set_data(self, space, points, which):
        self.space, self.points, self.which = space, points, which
        self.focus = None
        for k, pt in enumerate(points):
            if pt[3] is not None and pt[3].is_instruction:
                self.focus = k
                break
        self.update()

    def _bounds(self):
        xy = self.space.xy
        x0, y0 = xy.min(axis=0)
        x1, y1 = xy.max(axis=0)
        return x0, y0, max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)

    def to_screen(self, x, y):
        x0, y0, w, h = self._bounds()
        m = 30
        s = min((self.width() - 2 * m) / w, (self.height() - 2 * m) / h) * self.zoom
        cx = self.width() / 2 + self.pan.x()
        cy = self.height() / 2 + self.pan.y()
        return QPointF(cx + (x - x0 - w / 2) * s, cy + (y - y0 - h / 2) * s)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), self.palette().base())
        if self.space is None or self.space.xy is None:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Open the room to draw its maps.")
            return
        sp = self.space
        small = QFont(CJK, 8)
        show_lab = self.zoom >= 1.6
        for i, (x, y) in enumerate(sp.xy):
            col = QColor(rb.colour(sp.labels[i]))
            col.setAlpha(150)
            q = self.to_screen(x, y)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            r = 3.2 if rb.family(sp.labels[i]) == "particle" else 2.2
            p.drawEllipse(q, r, r)
            if show_lab or rb.family(sp.labels[i]) == "particle" and self.zoom >= 1.0 and self.which == "lexicon":
                p.setPen(col.darker(150))
                p.setFont(small)
                p.drawText(q + QPointF(4, -3), sp.forms[i])
        # neighbour edges for the focused symbol
        if self.focus is not None and self.focus < len(self.points):
            xy, text, label, sym = self.points[self.focus]
            nbrs = (sym.ctx_nbrs if self.which == "context" else sym.static_nbrs) if sym else []
            a = self.to_screen(*xy)
            for idx, cos, w in nbrs:
                b = self.to_screen(*sp.xy[idx])
                col = QColor(rb.colour(sp.labels[idx]))
                col.setAlpha(int(60 + 180 * w))
                p.setPen(QPen(col, 0.6 + 3.2 * w))
                p.drawLine(a, b)
                p.setFont(QFont(CJK, 9))
                p.setPen(col.darker(140))
                p.drawText(b + QPointF(4, -4), sp.forms[idx])
        big = QFont(CJK, 15, QFont.Weight.Bold)
        for k, (xy, text, label, sym) in enumerate(self.points):
            q = self.to_screen(*xy)
            col = QColor(rb.colour(label))
            p.setPen(QPen(QColor("#111"), 2 if k == self.focus else 1))
            p.setBrush(col)
            p.drawEllipse(q, 7 if k == self.focus else 5, 7 if k == self.focus else 5)
            p.setFont(big)
            p.setPen(col.darker(160))
            p.drawText(q + QPointF(8, 6), text)

    def zoom_by(self, f, about=None):
        """Zoom the points by f about a screen point (default: the middle),
        keeping that point where it is."""
        new = max(0.5, min(40.0, self.zoom * f))
        f = new / self.zoom
        c = QPointF(self.width() / 2, self.height() / 2)
        a = about if about is not None else c
        # the data point under `a` stays under `a`
        self.pan = (a - c) - (a - c - self.pan) * f
        self.zoom = new
        self.update()

    def reset_view(self):
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.update()

    def wheelEvent(self, ev):
        self.zoom_by(1.15 if ev.angleDelta().y() > 0 else 1 / 1.15, ev.position())

    def mousePressEvent(self, ev):
        pos = ev.position()
        for k, (xy, *_rest) in enumerate(self.points):
            q = self.to_screen(*xy)
            if (q - pos).manhattanLength() < 14:
                self.focus = k
                self.win.map_focus_changed(k)
                self.update()
                return
        self._drag = pos

    def mouseMoveEvent(self, ev):
        if self._drag is not None:
            self.pan += ev.position() - self._drag
            self._drag = ev.position()
            self.update()
            return
        if self.space is None or self.space.xy is None:
            return
        pos = ev.position()
        best, bd = None, 9.0
        for i, (x, y) in enumerate(self.space.xy):
            d = (self.to_screen(x, y) - pos).manhattanLength()
            if d < bd:
                best, bd = i, d
        if best is not None:
            sp = self.space
            note = sp.notes[best][:80]
            QToolTip.showText(ev.globalPosition().toPoint(),
                              f"{sp.forms[best]}  [{sp.labels[best]}]\n{note}", self)

    def mouseReleaseEvent(self, _ev):
        self._drag = None


class LegendView(QWidget):
    """The colour key for the maps: one row per kind of symbol."""

    ROW = 16

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(self.ROW * len(rb.CATEGORIES) + 8)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(QFont("Sans", 9))
        y = 4
        for _cat, info in rb.CATEGORIES.items():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(info[2]))
            p.drawEllipse(QPointF(10, y + self.ROW / 2), 5, 5)
            p.setPen(self.palette().text().color())
            p.drawText(QRectF(22, y, self.width() - 24, self.ROW),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), info[0])
            y += self.ROW


# ================================================================== window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Searle: a Chinese Room")
        icon = os.path.join(ROOT, "icons", "searle.png")
        if os.path.exists(icon):
            self.setWindowIcon(QIcon(icon))
        self.settings = load_settings()
        self.show_py = bool(self.settings.get("pinyin", False))
        self.show_bp = bool(self.settings.get("bopomofo", False))
        self.cedict = None
        self.engine = None
        self.room = None
        self.an = None
        self.job = None

        tb = QToolBar("Room")
        tb.setMovable(False)
        self.addToolBar(tb)
        self.model_box = QComboBox()
        self.model_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_box.setMinimumContentsLength(30)
        self.model_box.activated.connect(
            lambda i: self.show_no_model() if self.model_box.itemData(i) is None else None)
        tb.addWidget(QLabel(" Model: "))
        tb.addWidget(self.model_box)
        self.writer_box = QComboBox()
        self.writer_box.addItem("Tiny Aya (local)", "aya")
        for m, label in claude_writer.MODELS:
            self.writer_box.addItem(label, "claude:" + m)
        self.writer_box.setToolTip(
            "Who writes the English once the room has identified the instructions.\n"
            "Tiny Aya always reads the symbols (vectors, cosine matrices, UMAP maps).\n"
            "Tiny Aya (local): slow on a small machine, private.\n"
            "Claude: fast, through Searle's own Claude container (claude-searle-docker);\n"
            "the selection and the room's cards are sent to Anthropic.")
        i = self.writer_box.findData(self.settings.get("writer", "aya"))
        self.writer_box.setCurrentIndex(max(0, i))
        self.writer_box.currentIndexChanged.connect(self.writer_changed)
        tb.addWidget(QLabel(" Writer: "))
        tb.addWidget(self.writer_box)
        self.signin_lbl = QLabel()
        self.signin_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.signin_lbl.linkActivated.connect(lambda _u: self.sign_in())
        tb.addWidget(self.signin_lbl)
        tb.addSeparator()
        self.open_act = QAction("Open the room", self)
        self.open_act.triggered.connect(self.open_room)
        tb.addAction(self.open_act)
        tb.addSeparator()
        self.enter_act = QAction("Enter the room ▶", self)
        self.enter_act.setShortcut(QKeySequence("Ctrl+Return"))
        self.enter_act.setToolTip(f"Analyse the selection ({ENTER_KEY}).  No selection: the sentence at the cursor.")
        self.enter_act.triggered.connect(self.enter)
        tb.addAction(self.enter_act)
        self.stop_act = QAction("Stop", self)
        self.stop_act.setEnabled(False)
        self.stop_act.triggered.connect(self.stop)
        tb.addAction(self.stop_act)
        tb.addSeparator()
        self.py_act = QAction("Pinyin", self, checkable=True)
        self.py_act.setChecked(self.show_py)
        self.py_act.toggled.connect(self.toggle_py)
        self.bp_act = QAction("Bopomofo", self, checkable=True)
        self.bp_act.setChecked(self.show_bp)
        self.bp_act.toggled.connect(self.toggle_bp)
        tb.addAction(self.py_act)
        tb.addAction(self.bp_act)
        tb.addSeparator()
        about = QAction("About", self)
        about.triggered.connect(self.about)
        tb.addAction(about)

        self.edit = QPlainTextEdit()
        f = QFont(CJK, int(self.settings.get("font", 18)))
        self.edit.setFont(f)
        self.edit.setPlaceholderText("Paste Chinese here (simplified or traditional), select a word, "
                                     f"sentence or paragraph, then press {ENTER_KEY}.")
        try:
            with open(TEXTFILE, encoding="utf-8") as fh:
                self.edit.setPlainText(fh.read())
        except OSError:
            self.edit.setPlainText(SAMPLE)
        self._save_timer = QTimer(self, singleShot=True, interval=800)
        self._save_timer.timeout.connect(self.save_text)
        self.edit.textChanged.connect(self._save_timer.start)

        self.tabs = QTabWidget()
        self.room_view = QTextBrowser()
        self.room_view.setOpenLinks(False)
        self.room_view.anchorClicked.connect(self.trace_link)
        self.tabs.addTab(self.room_view, "Room")
        self.trace = QTextBrowser()
        self.trace.setOpenLinks(False)
        self.trace.anchorClicked.connect(self.trace_link)
        self.tabs.addTab(self.trace, "Evidence")
        self.align = AlignmentView(self)
        sa = QScrollArea()
        sa.setWidget(self.align)
        sa.setWidgetResizable(True)
        self.tabs.addTab(sa, "Alignment")
        mw = QWidget()
        ml = QVBoxLayout(mw)
        self.matrix_choice = QComboBox()
        self.matrix_choice.addItems(["Symbol × symbol (contextual): what binds to what",
                                     "Chinese × English (cross-lingual): why this English"])
        self.matrix_choice.currentIndexChanged.connect(self.show_matrix)
        ml.addWidget(self.matrix_choice)
        self.matrix = MatrixView(self)
        msa = QScrollArea()
        msa.setWidget(self.matrix)
        msa.setWidgetResizable(True)
        ml.addWidget(msa, 1)
        self.tabs.addTab(mw, "Cosine")
        nw = QWidget()
        nl = QHBoxLayout(nw)
        side = QVBoxLayout()
        self.map_choice = QComboBox()
        self.map_choice.addItems(["Context map (symbols in worked examples)",
                                  "Lexicon map (symbols on their own)"])
        self.map_choice.currentIndexChanged.connect(self.show_map)
        side.addWidget(self.map_choice)
        self.map_list = QListWidget()
        self.map_list.setFont(QFont(CJK, 12))
        self.map_list.currentRowChanged.connect(self.map_pick)
        side.addWidget(self.map_list, 1)
        legend_box = QGroupBox("Kinds of symbol")
        lb = QVBoxLayout(legend_box)
        lb.setContentsMargins(6, 4, 6, 4)
        lb.addWidget(LegendView())
        side.addWidget(legend_box)
        sw = QWidget()
        sw.setLayout(side)
        sw.setMaximumWidth(300)
        nl.addWidget(sw)
        self.map = MapView(self)
        mcol = QVBoxLayout()
        zrow = QHBoxLayout()
        for text, tip, fn in (("−", "Zoom out", lambda: self.map.zoom_by(1 / 1.4)),
                              ("+", "Zoom in", lambda: self.map.zoom_by(1.4)),
                              ("Fit", "Show all the points again", self.map.reset_view)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFixedWidth(44 if text != "Fit" else 52)
            b.clicked.connect(fn)
            zrow.addWidget(b)
        zrow.addStretch(1)
        mcol.addLayout(zrow)
        mcol.addWidget(self.map, 1)
        hint = QLabel("− / + or the wheel: zoom · drag: pan · click a big point (or pick it in the "
                      "list) to see its neighbours; line width = UMAP membership strength.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #777; font-size: 9pt")
        mcol.addWidget(hint)
        mw2 = QWidget()
        mw2.setLayout(mcol)
        nl.addWidget(mw2, 1)
        self.tabs.addTab(nw, "Neighbourhoods")
        self.rulebook_view = QTextBrowser()
        self.tabs.addTab(self.rulebook_view, "Rulebook")

        split = QSplitter()
        split.addWidget(self.edit)
        split.addWidget(self.tabs)
        split.setSizes([520, 760])
        self.setCentralWidget(split)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.mem_label = QLabel()
        self.statusBar().addPermanentWidget(self.mem_label)
        self._mem_timer = QTimer(self, interval=4000)
        self._mem_timer.timeout.connect(self.update_mem)
        self._mem_timer.start()
        self.update_mem()
        self.fill_models()
        self.update_signin()
        self.render_rulebook()
        self.room_view.setHtml(self.welcome_html())
        self.resize(1400, 860)
        QTimer.singleShot(50, self.load_dictionary)

    # ------------------------------------------------------------ setup
    def load_dictionary(self):
        self.statusBar().showMessage("Loading CC-CEDICT…")
        QApplication.processEvents()
        self.cedict = cedict.shared()
        self.statusBar().showMessage(f"Dictionary ready: {len(self.cedict.words):,} forms.  "
                                     "Open the room to load a model.", 8000)

    def update_mem(self):
        mb = engine.mem_available_mb()
        state = f"model: {self.engine.name}" if self.engine else "no model loaded"
        self.mem_label.setText(f"  free memory {mb/1024:.1f} GB · {state}  ")

    def fill_models(self):
        self.model_box.clear()
        want = self.settings.get("model")
        files = engine.model_files()
        from .room import room_built
        built = []
        for path, name, mb in files:
            ok, need, have = engine.memory_check(path)
            mark = "✓ fits" if ok else "✗ needs %.1f GB free" % (need / 1024)
            rb_ = room_built(path)
            built.append(ok and rb_)
            short = name.split(" (")[0] + (" " + name.split("[")[-1].rstrip("]") if "[" in name else "")
            flag = ("" if ok else "✗ ") + ("" if rb_ else "(not built) ")
            self.model_box.addItem(f"{flag}{short}", path)
            self.model_box.setItemData(
                self.model_box.count() - 1,
                f"{name}\nfile {mb/1024:.1f} GB · {mark}\n"
                + ("room built" if rb_ else "room not built yet: opening it builds it (slow)"),
                Qt.ItemDataRole.ToolTipRole)
        idx = next((i for i, (p, *_r) in enumerate(files) if p == want), -1)
        if idx < 0:
            idx = next((i for i, b in enumerate(built) if b), -1)
        if idx < 0:
            d = engine.default_model()
            idx = next((i for i, (p, *_r) in enumerate(files) if p == d), 0)
        if files:
            self.model_box.setCurrentIndex(idx)
        else:
            self.model_box.addItem("No model: how to get one…", None)
            self.model_box.setItemData(0, engine.no_model_text(), Qt.ItemDataRole.ToolTipRole)
            self.statusBar().showMessage("No model in models/: Searle works as a dictionary.  "
                                         "Open the room to see how to get one.", 15000)

    def show_no_model(self):
        """Where to get Tiny Aya; Searle does not ship it."""
        import html
        url = engine.MODEL_PAGE
        text = html.escape(engine.no_model_text("\0")).replace("\n", "<br>").replace(
            "models/", f"<code>{html.escape(engine.MODELS_DIR)}</code>")
        text = text.replace("\0", f'<a href="{url}">{url}</a>')
        box = QMessageBox(self)
        box.setWindowTitle("No model")
        box.setIcon(QMessageBox.Icon.Information)
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(f"<p>{text}</p><p>The file to download is <code>{engine.MODEL_FILE}</code>.</p>")
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        again = box.addButton("Check again", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is again:
            self.fill_models()
            if self.model_box.currentData():
                self.statusBar().showMessage("Model found.  Open the room to load it.", 8000)

    def busy(self, on, msg=""):
        self.stop_act.setEnabled(on)
        self.enter_act.setEnabled(not on)
        self.open_act.setEnabled(not on)
        self.model_box.setEnabled(not on)
        self.writer_box.setEnabled(not on)
        if msg:
            self.statusBar().showMessage(msg)

    # ------------------------------------------------------------ model
    def open_room(self):
        path = self.model_box.currentData()
        if not path:
            self.show_no_model()
            return
        from .room import room_built
        if not room_built(path):
            r = QMessageBox.question(
                self, "Build the room?",
                f"The room has not been built for {os.path.basename(path)} yet.  Building embeds the "
                "lexicon and the worked examples with this model and fits the UMAP maps.  On this "
                "machine that takes roughly 15 minutes for Tiny Aya. "
                "It uses 2 CPU threads, so the desktop stays usable, and progress is saved if you stop.\n\n"
                "Build it now?")
            if r != QMessageBox.StandardButton.Yes:
                return
        ok, need, have = engine.memory_check(path)
        if not ok:
            QMessageBox.warning(self, "Not enough memory",
                                f"{os.path.basename(path)} needs about {need/1024:.1f} GB free and only "
                                f"{have/1024:.1f} GB is available.\n\nClose other programs, or pick a "
                                "smaller model.  Searle will not load a model that could freeze the machine.")
            self.fill_models()
            return
        if self.room is not None and self.room.writer is not None:
            threading.Thread(target=self.room.writer.close, daemon=True).start()
        if self.engine is not None:
            self.engine.close()
            self.engine = self.room = None
        self.settings["model"] = path
        save_settings(self.settings)
        if self.cedict is None:
            self.load_dictionary()
        self.busy(True, f"Loading {os.path.basename(path)}…")
        self.progress.setRange(0, 0)
        self.progress.show()

        def work(report, cancel):
            from .room import Room
            eng = engine.Engine(path)
            report("loaded", eng)
            room = Room(eng, self.cedict)
            state = room.load_or_build(lambda n, t, m: report("build", (n, t, m)), cancel)
            return room, state

        self.job = start_job(self, work, self.on_open_signal, self.on_opened)

    def on_open_signal(self, kind, payload):
        if kind == "loaded":
            self.engine = payload
            self.update_mem()
            self.statusBar().showMessage("Model loaded.  Building or loading the room's maps…")
        elif kind == "build":
            n, t, m = payload
            if n >= t:      # model work done: the map fitting has no steps to count
                self.progress.setRange(0, 0)
            else:
                self.progress.setRange(0, t)
                self.progress.setValue(n)
            self.statusBar().showMessage(f"Building the room (first time for this model): {m}")

    def on_opened(self, result, err):
        self.progress.hide()
        self.busy(False)
        self.job = None
        if err:
            if self.engine:
                self.engine.close()
            self.engine = None
            QMessageBox.critical(self, "Could not open the room", err[:2000])
            self.update_mem()
            return
        room, state = result
        if state == "cancelled":
            self.statusBar().showMessage("Building stopped; progress is saved and resumes next time.")
            return
        self.room = room
        self.apply_writer()
        self.update_mem()
        self.render_rulebook()
        st = room.stats
        self.statusBar().showMessage(
            f"Room open ({state}): {st.get('lexicon_items')} lexicon symbols, "
            f"{st.get('context_tokens')} labelled symbols in worked examples.", 10000)
        self.show_map()

    # ------------------------------------------------------------ writer
    def writer_changed(self, _i=None):
        self.settings["writer"] = self.writer_box.currentData()
        save_settings(self.settings)
        self.apply_writer()
        self.update_signin()

    def apply_writer(self, warm=True):
        if self.room is None:
            return
        d = self.writer_box.currentData() or "aya"
        old = self.room.writer
        if d.startswith("claude:"):
            model = d.split(":", 1)[1]
            if isinstance(old, claude_writer.ClaudeWriter) and old.model == model:
                return
            self.room.writer = claude_writer.ClaudeWriter(model)
        else:
            self.room.writer = None
        if old is not None:
            threading.Thread(target=old.close, daemon=True).start()
        w = self.room.writer
        if warm and w is not None and not claude_writer.unavailable() \
                and claude_writer.signin_state()[0] != "none":
            # start Claude's container now, so the first sentence doesn't wait for it
            self.statusBar().showMessage("Starting Claude's container in the background…", 8000)
            threading.Thread(target=self._warm, args=(w,), daemon=True).start()

    @staticmethod
    def _warm(w):
        try:
            w.warm()
        except Exception:
            pass                    # the first request reports any problem

    def update_signin(self):
        d = self.writer_box.currentData() or "aya"
        if not d.startswith("claude:"):
            self.signin_lbl.setText("")
            return
        why = claude_writer.unavailable()
        if why:
            self.signin_lbl.setText(" <span style='color:#c62828'>Claude not set up</span> ")
            self.signin_lbl.setToolTip(why)
            return
        state, text = claude_writer.signin_state()
        if state in ("ok", "renews"):
            self.signin_lbl.setText(f" <span style='color:#2e7d32'>●</span> ")
        else:
            self.signin_lbl.setText(" <span style='color:#c62828'>●</span> <a href='signin'>Sign in…</a> ")
        self.signin_lbl.setToolTip(text)

    def sign_in(self):
        from .signin import SigninDialog
        SigninDialog(self).exec()
        self.update_signin()
        # a container started before this sign-in still holds the old one
        if self.room is not None and self.room.writer is not None:
            w, self.room.writer = self.room.writer, None
            threading.Thread(target=w.close, daemon=True).start()
            self.apply_writer()

    def stop(self):
        if self.job:
            self.job.cancel()
            w = getattr(self.room, "writer", None)
            if w is not None:
                threading.Thread(target=w.stop, daemon=True).start()
            self.statusBar().showMessage("Stopping after the current step…")

    # ------------------------------------------------------------ analysis
    def selection_span(self):
        c = self.edit.textCursor()
        text = self.edit.toPlainText()
        if c.hasSelection():
            return text, c.selectionStart(), c.selectionEnd()
        pos = c.position()
        for s, e in cedict.split_sentences(text):
            if s <= pos <= e:
                return text, s, e
        return text, 0, 0

    def enter(self):
        if self.cedict is None:
            self.load_dictionary()
        text, a, b = self.selection_span()
        if b <= a:
            self.statusBar().showMessage("Select some Chinese first.", 5000)
            return
        if self.room is None:
            # dictionary-only visit: lexical stage without a model
            from .analysis import Analysis

            class _R:
                pass
            r = _R()
            r.cedict = self.cedict
            r.engine = type("E", (), {"name": "(no model: dictionary only)"})()
            self.an = Analysis.start(r, text, a, b)
            for y in self.an.symbols:
                y.label = rb.cards_for(y.text)[0].label if rb.cards_for(y.text) else ""
            self.render_trace()
            self.statusBar().showMessage("Dictionary only.  Open the room to get the evidence and the English.", 8000)
            return
        self.apply_writer()
        if self.room.writer is not None:
            why = claude_writer.unavailable()
            if why:
                QMessageBox.warning(self, "Claude is not set up", why)
                return
            if claude_writer.signin_state()[0] == "none":
                self.sign_in()
                if claude_writer.signin_state()[0] == "none":
                    return
        self.busy(True, "In the room…")
        self.progress.setRange(0, 0)
        self.progress.show()
        room = self.room

        def work(report, cancel):
            return room.analyse(text, a, b, emit=lambda st, an: report(st, an), cancel=cancel)

        self.job = start_job(self, work, self.on_stage, self.on_done)

    def on_stage(self, stage, an):
        self.an = an
        if stage == "stream":
            n = len(an.stream_text)
            self.statusBar().showMessage(f"{an.writer or 'The room'} is writing the answer… {n} characters")
            import time as _t
            if _t.time() - getattr(self, "_last_stream_render", 0) > 1.5:
                self._last_stream_render = _t.time()
                self.render_room(streaming=True)
            return
        if stage == "instructions":
            w = getattr(self.room, "writer", None)
            if w is not None:
                self.statusBar().showMessage(
                    f"Instructions identified.  {w.name} is writing the English (the first time, "
                    "Searle's Claude container is built first: about 5 minutes)…")
            else:
                self.statusBar().showMessage("Instructions identified.  Tiny Aya is now writing the English…")
            self.show_matrix()
            self.show_map()
        self.render_trace()

    def on_done(self, an, err):
        self.progress.hide()
        self.busy(False)
        self.job = None
        if err:
            QMessageBox.critical(self, "The room failed", err[:2000])
            return
        if an is not None and an.error and claude_writer.needs_signin(an.error):
            self.update_signin()
        if an is not None:
            self.an = an
        self.render_trace()
        self.align.set_analysis(self.an)
        self.show_matrix()
        self.show_map()
        tm = " · ".join(f"{k} {v:.0f} s" for k, v in self.an.timings.items()) if self.an else ""
        self.statusBar().showMessage(f"Done.  {tm}", 15000)

    # ------------------------------------------------------------ views
    def toggle_py(self, on):
        self.show_py = on
        self.settings["pinyin"] = on
        save_settings(self.settings)
        self.refresh_views()

    def toggle_bp(self, on):
        self.show_bp = on
        self.settings["bopomofo"] = on
        save_settings(self.settings)
        self.refresh_views()

    def refresh_views(self):
        if self.an:
            self.render_trace()
            self.show_matrix()
        self.align.relayout()
        self.render_rulebook()

    def sym_label(self, y):
        parts = [y.text]
        r = y.reading()
        if r and self.show_py:
            parts.append(phonetics.pinyin_marks(r))
        if r and self.show_bp:
            parts.append(phonetics.bopomofo(r))
        return " ".join(parts)

    def show_matrix(self):
        an = self.an
        if an is None or an.sim is None:
            self.matrix.set_matrix([], [], None, "")
            return
        syms = an.symbols
        rows = [(self.sym_label(y), rb.colour(y.label)) for y in syms]
        if self.matrix_choice.currentIndex() == 0:
            self.matrix.set_matrix(rows, rows, an.sim,
                                   "Contextual cosine between the symbols of the selection "
                                   "(centred on the worked examples)")
        else:
            if an.cross is None:
                self.matrix.set_matrix([], [], None, "")
                return
            cols = [(c["en"], "#333333") for c in an.english_chunks]
            pairs = []
            for j, c in enumerate(an.english_chunks):
                for i, y in enumerate(syms):
                    if c.get("zh") and y.text in c["zh"]:
                        pairs.append((i, j))
            self.matrix.set_matrix(rows, cols, an.cross,
                                   "Chinese symbol × English chunk, each language centred on its own "
                                   "mean (boxed = the room's alignment)", pairs)

    def show_map(self):
        if self.room is None:
            return
        which = "context" if self.map_choice.currentIndex() == 0 else "lexicon"
        space = self.room.context if which == "context" else self.room.lexicon
        pts = []
        self.map_list.blockSignals(True)
        self.map_list.clear()
        if self.an is not None:
            for y in self.an.symbols:
                xy = y.ctx_xy if which == "context" else y.lex_xy
                if xy is None:
                    continue
                pts.append((xy, y.text, y.label, y))
                it = QListWidgetItem(f"{y.text}   {y.label}")
                it.setForeground(QColor(rb.colour(y.label)))
                self.map_list.addItem(it)
        self.map_list.blockSignals(False)
        self.map.set_data(space, pts, which)
        if self.map.focus is not None:
            self.map_list.setCurrentRow(self.map.focus)

    def map_pick(self, row):
        if row >= 0:
            self.map.focus = row
            self.map.update()

    def map_focus_changed(self, k):
        self.map_list.blockSignals(True)
        self.map_list.setCurrentRow(k)
        self.map_list.blockSignals(False)

    def trace_link(self, url):
        s = url.toString()
        if s.startswith("map:"):
            k = int(s[4:])
            self.tabs.setCurrentIndex(4)
            self.map_list.setCurrentRow(k)

    def save_text(self):
        os.makedirs(CONFIG, exist_ok=True)
        with open(TEXTFILE, "w", encoding="utf-8") as fh:
            fh.write(self.edit.toPlainText())

    def closeEvent(self, ev):
        self.save_text()
        if self.job:
            self.job.cancel()
        if self.room is not None and self.room.writer is not None:
            self.room.writer.close()        # ends Searle's Claude container
        super().closeEvent(ev)

    # ------------------------------------------------------------ html
    CSS = """
    <style>
    body { font-family: 'Noto Sans', sans-serif; font-size: 11pt; }
    h2 { font-size: 13pt; margin: 14px 0 4px 0; border-bottom: 1px solid #ccc; }
    .zh { font-family: {CJK_CSS}; font-size: 16pt; }
    .zhs { font-family: {CJK_CSS}; }
    .tr { font-size: 15pt; font-weight: bold; }
    .muted { color: #777; }
    .card { margin: 6px 0 10px 0; }
    td { padding: 2px 6px; vertical-align: top; }
    </style>""".replace("{CJK_CSS}", CJK_CSS)

    TIP_CSS = """
    <style>
    .zh { font-family: {CJK_CSS}; font-size: 15pt; }
    .zhs { font-family: {CJK_CSS}; }
    .tr { font-size: 13pt; font-weight: bold; }
    .muted { color: #666; }
    </style>""".replace("{CJK_CSS}", CJK_CSS)

    def welcome_html(self):
        return self.CSS + """
        <h2>Searle: a Chinese Room</h2>
        <p>John Searle (1932–2025) imagined a person with no Chinese, alone in a room with a rulebook,
        who answers Chinese messages by following rules about the shapes of the symbols.</p>
        <p>Paste Chinese on the left, select a word, a sentence or a paragraph, and press
        <b>Enter the room</b> (""" + ENTER_KEY + """).  The room tells you three things:</p>
        <ol><li>what you selected,</li><li>the rules it applied,</li><li>the translation.</li></ol>
        <p class="muted">Why it chose those rules (the cosine similarities and UMAP neighbourhoods
        behind each one) is in the <b>Evidence</b>, <b>Cosine</b> and <b>Neighbourhoods</b> tabs.
        First <b>Open the room</b> to load a model; without one you get the dictionary only.</p>"""

    def tile_gloss(self, y):
        """What this tile means here: the English the room gave it, or what the
        instruction does, or (before the room has answered) its first sense."""
        import re as _re
        an = self.an
        ans = an.answer if an is not None and isinstance(an.answer, dict) else {}
        en = []
        for c in ans.get("alignment") or []:
            if isinstance(c, dict) and c.get("zh") and c.get("en"):
                zh = c["zh"].strip()
                if zh == y.text or (y.text in zh and len(zh) <= len(y.text) + 2):
                    en.append(c["en"].strip())
        if an is not None and an.scope == "word" and ans.get("english") and y.focus:
            en = [ans["english"]]
        cap = rb.tile_caption(y.label) if y.is_instruction else ""
        if cap and en:
            return f"{cap}: {' '.join(en)}"
        if cap:
            return cap
        if en:
            return " ".join(en)
        senses = y.seg.senses(1)
        if senses:
            g = _re.sub(r"\([^)]*\)", "", senses[0][1]).split(";")[0].strip()
            return (g[:16] + "…") if len(g) > 17 else g
        return ""

    # What each punctuation mark does to the sentence's shape (shown on its tile).
    PUNCT_GLOSS = {
        "，": "pause / clause break", ",": "pause / clause break",
        "、": "list comma", "。": "end of sentence", ".": "end of sentence",
        "？": "end: question", "?": "end: question", "！": "end: exclamation", "!": "end: exclamation",
        "；": "clause break (strong)", ";": "clause break (strong)",
        "：": "introduces what follows", ":": "introduces what follows",
        "“": "quote opens", "”": "quote closes", "‘": "quote opens", "’": "quote closes",
        "「": "quote opens", "」": "quote closes", "『": "quote opens", "』": "quote closes",
        "（": "aside opens", "）": "aside closes", "(": "aside opens", ")": "aside closes",
        "《": "title opens", "》": "title closes", "〈": "title opens", "〉": "title closes",
        "…": "trails off", "—": "dash: break or 'that is'", "～": "range / drawn out", "·": "name dot",
    }

    def punct_gloss(self, text):
        if set(text) <= set("…"):
            return "trails off"
        if set(text) <= set("—"):
            return "dash: break or 'that is'"
        gl = [self.PUNCT_GLOSS.get(ch, "") for ch in text]
        gl = [g for i, g in enumerate(gl) if g and g not in gl[:i]]
        return " + ".join(gl)

    def tiles(self, syms):
        """The selected symbols with the punctuation between them, in text order:
        [("sym", Symbol) | ("punct", text)]."""
        an = self.an
        if an is None or not syms:
            return [("sym", y) for y in syms]
        vt = an.vec_text
        lo = max(0, an.sel_start - an.vec_offset)
        hi = min(len(vt), an.sel_end - an.vec_offset)
        covered = set()
        for y in an.symbols:
            covered.update(range(y.seg.start, y.seg.end))
        items, i = [], lo
        while i < hi:
            if i in covered or vt[i].isspace() or vt[i] not in cedict.PUNCT:
                i += 1
                continue
            j = i
            while j < hi and vt[j] in cedict.PUNCT and not vt[j].isspace() and j not in covered:
                j += 1
            items.append((i, ("punct", vt[i:j])))
            i = j
        items += [(y.seg.start, ("sym", y)) for y in syms]
        items.sort(key=lambda t: t[0])
        return [it for _p, it in items]

    def chips(self, syms):
        """Tiles: each symbol, its reading if switched on, and what it means here,
        with the punctuation in place so a long sentence's structure shows."""
        cells, rows = [], []
        per_row = 9
        for kind, y in self.tiles(syms):
            if kind == "punct":
                gl = self.punct_gloss(y)
                cells.append(f"<td align='center' style='border:1px dashed #999; padding:3px; color:#555'>"
                             f"<span class='zh'>{esc(y)}</span>"
                             + (f"<br><span style='font-size:8pt; color:#777'><i>{esc(gl)}</i></span>" if gl else "")
                             + "</td>")
                # a sentence's end closes the row: each sentence starts on a new line
                # (punctuation never starts a row: it stays with the words before it)
                if any(ch in cedict.SENTENCE_STOP for ch in y) and len(syms) > per_row:
                    rows.append(cells)
                    cells = []
                continue
            if len(cells) >= per_row:
                rows.append(cells)
                cells = []
            k = self.an.symbols.index(y) if self.an is not None and y in self.an.symbols else 0
            col = rb.colour(y.label)
            bg = QColor(col).lighter(175).name() if y.is_instruction else "transparent"
            sub = []
            r = y.reading()
            if r and self.show_py:
                sub.append(phonetics.pinyin_marks(r))
            if r and self.show_bp:
                sub.append(phonetics.bopomofo(r))
            subtxt = "<br><span style='font-size:8pt'>%s</span>" % esc(" / ".join(sub)) if sub else ""
            gloss = self.tile_gloss(y)
            gl = (f"<br><span style='font-size:9pt; color:{QColor(col).darker(130).name() if y.is_instruction else '#444'}'>"
                  f"<i>{esc(gloss)}</i></span>") if gloss else ""
            cells.append(f"<td align='center' style='border:2px solid {col}; background:{bg}; padding:3px'>"
                         f"<a href='map:{k}' style='text-decoration:none; color:inherit'>"
                         f"<span class='zh'>{esc(y.text)}</span></a>{subtxt}{gl}</td>")
        if cells:
            rows.append(cells)
        return "".join("<table cellspacing='4'><tr>" + "".join(r) + "</tr></table>" for r in rows)

    def evidence_line(self, y):
        """One quiet line: why the room took this symbol as this kind of instruction."""
        if self.room is None or not y.ctx_vote:
            return ""
        ctx = self.room.context
        # count the neighbours of the kind actually chosen (exact use if the
        # card has one, else its category), so the line never contradicts itself
        exact = "." in y.label
        def same(lab):
            return lab == y.label if exact else rb.category_of(lab) == y.label
        n_same = sum(1 for i, _c, _w in y.ctx_nbrs if same(ctx.labels[i]))
        total_w = sum(w for _i, _c, w in y.ctx_nbrs) or 1.0
        share = sum(w for i, _c, w in y.ctx_nbrs if same(ctx.labels[i])) / total_w
        ex = next((ctx.notes[i] for i, _c, _w in y.ctx_nbrs if same(ctx.labels[i])), "")
        name = y.card.name if y.card else y.label
        bits = [f"{y.text} read as <i>{esc(name)}</i>: {n_same} of its {len(y.ctx_nbrs)} nearest "
                f"labelled uses ({share*100:.0f}% of the UMAP-weighted vote)"]
        if ex:
            bits.append(f"e.g. <span class='zhs'>{esc(ex)}</span>")
        if y.position_note:
            bits.append(esc(y.position_note.replace("position check: ", "")))
        return "<br><span class='muted' style='font-size:9pt'>evidence: " + "; ".join(bits) + "</span>"

    def evidence_html(self, an, k, y):
        room = self.room
        if room is None or room.context is None:
            return ""                    # dictionary only: no maps to quote
        ctx, lex = room.context, room.lexicon
        top = y.ctx_vote[:3]
        nb = []
        for idx, cos, w in y.ctx_nbrs[:6]:
            nb.append(f"<span class='zhs'>{esc(ctx.forms[idx])}</span> "
                      f"<span class='muted'>[{esc(ctx.labels[idx])}] in </span>"
                      f"<span class='zhs'>{esc(ctx.notes[idx])}</span> "
                      f"<span class='muted'>cos {cos:.2f}, w {w:.2f}</span>")
        lexn = ", ".join(f"<span class='zhs'>{esc(lex.forms[i])}</span>"
                         f"<span class='muted'> ({esc(rb.category_of(lex.labels[i]))})</span>"
                         for i, _c, _w in y.static_nbrs[:6])
        votes = " · ".join(f"{esc(l)} {v*100:.0f}%" for l, v in top)
        kinds = " · ".join(f"{esc(rb.CATEGORIES.get(l, (l,))[0])} {v*100:.0f}%" for l, v in y.static_vote[:3])
        rival = ""
        if len(y.card_scores) > 1:
            rival = "<br>Cards this shape could fire: " + " · ".join(
                f"{esc(c.label)} {s:.2f}" for c, s in y.card_scores)
        bind = ""
        if y.binds_to:
            j, c = y.binds_to
            bind = f"<br>Binds to <span class='zhs'>{esc(an.symbols[j].text)}</span> (cosine {c:.2f})"
        return (f"<div class='muted' style='margin-left:12px'>"
                f"Context neighbourhood vote: {votes}<br>"
                f"Nearest labelled uses: <br>&nbsp;&nbsp;" + "<br>&nbsp;&nbsp;".join(nb) +
                f"<br>On its own the symbol sits among: {lexn} → {kinds}"
                f"{rival}{bind}<br>{esc(y.position_note)}</div>")

    # ---- the Alignment tab's rule panel: the hovered / pinned tile or block
    # English words that no symbol supplies, and the rulebook page that calls for them
    SUPPLIED_RULE = (
        ({"a", "an", "the", "some"}, "noun"),
        ({"is", "are", "am", "was", "were", "be", "been", "being"}, "adjective"),
        ({"do", "does", "did"}, "question"),
        ({"will", "would", "has", "have", "had"}, "verb"),
    )

    def _room_rules(self, text=None, english=None):
        """The rules the room says it applied, for a symbol or an English block."""
        an = self.an
        ans = an.answer if isinstance(an.answer, dict) else {}
        out = []
        for r in ans.get("rules") or []:
            if not isinstance(r, dict):
                continue
            syms = (r.get("symbols") or "").strip()
            if text and syms and text in syms:
                out.append(r)
            elif english and english.lower() in (r.get("english") or "").lower().split() + [
                    (r.get("english") or "").lower()]:
                out.append(r)
        return out

    def _rule_li(self, r):
        return (f"<li><span class='zhs'><b>{esc(r.get('symbols', '') or '—')}</b></span>: "
                f"{esc(r.get('rule', ''))} → <i>{esc(r.get('english', ''))}</i></li>")

    @staticmethod
    def _short_sense(senses, n=2):
        """The first n distinct short glosses."""
        import re as _re
        out = []
        for _p, s in senses:
            g = _re.sub(r"\([^)]*\)", "", s).split(";")[0].strip()
            if g and g not in out:
                out.append(g)
            if len(out) >= n:
                break
        return "; ".join(out) or "?"

    def _name_char_gloss(self, ch, first):
        """A character inside a name: for the first, its proper-noun sense (a
        surname, a state) if it has one; otherwise its ordinary sense."""
        import re as _re
        dic = self.cedict or cedict.shared()
        if first:                     # a name's first character: often a surname
            for e in dic.lookup(ch):
                if e.proper:
                    for x in e.senses:
                        x = _re.sub(r"\([^)]*\)|\[[^\]]*\]|[^\x00-\u2fff|]+\|?[^\x00-\u2fff]*", "", x)
                        x = x.split(",")[0].strip()
                        if x:
                            return x
        # given names and place names are made of nouns and describing words
        senses = cedict.Segment(ch, 0, 1, dic.lookup(ch)).senses(None)
        for _p, x in senses:
            x = _re.sub(r"\([^)]*\)|\[[^\]]*\]", "", x).split(";")[0].split(",")[0].strip()
            if x and not x.startswith(("to ", "surname", "variant", "used in", "short for", "abbr")):
                return x
        return self._char_gloss(ch).split(";")[0]

    def _gloss(self, y, n=1):
        if getattr(y.seg, "name_for", "") and not y.seg.entries:
            return "a name"
        if n == 1 and y.is_instruction and y.card is not None and y.card.zh:
            cap = rb.tile_caption(y.label)        # the card's meaning, not the first sense
            if cap:
                return cap
        g = self._short_sense(y.seg.senses(8), n)
        return g.split(", ")[0] if n == 1 else g

    def _char_gloss(self, ch, reading="", word_senses=()):
        """What one character contributes to a word: the sense of it that
        shares words with the whole word's senses, else its first sense that
        is not a modal (can, likely to) or a surname."""
        import re as _re
        dic = self.cedict or cedict.shared()
        senses = [t[1] for t in cedict.Segment(ch, 0, 1, dic.lookup(ch)).senses(None)
                  if not reading or t[0].lower() == reading.lower()] or \
                 [t[1] for t in cedict.Segment(ch, 0, 1, dic.lookup(ch)).senses(None)]

        def clean(x):
            x = _re.sub(r"\([^)]*\)|\[[^\]]*\]|[^\x00-\u2fff]+\|?[^\x00-\u2fff]*", "", x)
            x = _re.sub(r"^(abbr\. for|abbr\. of|short for|see)\s+", "", x.strip())
            return x.split(";")[0].strip(" ,")

        stop = {"the", "and", "for", "with", "abbr", "used", "also", "one", "who"}
        want = {w for s_ in word_senses for w in _re.findall(r"[a-z]{3,}", clean(s_).lower())} - stop
        best, score = None, 0
        for x in senses:
            words = _re.findall(r"[a-z]{3,}", clean(x).lower())
            sc = sum(1 for w in words if any(w.startswith(v) or v.startswith(w) for v in want))
            if sc > score and clean(x):
                best, score = clean(x), sc
        if best:
            return best
        modal = {"can", "may", "will", "must", "should", "could", "would", "to be able to",
                 "likely to", "sure to", "to be likely to", "to be sure to"}
        for x in senses:
            c = clean(x)
            if c and c.lower() not in modal and not x.startswith("surname"):
                return c
        return clean(senses[0]) if senses else "?"

    # The essence of each category page, short enough for a tooltip line.
    PAGE_SHORT = {
        "noun": "add a/the, singular or plural", "verb": "add tense and person from context",
        "adjective": "works as a verb: add 'to be'", "adverb": "before the verb",
        "pronoun": "I/me etc. by position", "numeral": "needs a counter before a noun",
        "measure": "counter: drop it in English", "time": "move to the end of the clause",
        "locative": "becomes a preposition in front", "preposition": "phrase moves after the verb",
        "question": "move to the front, add do", "negator": "not / didn't", "conjunction":
        "links clauses; keep one of a pair", "modal": "sets the mood", "aspect": "sets the tense",
        "structural": "joins words",
    }

    # How the rulebook joins two neighbouring tiles, by the kinds of word they are.
    @staticmethod
    def combine_rule(a, b):
        if b.label == "noun.title" or (getattr(a.seg, "name_for", "") and a.seg.name_for == b.text):
            return "name + title: one person"
        ca, cb = rb.category_of(a.label), rb.category_of(b.label)
        if not ca or not cb:
            return "read as one phrase"
        if cb == "noun" and ca in ("noun", "adjective", "pronoun", "time", "verb"):
            return "describes the noun, stays in front"
        if ca == "numeral" and cb == "measure":
            return "number + counter: drop the counter"
        if ca in ("measure", "numeral") and cb in ("noun", "pronoun"):
            return "the count goes with the noun"
        if ca == "pronoun" and cb in ("measure", "numeral"):
            return "picks out which ones"
        if ca in ("adverb", "negator") and cb in ("verb", "adjective", "adverb"):
            return "modifies what follows"
        if ca == "verb" and cb in ("noun", "pronoun"):
            return "verb + its object, same order"
        if ca in ("noun", "pronoun") and cb in ("verb", "adjective"):
            return "subject + verb"
        if ca == "verb" and cb == "verb":
            return "second verb completes the first"
        if ca in ("preposition", "aspect") and cb == "locative":
            return "a frame around the phrase (在…中): one English preposition in front"
        if ca == "preposition":
            return "phrase moves after the verb"
        if cb == "locative":
            return "becomes a preposition in front"
        return "read as one phrase"

    def _tile_info(self, y, chunks, links, i, write=True):
        """The rules applied to this tile, a few short lines."""
        syms = self.align._syms()
        col = rb.colour(y.label)
        cat = rb.category_of(y.label)
        info = rb.CATEGORIES.get(cat)
        card = y.card or (rb.card_for(y.text, y.label) if y.label else None)
        if card is not None and not card.zh:
            card = None
        rd = self.sym_label(y)[len(y.text):].strip()
        L = [f"<span class='zh' style='color:{col}'>{esc(y.text)}</span> <span class='muted'>{esc(rd)}</span>"]
        # shapes read as one word
        chars = [ch for ch in y.text if cedict.HAN.match(ch)]
        if getattr(y.seg, "name_for", ""):
            parts = " + ".join(f"<span class='zhs'>{esc(ch)}</span> <i>{esc(self._name_char_gloss(ch, k == 0))}</i>"
                               for k, ch in enumerate(chars))
            L.append(f"{parts} → one <b>name</b>: the title <span class='zhs'>{esc(y.seg.name_for)}</span> "
                     "after it says so (a person, or the place they are known by)")
        elif len(chars) > 1 and y.seg.entries:
            rds = (y.reading() or "").split()
            ws = [t[1] for t in y.seg.senses(6)]
            parts = " + ".join(f"<span class='zhs'>{esc(ch)}</span> "
                               f"<i>{esc(self._char_gloss(ch, rds[k] if k < len(rds) else '', ws))}</i>"
                               for k, ch in enumerate(chars))
            mixed = (" <span class='muted'>(mixed script)</span>"
                     if (self.cedict or cedict.shared()).mixed_script(y.text) else "")
            L.append(f"{parts} → one word: <b>{esc(self._gloss(y))}</b>{mixed}")
        elif not (card is not None and y.is_instruction):
            L.append(f"Word list: <i>{esc(self._gloss(y, 2))}</i>")
        # a name the word list offers for it and a neighbour, not taken
        dic = self.cedict or cedict.shared()
        for a_, b_ in ((i - 1, i), (i, i + 1)):
            if 0 <= a_ and b_ < len(syms):
                pair = syms[a_].text + syms[b_].text
                if dic.name_of_grammar_shapes(pair):
                    nm = dic.lookup(pair)[0].senses[0].split(",")[0]
                    L.append(f"Not the name <span class='zhs'>{esc(pair)}</span> ({esc(nm)}): "
                             "both shapes are grammar words, so they are read apart")
        # paired with another word (在…中, 任何…都)
        for o, pair in self.align.partners(i):
            L.append(f"Pair <b class='zhs'>{esc(pair[2])}</b> with <span class='zhs'>{esc(syms[o].text)}</span>: "
                     f"{esc(pair[4])}")
        # its card or page
        line = self._card_line(y, rivals=True)
        if line:
            L.append(line)
        # read with its neighbours
        for j, hits in enumerate(links):
            if i in hits and len(hits) > 1:
                group = sorted(set(hits))
                rules = "; ".join(self.combine_rule(syms[a_], syms[b_]) for a_, b_ in zip(group, group[1:]))
                others = " ".join(syms[h].text for h in group if h != i)
                L.append(f"With <span class='zhs'>{esc(others)}</span>: {esc(rules)} → "
                         f"<b>{esc(chunks[j].get('en', ''))}</b>")
        for r in self._room_rules(text=y.text):
            L.append(f"Room: {esc(r.get('rule', ''))} → <i>{esc(r.get('english', ''))}</i>")
        if write:
            en = [chunks[j].get("en", "") for j, hits in enumerate(links) if i in hits]
            if en:
                L.append("Write: " + " · ".join(f"<b>{esc(e)}</b>" for e in en))
            elif chunks:
                L.append("Write nothing: " + self._why_unwritten(y))
        return "<p>" + "<br>".join(L) + "</p>"

    def _card_line(self, y, rivals=False):
        """'Card X: rule' or 'Rule (kind): rule', one line."""
        cat = rb.category_of(y.label)
        info = rb.CATEGORIES.get(cat)
        card = y.card or (rb.card_for(y.text, y.label) if y.label else None)
        if card is not None and card.zh:
            short = rb.tile_caption(y.label) or card.english.split(".")[0]
            others = [c for c in rb.cards_for(y.text) if c is not card] if rivals else []
            return (f"Card <b>{esc(card.name)}</b>: {esc(short)}"
                    + (f" <span class='muted'>(not: {esc(', '.join(c.name for c in others))})</span>"
                       if others else ""))
        if cat in self.PAGE_SHORT:
            return f"Rule ({esc(info[0] if info else cat)}): {esc(self.PAGE_SHORT[cat])}"
        return ""

    def _why_unwritten(self, y):
        """Why a tile has no English block: the room's own reason if it gave
        one, else where its meaning went, else what kind of tile it is."""
        import re as _re
        an = self.an
        ans = an.answer if isinstance(an.answer, dict) else {}
        dic = self.cedict or cedict.shared()
        me = dic.simplified(y.text)
        # the rulebook's own reason first: it is half of a pair
        syms = self.align._syms()
        i = next((k for k, z in enumerate(syms) if z is y), None)
        links = self.align.links()
        chunks = self.align._chunks()
        for o, pair in (self.align.partners(i) if i is not None else []):
            said = [chunks[j].get("en", "") for j, h in enumerate(links) if o in h]
            if said:
                return (f"English says the pair <span class='zhs'>{esc(pair[2])}</span> once, as "
                        + " · ".join(f"<b>{esc(e)}</b>" for e in said))
            return f"it completes <span class='zhs'>{esc(pair[2])}</span>; English: {esc(pair[3])}"
        for u in ans.get("unwritten") or []:
            if isinstance(u, dict) and me in dic.simplified(u.get("symbols") or "") and u.get("why"):
                return esc(u["why"].strip().rstrip("."))
        for r in self._room_rules(text=y.text):
            return f"{esc(r.get('rule', ''))} (room's rule)"
        if me in rb.SOLO:
            return esc(rb.SOLO[me])
        if y.is_instruction:
            return "it acts on the sentence instead (its card, above)"
        # its meaning may already be in the English, inside another block
        stop = {"the", "and", "for", "with", "abbr", "also", "used", "one", "sth", "someone"}
        words = {w for _p, s_ in y.seg.senses(8)
                 for w in _re.findall(r"[a-z]{3,}", _re.sub(r"\([^)]*\)", "", s_).lower())} - stop
        for c in self.align._chunks():
            en = (c.get("en") or "").lower()
            hit = next((w for w in words if _re.search(r"\b" + _re.escape(w), en)), None)
            if hit:
                return (f"English says <i>{esc(hit)}</i> once, in <b>{esc(c.get('en', ''))}</b>; "
                        "Chinese marks it here as well")
        tr = (ans.get("translation") or "").lower()
        hit = next((w for w in words if _re.search(r"\b" + _re.escape(w), tr)), None)
        if hit:
            return f"its meaning (<i>{esc(hit)}</i>) is in the translation, though not as a block of its own"
        return ("the room left it out and gave no reason; English did not need it "
                "<span class='muted'>(re-enter the room to ask)</span>")

    def align_tip_html(self, cur):
        """Tooltip for a hovered tile or English block on the Alignment tab:
        the essentials of the rules the room followed for it."""
        an = self.an
        av = self.align
        H = [self.TIP_CSS, "<table width='380'><tr><td>" if cur and cur[0] == "tile" else "<table><tr><td>"]
        chunks = av._chunks() if an is not None else []
        links = av.links()
        syms = av._syms()
        if an is None or not syms or cur is None:
            pass
        elif cur[0] == "tile" and cur[1] < len(syms):
            H.append(self._tile_info(syms[cur[1]], chunks, links, cur[1]))
        elif cur[0] == "box" and cur[1] < len(chunks):
            c = chunks[cur[1]]
            en = (c.get("en") or "").strip()
            hits = links[cur[1]]
            if hits:
                parts = " + ".join(f"<span class='zhs'>{esc(syms[i].text)}</span> <i>{esc(self._gloss(syms[i]))}</i>"
                                   for i in hits)
                H.append(f"<p><b>{esc(en)}</b> ← {parts}<br>")
                if len(hits) > 1:
                    rules = []
                    for a_, b_ in zip(hits, hits[1:]):
                        r_ = self.combine_rule(syms[a_], syms[b_])
                        if r_ not in rules:
                            rules.append(r_)
                    H.append("Rule: " + esc("; ".join(rules)))
                else:
                    H.append(self._card_line(syms[hits[0]]) or "Looked up")
                # a pair whose other half has no block of its own: this block says both
                seen = set()
                for t in hits:
                    for o, pair in av.partners(t):
                        if o in hits or pair[2] in seen:
                            continue
                        seen.add(pair[2])
                        H.append(f"<br>Pair <b class='zhs'>{esc(pair[2])}</b>: with "
                                 f"<span class='zhs'>{esc(syms[o].text)}</span> <i>{esc(self._gloss(syms[o]))}</i>"
                                 + ("; one English word for both" if not any(o in h for h in links) else ""))
                H.append("</p>")
            else:
                why = "English needs it"
                words = set(en.lower().split())
                for vocab, cat in self.SUPPLIED_RULE:
                    if words & vocab:
                        why = f"{self.PAGE_SHORT[cat]} ({rb.CATEGORIES[cat][0]} rule)"
                        break
                rules = self._room_rules(english=en)
                if rules:
                    why = rules[0].get("rule", "") or why
                H.append(f"<p><b>{esc(en)}</b> ← no tile<br>Added: {esc(why)}</p>")
        H.append("</td></tr></table>")
        return "".join(H)

    def render_trace(self, streaming=False):
        self.render_room(streaming)
        self.render_evidence(streaming)
        self.align.set_analysis(self.an)

    # ---- the room's answer: selection, rules, translation
    def render_room(self, streaming=False):
        an = self.an
        if an is None:
            return
        ans = an.answer if isinstance(an.answer, dict) else {}
        if not ans and an.stream_text:
            from .engine import salvage
            ans = salvage(an.stream_text)      # the parts finished so far
        focus = [y for y in an.symbols if y.focus]
        H = [self.CSS]

        H.append("<h2>1 · Your selection</h2>")
        if an.scope == "word":
            kind = "a single word, read in the sentence around it"
        elif an.scope == "sentence":
            kind = "one sentence"
        else:
            kind = f"a passage of {len(an.sentences)} sentences"
        H.append(f"<p>{kind.capitalize()}: {len(focus)} symbol{'s' if len(focus) != 1 else ''}.</p>")
        H.append(self.chips(focus))

        H.append("<h2>2 · Rules applied</h2>")
        rules = [r for r in (ans.get("rules") or []) if isinstance(r, dict)]
        if self.room is None:
            H.append("<p class='muted'>Open the room to apply the rules (dictionary only for now; "
                     "see the Evidence tab for the senses).</p>")
        elif an.scope == "word" and ans:
            y = focus[0] if focus else None
            H.append("<ol>")
            if y is not None:
                n = len(y.seg.senses())
                H.append(f"<li>Look up <span class='zhs'>{esc(y.text)}</span>: {n} dictionary "
                         f"sense{'s' if n != 1 else ''}. {esc(ans.get('how_ambiguous', ''))}</li>")
                if y.is_instruction and y.card:
                    H.append(f"<li>It is an instruction symbol: {esc(y.card.name)}. "
                             f"{esc(y.card.english)}{self.evidence_line(y)}</li>")
            H.append(f"<li>{esc(ans.get('rule', ''))} → <i>{esc(ans.get('english', ''))}</i></li></ol>")
        elif rules:
            inst = [y for y in focus if y.is_instruction]
            lookups, kept = [], []
            for r in rules:
                syms = r.get("symbols", "").strip()
                plain = any(y.text == syms and not y.is_instruction for y in focus)
                (lookups if plain else kept).append(r)
            rules = kept
            covered = {y.text for y in inst for r in rules if y.text in r.get("symbols", "")}
            for y in inst:
                if y.text not in covered and y.card:
                    rules.append({"symbols": y.text, "rule": y.card.name + " (from the rulebook)",
                                  "english": rb.tile_caption(y.label) or y.card.english})
            H.append("<ol>")
            for r in rules:
                syms = r.get("symbols", "")
                ev = ""
                for y in inst:
                    if y.text and y.text in syms:
                        ev = self.evidence_line(y)
                        break
                H.append(f"<li><span class='zhs'><b>{esc(syms)}</b></span>: {esc(r.get('rule', ''))}"
                         f" → <i>{esc(r.get('english', ''))}</i>{ev}</li>")
            H.append("</ol>")
            al = [c for c in (ans.get("alignment") or []) if isinstance(c, dict)]
            words = [f"<span class='zhs'>{esc(c.get('zh'))}</span> {esc(c.get('en'))}" for c in al
                     if c.get("zh") and any(y.text == c.get("zh") and not y.is_instruction for y in focus)]
            if not words:
                words = [f"<span class='zhs'>{esc(r.get('symbols'))}</span> {esc(r.get('english'))}" for r in lookups]
            if words:
                H.append("<p class='muted'>Words looked up: " + " · ".join(words) + "</p>")
        else:
            inst = [y for y in focus if y.is_instruction and y.card]
            if inst:
                H.append("<p class='muted'>Instructions found so far"
                         + (" (the room is now writing the English…)" if streaming or not ans else "")
                         + ":</p><ol>")
                for y in inst:
                    H.append(f"<li><span class='zhs'><b>{esc(y.text)}</b></span>: {esc(y.card.name)}"
                             f" → <i>{esc(y.card.english)}</i>{self.evidence_line(y)}</li>")
                H.append("</ol>")
            elif not ans:
                H.append("<p class='muted'>The room is working…</p>")

        H.append("<h2>3 · Translation</h2>")
        tr = ans.get("translation_in_sentence" if an.scope == "word" else "translation", "")
        if an.scope == "word" and ans.get("english"):
            H.append(f"<p class='tr'>{esc(ans['english'])}</p>"
                     f"<p class='muted'>In its sentence: <span class='zhs'>{esc(an.vec_text)}</span></p>")
            H.append(f"<p>{esc(tr)}</p>")
        elif tr:
            H.append(f"<p class='tr'>{esc(tr)}</p>")
        elif an.error:
            H.append(f"<p style='color:#b00'>The model failed: {esc(an.error)}</p>")
        elif self.room is not None:
            H.append("<p class='muted'>The room is writing the English… "
                     f"({len(an.stream_text)} characters so far)</p>")
        if ans.get("_cut"):
            H.append("<p style='color:#a60'>The model's answer was cut off; what it finished is shown.</p>")
        if ans.get("_fallback"):
            H.append("<p class='muted'>(The translation came from a second, shorter request.)</p>")
        cx = ans.get("context")
        if an.scope == "paragraph" and isinstance(cx, dict) and any(cx.values()):
            H.append("<p class='muted'><b>Context:</b> " + esc(" ".join(
                v.strip().rstrip(".") + "." for v in cx.values() if v and v.strip())) + "</p>")
        self._set_html(self.room_view, H)

    # ---- the evidence: senses, neighbourhoods, alignment, context
    def render_evidence(self, streaming=False):
        an = self.an
        if an is None:
            return
        ans = an.answer if isinstance(an.answer, dict) else {}
        focus = [y for y in an.symbols if y.focus]
        tm = " · ".join(f"{k} {v:.0f} s" for k, v in an.timings.items())
        H = [self.CSS, f"<p class='muted'>symbols read by: {esc(an.model)}" + (f" · English written by: {esc(an.writer)}" if an.writer else "") + (f" · time: {tm}" if tm else "") + "</p>"]
        H.append("<h2>Dictionary senses</h2><table>")
        limit = None if an.scope == "word" else 3
        rows = focus if an.scope != "paragraph" else [y for y in focus if y.is_instruction or not y.seg.entries]
        for y in rows:
            senses = y.seg.senses(limit)
            if not senses:
                body = "<span class='muted'>not in the dictionary</span>"
            elif an.scope == "word":
                by = {}
                for py, s in senses:
                    by.setdefault(py, []).append(s)
                body = "<br>".join(
                    (f"<b>{esc(phonetics.pinyin_marks(py))}</b> " if self.show_py else
                     f"<b>{esc(phonetics.bopomofo(py))}</b> " if self.show_bp else
                     f"<b>reading {n}</b> ") + esc("; ".join(ss))
                    for n, (py, ss) in enumerate(by.items(), 1))
            else:
                body = esc("; ".join(s for _p, s in senses))
            H.append(f"<tr><td class='zhs' style='font-size:13pt'>{esc(self.sym_label(y))}</td><td>{body}</td></tr>")
        H.append("</table>")
        if an.scope == "paragraph":
            H.append("<p class='muted'>(Passage: only instruction symbols and unknown symbols are listed.)</p>")

        H.append("<h2>Instruction symbols: the neighbourhood evidence</h2>")
        inst = [(k, y) for k, y in enumerate(an.symbols) if y.focus and y.is_instruction]
        if self.room is None:
            for k, y in inst:
                opts = "; ".join(c.name for c in rb.cards_for(y.text))
                H.append(f"<p><span class='zh'>{esc(y.text)}</span> &nbsp;could be: {esc(opts)}</p>")
            if not inst:
                H.append("<p class='muted'>Open the room for the evidence.</p>")
        elif not inst:
            H.append("<p>None: only content symbols.</p>")
        for k, y in inst:
            c = y.card
            H.append(f"<div class='card'><span class='zh' style='color:{rb.colour(y.label)}'>{esc(y.text)}</span> "
                     f"&nbsp;<b>{esc(c.name if c else y.label)}</b> <span class='muted'>[{esc(y.label)}]</span>"
                     + self.evidence_html(an, k, y) + "</div>")

        if an.scope == "sentence" and ans:
            H.append("<h2>Alignment</h2>")
            H.append(f"<p><b>Literal (Chinese order):</b> {esc(ans.get('literal', ''))}</p>")
            cl = [f"<td style='border:1px solid #bbb'>{esc(c.get('en',''))}<br>"
                  f"<span class='zhs muted'>{esc(c.get('zh','')) or '—'}</span></td>"
                  for c in (ans.get("alignment") or []) if isinstance(c, dict)]
            rows = "".join("<tr>" + "".join(cl[i:i + 6]) + "</tr>" for i in range(0, len(cl), 6))
            H.append(f"<p>English order (source symbols underneath; — = supplied by English):</p>"
                     f"<table cellspacing='3'>{rows}</table>")
            if ans.get("context"):
                H.append(f"<h2>Context</h2><p>{esc(ans['context'])}</p>")
        elif an.scope == "paragraph" and ans:
            H.append("<h2>Sentence by sentence</h2><table>")
            for s in ans.get("sentences") or []:
                if isinstance(s, dict):
                    H.append(f"<tr><td class='zhs'>{esc(s.get('zh',''))}</td><td class='muted'>{esc(s.get('literal',''))}</td>"
                             f"<td>{esc(s.get('translation',''))}</td></tr>")
            H.append("</table>")
            cx = ans.get("context") or {}
            if isinstance(cx, dict):
                H.append("<h2>Context</h2><table>" + "".join(
                    f"<tr><td><b>{k}</b></td><td>{esc(cx.get(k2, ''))}</td></tr>"
                    for k, k2 in (("Topic", "topic"), ("Who / what", "referents"),
                                  ("Register", "register"), ("Links", "links"))) + "</table>")
        if streaming and not ans:
            H.append("<h2>The room is writing…</h2><pre style='white-space:pre-wrap'>%s</pre>"
                     % esc(an.stream_text[-1500:]))
        self._set_html(self.trace, H)

    def _set_html(self, view, H):
        sb = view.verticalScrollBar().value()
        view.setHtml("".join(H))
        view.verticalScrollBar().setValue(sb)

    def render_rulebook(self):
        H = [self.CSS, "<h2>The rulebook</h2>"]
        if self.room is not None:
            st = self.room.stats
            H.append(
                f"<p class='muted'>Room built with {esc(st.get('model',''))} ({esc(st.get('layer',''))}).  "
                f"{st.get('lexicon_items')} lexicon symbols; {st.get('context_tokens')} labelled symbols in "
                f"worked examples.<br>How well the neighbourhoods separate kinds (leave-one-form-out, "
                f"UMAP-weighted kNN): lexicon map by category {st.get('lexicon_loo_category', 0)*100:.0f}%; "
                f"context map by category {st.get('context_loo_category', 0)*100:.0f}%, by exact use "
                f"{st.get('context_loo_use', 0)*100:.0f}%.</p>")
        fams = {}
        for c in rb.CARDS:
            fams.setdefault(rb.category_of(c.label), []).append(c)
        for cat, info in rb.CATEGORIES.items():
            H.append(f"<h2 style='color:{info[2]}'>{esc(info[0])}</h2><p>{esc(info[3])}</p>")
            for c in fams.get(cat, []):
                forms = " ".join(c.zh)
                rd = ""
                if self.show_py:
                    rd += " " + phonetics.pinyin_marks(c.reading)
                if self.show_bp:
                    rd += " " + phonetics.bopomofo(c.reading)
                H.append(f"<div class='card'><span class='zh'>{esc(forms)}</span>"
                         f"<span class='muted'>{esc(rd)}</span> &nbsp;<b>{esc(c.name)}</b> "
                         f"<span class='muted'>[{esc(c.label)}]</span><br>{esc(c.instruction)}<br>"
                         f"<i>English:</i> {esc(c.english)}</div>")
        self.rulebook_view.setHtml("".join(H))

    def about(self):
        QMessageBox.about(self, "About Searle", """<h3>Searle</h3>
        <p>A Chinese Room, after John Searle (1932–2025), whose 1980 thought experiment asked whether
        following rules for symbols is the same as understanding them.</p>
        <p>Model: Tiny Aya by Cohere Labs (CC-BY-NC 4.0), run locally with llama.cpp
        (MIT) through llama-cpp-python (MIT).  Optional writer: Claude (Anthropic), through
        Searle's own locked-down container, claude-searle-docker.  Dictionary: CC-CEDICT (CC BY-SA 4.0, MDBG).
        Maps: UMAP (BSD-3-Clause).  Rule cards, lexicon and worked examples: written for Searle.</p>
        <p><b>AI in Searle:</b> Tiny Aya (an AI language model) reads the symbols: every vector,
        cosine matrix and map comes from it, and it can write the English.  Claude (Anthropic's AI)
        can write the English instead.  The dictionary, segmentation, position checks, pinyin and
        bopomofo are not AI.  Searle's code, rule cards, lexicon and worked examples were written
        with Claude.</p>""")


def main(argv=None):
    import sys
    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("Searle")
    app.setDesktopFileName("searle")
    global CJK
    from PyQt6.QtGui import QFontDatabase
    have = set(QFontDatabase.families())
    CJK = next((f for f in CJK_FONTS if f in have), CJK_FONTS[0])
    w = MainWindow()
    w.show()
    return app.exec()
