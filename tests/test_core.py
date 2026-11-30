import copy

import pytest

from g29mapper.buttons import ButtonMapper
from g29mapper.calibration import CalibrationManager
from g29mapper.config import BUILTIN_PROFILES, DEFAULT_SETTINGS, ConfigManager
from g29mapper.dynamics import DynamicSteering
from g29mapper.engine import Pipeline
from g29mapper.input_manager import RawInput
from g29mapper.pedals import PedalProcessor
from g29mapper.steering import SteeringProcessor

LINEAR = {"angle_max_deg": 450, "deadzone_deg": 0.0, "gamma": 1.0, "output_limit": 1.0, "anti_deadzone": 0.0}
NO_DYN = {"steer_rate": 0.0, "return_rate": 0.0, "response_ms": 0.0, "speed_mode": "off",
          "manual_speed": 0.0, "high_speed_reduction": 0.0}


def steer(raw, center=0.0, rot=900, invert=False, **params):
    p = {**LINEAR, **params}
    return SteeringProcessor().process(raw, center_raw=center, rotation_deg=rot, invert=invert, params=p)


# ---------------------------------------------------------------- direction
def test_center_is_zero():
    assert steer(0.0).output == 0.0
    assert steer(0.12, center=0.12).output == 0.0        # centre corrigé
    assert steer(0.0, anti_deadzone=0.2).output == 0.0   # pas de saut au centre


def test_left_negative_right_positive():
    for raw in (-1.0, -0.5, -0.01):
        assert steer(raw).output < 0
    for raw in (0.01, 0.5, 1.0):
        assert steer(raw).output > 0


def test_invert():
    assert steer(0.5, invert=True).output < 0


def test_symmetry():
    for raw in (0.1, 0.33, 0.8):
        assert steer(raw, gamma=1.3, anti_deadzone=0.1).output == pytest.approx(-steer(-raw, gamma=1.3, anti_deadzone=0.1).output)


def test_physical_limits_match_virtual_limits():
    assert steer(1.0).output == pytest.approx(1.0)
    assert steer(-1.0).output == pytest.approx(-1.0)
    assert steer(1.0).angle_deg == pytest.approx(450)
    # butée plus courte : saturation au-delà, jamais > 1
    assert steer(0.5, angle_max_deg=180).output == pytest.approx(1.0)
    assert steer(1.0, angle_max_deg=180).output == pytest.approx(1.0)
    # limitation d'amplitude
    assert steer(1.0, output_limit=0.8).output == pytest.approx(0.8)
    # butée réglée au-delà de la rotation physique : ramenée à rotation/2
    assert steer(1.0, angle_max_deg=900).output == pytest.approx(1.0)


def test_linear_mapping_is_proportional():
    assert steer(0.5).output == pytest.approx(0.5)
    assert steer(0.25).u == pytest.approx(0.25)


def test_gamma_curve():
    u = 0.5
    expected = {0.7: u ** 0.7, 1.0: u, 1.3: u ** 1.3, 1.6: u ** 1.6}
    outs = {g: steer(u, gamma=g).output for g in expected}
    for g, v in expected.items():
        assert outs[g] == pytest.approx(v)
    assert outs[0.7] > outs[1.0] > outs[1.3] > outs[1.6]


def test_curve_is_monotonic_and_continuous():
    prev = -2.0
    for i in range(-1000, 1001):
        out = steer(i / 1000, gamma=1.4, deadzone_deg=1.0, anti_deadzone=0.15).output
        assert out >= prev
        prev = out


def test_deadzone():
    assert steer(1.0 / 450, deadzone_deg=2.0).output == 0.0     # 1° < 2°
    assert steer(3.0 / 450, deadzone_deg=2.0).output > 0.0


def test_anti_deadzone_skips_game_deadzone():
    out = steer(0.01, anti_deadzone=0.2).output
    assert 0.2 <= out < 0.22


# ---------------------------------------------------------------- dynamique
def test_return_to_center_is_progressive():
    d = DynamicSteering()
    p = {**NO_DYN, "return_rate": 5.0}
    d.step(1.0, 0.004, p)
    assert d.value == 1.0
    values = [d.step(0.0, 0.004, p) for _ in range(60)]
    assert values[0] == pytest.approx(0.98)
    assert all(b < a for a, b in zip(values, values[1:50]))     # décroissance régulière
    assert values[-1] == 0.0                                    # 0.2 s pour revenir


def test_steer_and_return_rates_are_independent():
    d = DynamicSteering()
    p = {**NO_DYN, "steer_rate": 2.0, "return_rate": 10.0}
    assert d.step(1.0, 0.1, p) == pytest.approx(0.2)            # braquage lent
    d.value = 1.0
    assert d.step(0.0, 0.05, p) == pytest.approx(0.5)           # retour rapide


def test_crossing_center_uses_both_rates():
    d = DynamicSteering()
    d.value = 0.1
    p = {**NO_DYN, "steer_rate": 1.0, "return_rate": 10.0}
    # 0.01 s pour revenir à 0, puis 0.09 s de braquage à 1/s
    assert d.step(-1.0, 0.1, p) == pytest.approx(-0.09)


def test_no_added_latency_when_disabled():
    d = DynamicSteering()
    for t in (0.3, -0.7, 1.0, 0.0):
        assert d.step(t, 0.004, NO_DYN) == t


def test_response_filter_smooths_without_overshoot():
    d = DynamicSteering()
    p = {**NO_DYN, "response_ms": 20}
    vals = [d.step(1.0, 0.004, p) for _ in range(100)]
    assert 0 < vals[0] < 1
    assert all(b >= a for a, b in zip(vals, vals[1:]))
    assert vals[-1] == pytest.approx(1.0, abs=1e-6)


def test_speed_gain_manual_mode():
    p = {**NO_DYN, "speed_mode": "manual", "manual_speed": 1.0, "high_speed_reduction": 0.4}
    assert DynamicSteering().step(1.0, 0.004, p) == pytest.approx(0.6)
    p_auto = {**p, "speed_mode": "auto"}
    assert DynamicSteering().step(1.0, 0.004, p_auto, vehicle_speed_norm=0.5) == pytest.approx(0.8)


# ---------------------------------------------------------------- pédales
def test_pedal_rest_and_full():
    n = PedalProcessor.normalize
    assert n(1.0, 1.0, -1.0, 0.0, 1.0) == 0.0
    assert n(-1.0, 1.0, -1.0, 0.0, 1.0) == 1.0
    assert n(0.0, 1.0, -1.0, 0.0, 1.0) == pytest.approx(0.5)
    assert n(-1.2, 1.0, -1.0, 0.0, 1.0) == 1.0                  # au-delà de la course : borné


def test_pedals_keep_analog_precision():
    n = PedalProcessor.normalize
    outs = [n(1.0 - 2.0 * i / 4096, 1.0, -1.0, 0.0, 1.0) for i in range(4097)]
    assert len(set(outs)) == 4097                                # aucune valeur fusionnée
    assert all(b > a for a, b in zip(outs, outs[1:]))
    # avec deadzone, la partie utile reste continue et atteint 100 %
    outs = [n(1.0 - 2.0 * i / 1000, 1.0, -1.0, 0.02, 1.0) for i in range(1001)]
    useful = [o for o in outs if o > 0]
    assert len(set(useful)) == len(useful) and outs[-1] == 1.0


def test_pedal_targets_and_untouched_axis():
    cfg = copy.deepcopy(DEFAULT_SETTINGS["pedals"])
    cfg["clutch"]["target"] = "LT"
    vals, axes = PedalProcessor().process({"throttle": 0.0, "brake": None, "clutch": -1.0}, cfg)
    assert vals["brake"] == 0.0                                  # axe jamais touché (bug SDL) -> 0
    assert axes["RT"] == pytest.approx((0.5 - 0.02) / 0.98)        # deadzone 2 % par défaut
    assert axes["LT"] == 1.0                                    # max(frein, embrayage)


# ---------------------------------------------------------------- boutons
def test_button_mapping_and_dpad():
    pressed, trig = ButtonMapper().map([True, False, False, False, False, True], (1, -1),
                                       {"0": "A", "5": "RT", "9": "START"}, True)
    assert pressed == {"A", "RIGHT", "DOWN"}
    assert trig == {"RT": 1.0}


# ---------------------------------------------------------------- calibration
def test_auto_center_when_still():
    s = copy.deepcopy(DEFAULT_SETTINGS)
    c = CalibrationManager(s)
    c.begin_auto_center(0.0)
    t = 0.0
    while c.auto_running and t < 2:
        c.feed_auto_center(0.012, t)
        t += 0.004
    assert s["calibration"]["center_raw"] == pytest.approx(0.012)


def test_auto_center_ignored_if_wheel_turned():
    s = copy.deepcopy(DEFAULT_SETTINGS)
    c = CalibrationManager(s)
    c.begin_auto_center(0.0)
    for i in range(500):
        c.feed_auto_center(0.4, i * 0.004)
    assert s["calibration"]["center_raw"] == 0.0


def test_pedal_capture():
    s = copy.deepcopy(DEFAULT_SETTINGS)
    c = CalibrationManager(s)
    c.start_pedal_capture({"throttle": 0.97, "brake": 1.0, "clutch": None})
    for v in (0.5, -0.9, -0.95, 0.2, 0.97):
        c.feed_pedals({"throttle": v, "brake": 1.0, "clutch": None})
    assert c.finish_pedal_capture() == ["throttle"]
    assert s["pedals"]["throttle"]["rest"] == 0.97 and s["pedals"]["throttle"]["full"] == -0.95


# ---------------------------------------------------------------- pipeline + config
def test_pipeline_end_to_end(tmp_path):
    cfg = ConfigManager(tmp_path)
    cfg.activate("Direction directe")
    cfg.profile["steering"].update(anti_deadzone=0.0)
    pipe = Pipeline(cfg, CalibrationManager(cfg.settings))
    raw = RawInput(axes=[-0.3, 0.0, 1.0, 1.0], buttons=[True] + [False] * 24, hat=(0, 0), touched={0, 1, 2})
    pad, info = pipe.process(raw, 0.004)
    assert pad.lx < 0 and info["angle"] == pytest.approx(-135)
    assert pad.lx == pytest.approx(-0.5, abs=0.01)              # 135° / 270° de butée
    assert pad.rt == pytest.approx(0.5, abs=0.02) and pad.lt == 0.0
    assert "A" in pad.buttons


def test_profiles_save_load(tmp_path):
    cfg = ConfigManager(tmp_path)
    assert set(BUILTIN_PROFILES) <= set(cfg.list_profiles())
    cfg.profile["steering"]["gamma"] = 1.37
    cfg.save_profile("Mon GTA")
    cfg2 = ConfigManager(tmp_path)
    assert cfg2.profile_name == "Mon GTA"
    assert cfg2.profile["steering"]["gamma"] == 1.37
    cfg2.activate("Arcade")
    assert cfg2.profile["steering"]["angle_max_deg"] == 180
    cfg2.reset_profile("Mon GTA")
    assert "Mon GTA" not in cfg2.list_profiles()
