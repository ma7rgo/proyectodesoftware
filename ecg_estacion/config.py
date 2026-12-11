"""Parámetros globales y configuración por defecto de la estación de monitoreo ECG."""

from dataclasses import dataclass
from pathlib import Path

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
DIR_DATOS = RAIZ_PROYECTO / "datos"
DIR_DATOS_MITBIH = DIR_DATOS / "mitbih"
DIR_REPORTES = RAIZ_PROYECTO / "reportes"

# Muestreo y bloques de tiempo real
FS_HZ: int = 360
TAM_BLOQUE: int = 36                  # 100 ms de señal a 360 Hz
VENTANA_VISUAL_S: int = 10            # Trazado deslizante de 10 s (RF-12)
TAM_ANILLO_VISUAL: int = FS_HZ * VENTANA_VISUAL_S  # 3600 muestras
FPS_GUI: int = 25                     # 25 cuadros/s -> temporizador de 40 ms
INTERVALO_GUI_MS: int = 40

# Capacidad de colas entre hilos (4096 muestras ~= 114 bloques de 36 muestras ~= 11.4 s)
CAPACIDAD_MUESTRAS_TOTAL: int = 4096
MAX_BLOQUES_COLA_MUESTRAS: int = 114
MAX_ITEMS_COLA_REGISTRO: int = 8192

# Conversión analógico-digital (ATmega328P + INA128P)
CUENTAS_ADC_MAX: int = 1023
ESCALA_ADC: float = 1024.0
V_ADC_REF: float = 5.0
V_CENTRADO_REF: float = 2.5
GANANCIA_DEFAULT: float = 300.0       # Rg = 168 Ohm -> G = 300 +- 10 % (RH-01)

# Detección de saturación / electrodo desconectado (RF-10)
ADC_SAT_BAJA: int = 5
ADC_SAT_ALTA: int = 1018
MUESTRAS_SAT_ACTIVACION: int = 360    # 1.0 s a 360 Hz (activación total <= 1.5 s)
MUESTRAS_CONTACTO_RECUPERADO: int = 360  # 1.0 s estable para cancelar alarma

# Cálculo de frecuencia cardíaca e intervalos RR (RF-07, RF-08)
RR_MIN_MS: float = 300.0              # Máx 200 lpm
RR_MAX_MS: float = 2000.0             # Mín 30 lpm
VENTANA_PROMEDIO_RR: int = 8

# Alarmas con histéresis (RF-09)
UMBRAL_BRADICARDIA_DEFAULT: float = 50.0   # Rango configurable: 30 a 80 lpm
UMBRAL_TAQUICARDIA_DEFAULT: float = 120.0  # Rango configurable: 100 a 250 lpm
HISTERESIS_LPM: float = 5.0
LATIDOS_ACTIVACION_ALARMA: int = 3
LATIDOS_CANCELACION_ALARMA: int = 5

# Filtrado digital (RF-03, RF-04)
NOTCH_DEFAULT_HZ: float = 60.0        # Seleccionable: 50.0 o 60.0 Hz
NOTCH_Q: float = 30.0
PASABANDA_VIS_LOW_HZ: float = 0.5
PASABANDA_VIS_HIGH_HZ: float = 40.0
PASABANDA_QRS_LOW_HZ: float = 5.0
PASABANDA_QRS_HIGH_HZ: float = 15.0

# Enlace serie / Bluetooth HC-05 SPP (RF-01, RF-02, RH-15)
BAUDRATE_SERIE: int = 115200
TIMEOUT_SERIE_S: float = 0.05         # 50 ms de espera no bloqueante
TIEMPO_RECONEXION_S: float = 1.5      # Reconexión automática <= 5 s (RF-02)
PUERTO_EMULADOR_TCP: int = 18540
URL_SERIE_EMULADOR: str = f"socket://127.0.0.1:{PUERTO_EMULADOR_TCP}"

# Registros clínicos de referencia PhysioNet MIT-BIH Arrhythmia Database
REGISTROS_MITBIH_REFERENCIA: tuple[str, ...] = ("100", "106", "119")
TOLERANCIA_VALIDACION_MS: float = 150.0


@dataclass
class ConfiguracionSesion:
    """Parámetros activos modificables en caliente desde la interfaz (RF-16)."""

    modo_fuente: str = "emulador_serie"   # "emulador_serie", "wfdb", "puerto_serie"
    puerto_serie: str = URL_SERIE_EMULADOR
    registro_wfdb: str = "100"
    frecuencia_notch_hz: float = NOTCH_DEFAULT_HZ
    umbral_bradicardia_lpm: float = UMBRAL_BRADICARDIA_DEFAULT
    umbral_taquicardia_lpm: float = UMBRAL_TAQUICARDIA_DEFAULT
    ganancia_analogica: float = GANANCIA_DEFAULT
    guardar_csv: bool = False
