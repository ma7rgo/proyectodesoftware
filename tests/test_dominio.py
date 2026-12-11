"""Pruebas de RF-07..RF-11: frecuencia promediada, descarte RR, histéresis de alarmas y cola heapq."""

from ecg_estacion.dominio.alarmas import EstadoAlarma, MaquinaAlarmas
from ecg_estacion.dominio.eventos import ColaPrioridadEventos, EventoSistema, PrioridadEvento
from ecg_estacion.dominio.frecuencia import CalculadorFrecuencia


def test_descarte_100_por_ciento_rr_fuera_de_rango_rf08() -> None:
    calc = CalculadorFrecuencia(fs_hz=360)
    calc.registrar_pico_r(0)
    # 72 muestras = 200 ms (< 300 ms) -> debe descartarse
    res_corto = calc.registrar_pico_r(72)
    assert not res_corto.es_valido
    assert calc.rr_descartados == 1

    # +900 muestras = 2500 ms (> 2000 ms) -> debe descartarse
    res_largo = calc.registrar_pico_r(72 + 900)
    assert not res_largo.es_valido
    assert calc.rr_descartados == 2

    # +360 muestras = 1000 ms -> válido (60 lpm)
    res_ok = calc.registrar_pico_r(72 + 900 + 360)
    assert res_ok.es_valido
    assert abs((res_ok.fc_promedio_lpm or 0.0) - 60.0) < 1e-6


def test_histeresis_alarmas_bradicardia_y_prioridad_contacto() -> None:
    maq = MaquinaAlarmas(umbral_bradicardia=50.0, umbral_taquicardia=120.0, histeresis_lpm=5.0)
    assert maq.estado == EstadoAlarma.ESTADO_INDETERMINADO

    # 3 RR válidos a 70 lpm -> NORMAL
    ev = maq.evaluar_latido(fc_promedio_lpm=70.0, cantidad_rr_validos=3, tiempo_s=3.0)
    assert ev is not None
    assert maq.estado == EstadoAlarma.NORMAL

    # 3 latidos consecutivos a 44 lpm (< 50) -> BRADICARDIA
    assert maq.evaluar_latido(44.0, 4, 4.0) is None
    assert maq.evaluar_latido(44.0, 5, 5.0) is None
    ev_bradi = maq.evaluar_latido(44.0, 6, 6.0)
    assert ev_bradi is not None
    assert maq.estado == EstadoAlarma.BRADICARDIA

    # Oscilación en 53 lpm (< 50 + 5 = 55 lpm de histéresis) NO debe cancelar la alarma
    for k in range(6):
        assert maq.evaluar_latido(53.0, 8, 7.0 + k) is None
    assert maq.estado == EstadoAlarma.BRADICARDIA

    # 5 latidos en >= 55 lpm cancelan la alarma y regresan a NORMAL
    for k in range(4):
        assert maq.evaluar_latido(58.0, 8, 15.0 + k) is None
    ev_cancel = maq.evaluar_latido(58.0, 8, 20.0)
    assert ev_cancel is not None
    assert maq.estado == EstadoAlarma.NORMAL

    # Contacto perdido por bandera de firmware sustituye inmediatamente con Prioridad 0
    ev_cont = maq.evaluar_contacto_muestra(cuenta_adc=1022, bandera_firmware=True, tiempo_s=21.0)
    assert ev_cont is not None
    assert ev_cont.prioridad == PrioridadEvento.CONTACTO
    assert maq.estado == EstadoAlarma.CONTACTO_PERDIDO


def test_orden_estricto_cola_prioridad_rf11() -> None:
    cola = ColaPrioridadEventos()
    cola.publicar(EventoSistema(PrioridadEvento.TELEMETRIA, 1.0, "TEL", "baja"))
    cola.publicar(EventoSistema(PrioridadEvento.LATIDO, 1.1, "LAT", "media"))
    cola.publicar(EventoSistema(PrioridadEvento.ALARMA_RITMO, 1.2, "TAQ", "alta"))
    cola.publicar(EventoSistema(PrioridadEvento.CONTACTO, 1.3, "CNT", "critica"))

    orden = [ev.tipo for ev in cola.vaciar_todos()]
    assert orden == ["CNT", "TAQ", "LAT", "TEL"]
