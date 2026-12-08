"""Drag an X11 window directly with a right-hand pinch."""

from concurrent.futures import ThreadPoolExecutor
from shutil import which

from Xlib import Xatom, display, error

from .action_executor import ActionExecutor, property_values, run_tool
from .gesture_engine import is_pinch, pinch_distance


class HandCursor:
    """Track a smoothed pinch position and move only the window grabbed at onset."""

    CAM_LEFT = 0.20
    CAM_RIGHT = 0.80
    CAM_TOP = 0.15
    CAM_BOTTOM = 0.85
    SMOOTH_FACTOR = 0.40
    PINCH_THRESHOLD = 0.045
    PINCH_RELEASE = 0.065
    PINCH_CONFIRM_FRAMES = 4

    def __init__(self):
        """Create a dedicated connection and a worker for bounded window moves."""
        self._display = display.Display()
        self._root = self._display.screen().root
        self._xdotool = which("xdotool")
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gestify-drag")
        self._pending = None
        self._target = None
        self._frames = 0
        self._position = None
        self._last_move = None
        self._offset = (0, 0)
        self._size = (1, 1)
        self._window_width = 1

    def _map_axis(self, value: float, old: float, low: float, high: float) -> float:
        """Crop the camera frame to its central control area and smooth movement."""
        mapped = max(0.0, min(1.0, (value - low) / (high - low)))
        return old + (mapped - old) * self.SMOOTH_FACTOR

    def _grab(self, x: int, y: int) -> None:
        """Capture a checked foreground client and keep its decorated-frame offset."""
        active = property_values(self._root, self._display, "_NET_ACTIVE_WINDOW", Xatom.WINDOW)
        if not len(active):
            return
        window_id = int(active[0])
        if ActionExecutor.is_protected(self._display, window_id):
            return
        window = self._display.create_resource_object("window", window_id)
        origin = self._root.translate_coords(window, 0, 0)
        extents = property_values(window, self._display, "_NET_FRAME_EXTENTS", Xatom.CARDINAL)
        left, right, top, _ = extents[:4] if len(extents) >= 4 else (0, 0, 0, 0)
        self._window_width = window.get_geometry().width + left + right
        self._last_move = origin.x - left, origin.y - top
        self._offset = self._last_move[0] - x, self._last_move[1] - y
        self._target = window_id

    def feed_frame(self, hand_results: list[dict], timestamp_ms: float) -> dict:
        """Update drag confirmation and return pending/active marker coordinates."""
        hand = next((h for h in hand_results if h["handedness"].lower() == "right"), None)
        if hand is None:
            self.reset()
            return {}
        if not self._frames and not is_pinch(hand, self.PINCH_THRESHOLD):
            self._position = None
            return {}
        if ((self._target is None and not is_pinch(hand, self.PINCH_THRESHOLD))
                or pinch_distance(hand) >= self.PINCH_RELEASE):
            self.reset()
            return {}
        try:
            return self._track_pinch(hand)
        except (error.XError, error.DisplayError, OSError):
            self.reset()
            return {}

    def _track_pinch(self, hand: dict) -> dict:
        """Advance the pinch and submit at most one move at a time."""
        index = hand["landmarks"][8]
        if self._position is None:
            geometry = self._root.get_geometry()
            self._size = geometry.width, geometry.height
            old_x = (index["x"] - self.CAM_LEFT) / (self.CAM_RIGHT - self.CAM_LEFT)
            old_y = (index["y"] - self.CAM_TOP) / (self.CAM_BOTTOM - self.CAM_TOP)
            self._position = max(0, min(1, old_x)), max(0, min(1, old_y))
        fx = self._map_axis(index["x"], self._position[0], self.CAM_LEFT, self.CAM_RIGHT)
        fy = self._map_axis(index["y"], self._position[1], self.CAM_TOP, self.CAM_BOTTOM)
        self._position = fx, fy
        width, height = self._size
        x, y = round(fx * (width - 1)), round(fy * (height - 1))
        self._frames += 1
        if self._frames == self.PINCH_CONFIRM_FRAMES and self._xdotool:
            if self._pending is not None and not self._pending.done():
                self._frames -= 1
            else:
                self._pending = None
                self._grab(x, y)
        if self._target is not None:
            if self._pending is not None and self._pending.done() and not self._pending.cancelled():
                outcome, self._pending = self._pending.result(), None
                if outcome is None:
                    self._target = None
                    return {"pinch": True, "drag_active": False, "x": x, "y": y}
            self._root.warp_pointer(x, y)
            self._display.flush()
            destination = (
                max(min(0, 80 - self._window_width), min(width - 80, x + self._offset[0])),
                max(0, min(height - 40, y + self._offset[1])),
            )
            if destination != self._last_move and (self._pending is None or self._pending.done()):
                self._pending = self._worker.submit(
                    run_tool, self._xdotool, "windowmove", str(self._target), *map(str, destination)
                )
                self._last_move = destination
        return {"pinch": True, "drag_active": self._target is not None, "x": x, "y": y}

    def reset(self):
        """Release the drag and cancel a move that has not started yet."""
        if self._pending is not None:
            self._pending.cancel()
        self._target = self._position = self._last_move = None
        self._frames = 0

    def close(self):
        """Release resources after any already running move finishes."""
        self.reset()
        self._worker.shutdown(cancel_futures=True)
        self._display.close()
