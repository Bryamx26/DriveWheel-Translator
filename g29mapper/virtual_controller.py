"""Virtual Controller : émission vers une manette Xbox 360 virtuelle (ViGEmBus via vgamepad)."""
from __future__ import annotations

from dataclasses import dataclass, field

from .utils import clamp


@dataclass
class PadState:
    lx: float = 0.0
    ly: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    lt: float = 0.0
    rt: float = 0.0
    buttons: set[str] = field(default_factory=set)


class NullController:
    """Aucune sortie : mode aperçu et tests."""
    name = "Aperçu (aucune manette virtuelle)"

    def __init__(self) -> None:
        self.last = PadState()

    def send(self, state: PadState) -> None:
        self.last = state

    def neutral(self) -> None:
        self.last = PadState()

    def close(self) -> None:
        pass


class VGamepadController:
    name = "Manette Xbox 360 virtuelle"

    def __init__(self) -> None:
        import vgamepad as vg  # nécessite le pilote ViGEmBus
        b = vg.XUSB_BUTTON
        self._map = {
            "A": b.XUSB_GAMEPAD_A, "B": b.XUSB_GAMEPAD_B, "X": b.XUSB_GAMEPAD_X, "Y": b.XUSB_GAMEPAD_Y,
            "LB": b.XUSB_GAMEPAD_LEFT_SHOULDER, "RB": b.XUSB_GAMEPAD_RIGHT_SHOULDER,
            "BACK": b.XUSB_GAMEPAD_BACK, "START": b.XUSB_GAMEPAD_START, "GUIDE": b.XUSB_GAMEPAD_GUIDE,
            "LS": b.XUSB_GAMEPAD_LEFT_THUMB, "RS": b.XUSB_GAMEPAD_RIGHT_THUMB,
            "UP": b.XUSB_GAMEPAD_DPAD_UP, "DOWN": b.XUSB_GAMEPAD_DPAD_DOWN,
            "LEFT": b.XUSB_GAMEPAD_DPAD_LEFT, "RIGHT": b.XUSB_GAMEPAD_DPAD_RIGHT,
        }
        self.pad = vg.VX360Gamepad()
        self._pressed: set[str] = set()

    def send(self, s: PadState) -> None:
        for name in s.buttons - self._pressed:
            self.pad.press_button(button=self._map[name])
        for name in self._pressed - s.buttons:
            self.pad.release_button(button=self._map[name])
        self._pressed = set(s.buttons)
        self.pad.left_joystick_float(x_value_float=clamp(s.lx, -1, 1), y_value_float=clamp(s.ly, -1, 1))
        self.pad.right_joystick_float(x_value_float=clamp(s.rx, -1, 1), y_value_float=clamp(s.ry, -1, 1))
        self.pad.left_trigger_float(value_float=clamp(s.lt, 0, 1))
        self.pad.right_trigger_float(value_float=clamp(s.rt, 0, 1))
        self.pad.update()

    def neutral(self) -> None:
        self._pressed = set()
        self.pad.reset()
        self.pad.update()

    def close(self) -> None:
        try:
            self.neutral()
        except Exception:
            pass
