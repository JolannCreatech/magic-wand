"""Petite interface Tkinter pour acquérir les données du MPU6050."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from collections import deque
from pathlib import Path
from tkinter import ttk

from .mpu import MpuReader, MpuSample, available_ports
from .plot import RealtimePlot
from .recording import DURATION_S, Classe, CsvRecorder

DATA_DIR = Path("data")
BAUDRATES = ("9600", "38400", "57600", "115200", "230400")
MAX_FREQ_HZ = 200
RECORDING_TIMEOUT_S = 10.0
PLOT_POINTS = 300

# Enregistrement complet : N captures consécutives du même geste.
BATCH_COUNT = 100
BATCH_PAUSE_S = 2.0
BATCH_BUTTON_TEXT = f"Enregistrement complet ({BATCH_COUNT} × {DURATION_S:g} s)"


class AcquisitionApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("MPU6050 — Acquisition de données")
        self.root.minsize(720, 500)

        self._lock = threading.Lock()
        self._reader: MpuReader | None = None
        self._recorder: CsvRecorder | None = None
        self._latest: MpuSample | None = None
        self._session_samples = 0
        self._error: str | None = None
        self._rate = 0.0
        self._rate_time = time.monotonic()
        self._rate_samples = 0
        self._history: deque[MpuSample] = deque(maxlen=PLOT_POINTS)
        self._last_plot_count = 0

        # État de l'enregistrement complet (lot de BATCH_COUNT captures).
        self._batch_active = False
        self._batch_done = 0
        self._batch_after_id: str | None = None
        self._batch_pause_deadline = 0.0
        self._batch_personne = ""
        self._batch_classe = Classe.CERCLE
        self._batch_freq_hz = 100

        self._build()
        self.refresh_ports()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(50, self._poll)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        style = ttk.Style(self.root)
        style.configure("Value.TLabel", font=("Menlo", 18, "bold"))
        style.configure("SmallValue.TLabel", font=("Menlo", 13, "bold"))
        style.configure("Unit.TLabel", foreground="#777777")
        style.configure("Status.TLabel", foreground="#555555")
        style.configure("Error.TLabel", foreground="#b3261e")
        style.configure("Group.TLabel", font=("TkDefaultFont", 11, "bold"))

        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill="both", expand=True)

        # --- Connexion série
        conn = ttk.LabelFrame(outer, text="Connexion", padding=10)
        conn.pack(fill="x")

        ttk.Label(conn, text="Port").grid(row=0, column=0, sticky="w")
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(conn, textvariable=self.port_var, width=28)
        self.port_combo.grid(row=0, column=1, sticky="ew", padx=(6, 4))

        self.refresh_btn = ttk.Button(conn, text="↻", width=3, command=self.refresh_ports)
        self.refresh_btn.grid(row=0, column=2, padx=(0, 14))

        ttk.Label(conn, text="Bauds").grid(row=0, column=3, sticky="w")
        self.baud_var = tk.StringVar(value="115200")
        self.baud_combo = ttk.Combobox(
            conn, textvariable=self.baud_var, values=BAUDRATES, width=8, state="readonly"
        )
        self.baud_combo.grid(row=0, column=4, padx=(6, 14))

        self.connect_btn = ttk.Button(conn, text="Connecter", command=self.toggle_connection)
        self.connect_btn.grid(row=0, column=5)
        conn.columnconfigure(1, weight=1)

        # --- Visualisation temps réel
        view = ttk.LabelFrame(outer, text="Visualisation temps réel", padding=10)
        view.pack(fill="both", expand=True, pady=(10, 0))

        view_header = ttk.Frame(view)
        view_header.pack(fill="x")
        ttk.Label(view_header, text="Affichage :").pack(side="left")
        self.view_var = tk.StringVar(value="graphs")
        self.graphs_radio = ttk.Radiobutton(
            view_header,
            text="Graphes",
            value="graphs",
            variable=self.view_var,
            command=self._switch_view,
        )
        self.graphs_radio.pack(side="left", padx=(8, 0))
        self.values_radio = ttk.Radiobutton(
            view_header,
            text="Valeurs brutes",
            value="values",
            variable=self.view_var,
            command=self._switch_view,
        )
        self.values_radio.pack(side="left", padx=(8, 0))

        self.view_container = ttk.Frame(view, height=214)
        self.view_container.pack(fill="both", expand=True, pady=(6, 0))
        self.view_container.pack_propagate(False)

        self.plots_frame = ttk.Frame(self.view_container)
        self.plots_frame.pack(fill="both", expand=True)
        self.plots_frame.columnconfigure(0, weight=1)
        self.plots_frame.columnconfigure(1, weight=1)

        self.accel_plot = RealtimePlot(
            self.plots_frame, title="Accéléromètre", unit="g", min_span=0.2
        )
        self.accel_plot.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        self.gyro_plot = RealtimePlot(
            self.plots_frame, title="Gyroscope", unit="°/s", min_span=5.0
        )
        self.gyro_plot.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        self.raw_frame = ttk.Frame(self.view_container)

        self.value_vars = {
            name: tk.StringVar(value="--")
            for name in ("ax", "ay", "az", "gx", "gy", "gz", "temp", "rate")
        }

        accel_values = ttk.Frame(self.raw_frame)
        accel_values.pack(side="left", padx=(14, 70), pady=10)
        ttk.Label(
            accel_values, text="Accéléromètre (g)", style="Group.TLabel"
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        for row, axis in enumerate("xyz", start=1):
            ttk.Label(accel_values, text=axis.upper()).grid(
                row=row, column=0, sticky="w"
            )
            ttk.Label(
                accel_values,
                textvariable=self.value_vars[f"a{axis}"],
                style="Value.TLabel",
            ).grid(row=row, column=1, sticky="e", padx=(18, 0))

        gyro_values = ttk.Frame(self.raw_frame)
        gyro_values.pack(side="left", pady=10)
        ttk.Label(
            gyro_values, text="Gyroscope (°/s)", style="Group.TLabel"
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        for row, axis in enumerate("xyz", start=1):
            ttk.Label(gyro_values, text=axis.upper()).grid(
                row=row, column=0, sticky="w"
            )
            ttk.Label(
                gyro_values,
                textvariable=self.value_vars[f"g{axis}"],
                style="Value.TLabel",
            ).grid(row=row, column=1, sticky="e", padx=(18, 0))

        bottom = ttk.Frame(view)
        bottom.pack(fill="x", pady=(8, 0))
        ttk.Label(bottom, text="Température").pack(side="left")
        ttk.Label(
            bottom, textvariable=self.value_vars["temp"], style="SmallValue.TLabel"
        ).pack(side="left", padx=(8, 3))
        ttk.Label(bottom, text="°C", style="Unit.TLabel").pack(side="left")
        ttk.Label(bottom, text="     ").pack(side="left")
        ttk.Label(bottom, text="Fréquence").pack(side="left")
        ttk.Label(
            bottom, textvariable=self.value_vars["rate"], style="SmallValue.TLabel"
        ).pack(side="left", padx=(8, 3))
        ttk.Label(bottom, text="Hz", style="Unit.TLabel").pack(side="left")

        # --- Enregistrement
        rec = ttk.LabelFrame(outer, text="Enregistrement", padding=10)
        rec.pack(fill="x", pady=(10, 0))

        ttk.Label(rec, text="Prénom").grid(row=0, column=0, sticky="w")
        self.prenom_var = tk.StringVar()
        self.prenom_entry = ttk.Entry(rec, textvariable=self.prenom_var, width=16)
        self.prenom_entry.grid(row=0, column=1, sticky="w", padx=(6, 24))

        ttk.Label(rec, text="Classe").grid(row=0, column=2, sticky="w")
        self.classe_var = tk.StringVar(value=Classe.CERCLE.value)
        self.classe_combo = ttk.Combobox(
            rec,
            textvariable=self.classe_var,
            values=[classe.value for classe in Classe],
            state="readonly",
            width=10,
        )
        self.classe_combo.grid(row=0, column=3, sticky="w", padx=(6, 24))

        ttk.Label(rec, text="Fréq. (Hz)").grid(row=0, column=4, sticky="w")
        self.freq_var = tk.StringVar(value="100")
        self.freq_combo = ttk.Combobox(
            rec, textvariable=self.freq_var, values=("25", "50", "100", "200"), width=6
        )
        self.freq_combo.grid(row=0, column=5, sticky="w", padx=(6, 12))

        ttk.Label(rec, text=f"Durée : {DURATION_S:g} s").grid(
            row=0, column=6, sticky="w"
        )

        self.record_btn = ttk.Button(
            rec,
            text=f"● Enregistrer ({DURATION_S:g} s)",
            command=self.toggle_recording,
            state="disabled",
        )
        self.record_btn.grid(row=1, column=0, columnspan=2, sticky="w", pady=(12, 0))

        self.batch_btn = ttk.Button(
            rec,
            text=BATCH_BUTTON_TEXT,
            command=self.toggle_batch_recording,
            state="disabled",
        )
        self.batch_btn.grid(
            row=1, column=2, columnspan=3, sticky="w", padx=(12, 0), pady=(12, 0)
        )

        self.record_info_var = tk.StringVar(value="")
        ttk.Label(
            rec, textvariable=self.record_info_var, style="Status.TLabel"
        ).grid(row=2, column=0, columnspan=7, sticky="w", pady=(8, 0))

        self.progress = ttk.Progressbar(
            rec, orient="horizontal", mode="determinate", maximum=1.0
        )
        self.progress.grid(row=3, column=0, columnspan=7, sticky="ew", pady=(8, 0))

        self.status_var = tk.StringVar(value="Les fichiers CSV sont écrits dans le dossier data/.")
        self.status_label = ttk.Label(
            outer,
            textvariable=self.status_var,
            style="Status.TLabel",
            wraplength=680,
            justify="left",
        )
        self.status_label.pack(fill="x", pady=(10, 0))

    def _set_status(self, message: str, error: bool = False) -> None:
        """Affiche un message dans la barre de statut, sans boîte de dialogue."""
        self.status_var.set(message)
        self.status_label.configure(style="Error.TLabel" if error else "Status.TLabel")

    def _switch_view(self) -> None:
        if self.view_var.get() == "values":
            self.plots_frame.pack_forget()
            self.raw_frame.pack(fill="both", expand=True)
        else:
            self.raw_frame.pack_forget()
            self.plots_frame.pack(fill="both", expand=True)
            self.accel_plot.refresh()
            self.gyro_plot.refresh()

    def _reset_values(self) -> None:
        for name in ("ax", "ay", "az", "gx", "gy", "gz", "temp", "rate"):
            self.value_vars[name].set("--")

    def _clear_plots(self) -> None:
        with self._lock:
            self._history.clear()
        self._last_plot_count = 0
        self.accel_plot.clear()
        self.gyro_plot.clear()

    def _reset_progress(self) -> None:
        self.progress.configure(value=0.0)

    # --------------------------------------------------------------- Ports
    def refresh_ports(self) -> None:
        ports = available_ports()
        self.port_combo.configure(values=ports)
        if self._reader is None:
            if self.port_var.get().strip() not in ports:
                self.port_var.set(ports[0] if ports else "")
        if ports:
            self._set_status(f"{len(ports)} port(s) série détecté(s).")
        else:
            self._set_status(
                "Aucun port détecté : branche la carte puis clique sur ↻."
            )

    # ----------------------------------------------------------- Connexion
    def toggle_connection(self) -> None:
        if self._reader is not None:
            self._disconnect()
        else:
            self._connect()

    def _connect(self) -> None:
        port = self.port_var.get().strip()
        if not port:
            self._set_status("Sélectionne un port série avant de te connecter.", error=True)
            self.port_combo.focus_set()
            return

        try:
            baudrate = int(self.baud_var.get())
        except ValueError:
            self._set_status("Vitesse invalide : la vitesse doit être un nombre.", error=True)
            self.baud_combo.focus_set()
            return

        reader: MpuReader | None = None
        try:
            reader = MpuReader(port, baudrate, self._on_sample, self._on_error)
            reader.start()
        except Exception as exc:
            if reader is not None:
                reader.stop()
            self._set_status(f"Connexion impossible sur {port} : {exc}", error=True)
            return

        self._reader = reader
        with self._lock:
            self._session_samples = 0
            self._latest = None
        self._rate = 0.0
        self._rate_time = time.monotonic()
        self._rate_samples = 0
        self.record_info_var.set("")
        self._reset_values()
        self._clear_plots()
        self._reset_progress()

        self.connect_btn.configure(text="Déconnecter")
        self.port_combo.configure(state="disabled")
        self.baud_combo.configure(state="disabled")
        self.refresh_btn.configure(state="disabled")
        self._unlock_recording_controls()
        self._set_status(f"Connecté à {port} — en attente de données…")

    def _disconnect(self) -> None:
        self._cancel_batch()
        self._stop_recording()

        reader, self._reader = self._reader, None
        if reader is not None:
            reader.stop()

        self.connect_btn.configure(text="Connecter")
        self.port_combo.configure(state="normal")
        self.baud_combo.configure(state="readonly")
        self.refresh_btn.configure(state="normal")
        self.record_btn.configure(state="disabled")
        self.batch_btn.configure(state="disabled")
        self._reset_values()
        self._clear_plots()
        self._reset_progress()
        self.record_info_var.set("")
        self._set_status("Déconnecté.")

    # ---------------------------------------------------- Thread de lecture
    def _on_sample(self, sample: MpuSample) -> None:
        with self._lock:
            self._latest = sample
            self._session_samples += 1
            self._history.append(sample)
            recorder = self._recorder
            if recorder is not None:
                try:
                    recorder.write(sample)
                except OSError as exc:
                    self._error = f"Écriture CSV impossible : {exc}"
                    recorder.stop()

    def _on_error(self, message: str) -> None:
        with self._lock:
            self._error = message

    # ------------------------------------------------------------ Rythme UI
    def _poll(self) -> None:
        self.root.after(50, self._poll)

        with self._lock:
            latest = self._latest
            count = self._session_samples
            history = list(self._history)
            error = self._error
            self._error = None
            recorder = self._recorder

        if latest is not None:
            self.value_vars["ax"].set(f"{latest.ax:+.2f}")
            self.value_vars["ay"].set(f"{latest.ay:+.2f}")
            self.value_vars["az"].set(f"{latest.az:+.2f}")
            self.value_vars["gx"].set(f"{latest.gx:+.1f}")
            self.value_vars["gy"].set(f"{latest.gy:+.1f}")
            self.value_vars["gz"].set(f"{latest.gz:+.1f}")
            self.value_vars["temp"].set(f"{latest.temp:.1f}")

        if history and count != self._last_plot_count:
            self._last_plot_count = count
            self.accel_plot.set_values(
                [(item.timestamp, item.ax, item.ay, item.az) for item in history]
            )
            self.gyro_plot.set_values(
                [(item.timestamp, item.gx, item.gy, item.gz) for item in history]
            )

        now = time.monotonic()
        if self._reader is not None and now - self._rate_time >= 0.5:
            elapsed = now - self._rate_time
            self._rate = (count - self._rate_samples) / elapsed
            self._rate_time = now
            self._rate_samples = count
            self.value_vars["rate"].set(f"{self._rate:.0f}")

        if recorder is not None:
            self.progress.configure(
                value=min(1.0, recorder.sample_count / recorder.target_samples)
            )
            if self._batch_active:
                self.record_info_var.set(
                    f"Capture {self._batch_done + 1} / {BATCH_COUNT} — "
                    f"{recorder.sample_count} / {recorder.target_samples} "
                    "échantillons"
                )
            else:
                self.record_info_var.set(
                    f"{recorder.sample_count} / {recorder.target_samples} "
                    "échantillons"
                )
            if recorder.is_complete:
                self._stop_recording(completed=True)
            elif recorder.elapsed_s > RECORDING_TIMEOUT_S:
                self._stop_recording(timed_out=True)

        if error is not None:
            self._disconnect()
            self._set_status(f"Connexion perdue : {error}", error=True)

    # ------------------------------------------------------- Enregistrement
    def _set_inputs_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.prenom_entry.configure(state=state)
        self.classe_combo.configure(state="readonly" if enabled else "disabled")
        self.freq_combo.configure(state=state)

    def _lock_recording_controls(self, batch: bool) -> None:
        self._set_inputs_enabled(False)
        self.record_btn.configure(
            text="■ Arrêter", state="disabled" if batch else "normal"
        )
        self.batch_btn.configure(
            text="■ Arrêter le lot" if batch else BATCH_BUTTON_TEXT,
            state="normal" if batch else "disabled",
        )

    def _unlock_recording_controls(self) -> None:
        self._set_inputs_enabled(True)
        state = "normal" if self._reader is not None else "disabled"
        self.record_btn.configure(
            text=f"● Enregistrer ({DURATION_S:g} s)", state=state
        )
        self.batch_btn.configure(text=BATCH_BUTTON_TEXT, state=state)

    def _validated_inputs(self) -> tuple[str, Classe, int] | None:
        if self._reader is None:
            self._set_status("Connecte la carte avant d'enregistrer.", error=True)
            return None

        personne = self.prenom_var.get().strip()
        if not personne:
            self._set_status("Renseigne le prénom avant d'enregistrer.", error=True)
            self.prenom_entry.focus_set()
            return None

        try:
            classe = Classe(self.classe_var.get())
        except ValueError:
            self._set_status("Choisis une classe de geste valide.", error=True)
            self.classe_combo.focus_set()
            return None

        try:
            freq_hz = int(self.freq_var.get().strip())
        except ValueError:
            self._set_status(
                "Fréquence invalide : la fréquence doit être un nombre entier.",
                error=True,
            )
            self.freq_combo.focus_set()
            return None
        if not 1 <= freq_hz <= MAX_FREQ_HZ:
            self._set_status(
                f"Fréquence invalide : choisis entre 1 et {MAX_FREQ_HZ} Hz.",
                error=True,
            )
            self.freq_combo.focus_set()
            return None

        return personne, classe, freq_hz

    def _new_recorder(
        self, personne: str, classe: Classe, freq_hz: int
    ) -> CsvRecorder | None:
        recorder: CsvRecorder | None = None
        try:
            recorder = CsvRecorder(DATA_DIR, personne, classe, freq_hz, DURATION_S)
            recorder.start()
        except (OSError, ValueError) as exc:
            if recorder is not None:
                recorder.abort()
            self._set_status(f"Impossible de créer le fichier : {exc}", error=True)
            return None
        return recorder

    def toggle_recording(self) -> None:
        if self._recorder is not None:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        if self._batch_active or self._recorder is not None:
            return
        inputs = self._validated_inputs()
        if inputs is None:
            return

        recorder = self._new_recorder(*inputs)
        if recorder is None:
            return

        with self._lock:
            self._recorder = recorder

        self._lock_recording_controls(batch=False)
        self._reset_progress()
        self.record_info_var.set(f"0 / {recorder.target_samples} échantillons")
        self._set_status(f"Enregistrement → {recorder.path}")

    # --------------------------------------------- Enregistrement complet
    def toggle_batch_recording(self) -> None:
        if self._batch_active:
            self._cancel_batch()
        else:
            self._start_batch()

    def _start_batch(self) -> None:
        if self._batch_active or self._recorder is not None:
            return
        inputs = self._validated_inputs()
        if inputs is None:
            return

        self._batch_personne, self._batch_classe, self._batch_freq_hz = inputs
        self._batch_active = True
        self._batch_done = 0
        self._batch_pause_deadline = 0.0
        self._lock_recording_controls(batch=True)
        self._reset_progress()

        target = max(1, round(self._batch_freq_hz * DURATION_S))
        self.record_info_var.set(
            f"Capture 1 / {BATCH_COUNT} — 0 / {target} échantillons"
        )
        self._set_status(
            f"Enregistrement complet : {BATCH_COUNT} captures de "
            f"{DURATION_S:g} s — capture 1 / {BATCH_COUNT}"
        )
        self._start_batch_capture()

    def _start_batch_capture(self) -> None:
        self._batch_after_id = None
        if not self._batch_active:
            return
        if self._reader is None:
            self._finish_batch("Connexion perdue : lot interrompu.", error=True)
            return

        recorder = self._new_recorder(
            self._batch_personne, self._batch_classe, self._batch_freq_hz
        )
        if recorder is None:
            detail = self.status_var.get()
            self._finish_batch(detail, error=True)
            return

        with self._lock:
            self._recorder = recorder

        self._reset_progress()
        self.record_info_var.set(
            f"Capture {self._batch_done + 1} / {BATCH_COUNT} — "
            f"0 / {recorder.target_samples} échantillons"
        )
        self._set_status(
            f"Capture {self._batch_done + 1} / {BATCH_COUNT} → {recorder.path}"
        )

    def _schedule_batch_capture(self) -> None:
        self._batch_pause_deadline = time.monotonic() + BATCH_PAUSE_S
        self._tick_batch_pause()

    def _tick_batch_pause(self) -> None:
        self._batch_after_id = None
        if not self._batch_active:
            return
        remaining = self._batch_pause_deadline - time.monotonic()
        if remaining <= 0:
            self._start_batch_capture()
            return
        self.record_info_var.set(
            f"{self._batch_done} / {BATCH_COUNT} terminé — "
            f"prochaine capture dans {remaining:.1f} s"
        )
        self._batch_after_id = self.root.after(100, self._tick_batch_pause)

    def _cancel_batch_schedule(self) -> None:
        if self._batch_after_id is not None:
            self.root.after_cancel(self._batch_after_id)
            self._batch_after_id = None

    def _finish_batch(self, message: str, error: bool = False) -> None:
        self._batch_active = False
        self._cancel_batch_schedule()
        if error:
            self._reset_progress()
        self._unlock_recording_controls()
        self._set_status(message, error=error)

    def _cancel_batch(self) -> None:
        if not self._batch_active:
            return
        self._batch_active = False
        self._cancel_batch_schedule()
        with self._lock:
            recorder, self._recorder = self._recorder, None
        if recorder is not None:
            # Une capture interrompue est incomplète : on ne la garde pas.
            try:
                recorder.abort()
            except OSError:
                pass
        self._unlock_recording_controls()
        self._reset_progress()
        self.record_info_var.set(
            f"{self._batch_done} / {BATCH_COUNT} captures terminées"
        )
        self._set_status(
            f"Lot interrompu : {self._batch_done} / {BATCH_COUNT} "
            "captures terminées."
        )

    def _stop_recording(self, completed: bool = False, timed_out: bool = False) -> None:
        with self._lock:
            recorder, self._recorder = self._recorder, None
        if recorder is None:
            return

        try:
            path = recorder.stop()
        except OSError as exc:
            write_error = str(exc)
            path = recorder.path
        else:
            write_error = None

        if self._batch_active:
            self._after_batch_capture(recorder, path, write_error, completed)
            return

        self._unlock_recording_controls()
        self.progress.configure(
            value=min(1.0, recorder.sample_count / recorder.target_samples)
        )
        self.record_info_var.set(
            f"{recorder.sample_count} / {recorder.target_samples} échantillons"
        )
        if write_error is not None:
            self._set_status(f"Écriture CSV impossible : {write_error}", error=True)
        elif path is not None:
            if timed_out:
                self._set_status(
                    f"Acquisition incomplète : {recorder.sample_count} / "
                    f"{recorder.target_samples} échantillons reçus. "
                    "Vérifie la connexion et la fréquence.",
                    error=True,
                )
            elif completed:
                self._set_status(
                    f"Terminé : {recorder.sample_count} échantillons → {path}"
                )
            else:
                self._set_status(
                    f"Enregistré : {recorder.sample_count} échantillons → {path}"
                )

    @staticmethod
    def _discard_partial(path: Path | None) -> None:
        """Supprime une capture de lot incomplète."""
        if path is None:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _after_batch_capture(
        self,
        recorder: CsvRecorder,
        path: Path | None,
        write_error: str | None,
        completed: bool,
    ) -> None:
        if write_error is not None:
            self._discard_partial(path)
            self._reset_progress()
            self.record_info_var.set(
                f"{self._batch_done} / {BATCH_COUNT} captures terminées"
            )
            self._finish_batch(
                f"Lot interrompu — écriture CSV impossible : {write_error}",
                error=True,
            )
            return
        if not completed:
            self._discard_partial(path)
            self._reset_progress()
            self.record_info_var.set(
                f"{self._batch_done} / {BATCH_COUNT} captures terminées"
            )
            self._finish_batch(
                f"Lot interrompu — acquisition incomplète "
                f"({recorder.sample_count} / {recorder.target_samples} "
                "échantillons).",
                error=True,
            )
            return

        self._batch_done += 1
        if self._batch_done >= BATCH_COUNT:
            self.progress.configure(value=1.0)
            self.record_info_var.set(
                f"{self._batch_done} / {BATCH_COUNT} captures terminées"
            )
            self._finish_batch(
                f"Enregistrement complet terminé : {self._batch_done} "
                f"fichiers enregistrés dans {DATA_DIR}/."
            )
            return

        self.record_info_var.set(
            f"{self._batch_done} / {BATCH_COUNT} terminé — pause"
        )
        self.progress.configure(value=1.0)
        self._set_status(
            f"Capture {self._batch_done} / {BATCH_COUNT} enregistrée → {path}"
        )
        self._schedule_batch_capture()

    # -------------------------------------------------------------- Fermeture
    def on_close(self) -> None:
        self._cancel_batch()
        self._stop_recording()
        self._cancel_batch_schedule()
        reader, self._reader = self._reader, None
        if reader is not None:
            reader.stop()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    AcquisitionApp(root)
    root.mainloop()
