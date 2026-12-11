"""Escritor asíncrono de archivos CSV de muestras y eventos con búfer de 64 KB (RF-13).

Formatos oficiales (pág. 40 del informe):
  - CSV de muestras:
      tiempo_s,contador,cuenta_adc,senal_mV,pulso_R,fc_lpm,estado_alarma,bandera_contacto,tramas_perdidas
  - CSV de eventos:
      tiempo_s,tipo,prioridad,detalle
"""

import csv
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO
from ecg_estacion.config import DIR_DATOS


COLUMNAS_MUESTRAS = (
    "tiempo_s",
    "contador",
    "cuenta_adc",
    "senal_mV",
    "pulso_R",
    "fc_lpm",
    "estado_alarma",
    "bandera_contacto",
    "tramas_perdidas",
)

COLUMNAS_EVENTOS = (
    "tiempo_s",
    "tipo",
    "prioridad",
    "detalle",
)


@dataclass(slots=True)
class BloqueRegistroCSV:
    """Lote de filas de muestras y eventos enviado del Hilo 2 al Hilo 3."""

    filas_muestras: list[tuple[str, int, int, str, int, str, str, int, int]]
    filas_eventos: list[tuple[str, str, int, str]]


class EscritorCSVSesion:
    """Gestiona los dos archivos CSV de una sesión con búfer de 64 KB y vaciado cada 1 s."""

    TAM_BUFFER_BYTES = 65536

    def __init__(self, directorio: Path = DIR_DATOS, prefijo: str = "registro_sesion") -> None:
        self.directorio = Path(directorio)
        self.directorio.mkdir(parents=True, exist_ok=True)

        self.ruta_muestras = self.directorio / f"{prefijo}_muestras.csv"
        self.ruta_eventos = self.directorio / f"{prefijo}_eventos.csv"

        self._f_muestras: TextIO | None = None
        self._f_eventos: TextIO | None = None
        self._w_muestras: csv.writer | None = None
        self._w_eventos: csv.writer | None = None
        self._ultimo_flush: float = 0.0

        self.filas_muestras_escritas: int = 0
        self.filas_eventos_escritas: int = 0
        self.bloques_descartados_disco_lento: int = 0

    def abrir(self) -> None:
        self._f_muestras = open(
            self.ruta_muestras,
            mode="w",
            newline="",
            encoding="utf-8",
            buffering=self.TAM_BUFFER_BYTES,
        )
        self._f_eventos = open(
            self.ruta_eventos,
            mode="w",
            newline="",
            encoding="utf-8",
            buffering=self.TAM_BUFFER_BYTES,
        )
        self._w_muestras = csv.writer(self._f_muestras)
        self._w_eventos = csv.writer(self._f_eventos)
        self._w_muestras.writerow(COLUMNAS_MUESTRAS)
        self._w_eventos.writerow(COLUMNAS_EVENTOS)
        self._ultimo_flush = time.monotonic()

    def escribir_lote(self, lote: BloqueRegistroCSV) -> None:
        if self._w_muestras is None or self._w_eventos is None:
            return

        if lote.filas_muestras:
            self._w_muestras.writerows(lote.filas_muestras)
            self.filas_muestras_escritas += len(lote.filas_muestras)

        if lote.filas_eventos:
            self._w_eventos.writerows(lote.filas_eventos)
            self.filas_eventos_escritas += len(lote.filas_eventos)

        ahora = time.monotonic()
        if (ahora - self._ultimo_flush) >= 1.0:
            self.forzar_vaciado()
            self._ultimo_flush = ahora

    def forzar_vaciado(self) -> None:
        if self._f_muestras is not None:
            self._f_muestras.flush()
        if self._f_eventos is not None:
            self._f_eventos.flush()

    def cerrar(self) -> None:
        self.forzar_vaciado()
        if self._f_muestras is not None:
            self._f_muestras.close()
            self._f_muestras = None
        if self._f_eventos is not None:
            self._f_eventos.close()
            self._f_eventos = None
