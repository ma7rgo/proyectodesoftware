"""Genera el diagrama esquemático electrónico formal con R1 = R2 = 100 kOhm (IEC 60601-1)."""

from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon


def generar_esquematico(directorio_salida: Path) -> tuple[Path, Path]:
    directorio_salida = Path(directorio_salida)
    directorio_salida.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(16, 9), dpi=180)
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 9)
    ax.axis("off")
    fig.patch.set_facecolor("#FFFFFF")

    # Encabezado técnico
    ax.text(
        8.0, 8.62,
        "DIAGRAMA ESQUEMÁTICO DEL MÓDULO DE HARDWARE — ACONDICIONAMIENTO, MUESTREO Y AISLAMIENTO BLUETOOTH",
        ha="center", va="center", fontsize=12.5, fontweight="bold", color="#0F172A",
    )
    ax.text(
        8.0, 8.28,
        "Cumplimiento IEC 60601-1 (ref.): R1 = R2 = 100 kΩ (1 %) → I_falla máx = 50 µA @ 5 V  |  Alimentación autónoma Batería 9 V  |  Aislamiento galvánico HC-05 SPP",
        ha="center", va="center", fontsize=9.5, color="#1E40AF", fontweight="bold",
    )

    def caja(x: float, y: float, w: float, h: float, titulo: str, lineas: list[str], color_borde: str = "#1E293B", color_fondo: str = "#F8FAFC") -> None:
        patch = FancyBboxPatch(
            (x, y), w, h,
            boxstyle="round,pad=0.08,rounding_size=0.12",
            linewidth=1.6, edgecolor=color_borde, facecolor=color_fondo,
        )
        ax.add_patch(patch)
        ax.text(x + w / 2, y + h - 0.25, titulo, ha="center", va="top", fontsize=9.3, fontweight="bold", color=color_borde)
        texto = "\n".join(lineas)
        ax.text(x + w / 2, y + (h - 0.42) / 2, texto, ha="center", va="center", fontsize=8.0, color="#1E293B", linespacing=1.32)

    def flecha(x1: float, y1: float, x2: float, y2: float, etiqueta: str = "") -> None:
        ax.annotate(
            "", xy=(x2, y2), xytext=(x1, y1),
            arrowprops=dict(arrowstyle="-|>", lw=1.6, color="#334155"),
        )
        if etiqueta:
            ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.16, etiqueta, ha="center", va="bottom", fontsize=7.8, fontweight="bold", color="#0F766E")

    # Fila superior: Cadena analógica frontal
    caja(
        0.35, 5.1, 2.2, 2.55,
        "1. Electrodos Ag/AgCl",
        [
            "CAB1 Blindado (< 1 m)",
            "LA (+): Brazo Izq.",
            "RA (−): Brazo Der.",
            "RL (REF): Pierna Der.",
            "Malla → GND Paciente",
        ],
        color_borde="#0369A1", color_fondo="#F0F9FF",
    )

    caja(
        3.0, 5.1, 3.15, 2.55,
        "2. Protección y Polarización",
        [
            "R1 = 100 kΩ (1%) en serie LA",
            "R2 = 100 kΩ (1%) en serie RA",
            "I_falla ≤ 50 µA @ 5 V (RH-04)",
            "D1..D4: 1N4148 Clamping 0V/5V",
            "R3 = R4 = 10 MΩ (1%) → REF 2.5V",
            "(Satura ADC si electrodo suelto)",
        ],
        color_borde="#B91C1C", color_fondo="#FEF2F2",
    )

    caja(
        6.6, 5.1, 2.85, 2.55,
        "3. Amplificador U1 (INA128P)",
        [
            "Rg = 168 Ω (1%) [pines 1-8]",
            "G = 1 + 50 kΩ / Rg = 298.6",
            "CMRR ≥ 100 dB @ 60 Hz",
            "Pin REF → 2.50 V (U2A)",
            "C11 = 100 nF desacoplo VCC",
            "Salida TP1: 1.0 V a 4.0 V",
        ],
        color_borde="#1D4ED8", color_fondo="#EFF6FF",
    )

    caja(
        9.9, 5.1, 2.65, 2.55,
        "4. Pasa-Altas 0.48 Hz",
        [
            "C1 = 10 µF película/bipolar",
            "R7 = 33 kΩ (1%) → REF 2.5V",
            "fc = 1/(2π·R7·C1) = 0.482 Hz",
            "Elimina offset ±300 mV",
            "Seguidor U2B (MCP6002)",
            "Salida en punto TP2",
        ],
        color_borde="#0F766E", color_fondo="#F0FDFA",
    )

    caja(
        13.0, 5.1, 2.65, 2.55,
        "5. Notch Twin-T 50/60 Hz",
        [
            "R8 = R9 = 10 kΩ, R10 = 5 kΩ",
            "60 Hz: C2=C3=265nF, C4=530nF",
            "50 Hz: C5=C6=318nF, C7=636nF",
            "Selector S1 SPDT → REF 2.5V",
            "Seguidor U3A (MCP6002)",
            "Atenuación > 20 dB (TP3)",
        ],
        color_borde="#0F766E", color_fondo="#F0FDFA",
    )

    flecha(2.55, 6.35, 3.0, 6.35, "mV")
    flecha(6.15, 6.35, 6.6, 6.35)
    flecha(9.45, 6.35, 9.9, 6.35, "TP1")
    flecha(12.55, 6.35, 13.0, 6.35, "TP2")

    # Fila inferior: Antialiasing, Referencia/Batería, ATmega328P y HC-05
    caja(
        13.0, 1.45, 2.65, 2.75,
        "6. Antialiasing + Red ADC",
        [
            "Sallen-Key Butterworth 2.º ord.",
            "R11 = R12 = 110 kΩ (1%)",
            "C8 = 20 nF, C9 = 10 nF → REF",
            "fc = 102.3 Hz (-19 dB @ 300 Hz)",
            "Op-Amp U3B (MCP6002)",
            "Red ADC: R13=1 kΩ, C10=100 nF",
        ],
        color_borde="#0F766E", color_fondo="#F0FDFA",
    )

    caja(
        8.6, 1.45, 3.85, 2.75,
        "7. Microcontrolador U4 (ATmega328P)",
        [
            "Arduino UNO R3 (Cristal 16 MHz)",
            "Pin A0 ← TP4 (ADC 10 bits, AVcc = 5 V)",
            "Timer1 CTC (OCR1A=693, OCR1B=350) → 360.2 Hz",
            "D2 → R16 (330Ω) → LED1 Rojo (Contacto)",
            "D4 → R17 (330Ω) → LED2 Verde (TX 10 Hz)",
            "D1 (TX 5V) → Divisor R14=1kΩ / R15=2kΩ (3.3V)",
        ],
        color_borde="#4338CA", color_fondo="#EEF2FF",
    )

    caja(
        4.6, 1.45, 3.45, 2.75,
        "8. Enlace Inalámbrico M1 (HC-05)",
        [
            "Perfil Bluetooth SPP Esclavo",
            "UART 115 200 bps, 8N1",
            "RX (3.3V) ← Nodo R14/R15",
            "TX (3.3V) → Pin D0 (RX ATmega)",
            "Trama binaria 6 B @ 360 Hz (2160 B/s)",
            "Barrera galvánica ≥ 5 m sin cable a PC",
        ],
        color_borde="#6D28D9", color_fondo="#F5F3FF",
    )

    caja(
        0.35, 1.45, 3.7, 2.75,
        "9. Energía Autónoma y Referencia 2.5 V",
        [
            "B1: Batería Alcalina 9 V (500 mAh, ≥ 4 h)",
            "PROHIBIDO USB conectado con paciente",
            "Regulador 5.0 V + C15 (10 µF) + LED3 Amarillo",
            "Divisor R5 = 10 kΩ (1%), R6 = 10 kΩ (1%)",
            "Filtro C16 = 100 nF + Buffer U2A (MCP6002)",
            "Salida TP5: V_REF = 2.50 V ± 0.01 V (Z < 10 Ω)",
        ],
        color_borde="#B45309", color_fondo="#FFFBEB",
    )

    # Conexiones entre fila superior e inferior
    flecha(14.32, 5.1, 14.32, 4.2, "TP3")
    flecha(13.0, 2.85, 12.45, 2.85, "TP4 (A0)")
    flecha(8.6, 2.85, 8.05, 2.85, "UART 3.3V")
    flecha(4.05, 2.85, 4.6, 2.85, "5V / GND")

    # Pie de plano normativo
    ax.add_patch(Polygon([[0.35, 0.35], [15.65, 0.35], [15.65, 0.95], [0.35, 0.95]], closed=True, edgecolor="#CBD5E1", facecolor="#F8FAFC", lw=1.2))
    ax.text(
        0.55, 0.65,
        "Puntos de Prueba:  TP1 = Salida INA128P (1..4 V)  |  TP2 = Salida Pasa-Altas  |  TP3 = Salida Notch  |  TP4 = Entrada ADC A0  |  TP5 = Referencia 2.50 V  |  TP6 = Masa Analógica Común",
        ha="left", va="center", fontsize=8.2, color="#334155", fontweight="bold",
    )

    ruta_svg = directorio_salida / "esquematico_hardware_100k.svg"
    ruta_png = directorio_salida / "esquematico_hardware_100k.png"
    fig.savefig(ruta_svg, bbox_inches="tight")
    fig.savefig(ruta_png, bbox_inches="tight", dpi=200)
    plt.close(fig)
    return ruta_svg, ruta_png


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    svg, png = generar_esquematico(base)
    print(f"Esquemático generado en:\n  {svg}\n  {png}")
