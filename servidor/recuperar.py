"""Genera un código de recuperación de contraseña, de un solo uso y válido por 30 minutos.

Uso (en el servidor):  python recuperar.py <usuario>
Sin usuario, muestra la lista de usuarios. La persona entra a la app, toca
"¿Olvidaste tu contraseña?", escribe su usuario, este código y su contraseña nueva.
Generar otro código anula el anterior.
"""
import hashlib, json, os, secrets, sqlite3, sys, time
from pathlib import Path

DATA = Path(os.environ.get('DATA_DIR', './data'))
db = sqlite3.connect(DATA / 'datos.db'); db.row_factory = sqlite3.Row
usuarios = db.execute('SELECT id, usuario, nombre, rol, activo FROM usuarios ORDER BY rol, usuario').fetchall()
if len(sys.argv) < 2:
    print('Usuarios:'); [print(f"  {u['usuario']:<20} {u['nombre']} ({'Administrador' if u['rol']=='admin' else 'Puerta'}{'' if u['activo'] else ', desactivado'})") for u in usuarios]
    print('\nUso: python recuperar.py <usuario>'); sys.exit(0)
u = next((x for x in usuarios if x['usuario'] == sys.argv[1].strip().lower()), None)
if not u: sys.exit('No existe el usuario ' + sys.argv[1])
if not u['activo']: sys.exit('Ese usuario está desactivado: actívalo primero desde otro administrador.')
letras = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
codigo = ''.join(secrets.choice(letras) for _ in range(8))
f = DATA / 'recuperar.json'
f.write_text(json.dumps({'uid': u['id'], 'hash': hashlib.sha256(codigo.encode()).hexdigest(), 'expira': time.time() + 1800}))
os.chmod(f, 0o600)
print(f"Código para {u['usuario']} ({u['nombre']}): {codigo[:4]}-{codigo[4:]}  · vale 30 minutos y una sola vez")
