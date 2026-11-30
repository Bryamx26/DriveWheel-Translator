import math


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def sign(v: float) -> float:
    return math.copysign(1.0, v) if v != 0 else 0.0
