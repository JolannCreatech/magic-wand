"""Enregistrement des gestes MPU6050 : personne_classe_001.csv."""

from __future__ import annotations

import csv
import math
import re
import threading
import time
import unicodedata
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from .mpu import MpuSample

# Durée nominale d'un enregistrement.
DURATION_S = 2.0

HEADER = [
    "timestamp",
    "t_s",
    "ax_z",
    "ay_z",
    "az_z",
    "gx_z",
    "gy_z",
    "gz_z",
    "personne",
    "classe",
    "numero_echantillon",
    "frequence_hz",
]


class Classe(StrEnum):
    """Classes de gestes enregistrées."""

    CERCLE = "cercle"
    ECLAIR = "eclair"
    FENTE = "fente"
    HUIT = "huit"
    EXPE = "expe"
    BRUIT = "bruit"


def _slug(value: str) -> str:
    """Transforme un texte en nom de fichier sûr (sans accents ni espaces)."""
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.lower()).strip("-")
    return slug or "anonyme"


def _next_number(directory: Path, personne: str, classe: Classe) -> int:
    """Numéro d'échantillon suivant pour une personne et une classe données."""
    prefix = f"{_slug(personne)}_{classe.value}_"
    highest = 0
    if directory.is_dir():
        for path in directory.glob(f"{prefix}*.csv"):
            suffix = path.stem[len(prefix) :]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    return highest + 1


class CsvRecorder:
    """Écrit un geste de 2 s dans personne_classe_001.csv.

    Le nombre d'échantillons cible vaut frequence_hz * duree_s (200 par défaut).
    Si le MPU envoie plus vite que la fréquence demandée, les échantillons en
    trop sont ignorés ; l'enregistrement s'arrête quand la cible est atteinte.

    Les 6 axes sont normalisés par axe sur la fenêtre (z-score) : moyenne 0,
    variance 1. Les échantillons sont donc gardés en mémoire et le fichier est
    écrit au moment de l'arrêt.

    Les appels à write() viennent du thread de lecture série ; start() et
    stop() viennent de l'interface. Un verrou protège les données.
    """

    def __init__(
        self,
        directory: Path,
        personne: str,
        classe: Classe,
        freq_hz: int,
        duration_s: float = DURATION_S,
    ) -> None:
        if freq_hz <= 0:
            raise ValueError("La fréquence doit être strictement positive.")

        self.directory = Path(directory)
        self.personne = personne.strip()
        self.classe = classe
        self.freq_hz = freq_hz
        self.duration_s = duration_s
        self.target_samples = max(1, round(freq_hz * duration_s))

        self.numero_echantillon = 0
        self.path: Path | None = None

        self._lock = threading.Lock()
        self._file = None
        self._writer = None
        self._samples: list[MpuSample] = []
        self._count = 0
        self._t0: float | None = None
        self._last_written: float | None = None
        self._min_interval = 1.0 / freq_hz
        self._started: float | None = None

    @property
    def sample_count(self) -> int:
        return self._count

    @property
    def is_complete(self) -> bool:
        return self._count >= self.target_samples

    @property
    def elapsed_s(self) -> float:
        if self._started is None:
            return 0.0
        return time.monotonic() - self._started

    def start(self) -> Path:
        """Crée le fichier CSV et écrit l'en-tête. Renvoie son chemin."""
        self.directory.mkdir(parents=True, exist_ok=True)
        self.numero_echantillon = _next_number(
            self.directory, self.personne, self.classe
        )

        base = (
            f"{_slug(self.personne)}_{self.classe.value}_"
            f"{self.numero_echantillon:03d}"
        )
        path = self.directory / f"{base}.csv"
        while path.exists():
            self.numero_echantillon += 1
            path = (
                self.directory
                / f"{_slug(self.personne)}_{self.classe.value}_"
                f"{self.numero_echantillon:03d}.csv"
            )

        self._file = path.open("w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._writer.writerow(HEADER)
        self._file.flush()
        self.path = path
        self._started = time.monotonic()
        return path

    def write(self, sample: MpuSample) -> None:
        """Garde un échantillon en mémoire si la cadence cible le permet."""
        with self._lock:
            if self._writer is None or self._file is None:
                return
            if self._count >= self.target_samples:
                return

            # Sous-échantillonnage : on ignore les points trop rapprochés.
            if (
                self._last_written is not None
                and sample.timestamp - self._last_written < self._min_interval * 0.9
            ):
                return

            if self._t0 is None:
                self._t0 = sample.timestamp
            self._last_written = sample.timestamp
            self._samples.append(sample)
            self._count += 1

    def _write_normalized(self) -> None:
        """Normalise chaque axe (moyenne 0, variance 1) puis écrit les lignes."""
        if self._writer is None or self._file is None:
            return

        samples = self._samples
        if not samples:
            return

        count = len(samples)
        axes = [
            [sample.ax for sample in samples],
            [sample.ay for sample in samples],
            [sample.az for sample in samples],
            [sample.gx for sample in samples],
            [sample.gy for sample in samples],
            [sample.gz for sample in samples],
        ]

        # Moyenne et écart-type de population (variance divisée par N).
        stats: list[tuple[float, float]] = []
        for values in axes:
            mean = sum(values) / count
            variance = sum((value - mean) ** 2 for value in values) / count
            stats.append((mean, math.sqrt(variance)))

        t0 = self._t0 if self._t0 is not None else samples[0].timestamp
        for sample in samples:
            values = (
                sample.ax,
                sample.ay,
                sample.az,
                sample.gx,
                sample.gy,
                sample.gz,
            )
            normalized = [
                (value - mean) / std if std > 0 else 0.0
                for value, (mean, std) in zip(values, stats)
            ]
            stamp = datetime.fromtimestamp(sample.timestamp).isoformat(
                timespec="milliseconds"
            )
            self._writer.writerow(
                [
                    stamp,
                    f"{sample.timestamp - t0:.4f}",
                    *(f"{value:.6f}" for value in normalized),
                    self.personne,
                    self.classe.value,
                    self.numero_echantillon,
                    self.freq_hz,
                ]
            )
        self._file.flush()

    def stop(self) -> Path | None:
        """Normalise, écrit les lignes puis ferme le fichier."""
        with self._lock:
            if self._file is not None:
                try:
                    self._write_normalized()
                finally:
                    self._file.close()
            self._file = None
            self._writer = None
            self._samples.clear()
        return self.path
