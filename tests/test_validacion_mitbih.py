"""Pruebas de integración RF-06, RF-14 y RF-15 con registros reales MIT-BIH 100, 106 y 119."""

import numpy as np
from ecg_estacion.config import GANANCIA_DEFAULT
from ecg_estacion.dsp.filtros import CadenaFiltrosECG
from ecg_estacion.dsp.pan_tompkins import DetectorPanTompkins
from ecg_estacion.fuentes.reproduccion import ReplaySource, cargar_senal_y_anotaciones_mitbih
from ecg_estacion.protocolo.analizador import AnalizadorTramas
from ecg_estacion.protocolo.trama import cuenta_adc_a_mv, empaquetar_trama, mv_a_cuenta_adc
from ecg_estacion.validacion.metricas import evaluar_registro_mitbih


def test_equivalencia_exacta_pipeline_serie_vs_wfdb_rf14() -> None:
    """Verifica RF-14: detecciones idénticas entre flujo serie de 6 bytes y ReplaySource WFDB."""
    # Tomamos los primeros 30 segundos (10 800 muestras) del registro real MIT-BIH 100
    senal_mv, _, fs = cargar_senal_y_anotaciones_mitbih("100")
    segmento_mv = senal_mv[: 30 * fs]

    # Camino A: Empaquetar como tramas UART de 6 bytes -> AnalizadorTramas -> DSP
    analizador = AnalizadorTramas()
    flujo_uart = bytearray()
    for idx, mv in enumerate(segmento_mv):
        cuenta = mv_a_cuenta_adc(float(mv), GANANCIA_DEFAULT)
        flujo_uart.extend(empaquetar_trama(contador=idx & 0xFF, cuenta_adc=cuenta))

    tramas = analizador.alimentar_bytes(flujo_uart)
    filtros_a = CadenaFiltrosECG(60.0, fs)
    det_a = DetectorPanTompkins(fs)
    picos_serie: list[int] = []
    for i in range(0, len(tramas), 36):
        lote = tramas[i : i + 36]
        mv_blk = np.array([cuenta_adc_a_mv(t.cuenta_adc, GANANCIA_DEFAULT) for t in lote])
        vis, qrs = filtros_a.procesar_bloque(mv_blk)
        picos_serie.extend(det_a.procesar_bloque(vis, qrs))

    # Camino B: ReplaySource WFDB directo en bloques de 36 muestras -> DSP
    fuente_wfdb = ReplaySource(registro_id="100", tiempo_real=False, ciclico=False)
    fuente_wfdb.iniciar()
    filtros_b = CadenaFiltrosECG(60.0, fs)
    det_b = DetectorPanTompkins(fs)
    picos_wfdb: list[int] = []
    muestras_leidas = 0
    while muestras_leidas < segmento_mv.size:
        blk = fuente_wfdb.leer_bloque(36)
        assert blk is not None
        mv_blk = np.array([cuenta_adc_a_mv(c, GANANCIA_DEFAULT) for c in blk.cuentas_adc])
        vis, qrs = filtros_b.procesar_bloque(mv_blk)
        picos_wfdb.extend(det_b.procesar_bloque(vis, qrs))
        muestras_leidas += blk.tamano
    fuente_wfdb.detener()

    assert picos_serie == picos_wfdb
    assert len(picos_serie) >= 30


def test_criterios_clinicos_mitbih_100_106_119_rf06_rf15() -> None:
    """Verifica Sensibilidad >= 95 % y VPP >= 95 % en los tres registros de referencia."""
    for rec_id in ("100", "106", "119"):
        m = evaluar_registro_mitbih(rec_id)
        assert m.sensibilidad_pct >= 95.0, f"Sensibilidad baja en {rec_id}: {m.sensibilidad_pct:.2f}%"
        assert m.vpp_pct >= 95.0, f"VPP bajo en {rec_id}: {m.vpp_pct:.2f}%"
        assert m.tiempo_p99_bloque_ms <= 20.0
