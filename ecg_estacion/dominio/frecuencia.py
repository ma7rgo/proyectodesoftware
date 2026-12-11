"""Cálculo de intervalos RR válidos y frecuencia cardíaca promediada (RF-07, RF-08)."""

from collections import deque
from dataclasses import dataclass
from ecg_estacion.config import (
    FS_HZ,
    RR_MAX_MS,
    RR_MIN_MS,
    VENTANA_PROMEDIO_RR,
)


@dataclass(slots=True)
class ResultadoLatidoRR:
    """Resultado de procesar un nuevo instante de pico R."""

    rr_ms: float | None
    es_valido: bool
    fc_promedio_lpm: float | None
    fc_instantanea_lpm: float | None
    cantidad_rr_validos: int


class CalculadorFrecuencia:
    """Mantiene una cola fija de 8 intervalos RR válidos entre 300 y 2000 ms."""

    def __init__(
        self,
        fs_hz: float = FS_HZ,
        rr_min_ms: float = RR_MIN_MS,
        rr_max_ms: float = RR_MAX_MS,
        ventana_rr: int = VENTANA_PROMEDIO_RR,
    ) -> None:
        self._fs_hz = float(fs_hz)
        self._rr_min_ms = float(rr_min_ms)
        self._rr_max_ms = float(rr_max_ms)
        self._rr_cola: deque[float] = deque(maxlen=ventana_rr)
        self._ultima_muestra_r: int | None = None
        self.rr_descartados: int = 0
        self.fc_promedio_actual: float | None = None
        self.fc_instantanea_actual: float | None = None

    @property
    def intervalos_rr_ms(self) -> tuple[float, ...]:
        return tuple(self._rr_cola)

    @property
    def cantidad_rr_validos(self) -> int:
        return len(self._rr_cola)

    def reiniciar_referencia_pulso(self) -> None:
        """Limpia el último instante R tras pérdida de contacto para evitar RR espurio."""
        self._ultima_muestra_r = None

    def reiniciar_todo(self) -> None:
        self._rr_cola.clear()
        self._ultima_muestra_r = None
        self.rr_descartados = 0
        self.fc_promedio_actual = None
        self.fc_instantanea_actual = None

    def registrar_pico_r(self, muestra_r: int) -> ResultadoLatidoRR:
        """Registra el índice de muestra del pico R y actualiza FC si el RR es fisiológico."""
        if self._ultima_muestra_r is None:
            self._ultima_muestra_r = muestra_r
            return ResultadoLatidoRR(
                rr_ms=None,
                es_valido=False,
                fc_promedio_lpm=self.fc_promedio_actual,
                fc_instantanea_lpm=self.fc_instantanea_actual,
                cantidad_rr_validos=len(self._rr_cola),
            )

        delta_muestras = muestra_r - self._ultima_muestra_r
        rr_ms = (delta_muestras / self._fs_hz) * 1000.0
        self._ultima_muestra_r = muestra_r

        if self._rr_min_ms <= rr_ms <= self._rr_max_ms:
            self._rr_cola.append(rr_ms)
            promedio_rr = sum(self._rr_cola) / len(self._rr_cola)
            self.fc_promedio_actual = 60000.0 / promedio_rr
            self.fc_instantanea_actual = 60000.0 / rr_ms
            return ResultadoLatidoRR(
                rr_ms=rr_ms,
                es_valido=True,
                fc_promedio_lpm=self.fc_promedio_actual,
                fc_instantanea_lpm=self.fc_instantanea_actual,
                cantidad_rr_validos=len(self._rr_cola),
            )

        # Intervalo fuera de 300..2000 ms descartado al 100 % (RF-08)
        self.rr_descartados += 1
        return ResultadoLatidoRR(
            rr_ms=rr_ms,
            es_valido=False,
            fc_promedio_lpm=self.fc_promedio_actual,
            fc_instantanea_lpm=self.fc_instantanea_actual,
            cantidad_rr_validos=len(self._rr_cola),
        )
