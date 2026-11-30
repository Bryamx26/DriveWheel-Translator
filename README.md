# DriveWheel Translator

Transforme un volant (Logitech G29, G920, Thrustmaster…) en manette Xbox 360 virtuelle, avec une direction
progressive et prévisible, pour les jeux qui ne gèrent pas les volants (GTA V…).

## Installation (Windows)

1. Pilote **ViGEmBus** installé (déjà fait si x360ce fonctionne).
2. `pip install -r requirements.txt`
3. Interface web : `python run_web.py` (ouvre http://127.0.0.1:8729).
   Pour régler depuis ton téléphone : `python run_web.py --host 0.0.0.0`, puis ouvre l'adresse IP du PC sur le port 8729
   (aucun mot de passe : à n'utiliser que sur ton réseau à la maison).
   Interface classique : `python run.py`, ou `build_exe.bat` pour obtenir `dist\G29Mapper.exe`.
4. Recommandé : **HidHide** pour cacher le volant au jeu et éviter les doubles entrées.

Réglages et profils : `%APPDATA%\G29Mapper\` (`settings.json` + `profiles\*.json`).

## Chaîne de traitement

```
Volant ─► InputManager ─► CalibrationManager ─► SteeringProcessor ─► DynamicSteering ─► VirtualController
                                 │                (centre, deadzone,      (slew rate braquage /     (vgamepad /
                                 │                 u = angle/butée,         retour, réponse,          ViGEmBus)
                                 │                 sign(u)·|u|^γ,           vitesse véhicule)
                                 │                 anti-deadzone, limite)
                                 ├─► PedalProcessor ─► gâchettes / axes
                                 └─► ButtonMapper  ─► boutons / D-pad
ConfigManager : réglages matériel globaux + profils de conduite (direction + dynamique)
```

| Module | Fichier |
|---|---|
| Input Manager | `g29mapper/input_manager.py` |
| Calibration Manager | `g29mapper/calibration.py` |
| Steering Processor | `g29mapper/steering.py` |
| Dynamic Steering | `g29mapper/dynamics.py` |
| Pedal Processor | `g29mapper/pedals.py` |
| Button Mapper | `g29mapper/buttons.py` |
| Virtual Controller | `g29mapper/virtual_controller.py` |
| Configuration Manager | `g29mapper/config.py` |
| Boucle 250 Hz + pipeline | `g29mapper/engine.py` |
| Interface Tkinter | `g29mapper/ui.py` |
| Serveur web (API + WebSocket) | `g29mapper/web.py` |
| Interface web | `g29mapper/web/index.html` |

## Réglage conseillé pour GTA

1. G HUB : rotation 900°, et la même valeur dans l'onglet *Volant*.
2. Profil *Simulation réaliste* (100 % à 450°) ou *Direction progressive* (100 % à 360°, γ = 1.4).
3. *Anti-deadzone* : monte-la jusqu'à ce que 2–3° de volant fassent tourner les roues, sans plus.
4. Si la voiture est nerveuse à haute vitesse : γ plus haut, ou mode vitesse *manuel* avec une réduction de 20–30 %.

## Tests

```
pip install pytest httpx
python -m pytest
```

Limites : le force feedback n'est pas transmis (une manette Xbox n'a que des vibrations), et les gâchettes
XInput n'ont que 256 niveaux : toute la chaîne travaille en flottants et ne quantifie qu'à l'envoi.
