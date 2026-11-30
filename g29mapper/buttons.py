"""Button Mapper : boutons / croix du volant -> boutons Xbox."""
from __future__ import annotations

XBOX_BUTTONS = ["A", "B", "X", "Y", "LB", "RB", "BACK", "START", "GUIDE", "LS", "RS",
                "UP", "DOWN", "LEFT", "RIGHT"]
BUTTON_TARGETS = XBOX_BUTTONS + ["LT", "RT"]   # LT/RT = gâchette à fond (ex. frein à main)


class ButtonMapper:
    def map(self, buttons: list[bool], hat: tuple[int, int], mapping: dict[str, str],
            hat_to_dpad: bool = True) -> tuple[set[str], dict[str, float]]:
        pressed: set[str] = set()
        triggers: dict[str, float] = {}
        for idx, target in mapping.items():
            try:
                i = int(idx)
            except ValueError:
                continue
            if 0 <= i < len(buttons) and buttons[i]:
                if target in ("LT", "RT"):
                    triggers[target] = 1.0
                elif target in XBOX_BUTTONS:
                    pressed.add(target)
        if hat_to_dpad:
            hx, hy = hat
            if hy > 0: pressed.add("UP")
            if hy < 0: pressed.add("DOWN")
            if hx < 0: pressed.add("LEFT")
            if hx > 0: pressed.add("RIGHT")
        return pressed, triggers
