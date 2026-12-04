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

## Versión servidor (VPS)

La carpeta `servidor/` es la versión con servidor propio: usuarios con contraseña, base de datos SQLite y cambios en tiempo real entre todos los equipos.

| Archivo | Qué es |
|---|---|
| `servidor/app.py` | El servidor (FastAPI): documentos, usuarios, sesiones, archivos y cambios en vivo. |
| `servidor/motor-servidor.js` | Conecta la app con el servidor: inicio de sesión, usuarios y datos en vivo. |
| `servidor/construir.py` | Genera `servidor/static/` a partir de `index.html`: `python servidor/construir.py` |
| `servidor/Dockerfile` | Imagen del servidor. |

En la VPS corre dentro de **EasyPanel**, como el servicio `ingreso-eventos` del proyecto `coocalpro` (la licencia gratuita permite solo 3 proyectos):
- Enlace: https://coocalpro-ingreso-eventos.wcsjsk.easypanel.host (dominio del servicio, puerto 8000).
- Fuente: **Subir** (zip con `Dockerfile`, `requirements.txt`, `app.py` y `static/`); compilación: Dockerfile.
- Almacenamiento: montaje de enlace `/var/lib/ingreso-eventos` → `/data` (base de datos y archivos).
- Actualizar: `python servidor/construir.py`, armar el zip con esos archivos, subirlo en EasyPanel (Fuente → Subir) e **Implementar**.

### Capacitaciones virtuales (solo versión servidor)

En el evento, sección **Capacitación virtual**: horas de apertura y cierre del registro, palabra clave del inicio y, si se quiere, la del final. El botón **Enlace de asistencia virtual** de la tarjeta del evento da el enlace público `/asistencia/<id del evento>` (con QR) para pegar en el chat de Meet, Zoom o Teams. Cada persona escribe su cédula y la palabra; el servidor (`/api/asistencia/<id>`) revisa la hora y la palabra, sin mostrarla, y marca `virtual.inicio` / `virtual.fin` e `ingreso` en la inscripción. Diez palabras equivocadas desde la misma conexión la bloquean 5 minutos. La página está en `servidor/asistencia-pagina.html` (construir.py la copia a `static/asistencia.html`).

### Olvidé la contraseña

- Si hay otro administrador: **Usuarios del equipo → Nueva contraseña**.
- Si no: en la VPS, `ssh coocalpro-vps 'docker exec $(docker ps -q -f name=coocalpro_ingreso-eventos) python recuperar.py USUARIO'` muestra un código de un solo uso (30 minutos). La persona toca **¿Olvidaste tu contraseña?** en la pantalla de entrada y escribe su usuario, el código y la contraseña nueva. Sin usuario, el comando lista los usuarios.

### Copias de seguridad en la VPS

- `servidor/respaldo.sh`, instalado como `/usr/local/bin/respaldo-ingreso-eventos`, corre todos los días a las 2:30 a. m. (hora de Colombia) desde `/etc/cron.d/ingreso-eventos`.
- Guarda `/var/backups/ingreso-eventos/ingreso-eventos_AAAA-MM-DD_HHMM.tgz` (base de datos + archivos) y conserva 30 días. Registro en `/var/log/respaldo-ingreso-eventos.log`.
- Copia manual: `ssh coocalpro-vps /usr/local/bin/respaldo-ingreso-eventos`
- Restaurar: detener el servicio en EasyPanel, extraer el `.tgz` en `/var/lib/ingreso-eventos` (`datos.db` y `archivos/`, dueño `10001`) y volver a iniciarlo (Implementar).
