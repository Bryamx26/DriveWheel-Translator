"""API web : validation des réglages, profils, mapping et détection de bouton."""
import pytest
from fastapi.testclient import TestClient

from g29mapper.config import ConfigManager
from g29mapper.web import Runtime, create_app, deep_update


@pytest.fixture
def client(tmp_path):
    rt = Runtime(ConfigManager(tmp_path))
    with TestClient(create_app(rt)) as c:
        c.rt = rt
        yield c


def test_deep_update_rejects_unknown_and_wrong_types():
    d = {"a": {"b": 1.0, "on": True, "target": "RT"}}
    deep_update(d, {"a": {"b": 2}})
    assert d["a"]["b"] == 2.0
    for bad in ({"a": {"x": 1}}, {"a": {"b": "1"}}, {"a": {"on": 1}}, {"a": {"target": "ZZ"}}):
        with pytest.raises((KeyError, TypeError, ValueError)):
            deep_update(d, bad)


def test_state_and_index(client):
    assert client.get("/").status_code == 200
    s = client.get("/api/state").json()
    assert s["profile_name"] == "Simulation réaliste" and "A" in s["button_targets"]


def test_profile_patch_marks_dirty_and_save(client):
    r = client.patch("/api/profile", json={"steering": {"gamma": 1.3}}).json()
    assert r["dirty"] is True
    assert client.patch("/api/profile", json={"steering": {"oops": 1}}).status_code == 400
    r = client.post("/api/profile/save", json={"name": "Mon GTA"}).json()
    assert r["name"] == "Mon GTA" and r["dirty"] is False
    assert "Mon GTA" in client.get("/api/state").json()["profiles"]


def test_curve_endpoint(client):
    c = client.get("/api/curve").json()
    assert len(c["points"]) == 241
    assert c["points"][120] == [0.0, 0.0]
    assert c["points"][0][1] == -1.0 and c["points"][-1][1] == 1.0


def test_button_mapping_and_detect(client):
    assert client.put("/api/buttons/7", json={"target": "RT"}).status_code == 200
    assert client.put("/api/buttons/7", json={"target": "NOPE"}).status_code == 400
    client.delete("/api/buttons/7")
    assert "7" not in client.get("/api/state").json()["settings"]["buttons"]
    rt = client.rt
    client.post("/api/buttons/detect", json={"target": "Y"})
    rt.handle_detect({"pressed_idx": [12]})
    assert rt.cfg.settings["buttons"]["12"] == "Y" and rt.detect is None


def test_detect_ignores_button_already_held(client):
    rt = client.rt
    rt.engine = type("E", (), {"snapshot": lambda self: ({"pressed_idx": [3]}, []), "is_alive": lambda self: True})()
    client.post("/api/buttons/detect", json={"target": "B"})
    rt.handle_detect({"pressed_idx": [3]})
    assert rt.detect == "B"                 # bouton déjà tenu : ignoré
    rt.handle_detect({"pressed_idx": [3, 5]})
    assert rt.cfg.settings["buttons"]["5"] == "B"
    rt.engine = None
