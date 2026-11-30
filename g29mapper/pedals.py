"""Pedal Processor : pédales brutes -> gâchettes / axes de la manette virtuelle."""
from __future__ import annotations

from .utils import clamp

PEDAL_TARGETS = ["none", "RT", "LT", "LS_Y+", "LS_Y-", "RS_Y+", "RS_Y-"]


class PedalProcessor:
    @staticmethod
    def normalize(raw: float, rest: float, full: float, deadzone: float, gamma: float) -> float:
        """Valeur flottante continue 0..1 (aucune quantification avant la manette virtuelle)."""
        span = full - rest
        if abs(span) < 1e-6:
            return 0.0
        v = clamp((raw - rest) / span, 0.0, 1.0)
        dz = clamp(deadzone, 0.0, 0.5)
        if v <= dz:
            return 0.0
        v = (v - dz) / (1.0 - dz)
        return v ** max(gamma, 0.05)

    def process(self, raws: dict[str, float | None], pedal_cfg: dict) -> tuple[dict, dict]:
        """raws[name] = valeur brute, ou None si l'axe n'a jamais bougé (bug SDL : 0 avant le 1er mouvement)."""
        values: dict[str, float] = {}
        axes = {"RT": 0.0, "LT": 0.0, "LS_Y": 0.0, "RS_Y": 0.0}
        for name, pc in pedal_cfg.items():
            raw = raws.get(name)
            v = 0.0 if raw is None else self.normalize(raw, pc["rest"], pc["full"], pc["deadzone"], pc["gamma"])
            values[name] = v
            target = pc.get("target", "none")
            if target in ("RT", "LT"):
                axes[target] = max(axes[target], v)
            elif target[:4] in ("LS_Y", "RS_Y") and len(target) == 5:
                s = 1.0 if target.endswith("+") else -1.0
                axes[target[:4]] = clamp(axes[target[:4]] + s * v, -1.0, 1.0)
        return values, axes
