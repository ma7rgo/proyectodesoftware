"""Máquina de 6 estados para sincronizar y validar tramas binarias de 6 bytes (RF-01)."""

from enum import IntEnum
from ecg_estacion.protocolo.trama import (
    LONGITUD_TRAMA,
    SYNC_BYTE,
    TramaECG,
    calcular_checksum_xor,
)


class EstadoAnalizador(IntEnum):
    """Seis estados explícitos del analizador de protocolo serie."""

    BUSCAR_SYNC = 0
    LEER_CONTADOR = 1
    LEER_MUESTRA_ALTA = 2
    LEER_MUESTRA_BAJA = 3
    LEER_BANDERAS = 4
    VERIFICAR_CHECKSUM = 5


class AnalizadorTramas:
    """Sincroniza tramas de 6 bytes, verifica XOR y cuantifica pérdidas de enlace.

    Si la verificación XOR falla, retrocede al byte inmediatamente posterior al
    SYNC descartado para no perder una trama válida anidada tras ruido en línea.
    """

    def __init__(self) -> None:
        self._estado: EstadoAnalizador = EstadoAnalizador.BUSCAR_SYNC
        self._ventana = bytearray()
        self._ultimo_contador: int | None = None

        self.tramas_validas: int = 0
        self.tramas_corruptas: int = 0
        self.tramas_perdidas_acumuladas: int = 0
        self.bytes_descartados_sync: int = 0

    @property
    def estado(self) -> EstadoAnalizador:
        return self._estado

    def reiniciar(self) -> None:
        """Reinicia la sincronía conservando o limpiando contadores de sesión."""
        self._estado = EstadoAnalizador.BUSCAR_SYNC
        self._ventana.clear()
        self._ultimo_contador = None

    def alimentar_bytes(self, datos: bytes | bytearray | memoryview) -> list[TramaECG]:
        """Procesa un flujo arbitrario de bytes y devuelve las tramas válidas extraídas."""
        if not datos:
            return []

        salida: list[TramaECG] = []
        cola_bytes = bytearray(datos)
        idx = 0
        n = len(cola_bytes)

        while idx < n:
            b = cola_bytes[idx]
            idx += 1

            if self._estado == EstadoAnalizador.BUSCAR_SYNC:
                if b == SYNC_BYTE:
                    self._ventana.clear()
                    self._ventana.append(b)
                    self._estado = EstadoAnalizador.LEER_CONTADOR
                else:
                    self.bytes_descartados_sync += 1

            elif self._estado == EstadoAnalizador.LEER_CONTADOR:
                self._ventana.append(b)
                self._estado = EstadoAnalizador.LEER_MUESTRA_ALTA

            elif self._estado == EstadoAnalizador.LEER_MUESTRA_ALTA:
                self._ventana.append(b)
                self._estado = EstadoAnalizador.LEER_MUESTRA_BAJA

            elif self._estado == EstadoAnalizador.LEER_MUESTRA_BAJA:
                self._ventana.append(b)
                self._estado = EstadoAnalizador.LEER_BANDERAS

            elif self._estado == EstadoAnalizador.LEER_BANDERAS:
                self._ventana.append(b)
                self._estado = EstadoAnalizador.VERIFICAR_CHECKSUM

            elif self._estado == EstadoAnalizador.VERIFICAR_CHECKSUM:
                self._ventana.append(b)
                trama = self._validar_ventana_actual()
                if trama is not None:
                    salida.append(trama)
                    self._ventana.clear()
                    self._estado = EstadoAnalizador.BUSCAR_SYNC
                else:
                    # Falla de XOR o bits reservados no nulos: reinyectar los 5 bytes posteriores al 0xA5 falso
                    self.tramas_corruptas += 1
                    remanente = bytes(self._ventana[1:LONGITUD_TRAMA])
                    self._ventana.clear()
                    self._estado = EstadoAnalizador.BUSCAR_SYNC
                    cola_bytes[idx:idx] = remanente
                    n = len(cola_bytes)

        return salida

    def _validar_ventana_actual(self) -> TramaECG | None:
        _, cont, alta, baja, banderas, chk = self._ventana

        # Bits 7..2 de MUESTRA_ALTA y bits 7..2 de BANDERAS deben ser cero según especificación
        if (alta & 0xFC) != 0 or (banderas & 0xFC) != 0:
            return None

        chk_esperado = calcular_checksum_xor(cont, alta, baja, banderas)
        if chk != chk_esperado:
            return None

        cuenta_adc = ((alta & 0x03) << 8) | baja
        perdidas = 0
        if self._ultimo_contador is not None:
            diferencia = (cont - self._ultimo_contador) & 0xFF
            if diferencia == 0:
                perdidas = 256
            elif diferencia > 1:
                perdidas = diferencia - 1

        self._ultimo_contador = cont
        self.tramas_validas += 1
        self.tramas_perdidas_acumuladas += perdidas

        return TramaECG(
            contador=cont,
            cuenta_adc=cuenta_adc,
            banderas=banderas,
            tramas_perdidas=perdidas,
        )
