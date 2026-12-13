"""Sign in to Claude for Searle's own container, in three steps, without a terminal."""
import html
import threading

from PyQt6.QtCore import QObject, Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                             QLineEdit, QPushButton, QVBoxLayout)

from . import claude_writer as cw


class _Worker(QObject):
    progress = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except Exception as exc:
            self.failed.emit(str(exc))


class SigninDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.console = cw.CONSOLE
        self.session = cw.ConsoleSession() if self.console else cw.SigninSession()
        self.link = ""
        self._threads = []
        self.setWindowTitle("Sign in to Claude")
        self.resize(620, 430)
        lay = QVBoxLayout(self)
        if self.console:
            self._build_console(lay)
            return
        intro = QLabel("Claude as Searle's writer needs you signed in to your Claude account (Pro, Max, "
                       "Team or Enterprise).  Searle keeps this sign-in for its own Claude container "
                       "(claude-searle-docker) only.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        def step(n, text):
            l = QLabel(f"<b>{n}.</b> {text}")
            l.setWordWrap(True)
            lay.addWidget(l)
            return l
        self.s1 = step(1, "Getting the sign-in page ready (the first time also builds the container, "
                          "which takes a few minutes)…")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#777")
        lay.addWidget(self.status)
        self.s2 = step(2, "On the sign-in page, sign in if asked and approve (the page calls it "
                          "<i>Claude Code</i>, which is what runs in Searle's container).")
        row = QHBoxLayout()
        self.open_btn = QPushButton("Open the sign-in page")
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.link)))
        self.copy_btn = QPushButton("Copy the link")
        self.copy_btn.clicked.connect(lambda: (QApplication.clipboard().setText(self.link),
                                               self.status.setText("Link copied.")))
        row.addWidget(self.open_btn)
        row.addWidget(self.copy_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.s3 = step(3, "The page then shows a code.  Paste it here and press <i>Finish signing in</i>.")
        row = QHBoxLayout()
        self.code = QLineEdit()
        self.code.setPlaceholderText("Paste the code here")
        self.code.returnPressed.connect(self.finish)
        self.finish_btn = QPushButton("Finish signing in")
        self.finish_btn.clicked.connect(self.finish)
        row.addWidget(self.code, 1)
        row.addWidget(self.finish_btn)
        lay.addLayout(row)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.result, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._enable(False)
        self._work(lambda progress: (setattr(self.session, "log", progress), self.session.start())[1],
                   self._got_link)

    def _build_console(self, lay):
        """Windows: no pseudo-terminal to drive Claude through, so the sign-in opens in
        a console window of its own and the person follows it there."""
        intro = QLabel("Claude as Searle's writer needs you signed in to your Claude account (Pro, Max, "
                       "Team or Enterprise).  Searle keeps this sign-in for its own Claude container "
                       "(claude-searle-docker) only.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        for n, text in ((1, "A Claude window opens (the first time, it first builds the container, "
                            "which takes a few minutes)."),
                        (2, "In it, press <i>Enter</i> to choose your Claude account.  Open the link it "
                            "shows (select it and press <i>Ctrl+C</i> to copy it, then paste it into your "
                            "browser), sign in and approve.  The page calls it <i>Claude Code</i>."),
                        (3, "Copy the code the page shows, paste it into the Claude window (right-click "
                            "pastes) and press <i>Enter</i>.  Then type <b>/exit</b> and press <i>Enter</i>: "
                            "the window closes and the sign-in is saved.")):
            l = QLabel(f"<b>{n}.</b> {text}")
            l.setWordWrap(True)
            lay.addWidget(l)
        self.status = QLabel("Opening the Claude window…")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#777")
        lay.addWidget(self.status)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.result, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        def run(progress):
            self.session.log = progress
            self.session.start()
            progress("Waiting for the Claude window to close (type /exit in it when you are signed in)…")
            return self.session.wait()
        self._work(run, self._finished)

    def _enable(self, on):
        for w in (self.open_btn, self.copy_btn, self.code, self.finish_btn, self.s2, self.s3):
            w.setEnabled(on)

    def _work(self, fn, done):
        th = QThread(self)
        w = _Worker(fn)
        w.moveToThread(th)
        th.started.connect(w.run)
        w.progress.connect(self.status.setText)
        w.done.connect(done)
        w.failed.connect(self._failed)
        w.done.connect(th.quit)
        w.failed.connect(th.quit)
        self._threads.append((th, w))
        th.start()

    def _got_link(self, link):
        self.link = link
        self.s1.setText("<b>1.</b> The sign-in page is ready. ✔")
        self._enable(True)
        QDesktopServices.openUrl(QUrl(link))
        self.status.setText("The sign-in page should now be open in your browser.  If not, press "
                            "Open the sign-in page.")
        self.code.setFocus()

    def finish(self):
        code = self.code.text().strip()
        if not code:
            self.status.setText("Paste the code from the sign-in page first.")
            return
        self._enable(False)
        self._work(lambda progress: (setattr(self.session, "log", progress), self.session.finish(code))[1],
                   self._finished)

    def _finished(self, res):
        ok, text = res
        if ok:
            self.result.setText(f"<span style='color:#2e7d32;font-size:13pt'><b>Signed in. ✔</b></span><br>"
                                f"{html.escape(text)}.  You can close this window.")
            self.status.setText("")
        else:
            self.result.setText(f"<span style='color:#c62828'><b>Not signed in.</b></span> "
                                f"{html.escape(text)}<br>Close this window and try again.")

    def _failed(self, msg):
        self.result.setText(f"<span style='color:#c62828'><b>Something went wrong.</b></span> "
                            f"{html.escape(msg)}")
        self.status.setText("")

    def done(self, r):
        if self.session.proc and self.session.proc.poll() is None:
            threading.Thread(target=self.session.stop, daemon=True).start()
        for th, _w in self._threads:
            th.quit()
            th.wait(200)
        super().done(r)
