"""Máquina de 5 estados de alarmas con histéresis y prioridad de contacto (RF-09, RF-10)."""

from enum import StrEnum
from ecg_estacion.config import (
    ADC_SAT_ALTA,
    ADC_SAT_BAJA,
    HISTERESIS_LPM,
    LATIDOS_ACTIVACION_ALARMA,
    LATIDOS_CANCELACION_ALARMA,
    MUESTRAS_CONTACTO_RECUPERADO,
    MUESTRAS_SAT_ACTIVACION,
    UMBRAL_BRADICARDIA_DEFAULT,
    UMBRAL_TAQUICARDIA_DEFAULT,
)
from ecg_estacion.dominio.eventos import EventoSistema, PrioridadEvento


class EstadoAlarma(StrEnum):
    ESTADO_INDETERMINADO = "ESTADO_INDETERMINADO"
    NORMAL = "NORMAL"
    BRADICARDIA = "BRADICARDIA"
    TAQUICARDIA = "TAQUICARDIA"
    CONTACTO_PERDIDO = "CONTACTO_PERDIDO"


class MaquinaAlarmas:
    """Evalúa contacto muestra a muestra y ritmo latido a latido con histéresis de 5 lpm."""

    def __init__(
        self,
        umbral_bradicardia: float = UMBRAL_BRADICARDIA_DEFAULT,
        umbral_taquicardia: float = UMBRAL_TAQUICARDIA_DEFAULT,
        histeresis_lpm: float = HISTERESIS_LPM,
    ) -> None:
        self.umbral_bradicardia = float(umbral_bradicardia)
        self.umbral_taquicardia = float(umbral_taquicardia)
        self.histeresis_lpm = float(histeresis_lpm)

        self.estado: EstadoAlarma = EstadoAlarma.ESTADO_INDETERMINADO
        self._latidos_bajo_umbral: int = 0
        self._latidos_sobre_umbral: int = 0
        self._latidos_recuperacion: int = 0
        self._muestras_saturadas: int = 0
        self._muestras_contacto_sano: int = 0
        self._tiene_tres_rr: bool = False

    def actualizar_umbrales(self, bradicardia_lpm: float, taquicardia_lpm: float) -> None:
        """Actualiza umbrales en caliente sin reiniciar la aplicación (RF-16)."""
        self.umbral_bradicardia = float(bradicardia_lpm)
        self.umbral_taquicardia = float(taquicardia_lpm)
        self._latidos_bajo_umbral = 0
        self._latidos_sobre_umbral = 0
        self._latidos_recuperacion = 0

    def evaluar_cambio_umbral_inmediato(
        self,
        fc_promedio_lpm: float | None,
        cantidad_rr_validos: int,
        tiempo_s: float,
    ) -> EventoSistema | None:
        """Evalúa de inmediato (<= 1 s, RF-16) la FC vigente frente a los nuevos umbrales configurados."""
        if self.estado == EstadoAlarma.CONTACTO_PERDIDO:
            return None
        if cantidad_rr_validos < 3 or fc_promedio_lpm is None:
            return None

        self._tiene_tres_rr = True

        if fc_promedio_lpm < self.umbral_bradicardia:
            if self.estado != EstadoAlarma.BRADICARDIA:
                self.estado = EstadoAlarma.BRADICARDIA
                return EventoSistema(
                    prioridad=PrioridadEvento.ALARMA_RITMO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_BRADICARDIA_ACTIVA",
                    detalle=(
                        f"Bradicardia por ajuste de umbral: FC actual = {fc_promedio_lpm:.1f} lpm < "
                        f"{self.umbral_bradicardia:.0f} lpm"
                    ),
                    fc_promedio_lpm=fc_promedio_lpm,
                    estado_alarma=self.estado.value,
                )
            return None

        if fc_promedio_lpm > self.umbral_taquicardia:
            if self.estado != EstadoAlarma.TAQUICARDIA:
                self.estado = EstadoAlarma.TAQUICARDIA
                return EventoSistema(
                    prioridad=PrioridadEvento.ALARMA_RITMO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_TAQUICARDIA_ACTIVA",
                    detalle=(
                        f"Taquicardia por ajuste de umbral: FC actual = {fc_promedio_lpm:.1f} lpm > "
                        f"{self.umbral_taquicardia:.0f} lpm"
                    ),
                    fc_promedio_lpm=fc_promedio_lpm,
                    estado_alarma=self.estado.value,
                )
            return None

        # Si está en zona normal respetando la banda de histéresis de 5 lpm
        if self.estado == EstadoAlarma.BRADICARDIA and fc_promedio_lpm >= (self.umbral_bradicardia + self.histeresis_lpm):
            self.estado = EstadoAlarma.NORMAL
            return EventoSistema(
                prioridad=PrioridadEvento.ALARMA_RITMO,
                tiempo_s=tiempo_s,
                tipo="ALARMA_BRADICARDIA_CANCELADA",
                detalle=(
                    f"Alarma cancelada tras ajuste de umbral: FC = {fc_promedio_lpm:.1f} lpm >= "
                    f"{self.umbral_bradicardia + self.histeresis_lpm:.0f} lpm"
                ),
                fc_promedio_lpm=fc_promedio_lpm,
                estado_alarma=self.estado.value,
            )

        if self.estado == EstadoAlarma.TAQUICARDIA and fc_promedio_lpm <= (self.umbral_taquicardia - self.histeresis_lpm):
            self.estado = EstadoAlarma.NORMAL
            return EventoSistema(
                prioridad=PrioridadEvento.ALARMA_RITMO,
                tiempo_s=tiempo_s,
                tipo="ALARMA_TAQUICARDIA_CANCELADA",
                detalle=(
                    f"Alarma cancelada tras ajuste de umbral: FC = {fc_promedio_lpm:.1f} lpm <= "
                    f"{self.umbral_taquicardia - self.histeresis_lpm:.0f} lpm"
                ),
                fc_promedio_lpm=fc_promedio_lpm,
                estado_alarma=self.estado.value,
            )

        if self.estado == EstadoAlarma.ESTADO_INDETERMINADO:
            self.estado = EstadoAlarma.NORMAL

        return None

    def reiniciar(self) -> None:
        self.estado = EstadoAlarma.ESTADO_INDETERMINADO
        self._latidos_bajo_umbral = 0
        self._latidos_sobre_umbral = 0
        self._latidos_recuperacion = 0
        self._muestras_saturadas = 0
        self._muestras_contacto_sano = 0
        self._tiene_tres_rr = False

    def evaluar_contacto_muestra(
        self,
        cuenta_adc: int,
        bandera_firmware: bool,
        tiempo_s: float,
    ) -> EventoSistema | None:
        """Detecta pérdida de contacto en <= 1.5 s (bandera de firmware o saturación ADC)."""
        saturada = cuenta_adc <= ADC_SAT_BAJA or cuenta_adc >= ADC_SAT_ALTA

        if bandera_firmware:
            activar_contacto = True
            self._muestras_contacto_sano = 0
        elif saturada:
            self._muestras_saturadas += 1
            self._muestras_contacto_sano = 0
            activar_contacto = self._muestras_saturadas >= MUESTRAS_SAT_ACTIVACION
        else:
            self._muestras_saturadas = 0
            activar_contacto = False

        if activar_contacto:
            if self.estado != EstadoAlarma.CONTACTO_PERDIDO:
                estado_previo = self.estado
                self.estado = EstadoAlarma.CONTACTO_PERDIDO
                self._latidos_bajo_umbral = 0
                self._latidos_sobre_umbral = 0
                self._latidos_recuperacion = 0
                motivo = (
                    "bandera de firmware activa"
                    if bandera_firmware
                    else f"saturación ADC sostenida ({cuenta_adc} cuentas)"
                )
                return EventoSistema(
                    prioridad=PrioridadEvento.CONTACTO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_CONTACTO_ACTIVA",
                    detalle=f"Electrodo desconectado ({motivo}); sustituye {estado_previo.value}",
                    estado_alarma=self.estado.value,
                )
            return None

        # Si estábamos en CONTACTO_PERDIDO y la muestra actual es limpia y sin bandera
        if self.estado == EstadoAlarma.CONTACTO_PERDIDO and not saturada and not bandera_firmware:
            self._muestras_contacto_sano += 1
            if self._muestras_contacto_sano >= MUESTRAS_CONTACTO_RECUPERADO:
                self._muestras_contacto_sano = 0
                self.estado = (
                    EstadoAlarma.NORMAL
                    if self._tiene_tres_rr
                    else EstadoAlarma.ESTADO_INDETERMINADO
                )
                return EventoSistema(
                    prioridad=PrioridadEvento.CONTACTO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_CONTACTO_CANCELADA",
                    detalle="Contacto de electrodos restablecido durante 1.0 s continuo",
                    estado_alarma=self.estado.value,
                )

        return None

    def evaluar_latido(
        self,
        fc_promedio_lpm: float | None,
        cantidad_rr_validos: int,
        tiempo_s: float,
    ) -> EventoSistema | None:
        """Evalúa transiciones de ritmo cardíaco tras cada intervalo RR válido."""
        if self.estado == EstadoAlarma.CONTACTO_PERDIDO:
            return None

        if cantidad_rr_validos < 3 or fc_promedio_lpm is None:
            return None

        self._tiene_tres_rr = True

        if self.estado == EstadoAlarma.ESTADO_INDETERMINADO:
            if fc_promedio_lpm < self.umbral_bradicardia:
                self.estado = EstadoAlarma.BRADICARDIA
                return EventoSistema(
                    prioridad=PrioridadEvento.ALARMA_RITMO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_BRADICARDIA_ACTIVA",
                    detalle=(
                        f"Bradicardia detectada tras 3 RR iniciales: FC = {fc_promedio_lpm:.1f} lpm < "
                        f"{self.umbral_bradicardia:.0f} lpm"
                    ),
                    fc_promedio_lpm=fc_promedio_lpm,
                    estado_alarma=self.estado.value,
                )
            if fc_promedio_lpm > self.umbral_taquicardia:
                self.estado = EstadoAlarma.TAQUICARDIA
                return EventoSistema(
                    prioridad=PrioridadEvento.ALARMA_RITMO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_TAQUICARDIA_ACTIVA",
                    detalle=(
                        f"Taquicardia detectada tras 3 RR iniciales: FC = {fc_promedio_lpm:.1f} lpm > "
                        f"{self.umbral_taquicardia:.0f} lpm"
                    ),
                    fc_promedio_lpm=fc_promedio_lpm,
                    estado_alarma=self.estado.value,
                )
            self.estado = EstadoAlarma.NORMAL
            return EventoSistema(
                prioridad=PrioridadEvento.TELEMETRIA,
                tiempo_s=tiempo_s,
                tipo="TRANSICION_NORMAL",
                detalle=f"Tres RR válidos calculados; FC inicial = {fc_promedio_lpm:.1f} lpm",
                fc_promedio_lpm=fc_promedio_lpm,
                estado_alarma=self.estado.value,
            )

        if self.estado == EstadoAlarma.NORMAL:
            return self._evaluar_desde_normal(fc_promedio_lpm, tiempo_s)

        if self.estado == EstadoAlarma.BRADICARDIA:
            # Inversión extrema directa hacia taquicardia
            if fc_promedio_lpm > self.umbral_taquicardia:
                self._latidos_sobre_umbral += 1
                self._latidos_recuperacion = 0
                if self._latidos_sobre_umbral >= LATIDOS_ACTIVACION_ALARMA:
                    self.estado = EstadoAlarma.TAQUICARDIA
                    self._latidos_sobre_umbral = 0
                    return EventoSistema(
                        prioridad=PrioridadEvento.ALARMA_RITMO,
                        tiempo_s=tiempo_s,
                        tipo="ALARMA_TAQUICARDIA_ACTIVA",
                        detalle=f"FC = {fc_promedio_lpm:.1f} lpm > {self.umbral_taquicardia:.0f} lpm (3 latidos)",
                        fc_promedio_lpm=fc_promedio_lpm,
                        estado_alarma=self.estado.value,
                    )
            elif fc_promedio_lpm >= (self.umbral_bradicardia + self.histeresis_lpm):
                self._latidos_recuperacion += 1
                self._latidos_sobre_umbral = 0
                if self._latidos_recuperacion >= LATIDOS_CANCELACION_ALARMA:
                    self.estado = EstadoAlarma.NORMAL
                    self._latidos_recuperacion = 0
                    return EventoSistema(
                        prioridad=PrioridadEvento.ALARMA_RITMO,
                        tiempo_s=tiempo_s,
                        tipo="ALARMA_BRADICARDIA_CANCELADA",
                        detalle=(
                            f"FC recuperada a {fc_promedio_lpm:.1f} lpm >= "
                            f"{self.umbral_bradicardia + self.histeresis_lpm:.0f} lpm (5 latidos)"
                        ),
                        fc_promedio_lpm=fc_promedio_lpm,
                        estado_alarma=self.estado.value,
                    )
            else:
                self._latidos_recuperacion = 0
                self._latidos_sobre_umbral = 0
            return None

        if self.estado == EstadoAlarma.TAQUICARDIA:
            if fc_promedio_lpm < self.umbral_bradicardia:
                self._latidos_bajo_umbral += 1
                self._latidos_recuperacion = 0
                if self._latidos_bajo_umbral >= LATIDOS_ACTIVACION_ALARMA:
                    self.estado = EstadoAlarma.BRADICARDIA
                    self._latidos_bajo_umbral = 0
                    return EventoSistema(
                        prioridad=PrioridadEvento.ALARMA_RITMO,
                        tiempo_s=tiempo_s,
                        tipo="ALARMA_BRADICARDIA_ACTIVA",
                        detalle=f"FC = {fc_promedio_lpm:.1f} lpm < {self.umbral_bradicardia:.0f} lpm (3 latidos)",
                        fc_promedio_lpm=fc_promedio_lpm,
                        estado_alarma=self.estado.value,
                    )
            elif fc_promedio_lpm <= (self.umbral_taquicardia - self.histeresis_lpm):
                self._latidos_recuperacion += 1
                self._latidos_bajo_umbral = 0
                if self._latidos_recuperacion >= LATIDOS_CANCELACION_ALARMA:
                    self.estado = EstadoAlarma.NORMAL
                    self._latidos_recuperacion = 0
                    return EventoSistema(
                        prioridad=PrioridadEvento.ALARMA_RITMO,
                        tiempo_s=tiempo_s,
                        tipo="ALARMA_TAQUICARDIA_CANCELADA",
                        detalle=(
                            f"FC normalizada a {fc_promedio_lpm:.1f} lpm <= "
                            f"{self.umbral_taquicardia - self.histeresis_lpm:.0f} lpm (5 latidos)"
                        ),
                        fc_promedio_lpm=fc_promedio_lpm,
                        estado_alarma=self.estado.value,
                    )
            else:
                self._latidos_recuperacion = 0
                self._latidos_bajo_umbral = 0
            return None

        return None

    def _acumular_contadores_fuera_rango(self, fc_lpm: float) -> None:
        if fc_lpm < self.umbral_bradicardia:
            self._latidos_bajo_umbral = 1
            self._latidos_sobre_umbral = 0
        elif fc_lpm > self.umbral_taquicardia:
            self._latidos_sobre_umbral = 1
            self._latidos_bajo_umbral = 0
        else:
            self._latidos_bajo_umbral = 0
            self._latidos_sobre_umbral = 0

    def _evaluar_desde_normal(self, fc_lpm: float, tiempo_s: float) -> EventoSistema | None:
        if fc_lpm < self.umbral_bradicardia:
            self._latidos_bajo_umbral += 1
            self._latidos_sobre_umbral = 0
            if self._latidos_bajo_umbral >= LATIDOS_ACTIVACION_ALARMA:
                self.estado = EstadoAlarma.BRADICARDIA
                self._latidos_bajo_umbral = 0
                return EventoSistema(
                    prioridad=PrioridadEvento.ALARMA_RITMO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_BRADICARDIA_ACTIVA",
                    detalle=(
                        f"Bradicardia detectada: FC = {fc_lpm:.1f} lpm < "
                        f"{self.umbral_bradicardia:.0f} lpm durante 3 latidos consecutivos"
                    ),
                    fc_promedio_lpm=fc_lpm,
                    estado_alarma=self.estado.value,
                )
        elif fc_lpm > self.umbral_taquicardia:
            self._latidos_sobre_umbral += 1
            self._latidos_bajo_umbral = 0
            if self._latidos_sobre_umbral >= LATIDOS_ACTIVACION_ALARMA:
                self.estado = EstadoAlarma.TAQUICARDIA
                self._latidos_sobre_umbral = 0
                return EventoSistema(
                    prioridad=PrioridadEvento.ALARMA_RITMO,
                    tiempo_s=tiempo_s,
                    tipo="ALARMA_TAQUICARDIA_ACTIVA",
                    detalle=(
                        f"Taquicardia detectada: FC = {fc_lpm:.1f} lpm > "
                        f"{self.umbral_taquicardia:.0f} lpm durante 3 latidos consecutivos"
                    ),
                    fc_promedio_lpm=fc_lpm,
                    estado_alarma=self.estado.value,
                )
        else:
            self._latidos_bajo_umbral = 0
            self._latidos_sobre_umbral = 0
        return None
