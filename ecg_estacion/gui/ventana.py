"""Ventana principal de la Estación de Monitoreo ECG a 25 FPS (RF-12, RF-16)."""

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
import pyqtgraph as pg
from ecg_estacion.config import INTERVALO_GUI_MS
from ecg_estacion.dominio.alarmas import EstadoAlarma
from ecg_estacion.fuentes.simulador_hardware import (
    PACIENTES_DISPONIBLES,
    SENALES_REFERENCIA,
    SimuladorHardwarePaciente,
    generar_curva_referencia,
)
from ecg_estacion.motor import MotorMonitoreoECG
from ecg_estacion.validacion.metricas import generar_reporte_validacion


ESTILOS_BANNER_ALARMA: dict[EstadoAlarma, tuple[str, str, str]] = {
    EstadoAlarma.ESTADO_INDETERMINADO: (
        "ESTADO INDETERMINADO — Calculando primeros 3 intervalos RR válidos...",
        "#1E293B",
        "#E2E8F0",
    ),
    EstadoAlarma.NORMAL: (
        "ESTADO NORMAL — Ritmo cardíaco estable y electrodos en contacto correcto",
        "#065F46",
        "#ECFDF5",
    ),
    EstadoAlarma.BRADICARDIA: (
        "¡ALARMA: BRADICARDIA! — Frecuencia por debajo del umbral configurado",
        "#B45309",
        "#FEF3C7",
    ),
    EstadoAlarma.TAQUICARDIA: (
        "¡ALARMA: TAQUICARDIA! — Frecuencia por encima del umbral configurado",
        "#991B1B",
        "#FEE2E2",
    ),
    EstadoAlarma.CONTACTO_PERDIDO: (
        "¡ALARMA: CONTACTO PERDIDO! — Electrodo desconectado o saturación de señal",
        "#701A75",
        "#FAE8FF",
    ),
}

COLORES_CURVA_REFERENCIA: dict[str, str] = {
    "sintetico_normal_75": "#34D399",
    "sintetico_bradicardia_42": "#FBBF24",
    "sintetico_taquicardia_148": "#F87171",
}


class VentanaPrincipalECG(QMainWindow):
    """Ventana principal ejecutada en el hilo principal de Qt con refresco cada 40 ms (25 FPS)."""

    def __init__(
        self,
        motor: MotorMonitoreoECG,
        simulador_hw: SimuladorHardwarePaciente,
    ) -> None:
        super().__init__()
        self.motor = motor
        self.simulador_hw = simulador_hw
        self.motor.config.modo_fuente = "emulador_serie"
        self._sesion_abierta: bool = False
        self._probando_referencia_en_monitor: bool = False
        self._controles_umbral: list[QWidget] = []

        self.setWindowTitle(
            "Estación de Monitoreo y Procesamiento de Señales Biomédicas (ECG)"
        )
        self.resize(1340, 820)
        self._aplicar_tema_global()
        self._construir_ui()
        self._actualizar_grafica_referencia()
        self._aplicar_estado_sesion_ui()

        # Temporizador de 40 ms = 25 cuadros por segundo (RF-12)
        self._timer_gui = QTimer(self)
        self._timer_gui.setInterval(INTERVALO_GUI_MS)
        self._timer_gui.timeout.connect(self._actualizar_cuadro)
        self._timer_gui.start()

    def _aplicar_tema_global(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background-color: #0F172A;
                color: #F1F5F9;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 12px;
            }
            QGroupBox {
                border: 1px solid #334155;
                border-radius: 8px;
                margin-top: 12px;
                padding: 14px 10px 10px 10px;
                background-color: #1E293B;
                font-weight: bold;
                color: #93C5FD;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px;
            }
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 8px 12px;
                min-height: 20px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QPushButton:disabled { background-color: #334155; color: #64748B; }
            QComboBox, QSpinBox {
                background-color: #0F172A;
                border: 1px solid #64748B;
                border-radius: 5px;
                padding: 4px 8px;
                min-height: 24px;
                color: #F8FAFC;
            }
            QComboBox:hover, QSpinBox:hover {
                border: 1px solid #93C5FD;
            }
            QComboBox:disabled, QSpinBox:disabled {
                background-color: #162032;
                color: #64748B;
                border: 1px solid #334155;
            }
            QPlainTextEdit {
                background-color: #090D16;
                border: 1px solid #334155;
                border-radius: 6px;
                color: #CBD5E1;
                font-family: 'Consolas', monospace;
                font-size: 11px;
            }
            QScrollArea {
                border: none;
                background-color: transparent;
            }
            QScrollBar:vertical {
                background: #0F172A;
                width: 11px;
                margin: 2px 0 2px 0;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical {
                background: #475569;
                min-height: 28px;
                border-radius: 5px;
            }
            QScrollBar::handle:vertical:hover {
                background: #64748B;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            """
        )

    def _construir_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        raiz = QVBoxLayout(central)
        raiz.setContentsMargins(12, 10, 12, 10)
        raiz.setSpacing(8)

        # 1. Banner superior de estado de sesión / alarma
        self.lbl_banner_alarma = QLabel()
        self.lbl_banner_alarma.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_banner_alarma.setMinimumHeight(42)
        self.lbl_banner_alarma.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        raiz.addWidget(self.lbl_banner_alarma)

        # 2. Tres tarjetas superiores
        fila_kpi = QHBoxLayout()
        fila_kpi.setSpacing(10)

        self.lbl_fc_prom = self._crear_tarjeta_kpi(
            fila_kpi, "FRECUENCIA CARDÍACA (Promedio 8 RR)", "--.- lpm", "#38BDF8", tam_fuente=22
        )
        self.lbl_fc_inst = self._crear_tarjeta_kpi(
            fila_kpi, "FRECUENCIA INSTANTÁNEA (Último RR)", "--.- lpm", "#A7F3D0", tam_fuente=18
        )
        self.lbl_electrodos = self._crear_tarjeta_kpi(
            fila_kpi, "ESTADO DE ELECTRODOS", "SESIÓN CERRADA", "#94A3B8", tam_fuente=15
        )
        raiz.addLayout(fila_kpi)

        # 3. Cuerpo central: Trazado ECG (izquierda) + Módulos laterales con deslizador (derecha)
        cuerpo = QHBoxLayout()
        cuerpo.setSpacing(12)

        col_izq = QVBoxLayout()
        col_izq.setSpacing(8)

        pg.setConfigOptions(antialias=True)
        self.plot_ecg = pg.PlotWidget()
        self.plot_ecg.setBackground("#070B14")
        self.plot_ecg.setTitle("Trazado ECG", color="#93C5FD", size="11pt")
        self.plot_ecg.setLabel("left", "Amplitud", units="mV", color="#CBD5E1")
        self.plot_ecg.setLabel("bottom", "Tiempo relativo", units="s", color="#CBD5E1")
        self.plot_ecg.showGrid(x=True, y=True, alpha=0.28)
        self.plot_ecg.setXRange(-10.0, 0.0, padding=0.01)
        self.plot_ecg.setYRange(-1.6, 2.2, padding=0.05)

        self.curva_ecg = self.plot_ecg.plot(
            pen=pg.mkPen(color="#22D3EE", width=2.0),
            name="ECG Filtrado (mV)",
        )
        self.scatter_picos_r = pg.ScatterPlotItem(
            size=9,
            brush=pg.mkBrush("#F43F5E"),
            pen=pg.mkPen("#FFFFFF", width=1.0),
            name="Picos R",
        )
        self.plot_ecg.addItem(self.scatter_picos_r)
        col_izq.addWidget(self.plot_ecg, stretch=3)

        grp_log = QGroupBox("Registro de eventos")
        lay_log = QVBoxLayout(grp_log)
        self.txt_eventos = QPlainTextEdit()
        self.txt_eventos.setReadOnly(True)
        self.txt_eventos.setMaximumBlockCount(250)
        lay_log.addWidget(self.txt_eventos)
        col_izq.addWidget(grp_log, stretch=1)

        cuerpo.addLayout(col_izq, stretch=5)

        # Columna derecha desplazable
        scroll_der = QScrollArea()
        scroll_der.setWidgetResizable(True)
        scroll_der.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_der.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll_der.setMinimumWidth(440)

        contenedor_der = QWidget()
        col_der = QVBoxLayout(contenedor_der)
        col_der.setContentsMargins(4, 0, 16, 8)
        col_der.setSpacing(12)

        # MÓDULO A: Control y configuración de la estación (RF-16)
        grp_ctrl = QGroupBox("Control y configuración de la estación (RF-16)")
        grp_ctrl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay_ctrl = QVBoxLayout(grp_ctrl)
        lay_ctrl.setSpacing(10)

        # Botón de Abrir / Cerrar sesión
        self.btn_sesion = QPushButton("Abrir sesión")
        self.btn_sesion.clicked.connect(self._accion_alternar_sesion)
        lay_ctrl.addWidget(self.btn_sesion)

        # Botones de Iniciar / Detener simulación
        fila_botones = QHBoxLayout()
        self.btn_iniciar = QPushButton("▶ Iniciar simulación")
        self.btn_iniciar.setStyleSheet(
            "QPushButton { background-color: #059669; } "
            "QPushButton:hover { background-color: #047857; } "
            "QPushButton:disabled { background-color: #334155; color: #64748B; }"
        )
        self.btn_iniciar.clicked.connect(self._accion_iniciar)

        self.btn_detener = QPushButton("■ Detener simulación")
        self.btn_detener.setStyleSheet(
            "QPushButton { background-color: #DC2626; } "
            "QPushButton:hover { background-color: #B91C1C; } "
            "QPushButton:disabled { background-color: #334155; color: #64748B; }"
        )
        self.btn_detener.clicked.connect(self._accion_detener)

        fila_botones.addWidget(self.btn_iniciar)
        fila_botones.addWidget(self.btn_detener)
        lay_ctrl.addLayout(fila_botones)

        form_cfg = QFormLayout()
        form_cfg.setVerticalSpacing(10)
        form_cfg.setHorizontalSpacing(10)

        self.cmb_notch = QComboBox()
        self.cmb_notch.addItem("60 Hz (Q = 30)", 60.0)
        self.cmb_notch.addItem("50 Hz (Q = 30)", 50.0)
        self.cmb_notch.currentIndexChanged.connect(self._aplicar_cambios_caliente)
        form_cfg.addRow("Filtro Notch Digital:", self.cmb_notch)

        self.spn_bradi, fila_bradi = self._crear_control_umbral(
            minimo=30,
            maximo=80,
            inicial=int(self.motor.config.umbral_bradicardia_lpm),
        )
        form_cfg.addRow("Umbral Bradicardia:", fila_bradi)

        self.spn_taqui, fila_taqui = self._crear_control_umbral(
            minimo=100,
            maximo=200,
            inicial=int(self.motor.config.umbral_taquicardia_lpm),
        )
        form_cfg.addRow("Umbral Taquicardia:", fila_taqui)

        lay_ctrl.addLayout(form_cfg)
        col_der.addWidget(grp_ctrl)

        # MÓDULO B: Simulador del paciente
        self.grp_sim = QGroupBox("Simulador del paciente")
        self.grp_sim.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay_sim = QVBoxLayout(self.grp_sim)
        lay_sim.setSpacing(9)

        lbl_info_sim = QLabel("Paciente bajo análisis en tiempo real (registros clínicos PhysioNet):")
        lbl_info_sim.setWordWrap(True)
        lbl_info_sim.setStyleSheet("color: #94A3B8; font-weight: normal; font-size: 11px;")
        lay_sim.addWidget(lbl_info_sim)

        self.cmb_paciente = QComboBox()
        for clave, etiqueta in PACIENTES_DISPONIBLES.items():
            self.cmb_paciente.addItem(etiqueta, clave)
        self.cmb_paciente.currentIndexChanged.connect(self._al_seleccionar_paciente)
        lay_sim.addWidget(self.cmb_paciente)

        self.chk_ruido_60hz = QCheckBox("Acoplar interferencia de red eléctrica (60 Hz)")
        self.chk_ruido_60hz.toggled.connect(self._cambiar_ruido_simulador)
        lay_sim.addWidget(self.chk_ruido_60hz)

        self.chk_electrodo_suelto = QCheckBox("Desconectar electrodo (pérdida de contacto)")
        self.chk_electrodo_suelto.setStyleSheet("color: #FCA5A5; font-weight: bold;")
        self.chk_electrodo_suelto.toggled.connect(self._cambiar_electrodo_simulador)
        lay_sim.addWidget(self.chk_electrodo_suelto)

        col_der.addWidget(self.grp_sim)

        # MÓDULO C: Señales de referencia para comparación
        grp_ref = QGroupBox("Señales de referencia para comparación")
        grp_ref.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay_ref = QVBoxLayout(grp_ref)
        lay_ref.setSpacing(8)

        lbl_info_ref = QLabel(
            "Patrones ECG esperados en cada condición clínica para comparar con el trazado del paciente:"
        )
        lbl_info_ref.setWordWrap(True)
        lbl_info_ref.setStyleSheet("color: #94A3B8; font-weight: normal; font-size: 11px;")
        lay_ref.addWidget(lbl_info_ref)

        self.cmb_referencia = QComboBox()
        for clave, (etiqueta, _) in SENALES_REFERENCIA.items():
            self.cmb_referencia.addItem(etiqueta, clave)
        self.cmb_referencia.currentIndexChanged.connect(self._al_cambiar_patron_referencia)
        lay_ref.addWidget(self.cmb_referencia)

        self.plot_referencia = pg.PlotWidget()
        self.plot_referencia.setBackground("#070B14")
        self.plot_referencia.setMinimumHeight(145)
        self.plot_referencia.setMaximumHeight(155)
        self.plot_referencia.setMouseEnabled(x=False, y=False)
        self.plot_referencia.hideButtons()
        self.plot_referencia.showGrid(x=True, y=True, alpha=0.25)
        self.plot_referencia.setLabel("left", "mV", color="#94A3B8")
        self.plot_referencia.setLabel("bottom", "Tiempo (s)", color="#94A3B8")
        self.plot_referencia.setXRange(0.0, 4.5, padding=0.01)
        self.plot_referencia.setYRange(-0.45, 1.55, padding=0.05)
        self.curva_referencia = self.plot_referencia.plot(pen=pg.mkPen("#34D399", width=1.8))
        lay_ref.addWidget(self.plot_referencia)

        self.btn_probar_ref = QPushButton("Probar esta señal en el trazado principal")
        self.btn_probar_ref.setCheckable(True)
        self.btn_probar_ref.setStyleSheet(
            "QPushButton { background-color: #334155; border: 1px solid #64748B; color: #F8FAFC; } "
            "QPushButton:hover { background-color: #475569; } "
            "QPushButton:checked { background-color: #0284C7; border: 1px solid #38BDF8; color: #FFFFFF; } "
            "QPushButton:disabled { background-color: #1E293B; border: 1px solid #334155; color: #64748B; }"
        )
        self.btn_probar_ref.toggled.connect(self._al_alternar_prueba_referencia)
        lay_ref.addWidget(self.btn_probar_ref)

        col_der.addWidget(grp_ref)

        # MÓDULO D: Protocolo de validación clínica (MIT-BIH (RF-15))
        grp_val = QGroupBox("Protocolo de validación clínica (MIT-BIH (RF-15))")
        grp_val.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        lay_val = QVBoxLayout(grp_val)
        lay_val.setSpacing(9)

        lbl_val = QLabel(
            "Evalúa los registros clínicos 100, 106 y 119 de PhysioNet (±150 ms). Solo escribe el reporte si hubo cambios."
        )
        lbl_val.setWordWrap(True)
        lbl_val.setStyleSheet("color: #94A3B8; font-weight: normal; font-size: 11px;")
        lay_val.addWidget(lbl_val)

        self.btn_validar = QPushButton("Generar Reporte MIT-BIH (100, 106, 119)")
        self.btn_validar.setStyleSheet(
            "QPushButton { background-color: #4F46E5; } "
            "QPushButton:hover { background-color: #4338CA; } "
            "QPushButton:disabled { background-color: #334155; color: #64748B; }"
        )
        self.btn_validar.clicked.connect(self._accion_validar_mitbih)
        lay_val.addWidget(self.btn_validar)

        col_der.addWidget(grp_val)
        col_der.addStretch(1)

        scroll_der.setWidget(contenedor_der)
        cuerpo.addWidget(scroll_der, stretch=2)
        raiz.addLayout(cuerpo, stretch=1)

    def _crear_control_umbral(
        self,
        minimo: int,
        maximo: int,
        inicial: int,
    ) -> tuple[QSpinBox, QWidget]:
        """Crea un selector numérico con botones [ - ] y [ + ] de alto contraste."""
        cont = QWidget()
        cont.setStyleSheet("background: transparent;")
        hlay = QHBoxLayout(cont)
        hlay.setContentsMargins(0, 0, 0, 0)
        hlay.setSpacing(6)

        spn = QSpinBox()
        spn.setRange(minimo, maximo)
        spn.setValue(inicial)
        spn.setSuffix(" lpm")
        spn.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spn.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        spn.valueChanged.connect(self._aplicar_cambios_caliente)

        estilo_btn_ajuste = (
            "QPushButton { background-color: #334155; color: #FFFFFF; border: 1px solid #94A3B8; "
            "border-radius: 5px; font-size: 15px; font-weight: bold; padding: 2px 0px; min-width: 34px; max-width: 36px; min-height: 28px; } "
            "QPushButton:hover { background-color: #2563EB; border: 1px solid #93C5FD; } "
            "QPushButton:pressed { background-color: #1D4ED8; } "
            "QPushButton:disabled { background-color: #1E293B; color: #475569; border: 1px solid #334155; }"
        )

        btn_menos = QPushButton("−")
        btn_menos.setStyleSheet(estilo_btn_ajuste)
        btn_menos.clicked.connect(spn.stepDown)

        btn_mas = QPushButton("+")
        btn_mas.setStyleSheet(estilo_btn_ajuste)
        btn_mas.clicked.connect(spn.stepUp)

        hlay.addWidget(spn, stretch=1)
        hlay.addWidget(btn_menos)
        hlay.addWidget(btn_mas)
        self._controles_umbral.extend([spn, btn_menos, btn_mas])
        return spn, cont

    def _crear_tarjeta_kpi(
        self,
        contenedor: QHBoxLayout,
        titulo: str,
        valor_inicial: str,
        color_valor: str,
        tam_fuente: int = 18,
    ) -> QLabel:
        frame = QFrame()
        frame.setStyleSheet(
            "QFrame { background-color: #1E293B; border: 1px solid #334155; border-radius: 8px; padding: 6px 10px; }"
        )
        vlay = QVBoxLayout(frame)
        vlay.setContentsMargins(6, 4, 6, 4)
        vlay.setSpacing(2)

        lbl_t = QLabel(titulo)
        lbl_t.setStyleSheet("color: #94A3B8; font-size: 10px; font-weight: bold; border: none;")
        lbl_v = QLabel(valor_inicial)
        lbl_v.setFont(QFont("Segoe UI", tam_fuente, QFont.Weight.Bold))
        lbl_v.setStyleSheet(f"color: {color_valor}; border: none;")

        vlay.addWidget(lbl_t)
        vlay.addWidget(lbl_v)
        contenedor.addWidget(frame, stretch=1)
        return lbl_v

    def _pintar_banner_personalizado(self, texto: str, bg: str, fg: str) -> None:
        self.lbl_banner_alarma.setText(texto)
        self.lbl_banner_alarma.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border-radius: 8px; padding: 8px; border: 1px solid {fg};"
        )

    def _pintar_banner_alarma(self, estado: EstadoAlarma) -> None:
        texto, bg, fg = ESTILOS_BANNER_ALARMA.get(
            estado,
            ESTILOS_BANNER_ALARMA[EstadoAlarma.ESTADO_INDETERMINADO],
        )
        self._pintar_banner_personalizado(texto, bg, fg)

    def _aplicar_estado_sesion_ui(self) -> None:
        abierta = self._sesion_abierta
        corriendo = self.motor.en_ejecucion

        if abierta:
            self.btn_sesion.setText("Cerrar sesión")
            self.btn_sesion.setStyleSheet(
                "QPushButton { background-color: #475569; border: 1px solid #94A3B8; color: #F8FAFC; } "
                "QPushButton:hover { background-color: #64748B; }"
            )
        else:
            self.btn_sesion.setText("Abrir sesión")
            self.btn_sesion.setStyleSheet(
                "QPushButton { background-color: #2563EB; color: #FFFFFF; } "
                "QPushButton:hover { background-color: #1D4ED8; }"
            )

        self.btn_iniciar.setEnabled(abierta and not corriendo)
        self.btn_detener.setEnabled(abierta and corriendo)
        self.cmb_notch.setEnabled(abierta)
        for w in self._controles_umbral:
            w.setEnabled(abierta)
        self.cmb_paciente.setEnabled(abierta)
        self.chk_ruido_60hz.setEnabled(abierta)
        self.chk_electrodo_suelto.setEnabled(abierta)
        self.btn_probar_ref.setEnabled(abierta)

        if not abierta:
            self._pintar_banner_personalizado(
                "SESIÓN CERRADA — Pulse 'Abrir sesión' para habilitar la estación",
                "#0F172A",
                "#94A3B8",
            )
            self.lbl_fc_prom.setText("--.- lpm")
            self.lbl_fc_inst.setText("--.- lpm")
            self.lbl_electrodos.setText("SESIÓN CERRADA")
            self.lbl_electrodos.setStyleSheet("color: #94A3B8; border: none;")

    def _accion_alternar_sesion(self) -> None:
        if not self._sesion_abierta:
            self._sesion_abierta = True
            self.txt_eventos.clear()
            self.txt_eventos.appendPlainText("[t=   0.00s] SESION_ABIERTA: Sesión de monitoreo habilitada")
            self._pintar_banner_personalizado(
                "SESIÓN ABIERTA — Pulse '▶ Iniciar simulación' para adquirir la señal",
                "#1E3A8A",
                "#DBEAFE",
            )
            self.lbl_electrodos.setText("EN ESPERA")
            self.lbl_electrodos.setStyleSheet("color: #FDE68A; border: none;")
        else:
            if self.motor.en_ejecucion:
                self.motor.detener()
            if self._probando_referencia_en_monitor:
                self.btn_probar_ref.blockSignals(True)
                self.btn_probar_ref.setChecked(False)
                self.btn_probar_ref.setText("Probar esta señal en el trazado principal")
                self.btn_probar_ref.blockSignals(False)
                self._probando_referencia_en_monitor = False
            if self.chk_electrodo_suelto.isChecked():
                self.chk_electrodo_suelto.blockSignals(True)
                self.chk_electrodo_suelto.setChecked(False)
                self.chk_electrodo_suelto.blockSignals(False)
                self.simulador_hw.configurar_electrodo_desconectado(False)

            self.curva_ecg.setData(np.empty(0), np.empty(0))
            self.scatter_picos_r.setData(np.empty(0), np.empty(0))
            self.txt_eventos.clear()
            self._sesion_abierta = False

        self._aplicar_estado_sesion_ui()

    def _actualizar_grafica_referencia(self) -> None:
        clave = str(self.cmb_referencia.currentData())
        t_ref, y_ref = generar_curva_referencia(clave, duracion_s=4.5)
        color = COLORES_CURVA_REFERENCIA.get(clave, "#34D399")
        self.curva_referencia.setPen(pg.mkPen(color=color, width=1.9))
        self.curva_referencia.setData(t_ref, y_ref)

    def _accion_iniciar(self) -> None:
        if not self._sesion_abierta:
            return
        self._sincronizar_controles_a_config()
        self.motor.iniciar()
        self._aplicar_estado_sesion_ui()

    def _accion_detener(self) -> None:
        self.motor.detener()
        self._aplicar_estado_sesion_ui()
        self.lbl_electrodos.setText("SIMULACIÓN DETENIDA")
        self.lbl_electrodos.setStyleSheet("color: #FDE68A; border: none;")
        self._pintar_banner_personalizado(
            "SIMULACIÓN DETENIDA — Sesión activa (puede reanudar o cerrar sesión)",
            "#1E293B",
            "#E2E8F0",
        )

    def _sincronizar_controles_a_config(self) -> None:
        self.motor.config.modo_fuente = "emulador_serie"
        self.motor.config.frecuencia_notch_hz = float(self.cmb_notch.currentData())
        self.motor.config.umbral_bradicardia_lpm = float(self.spn_bradi.value())
        self.motor.config.umbral_taquicardia_lpm = float(self.spn_taqui.value())

    def _aplicar_cambios_caliente(self) -> None:
        if not self.motor.en_ejecucion:
            self._sincronizar_controles_a_config()
            return
        self.motor.aplicar_configuracion_en_caliente(
            frecuencia_notch_hz=float(self.cmb_notch.currentData()),
            umbral_bradicardia_lpm=float(self.spn_bradi.value()),
            umbral_taquicardia_lpm=float(self.spn_taqui.value()),
        )
        self._pintar_banner_alarma(self.motor.estado_alarma_actual)

    def _al_seleccionar_paciente(self) -> None:
        clave = str(self.cmb_paciente.currentData())
        etiqueta = self.cmb_paciente.currentText()
        if self._probando_referencia_en_monitor:
            self.btn_probar_ref.blockSignals(True)
            self.btn_probar_ref.setChecked(False)
            self.btn_probar_ref.setText("Probar esta señal en el trazado principal")
            self.btn_probar_ref.blockSignals(False)
            self._probando_referencia_en_monitor = False

        self.simulador_hw.configurar_escenario(clave)
        if self.motor.en_ejecucion:
            self.motor.reiniciar_calculo_por_cambio_senal(etiqueta)

    def _al_cambiar_patron_referencia(self) -> None:
        self._actualizar_grafica_referencia()
        if self._probando_referencia_en_monitor:
            clave_ref = str(self.cmb_referencia.currentData())
            etiqueta_ref = self.cmb_referencia.currentText()
            self.simulador_hw.configurar_escenario(clave_ref)
            if self.motor.en_ejecucion:
                self.motor.reiniciar_calculo_por_cambio_senal(etiqueta_ref)

    def _al_alternar_prueba_referencia(self, activo: bool) -> None:
        self._probando_referencia_en_monitor = activo
        if activo:
            clave = str(self.cmb_referencia.currentData())
            etiqueta = f"Referencia: {self.cmb_referencia.currentText()}"
            self.btn_probar_ref.setText("Volver al paciente seleccionado (Señal de prueba activa)")
        else:
            clave = str(self.cmb_paciente.currentData())
            etiqueta = self.cmb_paciente.currentText()
            self.btn_probar_ref.setText("Probar esta señal en el trazado principal")

        self.simulador_hw.configurar_escenario(clave)
        if self.motor.en_ejecucion:
            self.motor.reiniciar_calculo_por_cambio_senal(etiqueta)

    def _cambiar_ruido_simulador(self, activo: bool) -> None:
        self.simulador_hw.configurar_ruido_red(activo=activo, frecuencia_hz=60.0, amplitud_mv=0.35)

    def _cambiar_electrodo_simulador(self, desconectado: bool) -> None:
        self.simulador_hw.configurar_electrodo_desconectado(desconectado)

    def _accion_validar_mitbih(self) -> None:
        self.btn_validar.setEnabled(False)
        self.btn_validar.setText("Evaluando MIT-BIH 100, 106 y 119...")
        self.repaint()
        try:
            ruta, resultados, _, actualizado = generar_reporte_validacion(incluir_estres_gc=False)
            resumen = "\n".join(
                f"- Registro {r.registro_id}: Sensibilidad = {r.sensibilidad_pct:.2f} %, "
                f"VPP = {r.vpp_pct:.2f} %, Error FC = {r.error_fc_pct:.2f} %"
                for r in resultados
            )
            nota_archivo = (
                f"Reporte actualizado en:\n{ruta}"
                if actualizado
                else f"Sin cambios respecto al reporte existente (no se reescribió archivo):\n{ruta}"
            )
            QMessageBox.information(
                self,
                "Validación MIT-BIH Completada (RF-15)",
                f"Resultados clínicos (±150 ms):\n\n{resumen}\n\n{nota_archivo}",
            )
        finally:
            self.btn_validar.setEnabled(True)
            self.btn_validar.setText("Generar Reporte MIT-BIH (100, 106, 119)")

    def _actualizar_cuadro(self) -> None:
        if not self.motor.en_ejecucion:
            return

        # 1. Copiar anillo de 10 s y actualizar trazado pyqtgraph
        t_arr, y_arr, rx, ry = self.motor.obtener_instantanea_visual()
        self.curva_ecg.setData(t_arr, y_arr)
        self.scatter_picos_r.setData(rx, ry)

        y_max = float(max(1.8, float(y_arr.max()) + 0.35)) if y_arr.size else 2.2
        y_min = float(min(-1.4, float(y_arr.min()) - 0.35)) if y_arr.size else -1.6
        self.plot_ecg.setYRange(y_min, y_max, padding=0.02)

        # 2. Vaciar cola_eventos de forma no bloqueante respetando prioridad 0..3
        eventos = self.motor.cola_eventos.vaciar_todos()
        for ev in eventos:
            if ev.prioridad != 2 or (self.motor.stats.latidos_detectados % 5 == 1):
                linea = f"[t={ev.tiempo_s:7.2f}s] {ev.tipo}: {ev.detalle}"
                self.txt_eventos.appendPlainText(linea)

        # 3. Actualizar banner e indicadores numéricos
        estado_al = self.motor.estado_alarma_actual
        self._pintar_banner_alarma(estado_al)

        fc_prom = self.motor.fc_promedio_lpm
        fc_inst = self.motor.fc_instantanea_lpm
        if estado_al == EstadoAlarma.CONTACTO_PERDIDO:
            self.lbl_fc_prom.setText("--- lpm")
            self.lbl_fc_inst.setText("--- lpm")
            self.lbl_electrodos.setText("DESCONECTADO")
            self.lbl_electrodos.setStyleSheet("color: #F43F5E; border: none;")
        else:
            self.lbl_fc_prom.setText(f"{fc_prom:.1f} lpm" if fc_prom is not None else "--.- lpm")
            self.lbl_fc_inst.setText(f"{fc_inst:.1f} lpm" if fc_inst is not None else "--.- lpm")
            self.lbl_electrodos.setText("CONTACTO CORRECTO")
            self.lbl_electrodos.setStyleSheet("color: #34D399; border: none;")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer_gui.stop()
        self.motor.detener()
        self.simulador_hw.detener()
        super().closeEvent(event)
