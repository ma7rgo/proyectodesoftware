"""Fuente de reproducción de registros clínicos PhysioNet MIT-BIH en formato WFDB (RF-14)."""

from pathlib import Path
import time
import numpy as np
import wfdb
from ecg_estacion.config import (
    DIR_DATOS_MITBIH,
    FS_HZ,
    GANANCIA_DEFAULT,
    TAM_BLOQUE,
)
from ecg_estacion.fuentes.base import BloqueMuestras, DataSource
from ecg_estacion.protocolo.trama import mv_a_cuenta_adc


SIMBOLOS_LATIDO_MITBIH = frozenset({
    "N", "L", "R", "B", "A", "a", "J", "S", "V", "r",
    "F", "e", "j", "n", "E", "/", "f", "Q", "?",
})


def asegurar_registro_mitbih(registro_id: str, directorio: Path = DIR_DATOS_MITBIH) -> Path:
    """Verifica que los archivos .hea, .dat y .atr existan localmente; si no, los descarga de PhysioNet."""
    directorio = Path(directorio)
    directorio.mkdir(parents=True, exist_ok=True)
    hea = directorio / f"{registro_id}.hea"
    dat = directorio / f"{registro_id}.dat"
    atr = directorio / f"{registro_id}.atr"

    if not (hea.exists() and dat.exists() and atr.exists()):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            wfdb.dl_database("mitdb", dl_dir=str(directorio), records=[registro_id])
    return directorio / registro_id


def cargar_senal_y_anotaciones_mitbih(
    registro_id: str,
    directorio: Path = DIR_DATOS_MITBIH,
    canal: int = 0,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Carga la derivación primaria en mV y los índices exactos de latidos anotados por cardiólogos."""
    import warnings
    ruta_base = asegurar_registro_mitbih(registro_id, directorio)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        record = wfdb.rdrecord(str(ruta_base))
        ann = wfdb.rdann(str(ruta_base), "atr")

    senal_mv = np.asarray(record.p_signal[:, canal], dtype=np.float64)
    senal_mv = np.nan_to_num(senal_mv, nan=0.0)

    muestras_latido = [
        int(muestra)
        for muestra, simbolo in zip(ann.sample, ann.symbol)
        if simbolo in SIMBOLOS_LATIDO_MITBIH
    ]
    return senal_mv, np.asarray(muestras_latido, dtype=np.int64), int(record.fs)


class ReplaySource(DataSource):
    """Reproduce un registro WFDB pasando por la misma cuantización de 10 bits del ADC (RF-14)."""

    def __init__(
        self,
        registro_id: str = "100",
        directorio: Path = DIR_DATOS_MITBIH,
        ganancia: float = GANANCIA_DEFAULT,
        tiempo_real: bool = True,
        ciclico: bool = True,
    ) -> None:
        self.registro_id = str(registro_id)
        self.directorio = Path(directorio)
        self.ganancia = float(ganancia)
        self.tiempo_real = bool(tiempo_real)
        self.ciclico = bool(ciclico)

        self._cuentas_adc: np.ndarray = np.empty(0, dtype=np.int32)
        self._cursor: int = 0
        self._contador_trama: int = 0
        self._activo: bool = False
        self._t_inicio: float = 0.0
        self._muestras_emitidas: int = 0
        self._estado_txt: str = "Inactivo"

    @property
    def conectado(self) -> bool:
        return self._activo and self._cuentas_adc.size > 0

    @property
    def descripcion_estado(self) -> str:
        return self._estado_txt

    @property
    def total_muestras_registro(self) -> int:
        return int(self._cuentas_adc.size)

    def cambiar_registro(self, nuevo_registro_id: str) -> None:
        """Permite cambiar entre los registros 100, 106 y 119 en caliente (RF-16)."""
        self.registro_id = str(nuevo_registro_id)
        if self._activo:
            self._cargar_cuentas()
            self._cursor = 0
            self._t_inicio = time.monotonic()
            self._muestras_emitidas = 0

    def iniciar(self) -> None:
        self._cargar_cuentas()
        self._cursor = 0
        self._contador_trama = 0
        self._muestras_emitidas = 0
        self._t_inicio = time.monotonic()
        self._activo = True
        self._estado_txt = f"Reproduciendo MIT-BIH #{self.registro_id} ({FS_HZ} Hz)"

    def detener(self) -> None:
        self._activo = False
        self._estado_txt = "Reproducción detenida"

    def leer_bloque(self, tam_bloque: int = TAM_BLOQUE) -> BloqueMuestras | None:
        if not self._activo or self._cuentas_adc.size == 0:
            return None

        n_total = self._cuentas_adc.size
        if not self.ciclico and self._cursor >= n_total:
            self._activo = False
            self._estado_txt = f"Fin de registro MIT-BIH #{self.registro_id}"
            return None

        if not self.ciclico:
            fin = min(n_total, self._cursor + tam_bloque)
            cuentas = self._cuentas_adc[self._cursor:fin].copy()
            self._cursor = fin
        else:
            indices = (np.arange(tam_bloque) + self._cursor) % n_total
            cuentas = self._cuentas_adc[indices]
            self._cursor = (self._cursor + tam_bloque) % n_total

        n = int(cuentas.size)
        if n == 0:
            return None

        # Cadencia exacta a 360 Hz cuando opera en modo tiempo real
        self._muestras_emitidas += n
        if self.tiempo_real:
            t_objetivo = self._t_inicio + (self._muestras_emitidas / FS_HZ)
            espera = t_objetivo - time.monotonic()
            if espera > 0:
                time.sleep(espera)

        contadores = ((np.arange(n, dtype=np.int32) + self._contador_trama) & 0xFF).astype(np.uint8)
        self._contador_trama = (self._contador_trama + n) & 0xFF

        return BloqueMuestras(
            contadores=contadores,
            cuentas_adc=cuentas,
            contacto_perdido=np.zeros(n, dtype=np.bool_),
            desbordamiento=np.zeros(n, dtype=np.bool_),
            tramas_perdidas=np.zeros(n, dtype=np.int32),
            t_monotonic_s=time.monotonic(),
        )

    def _cargar_cuentas(self) -> None:
        senal_mv, _, _ = cargar_senal_y_anotaciones_mitbih(self.registro_id, self.directorio)
        v_salida = 2.5 + (senal_mv / 1000.0) * self.ganancia
        cuentas = np.rint((v_salida / 5.0) * 1024.0)
        self._cuentas_adc = np.clip(cuentas, 0, 1023).astype(np.int32)
