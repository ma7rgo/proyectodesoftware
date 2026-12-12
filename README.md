# Estación de Monitoreo y Procesamiento de Señales Biomédicas (`estacion_ecg`)

Prototipo funcional de software de escritorio en Python para el monitoreo, procesamiento digital en tiempo real y validación clínica de señales ECG, con **emulación de adquisición biomédica** alimentada por registros de pacientes reales de **PhysioNet (MIT-BIH Arrhythmia Database)**. Las especificaciones electrónicas (`100 kΩ` bajo referencia `IEC 60601-1`) y de firmware AVR se conservan como modelo físico del emulador y línea de integración futura en hardware.

## Estructura del Proyecto

- `ecg_estacion/`: Aplicación de escritorio modular en Python (`PySide6`, `pyqtgraph`, `SciPy`, `NumPy`, `pyserial`, `wfdb`) con emulador integrado de adquisición a 360 Hz en tramas binarias de 6 bytes.
- `datos/mitbih/`: Registros clínicos reales `100`, `106` y `119` de **PhysioNet (MIT-BIH Arrhythmia Database)** (`.hea`, `.dat`, `.atr` a 360 Hz).
- `reportes/`: Reporte estructurado en formato de lista de la validación clínica MIT-BIH y prueba de esfuerzo de memoria (`> 1 hora`).
- `hardware/` y `firmware/`: Modelo LTspice, diagrama esquemático electrónico (`R1 = R2 = 100 kΩ`, `I_falla ≤ 50 µA`) y código de referencia AVR C++ (`ATmega328P`) documentados como base del emulador e integración futura en hardware.
- `tests/`: Suite de pruebas unitarias y de integración (`pytest`).

## Instalación y Ejecución Rápida en Windows

1. **Crear entorno virtual e instalar dependencias (una sola vez):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```

2. **Abrir la Estación Gráfica:**
   Haz doble clic en `ejecutar_estacion.bat` o ejecuta en PowerShell:
   ```powershell
   $env:PYTHONPATH = "."
   $env:PYTHONDONTWRITEBYTECODE = "1"
   .\.venv\Scripts\python.exe -B -m ecg_estacion.main
   ```

3. **Ejecutar la Validación Clínica MIT-BIH (100, 106, 119) y Prueba de Esfuerzo GC (> 1 hora):**
   ```powershell
   $env:PYTHONPATH = "."
   $env:PYTHONDONTWRITEBYTECODE = "1"
   .\.venv\Scripts\python.exe -B -m ecg_estacion.main --validar
   ```

4. **Ejecutar Pruebas Automatizadas (`pytest`):**
   ```powershell
   $env:PYTHONPATH = "."
   $env:PYTHONDONTWRITEBYTECODE = "1"
   .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider tests -v
   ```
