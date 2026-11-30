"""Configuration Manager : réglages matériel (globaux) + profils de conduite."""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path


def default_config_dir() -> Path:
    base = os.environ.get("APPDATA")
    return Path(base) / "G29Mapper" if base else Path.home() / ".g29mapper"


# Réglages liés au matériel : communs à tous les profils.
DEFAULT_SETTINGS: dict = {
    "device": {"name_filter": "G29", "rate_hz": 250},
    "wheel": {"steer_axis": 0, "rotation_deg": 900, "invert": False},
    "calibration": {"center_raw": 0.0, "auto_center": True},
    "pedals": {
        # rest = valeur brute relâchée, full = valeur brute à fond (G29 : +1 -> -1)
        "throttle": {"axis": 1, "target": "RT", "rest": 1.0, "full": -1.0, "deadzone": 0.02, "gamma": 1.0},
        "brake":    {"axis": 2, "target": "LT", "rest": 1.0, "full": -1.0, "deadzone": 0.02, "gamma": 1.0},
        "clutch":   {"axis": 3, "target": "none", "rest": 1.0, "full": -1.0, "deadzone": 0.05, "gamma": 1.0},
    },
    "buttons": {
        "0": "A", "1": "X", "2": "B", "3": "Y",   # Croix, Carré, Rond, Triangle
        "4": "RB", "5": "LB",                       # palettes droite / gauche
        "8": "BACK", "9": "START", "10": "RS", "11": "LS", "24": "GUIDE",
    },
    "hat_to_dpad": True,
    "active_profile": "Simulation réaliste",
}

STEERING_DEFAULTS = {
    "angle_max_deg": 450.0,   # angle depuis le centre où u = 1
    "deadzone_deg": 0.5,
    "gamma": 1.0,
    "output_limit": 1.0,      # amplitude max envoyée au stick
    "anti_deadzone": 0.20,    # compense la zone morte interne du jeu
}

DYNAMICS_DEFAULTS = {
    "steer_rate": 8.0,        # pleine course / seconde en braquant (0 = illimité)
    "return_rate": 6.0,       # pleine course / seconde en revenant au centre (0 = illimité)
    "response_ms": 0.0,       # filtre de réponse (0 = aucun retard)
    "speed_mode": "off",      # off | manual | auto (auto si une vitesse véhicule est fournie)
    "manual_speed": 0.0,      # vitesse supposée 0..1 en mode manuel
    "high_speed_reduction": 0.0,  # réduction de l'amplitude à vitesse max (0..0.8)
}


def _profile(steering: dict, dynamics: dict) -> dict:
    return {"steering": {**STEERING_DEFAULTS, **steering}, "dynamics": {**DYNAMICS_DEFAULTS, **dynamics}}


BUILTIN_PROFILES: dict[str, dict] = {
    "Simulation réaliste": _profile(
        {"angle_max_deg": 450, "gamma": 1.0, "deadzone_deg": 0.3},
        {"steer_rate": 8.0, "return_rate": 6.0}),
    "Arcade": _profile(
        {"angle_max_deg": 180, "gamma": 0.85, "deadzone_deg": 0.5},
        {"steer_rate": 12.0, "return_rate": 12.0}),
    "Direction progressive": _profile(
        {"angle_max_deg": 360, "gamma": 1.4, "deadzone_deg": 0.5},
        {"steer_rate": 5.0, "return_rate": 4.0}),
    "Direction directe": _profile(
        {"angle_max_deg": 270, "gamma": 1.0, "deadzone_deg": 0.2},
        {"steer_rate": 0.0, "return_rate": 0.0}),
    "Personnalisé": _profile({}, {}),
}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def sanitize_name(name: str) -> str:
    return re.sub(r"[^\w\- ]", "", name, flags=re.UNICODE).strip()[:40]


class ConfigManager:
    def __init__(self, config_dir: str | Path | None = None):
        self.dir = Path(config_dir) if config_dir else default_config_dir()
        self.settings_path = self.dir / "settings.json"
        self.profiles_dir = self.dir / "profiles"
        self.settings = deep_merge(DEFAULT_SETTINGS, self._read(self.settings_path))
        self.profile_name = self.settings["active_profile"]
        if self.profile_name not in self.list_profiles():
            self.profile_name = "Simulation réaliste"
        self.profile = self.load_profile(self.profile_name)

    @staticmethod
    def _read(path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write(self, path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    # ---- réglages globaux
    def save_settings(self) -> None:
        self.settings["active_profile"] = self.profile_name
        self._write(self.settings_path, self.settings)

    # ---- profils
    def list_profiles(self) -> list[str]:
        names = list(BUILTIN_PROFILES)
        if self.profiles_dir.exists():
            for p in sorted(self.profiles_dir.glob("*.json")):
                if p.stem not in names:
                    names.append(p.stem)
        return names

    def is_builtin(self, name: str) -> bool:
        return name in BUILTIN_PROFILES

    def load_profile(self, name: str) -> dict:
        base = BUILTIN_PROFILES.get(name, BUILTIN_PROFILES["Personnalisé"])
        return deep_merge(base, self._read(self.profiles_dir / f"{sanitize_name(name)}.json"))

    def activate(self, name: str) -> dict:
        self.profile_name = name
        # On remplace le contenu en place : le moteur garde la même référence.
        new = self.load_profile(name)
        self.profile.clear()
        self.profile.update(new)
        return self.profile

    def save_profile(self, name: str | None = None) -> str:
        name = sanitize_name(name or self.profile_name)
        if not name:
            raise ValueError("Nom de profil vide")
        self._write(self.profiles_dir / f"{name}.json", self.profile)
        self.profile_name = name
        self.save_settings()
        return name

    def reset_profile(self, name: str) -> None:
        p = self.profiles_dir / f"{sanitize_name(name)}.json"
        if p.exists():
            p.unlink()
        if name == self.profile_name:
            self.activate(name)
