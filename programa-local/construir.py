"""Arma la versión local (un solo archivo) a partir de ../index.html."""
import base64, os, sys
aqui = os.path.dirname(os.path.abspath(__file__))
raiz = os.path.dirname(aqui)
s = open(os.path.join(raiz, 'index.html'), encoding='utf-8').read()
motor = open(os.path.join(aqui, 'motor-local.js'), encoding='utf-8').read()
def uri(n):
    return 'data:image/png;base64,' + base64.b64encode(open(os.path.join(raiz, n), 'rb').read()).decode()
def rep(a, b):
    global s
    assert s.count(a) == 1, (a[:60], s.count(a))
    s = s.replace(a, b)
rep('<img src="logo-blanco.png"', '<img src="' + uri('logo-blanco.png') + '"')
rep("LOGO.src='logo.png'", "LOGO.src='" + uri('logo.png') + "'")
rep('<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcode-generator',
    '<script>\n' + motor + '\n</script>\n<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcode-generator')
rep("n.textContent=navigator.onLine?'En línea':'Sin internet';n.className='net'+(navigator.onLine?'':' q')",
    "n.textContent='Guardado en este computador';n.className='net'")
rep("Todavía no hay conexión con la base de datos. Revisa el internet; la página sigue intentando.",
    "No se pudo abrir la base de datos de este computador. Cierra y vuelve a abrir el programa.")
rep("No se pudo abrir la base de datos. Inicia sesión en Claude y vuelve a abrir la página.",
    "No se pudo abrir la base de datos de este computador. Usa Chrome o Edge.")
rep("<h3>Tu equipo</h3><p>Comparte la app desde el botón <b>Compartir</b> de Claude, con permiso de <b>Colaborador</b> para quien inscribe y registra ingresos, o de <b>Editor</b> para quien administra.</p>",
    "<h3>Dónde quedan los datos</h3><p>Todo se guarda en <b>este computador</b>, dentro del navegador. No necesita internet para inscribir ni para registrar ingresos. "
    "Descarga la <b>Copia de seguridad</b> (en Eventos) al menos una vez por evento: con ella pasas los datos a otro computador (Restaurar) o los recuperas si algo falla. "
    "No borres los datos de navegación de Chrome o Edge sin tener una copia.</p>")
rep("Abre <b>Puerta</b> con internet 10 minutos antes, en cada celular o computador de ingreso, y ponle nombre (Puerta 1, Puerta 2).",
    "Abre <b>Puerta</b> 10 minutos antes y ponle nombre al punto (Puerta 1). En esta versión los datos viven en un solo computador: haz la puerta en ese mismo equipo (con lector de QR, que es lo más rápido).")
out = os.path.join(aqui, 'Ingreso Eventos Coocalpro.html')
open(out, 'w', encoding='utf-8').write(s)
print('ok', out, len(s))
