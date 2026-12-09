"""Lecture du MPU6050 sur le port série (firmware AI.ino en sortie CSV)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

import serial
from serial.tools import list_ports


@dataclass(frozen=True, slots=True)
class MpuSample:
    """Un échantillon du MPU6050 (unités : g, °/s, °C)."""

    timestamp: float
    ax: float
    ay: float
    az: float
    gx: float
    gy: float
    gz: float
    temp: float


def available_ports() -> list[str]:
    """Liste les ports série, en mettant les adaptateurs USB en premier."""
    hints = ("usb", "acm", "serial", "wch")
    devices = [port.device for port in list_ports.comports()]
    return sorted(
        devices, key=lambda device: (not any(h in device.lower() for h in hints), device)
    )


def parse_line(line: str) -> MpuSample | None:
    """Convertit une ligne CSV du MPU en échantillon, sinon renvoie None.

    Les lignes de commentaire (commençant par #) et l'en-tête sont ignorés.
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None

    parts = line.split(",")
    if len(parts) < 7:
        return None

    try:
        ax, ay, az, gx, gy, gz, temp = (float(value) for value in parts[:7])
    except ValueError:
        return None

    return MpuSample(time.time(), ax, ay, az, gx, gy, gz, temp)


class MpuReader:
    """Lit le port série dans un thread et transmet chaque échantillon."""

    def __init__(
        self,
        port: str,
        baudrate: int,
        on_sample: Callable[[MpuSample], None],
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        # L'ouverture est faite ici pour signaler tout de suite un port invalide.
        self._serial = serial.Serial(port, baudrate, timeout=0.2)
        self._on_sample = on_sample
        self._on_error = on_error
        self._running = False
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> str:
        return self._serial.port

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run, name="mpu-reader", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        error: str | None = None
        try:
            while self._running:
                raw = self._serial.readline()
                if not raw:
                    continue
                sample = parse_line(raw.decode("ascii", errors="ignore"))
                if sample is not None:
                    self._on_sample(sample)
        except (serial.SerialException, OSError) as exc:
            if self._running:
                error = str(exc)
        finally:
            try:
                self._serial.close()
            except (serial.SerialException, OSError):
                pass
            if error is not None and self._on_error is not None:
                self._on_error(error)

    def stop(self) -> None:
        """Arrête le thread de lecture et ferme le port."""
        self._running = False
        try:
            self._serial.close()
        except (serial.SerialException, OSError):
            pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
