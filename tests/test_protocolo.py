"""Pruebas unitarias de RF-01 (trama de 6 bytes, XOR, resincronización y pérdida de tramas)."""

from ecg_estacion.protocolo.analizador import AnalizadorTramas
from ecg_estacion.protocolo.trama import (
    SYNC_BYTE,
    cuenta_adc_a_mv,
    empaquetar_trama,
    mv_a_cuenta_adc,
)


def test_empaquetado_y_conversion_adc_mv() -> None:
    # Señal nula (0 mV) debe centrarse alrededor de 2.5 V -> cuenta 512
    c0 = mv_a_cuenta_adc(0.0, ganancia=300.0)
    assert c0 == 512
    assert abs(cuenta_adc_a_mv(512, ganancia=300.0)) < 1e-9

    # Onda R típica de +1.5 mV -> +0.45 V sobre 2.5 V = 2.95 V -> ~604 cuentas
    c_r = mv_a_cuenta_adc(1.5, ganancia=300.0)
    mv_rec = cuenta_adc_a_mv(c_r, ganancia=300.0)
    assert abs(mv_rec - 1.5) < 0.02


def test_resincronizacion_tras_sync_falso_en_ruido() -> None:
    """Verifica pág. 40: si falla CHK tras un 0xA5 espurio, no pierde la trama válida anidada."""
    analizador = AnalizadorTramas()
    trama_valida = empaquetar_trama(contador=7, cuenta_adc=640, contacto_perdido=False)

    # Prependemos un 0xA5 falso seguido inmediatamente de la trama real
    flujo_con_falso_sync = bytes([0x11, SYNC_BYTE]) + trama_valida
    extraidas = analizador.alimentar_bytes(flujo_con_falso_sync)

    assert len(extraidas) == 1
    assert extraidas[0].contador == 7
    assert extraidas[0].cuenta_adc == 640
    assert analizador.tramas_corruptas == 1


def test_deteccion_huecos_contador_mod_256() -> None:
    analizador = AnalizadorTramas()
    t1 = empaquetar_trama(contador=254, cuenta_adc=512)
    t2 = empaquetar_trama(contador=1, cuenta_adc=515)  # Faltaron 255 y 0 -> 2 perdidas
    res = analizador.alimentar_bytes(t1 + t2)

    assert len(res) == 2
    assert res[0].tramas_perdidas == 0
    assert res[1].tramas_perdidas == 2
    assert analizador.tramas_perdidas_acumuladas == 2
