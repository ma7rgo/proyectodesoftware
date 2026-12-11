"""Definición de la trama de 6 bytes, suma XOR y conversión ADC <-> milivoltios."""

from dataclasses import dataclass
from ecg_estacion.config import (
    CUENTAS_ADC_MAX,
    ESCALA_ADC,
    GANANCIA_DEFAULT,
    V_ADC_REF,
    V_CENTRADO_REF,
)

SYNC_BYTE: int = 0xA5
LONGITUD_TRAMA: int = 6

BANDERA_CONTACTO_PERDIDO: int = 0x01  # Bit 0: electrodo desconectado / saturado
BANDERA_DESBORDAMIENTO: int = 0x02    # Bit 1: overflow del buffer circular en firmware


@dataclass(slots=True)
class TramaECG:
    """Representa una muestra decodificada desde una trama válida de 6 bytes."""

    contador: int
    cuenta_adc: int
    banderas: int
    tramas_perdidas: int = 0

    @property
    def contacto_perdido(self) -> bool:
        return bool(self.banderas & BANDERA_CONTACTO_PERDIDO)

    @property
    def desbordamiento_buffer(self) -> bool:
        return bool(self.banderas & BANDERA_DESBORDAMIENTO)


def calcular_checksum_xor(
    contador: int,
    muestra_alta: int,
    muestra_baja: int,
    banderas: int,
) -> int:
    """Calcula el byte 5 (CHK) como el XOR de los bytes 1 a 4."""
    return (contador ^ muestra_alta ^ muestra_baja ^ banderas) & 0xFF


def empaquetar_trama(
    contador: int,
    cuenta_adc: int,
    contacto_perdido: bool = False,
    desbordamiento: bool = False,
) -> bytes:
    """Construye los 6 bytes exactos que transmite el ATmega328P por UART/HC-05."""
    cont = contador & 0xFF
    cuenta = max(0, min(CUENTAS_ADC_MAX, int(cuenta_adc)))
    alta = (cuenta >> 8) & 0x03
    baja = cuenta & 0xFF
    banderas = 0
    if contacto_perdido:
        banderas |= BANDERA_CONTACTO_PERDIDO
    if desbordamiento:
        banderas |= BANDERA_DESBORDAMIENTO
    chk = calcular_checksum_xor(cont, alta, baja, banderas)
    return bytes((SYNC_BYTE, cont, alta, baja, banderas, chk))


def cuenta_adc_a_mv(cuenta_adc: int | float, ganancia: float = GANANCIA_DEFAULT) -> float:
    """Convierte cuenta del ADC (0..1023) a milivoltios en la entrada del INA128P.

    Fórmula de diseño:
        v_adc = cuenta * 5 / 1024
        senal_mV = 1000 * (v_adc - 2.5) / G
    """
    v_adc = (float(cuenta_adc) * V_ADC_REF) / ESCALA_ADC
    return 1000.0 * (v_adc - V_CENTRADO_REF) / ganancia


def mv_a_cuenta_adc(senal_mv: float, ganancia: float = GANANCIA_DEFAULT) -> int:
    """Operación inversa: convierte potencial ECG en mV a cuenta entera de 10 bits (0..1023)."""
    v_salida = V_CENTRADO_REF + (float(senal_mv) / 1000.0) * ganancia
    cuenta = round((v_salida / V_ADC_REF) * ESCALA_ADC)
    if cuenta < 0:
        return 0
    if cuenta > CUENTAS_ADC_MAX:
        return CUENTAS_ADC_MAX
    return int(cuenta)
