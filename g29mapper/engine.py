"""Pipeline de traitement + boucle temps réel à fréquence fixe."""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from pathlib import Path

from .buttons import ButtonMapper
from .calibration import CalibrationManager
from .config import ConfigManager
from .dynamics import DynamicSteering
from .input_manager import InputManager, RawInput, WheelDisconnected
from .pedals import PedalProcessor
from .steering import SteeringProcessor
from .utils import clamp
from .virtual_controller import NullController, PadState, VGamepadController


class Pipeline:
    """Traitement pur d'une trame : RawInput -> PadState. Sans matériel, donc testable."""

    def __init__(self, cfg: ConfigManager, calibration: CalibrationManager):
        self.cfg = cfg
        self.calib = calibration
        self.steering = SteeringProcessor()
        self.dynamics = DynamicSteering()
        self.pedals = PedalProcessor()
        self.buttons = ButtonMapper()

    def reset(self) -> None:
        self.dynamics.reset()

    def pedal_raws(self, raw: RawInput) -> dict[str, float | None]:
        return {n: raw.axis(pc["axis"]) for n, pc in self.cfg.settings["pedals"].items()}

    def process(self, raw: RawInput, dt: float, vehicle_speed_norm: float | None = None):
        s, p = self.cfg.settings, self.cfg.profile
        wheel = s["wheel"]
        ax = wheel["steer_axis"]
        steer_raw = raw.axes[ax] if 0 <= ax < len(raw.axes) else self.calib.center_raw

        res = self.steering.process(steer_raw, center_raw=self.calib.center_raw,
                                    rotation_deg=wheel["rotation_deg"], invert=wheel["invert"],
                                    params=p["steering"])
        out = self.dynamics.step(res.output, dt, p["dynamics"], vehicle_speed_norm)

        pedal_vals, pedal_axes = self.pedals.process(self.pedal_raws(raw), s["pedals"])
        pressed, trig = self.buttons.map(raw.buttons, raw.hat, s["buttons"], s["hat_to_dpad"])

        pad = PadState(
            lx=out,
            ly=pedal_axes["LS_Y"],
            ry=pedal_axes["RS_Y"],
            lt=max(pedal_axes["LT"], trig.get("LT", 0.0)),
            rt=max(pedal_axes["RT"], trig.get("RT", 0.0)),
            buttons=pressed,
        )
        info = {"steer_raw": steer_raw, "angle": res.angle_deg, "u": res.u,
                "shaped": res.output, "output": out, "pedals": pedal_vals}
        return pad, info


def hidhide_installed() -> bool:
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    return Path(pf, "Nefarius Software Solutions", "HidHide").exists()


class Engine(threading.Thread):
    HISTORY_S = 3.0

    def __init__(self, cfg: ConfigManager, input_factory=None, controller_factory=None):
        super().__init__(daemon=True, name="G29Engine")
        self.cfg = cfg
        self.calib = CalibrationManager(cfg.settings)
        self.pipeline = Pipeline(cfg, self.calib)
        self.input_factory = input_factory or (lambda: InputManager(cfg.settings["device"]["name_filter"]))
        self.controller_factory = controller_factory or VGamepadController
        self._stop_evt = threading.Event()  # ne pas nommer _stop : écrase Thread._stop()
        self._reconnect = threading.Event()
        self.lock = threading.Lock()
        rate = cfg.settings["device"]["rate_hz"]
        self.history: deque = deque(maxlen=int(self.HISTORY_S * rate))
        self.last_raw: RawInput | None = None
        self.snap: dict = {"status": "Démarrage…", "connected": False, "device": "", "hz": 0.0,
                           "angle": 0.0, "u": 0.0, "shaped": 0.0, "output": 0.0, "pedals": {},
                           "lt": 0.0, "rt": 0.0, "ly": 0.0, "ry": 0.0, "raw_axes": [],
                           "pressed_idx": [], "pad_buttons": [], "calib_msg": "",
                           "controller": "", "warnings": []}

    # ---- API pour l'interface
    def stop(self) -> None:
        self._stop_evt.set()

    def request_reconnect(self) -> None:
        self._reconnect.set()

    def snapshot(self) -> tuple[dict, list]:
        with self.lock:
            return dict(self.snap), list(self.history)

    def calibrate_center_now(self) -> None:
        raw = self.last_raw
        if raw and raw.axes:
            ax = self.cfg.settings["wheel"]["steer_axis"]
            if 0 <= ax < len(raw.axes):
                self.calib.set_center(raw.axes[ax])

    def start_pedal_calibration(self) -> None:
        if self.last_raw:
            self.calib.start_pedal_capture(self.pipeline.pedal_raws(self.last_raw))

    def _set(self, **kw) -> None:
        with self.lock:
            self.snap.update(kw)

    # ---- boucle
    def run(self) -> None:
        warnings = []
        try:
            ctrl = self.controller_factory()
        except Exception as e:
            ctrl = NullController()
            warnings.append(f"Manette virtuelle indisponible ({e}). Mode aperçu seulement.")
        if os.name == "nt" and not hidhide_installed():
            warnings.append("HidHide non détecté : si le jeu lit aussi le volant, installe HidHide "
                            "pour éviter les doubles entrées.")
        self._set(controller=ctrl.name, warnings=warnings)

        inp = self.input_factory()
        try:
            inp.start()
        except Exception as e:
            self._set(status=f"Erreur pygame : {e}")
            ctrl.close()
            return

        period = 1.0 / clamp(self.cfg.settings["device"]["rate_hz"], 30, 1000)
        last = time.perf_counter()
        next_t = last
        next_retry = 0.0
        hz, ticks, win_t0 = 0.0, 0, last

        try:
            while not self._stop_evt.is_set():
                now = time.perf_counter()
                dt = clamp(now - last, 0.0, 0.1)
                last = now

                if self._reconnect.is_set():
                    self._reconnect.clear()
                    inp.disconnect()
                    inp.name_filter = self.cfg.settings["device"]["name_filter"]

                if not inp.connected:
                    if now >= next_retry:
                        if inp.connect():
                            self.pipeline.reset()
                            self.calib.begin_auto_center(now)
                            self._set(status=f"Connecté : {inp.name}", connected=True, device=inp.name)
                        else:
                            ctrl.neutral()
                            self.pipeline.reset()
                            self._set(status=f"Volant « {inp.name_filter} » introuvable — "
                                             f"détectés : {', '.join(inp.list_devices()) or 'aucun'}",
                                      connected=False, device="")
                            next_retry = now + 1.0
                    if not inp.connected:
                        time.sleep(0.05)
                        continue

                try:
                    raw = inp.poll()
                except WheelDisconnected as e:
                    ctrl.neutral()                       # jamais de direction bloquée
                    self.pipeline.reset()
                    self._set(status=f"Volant déconnecté ({e}) — nouvel essai…", connected=False)
                    next_retry = now + 0.5
                    continue

                self.last_raw = raw
                ax = self.cfg.settings["wheel"]["steer_axis"]
                if 0 <= ax < len(raw.axes):
                    self.calib.feed_auto_center(raw.axes[ax], now)
                if self.calib.capturing_pedals:
                    self.calib.feed_pedals(self.pipeline.pedal_raws(raw))

                pad, info = self.pipeline.process(raw, dt)
                try:
                    ctrl.send(pad)
                except Exception as e:
                    self._set(status=f"Erreur manette virtuelle : {e}")

                ticks += 1
                if now - win_t0 >= 0.5:
                    hz, ticks, win_t0 = ticks / (now - win_t0), 0, now
                with self.lock:
                    self.history.append((info["u"], info["output"]))
                    self.snap.update(info, lt=pad.lt, rt=pad.rt, ly=pad.ly, ry=pad.ry, hz=hz,
                                     raw_axes=raw.axes, pad_buttons=sorted(pad.buttons),
                                     pressed_idx=[i for i, b in enumerate(raw.buttons) if b],
                                     calib_msg=self.calib.message)

                next_t += period
                sleep = next_t - time.perf_counter()
                if sleep > 0:
                    time.sleep(sleep)
                elif sleep < -5 * period:
                    next_t = time.perf_counter()     # resynchronisation après un gros retard
        finally:
            ctrl.close()
            inp.close()
            self._set(status="Arrêté", connected=False)
