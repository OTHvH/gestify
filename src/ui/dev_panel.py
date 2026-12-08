"""An opt-in diagnostics HUD with no training or editing features."""

import json
from collections import deque
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget


class DevPanel(QWidget):
    """Show recognition, confirmation progress, frame rate, and recent actions."""

    _POSITION = Path.home() / ".config/gestify/dev_panel_pos.json"

    def __init__(self, shutdown_callback: Callable[[], None]):
        """Build the panel and restore its last valid position."""
        super().__init__(flags=Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("gestify — diagnostics")
        self.setMinimumWidth(310)
        self.setStyleSheet("DevPanel { background: #191d2c; } QLabel { color: white; }")
        self._offset: QPoint | None = None
        self._prediction = QLabel("Prediction: —")
        self._confidence = QProgressBar()
        self._gate = QLabel("Gate: 0 frames · FPS: —")
        self._recent = QLabel("No actions yet")
        for label in (self._prediction, self._gate, self._recent):
            label.setTextFormat(Qt.TextFormat.PlainText)
        self._actions = deque(maxlen=5)
        quit_button = QPushButton("✕ QUIT")
        quit_button.setStyleSheet("background: #9c2635; color: white; padding: 6px;")
        quit_button.clicked.connect(shutdown_callback)
        layout = QVBoxLayout(self)
        for widget in (self._prediction, self._confidence, self._gate, self._recent, quit_button):
            layout.addWidget(widget)
        self._restore_position()

    def update_status(self, name: str | None, confidence: float, frames: int, total: int, fps: float):
        """Refresh the live prediction, confidence, gate count and camera FPS."""
        self._prediction.setText(f"Prediction: {name or '—'}")
        self._confidence.setValue(round(confidence * 100))
        self._gate.setText(f"Gate: {frames}/{total} · FPS: {fps:.1f}")

    def log_action(self, name: str, action: str, confidence: float):
        """Add one fired binding to the five-item history."""
        self._actions.appendleft(f"{name} → {action} ({confidence:.0%})")
        self._recent.setText("\n".join(self._actions))

    def _restore_position(self):
        """Restore saved coordinates only if the panel will still be reachable."""
        fallback = QApplication.primaryScreen().availableGeometry().topLeft() + QPoint(24, 24)
        try:
            x, y = json.loads(self._POSITION.read_text())
            position = QPoint(int(x), int(y))
        except (OSError, ValueError, TypeError, OverflowError):
            position = fallback
        self.move(position if QApplication.screenAt(position + QPoint(20, 20)) else fallback)

    def mousePressEvent(self, event):
        """Start dragging from the panel background."""
        if event.button() == Qt.MouseButton.LeftButton:
            self._offset = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        """Move the panel with the mouse while dragging."""
        if self._offset is not None:
            self.move(event.globalPosition().toPoint() - self._offset)

    def mouseReleaseEvent(self, event):
        """Commit the new coordinates under the user's configuration directory."""
        if self._offset is None:
            return
        self._offset = None
        try:
            self._POSITION.parent.mkdir(parents=True, exist_ok=True)
            self._POSITION.write_text(json.dumps([self.x(), self.y()]))
        except OSError as exc:
            print(f"[gestify] Could not save HUD position: {exc}", flush=True)
