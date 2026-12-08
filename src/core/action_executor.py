"""Send window-manager and pointer commands to the local X11 display."""

import subprocess
from shutil import which

from ewmh import EWMH
from Xlib import X, Xatom, Xutil, display, error
from Xlib.ext import xtest
from Xlib.protocol import event


def run_tool(*args: str) -> str | None:
    """Run a bounded X11 command; return stdout or None on failure."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=1, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def property_values(window, connection, name, kind):
    """Read an X11 property, treating a missing property as an empty sequence."""
    prop = window.get_full_property(connection.intern_atom(name), kind)
    return () if prop is None else prop.value


class ActionExecutor:
    """Execute one-shot commands against validated window IDs."""

    SCREEN_W = 1920
    SCREEN_H = 1080
    _OUR_WINDOW_IDS: set[int] = set()
    _DESKTOP_WINDOW_IDS: set[int] = set()
    _DESKTOP_CLASSES = {"xfdesktop", "nautilus-desktop", "org.gnome.nautilusdesktop",
                        "pcmanfm-desktop", "pcmanfm-qt-desktop"}
    WINDOW_POSITION_PRESETS = {
        "top_left": (0, 0, 0.5, 0.5), "top_right": (0.5, 0, 0.5, 0.5),
        "bottom_left": (0, 0.5, 0.5, 0.5), "bottom_right": (0.5, 0.5, 0.5, 0.5),
        "left": (0, 0, 0.5, 1), "right": (0.5, 0, 0.5, 1),
        "maximize": (0, 0, 1, 1), "center": (0.25, 0.1, 0.5, 0.8),
    }

    def __init__(self):
        """Create an X connection for serialized one-shot execution."""
        self._display = display.Display()
        self._root = self._display.screen().root
        self._ewmh = EWMH(_display=self._display)
        self._last_known_window_id: str | None = None
        self._xdotool = which("xdotool")
        self._wmctrl = which("wmctrl")
        self._handlers = {
            "switch_workspace": self._do_switch_workspace,
            "window_position": self._do_window_position,
            "window_bigger": self._do_window_bigger,
            "window_smaller": self._do_window_smaller,
            "hide_windows": self._do_hide_windows,
            "close_window": self._do_close_window,
            "click": self._do_click,
            "right_click": self._do_right_click,
        }

    @classmethod
    def register_own_window(cls, window_id: int) -> None:
        """Protect a gestify window from desktop actions and dragging."""
        cls._OUR_WINDOW_IDS.add(window_id)

    @classmethod
    def is_protected(cls, connection, window_id: int) -> bool:
        """Identify roots, gestify windows, desktop surfaces, and invalid clients."""
        if not 0 < window_id <= 0xFFFFFFFF:
            return True
        if window_id in cls._OUR_WINDOW_IDS or window_id in cls._DESKTOP_WINDOW_IDS:
            return True
        if any(window_id == connection.screen(index).root.id for index in range(connection.screen_count())):
            return True
        window = connection.create_resource_object("window", window_id)
        try:
            window.get_attributes()
            types = property_values(window, connection, "_NET_WM_WINDOW_TYPE", Xatom.ATOM)
            classes = window.get_wm_class() or ()
        except error.XError:
            return True
        protected_types = ("_NET_WM_WINDOW_TYPE_DESKTOP", "_NET_WM_WINDOW_TYPE_DOCK",
                           "_NET_WM_WINDOW_TYPE_NOTIFICATION")
        return (any(connection.intern_atom(name) in types for name in protected_types)
                or any(name.casefold() in cls._DESKTOP_CLASSES for name in classes))

    def _detect_and_blacklist_desktop_windows(self) -> None:
        """Record Xfce desktop windows discovered by xdotool."""
        result = self._xdo("search", "--class", "^Xfdesktop$")
        self._DESKTOP_WINDOW_IDS.update(int(value) for value in (result or "").split() if value.isascii() and value.isdecimal())

    def notify_active_window(self, wid_str: str) -> None:
        """Cache a valid focused client ID, ignoring desktop and gestify windows."""
        try:
            window_id = int(wid_str, 16 if wid_str.lower().startswith("0x") else 10)
            if not self.is_protected(self._display, window_id):
                self._last_known_window_id = str(window_id)
        except (ValueError, AttributeError, error.XError, error.DisplayError, OSError):
            return

    def poll_active_window(self):
        """Sample the active client for use when a gestify window takes focus."""
        window_id = self._current_window_id()
        if window_id is not None:
            self.notify_active_window(window_id)

    def _current_window_id(self) -> str | None:
        """Read focus via xdotool, using EWMH when the command is unavailable."""
        current = self._xdo("getactivewindow")
        if current:
            return current
        values = property_values(self._root, self._display, "_NET_ACTIVE_WINDOW", Xatom.WINDOW)
        return str(values[0]) if len(values) else None

    def _get_active_window_id(self) -> str | None:
        """Prefer the current usable window; revalidate the cached fallback."""
        self.poll_active_window()
        fallback = self._last_known_window_id
        if fallback is not None and self.is_protected(self._display, int(fallback)):
            self._last_known_window_id = None
        return self._last_known_window_id

    def _xdo(self, *args: str) -> str | None:
        """Run xdotool if it is installed."""
        return run_tool(self._xdotool, *args) if self._xdotool else None

    def _wm(self, *args: str) -> str | None:
        """Run wmctrl if it is installed."""
        return run_tool(self._wmctrl, *args) if self._wmctrl else None

    def execute(self, name: str, action: str, params: dict, timestamp_ms: float) -> bool:
        """Dispatch a binding and report whether it sent the requested action."""
        handler = self._handlers.get(action)
        if handler is None:
            return False
        try:
            return handler(params)
        except (OSError, error.XError, error.DisplayError, ValueError, TypeError, KeyError) as exc:
            print(f"[gestify] {name}: {exc}", flush=True)
            return False

    def _desktop_property(self, name: str, default: int) -> int:
        """Read a numeric desktop property with a default for missing values."""
        values = property_values(self._root, self._display, name, Xatom.CARDINAL)
        return int(values[0]) if len(values) else default

    def _do_switch_workspace(self, params: dict) -> bool:
        """Wrap next and previous across configured workspaces; respect numbered bounds."""
        current = self._desktop_property("_NET_CURRENT_DESKTOP", 0)
        count = self._desktop_property("_NET_NUMBER_OF_DESKTOPS", 0)
        if count < 1:
            return False
        direction = params.get("direction")
        if direction in ("next", "prev"):
            target = (current + (1 if direction == "next" else -1)) % count
        else:
            target = int(params["workspace"]) - 1
        if not 0 <= target < count:
            return False
        return self._xdo("set_desktop", str(target)) is not None or self._wm("-s", str(target)) is not None

    def _workarea(self) -> tuple[int, int, int, int]:
        """Read the current workspace's usable rectangle, or the live root size."""
        values = property_values(self._root, self._display, "_NET_WORKAREA", Xatom.CARDINAL)
        start = self._desktop_property("_NET_CURRENT_DESKTOP", 0) * 4
        if len(values) >= start + 4 and values[start + 2] and values[start + 3]:
            return tuple(map(int, values[start:start + 4]))
        geometry = self._root.get_geometry()
        return 0, 0, geometry.width, geometry.height

    def _do_window_position(self, params: dict) -> bool:
        """Snap the current client to a fraction of the work area."""
        window_id = self._get_active_window_id()
        if window_id is None:
            return False
        left, top, width, height = self._workarea()
        x, y, w, h = self.WINDOW_POSITION_PRESETS[params["position"]]
        geometry = tuple(map(str, (left + int(x * width), top + int(y * height), int(w * width), int(h * height))))
        target = ("-i", "-r", hex(int(window_id)))
        self._wm(*target, "-b", "remove,maximized_vert,maximized_horz")
        if self._wm(*target, "-e", ",".join(("0", *geometry))) is not None:
            return True
        return (self._xdo("windowmove", window_id, *geometry[:2]) is not None
                and self._xdo("windowsize", window_id, *geometry[2:]) is not None)

    def _resize(self, delta: int) -> bool:
        """Resize the same checked client on both axes within the work area."""
        window_id = self._get_active_window_id()
        if window_id is None:
            return False
        window = self._display.create_resource_object("window", int(window_id))
        geometry = window.get_geometry()
        _, _, max_width, max_height = self._workarea()
        width = min(max_width, max(160, geometry.width + delta))
        height = min(max_height, max(120, geometry.height + delta))
        target = ("-i", "-r", hex(int(window_id)))
        self._wm(*target, "-b", "remove,maximized_vert,maximized_horz")
        return (self._xdo("windowsize", window_id, str(width), str(height)) is not None
                or self._wm(*target, "-e", f"0,-1,-1,{width},{height}") is not None)

    def _do_window_bigger(self, params: dict) -> bool:
        """Grow the active client by 100 pixels on each axis."""
        return self._resize(100)

    def _do_window_smaller(self, params: dict) -> bool:
        """Shrink the active client by 100 pixels on each axis."""
        return self._resize(-100)

    def _do_hide_windows(self, params: dict) -> bool:
        """Iconify ordinary windows on the current workspace and sticky windows."""
        current = self._desktop_property("_NET_CURRENT_DESKTOP", 0)
        windows = property_values(self._root, self._display, "_NET_CLIENT_LIST", Xatom.WINDOW)
        changed = False
        for window_id in windows:
            if self.is_protected(self._display, int(window_id)):
                continue
            window = self._display.create_resource_object("window", int(window_id))
            try:
                workspaces = property_values(window, self._display, "_NET_WM_DESKTOP", Xatom.CARDINAL)
                if not len(workspaces) or workspaces[0] not in (current, 0xFFFFFFFF):
                    continue
                message = event.ClientMessage(
                    window=window, client_type=self._display.intern_atom("WM_CHANGE_STATE"),
                    data=(32, [Xutil.IconicState, 0, 0, 0, 0]),
                )
                self._root.send_event(message, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
                changed = True
            except error.BadWindow:
                continue
        self._display.flush()
        return changed

    def _do_close_window(self, params: dict) -> bool:
        """Ask the window manager to close an eligible focused client."""
        window_id = self._get_active_window_id()
        if window_id is None:
            return False
        self._ewmh.setCloseWindow(self._display.create_resource_object("window", int(window_id)))
        self._display.flush()
        return True

    def _button(self, button: int) -> bool:
        """Send a complete XTEST click at the current pointer."""
        if not self._display.has_extension("XTEST"):
            return False
        xtest.fake_input(self._display, X.ButtonPress, button)
        xtest.fake_input(self._display, X.ButtonRelease, button)
        self._display.flush()
        return True

    def _do_click(self, params: dict) -> bool:
        """Send a primary mouse click."""
        return self._button(1)

    def _do_right_click(self, params: dict) -> bool:
        """Send a secondary mouse click."""
        return self._button(3)

    def close(self):
        """Release the worker's X connection."""
        self._display.close()
