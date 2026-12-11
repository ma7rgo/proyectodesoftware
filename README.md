# Estación de Monitoreo y Procesamiento de Señales Biomédicas (`estacion_ecg`)

Implementación completa (co-diseño Hardware/Firmware simulado + Software de Escritorio en Python) alineada con los requerimientos `RF-01..RF-16` y `RH-01..RH-21`.

## Estructura del Proyecto

- `firmware/ecg_atmega328p.ino`: Firmware AVR C++ de tiempo real para ATmega328P (Timer1 CTC a 360.2 Hz, ADC 10 bits, buffer circular de 64 muestras, máquina de 4 estados y trama UART de 6 bytes a 115 200 bps).
- `hardware/acondicionamiento_ecg.asc` y `hardware/esquematico_hardware_100k.png`: Modelo LTspice y diagrama esquemático electrónico con resistencias de protección `R1 = R2 = 100 kΩ (1 %)` conforme a `IEC 60601-1` (`I_falla ≤ 50 µA`).
- `datos/mitbih/`: Registros clínicos reales `100`, `106` y `119` descargados de **PhysioNet (MIT-BIH Arrhythmia Database)** (`.hea`, `.dat`, `.atr` a 360 Hz).
- `ecg_estacion/`: Aplicación de escritorio modular en Python (`PySide6`, `pyqtgraph`, `SciPy`, `NumPy`, `pyserial`, `wfdb`).
- `tests/`: Suite de pruebas unitarias y de integración (`pytest`).

## Ejecución Rápida en Windows

1. **Abrir la Estación Gráfica:**
   Haz doble clic en `ejecutar_estacion.bat` o ejecuta en PowerShell:
   ```powershell
   $env:PYTHONPATH = "."
   $env:PYTHONDONTWRITEBYTECODE = "1"
   .\.venv\Scripts\python.exe -B -m ecg_estacion.main
   ```

2. **Ejecutar la Validación Clínica MIT-BIH (100, 106, 119) y la Prueba de Estrés GC (> 1 hora):**
   ```powershell
   $env:PYTHONPATH = "."
   .\.venv\Scripts\python.exe -m ecg_estacion.main --validar
   ```

3. **Ejecutar Pruebas Automatizadas (`pytest`):**
   ```powershell
   $env:PYTHONPATH = "."
   .\.venv\Scripts\pytest.exe tests -v
   ```
