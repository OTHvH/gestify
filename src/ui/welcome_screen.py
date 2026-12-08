"""A first-run visual guide for the built-in gestures."""

from collections.abc import Callable
from math import sin
from pathlib import Path
from time import monotonic

from PyQt6.QtCore import QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import QWidget


WELCOME_MARKER = Path.home() / ".config/gestify/.welcomed"


class WelcomeScreen(QWidget):
    """Walk a new user through the gestures before enabling desktop actions."""

    def __init__(self, gestures: list[dict], on_done: Callable[[], None]):
        """Set up the guide pages and a small welcome animation."""
        super().__init__()
        self.setWindowTitle("gestify — first-run guide")
        self._gestures = gestures
        self._on_done = on_done
        self._page = 0
        self._finished = False
        self._animation = QTimer(self)
        self._animation.timeout.connect(self.update)
        self._animation.start(40)

    def _finish(self):
        """Persist the welcome preference and enable actions exactly once."""
        if self._finished:
            return
        self._finished = True
        try:
            WELCOME_MARKER.parent.mkdir(parents=True, exist_ok=True)
            WELCOME_MARKER.touch()
        except OSError as exc:
            print(f"[gestify] Could not save welcome preference: {exc}", flush=True)
        self._animation.stop()
        self.hide()
        self._on_done()

    def closeEvent(self, event):
        """Treat closing the guide as skipping it."""
        self._finish()
        event.accept()

    def _navigate(self, step: int):
        """Move between pages or finish when advancing past the final page."""
        page = max(0, self._page + step)
        if page > len(self._gestures) + 1:
            self._finish()
        else:
            self._page = page
            self.update()

    def keyPressEvent(self, event):
        """Navigate with arrows, Space, Enter, Backspace, or Escape."""
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._finish()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Backspace):
            self._navigate(-1)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._navigate(1)
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        """Advance the guide on a primary click anywhere on the page."""
        if event.button() == Qt.MouseButton.LeftButton:
            self._navigate(1)

    @staticmethod
    def _text(painter: QPainter, y: int, height: int, text: str, size: int, color: str = "#ffffff"):
        """Draw centered, wrapped text in the guide's virtual canvas."""
        font = QFont("Sans Serif")
        font.setPixelSize(size)
        font.setBold(size >= 28)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(QRect(55, y, 790, height), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)

    def _draw_hand_diagram(self, painter: QPainter, pose: str, rect: QRect) -> None:
        """Scale a simplified pose with raised fingers in cyan and curled fingers in gray."""
        count = {"FIST": 0, "PINCH": 0, "POINT": 1, "NUMBER_2": 2, "NUMBER_3": 3, "NUMBER_4": 4, "OPEN": 4}[pose]
        scale = min(rect.width() / 120, rect.height() / 125)
        painter.save()
        painter.translate(rect.center())
        painter.scale(scale, scale)
        painter.translate(-60, -62)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#24354c"))
        painter.drawRoundedRect(QRectF(26, 62, 78, 57), 16, 16)
        cyan, curled = QColor("#48e7ff"), QColor("#465268")
        painter.setBrush(cyan if pose in ("OPEN", "PINCH") else curled)
        if pose == "PINCH":
            painter.drawRoundedRect(QRectF(14, 53, 26, 19), 9, 9)
        else:
            painter.drawRoundedRect(QRectF(8, 77 if pose == "OPEN" else 85, 25, 16), 8, 8)
        for index, height in enumerate((47, 55, 51, 40)):
            raised = index < count
            length = height if raised else 22
            painter.setBrush(cyan if raised or (pose == "PINCH" and index == 0) else curled)
            painter.drawRoundedRect(QRectF(28 + index * 19, 76 - length, 15, length), 7, 7)
        painter.restore()

    def paintEvent(self, event):
        """Draw the welcome, gesture lesson, or completion page and progress indicators."""
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), QColor(15, 15, 25))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            scale = min(self.width() / 900, self.height() / 600)
            painter.translate((self.width() - 900 * scale) / 2, (self.height() - 600 * scale) / 2)
            painter.scale(scale, scale)
            if self._page == 0:
                self._welcome(painter)
            elif self._page == len(self._gestures) + 1:
                self._complete(painter)
            else:
                self._lesson(painter, self._gestures[self._page - 1])
            painter.setPen(Qt.PenStyle.NoPen)
            for index in range(len(self._gestures) + 2):
                painter.setBrush(QColor("#48e7ff" if index == self._page else "#465268"))
                painter.drawEllipse(QRect(450 - (len(self._gestures) + 2) * 9 + index * 18, 553, 8, 8))
        finally:
            painter.end()

    def _welcome(self, painter: QPainter):
        """Draw the opening page with a waving diagram."""
        self._text(painter, 44, 80, "gestify", 70)
        self._text(painter, 125, 62, "Hand gesture desktop control", 28, "#48e7ff")
        painter.save()
        painter.translate(450, 285)
        painter.rotate(12 * sin(monotonic() * 4))
        self._draw_hand_diagram(painter, "OPEN", QRect(-85, -85, 170, 170))
        painter.restore()
        self._text(painter, 385, 58, "Your camera is active. Hold your hand in front of it.", 23)
        self._text(painter, 465, 55, "Press Space or click anywhere to continue →", 20, "#a3b6cd")

    def _lesson(self, painter: QPainter, gesture: dict):
        """Draw the pose sequence, directional cue, and desktop effect for a lesson."""
        self._text(painter, 45, 70, f"{gesture['icon']}   {gesture['name'].title()}", 37)
        frames = gesture["frames"]
        span = 570 // len(frames)
        for index, pose in enumerate(frames):
            x = 165 + index * span
            self._draw_hand_diagram(painter, pose, QRect(x + (span - 135) // 2, 145, 135, 155))
        self._text(painter, 308, 49, gesture["icon"], 37, "#48e7ff")
        hand = "Both hands" if gesture["hand"] == "both" else f"{gesture['hand'].title()} hand"
        self._text(painter, 356, 65, f"{hand} · {gesture['description']}", 24)
        name = gesture["name"]
        effect = f"Switches to {name}" if name.startswith("workspace ") else f"Action: {name}"
        self._text(painter, 421, 57, effect, 20, "#aeefae")
        self._text(painter, 488, 40, "← Back     ·     Space or → to continue     ·     Esc to skip", 16, "#a3b6cd")

    def _complete(self, painter: QPainter):
        """Draw the final page and its Start affordance."""
        self._text(painter, 80, 95, "You're ready!", 54)
        self._text(painter, 186, 60, "gestify will keep running in the background.", 24)
        self._text(painter, 255, 96, "Press Ctrl+C in the terminal to quit.\nTip: Run with --dev for advanced controls.", 20, "#a3b6cd")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#164a2f"))
        painter.drawRoundedRect(QRect(285, 394, 330, 64), 16, 16)
        self._text(painter, 394, 64, "Start gestify →", 25, "#c8ffdb")
