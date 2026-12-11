"""Punto de entrada principal de la Estación de Monitoreo y Procesamiento de Señales Biomédicas."""

import argparse
import sys
from PySide6.QtWidgets import QApplication
from ecg_estacion.config import ConfiguracionSesion
from ecg_estacion.fuentes.simulador_hardware import SimuladorHardwarePaciente
from ecg_estacion.gui.ventana import VentanaPrincipalECG
from ecg_estacion.motor import MotorMonitoreoECG
from ecg_estacion.validacion.metricas import generar_reporte_validacion


def parsear_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Estación de Monitoreo y Procesamiento de Señales Biomédicas (ECG - 360 Hz)"
    )
    parser.add_argument(
        "--validar",
        action="store_true",
        help="Ejecuta en consola la validación MIT-BIH (100, 106, 119) y la prueba de estrés GC > 1 h.",
    )
    parser.add_argument(
        "--autoiniciar",
        action="store_true",
        help="Inicia automáticamente la adquisición al abrir la ventana gráfica.",
    )
    return parser.parse_args()


def main() -> int:
    args = parsear_argumentos()

    if args.validar:
        ruta, resultados, res_gc, actualizado = generar_reporte_validacion(incluir_estres_gc=False)
        print("\n=== VALIDACIÓN CLÍNICA MIT-BIH (RF-06, RF-07, RF-15) ===")
        for r in resultados:
            print(
                f"  Registro {r.registro_id}: VP={r.vp}, FP={r.fp}, FN={r.fn} | "
                f"Sensibilidad={r.sensibilidad_pct:.2f}% | VPP={r.vpp_pct:.2f}% | "
                f"FC Ref={r.fc_referencia_lpm:.2f} vs Est={r.fc_estimada_lpm:.2f} lpm (err={r.error_fc_pct:.2f}%)"
            )
        estado_arch = "actualizado por cambios" if actualizado else "sin cambios (no se reescribió)"
        print(f"\nReporte ({estado_arch}): {ruta}")
        return 0

    app = QApplication(sys.argv)
    simulador_hw = SimuladorHardwarePaciente()
    simulador_hw.iniciar()

    config = ConfiguracionSesion()
    motor = MotorMonitoreoECG(config=config, simulador_hw=simulador_hw)
    ventana = VentanaPrincipalECG(motor=motor, simulador_hw=simulador_hw)
    ventana.show()

    if args.autoiniciar:
        ventana._accion_alternar_sesion()
        ventana._accion_iniciar()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
