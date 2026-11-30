"""Input Manager : lecture du volant physique via pygame/SDL."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

# Continuer à lire le volant quand le jeu a le focus.
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

# Périphériques à ne jamais prendre comme volant (dont notre propre manette virtuelle).
VIRTUAL_HINTS = ("xbox", "x-box", "xinput", "virtual", "vigem")


class WheelDisconnected(Exception):
    pass


@dataclass
class RawInput:
    axes: list[float] = field(default_factory=list)
    buttons: list[bool] = field(default_factory=list)
    hat: tuple[int, int] = (0, 0)
    touched: set[int] = field(default_factory=set)   # axes ayant déjà renvoyé une vraie valeur

    def axis(self, i: int) -> float | None:
        if 0 <= i < len(self.axes) and i in self.touched:
            return self.axes[i]
        return None


class InputManager:
    def __init__(self, name_filter: str = "G29"):
        self.name_filter = name_filter
        self.pg = None
        self.joy = None
        self.name = ""
        self._touched: set[int] = set()

    def start(self) -> None:
        import pygame
        self.pg = pygame
        pygame.init()
        pygame.joystick.init()

    @property
    def connected(self) -> bool:
        return self.joy is not None

    def list_devices(self) -> list[str]:
        pg = self.pg
        return [pg.joystick.Joystick(i).get_name() for i in range(pg.joystick.get_count())]

    def connect(self) -> bool:
        pg = self.pg
        pg.event.pump()
        target = self.name_filter.lower().strip()
        for i in range(pg.joystick.get_count()):
            j = pg.joystick.Joystick(i)
            name = j.get_name()
            low = name.lower()
            if any(h in low for h in VIRTUAL_HINTS):
                continue
            if target and target not in low:
                continue
            j.init()
            self.joy, self.name, self._touched = j, name, set()
            return True
        return False

    def disconnect(self) -> None:
        self.joy, self.name, self._touched = None, "", set()

    def poll(self) -> RawInput:
        if self.joy is None:
            raise WheelDisconnected("aucun volant")
        pg = self.pg
        try:
            iid = self.joy.get_instance_id()
            for ev in pg.event.get():
                if ev.type == pg.JOYDEVICEREMOVED and getattr(ev, "instance_id", None) == iid:
                    self.disconnect()
                    raise WheelDisconnected("volant débranché")
            axes = [self.joy.get_axis(i) for i in range(self.joy.get_numaxes())]
            buttons = [bool(self.joy.get_button(i)) for i in range(self.joy.get_numbuttons())]
            hat = self.joy.get_hat(0) if self.joy.get_numhats() else (0, 0)
        except pg.error as e:
            self.disconnect()
            raise WheelDisconnected(str(e)) from e
        for i, v in enumerate(axes):
            if v != 0.0:
                self._touched.add(i)
        # L'axe de direction est valide même à 0 (volant centré).
        return RawInput(axes, buttons, tuple(hat), set(self._touched))

    def close(self) -> None:
        if self.pg:
            try:
                self.pg.quit()
            except Exception:
                pass
