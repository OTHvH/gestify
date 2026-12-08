"""gestify — hand gesture desktop control."""

import argparse
import json
import os
import signal
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from shutil import which
from threading import Semaphore
from time import perf_counter


def _check_dependencies():
    """Warn when optional command-line backends are missing."""
    for tool, functions in (
        ("xdotool", "drag is unavailable; workspace and resize actions use wmctrl"),
        ("wmctrl", "snap, workspace and resize actions use xdotool"),
    ):
        if not which(tool):
            print(f"[gestify] Warning: {tool} is missing; {functions}.", file=sys.stderr)


def _load_gestures() -> list[dict]:
    """Read the built-in gesture definitions relative to this installation."""
    path = Path(__file__).resolve().parents[1] / "data/default_gestures.json"
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    """Wire the X11 application, optional guide and diagnostics, and camera worker."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dev", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--device", type=int, default=0, help="Camera index (default: 0)")
    parser.add_argument("--no-welcome", action="store_true", help="Skip the first-run guide for this launch")
    args = parser.parse_args()
    if not os.environ.get("DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland":
        print("[gestify] An X11 desktop session is required.", file=sys.stderr)
        return 1
    _check_dependencies()
    try:
        from PyQt6.QtCore import QThread, QTimer, pyqtSignal
        from PyQt6.QtWidgets import QApplication
        from Xlib import display, error

        from core.action_executor import ActionExecutor
        from core.gesture_engine import GestureEngine
        from core.hand_cursor import HandCursor
        from ui.welcome_screen import WELCOME_MARKER, WelcomeScreen

        gestures = _load_gestures()
    except (ImportError, OSError, ValueError) as exc:
        print(f"[gestify] Startup failed: {exc}. See README.md for installation.", file=sys.stderr)
        return 1
    try:
        display.Display().close()
    except (error.DisplayError, OSError) as exc:
        print(f"[gestify] Cannot connect to the X11 display: {exc}", file=sys.stderr)
        return 1

    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    if app.platformName() != "xcb":
        print("[gestify] Qt must use the xcb platform.", file=sys.stderr)
        return 1

    try:
        from core.camera import CameraCapture
        from core.hand_tracker import HandTracker
        from overlay.gesture_overlay import GestureOverlay
    except ImportError as exc:
        print(f"[gestify] Camera or overlay dependencies are missing: {exc}", file=sys.stderr)
        return 1

    class TrackerThread(QThread):
        """Publish the latest camera observations without filling the Qt event queue."""

        hands_updated = pyqtSignal(list, int, int, float, float)
        failed = pyqtSignal(str)
        ready = pyqtSignal()

        def __init__(self, device: int):
            """Set the camera index and allow at most one frame awaiting delivery."""
            super().__init__()
            self.device = device
            self.frame_slot = Semaphore(1)

        def run(self):
            """Detect landmarks on the worker, then release the camera and model."""
            try:
                # Initialize the detector first so a model download never holds the camera.
                tracker = HandTracker()
                try:
                    if self.isInterruptionRequested():
                        return
                    with CameraCapture(self.device) as camera:
                        self.ready.emit()
                        previous = perf_counter()
                        fps = 0.0
                        while not self.isInterruptionRequested():
                            frame = camera.read()
                            hands = tracker.process(frame)
                            now = perf_counter()
                            instantaneous = 1 / max(0.001, now - previous)
                            fps += (instantaneous - fps) * 0.12
                            previous = now
                            if self.frame_slot.acquire(blocking=False):
                                height, width = frame.shape[:2]
                                self.hands_updated.emit(hands, width, height, now * 1000, fps)
                finally:
                    tracker.close()
            except Exception as exc:
                if not self.isInterruptionRequested():
                    self.failed.emit(str(exc))

    executor = ActionExecutor()
    actions = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gestify-actions")
    hand_cursor = HandCursor()
    engine = GestureEngine(gestures)
    overlay = GestureOverlay()
    tracker_thread = TrackerThread(args.device)
    bindings = {g["name"]: g for g in gestures}
    actions_enabled = args.no_welcome or WELCOME_MARKER.exists()
    guide = None
    dev_panel = None
    poll = None
    closing = False

    def _shutdown():
        """Request Qt shutdown; the finally block joins the camera and action workers."""
        app.quit()

    def _on_gesture(name: str, confidence: float, timestamp_ms: float):
        """Dispatch a confirmed binding without blocking paint or frame processing."""
        gesture = bindings[name]
        actions.submit(executor.execute, name, gesture["action"], gesture["action_params"], timestamp_ms)
        if dev_panel is not None:
            dev_panel.log_action(name, gesture["action"], confidence)

    def _poll_active_window():
        """Refresh the fallback on a background worker every two seconds."""
        nonlocal poll
        if not closing and (poll is None or poll.done()):
            poll = actions.submit(executor.poll_active_window)

    def _enable_actions():
        """Enable the controls only after the welcome guide has been dismissed."""
        nonlocal actions_enabled
        engine.reset()
        actions_enabled = True
        if dev_panel is not None:
            dev_panel.show()

    def _camera_ready():
        """Show the overlay and any requested UI only after opening the camera."""
        nonlocal guide
        overlay.show()
        if not actions_enabled:
            guide = WelcomeScreen(gestures, _enable_actions)
            ActionExecutor.register_own_window(int(guide.winId()))
            guide.showFullScreen()
        elif dev_panel is not None:
            dev_panel.show()
        print("[gestify] running — Ctrl+C to quit", flush=True)

    def _camera_failed(message: str):
        """Report a camera or detector failure and exit with an error status."""
        print(f"[gestify] {message}", file=sys.stderr, flush=True)
        app.exit(1)

    def _on_hands_updated(hands: list[dict], width: int, height: int, timestamp_ms: float, fps: float):
        """Draw the latest observations and give an active pinch exclusive action control."""
        try:
            if closing or not actions_enabled:
                return
            overlay.update_hands(hands, width, height)
            state = hand_cursor.feed_frame(hands, timestamp_ms)
            overlay.update_cursor_state(state)
            if state.get("drag_active"):
                engine.reset()
            elif not state.get("pinch"):
                engine.feed_frame(hands, timestamp_ms)
            if dev_panel is not None:
                dev_panel.update_status(*engine.prediction, engine.gate_frames, engine.CONFIRM_FRAMES, fps)
        finally:
            tracker_thread.frame_slot.release()

    def _on_signal(signum, frame):
        """Handle Ctrl+C and SIGTERM on the main thread."""
        _shutdown()

    if args.dev:
        from ui.dev_panel import DevPanel

        dev_panel = DevPanel(shutdown_callback=_shutdown)
        ActionExecutor.register_own_window(int(dev_panel.winId()))
        print("[gestify] DEV MODE — advanced controls active", flush=True)
    else:
        print("[gestify] tip: run with --dev for advanced controls", flush=True)

    engine.set_callback(_on_gesture)
    tracker_thread.hands_updated.connect(_on_hands_updated)
    tracker_thread.ready.connect(_camera_ready)
    tracker_thread.failed.connect(_camera_failed)
    handlers = {sig: signal.signal(sig, _on_signal) for sig in (signal.SIGINT, signal.SIGTERM)}
    keepalive = QTimer(app)
    keepalive.timeout.connect(lambda: None)
    keepalive.start(200)
    window_poll = QTimer(app)
    window_poll.timeout.connect(_poll_active_window)
    window_poll.start(2000)
    actions.submit(executor._detect_and_blacklist_desktop_windows)
    _poll_active_window()
    try:
        tracker_thread.start()
        return app.exec()
    finally:
        closing = True
        window_poll.stop()
        tracker_thread.requestInterruption()
        hand_cursor.close()
        actions.shutdown(cancel_futures=True)
        executor.close()
        tracker_thread.wait()
        for sig, previous in handlers.items():
            signal.signal(sig, previous)


if __name__ == "__main__":
    raise SystemExit(main())
