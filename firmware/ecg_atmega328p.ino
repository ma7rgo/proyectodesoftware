/*
 * ESTACIÓN DE MONITOREO Y PROCESAMIENTO DE SEÑALES BIOMÉDICAS (ECG)
 * Firmware Embebido de Tiempo Real para ATmega328P (Arduino UNO R3 - 16 MHz)
 *
 * Especificaciones implementadas:
 *  - Muestreo exacto por hardware: Timer1 en modo CTC (prescalador 64, OCR1A = 693)
 *    -> fs = 16 000 000 / (64 * 694) = 360.23 Hz (error 0.06 % respecto a 360 Hz, RH-12).
 *  - Disparo automático del ADC en Timer1 Compare Match B (OCR1B = 350) sin jitter
 *    por software (< 1 us, RH-14).
 *  - ADC de 10 bits (0..1023), referencia AVcc = 5 V, canal A0, prescalador 128
 *    (reloj ADC = 125 kHz, tiempo de conversión = 104 us, RH-13).
 *  - Buffer circular de 64 muestras (potencia de 2, máscara bit a bit O(1)).
 *  - Máquina de 4 estados: ESTADO_INIT, ESTADO_ADQUISICION,
 *    ESTADO_FALLA_CONTACTO, ESTADO_DESBORDAMIENTO.
 *  - Detección de electrodo desconectado / saturación sostenida (<= 5 o >= 1018 cuentas
 *    durante 360 muestras consecutivas = 1.0 s).
 *  - Empaquetado y transmisión UART a 115 200 baudios 8N1 (HC-05 SPP, RH-15) en
 *    tramas binarias de 6 bytes: [0xA5, CONT, ALTA, BAJA, BANDERAS, CHK_XOR].
 *  - Indicadores locales (RH-20):
 *      D2  (PD2): LED Rojo de falla de contacto
 *      D4  (PD4): LED Verde de transmisión (cambia cada 36 tramas = 100 ms / 10 Hz)
 *      D13 (PB5): LED Integrado de actividad (cambia cada 360 muestras = 1 Hz)
 */

#include <avr/io.h>
#include <avr/interrupt.h>
#include <util/delay.h>
#include <stdint.h>

#define TAM_BUF          64U
#define SYNC_BYTE        0xA5U
#define UMBRAL_SAT_BAJO  5U
#define UMBRAL_SAT_ALTO  1018U
#define MUESTRAS_1_SEG   360U
#define BLOQUE_TX_LED    36U

/* Banderas de estado en el byte 4 de la trama */
#define FLAG_CONTACTO_PERDIDO  (1U << 0)
#define FLAG_DESBORDAMIENTO    (1U << 1)

/* Pines de indicadores locales */
#define PIN_LED_CONTACTO  PD2   /* Pin digital D2 (PORTD) */
#define PIN_LED_TX        PD4   /* Pin digital D4 (PORTD) */
#define PIN_LED_VIVO      PB5   /* Pin digital D13 (PORTB) */

typedef enum {
    ESTADO_INIT = 0,
    ESTADO_ADQUISICION = 1,
    ESTADO_FALLA_CONTACTO = 2,
    ESTADO_DESBORDAMIENTO = 3
} estado_firmware_t;

volatile uint16_t buf[TAM_BUF];
volatile uint8_t cab = 0;
volatile uint8_t cola = 0;
volatile uint8_t desbordado = 0;

static void leds_init(void) {
    DDRD |= (1 << PIN_LED_CONTACTO) | (1 << PIN_LED_TX);
    DDRB |= (1 << PIN_LED_VIVO);
    PORTD &= ~((1 << PIN_LED_CONTACTO) | (1 << PIN_LED_TX));
    PORTB &= ~(1 << PIN_LED_VIVO);
}

static void uart_init_115200(void) {
    /* Modo doble velocidad U2X0 = 1, UBRR0 = 16 -> 117 647 bps (error +2.1 %, aceptable UART/HC-05) */
    UCSR0A = (1 << U2X0);
    UBRR0H = 0;
    UBRR0L = 16;
    /* Formato 8 bits de datos, sin paridad, 1 bit de parada (8N1) */
    UCSR0C = (1 << UCSZ01) | (1 << UCSZ00);
    /* Habilitar transmisor UART */
    UCSR0B = (1 << TXEN0);
}

static inline void uart_enviar_byte(uint8_t dato) {
    while (!(UCSR0A & (1 << UDRE0))) {
        /* Espera activa corta (~87 us máx a 115200 bps) */
    }
    UDR0 = dato;
}

static void enviar_trama(uint8_t contador, uint16_t muestra_adc, uint8_t banderas) {
    uint8_t muestra_alta = (uint8_t)((muestra_adc >> 8) & 0x03U);
    uint8_t muestra_baja = (uint8_t)(muestra_adc & 0xFFU);
    uint8_t chk = contador ^ muestra_alta ^ muestra_baja ^ banderas;

    uart_enviar_byte(SYNC_BYTE);
    uart_enviar_byte(contador);
    uart_enviar_byte(muestra_alta);
    uart_enviar_byte(muestra_baja);
    uart_enviar_byte(banderas);
    uart_enviar_byte(chk);
}

void timer1_init(void) {
    TCCR1A = 0;
    /* Modo CTC con tope OCR1A (WGM12 = 1) y prescalador 64 (CS11 = 1, CS10 = 1) */
    TCCR1B = (1 << WGM12) | (1 << CS11) | (1 << CS10);
    OCR1A = 693;
    OCR1B = 350;
    TCNT1 = 0;
    TIFR1 = (1 << OCF1B) | (1 << OCF1A);
}

void adc_init(void) {
    /* Referencia AVcc = 5 V (REFS0 = 1), canal ADC0 (A0), justificado a la derecha */
    ADMUX = (1 << REFS0);
    /* Fuente de disparo automático: Timer1 Compare Match B (ADTS2 = 1, ADTS0 = 1) */
    ADCSRB = (1 << ADTS2) | (1 << ADTS0);
    /* Habilitar ADC, auto-trigger, interrupción de fin de conversión y prescalador 128 */
    ADCSRA = (1 << ADEN) | (1 << ADATE) | (1 << ADIE)
           | (1 << ADPS2) | (1 << ADPS1) | (1 << ADPS0);
}

ISR(ADC_vect) {
    uint16_t m = ADC;
    /* Limpiar bandera OCF1B para permitir el próximo disparo automático por hardware */
    TIFR1 = (1 << OCF1B);

    uint8_t siguiente = (uint8_t)((cab + 1U) & (TAM_BUF - 1U));
    if (siguiente != cola) {
        buf[cab] = m;
        cab = siguiente;
    } else {
        desbordado = 1;
    }
}

int main(void) {
    estado_firmware_t estado = ESTADO_INIT;
    uint8_t contador_trama = 0;
    uint16_t cuenta_saturacion = 0;
    uint16_t cuenta_overflow_hold = 0;
    uint8_t divisor_led_tx = 0;
    uint16_t divisor_led_vivo = 0;
    uint8_t bandera_contacto = 0;

    /* 1. ESTADO_INIT: inicialización de periféricos y estabilización analógica */
    cli();
    leds_init();
    uart_init_115200();
    _delay_ms(500); /* Espera de 500 ms para estabilizar REF = 2.5 V y pasa-altas de 0.48 Hz */
    adc_init();
    timer1_init();
    sei();

    estado = ESTADO_ADQUISICION;

    while (1) {
        /* Verificar si hay muestras pendientes en el buffer circular */
        if (cola == cab) {
            continue;
        }

        uint16_t muestra = buf[cola];
        cola = (uint8_t)((cola + 1U) & (TAM_BUF - 1U));

        /* Evaluación de saturación para detección de contacto perdido */
        if (muestra <= UMBRAL_SAT_BAJO || muestra >= UMBRAL_SAT_ALTO) {
            if (cuenta_saturacion < MUESTRAS_1_SEG) {
                cuenta_saturacion++;
            }
            if (cuenta_saturacion >= MUESTRAS_1_SEG) {
                bandera_contacto = 1;
            }
        } else {
            cuenta_saturacion = 0;
            bandera_contacto = 0;
        }

        /* Máquina de estados principal */
        if (desbordado && estado != ESTADO_DESBORDAMIENTO) {
            estado = ESTADO_DESBORDAMIENTO;
            cuenta_overflow_hold = MUESTRAS_1_SEG;
        }

        uint8_t banderas_trama = 0;

        switch (estado) {
            case ESTADO_ADQUISICION:
                if (bandera_contacto) {
                    estado = ESTADO_FALLA_CONTACTO;
                    PORTD |= (1 << PIN_LED_CONTACTO);
                    banderas_trama |= FLAG_CONTACTO_PERDIDO;
                } else {
                    PORTD &= ~(1 << PIN_LED_CONTACTO);
                }
                break;

            case ESTADO_FALLA_CONTACTO:
                if (!bandera_contacto) {
                    estado = ESTADO_ADQUISICION;
                    PORTD &= ~(1 << PIN_LED_CONTACTO);
                } else {
                    PORTD |= (1 << PIN_LED_CONTACTO);
                    banderas_trama |= FLAG_CONTACTO_PERDIDO;
                }
                break;

            case ESTADO_DESBORDAMIENTO:
                banderas_trama |= FLAG_DESBORDAMIENTO;
                if (bandera_contacto) {
                    banderas_trama |= FLAG_CONTACTO_PERDIDO;
                    PORTD |= (1 << PIN_LED_CONTACTO);
                }
                if (cuenta_overflow_hold > 0) {
                    cuenta_overflow_hold--;
                } else {
                    cli();
                    cab = 0;
                    cola = 0;
                    desbordado = 0;
                    sei();
                    estado = bandera_contacto ? ESTADO_FALLA_CONTACTO : ESTADO_ADQUISICION;
                }
                break;

            case ESTADO_INIT:
            default:
                estado = ESTADO_ADQUISICION;
                break;
        }

        /* Envío ininterrumpido de la trama de 6 bytes */
        enviar_trama(contador_trama, muestra, banderas_trama);
        contador_trama++; /* Aritmética módulo 256 natural en uint8_t */

        /* Actualización de indicadores visuales D4 (10 Hz) y D13 (1 Hz) */
        divisor_led_tx++;
        if (divisor_led_tx >= BLOQUE_TX_LED) {
            divisor_led_tx = 0;
            PORTD ^= (1 << PIN_LED_TX);
        }

        divisor_led_vivo++;
        if (divisor_led_vivo >= MUESTRAS_1_SEG) {
            divisor_led_vivo = 0;
            PORTB ^= (1 << PIN_LED_VIVO);
        }
    }

    return 0;
}
