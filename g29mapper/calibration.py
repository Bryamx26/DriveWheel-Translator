"""Calibration Manager : centre du volant (auto + manuel) et course des pédales."""
from __future__ import annotations


class CalibrationManager:
    AUTO_WINDOW_S = 0.5      # durée de stabilité requise
    AUTO_STABLE = 0.004      # variation brute max pendant la fenêtre (~1,8° sur 900°)
    AUTO_MAX_OFFSET = 0.03   # au-delà, le volant n'est sûrement pas au centre
    AUTO_TIMEOUT_S = 5.0

    def __init__(self, settings: dict):
        self.settings = settings
        self.message = ""
        self._auto = False
        self._auto_t0 = 0.0
        self._win: list[tuple[float, float]] = []
        self._capture: dict[str, dict] | None = None

    # ---- centre
    @property
    def center_raw(self) -> float:
        return self.settings["calibration"]["center_raw"]

    def set_center(self, raw: float) -> None:
        self.settings["calibration"]["center_raw"] = round(float(raw), 5)
        self.message = f"Centre calibré (brut {raw:+.4f})"

    def reset_center(self) -> None:
        self.settings["calibration"]["center_raw"] = 0.0
        self.message = "Centre réinitialisé"

    def begin_auto_center(self, now: float) -> None:
        if self.settings["calibration"].get("auto_center", True):
            self._auto, self._auto_t0, self._win = True, now, []

    @property
    def auto_running(self) -> bool:
        return self._auto

    def feed_auto_center(self, raw: float, now: float) -> None:
        if not self._auto:
            return
        if now - self._auto_t0 > self.AUTO_TIMEOUT_S:
            self._auto = False
            self.message = "Centre auto : volant pas immobile, centre précédent conservé"
            return
        self._win.append((now, raw))
        self._win = [(t, r) for t, r in self._win if now - t <= self.AUTO_WINDOW_S]
        vals = [r for _, r in self._win]
        if max(vals) - min(vals) > self.AUTO_STABLE:
            self._win = [(now, raw)]
            return
        if now - self._win[0][0] >= self.AUTO_WINDOW_S * 0.98:
            mean = sum(vals) / len(vals)
            self._auto = False
            if abs(mean) <= self.AUTO_MAX_OFFSET:
                self.set_center(mean)
                self.message = f"Centre auto calibré (brut {mean:+.4f})"
            else:
                self.message = "Centre auto ignoré : volant tourné au démarrage"

    # ---- pédales
    @property
    def capturing_pedals(self) -> bool:
        return self._capture is not None

    def start_pedal_capture(self, raws: dict[str, float | None]) -> None:
        """Pédales relâchées au moment du clic : la valeur actuelle devient le repos."""
        self._capture = {n: {"rest": r, "far": r} for n, r in raws.items() if r is not None}
        self.message = "Calibration pédales : appuie à fond sur chaque pédale puis relâche"

    def feed_pedals(self, raws: dict[str, float | None]) -> None:
        if self._capture is None:
            return
        for n, r in raws.items():
            if r is None:
                continue
            c = self._capture.setdefault(n, {"rest": r, "far": r})
            if abs(r - c["rest"]) > abs(c["far"] - c["rest"]):
                c["far"] = r

    def finish_pedal_capture(self) -> list[str]:
        done = []
        for n, c in (self._capture or {}).items():
            if abs(c["far"] - c["rest"]) > 0.2 and n in self.settings["pedals"]:
                self.settings["pedals"][n]["rest"] = round(c["rest"], 4)
                self.settings["pedals"][n]["full"] = round(c["far"], 4)
                done.append(n)
        self._capture = None
        self.message = ("Pédales calibrées : " + ", ".join(done)) if done else "Aucune pédale n'a assez bougé"
        return done

    def cancel_pedal_capture(self) -> None:
        self._capture = None
        self.message = "Calibration pédales annulée"
