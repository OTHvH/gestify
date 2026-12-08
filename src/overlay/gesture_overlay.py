"""Draw a transparent, click-through hand skeleton and pinch feedback."""

from math import sin
from time import monotonic

from PyQt6.QtCore import QPoint, QPointF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QApplication, QWidget
from Xlib import X, Xatom, display, error
from Xlib.ext import shape
from Xlib.protocol import event

from core.action_executor import ActionExecutor, run_tool
from core.hand_tracker import CONNECTIONS


class GestureOverlay(QWidget):
    """Keep feedback above the primary X11 screen without accepting focus or input."""

    def __init__(self):
        """Create a translucent tool window and initialize an empty drawing."""
        super().__init__(flags=(
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        ))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_X11NetWmWindowTypeNotification)
        self._hands = []
        self._cursor = {}
        screen = QApplication.primaryScreen()
        self.setGeometry(screen.geometry())
        screen.geometryChanged.connect(self.setGeometry)

    def showEvent(self, show_event):
        """Restore screen geometry, register the window, and schedule X11 pinning."""
        super().showEvent(show_event)
        self.setGeometry(QApplication.primaryScreen().geometry())
        ActionExecutor.register_own_window(int(self.winId()))
        QTimer.singleShot(0, self._pin)

    def _pin(self):
        """Empty the input shape and pin the overlay with an EWMH desktop message."""
        window_id = int(self.winId())
        connection = None
        try:
            connection = display.Display()
            window = connection.create_resource_object("window", window_id)
            root = connection.screen().root
            if connection.has_extension("SHAPE"):
                window.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [])
            desktop = connection.intern_atom("_NET_WM_DESKTOP")
            window.change_property(desktop, Xatom.CARDINAL, 32, [0xFFFFFFFF])
            message = event.ClientMessage(window=window, client_type=desktop, data=(32, [0xFFFFFFFF, 1, 0, 0, 0]))
            mask = X.SubstructureRedirectMask | X.SubstructureNotifyMask
            root.send_event(message, event_mask=mask)
            skip_taskbar = connection.intern_atom("_NET_WM_STATE_SKIP_TASKBAR")
            skip_pager = connection.intern_atom("_NET_WM_STATE_SKIP_PAGER")
            state = event.ClientMessage(
                window=window, client_type=connection.intern_atom("_NET_WM_STATE"),
                data=(32, [1, skip_taskbar, skip_pager, 1, 0]),
            )
            root.send_event(state, event_mask=mask)
            connection.sync()
        except (error.XError, error.DisplayError, OSError):
            run_tool("xdotool", "set_desktop_for_window", str(window_id), "4294967295")
        finally:
            if connection is not None:
                connection.close()

    def update_hands(self, hands: list[dict], frame_w: int, frame_h: int):
        """Store normalized mirrored coordinates for the next paint."""
        self._hands = hands
        self.update()

    def update_cursor_state(self, state: dict):
        """Store the latest pending or active pinch marker."""
        self._cursor = state
        self.update()

    def paintEvent(self, paint_event):
        """Render both skeletons and the pulsing drag marker."""
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            for hand in self._hands:
                points = [QPointF(p["x"] * self.width(), p["y"] * self.height()) for p in hand["landmarks"]]
                color = QColor("#48e7ff" if hand["handedness"].lower() == "right" else "#b8fb51")
                painter.setPen(QPen(color, 2))
                for start, end in CONNECTIONS:
                    painter.drawLine(points[start], points[end])
                painter.setBrush(color)
                for index in (0, 4, 8, 12, 16, 20):
                    painter.drawEllipse(points[index], 3, 3)
            if self._cursor.get("pinch"):
                active = self._cursor["drag_active"]
                ratio = self.devicePixelRatioF()
                position = self.mapFromGlobal(QPoint(round(self._cursor["x"] / ratio), round(self._cursor["y"] / ratio)))
                color = QColor("#56ff88" if active else "#ffd64a")
                color.setAlpha(round(195 + 40 * sin(monotonic() * 9)))
                painter.setPen(QPen(color, 3))
                painter.setBrush(color if active else Qt.BrushStyle.NoBrush)
                painter.drawEllipse(position, 18 if active else 14, 18 if active else 14)
        finally:
            painter.end()
