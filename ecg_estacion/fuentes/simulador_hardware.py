"""Emulador de Hardware del Paciente: Circuito Analógico + ATmega328P + Módulo Bluetooth HC-05.

Simula la cadena física completa:
  1. Señal en piel (registros reales MIT-BIH 100/106/119 o generador fisiológico P-QRS-T a 40/75/150 lpm).
  2. Perturbación de red eléctrica acoplada (50 o 60 Hz configurable) y desconexión de electrodo
     (polarización de 10 MOhm lleva el INA128P a saturación >= 1020 cuentas).
  3. Conversión ADC de 10 bits (0..1023) a 360 Hz exactos, detección de saturación sostenida (1.0 s),
     control de LEDs virtuales (D2 Contacto, D4 Transmisión, D13 Actividad) y empaquetado UART
     en tramas binarias reales de 6 bytes [0xA5, CONT, ALTA, BAJA, BANDERAS, CHK].
  4. Servidor TCP local compatible con pyserial (socket://127.0.0.1:PUERTO) que emula el perfil SPP
     del módulo Bluetooth HC-05 a 115 200 baudios.
"""

import math
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from ecg_estacion.config import (
    ADC_SAT_ALTA,
    ADC_SAT_BAJA,
    DIR_DATOS_MITBIH,
    FS_HZ,
    GANANCIA_DEFAULT,
    MUESTRAS_SAT_ACTIVACION,
    PUERTO_EMULADOR_TCP,
    TAM_BLOQUE,
)
from ecg_estacion.fuentes.reproduccion import cargar_senal_y_anotaciones_mitbih
from ecg_estacion.protocolo.trama import empaquetar_trama, mv_a_cuenta_adc


PACIENTES_DISPONIBLES: dict[str, str] = {
    "mitbih_100": "Paciente 1 — MIT-BIH #100 (Ritmo Sinusal ~75 lpm)",
    "mitbih_106": "Paciente 2 — MIT-BIH #106 (Arritmia Ventricular ~67 lpm)",
    "mitbih_119": "Paciente 3 — MIT-BIH #119 (Bigeminismo Ventricular ~66 lpm)",
}

SENALES_REFERENCIA: dict[str, tuple[str, float]] = {
    "sintetico_normal_75": ("Estado Normal — Ritmo Sinusal (75 lpm)", 75.0),
    "sintetico_bradicardia_42": ("Bradicardia — Ritmo Lento (42 lpm < 50 lpm)", 42.0),
    "sintetico_taquicardia_148": ("Taquicardia — Ritmo Acelerado (148 lpm > 120 lpm)", 148.0),
}

ESCENARIOS_DISPONIBLES: dict[str, str] = {
    **PACIENTES_DISPONIBLES,
    **{k: v[0] for k, v in SENALES_REFERENCIA.items()},
}


def morfologia_pqrst_mv(fase_ciclo: float) -> float:
    """Evalúa un latido ECG sintético realista en mV (ondas P, Q, R, S, T) para fase en [0, 1)."""
    # Suma de gaussianas calibradas a morfología Derivación I (onda R de ~1.35 mV)
    ondas = (
        (0.14, 0.16, 0.025),   # Onda P
        (-0.15, 0.275, 0.008), # Onda Q
        (1.38, 0.300, 0.010),  # Complejo R principal
        (-0.28, 0.326, 0.010), # Onda S
        (0.26, 0.540, 0.045),  # Onda T
    )
    valor = 0.0
    for amp, centro, sigma in ondas:
        d = (fase_ciclo - centro) / sigma
        valor += amp * math.exp(-0.5 * d * d)
    return valor


def generar_curva_referencia(clave_referencia: str, duracion_s: float = 4.5) -> tuple[np.ndarray, np.ndarray]:
    """Genera una curva patrón limpia de duración fija para comparación visual en la interfaz."""
    _, lpm = SENALES_REFERENCIA.get(clave_referencia, ("Normal", 75.0))
    n = int(round(duracion_s * FS_HZ))
    t = np.linspace(0.0, duracion_s, n, dtype=np.float64)
    freq_hz = lpm / 60.0
    y = np.array([morfologia_pqrst_mv(( float(ti) * freq_hz ) % 1.0) for ti in t], dtype=np.float64)
    return t, y


@dataclass(slots=True)
class TelemetriaHardwareSimulado:
    """Estado instantáneo de los indicadores locales de la placa del paciente (RH-20)."""

    escenario: str = "mitbih_100"
    electrodo_desconectado: bool = False
    ruido_red_activo: bool = False
    frecuencia_ruido_hz: float = 60.0
    amplitud_ruido_mv: float = 0.35
    led_alimentacion_5v: bool = True
    led_d2_contacto_rojo: bool = False
    led_d4_tx_verde: bool = False
    led_d13_vivo: bool = False
    tension_bateria_v: float = 8.7
    tramas_transmitidas: int = 0
    cliente_conectado: bool = False


class SimuladorHardwarePaciente:
    """Ejecuta en segundo plano el firmware virtual del ATmega328P y el enlace HC-05 SPP."""

    def __init__(
        self,
        puerto_tcp: int = PUERTO_EMULADOR_TCP,
        directorio_mitbih: Path = DIR_DATOS_MITBIH,
    ) -> None:
        self.puerto_tcp = int(puerto_tcp)
        self.directorio_mitbih = Path(directorio_mitbih)
        self.estado = TelemetriaHardwareSimulado()

        self._lock = threading.Lock()
        self._cache_mitbih: dict[str, np.ndarray] = {}
        self._cursor_mitbih: int = 0
        self._fase_ecg: float = 0.0
        self._tiempo_sim_s: float = 0.0

        self._activo: bool = False
        self._hilo: threading.Thread | None = None
        self._sock_servidor: socket.socket | None = None

    def configurar_escenario(self, clave_escenario: str) -> None:
        if clave_escenario not in ESCENARIOS_DISPONIBLES:
            raise ValueError(f"Escenario desconocido: {clave_escenario}")
        with self._lock:
            self.estado.escenario = clave_escenario
            self._cursor_mitbih = 0

    def configurar_electrodo_desconectado(self, desconectado: bool) -> None:
        with self._lock:
            self.estado.electrodo_desconectado = bool(desconectado)

    def configurar_ruido_red(self, activo: bool, frecuencia_hz: float = 60.0, amplitud_mv: float = 0.35) -> None:
        with self._lock:
            self.estado.ruido_red_activo = bool(activo)
            self.estado.frecuencia_ruido_hz = float(frecuencia_hz)
            self.estado.amplitud_ruido_mv = float(amplitud_mv)

    def iniciar(self) -> None:
        if self._activo:
            return
        self._precargar_mitbih("100")
        self._activo = True
        self._hilo = threading.Thread(
            target=self._bucle_principal,
            name="Hilo-Simulador-ATmega328P",
            daemon=True,
        )
        self._hilo.start()

    def detener(self) -> None:
        self._activo = False
        if self._sock_servidor is not None:
            try:
                self._sock_servidor.close()
            except OSError:
                pass
        if self._hilo is not None and self._hilo.is_alive():
            self._hilo.join(timeout=1.5)

    def _precargar_mitbih(self, rec_id: str) -> np.ndarray:
        if rec_id not in self._cache_mitbih:
            senal_mv, _, _ = cargar_senal_y_anotaciones_mitbih(rec_id, self.directorio_mitbih)
            self._cache_mitbih[rec_id] = senal_mv
        return self._cache_mitbih[rec_id]

    def _generar_muestra_mv(self, escenario: str) -> float:
        if escenario.startswith("mitbih_"):
            rec_id = escenario.split("_", 1)[1]
            arr = self._precargar_mitbih(rec_id)
            val = float(arr[self._cursor_mitbih % arr.size])
            self._cursor_mitbih = (self._cursor_mitbih + 1) % arr.size
            return val

        lpm = 75.0
        if escenario == "sintetico_bradicardia_42":
            lpm = 42.0
        elif escenario == "sintetico_taquicardia_148":
            lpm = 148.0

        frecuencia_card_hz = lpm / 60.0
        val = morfologia_pqrst_mv(self._fase_ecg)
        # Ligera respiración basal fisiológica (0.2 Hz, 0.04 mV) + ruido térmico microvoltios
        val += 0.04 * math.sin(2.0 * math.pi * 0.22 * self._tiempo_sim_s)
        self._fase_ecg = (self._fase_ecg + frecuencia_card_hz / FS_HZ) % 1.0
        return val

    def _bucle_principal(self) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", self.puerto_tcp))
        srv.listen(1)
        srv.settimeout(0.25)
        self._sock_servidor = srv

        contador_trama = 0
        cuenta_saturacion = 0
        bandera_contacto_fw = False
        div_d4 = 0
        div_d13 = 0

        while self._activo:
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break

            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self._lock:
                self.estado.cliente_conectado = True

            t_inicio = time.monotonic()
            muestras_enviadas_conexion = 0

            try:
                while self._activo:
                    paquete = bytearray()
                    with self._lock:
                        escenario = self.estado.escenario
                        desconectado = self.estado.electrodo_desconectado
                        ruido_on = self.estado.ruido_red_activo
                        f_ruido = self.estado.frecuencia_ruido_hz
                        a_ruido = self.estado.amplitud_ruido_mv

                    for _ in range(TAM_BLOQUE):
                        self._tiempo_sim_s += 1.0 / FS_HZ
                        if desconectado:
                            # Red de polarización de 10 MOhm lleva entrada a saturación alta (>= 1021 cuentas)
                            cuenta_adc = 1022
                            bandera_contacto_fw = True
                            cuenta_saturacion = MUESTRAS_SAT_ACTIVACION
                        else:
                            mv = self._generar_muestra_mv(escenario)
                            if ruido_on:
                                mv += a_ruido * math.sin(2.0 * math.pi * f_ruido * self._tiempo_sim_s)
                            cuenta_adc = mv_a_cuenta_adc(mv, GANANCIA_DEFAULT)

                            if cuenta_adc <= ADC_SAT_BAJA or cuenta_adc >= ADC_SAT_ALTA:
                                if cuenta_saturacion < MUESTRAS_SAT_ACTIVACION:
                                    cuenta_saturacion += 1
                                if cuenta_saturacion >= MUESTRAS_SAT_ACTIVACION:
                                    bandera_contacto_fw = True
                            else:
                                cuenta_saturacion = 0
                                bandera_contacto_fw = False

                        paquete.extend(
                            empaquetar_trama(
                                contador=contador_trama,
                                cuenta_adc=cuenta_adc,
                                contacto_perdido=bandera_contacto_fw,
                                desbordamiento=False,
                            )
                        )
                        contador_trama = (contador_trama + 1) & 0xFF

                        div_d4 += 1
                        if div_d4 >= 36:
                            div_d4 = 0
                            self.estado.led_d4_tx_verde = not self.estado.led_d4_tx_verde

                        div_d13 += 1
                        if div_d13 >= 360:
                            div_d13 = 0
                            self.estado.led_d13_vivo = not self.estado.led_d13_vivo

                    conn.sendall(paquete)
                    muestras_enviadas_conexion += TAM_BLOQUE

                    with self._lock:
                        self.estado.led_d2_contacto_rojo = bandera_contacto_fw
                        self.estado.tramas_transmitidas += TAM_BLOQUE
                        # Descarga muy suave y realista de la batería de 9 V durante horas
                        self.estado.tension_bateria_v = max(
                            7.2,
                            8.75 - (self.estado.tramas_transmitidas / (360.0 * 3600.0)) * 0.35,
                        )

                    t_objetivo = t_inicio + (muestras_enviadas_conexion / FS_HZ)
                    espera = t_objetivo - time.monotonic()
                    if espera > 0:
                        time.sleep(espera)
            except OSError:
                pass
            finally:
                with self._lock:
                    self.estado.cliente_conectado = False
                try:
                    conn.close()
                except OSError:
                    pass
