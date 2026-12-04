"""Arma la página del servidor (servidor/static) a partir de ../index.html.
Uso: python servidor/construir.py"""
import os, shutil
aqui = os.path.dirname(os.path.abspath(__file__))
raiz = os.path.dirname(aqui)
st = os.path.join(aqui, 'static'); os.makedirs(st, exist_ok=True)
s = open(os.path.join(raiz, 'index.html'), encoding='utf-8').read()
motor = open(os.path.join(aqui, 'motor-servidor.js'), encoding='utf-8').read()
def rep(a, b):
    global s
    assert s.count(a) == 1, (a[:60], s.count(a))
    s = s.replace(a, b)
rep('<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcode-generator',
    '<script>\n' + motor + '\n</script>\n<script src="https://cdnjs.cloudflare.com/ajax/libs/qrcode-generator')
rep("No se pudo abrir la base de datos. Inicia sesión en Claude y vuelve a abrir la página.",
    "No se pudo conectar con el servidor. Revisa el internet y vuelve a abrir la página.")
rep("Todavía no hay conexión con la base de datos. Revisa el internet; la página sigue intentando.",
    "Todavía no hay conexión con el servidor. Revisa el internet; la página sigue intentando.")
rep("<h3>Tu equipo</h3><p>Comparte la app desde el botón <b>Compartir</b> de Claude, con permiso de <b>Colaborador</b> para quien inscribe y registra ingresos, o de <b>Editor</b> para quien administra.</p>",
    "<h3>Tu equipo</h3><p>Cada persona entra con su usuario y contraseña. Un administrador los crea en el botón con su nombre, arriba, → <b>Usuarios del equipo</b>. "
    "Rol <b>Puerta e inscripción</b> para quien inscribe, verifica pagos y registra ingresos; <b>Administrador</b> para quien crea eventos y carga la base de asociados.</p>")
open(os.path.join(st, 'index.html'), 'w', encoding='utf-8').write(s)
shutil.copy(os.path.join(aqui, 'asistencia-pagina.html'), os.path.join(st, 'asistencia.html'))
for f in ('logo.png', 'logo-blanco.png', 'simbolo.png'):
    shutil.copy(os.path.join(raiz, f), os.path.join(st, f))
print('ok', len(s))
