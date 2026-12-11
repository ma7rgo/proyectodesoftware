"""Detector de complejos QRS Pan-Tompkins de 6 pasos adaptado a 360 Hz (RF-06).

Pasos implementados:
  1. Derivada causal de 5 puntos: y[n] = (1/8)*(-x[n-4] - 2*x[n-3] + 2*x[n-1] + x[n])
  2. Cuadrado punto a punto: z[n] = y[n]^2
  3. Integración por ventana móvil de 0.15 s (N = 54 muestras a 360 Hz) con suma acumulada O(1)
  4. Umbrales adaptativos SPKI y NPKI con período refractario de 200 ms (72 muestras)
     y discriminación de onda T (200 a 360 ms)
  5. Búsqueda hacia atrás (searchback) si el intervalo supera 1.66 * promedio(8 RR) usando THR_2 = 0.5 * THR_1
  6. Localización precisa del pico R buscando el máximo de |senal_vis| en +-75 ms (+-27 muestras)
     alrededor del instante corregido por retardo de integración y filtros.
"""

from collections import deque
import numpy as np
from ecg_estacion.config import FS_HZ


class DetectorPanTompkins:
    """Implementación causal en streaming del algoritmo de Pan-Tompkins a 360 Hz."""

    VENTANA_INTEGRACION = 54          # 0.15 s * 360 Hz
    REFRACTARIO_MUESTRAS = 72         # 200 ms a 360 Hz
    VENTANA_ONDA_T_MUESTRAS = 130     # 360 ms a 360 Hz
    CONFIRMACION_PICO_MUESTRAS = 22   # ~61 ms para confirmar máximo local del lóbulo integrado
    RADIO_REFINAMIENTO_R = 27         # +-75 ms a 360 Hz
    RETARDO_INTEGRACION_A_VIS = 27    # Compensación entre pico de w[n] y pico en senal_vis
    RETARDO_FILTRO_VIS = 8            # Retardo de grupo aproximado del pasa-banda 0.5-40 Hz en QRS
    MUESTRAS_INICIALIZACION = 720     # 2.0 s iniciales para estimar SPKI y NPKI
    HISTORIAL_MAX = 1440              # 4.0 s de historial circular para searchback y refinamiento

    def __init__(self, fs_hz: int = FS_HZ) -> None:
        self.fs_hz = int(fs_hz)
        self.reiniciar()

    def reiniciar(self) -> None:
        self._muestra_global: int = 0

        # Estado de la derivada de 5 puntos (últimas 4 muestras de x_qrs)
        self._x_hist = np.zeros(4, dtype=np.float64)

        # Ventana móvil de integración de 54 muestras con suma O(1)
        self._buf_int = np.zeros(self.VENTANA_INTEGRACION, dtype=np.float64)
        self._idx_int: int = 0
        self._suma_int: float = 0.0

        # Historial reciente para refinamiento del pico R y searchback
        self._hist_w = np.zeros(self.HISTORIAL_MAX, dtype=np.float64)
        self._hist_dy = np.zeros(self.HISTORIAL_MAX, dtype=np.float64)
        self._hist_vis = np.zeros(self.HISTORIAL_MAX, dtype=np.float64)

        # Fase de aprendizaje inicial (primeros 2 segundos = 720 muestras)
        self._inicializado: bool = False
        self._init_w: list[float] = []

        # Umbrales adaptativos de Pan-Tompkins
        self.spki: float = 0.0
        self.npki: float = 0.0
        self.thr1: float = 0.0
        self.thr2: float = 0.0

        # Seguimiento de máximos candidatos en w[n]
        self._cand_activo: bool = False
        self._cand_val: float = 0.0
        self._cand_idx_w: int = -1
        self._cand_pendiente_max: float = 0.0
        self._w_prev: float = 0.0

        # Último QRS confirmado y cola de picos rechazados para searchback
        self._ultimo_qrs_w_idx: int = -self.REFRACTARIO_MUESTRAS * 2
        self._ultimo_qrs_pendiente: float = 0.0
        self._ultimo_pico_r_emitido: int = -self.REFRACTARIO_MUESTRAS * 2
        self._rr_recientes: deque[int] = deque(maxlen=8)
        self._picos_subumbral: deque[tuple[int, float, float]] = deque(maxlen=32)

    def procesar_bloque(
        self,
        senal_vis: np.ndarray,
        senal_qrs: np.ndarray,
        contacto_perdido: np.ndarray | None = None,
    ) -> list[int]:
        """Procesa un bloque sincronizado y retorna los índices globales exactos de cada pico R."""
        n_muestras = int(senal_qrs.size)
        if n_muestras == 0:
            return []

        latidos_detectados: list[int] = []

        for i in range(n_muestras):
            idx_g = self._muestra_global
            self._muestra_global += 1

            es_invalida = bool(contacto_perdido[i]) if contacto_perdido is not None else False
            x0 = 0.0 if es_invalida else float(senal_qrs[i])
            v0 = 0.0 if es_invalida else float(senal_vis[i])

            # Paso 1: Derivada causal de 5 puntos
            # y[n] = (1/8) * (-x[n-4] - 2*x[n-3] + 2*x[n-1] + x[n])
            xm4, xm3, xm2, xm1 = self._x_hist[0], self._x_hist[1], self._x_hist[2], self._x_hist[3]
            dy = 0.125 * (-xm4 - 2.0 * xm3 + 2.0 * xm1 + x0)
            self._x_hist[0] = xm3
            self._x_hist[1] = xm2
            self._x_hist[2] = xm1
            self._x_hist[3] = x0

            # Paso 2: Cuadrado punto a punto
            z = dy * dy

            # Paso 3: Integración por ventana móvil de 54 muestras en O(1)
            saliente = self._buf_int[self._idx_int]
            self._buf_int[self._idx_int] = z
            self._idx_int += 1
            if self._idx_int >= self.VENTANA_INTEGRACION:
                self._idx_int = 0
            self._suma_int += z - saliente
            if self._suma_int < 0.0:
                self._suma_int = 0.0
            w = self._suma_int / self.VENTANA_INTEGRACION

            # Guardar en anillos circulares de historial
            pos_h = idx_g % self.HISTORIAL_MAX
            self._hist_w[pos_h] = w
            self._hist_dy[pos_h] = abs(dy)
            self._hist_vis[pos_h] = v0

            if es_invalida:
                self._cand_activo = False
                self._w_prev = 0.0
                continue

            # Acumulación durante los primeros 2 s (720 muestras)
            if not self._inicializado:
                self._init_w.append(w)
                if len(self._init_w) >= self.MUESTRAS_INICIALIZACION:
                    arr_init = np.asarray(self._init_w, dtype=np.float64)
                    max_w = float(np.max(arr_init))
                    mean_w = float(np.mean(arr_init))
                    self.spki = 0.25 * max_w
                    self.npki = 0.5 * mean_w
                    self._actualizar_umbrales()
                    self._inicializado = True
                    # Recuperar latidos presentes en la ventana inicial de 2 s
                    latidos_init = self._escanear_ventana_inicial(arr_init, idx_g - len(arr_init) + 1)
                    latidos_detectados.extend(latidos_init)
                    self._init_w.clear()
                self._w_prev = w
                continue

            # Detección de lóbulos/picos locales en la señal integrada w[n]
            if w > self._w_prev and w > 0.0:
                if not self._cand_activo or w > self._cand_val:
                    self._cand_activo = True
                    self._cand_val = w
                    self._cand_idx_w = idx_g
                    self._cand_pendiente_max = self._pendiente_maxima_cercana(idx_g)
            elif self._cand_activo:
                # Confirmar el pico cuando han pasado CONFIRMACION_PICO_MUESTRAS sin superarlo
                if (idx_g - self._cand_idx_w) >= self.CONFIRMACION_PICO_MUESTRAS:
                    pico_r = self._evaluar_pico_candidato(
                        self._cand_idx_w,
                        self._cand_val,
                        self._cand_pendiente_max,
                    )
                    if pico_r is not None:
                        latidos_detectados.append(pico_r)
                    self._cand_activo = False
                    self._cand_val = 0.0

            # Paso 5: Búsqueda hacia atrás (searchback) si transcurre > 1.66 * promedio(RR)
            if len(self._rr_recientes) >= 2 and self._picos_subumbral:
                rr_prom = sum(self._rr_recientes) / len(self._rr_recientes)
                limite_sb = int(1.66 * rr_prom)
                if (idx_g - self._ultimo_qrs_w_idx) > limite_sb:
                    pico_sb = self._ejecutar_searchback(idx_g)
                    if pico_sb is not None:
                        latidos_detectados.append(pico_sb)

            self._w_prev = w

        return latidos_detectados

    def _actualizar_umbrales(self) -> None:
        self.thr1 = self.npki + 0.25 * (self.spki - self.npki)
        self.thr2 = 0.5 * self.thr1

    def _pendiente_maxima_cercana(self, idx_w: int) -> float:
        """Obtiene la máxima derivada |dy| en las 27 muestras previas al pico integrado."""
        inicio = max(0, idx_w - self.VENTANA_INTEGRACION // 2)
        max_dy = 0.0
        for k in range(inicio, idx_w + 1):
            val = float(self._hist_dy[k % self.HISTORIAL_MAX])
            if val > max_dy:
                max_dy = val
        return max_dy

    def _evaluar_pico_candidato(
        self,
        idx_w: int,
        valor_p: float,
        pendiente_max: float,
    ) -> int | None:
        """Paso 4: Clasifica un pico de w[n] como QRS o ruido con umbrales adaptativos."""
        distancia = idx_w - self._ultimo_qrs_w_idx

        # Período refractario fisiológico absoluto de 200 ms (72 muestras)
        if distancia < self.REFRACTARIO_MUESTRAS:
            return None

        if valor_p >= self.thr1:
            # Discriminación de onda T entre 200 y 360 ms: si la pendiente es < 50% de la onda R previa, es onda T
            if distancia < self.VENTANA_ONDA_T_MUESTRAS and self._ultimo_qrs_pendiente > 0.0:
                if pendiente_max < 0.5 * self._ultimo_qrs_pendiente:
                    self.npki = 0.125 * valor_p + 0.875 * self.npki
                    self._actualizar_umbrales()
                    return None

            # Limitar inflación excesiva de SPKI ante extrasístoles ventriculares gigantes (ej. registros 106 y 119)
            p_ajuste = min(valor_p, 2.5 * self.spki) if self.spki > 0.0 else valor_p
            self.spki = 0.125 * p_ajuste + 0.875 * self.spki
            self._actualizar_umbrales()
            return self._confirmar_qrs(idx_w, pendiente_max)

        # Pico por debajo de THR_1: actualizar NPKI y guardar candidato para eventual searchback
        self.npki = 0.125 * valor_p + 0.875 * self.npki
        self._actualizar_umbrales()
        if valor_p >= 0.5 * self.thr2:
            self._picos_subumbral.append((idx_w, valor_p, pendiente_max))
        return None

    def _ejecutar_searchback(self, idx_actual: int) -> int | None:
        """Paso 5: Recupera el mayor pico en el intervalo omitido que supere THR_2."""
        mejor: tuple[int, float, float] | None = None
        for cand_idx, cand_val, cand_pend in self._picos_subumbral:
            if (cand_idx - self._ultimo_qrs_w_idx) < self.REFRACTARIO_MUESTRAS:
                continue
            if (idx_actual - cand_idx) >= (self.HISTORIAL_MAX - self.VENTANA_INTEGRACION):
                continue
            if cand_val >= self.thr2:
                if mejor is None or cand_val > mejor[1]:
                    mejor = (cand_idx, cand_val, cand_pend)

        self._picos_subumbral.clear()
        if mejor is None:
            # Degradar suavemente SPKI si hubo cambio brusco de amplitud para no perder latidos pequeños posteriores
            self.spki *= 0.85
            self._actualizar_umbrales()
            return None

        cand_idx, cand_val, cand_pend = mejor
        self.spki = 0.25 * cand_val + 0.75 * self.spki
        self._actualizar_umbrales()
        return self._confirmar_qrs(cand_idx, cand_pend)

    def _confirmar_qrs(self, idx_w: int, pendiente_max: float) -> int | None:
        """Paso 6: Localización precisa del pico R en +-75 ms sobre la señal de 0.5-40 Hz."""
        pico_r = self._localizar_pico_r(idx_w)
        if (pico_r - self._ultimo_pico_r_emitido) < self.REFRACTARIO_MUESTRAS:
            return None

        if self._ultimo_qrs_w_idx >= 0:
            rr_muestras = idx_w - self._ultimo_qrs_w_idx
            if int(0.3 * self.fs_hz) <= rr_muestras <= int(2.0 * self.fs_hz):
                self._rr_recientes.append(rr_muestras)

        self._ultimo_qrs_w_idx = idx_w
        self._ultimo_qrs_pendiente = pendiente_max
        self._ultimo_pico_r_emitido = pico_r
        # Limpiar candidatos anteriores al QRS confirmado
        while self._picos_subumbral and self._picos_subumbral[0][0] <= idx_w:
            self._picos_subumbral.popleft()
        return pico_r

    def _localizar_pico_r(self, idx_w: int) -> int:
        """Busca el máximo absoluto de senal_vis en una ventana de +-27 muestras (+-75 ms)."""
        centro_vis = max(0, idx_w - self.RETARDO_INTEGRACION_A_VIS)
        limite_inf = max(0, self._muestra_global - self.HISTORIAL_MAX + 2)
        inicio = max(limite_inf, centro_vis - self.RADIO_REFINAMIENTO_R)
        fin = min(self._muestra_global - 1, centro_vis + self.RADIO_REFINAMIENTO_R)

        mejor_idx = centro_vis
        mejor_amp = -1.0
        for k in range(inicio, fin + 1):
            amp = abs(float(self._hist_vis[k % self.HISTORIAL_MAX]))
            if amp > mejor_amp:
                mejor_amp = amp
                mejor_idx = k

        # Compensar el pequeño retardo de grupo del filtro causal de visualización (0.5-40 Hz)
        return max(0, mejor_idx - self.RETARDO_FILTRO_VIS)

    def _escanear_ventana_inicial(self, arr_w: np.ndarray, offset_global: int) -> list[int]:
        """Recupera los complejos QRS ocurridos durante los 2 segundos de inicialización."""
        latidos: list[int] = []
        n = arr_w.size
        k = 1
        while k < n - 1:
            if arr_w[k] >= self.thr1 and arr_w[k] >= arr_w[k - 1] and arr_w[k] >= arr_w[k + 1]:
                # Buscar el máximo dentro de los próximos CONFIRMACION_PICO_MUESTRAS
                fin_lobe = min(n, k + self.CONFIRMACION_PICO_MUESTRAS)
                rel_max = int(np.argmax(arr_w[k:fin_lobe]))
                idx_local = k + rel_max
                idx_w = offset_global + idx_local
                pend = self._pendiente_maxima_cercana(idx_w)
                pico = self._evaluar_pico_candidato(idx_w, float(arr_w[idx_local]), pend)
                if pico is not None:
                    latidos.append(pico)
                k = idx_local + self.CONFIRMACION_PICO_MUESTRAS
            else:
                k += 1
        return latidos
