"""Serveur web local : API REST + WebSocket temps réel au-dessus du moteur existant."""
from __future__ import annotations

import argparse
import asyncio
import json
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from .buttons import BUTTON_TARGETS
from .config import ConfigManager
from .engine import Engine
from .pedals import PEDAL_TARGETS
from .steering import SteeringProcessor

STATIC = Path(__file__).parent / "web"
ALLOWED = {"target": None, "speed_mode": ["off", "manual"]}   # valeurs autorisées par clé


def deep_update(target: dict, patch: dict, path: str = "") -> None:
    """Applique patch en place, uniquement sur des clés existantes et avec le bon type."""
    for k, v in patch.items():
        if k not in target:
            raise KeyError(f"{path}{k}")
        cur = target[k]
        if isinstance(cur, dict):
            if not isinstance(v, dict):
                raise TypeError(f"{path}{k} attend un objet")
            deep_update(cur, v, f"{path}{k}.")
        elif isinstance(cur, bool):
            if not isinstance(v, bool):
                raise TypeError(f"{path}{k} attend un booléen")
            target[k] = v
        elif isinstance(cur, (int, float)):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise TypeError(f"{path}{k} attend un nombre")
            target[k] = int(v) if isinstance(cur, int) and float(v).is_integer() else float(v)
        elif isinstance(cur, str):
            if not isinstance(v, str):
                raise TypeError(f"{path}{k} attend du texte")
            allowed = PEDAL_TARGETS if k == "target" else ALLOWED.get(k)
            if allowed and v not in allowed:
                raise ValueError(f"{path}{k} : valeur « {v} » invalide")
            target[k] = v.strip()[:40]
        else:
            raise TypeError(f"{path}{k} non modifiable")


class Runtime:
    """État partagé entre l'API, le WebSocket et le moteur."""

    def __init__(self, cfg: ConfigManager, engine_factory=Engine):
        self.cfg = cfg
        self.factory = engine_factory
        self.engine: Engine | None = None
        self.version = 1
        self.dirty = False
        self.detect: str | None = None
        self._ignore: set[int] = set()
        self.lock = threading.Lock()

    @property
    def running(self) -> bool:
        return bool(self.engine and self.engine.is_alive())

    def start(self) -> None:
        if not self.running:
            self.engine = self.factory(self.cfg)
            self.engine.start()

    def stop(self) -> None:
        if self.engine:
            self.engine.stop()
            self.engine.join(timeout=1.5)
            self.engine = None

    def changed(self, save_settings: bool = False) -> int:
        self.version += 1
        if save_settings:
            self.cfg.save_settings()
        return self.version

    def snapshot(self) -> tuple[dict, list]:
        if self.engine:
            return self.engine.snapshot()
        return {"status": "Moteur arrêté", "connected": False, "device": "", "hz": 0.0, "angle": 0.0,
                "u": 0.0, "shaped": 0.0, "output": 0.0, "pedals": {}, "lt": 0.0, "rt": 0.0,
                "ly": 0.0, "ry": 0.0, "raw_axes": [], "pressed_idx": [], "pad_buttons": [],
                "controller": "", "warnings": [], "calib_msg": ""}, []

    def start_detect(self, target: str) -> None:
        snap, _ = self.snapshot()
        self._ignore = set(snap.get("pressed_idx", []))   # boutons déjà tenus ignorés
        self.detect = target

    def handle_detect(self, snap: dict) -> None:
        if not self.detect:
            return
        pressed = set(snap.get("pressed_idx", []))
        self._ignore &= pressed
        new = pressed - self._ignore
        if new:
            self.cfg.settings["buttons"][str(min(new))] = self.detect
            self.detect = None
            self.changed(save_settings=True)

    def tick(self) -> dict:
        snap, hist = self.snapshot()
        self.handle_detect(snap)
        step = max(1, len(hist) // 150)
        capturing = bool(self.engine and self.engine.calib.capturing_pedals)
        return {"type": "tick", **snap, "history": hist[::step], "running": self.running,
                "version": self.version, "detect": self.detect, "dirty": self.dirty, "capturing": capturing}

    def state(self) -> dict:
        cfg = self.cfg
        return {"settings": cfg.settings, "profile": cfg.profile, "profile_name": cfg.profile_name,
                "profiles": cfg.list_profiles(), "builtin": [p for p in cfg.list_profiles() if cfg.is_builtin(p)],
                "button_targets": BUTTON_TARGETS, "pedal_targets": PEDAL_TARGETS,
                "version": self.version, "dirty": self.dirty, "running": self.running}


def create_app(rt: Runtime) -> FastAPI:
    clients: set[WebSocket] = set()

    async def broadcaster():
        while True:
            await asyncio.sleep(1 / 30)
            msg = rt.tick()          # traite aussi la détection de bouton
            if not clients:
                continue
            data = json.dumps(msg)
            for ws in list(clients):
                try:
                    await ws.send_text(data)
                except Exception:
                    clients.discard(ws)

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(broadcaster())
        yield
        task.cancel()

    app = FastAPI(title="G29 Mapper", lifespan=lifespan, docs_url=None, redoc_url=None)

    def ok(**extra):
        return {"version": rt.version, "dirty": rt.dirty, **extra}

    def apply(target: dict, body: dict):
        try:
            with rt.lock:
                deep_update(target, body)
        except (KeyError, TypeError, ValueError) as e:
            raise HTTPException(400, f"Réglage refusé : {e}") from e

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/state")
    def state():
        return rt.state()

    @app.patch("/api/settings")
    def patch_settings(body: dict = Body(...)):
        apply(rt.cfg.settings, body)
        if "device" in body and rt.engine:
            rt.engine.request_reconnect()
        rt.changed(save_settings=True)
        return ok()

    @app.patch("/api/profile")
    def patch_profile(body: dict = Body(...)):
        apply(rt.cfg.profile, body)
        rt.dirty = True
        rt.changed()
        return ok()

    @app.post("/api/profile/activate")
    def activate(body: dict = Body(...)):
        name = body.get("name", "")
        if name not in rt.cfg.list_profiles():
            raise HTTPException(404, f"Profil « {name} » introuvable")
        rt.cfg.activate(name)
        rt.dirty = False
        rt.changed(save_settings=True)
        return ok()

    @app.post("/api/profile/save")
    def save(body: dict = Body(default={})):
        try:
            name = rt.cfg.save_profile(body.get("name") or None)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        rt.dirty = False
        rt.changed()
        return ok(name=name)

    @app.post("/api/profile/reset")
    def reset():
        name = rt.cfg.profile_name
        rt.cfg.reset_profile(name)
        if not rt.cfg.is_builtin(name):
            rt.cfg.activate("Personnalisé")
        rt.dirty = False
        rt.changed(save_settings=True)
        return ok()

    @app.put("/api/buttons/{idx}")
    def map_button(idx: int, body: dict = Body(...)):
        target = body.get("target")
        if not 0 <= idx < 128 or target not in BUTTON_TARGETS:
            raise HTTPException(400, "Bouton ou cible invalide")
        rt.cfg.settings["buttons"][str(idx)] = target
        rt.changed(save_settings=True)
        return ok()

    @app.delete("/api/buttons/{idx}")
    def unmap_button(idx: int):
        rt.cfg.settings["buttons"].pop(str(idx), None)
        rt.changed(save_settings=True)
        return ok()

    @app.post("/api/buttons/detect")
    def detect(body: dict = Body(...)):
        target = body.get("target")
        if target not in BUTTON_TARGETS:
            raise HTTPException(400, "Cible invalide")
        rt.start_detect(target)
        return ok()

    @app.post("/api/buttons/detect/cancel")
    def detect_cancel():
        rt.detect = None
        return ok()

    def need_engine() -> Engine:
        if not rt.engine:
            raise HTTPException(409, "Démarre le moteur d'abord")
        return rt.engine

    @app.post("/api/calibrate/center")
    def calib_center():
        need_engine().calibrate_center_now()
        rt.changed(save_settings=True)
        return ok()

    @app.post("/api/calibrate/center/reset")
    def calib_center_reset():
        rt.cfg.settings["calibration"]["center_raw"] = 0.0
        rt.changed(save_settings=True)
        return ok()

    @app.post("/api/calibrate/pedals/start")
    def pedals_start():
        need_engine().start_pedal_calibration()
        return ok(capturing=True)

    @app.post("/api/calibrate/pedals/finish")
    def pedals_finish():
        done = need_engine().calib.finish_pedal_capture()
        rt.changed(save_settings=True)
        return ok(calibrated=done)

    @app.post("/api/engine/{action}")
    def engine(action: str):
        if action == "start":
            rt.start()
        elif action == "stop":
            rt.stop()
        elif action == "reconnect":
            need_engine().request_reconnect()
        else:
            raise HTTPException(404, "Action inconnue")
        return ok(running=rt.running)

    @app.get("/api/curve")
    def curve():
        rot = rt.cfg.settings["wheel"]["rotation_deg"]
        params = rt.cfg.profile["steering"]
        half = rot / 2
        pts = []
        for i in range(241):
            a = -half + rot * i / 240
            pts.append([round(a, 2), round(SteeringProcessor.shape(a, params, rot)[1], 5)])
        return {"rotation": rot, "angle_max": SteeringProcessor.effective_angle_max(params, rot), "points": pts}

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        clients.add(socket)
        try:
            while True:
                await socket.receive_text()   # garde la connexion ouverte
        except WebSocketDisconnect:
            pass
        finally:
            clients.discard(socket)

    return app


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description="G29 Mapper — interface web")
    ap.add_argument("--host", default="127.0.0.1",
                    help="0.0.0.0 pour régler depuis ton téléphone (réseau local, sans mot de passe)")
    ap.add_argument("--port", type=int, default=8729)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((args.host, args.port))
        except OSError:
            print(f"Le port {args.port} est déjà utilisé : G29 Mapper tourne sans doute déjà dans une autre fenêtre.\n"
                  f"Ferme-la (Ctrl+C), ou lance sur un autre port : --port {args.port + 1}")
            raise SystemExit(1)

    cfg = ConfigManager()
    rt = Runtime(cfg)
    rt.start()
    url = f"http://127.0.0.1:{args.port}"
    if not args.no_browser:
        threading.Timer(1.2, webbrowser.open, args=[url]).start()
    print(f"G29 Mapper : {url}")
    try:
        uvicorn.run(create_app(rt), host=args.host, port=args.port, log_level="warning")
    finally:
        rt.stop()
        cfg.save_settings()


if __name__ == "__main__":
    main()
