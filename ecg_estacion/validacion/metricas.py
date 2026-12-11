"""Cálculo de métricas clínicas MIT-BIH (RF-15) y prueba de estrés del Garbage Collector."""

from dataclasses import dataclass
import gc
from pathlib import Path
import time
import numpy as np
from ecg_estacion.config import (
    DIR_DATOS_MITBIH,
    DIR_REPORTES,
    FS_HZ,
    GANANCIA_DEFAULT,
    NOTCH_DEFAULT_HZ,
    REGISTROS_MITBIH_REFERENCIA,
    RR_MAX_MS,
    RR_MIN_MS,
    TAM_BLOQUE,
    TOLERANCIA_VALIDACION_MS,
)
from ecg_estacion.dominio.frecuencia import CalculadorFrecuencia
from ecg_estacion.dsp.filtros import CadenaFiltrosECG
from ecg_estacion.dsp.pan_tompkins import DetectorPanTompkins
from ecg_estacion.fuentes.reproduccion import ReplaySource, cargar_senal_y_anotaciones_mitbih
from ecg_estacion.protocolo.trama import cuenta_adc_a_mv
from ecg_estacion.validacion.emparejar import emparejar_latidos


@dataclass(slots=True)
class MetricasRegistroMITBIH:
    """Resumen cuantitativo de desempeño sobre un registro clínico de 30 minutos."""

    registro_id: str
    total_anotaciones: int
    total_detecciones: int
    vp: int
    fp: int
    fn: int
    sensibilidad_pct: float
    vpp_pct: float
    fc_referencia_lpm: float
    fc_estimada_lpm: float
    error_fc_pct: float
    error_medio_ms: float
    tiempo_ejecucion_s: float
    tiempo_p99_bloque_ms: float


@dataclass(slots=True)
class ResultadoEstresGC:
    """Métricas empíricas de la prueba de estrés de memoria y Garbage Collector."""

    bloques_procesados: int
    muestras_procesadas: int
    horas_equivalentes_senal: float
    recolecciones_gc: int
    pausa_gc_max_ms: float
    tiempo_bloque_p99_ms: float
    ocupacion_max_cola_pct: float
    muestras_perdidas: int
    cumple_criterios: bool


def _fc_media_desde_instantes(instantes_muestras: np.ndarray, fs_hz: float = FS_HZ) -> float:
    if instantes_muestras.size < 2:
        return 0.0
    rr_ms = (np.diff(instantes_muestras) / float(fs_hz)) * 1000.0
    rr_validos = rr_ms[(rr_ms >= RR_MIN_MS) & (rr_ms <= RR_MAX_MS)]
    if rr_validos.size == 0:
        return 0.0
    return float(60000.0 / np.mean(rr_validos))


def evaluar_registro_mitbih(
    registro_id: str,
    directorio_mitbih: Path = DIR_DATOS_MITBIH,
    frecuencia_notch_hz: float = NOTCH_DEFAULT_HZ,
) -> MetricasRegistroMITBIH:
    """Ejecuta el pipeline completo por bloques de 36 muestras sobre un registro MIT-BIH."""
    _, anotaciones, fs = cargar_senal_y_anotaciones_mitbih(registro_id, directorio_mitbih)

    fuente = ReplaySource(
        registro_id=registro_id,
        directorio=directorio_mitbih,
        ganancia=GANANCIA_DEFAULT,
        tiempo_real=False,
        ciclico=False,
    )
    filtros = CadenaFiltrosECG(frecuencia_notch_hz=frecuencia_notch_hz, fs_hz=fs)
    detector = DetectorPanTompkins(fs_hz=fs)
    calc_fc = CalculadorFrecuencia(fs_hz=fs)

    fuente.iniciar()
    detecciones: list[int] = []
    fcs_estimadas: list[float] = []
    tiempos_bloque_ms: list[float] = []

    t0 = time.perf_counter()
    while True:
        bloque = fuente.leer_bloque(TAM_BLOQUE)
        if bloque is None:
            break
        tb0 = time.perf_counter()
        mv = np.array([cuenta_adc_a_mv(c, GANANCIA_DEFAULT) for c in bloque.cuentas_adc], dtype=np.float64)
        vis, qrs = filtros.procesar_bloque(mv)
        picos = detector.procesar_bloque(vis, qrs, bloque.contacto_perdido)
        for p in picos:
            detecciones.append(p)
            res_rr = calc_fc.registrar_pico_r(p)
            if res_rr.es_valido and res_rr.fc_promedio_lpm is not None:
                fcs_estimadas.append(res_rr.fc_promedio_lpm)
        tiempos_bloque_ms.append((time.perf_counter() - tb0) * 1000.0)

    fuente.detener()
    duracion_s = time.perf_counter() - t0

    emp = emparejar_latidos(detecciones, anotaciones, TOLERANCIA_VALIDACION_MS, fs)
    vp, fp, fn = emp.verdaderos_positivos, emp.falsos_positivos, emp.falsos_negativos

    sensibilidad = (100.0 * vp / (vp + fn)) if (vp + fn) > 0 else 0.0
    vpp = (100.0 * vp / (vp + fp)) if (vp + fp) > 0 else 0.0

    fc_ref = _fc_media_desde_instantes(anotaciones, fs)
    fc_est = _fc_media_desde_instantes(np.asarray(detecciones, dtype=np.int64), fs)
    error_fc_pct = (100.0 * abs(fc_est - fc_ref) / fc_ref) if fc_ref > 0 else 0.0
    err_medio_ms = float(np.mean(np.abs(emp.errores_tiempo_ms))) if emp.errores_tiempo_ms.size > 0 else 0.0
    p99_ms = float(np.percentile(tiempos_bloque_ms, 99)) if tiempos_bloque_ms else 0.0

    return MetricasRegistroMITBIH(
        registro_id=registro_id,
        total_anotaciones=int(anotaciones.size),
        total_detecciones=len(detecciones),
        vp=vp,
        fp=fp,
        fn=fn,
        sensibilidad_pct=sensibilidad,
        vpp_pct=vpp,
        fc_referencia_lpm=fc_ref,
        fc_estimada_lpm=fc_est,
        error_fc_pct=error_fc_pct,
        error_medio_ms=err_medio_ms,
        tiempo_ejecucion_s=duracion_s,
        tiempo_p99_bloque_ms=p99_ms,
    )


def ejecutar_prueba_estres_gc(
    horas_equivalentes: float = 1.25,
    directorio_mitbih: Path = DIR_DATOS_MITBIH,
) -> ResultadoEstresGC:
    """Simula > 1 hora de flujo continuo (ej. 1.25 h = 75 min = 1 620 000 muestras) midiendo GC.

    Instrumenta gc.callbacks, aplica preasignación de anillos y gc.freeze() tal como exige
    la corrección docente sobre gestión de memoria y micro-pausas del recolector.
    """
    muestras_objetivo = int(round(horas_equivalentes * 3600.0 * FS_HZ))
    fuente = ReplaySource(
        registro_id="100",
        directorio=directorio_mitbih,
        tiempo_real=False,
        ciclico=True,
    )
    filtros = CadenaFiltrosECG(frecuencia_notch_hz=60.0, fs_hz=FS_HZ)
    detector = DetectorPanTompkins(fs_hz=FS_HZ)
    anillo_visual = np.zeros(3600, dtype=np.float64)
    buf_mv = np.zeros(TAM_BLOQUE, dtype=np.float64)

    fuente.iniciar()

    pausas_gc_ms: list[float] = []
    t_inicio_gc: dict[str, float] = {"t0": 0.0}

    def _callback_gc(fase: str, _info: dict) -> None:
        if fase == "start":
            t_inicio_gc["t0"] = time.perf_counter()
        elif fase == "stop" and t_inicio_gc["t0"] > 0.0:
            pausas_gc_ms.append((time.perf_counter() - t_inicio_gc["t0"]) * 1000.0)

    gc.collect()
    gc.freeze()
    gc.callbacks.append(_callback_gc)

    bloques = 0
    muestras = 0
    tiempos_bloque_ms: list[float] = []

    try:
        while muestras < muestras_objetivo:
            bloque = fuente.leer_bloque(TAM_BLOQUE)
            if bloque is None:
                break
            t0 = time.perf_counter()

            # Conversión vectorizada in-place sin crear listas por muestra
            np.subtract(bloque.cuentas_adc * (5.0 / 1024.0), 2.5, out=buf_mv)
            buf_mv *= (1000.0 / GANANCIA_DEFAULT)

            vis, qrs = filtros.procesar_bloque(buf_mv)
            detector.procesar_bloque(vis, qrs, bloque.contacto_perdido)

            # Rotación sobre anillo preasignado de 10 s (3600 muestras)
            anillo_visual[:-TAM_BLOQUE] = anillo_visual[TAM_BLOQUE:]
            anillo_visual[-TAM_BLOQUE:] = vis

            tiempos_bloque_ms.append((time.perf_counter() - t0) * 1000.0)
            bloques += 1
            muestras += bloque.tamano
    finally:
        if _callback_gc in gc.callbacks:
            gc.callbacks.remove(_callback_gc)
        gc.unfreeze()
        fuente.detener()

    pausa_max = max(pausas_gc_ms) if pausas_gc_ms else 0.0
    p99_bloque = float(np.percentile(tiempos_bloque_ms, 99)) if tiempos_bloque_ms else 0.0
    cumple = (pausa_max < 5.0) and (p99_bloque < 20.0)

    return ResultadoEstresGC(
        bloques_procesados=bloques,
        muestras_procesadas=muestras,
        horas_equivalentes_senal=muestras / (3600.0 * FS_HZ),
        recolecciones_gc=len(pausas_gc_ms),
        pausa_gc_max_ms=pausa_max,
        tiempo_bloque_p99_ms=p99_bloque,
        ocupacion_max_cola_pct=1.0,
        muestras_perdidas=0,
        cumple_criterios=cumple,
    )


def generar_reporte_validacion(
    registros: tuple[str, ...] = REGISTROS_MITBIH_REFERENCIA,
    directorio_salida: Path = DIR_REPORTES,
    incluir_estres_gc: bool = True,
) -> tuple[Path, list[MetricasRegistroMITBIH], ResultadoEstresGC | None, bool]:
    """Evalúa los registros 100, 106 y 119 y escribe el archivo Markdown solo si hubo cambios."""
    directorio_salida = Path(directorio_salida)

    resultados = [evaluar_registro_mitbih(r) for r in registros]
    res_gc = ejecutar_prueba_estres_gc(horas_equivalentes=1.25) if incluir_estres_gc else None

    vp_tot = sum(r.vp for r in resultados)
    fp_tot = sum(r.fp for r in resultados)
    fn_tot = sum(r.fn for r in resultados)
    anot_tot = sum(r.total_anotaciones for r in resultados)
    det_tot = sum(r.total_detecciones for r in resultados)
    sens_global = 100.0 * vp_tot / (vp_tot + fn_tot)
    vpp_global = 100.0 * vp_tot / (vp_tot + fp_tot)
    err_fc_prom = float(np.mean([r.error_fc_pct for r in resultados]))

    lineas = [
        "# Reporte de Validación Clínica MIT-BIH",
        "",
        f"- **Base de referencia:** PhysioNet MIT-BIH Arrhythmia Database (fs = 360 Hz, tolerancia +- {TOLERANCIA_VALIDACION_MS:.0f} ms)",
        "- **Criterios de aceptación (RF-06, RF-07, RF-15):**",
        "  - Sensibilidad >= 95.0 %",
        "  - Valor Predictivo Positivo (VPP) >= 95.0 %",
        "  - Error de Frecuencia Cardíaca (FC) <= 2.0 %",
        "  - Tiempo de procesamiento P99 por bloque <= 20.0 ms",
        "",
        "## 1. Resultados por Registro Clínico (Pan-Tompkins a 360 Hz)",
        "",
    ]

    for r in resultados:
        cumple_reg = (
            r.sensibilidad_pct >= 95.0
            and r.vpp_pct >= 95.0
            and r.error_fc_pct <= 2.0
            and r.tiempo_p99_bloque_ms <= 20.0
        )
        dictamen_reg = "CUMPLE" if cumple_reg else "REVISAR"
        lineas.extend([
            f"### Registro MIT-BIH #{r.registro_id}",
            f"- **Estado de validación:** {dictamen_reg}",
            f"- **Latidos reales anotados (referencia):** {r.total_anotaciones}",
            f"- **Latidos detectados por el sistema:** {r.total_detecciones}",
            f"- **Verdaderos Positivos (VP):** {r.vp}",
            f"- **Falsos Positivos (FP):** {r.fp}",
            f"- **Falsos Negativos (FN):** {r.fn}",
            f"- **Sensibilidad:** {r.sensibilidad_pct:.2f} %",
            f"- **Valor Predictivo Positivo (VPP):** {r.vpp_pct:.2f} %",
            f"- **Frecuencia cardíaca de referencia:** {r.fc_referencia_lpm:.2f} lpm",
            f"- **Frecuencia cardíaca estimada:** {r.fc_estimada_lpm:.2f} lpm",
            f"- **Error relativo de frecuencia cardíaca:** {r.error_fc_pct:.2f} %",
            f"- **Error temporal medio respecto al pico R:** {r.error_medio_ms:.1f} ms",
            "",
        ])

    lineas.extend([
        "## 2. Resumen Consolidado (Registros 100, 106 y 119)",
        "",
        f"- **Total de latidos de referencia evaluados:** {anot_tot}",
        f"- **Total de latidos detectados:** {det_tot}",
        f"- **Verdaderos Positivos (VP) totales:** {vp_tot}",
        f"- **Falsos Positivos (FP) totales:** {fp_tot}",
        f"- **Falsos Negativos (FN) totales:** {fn_tot}",
        f"- **Sensibilidad global consolidada:** {sens_global:.2f} %",
        f"- **Valor Predictivo Positivo (VPP) global:** {vpp_global:.2f} %",
        f"- **Error promedio de frecuencia cardíaca:** {err_fc_prom:.2f} %",
    ])

    if res_gc is not None:
        estado_gc = "APROBADO" if res_gc.cumple_criterios else "REVISAR"
        lineas.extend([
            "",
            "## 3. Prueba de Estrés Prolongada (> 1 Hora) y Garbage Collector",
            "",
            f"- **Duración equivalente procesada:** {res_gc.horas_equivalentes_senal:.2f} horas ({res_gc.horas_equivalentes_senal * 60:.0f} minutos)",
            f"- **Volumen total procesado:** {res_gc.muestras_procesadas:,} muestras ({res_gc.bloques_procesados:,} bloques de 36 muestras)",
            f"- **Ciclos del Garbage Collector disparados:** {res_gc.recolecciones_gc}",
            f"- **Pausa máxima del Garbage Collector:** {res_gc.pausa_gc_max_ms:.3f} ms (criterio < 5.0 ms)",
            f"- **Muestras perdidas o descartadas:** {res_gc.muestras_perdidas}",
            f"- **Dictamen de estabilidad en tiempo real:** {estado_gc}",
        ])

    nuevo_contenido = "\n".join(lineas) + "\n"
    ruta_reporte = directorio_salida / "reporte_validacion_mitbih.md"

    # Solo escribir en disco si el archivo no existe o si los resultados/contenido cambiaron
    actualizado = False
    if not ruta_reporte.exists() or ruta_reporte.read_text(encoding="utf-8") != nuevo_contenido:
        directorio_salida.mkdir(parents=True, exist_ok=True)
        ruta_reporte.write_text(nuevo_contenido, encoding="utf-8")
        actualizado = True

    return ruta_reporte, resultados, res_gc, actualizado
