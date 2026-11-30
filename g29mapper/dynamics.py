"""Dynamic Steering : limiteur de vitesse de variation (slew rate) et comportement selon la vitesse.

Unité des vitesses : pleine course de stick (0 -> 1) par seconde.
  steer_rate = 8  -> 0 à 100 % en 125 ms au maximum.
  0              -> pas de limitation (aucun retard ajouté).
"""
from __future__ import annotations

import math

from .utils import clamp


class DynamicSteering:
    def __init__(self) -> None:
        self.value = 0.0
        self._filtered = 0.0

    def reset(self) -> None:
        self.value = 0.0
        self._filtered = 0.0

    @staticmethod
    def speed_gain(params: dict, vehicle_speed_norm: float | None = None) -> float:
        """Réduit l'amplitude à haute vitesse. vehicle_speed_norm ∈ [0, 1] si disponible."""
        mode = params.get("speed_mode", "off")
        if mode == "auto" and vehicle_speed_norm is not None:
            speed = clamp(vehicle_speed_norm, 0.0, 1.0)
        elif mode in ("manual", "auto"):
            speed = clamp(params.get("manual_speed", 0.0), 0.0, 1.0)
        else:
            return 1.0
        return 1.0 - clamp(params.get("high_speed_reduction", 0.0), 0.0, 0.9) * speed

    def step(self, target: float, dt: float, params: dict,
             vehicle_speed_norm: float | None = None) -> float:
        dt = max(dt, 0.0)
        target = clamp(target, -1.0, 1.0) * self.speed_gain(params, vehicle_speed_norm)

        # Réponse : filtre du 1er ordre optionnel (désactivé par défaut pour éviter le retard).
        tau = params.get("response_ms", 0.0) / 1000.0
        if tau > 0 and dt > 0:
            alpha = 1.0 - math.exp(-dt / tau)
            target = self._filtered + alpha * (target - self._filtered)
        self._filtered = target

        cur, remaining = self.value, dt
        # Phase 1 : retour vers le centre (return_rate). Si la cible est de l'autre côté, on s'arrête à 0.
        if cur != 0 and (target - cur) * cur < 0:
            goal = target if target * cur > 0 else 0.0
            cur, remaining = self._approach(cur, goal, params.get("return_rate", 0.0), remaining)
        # Phase 2 : braquage en s'éloignant du centre (steer_rate).
        if remaining > 0 and cur != target:
            cur, remaining = self._approach(cur, target, params.get("steer_rate", 0.0), remaining)
        self.value = clamp(cur, -1.0, 1.0)
        return self.value

    @staticmethod
    def _approach(cur: float, goal: float, rate: float, t: float) -> tuple[float, float]:
        """Avance de cur vers goal à `rate`/s pendant t secondes. Retourne (valeur, temps restant)."""
        if rate <= 0:
            return goal, t
        dist = abs(goal - cur)
        need = dist / rate
        if need <= t:
            return goal, t - need
        return cur + math.copysign(rate * t, goal - cur), 0.0
