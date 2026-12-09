"""Graphes temps réel pour l'accéléromètre et le gyroscope."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

SERIES = (
    ("X", "#e05c3e"),
    ("Y", "#2f9e44"),
    ("Z", "#2867d6"),
)


class RealtimePlot(ttk.Frame):
    """Graphe défilant avec une case à cocher par axe (X, Y, Z)."""

    def __init__(self, master, title: str, unit: str, min_span: float) -> None:
        super().__init__(master)
        self._min_span = min_span
        self._values: list[tuple[float, float, float, float]] = []
        self._visible = [tk.BooleanVar(value=True) for _ in SERIES]

        header = ttk.Frame(self)
        header.pack(fill="x")

        ttk.Label(header, text=title, style="Group.TLabel").pack(side="left")
        for index, (label, _color) in enumerate(SERIES):
            check = ttk.Checkbutton(
                header,
                text=label,
                variable=self._visible[index],
                command=self._redraw,
            )
            check.pack(side="left", padx=(10, 0))

        ttk.Label(header, text=unit, style="Unit.TLabel").pack(side="right")

        self.canvas = tk.Canvas(
            self,
            height=160,
            background="#ffffff",
            highlightthickness=1,
            highlightbackground="#d9d9d9",
        )
        self.canvas.pack(fill="both", expand=True, pady=(6, 0))
        self.canvas.bind("<Configure>", lambda _event: self._redraw())

    def set_values(self, values: list[tuple[float, float, float, float]]) -> None:
        """Met à jour les données : (timestamp, x, y, z)."""
        self._values = values
        self._redraw()

    def refresh(self) -> None:
        """Redessine avec les dernières données mémorisées."""
        self._redraw()

    def clear(self) -> None:
        self._values = []
        self._redraw()

    # --------------------------------------------------------------- dessin
    def _redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")

        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width <= 2 or height <= 2:
            return

        pad_left, pad_right, pad_top, pad_bottom = 40, 8, 8, 16
        plot_width = width - pad_left - pad_right
        plot_height = height - pad_top - pad_bottom
        if plot_width <= 10 or plot_height <= 10:
            return

        if not self._values:
            canvas.create_text(
                width / 2,
                height / 2,
                text="En attente de données…",
                fill="#9a9a9a",
            )
            return

        visible = [index for index, var in enumerate(self._visible) if var.get()]
        if not visible:
            canvas.create_text(
                width / 2,
                height / 2,
                text="Aucun axe affiché",
                fill="#9a9a9a",
            )
            return

        all_values = [row[1 + index] for row in self._values for index in visible]
        y_min = min(all_values)
        y_max = max(all_values)
        if y_max - y_min < self._min_span:
            center = (y_max + y_min) / 2
            y_min = center - self._min_span / 2
            y_max = center + self._min_span / 2
        else:
            margin = (y_max - y_min) * 0.1
            y_min -= margin
            y_max += margin

        t_min = self._values[0][0]
        t_max = self._values[-1][0]
        if t_max <= t_min:
            t_max = t_min + 1.0

        def sx(timestamp: float) -> float:
            return pad_left + (timestamp - t_min) / (t_max - t_min) * plot_width

        def sy(value: float) -> float:
            return pad_top + (y_max - value) / (y_max - y_min) * plot_height

        # Grille horizontale
        for step in range(4):
            y = pad_top + step * plot_height / 3
            canvas.create_line(
                pad_left, y, pad_left + plot_width, y, fill="#ededed"
            )

        # Ligne zéro
        if y_min < 0 < y_max:
            zero_y = sy(0.0)
            canvas.create_line(
                pad_left,
                zero_y,
                pad_left + plot_width,
                zero_y,
                fill="#c8c8c8",
                dash=(4, 4),
            )

        # Repères verticaux
        for step in range(1, 4):
            x = pad_left + step * plot_width / 3
            canvas.create_line(
                x, pad_top, x, pad_top + plot_height, fill="#f4f4f4"
            )

        # Graduations en ordonnée
        canvas.create_text(
            pad_left - 5,
            pad_top,
            text=self._format_value(y_max),
            anchor="e",
            fill="#8a8a8a",
            font=("Menlo", 8),
        )
        canvas.create_text(
            pad_left - 5,
            pad_top + plot_height,
            text=self._format_value(y_min),
            anchor="e",
            fill="#8a8a8a",
            font=("Menlo", 8),
        )

        # Durée affichée
        canvas.create_text(
            pad_left + plot_width,
            height - 2,
            text=f"{t_max - t_min:.1f} s",
            anchor="se",
            fill="#9a9a9a",
            font=("Menlo", 8),
        )

        # Courbes
        for index in visible:
            color = SERIES[index][1]
            coords: list[float] = []
            for row in self._values:
                coords.extend((sx(row[0]), sy(row[1 + index])))
            if len(coords) >= 4:
                canvas.create_line(*coords, fill=color, width=1.5)

    @staticmethod
    def _format_value(value: float) -> str:
        if abs(value) >= 10:
            return f"{value:.0f}"
        if abs(value) >= 1:
            return f"{value:.1f}"
        return f"{value:.2f}"
