"""Algoritmo de dos punteros O(n + m) para emparejar latidos con tolerancia +-150 ms (pág. 42)."""

from dataclasses import dataclass
import numpy as np
from ecg_estacion.config import FS_HZ, TOLERANCIA_VALIDACION_MS


@dataclass(slots=True)
class ResultadoEmparejamiento:
    """Conteos exactos de verdaderos positivos, falsos positivos y falsos negativos."""

    verdaderos_positivos: int
    falsos_positivos: int
    falsos_negativos: int
    errores_tiempo_ms: np.ndarray


def emparejar_latidos(
    detecciones_muestras: list[int] | np.ndarray,
    referencias_muestras: list[int] | np.ndarray,
    tolerancia_ms: float = TOLERANCIA_VALIDACION_MS,
    fs_hz: float = FS_HZ,
) -> ResultadoEmparejamiento:
    """Recorre dos listas ordenadas con dos punteros y asigna la detección libre más cercana.

    Tolerancia estándar ANSI/AAMI EC57 e informe preliminar: +-150 ms (54 muestras a 360 Hz).
    """
    det = np.sort(np.asarray(detecciones_muestras, dtype=np.int64))
    ref = np.sort(np.asarray(referencias_muestras, dtype=np.int64))
    tol_muestras = int(round((tolerancia_ms / 1000.0) * fs_hz))

    n_det = int(det.size)
    n_ref = int(ref.size)
    usada_det = np.zeros(n_det, dtype=np.bool_)

    j_inicio = 0
    vp = 0
    errores_ms: list[float] = []

    for i in range(n_ref):
        r_idx = int(ref[i])
        while j_inicio < n_det and int(det[j_inicio]) < (r_idx - tol_muestras):
            j_inicio += 1

        mejor_j = -1
        mejor_dist = tol_muestras + 1
        j = j_inicio
        while j < n_det and int(det[j]) <= (r_idx + tol_muestras):
            if not usada_det[j]:
                dist = abs(int(det[j]) - r_idx)
                if dist < mejor_dist:
                    mejor_dist = dist
                    mejor_j = j
            j += 1

        if mejor_j >= 0:
            usada_det[mejor_j] = True
            vp += 1
            err_ms = ((int(det[mejor_j]) - r_idx) / float(fs_hz)) * 1000.0
            errores_ms.append(err_ms)

    fn = n_ref - vp
    fp = int(np.sum(~usada_det))

    return ResultadoEmparejamiento(
        verdaderos_positivos=vp,
        falsos_positivos=fp,
        falsos_negativos=fn,
        errores_tiempo_ms=np.asarray(errores_ms, dtype=np.float64),
    )
