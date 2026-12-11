# Reporte de Validación Clínica MIT-BIH

- **Base de referencia:** PhysioNet MIT-BIH Arrhythmia Database (fs = 360 Hz, tolerancia +- 150 ms)
- **Criterios de aceptación (RF-06, RF-07, RF-15):**
  - Sensibilidad >= 95.0 %
  - Valor Predictivo Positivo (VPP) >= 95.0 %
  - Error de Frecuencia Cardíaca (FC) <= 2.0 %
  - Tiempo de procesamiento P99 por bloque <= 20.0 ms

## 1. Resultados por Registro Clínico (Pan-Tompkins a 360 Hz)

### Registro MIT-BIH #100
- **Estado de validación:** CUMPLE
- **Latidos reales anotados (referencia):** 2273
- **Latidos detectados por el sistema:** 2272
- **Verdaderos Positivos (VP):** 2272
- **Falsos Positivos (FP):** 0
- **Falsos Negativos (FN):** 1
- **Sensibilidad:** 99.96 %
- **Valor Predictivo Positivo (VPP):** 100.00 %
- **Frecuencia cardíaca de referencia:** 75.51 lpm
- **Frecuencia cardíaca estimada:** 75.51 lpm
- **Error relativo de frecuencia cardíaca:** 0.00 %
- **Error temporal medio respecto al pico R:** 10.9 ms

### Registro MIT-BIH #106
- **Estado de validación:** CUMPLE
- **Latidos reales anotados (referencia):** 2027
- **Latidos detectados por el sistema:** 2026
- **Verdaderos Positivos (VP):** 2026
- **Falsos Positivos (FP):** 0
- **Falsos Negativos (FN):** 1
- **Sensibilidad:** 99.95 %
- **Valor Predictivo Positivo (VPP):** 100.00 %
- **Frecuencia cardíaca de referencia:** 67.38 lpm
- **Frecuencia cardíaca estimada:** 67.35 lpm
- **Error relativo de frecuencia cardíaca:** 0.05 %
- **Error temporal medio respecto al pico R:** 15.6 ms

### Registro MIT-BIH #119
- **Estado de validación:** CUMPLE
- **Latidos reales anotados (referencia):** 1987
- **Latidos detectados por el sistema:** 1987
- **Verdaderos Positivos (VP):** 1987
- **Falsos Positivos (FP):** 0
- **Falsos Negativos (FN):** 0
- **Sensibilidad:** 100.00 %
- **Valor Predictivo Positivo (VPP):** 100.00 %
- **Frecuencia cardíaca de referencia:** 66.05 lpm
- **Frecuencia cardíaca estimada:** 66.05 lpm
- **Error relativo de frecuencia cardíaca:** 0.00 %
- **Error temporal medio respecto al pico R:** 11.7 ms

## 2. Resumen Consolidado (Registros 100, 106 y 119)

- **Total de latidos de referencia evaluados:** 6287
- **Total de latidos detectados:** 6285
- **Verdaderos Positivos (VP) totales:** 6285
- **Falsos Positivos (FP) totales:** 0
- **Falsos Negativos (FN) totales:** 2
- **Sensibilidad global consolidada:** 99.97 %
- **Valor Predictivo Positivo (VPP) global:** 100.00 %
- **Error promedio de frecuencia cardíaca:** 0.02 %
