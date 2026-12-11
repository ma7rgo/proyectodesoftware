"""Cadena de filtrado digital causal con estado persistente entre bloques (RF-03, RF-04, RF-05)."""

import numpy as np
from scipy import signal
from ecg_estacion.config import (
    FS_HZ,
    NOTCH_DEFAULT_HZ,
    NOTCH_Q,
    PASABANDA_QRS_HIGH_HZ,
    PASABANDA_QRS_LOW_HZ,
    PASABANDA_VIS_HIGH_HZ,
    PASABANDA_VIS_LOW_HZ,
)


def disenar_notch_sos(frecuencia_hz: float = NOTCH_DEFAULT_HZ, q: float = NOTCH_Q, fs_hz: float = FS_HZ) -> np.ndarray:
    """Diseña un filtro Notch digital IIR de Q = 30 en secciones de segundo orden (RF-03)."""
    if frecuencia_hz not in (50.0, 60.0):
        raise ValueError(f"La frecuencia Notch debe ser 50.0 o 60.0 Hz, recibido: {frecuencia_hz}")
    b, a = signal.iirnotch(w0=frecuencia_hz, Q=q, fs=fs_hz)
    return signal.tf2sos(b, a)


def disenar_pasabanda_vis_sos(
    low_hz: float = PASABANDA_VIS_LOW_HZ,
    high_hz: float = PASABANDA_VIS_HIGH_HZ,
    fs_hz: float = FS_HZ,
) -> np.ndarray:
    """Diseña el pasa-banda Butterworth de 4.º orden de 0.5 a 40 Hz para visualización (RF-04)."""
    return signal.butter(N=4, Wn=[low_hz, high_hz], btype="bandpass", fs=fs_hz, output="sos")


def disenar_pasabanda_qrs_sos(
    low_hz: float = PASABANDA_QRS_LOW_HZ,
    high_hz: float = PASABANDA_QRS_HIGH_HZ,
    fs_hz: float = FS_HZ,
) -> np.ndarray:
    """Diseña el pasa-banda Butterworth de 5 a 15 Hz que maximiza la energía del complejo QRS."""
    return signal.butter(N=2, Wn=[low_hz, high_hz], btype="bandpass", fs=fs_hz, output="sos")


class CadenaFiltrosECG:
    """Procesa bloques de muestras conservando el vector de estado zi entre llamadas (RF-05).

    Produce dos salidas sincronizadas por bloque:
      1. senal_vis: Notch (50/60 Hz, Q=30) + Pasa-banda Butterworth 0.5-40 Hz
      2. senal_qrs: Notch (50/60 Hz, Q=30) + Pasa-banda Butterworth 5-15 Hz
    """

    def __init__(
        self,
        frecuencia_notch_hz: float = NOTCH_DEFAULT_HZ,
        fs_hz: float = FS_HZ,
    ) -> None:
        self._fs_hz = float(fs_hz)
        self._frecuencia_notch_hz = float(frecuencia_notch_hz)

        self._sos_notch = disenar_notch_sos(self._frecuencia_notch_hz, NOTCH_Q, self._fs_hz)
        self._sos_vis = disenar_pasabanda_vis_sos(fs_hz=self._fs_hz)
        self._sos_qrs = disenar_pasabanda_qrs_sos(fs_hz=self._fs_hz)

        self._zi_notch = np.zeros((self._sos_notch.shape[0], 2), dtype=np.float64)
        self._zi_vis = np.zeros((self._sos_vis.shape[0], 2), dtype=np.float64)
        self._zi_qrs = np.zeros((self._sos_qrs.shape[0], 2), dtype=np.float64)

    @property
    def frecuencia_notch_hz(self) -> float:
        return self._frecuencia_notch_hz

    def configurar_notch(self, frecuencia_hz: float) -> None:
        """Cambia la frecuencia del Notch (50 o 60 Hz) en caliente sin reiniciar (RF-16)."""
        nueva = float(frecuencia_hz)
        if nueva == self._frecuencia_notch_hz:
            return
        self._sos_notch = disenar_notch_sos(nueva, NOTCH_Q, self._fs_hz)
        self._zi_notch = np.zeros((self._sos_notch.shape[0], 2), dtype=np.float64)
        self._frecuencia_notch_hz = nueva

    def reiniciar_estado(self) -> None:
        self._zi_notch.fill(0.0)
        self._zi_vis.fill(0.0)
        self._zi_qrs.fill(0.0)

    def procesar_bloque(self, muestras_mv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Filtra un bloque de muestras en mV garantizando continuidad exacta en fronteras."""
        x = np.asarray(muestras_mv, dtype=np.float64)
        if x.size == 0:
            vacio = np.empty(0, dtype=np.float64)
            return vacio, vacio

        sin_red, self._zi_notch = signal.sosfilt(self._sos_notch, x, zi=self._zi_notch)
        senal_vis, self._zi_vis = signal.sosfilt(self._sos_vis, sin_red, zi=self._zi_vis)
        senal_qrs, self._zi_qrs = signal.sosfilt(self._sos_qrs, sin_red, zi=self._zi_qrs)
        return senal_vis, senal_qrs
