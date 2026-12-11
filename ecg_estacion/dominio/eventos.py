"""Tipos de eventos y cola de prioridad basada en heapq (RF-11).

Prioridades numéricas (menor valor = mayor urgencia):
  0 -> Alarma de contacto perdido (electrodo desconectado / saturación)
  1 -> Alarmas de ritmo (bradicardia y taquicardia)
  2 -> Detección de latido (pulso R y actualización de frecuencia)
  3 -> Mensajes de telemetría y estado del enlace
"""

import heapq
import threading
from dataclasses import dataclass
from enum import IntEnum


class PrioridadEvento(IntEnum):
    CONTACTO = 0
    ALARMA_RITMO = 1
    LATIDO = 2
    TELEMETRIA = 3


@dataclass(slots=True)
class EventoSistema:
    """Evento publicado por los hilos de adquisición o procesamiento."""

    prioridad: PrioridadEvento
    tiempo_s: float
    tipo: str
    detalle: str
    fc_promedio_lpm: float | None = None
    fc_instantanea_lpm: float | None = None
    estado_alarma: str | None = None
    muestra_idx: int | None = None


class ColaPrioridadEventos:
    """Cola segura entre hilos implementada con montículo mínimo (heapq).

    Cada elemento almacenado es la tupla:
        (prioridad, marca_de_tiempo, numero_de_secuencia, evento)
    El número de secuencia desempata en O(1) sin comparar instancias de EventoSistema.
    """

    def __init__(self) -> None:
        self._heap: list[tuple[int, float, int, EventoSistema]] = []
        self._secuencia: int = 0
        self._lock = threading.Lock()

    def publicar(self, evento: EventoSistema) -> None:
        with self._lock:
            self._secuencia += 1
            tupla = (
                int(evento.prioridad),
                float(evento.tiempo_s),
                self._secuencia,
                evento,
            )
            heapq.heappush(self._heap, tupla)

    def extraer_uno(self) -> EventoSistema | None:
        with self._lock:
            if not self._heap:
                return None
            _, _, _, evento = heapq.heappop(self._heap)
            return evento

    def vaciar_todos(self) -> list[EventoSistema]:
        """Extrae todos los eventos pendientes en estricto orden de prioridad y tiempo."""
        extraidos: list[EventoSistema] = []
        with self._lock:
            while self._heap:
                _, _, _, evento = heapq.heappop(self._heap)
                extraidos.append(evento)
        return extraidos

    def __len__(self) -> int:
        with self._lock:
            return len(self._heap)
