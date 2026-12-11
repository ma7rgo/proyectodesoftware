"""Motor concurrente de 4 hilos con preasignación de memoria y gc.freeze() (págs. 33-34 y 38-39).

Arquitectura de hilos:
  - Hilo 1 (Lector-Fuente): ejecuta DataSource.leer_bloque(36) y publica en cola_muestras (FIFO).
  - Hilo 2 (Procesamiento-DSP): consume bloques de 36 muestras (100 ms), aplica Notch + Butterworth,
    Pan-Tompkins, frecuencia promediada (8 RR) y máquina de 5 estados de alarma; actualiza el
    anillo de visualización de 10 s (3600 muestras), publica eventos en cola_eventos (heapq prioridad 0..3)
    y envía lotes a cola_registro (FIFO).
  - Hilo 3 (Registro-CSV): escribe en disco con búfer de 64 KB y vaciado cada 1 s sin bloquear DSP;
    si la cola se llena por disco lento, descarta el bloque más antiguo e informa en la GUI.
  - Hilo Principal (GUI PySide6): lee instantáneas del anillo a 25 FPS (40 ms) y vacía cola_eventos.
"""

from dataclasses import dataclass
import gc
import queue
import threading
import time
import numpy as np
from ecg_estacion.config import (
    ConfiguracionSesion,
    FS_HZ,
    MAX_BLOQUES_COLA_MUESTRAS,
    MAX_ITEMS_COLA_REGISTRO,
    TAM_ANILLO_VISUAL,
    TAM_BLOQUE,
)
from ecg_estacion.dominio.alarmas import EstadoAlarma, MaquinaAlarmas
from ecg_estacion.dominio.eventos import ColaPrioridadEventos, EventoSistema, PrioridadEvento
from ecg_estacion.dominio.frecuencia import CalculadorFrecuencia
from ecg_estacion.dsp.filtros import CadenaFiltrosECG
from ecg_estacion.dsp.pan_tompkins import DetectorPanTompkins
from ecg_estacion.fuentes.base import BloqueMuestras, DataSource
from ecg_estacion.fuentes.reproduccion import ReplaySource
from ecg_estacion.fuentes.serie import SerialSource
from ecg_estacion.fuentes.simulador_hardware import SimuladorHardwarePaciente
from ecg_estacion.protocolo.trama import cuenta_adc_a_mv
from ecg_estacion.registro.csv_escritor import BloqueRegistroCSV, EscritorCSVSesion


@dataclass(slots=True)
class EstadisticasMotor:
    """Métricas de telemetría en tiempo real mostradas en la interfaz."""

    muestras_procesadas: int = 0
    latidos_detectados: int = 0
    tramas_perdidas: int = 0
    tramas_corruptas: int = 0
    ocupacion_cola_muestras_pct: float = 0.0
    ultimo_tiempo_bloque_ms: float = 0.0
    filas_csv_escritas: int = 0
    bloques_csv_descartados: int = 0
    estado_fuente: str = "Inactivo"
    ruta_csv_muestras: str = ""
    ruta_csv_eventos: str = ""


class MotorMonitoreoECG:
    """Orquesta los hilos de adquisición, procesamiento DSP y registro CSV."""

    def __init__(
        self,
        config: ConfiguracionSesion | None = None,
        simulador_hw: SimuladorHardwarePaciente | None = None,
    ) -> None:
        self.config = config or ConfiguracionSesion()
        self.simulador_hw = simulador_hw

        # Estructuras de comunicación entre hilos (pág. 41)
        self.cola_muestras: queue.Queue[BloqueMuestras] = queue.Queue(maxsize=MAX_BLOQUES_COLA_MUESTRAS)
        self.cola_eventos = ColaPrioridadEventos()
        self.cola_registro: queue.Queue[BloqueRegistroCSV] = queue.Queue(maxsize=MAX_ITEMS_COLA_REGISTRO)

        # Anillo preasignado de visualización (3600 float64 = 28.8 KB) + marcas de picos R visibles
        self._lock_anillo = threading.Lock()
        self._anillo_senal = np.zeros(TAM_ANILLO_VISUAL, dtype=np.float64)
        self._anillo_tiempo = np.linspace(-TAM_ANILLO_VISUAL / FS_HZ, 0.0, TAM_ANILLO_VISUAL, dtype=np.float64)
        self._picos_r_globales: list[int] = []

        # Componentes de dominio y DSP
        self._lock_cfg = threading.Lock()
        self.filtros = CadenaFiltrosECG(frecuencia_notch_hz=self.config.frecuencia_notch_hz, fs_hz=FS_HZ)
        self.detector = DetectorPanTompkins(fs_hz=FS_HZ)
        self.calculador_fc = CalculadorFrecuencia(fs_hz=FS_HZ)
        self.alarmas = MaquinaAlarmas(
            umbral_bradicardia=self.config.umbral_bradicardia_lpm,
            umbral_taquicardia=self.config.umbral_taquicardia_lpm,
        )

        self._fuente: DataSource | None = None
        self._escritor_csv: EscritorCSVSesion | None = None

        self._activo = threading.Event()
        self._hilo_lector: threading.Thread | None = None
        self._hilo_dsp: threading.Thread | None = None
        self._hilo_csv: threading.Thread | None = None

        self.stats = EstadisticasMotor()
        self._muestra_actual_sesion: int = 0
        self._fc_actual_lpm: float | None = None
        self._fc_inst_lpm: float | None = None
        self._gc_congelado: bool = False

    @property
    def en_ejecucion(self) -> bool:
        return self._activo.is_set()

    @property
    def estado_alarma_actual(self) -> EstadoAlarma:
        return self.alarmas.estado

    @property
    def fc_promedio_lpm(self) -> float | None:
        return self._fc_actual_lpm

    @property
    def fc_instantanea_lpm(self) -> float | None:
        return self._fc_inst_lpm

    def iniciar(self) -> None:
        if self._activo.is_set():
            return

        # Reiniciar estado interno para nueva sesión limpia
        self._vaciar_colas()
        with self._lock_anillo:
            self._anillo_senal.fill(0.0)
            self._picos_r_globales.clear()

        self.filtros.configurar_notch(self.config.frecuencia_notch_hz)
        self.filtros.reiniciar_estado()
        self.detector.reiniciar()
        self.calculador_fc.reiniciar_todo()
        self.alarmas.actualizar_umbrales(
            self.config.umbral_bradicardia_lpm,
            self.config.umbral_taquicardia_lpm,
        )
        self.alarmas.reiniciar()

        self._muestra_actual_sesion = 0
        self._fc_actual_lpm = None
        self._fc_inst_lpm = None
        self.stats = EstadisticasMotor()

        if self.config.guardar_csv:
            self._escritor_csv = EscritorCSVSesion()
            self._escritor_csv.abrir()
            self.stats.ruta_csv_muestras = str(self._escritor_csv.ruta_muestras)
            self.stats.ruta_csv_eventos = str(self._escritor_csv.ruta_eventos)

        self._fuente = self._construir_fuente()
        self._fuente.iniciar()

        # Congelar objetos permanentes de inicialización para minimizar pausas del GC (pág. 38)
        gc.collect()
        gc.freeze()
        self._gc_congelado = True

        self._activo.set()
        self._hilo_lector = threading.Thread(target=self._bucle_hilo_1_lector, name="Hilo1-Lector", daemon=True)
        self._hilo_dsp = threading.Thread(target=self._bucle_hilo_2_dsp, name="Hilo2-DSP", daemon=True)
        self._hilo_csv = threading.Thread(target=self._bucle_hilo_3_registro, name="Hilo3-CSV", daemon=True)

        self._hilo_csv.start()
        self._hilo_dsp.start()
        self._hilo_lector.start()

        self.cola_eventos.publicar(
            EventoSistema(
                prioridad=PrioridadEvento.TELEMETRIA,
                tiempo_s=0.0,
                tipo="SESION_INICIADA",
                detalle=f"Monitoreo iniciado ({self.config.modo_fuente}, Notch {self.config.frecuencia_notch_hz:.0f} Hz)",
                estado_alarma=self.alarmas.estado.value,
            )
        )

    def detener(self) -> None:
        if not self._activo.is_set():
            return
        self._activo.clear()

        if self._fuente is not None:
            self._fuente.detener()

        for h in (self._hilo_lector, self._hilo_dsp, self._hilo_csv):
            if h is not None and h.is_alive():
                h.join(timeout=1.5)

        if self._escritor_csv is not None:
            self._escritor_csv.cerrar()
            self._escritor_csv = None

        if self._gc_congelado:
            gc.unfreeze()
            self._gc_congelado = False

    def aplicar_configuracion_en_caliente(
        self,
        frecuencia_notch_hz: float | None = None,
        umbral_bradicardia_lpm: float | None = None,
        umbral_taquicardia_lpm: float | None = None,
        modo_fuente: str | None = None,
        puerto_serie: str | None = None,
        registro_wfdb: str | None = None,
    ) -> None:
        """Aplica cambios en <= 1 s sin reiniciar la aplicación (RF-16)."""
        cambiar_fuente = False
        ev_umbral: EventoSistema | None = None
        t_actual = self._muestra_actual_sesion / FS_HZ

        with self._lock_cfg:
            if frecuencia_notch_hz is not None and frecuencia_notch_hz != self.config.frecuencia_notch_hz:
                self.config.frecuencia_notch_hz = float(frecuencia_notch_hz)
                self.filtros.configurar_notch(self.config.frecuencia_notch_hz)

            if umbral_bradicardia_lpm is not None or umbral_taquicardia_lpm is not None:
                if umbral_bradicardia_lpm is not None:
                    self.config.umbral_bradicardia_lpm = float(umbral_bradicardia_lpm)
                if umbral_taquicardia_lpm is not None:
                    self.config.umbral_taquicardia_lpm = float(umbral_taquicardia_lpm)
                self.alarmas.actualizar_umbrales(
                    self.config.umbral_bradicardia_lpm,
                    self.config.umbral_taquicardia_lpm,
                )
                ev_umbral = self.alarmas.evaluar_cambio_umbral_inmediato(
                    fc_promedio_lpm=self._fc_actual_lpm,
                    cantidad_rr_validos=self.calculador_fc.cantidad_rr_validos,
                    tiempo_s=t_actual,
                )

            if registro_wfdb is not None and registro_wfdb != self.config.registro_wfdb:
                self.config.registro_wfdb = registro_wfdb
                if isinstance(self._fuente, ReplaySource):
                    self._fuente.cambiar_registro(registro_wfdb)

            if puerto_serie is not None and puerto_serie != self.config.puerto_serie:
                self.config.puerto_serie = puerto_serie
                if isinstance(self._fuente, SerialSource) and self.config.modo_fuente == "puerto_serie":
                    self._fuente.cambiar_puerto(puerto_serie)

            if modo_fuente is not None and modo_fuente != self.config.modo_fuente:
                self.config.modo_fuente = modo_fuente
                cambiar_fuente = True

        if cambiar_fuente and self._activo.is_set():
            vieja = self._fuente
            nueva = self._construir_fuente()
            nueva.iniciar()
            self._fuente = nueva
            if vieja is not None:
                vieja.detener()

        if ev_umbral is not None:
            self.cola_eventos.publicar(ev_umbral)

        self.cola_eventos.publicar(
            EventoSistema(
                prioridad=PrioridadEvento.TELEMETRIA,
                tiempo_s=t_actual,
                tipo="CONFIG_ACTUALIZADA",
                detalle=(
                    f"Notch={self.config.frecuencia_notch_hz:.0f} Hz | "
                    f"Bradicardia<{self.config.umbral_bradicardia_lpm:.0f} lpm | "
                    f"Taquicardia>{self.config.umbral_taquicardia_lpm:.0f} lpm"
                ),
                estado_alarma=self.alarmas.estado.value,
            )
        )

    def reiniciar_calculo_por_cambio_senal(self, etiqueta_senal: str) -> None:
        """Limpia el promedio RR del paciente anterior al cambiar de paciente o señal de prueba."""
        while not self.cola_muestras.empty():
            try:
                self.cola_muestras.get_nowait()
            except queue.Empty:
                break
        with self._lock_cfg:
            self.calculador_fc.reiniciar_todo()
            self.alarmas.reiniciar()
            self._fc_actual_lpm = None
            self._fc_inst_lpm = None
        self.cola_eventos.publicar(
            EventoSistema(
                prioridad=PrioridadEvento.TELEMETRIA,
                tiempo_s=self._muestra_actual_sesion / FS_HZ,
                tipo="CAMBIO_PACIENTE",
                detalle=f"Analizando nueva señal: {etiqueta_senal}",
                estado_alarma=self.alarmas.estado.value,
            )
        )

    def obtener_instantanea_visual(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Copia O(n) del anillo de 10 s y coordenadas de los picos R visibles para pyqtgraph."""
        with self._lock_anillo:
            t_copia = self._anillo_tiempo.copy()
            y_copia = self._anillo_senal.copy()
            muestra_fin = self._muestra_actual_sesion
            muestra_ini = max(0, muestra_fin - TAM_ANILLO_VISUAL)
            picos_vis = [p for p in self._picos_r_globales if muestra_ini <= p < muestra_fin]

        if picos_vis and muestra_fin > 0:
            retardo_vis = self.detector.RETARDO_FILTRO_VIS
            offsets = [TAM_ANILLO_VISUAL - (muestra_fin - (p + retardo_vis)) for p in picos_vis]
            offsets_validos = [o for o in offsets if 0 <= o < TAM_ANILLO_VISUAL]
            tx = t_copia[offsets_validos] if offsets_validos else np.empty(0, dtype=np.float64)
            ty = y_copia[offsets_validos] if offsets_validos else np.empty(0, dtype=np.float64)
        else:
            tx = np.empty(0, dtype=np.float64)
            ty = np.empty(0, dtype=np.float64)

        return t_copia, y_copia, tx, ty

    def _construir_fuente(self) -> DataSource:
        if self.config.modo_fuente == "wfdb":
            return ReplaySource(
                registro_id=self.config.registro_wfdb,
                ganancia=self.config.ganancia_analogica,
                tiempo_real=True,
                ciclico=True,
            )
        if self.config.modo_fuente == "puerto_serie":
            return SerialSource(puerto=self.config.puerto_serie)
        # Por defecto: "emulador_serie" conectado al simulador ATmega328P + HC-05 por pyserial socket://
        from ecg_estacion.config import URL_SERIE_EMULADOR
        return SerialSource(puerto=URL_SERIE_EMULADOR)

    def _bucle_hilo_1_lector(self) -> None:
        while self._activo.is_set():
            fuente = self._fuente
            if fuente is None:
                time.sleep(0.05)
                continue

            self.stats.estado_fuente = fuente.descripcion_estado
            if isinstance(fuente, SerialSource):
                self.stats.tramas_corruptas = fuente.analizador.tramas_corruptas

            bloque = fuente.leer_bloque(TAM_BLOQUE)
            if bloque is None:
                continue

            try:
                self.cola_muestras.put(bloque, timeout=0.1)
            except queue.Full:
                # Si la cola de 11.4 s se llenara, descartar el bloque más antiguo para preservar tiempo real
                try:
                    _ = self.cola_muestras.get_nowait()
                    self.cola_muestras.put_nowait(bloque)
                except queue.Empty:
                    pass

            self.stats.ocupacion_cola_muestras_pct = (
                100.0 * self.cola_muestras.qsize() / MAX_BLOQUES_COLA_MUESTRAS
            )

    def _bucle_hilo_2_dsp(self) -> None:
        buf_mv = np.zeros(TAM_BLOQUE, dtype=np.float64)

        while self._activo.is_set():
            try:
                bloque = self.cola_muestras.get(timeout=0.1)
            except queue.Empty:
                continue

            t_proc_ini = time.perf_counter()
            n = bloque.tamano
            idx_base = self._muestra_actual_sesion

            if n == TAM_BLOQUE:
                mv_arr = buf_mv
            else:
                mv_arr = np.empty(n, dtype=np.float64)

            with self._lock_cfg:
                ganancia = self.config.ganancia_analogica
                for i in range(n):
                    mv_arr[i] = cuenta_adc_a_mv(int(bloque.cuentas_adc[i]), ganancia)

                senal_vis, senal_qrs = self.filtros.procesar_bloque(mv_arr)

            eventos_bloque: list[EventoSistema] = []
            contacto_efectivo = np.zeros(n, dtype=np.bool_)

            # Evaluar estado de contacto muestra por muestra antes de promediar latidos
            estado_antes_contacto = self.alarmas.estado
            for i in range(n):
                t_s = (idx_base + i) / FS_HZ
                ev_c = self.alarmas.evaluar_contacto_muestra(
                    cuenta_adc=int(bloque.cuentas_adc[i]),
                    bandera_firmware=bool(bloque.contacto_perdido[i]),
                    tiempo_s=t_s,
                )
                es_perdido = (
                    self.alarmas.estado == EstadoAlarma.CONTACTO_PERDIDO
                    or bool(bloque.contacto_perdido[i])
                )
                contacto_efectivo[i] = es_perdido
                if ev_c is not None:
                    if ev_c.tipo == "ALARMA_CONTACTO_ACTIVA":
                        self.calculador_fc.reiniciar_referencia_pulso()
                    eventos_bloque.append(ev_c)
                    self.cola_eventos.publicar(ev_c)

            if estado_antes_contacto == EstadoAlarma.CONTACTO_PERDIDO and self.alarmas.estado != EstadoAlarma.CONTACTO_PERDIDO:
                self.calculador_fc.reiniciar_referencia_pulso()

            # Detección de complejos QRS con Pan-Tompkins
            picos_r = self.detector.procesar_bloque(senal_vis, senal_qrs, contacto_efectivo)
            conjunto_picos_locales: set[int] = set()

            for pico_global in picos_r:
                t_pico = pico_global / FS_HZ
                res_rr = self.calculador_fc.registrar_pico_r(pico_global)
                self._fc_actual_lpm = res_rr.fc_promedio_lpm
                self._fc_inst_lpm = res_rr.fc_instantanea_lpm
                self.stats.latidos_detectados += 1

                offset_rel = pico_global - idx_base
                if 0 <= offset_rel < n:
                    conjunto_picos_locales.add(offset_rel)
                else:
                    conjunto_picos_locales.add(0)

                ev_latido = EventoSistema(
                    prioridad=PrioridadEvento.LATIDO,
                    tiempo_s=t_pico,
                    tipo="LATIDO_QRS",
                    detalle=(
                        f"Pico R en t={t_pico:.3f}s | FC={res_rr.fc_promedio_lpm:.1f} lpm"
                        if res_rr.fc_promedio_lpm is not None
                        else f"Pico R inicial en t={t_pico:.3f}s"
                    ),
                    fc_promedio_lpm=res_rr.fc_promedio_lpm,
                    fc_instantanea_lpm=res_rr.fc_instantanea_lpm,
                    estado_alarma=self.alarmas.estado.value,
                    muestra_idx=pico_global,
                )
                self.cola_eventos.publicar(ev_latido)

                if res_rr.es_valido:
                    ev_alarma = self.alarmas.evaluar_latido(
                        fc_promedio_lpm=res_rr.fc_promedio_lpm,
                        cantidad_rr_validos=res_rr.cantidad_rr_validos,
                        tiempo_s=t_pico,
                    )
                    if ev_alarma is not None:
                        eventos_bloque.append(ev_alarma)
                        self.cola_eventos.publicar(ev_alarma)

            # Actualizar anillo de visualización de 10 s (3600 muestras)
            with self._lock_anillo:
                if n >= TAM_ANILLO_VISUAL:
                    self._anillo_senal[:] = senal_vis[-TAM_ANILLO_VISUAL:]
                else:
                    self._anillo_senal[:-n] = self._anillo_senal[n:]
                    self._anillo_senal[-n:] = senal_vis

                self._muestra_actual_sesion += n
                for p in picos_r:
                    self._picos_r_globales.append(p)
                corte_antiguo = self._muestra_actual_sesion - TAM_ANILLO_VISUAL - FS_HZ
                while self._picos_r_globales and self._picos_r_globales[0] < corte_antiguo:
                    self._picos_r_globales.pop(0)

            # Preparar lote para Hilo 3 (Registro CSV)
            if self._escritor_csv is not None:
                fc_str = f"{self._fc_actual_lpm:.2f}" if self._fc_actual_lpm is not None else ""
                est_str = self.alarmas.estado.value
                filas_m = [
                    (
                        f"{(idx_base + i) / FS_HZ:.4f}",
                        int(bloque.contadores[i]),
                        int(bloque.cuentas_adc[i]),
                        f"{senal_vis[i]:.5f}",
                        1 if i in conjunto_picos_locales else 0,
                        fc_str,
                        est_str,
                        1 if contacto_efectivo[i] else 0,
                        int(bloque.tramas_perdidas[i]),
                    )
                    for i in range(n)
                ]
                filas_e = [
                    (f"{ev.tiempo_s:.4f}", ev.tipo, int(ev.prioridad), ev.detalle)
                    for ev in eventos_bloque
                ]
                lote_csv = BloqueRegistroCSV(filas_muestras=filas_m, filas_eventos=filas_e)
                try:
                    self.cola_registro.put_nowait(lote_csv)
                except queue.Full:
                    try:
                        _ = self.cola_registro.get_nowait()
                        self.cola_registro.put_nowait(lote_csv)
                    except queue.Empty:
                        pass
                    self.stats.bloques_csv_descartados += 1
                    self.cola_eventos.publicar(
                        EventoSistema(
                            prioridad=PrioridadEvento.TELEMETRIA,
                            tiempo_s=self._muestra_actual_sesion / FS_HZ,
                            tipo="DISCO_LENTO_CSV",
                            detalle="Cola de registro llena; se descartó lote antiguo sin detener monitoreo",
                        )
                    )

            self.stats.muestras_procesadas = self._muestra_actual_sesion
            self.stats.tramas_perdidas += int(np.sum(bloque.tramas_perdidas))
            self.stats.ultimo_tiempo_bloque_ms = (time.perf_counter() - t_proc_ini) * 1000.0

    def _bucle_hilo_3_registro(self) -> None:
        while self._activo.is_set() or not self.cola_registro.empty():
            try:
                lote = self.cola_registro.get(timeout=0.15)
            except queue.Empty:
                continue
            if self._escritor_csv is not None:
                self._escritor_csv.escribir_lote(lote)
                self.stats.filas_csv_escritas = self._escritor_csv.filas_muestras_escritas

    def _vaciar_colas(self) -> None:
        while not self.cola_muestras.empty():
            try:
                self.cola_muestras.get_nowait()
            except queue.Empty:
                break
        while not self.cola_registro.empty():
            try:
                self.cola_registro.get_nowait()
            except queue.Empty:
                break
        self.cola_eventos.vaciar_todos()
