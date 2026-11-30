"""Interface Tkinter : réglages, profils et visualisation temps réel."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .buttons import BUTTON_TARGETS
from .config import ConfigManager
from .engine import Engine
from .pedals import PEDAL_TARGETS
from .steering import SteeringProcessor

PEDAL_LABELS = {"throttle": "Accélérateur", "brake": "Frein", "clutch": "Embrayage"}
BG, GRID, BLUE, ORANGE, GREY = "#1b1d22", "#33363d", "#4aa3ff", "#ff9f3a", "#8a8f98"


def rate_fmt(v: float) -> str:
    return "illimitée" if v <= 0 else f"{v:.1f}/s"


class App:
    def __init__(self, root: tk.Tk, cfg: ConfigManager | None = None, engine_factory=Engine):
        self.root = root
        self.cfg = cfg or ConfigManager()
        self.engine_factory = engine_factory
        self.engine: Engine | None = None
        self.bindings: list = []
        self.detect_target: str | None = None

        root.title("G29 Mapper — direction naturelle")
        root.minsize(1120, 700)
        self._build()
        self.start_engine()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(33, self.refresh)

    # ------------------------------------------------------------ widgets génériques
    def slider(self, parent, row, label, getter, key, lo, hi, step, fmt="{:.2f}"):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        var = tk.DoubleVar(value=getter()[key])
        val = ttk.Label(parent, width=10, anchor="e")

        def apply(*_):
            x = round(var.get() / step) * step
            x = int(round(x)) if float(step).is_integer() else round(x, 4)
            getter()[key] = x
            val.config(text=fmt(x) if callable(fmt) else fmt.format(x))

        ttk.Scale(parent, from_=lo, to=hi, variable=var, length=230,
                  command=lambda _v: apply()).grid(row=row, column=1, padx=6)
        val.grid(row=row, column=2, sticky="e")
        self.bindings.append((var, getter, key, apply))
        apply()

    def check(self, parent, row, label, getter, key, col=0):
        var = tk.BooleanVar(value=getter()[key])

        def apply(*_):
            getter()[key] = bool(var.get())

        ttk.Checkbutton(parent, text=label, variable=var, command=apply).grid(
            row=row, column=col, columnspan=3, sticky="w", pady=3)
        self.bindings.append((var, getter, key, apply))

    def combo(self, parent, row, label, getter, key, values, col=0, width=10):
        if label:
            ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", pady=3)
            col += 1
        var = tk.StringVar(value=getter()[key])
        cb = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=width)
        cb.grid(row=row, column=col, sticky="w", padx=6)

        def apply(*_):
            getter()[key] = var.get()

        cb.bind("<<ComboboxSelected>>", apply)
        self.bindings.append((var, getter, key, apply))

    def spin(self, parent, row, label, getter, key, lo, hi, col=0):
        if label:
            ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", pady=3)
            col += 1
        var = tk.IntVar(value=getter()[key])

        def apply(*_):
            try:
                getter()[key] = int(var.get())
            except (tk.TclError, ValueError):
                pass

        ttk.Spinbox(parent, from_=lo, to=hi, textvariable=var, width=5, command=apply).grid(
            row=row, column=col, sticky="w", padx=6)
        var.trace_add("write", apply)
        self.bindings.append((var, getter, key, apply))

    def sync_vars(self):
        for var, getter, key, apply in self.bindings:
            var.set(getter()[key])
            apply()

    # ------------------------------------------------------------ construction
    def _build(self):
        S = self.cfg.settings
        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="Profil :").pack(side="left")
        self.profile_var = tk.StringVar(value=self.cfg.profile_name)
        self.profile_cb = ttk.Combobox(top, textvariable=self.profile_var, state="readonly", width=24,
                                       values=self.cfg.list_profiles())
        self.profile_cb.pack(side="left", padx=6)
        self.profile_cb.bind("<<ComboboxSelected>>", lambda e: self.load_profile(self.profile_var.get()))
        ttk.Button(top, text="Enregistrer", command=self.save_profile).pack(side="left", padx=2)
        ttk.Button(top, text="Enregistrer sous…", command=self.save_profile_as).pack(side="left", padx=2)
        ttk.Button(top, text="Réinitialiser", command=self.reset_profile).pack(side="left", padx=2)
        self.run_btn = ttk.Button(top, text="Arrêter", command=self.toggle_engine)
        self.run_btn.pack(side="right")

        body = ttk.Frame(self.root, padding=(10, 0))
        body.pack(fill="both", expand=True)
        nb = ttk.Notebook(body)
        nb.pack(side="left", fill="y")
        viz = ttk.Frame(body, padding=(12, 0))
        viz.pack(side="left", fill="both", expand=True)

        # --- Volant
        t = ttk.Frame(nb, padding=10); nb.add(t, text="Volant")
        wheel = lambda: S["wheel"]
        ttk.Label(t, text="Nom du volant").grid(row=0, column=0, sticky="w")
        self.filter_var = tk.StringVar(value=S["device"]["name_filter"])
        ttk.Entry(t, textvariable=self.filter_var, width=16).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Button(t, text="Reconnecter", command=self.reconnect).grid(row=0, column=2)
        self.device_lbl = ttk.Label(t, foreground=GREY); self.device_lbl.grid(row=1, column=0, columnspan=3, sticky="w")
        self.ctrl_lbl = ttk.Label(t, foreground=GREY); self.ctrl_lbl.grid(row=2, column=0, columnspan=3, sticky="w")
        self.slider(t, 3, "Rotation (identique à G HUB)", wheel, "rotation_deg", 180, 1080, 10, "{:.0f}°")
        self.spin(t, 4, "Axe de direction", wheel, "steer_axis", 0, 7)
        self.check(t, 5, "Inverser la direction", wheel, "invert")
        self.check(t, 6, "Centre automatique au branchement", lambda: S["calibration"], "auto_center")
        bf = ttk.Frame(t); bf.grid(row=7, column=0, columnspan=3, sticky="w", pady=6)
        ttk.Button(bf, text="Calibrer le centre (volant droit)", command=self.calib_center).pack(side="left")
        ttk.Button(bf, text="Réinitialiser", command=self.reset_center).pack(side="left", padx=6)
        self.center_lbl = ttk.Label(t, foreground=GREY); self.center_lbl.grid(row=8, column=0, columnspan=3, sticky="w")

        # --- Direction
        t = ttk.Frame(nb, padding=10); nb.add(t, text="Direction")
        st = lambda: self.cfg.profile["steering"]
        self.slider(t, 0, "Butée : 100 % à", st, "angle_max_deg", 20, 540, 5, "{:.0f}°")
        self.slider(t, 1, "Deadzone volant", st, "deadzone_deg", 0, 5, 0.1, "{:.1f}°")
        self.slider(t, 2, "Courbe γ", st, "gamma", 0.5, 2.5, 0.05)
        gf = ttk.Frame(t); gf.grid(row=3, column=0, columnspan=3, sticky="w")
        for g, txt in ((0.7, "0.7 sensible"), (1.0, "1.0 linéaire"), (1.3, "1.3 progressif"), (1.6, "1.6 très progressif")):
            ttk.Button(gf, text=txt, command=lambda g=g: self.set_value(st, "gamma", g)).pack(side="left", padx=1)
        self.slider(t, 4, "Amplitude max", st, "output_limit", 0.3, 1.0, 0.01, lambda v: f"{v * 100:.0f} %")
        self.slider(t, 5, "Anti-deadzone du jeu", st, "anti_deadzone", 0, 0.4, 0.01, lambda v: f"{v * 100:.0f} %")
        ttk.Label(t, foreground=GREY, wraplength=380, justify="left", text=(
            "u = angle / butée → sortie = sign(u)·|u|^γ.\n"
            "L'anti-deadzone saute la zone morte interne du jeu (GTA ignore ~20 % du stick) : "
            "augmente-la si les petits mouvements ne font rien, baisse-la si le centre est nerveux.")
        ).grid(row=6, column=0, columnspan=3, sticky="w", pady=8)

        # --- Dynamique
        t = ttk.Frame(nb, padding=10); nb.add(t, text="Dynamique")
        dy = lambda: self.cfg.profile["dynamics"]
        self.slider(t, 0, "Vitesse de braquage", dy, "steer_rate", 0, 20, 0.5, rate_fmt)
        self.slider(t, 1, "Vitesse de retour au centre", dy, "return_rate", 0, 20, 0.5, rate_fmt)
        self.slider(t, 2, "Temps de réponse", dy, "response_ms", 0, 100, 1, "{:.0f} ms")
        self.combo(t, 3, "Comportement selon la vitesse", dy, "speed_mode", ["off", "manual"])
        self.slider(t, 4, "Vitesse supposée (manuel)", dy, "manual_speed", 0, 1, 0.05, lambda v: f"{v * 100:.0f} %")
        self.slider(t, 5, "Réduction à haute vitesse", dy, "high_speed_reduction", 0, 0.8, 0.05, lambda v: f"{v * 100:.0f} %")
        ttk.Label(t, foreground=GREY, wraplength=380, justify="left", text=(
            "Vitesses en pleine course par seconde (0 = illimitée, aucun retard).\n"
            "Le temps de réponse ajoute un filtre : garde-le à 0 sauf si le volant tremble.\n"
            "La vitesse du véhicule n'est pas lisible dans GTA : le mode manuel réduit "
            "l'amplitude d'un pourcentage fixe.")
        ).grid(row=6, column=0, columnspan=3, sticky="w", pady=8)

        # --- Pédales
        t = ttk.Frame(nb, padding=10); nb.add(t, text="Pédales")
        for r, name in enumerate(("throttle", "brake", "clutch")):
            lf = ttk.LabelFrame(t, text=PEDAL_LABELS[name], padding=6)
            lf.grid(row=r, column=0, sticky="ew", pady=3)
            pc = lambda n=name: S["pedals"][n]
            self.spin(lf, 0, "Axe", pc, "axis", 0, 7)
            self.combo(lf, 0, "Sortie", pc, "target", PEDAL_TARGETS, col=2, width=7)
            self.slider(lf, 1, "Deadzone", pc, "deadzone", 0, 0.3, 0.01, lambda v: f"{v * 100:.0f} %")
            self.slider(lf, 2, "Courbe γ", pc, "gamma", 0.5, 2.5, 0.05)
        self.pedal_btn = ttk.Button(t, text="Calibrer les pédales", command=self.toggle_pedal_calib)
        self.pedal_btn.grid(row=3, column=0, sticky="w", pady=6)
        ttk.Label(t, foreground=GREY, text="Clique pédales relâchées, appuie à fond sur chacune, puis « Terminer ».").grid(
            row=4, column=0, sticky="w")

        # --- Boutons
        t = ttk.Frame(nb, padding=10); nb.add(t, text="Boutons")
        self.tree = ttk.Treeview(t, columns=("wheel", "pad"), show="headings", height=11)
        self.tree.heading("wheel", text="Bouton volant"); self.tree.heading("pad", text="Manette")
        self.tree.column("wheel", width=120); self.tree.column("pad", width=120)
        self.tree.grid(row=0, column=0, columnspan=3, sticky="nsew")
        self.target_var = tk.StringVar(value="A")
        ttk.Combobox(t, textvariable=self.target_var, values=BUTTON_TARGETS, state="readonly", width=8).grid(
            row=1, column=0, sticky="w", pady=6)
        self.detect_btn = ttk.Button(t, text="Assigner (appuie sur un bouton)", command=self.start_detect)
        self.detect_btn.grid(row=1, column=1, padx=4)
        ttk.Button(t, text="Supprimer", command=self.delete_mapping).grid(row=1, column=2)
        self.check(t, 2, "Croix directionnelle → D-pad", lambda: S, "hat_to_dpad")
        self.pressed_lbl = ttk.Label(t, foreground=GREY); self.pressed_lbl.grid(row=3, column=0, columnspan=3, sticky="w")
        self.fill_tree()

        # --- Visualisation
        self.readout = ttk.Label(viz, font=("Segoe UI", 11, "bold"))
        self.readout.pack(anchor="w")
        self.readout2 = ttk.Label(viz, foreground=GREY)
        self.readout2.pack(anchor="w")
        ttk.Label(viz, text="Courbe : angle physique → stick   (pointillés = joystick linéaire)").pack(anchor="w", pady=(8, 0))
        self.curve = tk.Canvas(viz, width=460, height=240, bg=BG, highlightthickness=0)
        self.curve.pack(anchor="w")
        ttk.Label(viz, text="Historique 3 s :  gris = entrée normalisée u   orange = sortie envoyée").pack(anchor="w", pady=(8, 0))
        self.hist = tk.Canvas(viz, width=460, height=130, bg=BG, highlightthickness=0)
        self.hist.pack(anchor="w")
        self.bars = tk.Canvas(viz, width=460, height=78, bg=BG, highlightthickness=0)
        self.bars.pack(anchor="w", pady=(8, 0))
        self.raw_lbl = ttk.Label(viz, foreground=GREY)
        self.raw_lbl.pack(anchor="w")

        self.status = ttk.Label(self.root, padding=(10, 6), wraplength=940, justify="left")
        self.status.pack(fill="x", side="bottom")

    # ------------------------------------------------------------ actions
    def set_value(self, getter, key, value):
        getter()[key] = value
        self.sync_vars()

    def load_profile(self, name):
        self.cfg.activate(name)
        self.sync_vars()

    def save_profile(self):
        self.cfg.save_profile()
        self.cfg.save_settings()
        self.flash(f"Profil « {self.cfg.profile_name} » enregistré")

    def save_profile_as(self):
        name = simpledialog.askstring("Enregistrer sous", "Nom du profil :", parent=self.root)
        if not name:
            return
        try:
            saved = self.cfg.save_profile(name)
        except ValueError as e:
            messagebox.showerror("Profil", str(e))
            return
        self.profile_cb.config(values=self.cfg.list_profiles())
        self.profile_var.set(saved)
        self.flash(f"Profil « {saved} » enregistré")

    def reset_profile(self):
        name = self.cfg.profile_name
        if self.cfg.is_builtin(name):
            msg = f"Remettre « {name} » à ses valeurs d'origine ?"
        else:
            msg = f"Supprimer le profil « {name} » ?"
        if not messagebox.askyesno("Profil", msg):
            return
        self.cfg.reset_profile(name)
        if not self.cfg.is_builtin(name):
            self.cfg.activate("Personnalisé")
            self.profile_var.set("Personnalisé")
            self.profile_cb.config(values=self.cfg.list_profiles())
        self.sync_vars()

    def reconnect(self):
        self.cfg.settings["device"]["name_filter"] = self.filter_var.get().strip()
        if self.engine:
            self.engine.request_reconnect()

    def calib_center(self):
        if self.engine:
            self.engine.calibrate_center_now()

    def reset_center(self):
        if self.engine:
            self.engine.calib.reset_center()
        else:
            self.cfg.settings["calibration"]["center_raw"] = 0.0

    def toggle_pedal_calib(self):
        if not self.engine:
            return
        c = self.engine.calib
        if c.capturing_pedals:
            c.finish_pedal_capture()
            self.pedal_btn.config(text="Calibrer les pédales")
        else:
            self.engine.start_pedal_calibration()
            self.pedal_btn.config(text="Terminer la calibration")

    def fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for idx, tgt in sorted(self.cfg.settings["buttons"].items(), key=lambda kv: int(kv[0])):
            self.tree.insert("", "end", iid=idx, values=(f"#{idx}", tgt))

    def start_detect(self):
        self.detect_target = self.target_var.get()
        self.detect_btn.config(text="Appuie sur un bouton du volant…")

    def delete_mapping(self):
        for iid in self.tree.selection():
            self.cfg.settings["buttons"].pop(iid, None)
        self.fill_tree()

    def start_engine(self):
        self.engine = self.engine_factory(self.cfg)
        self.engine.start()
        self.run_btn.config(text="Arrêter")

    def toggle_engine(self):
        if self.engine and self.engine.is_alive():
            self.engine.stop()
            self.engine = None
            self.run_btn.config(text="Démarrer")
        else:
            self.start_engine()

    def flash(self, text):
        self._flash = text
        self.root.after(3000, lambda: setattr(self, "_flash", None))

    def on_close(self):
        try:
            self.cfg.save_settings()
        except OSError:
            pass
        if self.engine:
            self.engine.stop()
            self.engine.join(timeout=1.0)
        self.root.destroy()

    # ------------------------------------------------------------ rafraîchissement
    def refresh(self):
        if self.engine:
            snap, hist = self.engine.snapshot()
        else:
            snap, hist = {"status": "Arrêté", "angle": 0.0, "u": 0.0, "shaped": 0.0, "output": 0.0,
                          "pedals": {}, "raw_axes": [], "pressed_idx": [], "warnings": []}, []

        if self.detect_target and snap.get("pressed_idx"):
            idx = str(snap["pressed_idx"][0])
            self.cfg.settings["buttons"][idx] = self.detect_target
            self.detect_target = None
            self.detect_btn.config(text="Assigner (appuie sur un bouton)")
            self.fill_tree()
            self.tree.selection_set(idx)

        self.readout.config(text=f"Volant {snap['angle']:+7.1f}°    u = {snap['u']:+.3f}    "
                                 f"stick {snap['output'] * 100:+5.1f} %")
        self.readout2.config(text=f"Avant dynamique {snap['shaped'] * 100:+5.1f} %   "
                                  f"{snap.get('hz', 0):.0f} Hz   "
                                  f"LT {snap.get('lt', 0) * 100:.0f} % · RT {snap.get('rt', 0) * 100:.0f} %")
        self.device_lbl.config(text=f"Volant détecté : {snap.get('device') or '—'}")
        self.ctrl_lbl.config(text=f"Sortie : {snap.get('controller') or '—'}")
        self.center_lbl.config(text=f"Centre brut : {self.cfg.settings['calibration']['center_raw']:+.4f}")
        axes = snap.get("raw_axes") or []
        self.raw_lbl.config(text="Axes bruts : " + "  ".join(f"{i}:{v:+.3f}" for i, v in enumerate(axes)))
        self.pressed_lbl.config(text="Boutons appuyés : " + (", ".join(f"#{i}" for i in snap.get("pressed_idx", [])) or "—"))
        if self.engine and not self.engine.calib.capturing_pedals:
            self.pedal_btn.config(text="Calibrer les pédales")

        self.draw_curve(snap)
        self.draw_history(hist)
        self.draw_bars(snap.get("pedals", {}))

        parts = [getattr(self, "_flash", None) or snap.get("status", "")]
        if snap.get("calib_msg"):
            parts.append(snap["calib_msg"])
        parts += snap.get("warnings", [])
        self.status.config(text="   •   ".join(p for p in parts if p))
        self.root.after(33, self.refresh)

    def draw_curve(self, snap):
        c, W, H = self.curve, 460, 240
        c.delete("all")
        rot = self.cfg.settings["wheel"]["rotation_deg"]
        params = self.cfg.profile["steering"]
        half = rot / 2
        X = lambda a: (a + half) / rot * W
        Y = lambda v: H / 2 - v * (H / 2 - 8)
        for v in (-1, -0.5, 0.5, 1):
            c.create_line(0, Y(v), W, Y(v), fill=GRID)
        c.create_line(0, Y(0), W, Y(0), fill="#4a4e57")
        c.create_line(X(0), 0, X(0), H, fill="#4a4e57")
        amax = SteeringProcessor.effective_angle_max(params, rot)
        for a in (-amax, amax):
            c.create_line(X(a), 0, X(a), H, fill=GRID, dash=(2, 3))
        c.create_text(X(amax) - 4, 10, text=f"butée {amax:.0f}°", fill=GREY, anchor="e", font=("Segoe UI", 8))
        lin = [(X(a), Y(max(-1, min(1, a / amax)))) for a in (-half, -amax, amax, half)]
        c.create_line(*[p for xy in lin for p in xy], fill=GREY, dash=(4, 4))
        pts = []
        n = 240
        for i in range(n + 1):
            a = -half + rot * i / n
            pts += [X(a), Y(SteeringProcessor.shape(a, params, rot)[1])]
        c.create_line(*pts, fill=BLUE, width=2)
        a = snap["angle"]
        x = X(a)
        c.create_oval(x - 5, Y(snap["shaped"]) - 5, x + 5, Y(snap["shaped"]) + 5, outline=BLUE, width=2)
        c.create_oval(x - 4, Y(snap["output"]) - 4, x + 4, Y(snap["output"]) + 4, fill=ORANGE, outline="")
        c.create_text(6, H - 8, text=f"-{half:.0f}°", fill=GREY, anchor="w", font=("Segoe UI", 8))
        c.create_text(W - 6, H - 8, text=f"+{half:.0f}°", fill=GREY, anchor="e", font=("Segoe UI", 8))

    def draw_history(self, hist):
        c, W, H = self.hist, 460, 130
        c.delete("all")
        c.create_line(0, H / 2, W, H / 2, fill=GRID)
        if len(hist) < 2:
            return
        step = max(1, len(hist) // 230)
        pts = hist[::step]
        n = len(pts)
        Y = lambda v: H / 2 - v * (H / 2 - 6)
        for k, color, w in ((0, GREY, 1), (1, ORANGE, 2)):
            line = []
            for i, p in enumerate(pts):
                line += [W * i / (n - 1), Y(p[k])]
            c.create_line(*line, fill=color, width=w)

    def draw_bars(self, pedals):
        c, W = self.bars, 460
        c.delete("all")
        for r, (name, color) in enumerate((("throttle", "#3ccf6e"), ("brake", "#ff5a5a"), ("clutch", "#c08cff"))):
            y = 4 + r * 25
            v = pedals.get(name, 0.0)
            c.create_text(4, y + 9, text=PEDAL_LABELS[name], fill=GREY, anchor="w", font=("Segoe UI", 9))
            c.create_rectangle(100, y, W - 50, y + 18, outline=GRID)
            c.create_rectangle(100, y, 100 + v * (W - 150), y + 18, fill=color, width=0)
            c.create_text(W - 4, y + 9, text=f"{v * 100:.1f} %", fill=GREY, anchor="e", font=("Segoe UI", 9))


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()
