"""Fuente de adquisición serie/Bluetooth SPP con reconexión automática <= 5 s (RF-01, RF-02)."""

import time
import numpy as np
import serial
from serial import SerialException
from ecg_estacion.config import (
    BAUDRATE_SERIE,
    TAM_BLOQUE,
    TIEMPO_RECONEXION_S,
    TIMEOUT_SERIE_S,
)
from ecg_estacion.fuentes.base import BloqueMuestras, DataSource
from ecg_estacion.protocolo.analizador import AnalizadorTramas
from ecg_estacion.protocolo.trama import TramaECG


class SerialSource(DataSource):
    """Lee bytes desde un puerto COM o URL socket:// de pyserial y entrega bloques validados."""

    def __init__(
        self,
        puerto: str,
        baudrate: int = BAUDRATE_SERIE,
        timeout_s: float = TIMEOUT_SERIE_S,
        reconexion_s: float = TIEMPO_RECONEXION_S,
    ) -> None:
        self.puerto = puerto
        self.baudrate = int(baudrate)
        self.timeout_s = float(timeout_s)
        self.reconexion_s = float(reconexion_s)

        self._serial: serial.SerialBase | None = None
        self._analizador = AnalizadorTramas()
        self._buffer_tramas: list[TramaECG] = []
        self._activo: bool = False
        self._conectado: bool = False
        self._estado_txt: str = "Inactivo"
        self._ultimo_intento_conexion: float = 0.0
        self.reconexiones_exitosas: int = 0

    @property
    def analizador(self) -> AnalizadorTramas:
        return self._analizador

    @property
    def conectado(self) -> bool:
        return self._conectado

    @property
    def descripcion_estado(self) -> str:
        return self._estado_txt

    def cambiar_puerto(self, nuevo_puerto: str) -> None:
        """Cambia el puerto serie en caliente forzando reconexión inmediata (RF-16)."""
        if nuevo_puerto == self.puerto and self._conectado:
            return
        self.puerto = nuevo_puerto
        self._cerrar_puerto_interno()
        self._ultimo_intento_conexion = 0.0

    def iniciar(self) -> None:
        self._activo = True
        self._analizador.reiniciar()
        self._buffer_tramas.clear()
        self._intentar_conectar()

    def detener(self) -> None:
        self._activo = False
        self._cerrar_puerto_interno()
        self._estado_txt = "Detenido"

    def leer_bloque(self, tam_bloque: int = TAM_BLOQUE) -> BloqueMuestras | None:
        if not self._activo:
            return None

        if not self._conectado or self._serial is None:
            ahora = time.monotonic()
            if (ahora - self._ultimo_intento_conexion) >= self.reconexion_s:
                self._intentar_conectar()
            else:
                time.sleep(0.05)
            return None

        # Acumular hasta completar un bloque de tam_bloque muestras (~100 ms)
        inicio_espera = time.monotonic()
        while len(self._buffer_tramas) < tam_bloque and self._activo:
            try:
                # Leer tamaño proporcional a las tramas faltantes (6 bytes por trama)
                faltantes = max(1, tam_bloque - len(self._buffer_tramas))
                crudos = self._serial.read(faltantes * 6)
            except (SerialException, OSError, AttributeError) as exc:
                self._estado_txt = f"Enlace perdido ({exc}); reconectando..."
                self._cerrar_puerto_interno()
                return None

            if crudos:
                nuevas = self._analizador.alimentar_bytes(crudos)
                if nuevas:
                    self._buffer_tramas.extend(nuevas)
            else:
                # Si en 250 ms no llegan bytes, ceder control para permitir detención o chequeo
                if (time.monotonic() - inicio_espera) >= 0.25:
                    break

        if len(self._buffer_tramas) < tam_bloque:
            return None

        lote = self._buffer_tramas[:tam_bloque]
        del self._buffer_tramas[:tam_bloque]
        return self._empaquetar_lote(lote)

    def _intentar_conectar(self) -> None:
        self._ultimo_intento_conexion = time.monotonic()
        try:
            self._serial = serial.serial_for_url(
                self.puerto,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=self.timeout_s,
            )
            ya_habia = self._estado_txt.startswith("Enlace perdido") or self._estado_txt.startswith("Reconectando")
            self._conectado = True
            self._analizador.reiniciar()
            if ya_habia:
                self.reconexiones_exitosas += 1
            self._estado_txt = f"Conectado a {self.puerto} ({self.baudrate} bps)"
        except (SerialException, OSError):
            self._conectado = False
            self._serial = None
            self._estado_txt = f"Reconectando a {self.puerto}..."

    def _cerrar_puerto_interno(self) -> None:
        self._conectado = False
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
            self._serial = None

    @staticmethod
    def _empaquetar_lote(lote: list[TramaECG]) -> BloqueMuestras:
        n = len(lote)
        contadores = np.empty(n, dtype=np.uint8)
        cuentas = np.empty(n, dtype=np.int32)
        contacto = np.empty(n, dtype=np.bool_)
        overflow = np.empty(n, dtype=np.bool_)
        perdidas = np.empty(n, dtype=np.int32)

        for i, t in enumerate(lote):
            contadores[i] = t.contador
            cuentas[i] = t.cuenta_adc
            contacto[i] = t.contacto_perdido
            overflow[i] = t.desbordamiento_buffer
            perdidas[i] = t.tramas_perdidas

        return BloqueMuestras(
            contadores=contadores,
            cuentas_adc=cuentas,
            contacto_perdido=contacto,
            desbordamiento=overflow,
            tramas_perdidas=perdidas,
            t_monotonic_s=time.monotonic(),
        )
