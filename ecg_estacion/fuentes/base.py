"""Clase abstracta DataSource (Patrón Estrategia) y estructura de bloque preasignado."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import numpy as np


@dataclass(slots=True)
class BloqueMuestras:
    """Bloque de muestras (típicamente 36 muestras = 100 ms) para minimizar presión sobre el GC."""

    contadores: np.ndarray        # uint8, shape (N,)
    cuentas_adc: np.ndarray       # int32, shape (N,)
    contacto_perdido: np.ndarray  # bool_, shape (N,)
    desbordamiento: np.ndarray    # bool_, shape (N,)
    tramas_perdidas: np.ndarray   # int32, shape (N,)
    t_monotonic_s: float          # Marca de tiempo monótona de recepción del bloque

    @property
    def tamano(self) -> int:
        return int(self.cuentas_adc.size)


class DataSource(ABC):
    """Interfaz común para fuentes de señal ECG (puerto serie real/virtual o reproducción WFDB)."""

    @abstractmethod
    def iniciar(self) -> None:
        """Abre y prepara el recurso de adquisición."""

    @abstractmethod
    def leer_bloque(self, tam_bloque: int = 36) -> BloqueMuestras | None:
        """Retorna el siguiente bloque de muestras o None si no hay datos o finalizó."""

    @abstractmethod
    def detener(self) -> None:
        """Cierra ordenadamente la fuente de datos."""

    @property
    @abstractmethod
    def conectado(self) -> bool:
        """Indica si el enlace o archivo está activo."""

    @property
    @abstractmethod
    def descripcion_estado(self) -> str:
        """Texto breve de telemetría sobre el estado actual de la fuente."""
