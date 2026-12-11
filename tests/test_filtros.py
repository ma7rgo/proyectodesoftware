"""Pruebas de RF-03 (Notch Q=30), RF-04 (Butterworth 0.5-40 Hz) y RF-05 (continuidad SOS por bloques)."""

import numpy as np
from scipy import signal
from ecg_estacion.dsp.filtros import (
    CadenaFiltrosECG,
    disenar_notch_sos,
    disenar_pasabanda_vis_sos,
)


def test_atenuacion_notch_50_y_60_hz() -> None:
    for f0 in (50.0, 60.0):
        sos = disenar_notch_sos(frecuencia_hz=f0, q=30.0, fs_hz=360.0)
        _, h = signal.sosfreqz(sos, worN=[f0], fs=360.0)
        atenuacion_db = -20.0 * np.log10(max(abs(h[0]), 1e-12))
        assert atenuacion_db >= 30.0


def test_respuesta_pasabanda_butterworth_rf04() -> None:
    sos = disenar_pasabanda_vis_sos(0.5, 40.0, fs_hz=360.0)
    frecuencias = [0.1, 5.0, 15.0, 100.0]
    _, h = signal.sosfreqz(sos, worN=frecuencias, fs=360.0)
    ganancias_db = 20.0 * np.log10(np.maximum(np.abs(h), 1e-12))

    # Atenuación >= 20 dB en 0.1 Hz y en 100 Hz
    assert ganancias_db[0] <= -20.0
    assert ganancias_db[3] <= -20.0
    # Ganancia en banda de paso 0 +- 0.5 dB
    assert abs(ganancias_db[1]) <= 0.5
    assert abs(ganancias_db[2]) <= 0.5


def test_continuidad_exacta_por_bloques_rf05() -> None:
    rng = np.random.default_rng(42)
    senal_completa = rng.normal(0.0, 1.0, size=360 * 5)

    # Pasada única
    c_unica = CadenaFiltrosECG(frecuencia_notch_hz=60.0, fs_hz=360.0)
    vis_unica, qrs_unica = c_unica.procesar_bloque(senal_completa)

    # Procesamiento en bloques de 36 muestras (100 ms)
    c_bloques = CadenaFiltrosECG(frecuencia_notch_hz=60.0, fs_hz=360.0)
    partes_vis = []
    partes_qrs = []
    for i in range(0, senal_completa.size, 36):
        v, q = c_bloques.procesar_bloque(senal_completa[i : i + 36])
        partes_vis.append(v)
        partes_qrs.append(q)

    vis_bloques = np.concatenate(partes_vis)
    qrs_bloques = np.concatenate(partes_qrs)

    err_rel_vis = np.linalg.norm(vis_unica - vis_bloques) / np.linalg.norm(vis_unica)
    err_rel_qrs = np.linalg.norm(qrs_unica - qrs_bloques) / np.linalg.norm(qrs_unica)
    assert err_rel_vis <= 1e-9
    assert err_rel_qrs <= 1e-9
