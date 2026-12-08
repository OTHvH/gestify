"""Recognize desktop gestures from geometry, motion, and short pose sequences."""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from math import dist


def _point(hand: dict, index: int) -> tuple[float, float, float]:
    """Return a landmark with vertical distances corrected for camera aspect ratio."""
    point = hand["landmarks"][index]
    return point["x"], point["y"] / hand.get("aspect", 1.0), point.get("z", 0.0)


def pinch_distance(hand: dict) -> float:
    """Measure thumb-to-index separation in units of camera width."""
    return dist(_point(hand, 4), _point(hand, 8))


def is_pinch(hand: dict, threshold: float) -> bool:
    """Detect thumb-index contact without treating a fully curled fist as a pinch."""
    palm = dist(_point(hand, 0), _point(hand, 9))
    index_reach = dist(_point(hand, 5), _point(hand, 8))
    return palm > 0 and index_reach > 0.38 * palm and pinch_distance(hand) < threshold


def _extended(hand: dict, base: int) -> float:
    """Score finger extension from straightness and outward reach without assuming upright palms."""
    wrist = _point(hand, 0)
    mcp, pip, dip, tip = (_point(hand, base + offset) for offset in range(4))
    length = dist(mcp, pip) + dist(pip, dip) + dist(dip, tip)
    if length <= 0:
        return 0.0
    ratio = dist(mcp, tip) / length
    reach = (dist(wrist, tip) - dist(wrist, pip)) / length
    return max(0.0, min(1.0, (ratio - 0.65) / 0.30, (reach + 0.02) / 0.28))


def _pose(hand: dict) -> tuple[str | None, float]:
    """Disambiguate four raised fingers from an open palm using thumb separation."""
    if is_pinch(hand, 0.045):
        return "PINCH", 1.0
    fingers = [_extended(hand, base) for base in (5, 9, 13, 17)]
    count = sum(value >= 0.5 for value in fingers)
    if any((value >= 0.5) != (index < count) for index, value in enumerate(fingers)):
        return None, 0.0
    confidence = min(max(value, 1 - value) for value in fingers)
    if count == 4:
        palm = dist(_point(hand, 5), _point(hand, 17))
        thumb_open = dist(_point(hand, 4), _point(hand, 5)) > 0.85 * palm
        return ("OPEN" if thumb_open else "NUMBER_4"), confidence
    return ("FIST", "POINT", "NUMBER_2", "NUMBER_3")[count], confidence


@dataclass
class _HandHistory:
    """Track one hand's stable poses and time-bounded lateral movement."""

    pose: str | None = None
    since: float = 0.0
    previous: str | None = None
    changed_at: float = 0.0
    observed_at: float = 0.0
    swipe: str | None = None
    swipe_at: float = 0.0
    open_points: deque = field(default_factory=deque)

    def update(self, pose: str | None, hand: dict, now: float) -> None:
        """Track an open-palm swipe or a transition from a deliberately held endpoint."""
        if pose is None:
            return
        self.observed_at = now
        if pose != self.pose:
            if now - self.since >= 100 or now - self.changed_at > 350:
                self.previous = self.pose
            self.pose, self.since, self.changed_at = pose, now, now
            self.open_points.clear()
            self.swipe = None
        if pose != "OPEN":
            return
        wrist = hand["landmarks"][0]
        x, y = wrist["x"], wrist["y"]
        while self.open_points and now - self.open_points[0][0] > 500:
            self.open_points.popleft()
        for _, start_x, start_y in self.open_points:
            dx = x - start_x
            if abs(dx) >= 0.16 and abs(y - start_y) < abs(dx) * 0.65:
                self.swipe = "next" if dx > 0 else "prev"
                self.swipe_at = now
                break
        self.open_points.append((now, x, y))


class GestureEngine:
    """Recognize configured one-shot gestures without a trained gesture model."""

    CONFIRM_FRAMES = 5
    MIN_CONFIDENCE = 0.70
    GRACE_FRAMES = 1
    COOLDOWN_MS = 700

    def __init__(self, gestures: list[dict]):
        """Index all one-shot definitions and initialize confirmation state."""
        self._gestures = [gesture for gesture in gestures if gesture["action"] != "realtime_drag"]
        self._buffer = deque(maxlen=self.CONFIRM_FRAMES)
        self._last_fired: dict[str, float] = {}
        self._on_gesture_cb: Callable[[str, float, float], None] | None = None
        self._history: dict[str, _HandHistory] = {}
        self._held: str | None = None
        self._absent_frames = 0
        self.prediction: tuple[str | None, float] = (None, 0.0)

    @property
    def gate_frames(self) -> int:
        """Return the number of frames currently contributing to confirmation."""
        return len(self._buffer)

    def set_callback(self, callback: Callable[[str, float, float], None]) -> None:
        """Set the callback invoked on confirmation with name, confidence, and time."""
        self._on_gesture_cb = callback

    def reset(self):
        """Clear pose history and rearm gestures without discarding cooldowns."""
        self._history.clear()
        self._buffer.clear()
        self._held = None
        self._absent_frames = 0
        self.prediction = (None, 0.0)

    def feed_frame(self, hand_results: list[dict], timestamp_ms: float) -> list[str]:
        """Apply the confidence gate and fire a gesture only once per hold."""
        name, confidence = self.prediction = self._classify(hand_results, timestamp_ms)
        if name is None:
            self._buffer.clear()
            self._absent_frames += 1
            if self._absent_frames > self.GRACE_FRAMES:
                self._held = None
            return []
        self._absent_frames = 0
        if self._buffer and (self._buffer[-1][0] != name or timestamp_ms - self._buffer[-1][2] > 300):
            self._buffer.clear()
        if name == self._held:
            return []
        self._buffer.append((name, confidence, timestamp_ms))
        if len(self._buffer) < self.CONFIRM_FRAMES:
            return []
        strong = sum(score >= self.MIN_CONFIDENCE for _, score, _ in self._buffer)
        if (strong < self.CONFIRM_FRAMES - self.GRACE_FRAMES
                or timestamp_ms - self._last_fired.get(name, float("-inf")) < self.COOLDOWN_MS):
            return []
        average = sum(score for _, score, _ in self._buffer) / len(self._buffer)
        self._buffer.clear()
        self._last_fired[name] = timestamp_ms
        self._held = name
        if self._on_gesture_cb is not None:
            self._on_gesture_cb(name, average, timestamp_ms)
        return [name]

    def _classify(self, hands: list[dict], now: float) -> tuple[str | None, float]:
        """Evaluate geometry and prioritize two-hand poses and swipes over size changes."""
        observed = {hand["handedness"].lower(): hand for hand in hands}
        poses = {side: _pose(hand) for side, hand in observed.items()}
        for side, history in list(self._history.items()):
            if side not in observed or now - history.observed_at > 250:
                del self._history[side]
        for side, (pose, _) in poses.items():
            self._history.setdefault(side, _HandHistory(since=now)).update(pose, observed[side], now)

        candidates = []
        for gesture in self._gestures:
            side = gesture["hand"]
            frames = gesture["frames"]
            if side == "both":
                if all(poses.get(hand, (None,))[0] == frames[-1] for hand in ("left", "right")):
                    candidates.append((4, min(poses[hand][1] for hand in ("left", "right")), gesture["name"]))
                continue
            pose, confidence = poses.get(side, (None, 0.0))
            if pose != frames[-1]:
                continue
            history = self._history[side]
            params = gesture["action_params"]
            if "direction" in params:
                if history.swipe == params["direction"] and now - history.swipe_at <= 650:
                    candidates.append((3, confidence, gesture["name"]))
            elif gesture["action"] == "window_position" or pose == "POINT":
                origin, tip = _point(observed[side], 5), _point(observed[side], 8)
                dx, dy = tip[0] - origin[0], tip[1] - origin[1]
                if params.get("position") == "top_left":
                    matches = dx < 0 and dy < 0 and 0.40 < abs(dx) / abs(dy) < 2.5
                elif params.get("position") == "bottom_left":
                    matches = dx < 0 and dy > 0 and 0.40 < abs(dx) / abs(dy) < 2.5
                else:
                    matches = dy < 0 and abs(dx) < 0.35 * -dy
                if matches:
                    candidates.append((2, confidence, gesture["name"]))
            elif frames[0] != frames[-1]:
                if history.previous == frames[0] and 140 <= now - history.changed_at <= 520:
                    candidates.append((1, confidence, gesture["name"]))
            else:
                candidates.append((2, confidence, gesture["name"]))
        _, confidence, name = max(candidates, default=(0, 0.0, None))
        return name, confidence
