"""Steering Processor : angle physique -> valeur de stick, sans dynamique."""
from __future__ import annotations

from dataclasses import dataclass

from .utils import clamp, sign


@dataclass
class SteeringResult:
    angle_deg: float   # angle physique corrigé du centre
    u: float           # position normalisée signée (angle / angle_max), bornée à ±1
    output: float      # valeur après deadzone, courbe, anti-deadzone, limite


class SteeringProcessor:
    @staticmethod
    def to_angle(raw: float, center_raw: float, rotation_deg: float, invert: bool) -> float:
        """Normalisation : brut [-1, 1] -> degrés, centre corrigé."""
        v = raw - center_raw
        if invert:
            v = -v
        return clamp(v, -1.0, 1.0) * rotation_deg / 2.0

    @staticmethod
    def effective_angle_max(params: dict, rotation_deg: float) -> float:
        dz = max(params["deadzone_deg"], 0.0)
        return clamp(params["angle_max_deg"], dz + 1.0, max(rotation_deg / 2.0, dz + 1.0))

    @classmethod
    def shape(cls, angle_deg: float, params: dict, rotation_deg: float) -> tuple[float, float]:
        """Retourne (u, output) pour un angle donné. Fonction pure, utilisée aussi pour tracer la courbe."""
        amax = cls.effective_angle_max(params, rotation_deg)
        dz = max(params["deadzone_deg"], 0.0)
        a = abs(angle_deg)
        u_signed = sign(angle_deg) * min(a / amax, 1.0)
        if a <= dz:
            return u_signed, 0.0
        u = clamp((a - dz) / (amax - dz), 0.0, 1.0)
        curved = u ** max(params["gamma"], 0.05)              # sign(u) * |u|^gamma
        ad = clamp(params["anti_deadzone"], 0.0, 0.9)
        out = (ad + (1.0 - ad) * curved) * clamp(params["output_limit"], 0.0, 1.0)
        return u_signed, sign(angle_deg) * out

    def process(self, raw: float, *, center_raw: float, rotation_deg: float,
                invert: bool, params: dict) -> SteeringResult:
        angle = self.to_angle(raw, center_raw, rotation_deg, invert)
        u, out = self.shape(angle, params, rotation_deg)
        return SteeringResult(angle, u, out)
