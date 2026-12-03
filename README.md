# Ingreso a eventos · Coocalpro

Programa para manejar los eventos de la cooperativa: inscripción con acompañantes, registro y verificación de pagos, envío del código QR por WhatsApp, mensaje de texto o correo, ingreso rápido en la puerta, entrega de kits o refrigerios, base de asociados con tarifa propia, autorización de datos personales (Ley 1581 de 2012) y base de datos de quién asistió y quién no.

## Archivos

| Archivo | Qué es |
|---|---|
| `index.html` | La aplicación completa. Es la versión publicada en Claude, que guarda los datos en la nube y permite usar varios equipos a la vez. |
| `logo.png`, `logo-blanco.png`, `simbolo.png` | Logos de Coocalpro. |
| `programa-local/Ingreso Eventos Coocalpro.html` | La versión para un solo computador. Funciona sin internet y guarda los datos en el navegador (Edge o Chrome). |
| `programa-local/motor-local.js` | La base de datos local que usa esa versión. |
| `programa-local/construir.py` | Genera la versión local a partir de `index.html`: `python programa-local/construir.py` |
| `programa-local/icono.ico` | El ícono del acceso directo. |

## Versión local

Abre `programa-local/Ingreso Eventos Coocalpro.html` con Edge o Chrome. Se ve mejor como ventana propia:

```
msedge --app="file:///C:/ruta/al/archivo/Ingreso%20Eventos%20Coocalpro.html"
```

Los datos se quedan en el navegador del equipo donde se usa. Descarga una **Copia de seguridad** (en la pantalla Eventos) por lo menos una vez por evento.

## Después de cambiar `index.html`

1. Publica el cambio en Claude.
2. Ejecuta `python programa-local/construir.py` para actualizar la versión local.
