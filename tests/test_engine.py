"""Boucle temps réel avec un faux volant : fréquence, sortie et débranchement."""
import time

from g29mapper.config import ConfigManager
from g29mapper.engine import Engine
from g29mapper.input_manager import RawInput, WheelDisconnected
from g29mapper.virtual_controller import NullController


class FakeWheel:
    def __init__(self):
        self.connected = False
        self.name_filter = "G29"
        self.name = "Fake G29"
        self.raw = 0.5
        self.unplug_at = None
        self.polls = 0

    def start(self): pass
    def list_devices(self): return []
    def close(self): pass
    def disconnect(self): self.connected = False

    def connect(self):
        self.connected = True
        return True

    def poll(self):
        self.polls += 1
        if self.unplug_at and self.polls == self.unplug_at:
            self.connected = False
            raise WheelDisconnected("test")
        return RawInput(axes=[self.raw, 1.0, 1.0], buttons=[False] * 25, hat=(0, 0), touched={0, 1, 2})


def run_engine(tmp_path, wheel, ctrl, seconds):
    cfg = ConfigManager(tmp_path)
    cfg.settings["calibration"]["auto_center"] = False
    cfg.activate("Direction directe")
    eng = Engine(cfg, input_factory=lambda: wheel, controller_factory=lambda: ctrl)
    eng.start()
    time.sleep(seconds)
    snap, hist = eng.snapshot()
    eng.stop()
    eng.join(2)
    return snap, hist


def test_engine_runs_at_stable_rate(tmp_path):
    wheel, ctrl = FakeWheel(), NullController()
    snap, hist = run_engine(tmp_path, wheel, ctrl, 1.0)
    assert abs(snap["output"] - 0.8666) < 0.01  # 225° / butée 270°, deadzone 0.2°, anti-deadzone 20 %
    assert 200 <= snap["hz"] <= 300        # 250 Hz visé
    assert len(hist) > 150


def test_disconnect_sends_neutral_and_reconnects(tmp_path):
    wheel, ctrl = FakeWheel(), NullController()
    wheel.unplug_at = 50
    sent = []
    orig_neutral = ctrl.neutral
    ctrl.neutral = lambda: (sent.append("neutral"), orig_neutral())
    snap, _ = run_engine(tmp_path, wheel, ctrl, 1.2)
    assert "neutral" in sent               # direction relâchée au débranchement
    assert wheel.polls > 60                # reconnecté et relu ensuite


def test_stop_and_join_do_not_crash(tmp_path):
    """Régression : un attribut nommé _stop écrasait Thread._stop() et faisait planter join() sous Python 3.10."""
    cfg = ConfigManager(tmp_path)
    eng = Engine(cfg, input_factory=FakeWheel, controller_factory=NullController)
    eng.start()
    time.sleep(0.2)
    eng.stop()
    eng.join(2)
    assert not eng.is_alive()
