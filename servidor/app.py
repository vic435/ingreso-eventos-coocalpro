"""Servidor de Ingreso a eventos · Coocalpro.

Guarda los documentos (eventos, inscritos, asociados) en SQLite, los archivos subidos
(comprobantes e imágenes) en disco, y avisa los cambios en tiempo real por SSE.
Cada persona entra con usuario y contraseña. Roles: admin (todo) y puerta (inscribir,
pagos e ingresos; no crea eventos ni carga la base de asociados).
"""
import asyncio, hashlib, hmac, json, os, re, secrets, sqlite3, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

DATA = Path(os.environ.get('DATA_DIR', './data')); DATA.mkdir(parents=True, exist_ok=True)
ARCH = DATA / 'archivos'; ARCH.mkdir(exist_ok=True)
STATIC = Path(__file__).parent / 'static'
COOKIE_SEGURA = os.environ.get('COOKIE_SEGURA', '1') == '1'
DIAS_SESION = 14
COLECCIONES = {'eventos', 'inscritos', 'asociados'}
ESCRIBE_PUERTA = {'inscritos'}           # lo que el rol "puerta" puede cambiar
SEG = re.compile(r'^[A-Za-z0-9_.~:@+-]{1,150}$')
TIPOS_ARCHIVO = re.compile(r'^(image/(jpeg|png|webp|gif|heic|heif)|application/pdf)$')

db = sqlite3.connect(DATA / 'datos.db', check_same_thread=False, isolation_level=None)
db.row_factory = sqlite3.Row
db.executescript('''
PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS docs(path TEXT PRIMARY KEY, col TEXT NOT NULL, data TEXT NOT NULL, actualizado TEXT, por TEXT);
CREATE INDEX IF NOT EXISTS docs_col ON docs(col);
CREATE TABLE IF NOT EXISTS cambios(seq INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, data TEXT, fecha TEXT, por TEXT);
CREATE TABLE IF NOT EXISTS usuarios(id TEXT PRIMARY KEY, usuario TEXT UNIQUE NOT NULL, nombre TEXT NOT NULL, hash TEXT NOT NULL,
  rol TEXT NOT NULL, activo INTEGER NOT NULL DEFAULT 1, creado TEXT);
CREATE TABLE IF NOT EXISTS sesiones(token TEXT PRIMARY KEY, uid TEXT NOT NULL, expira REAL NOT NULL);
CREATE TABLE IF NOT EXISTS archivos(id TEXT PRIMARY KEY, tipo TEXT, tam INTEGER, por TEXT, creado TEXT);
''')

def ahora(): return datetime.now(timezone.utc).isoformat()
def nuevo_id(n=20): return secrets.token_urlsafe(n)[:n].replace('-', 'x').replace('_', 'y')

# ---------- contraseñas ----------
def hash_clave(clave):
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(clave.encode(), salt=sal, n=2**14, r=8, p=1, dklen=32)
    return 'scrypt$' + sal.hex() + '$' + h.hex()
def clave_ok(clave, guardado):
    try:
        _, sal, h = guardado.split('$')
        x = hashlib.scrypt(clave.encode(), salt=bytes.fromhex(sal), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(x.hex(), h)
    except Exception:
        return False

# código de un solo uso para crear el primer administrador
COD_FILE = DATA / 'codigo-inicial.txt'
def hay_usuarios(): return db.execute('SELECT 1 FROM usuarios LIMIT 1').fetchone() is not None
if not hay_usuarios() and not COD_FILE.exists():
    COD_FILE.write_text(secrets.token_hex(4).upper())

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

@app.middleware('http')
async def cabeceras(request: Request, call_next):
    r = await call_next(request)
    r.headers['X-Content-Type-Options'] = 'nosniff'
    r.headers['X-Frame-Options'] = 'DENY'
    r.headers['Referrer-Policy'] = 'same-origin'
    if request.url.path.startswith('/api/'): r.headers['Cache-Control'] = 'no-store'
    return r

def err(code, msg, status): return JSONResponse({'code': code, 'message': msg}, status_code=status)

def usuario_de(request: Request):
    t = request.cookies.get('sesion')
    if not t: return None
    row = db.execute('SELECT u.* FROM sesiones s JOIN usuarios u ON u.id=s.uid WHERE s.token=? AND s.expira>? AND u.activo=1',
                     (hashlib.sha256(t.encode()).hexdigest(), time.time())).fetchone()
    return dict(row) if row else None

def publico(u): return {'id': u['id'], 'usuario': u['usuario'], 'nombre': u['nombre'], 'rol': u['rol']}

def abrir_sesion(resp: Response, uid):
    t = secrets.token_urlsafe(32)
    db.execute('INSERT INTO sesiones VALUES(?,?,?)', (hashlib.sha256(t.encode()).hexdigest(), uid, time.time() + DIAS_SESION * 86400))
    db.execute('DELETE FROM sesiones WHERE expira<?', (time.time(),))
    resp.set_cookie('sesion', t, max_age=DIAS_SESION * 86400, httponly=True, secure=COOKIE_SEGURA, samesite='lax', path='/')

# ---------- acceso ----------
FALLOS = {}
def bloqueado(clave_ip):
    n, hasta = FALLOS.get(clave_ip, (0, 0))
    return hasta > time.time()
def fallo(clave_ip):
    n, _ = FALLOS.get(clave_ip, (0, 0)); n += 1
    FALLOS[clave_ip] = (n, time.time() + 300 if n >= 5 else 0)

def valida_usuario(usuario): return bool(re.fullmatch(r'[a-z0-9._-]{3,40}', usuario or ''))

@app.get('/api/estado')
async def estado(): return {'configurado': hay_usuarios()}

@app.post('/api/configurar')
async def configurar(request: Request):
    if hay_usuarios(): return err('denied', 'La aplicación ya está configurada.', 403)
    b = await request.json()
    ip = request.client.host if request.client else '?'
    if bloqueado('cfg' + ip): return err('denied', 'Demasiados intentos. Espera 5 minutos.', 429)
    cod = COD_FILE.read_text().strip() if COD_FILE.exists() else ''
    if not cod or not hmac.compare_digest(str(b.get('codigo', '')).strip().upper(), cod):
        fallo('cfg' + ip); return err('denied', 'El código de activación no es correcto.', 403)
    usuario = str(b.get('usuario', '')).strip().lower(); nombre = str(b.get('nombre', '')).strip()[:80]; clave = str(b.get('clave', ''))
    if not valida_usuario(usuario) or not nombre or len(clave) < 8:
        return err('invalid_argument', 'Revisa los datos: usuario de 3 a 40 letras o números, nombre y contraseña de al menos 8 caracteres.', 400)
    uid = nuevo_id()
    db.execute('INSERT INTO usuarios VALUES(?,?,?,?,?,1,?)', (uid, usuario, nombre, hash_clave(clave), 'admin', ahora()))
    COD_FILE.unlink(missing_ok=True)
    resp = JSONResponse({'ok': True}); abrir_sesion(resp, uid); return resp

@app.post('/api/login')
async def login(request: Request):
    b = await request.json()
    usuario = str(b.get('usuario', '')).strip().lower(); clave = str(b.get('clave', ''))
    ip = request.client.host if request.client else '?'
    k = ip + '|' + usuario
    if bloqueado(k): return err('denied', 'Demasiados intentos fallidos. Espera 5 minutos.', 429)
    row = db.execute('SELECT * FROM usuarios WHERE usuario=? AND activo=1', (usuario,)).fetchone()
    if not row or not clave_ok(clave, row['hash']):
        fallo(k); return err('denied', 'Usuario o contraseña incorrectos.', 401)
    FALLOS.pop(k, None)
    resp = JSONResponse(publico(dict(row))); abrir_sesion(resp, row['id']); return resp

@app.post('/api/salir')
async def salir(request: Request):
    t = request.cookies.get('sesion')
    if t: db.execute('DELETE FROM sesiones WHERE token=?', (hashlib.sha256(t.encode()).hexdigest(),))
    resp = JSONResponse({'ok': True}); resp.delete_cookie('sesion', path='/'); return resp

# Recuperar contraseña con un código de un solo uso que genera recuperar.py en el servidor.
REC_FILE = DATA / 'recuperar.json'

@app.post('/api/recuperar')
async def recuperar(request: Request):
    b = await request.json()
    ip = request.client.host if request.client else '?'
    if bloqueado('rec' + ip): return err('denied', 'Demasiados intentos. Espera 5 minutos.', 429)
    usuario = str(b.get('usuario', '')).strip().lower()
    codigo = re.sub(r'[^A-Z0-9]', '', str(b.get('codigo', '')).upper())
    nueva = str(b.get('nueva', ''))
    try: r = json.loads(REC_FILE.read_text())
    except Exception: r = None
    row = db.execute('SELECT * FROM usuarios WHERE usuario=? AND activo=1', (usuario,)).fetchone()
    if (not r or r.get('expira', 0) < time.time() or not row or row['id'] != r.get('uid')
            or not hmac.compare_digest(hashlib.sha256(codigo.encode()).hexdigest(), str(r.get('hash', '')))):
        fallo('rec' + ip); return err('denied', 'El usuario o el código de recuperación no son correctos, o el código ya venció.', 403)
    if len(nueva) < 8: return err('invalid_argument', 'La contraseña nueva debe tener al menos 8 caracteres.', 400)
    db.execute('UPDATE usuarios SET hash=? WHERE id=?', (hash_clave(nueva), row['id']))
    db.execute('DELETE FROM sesiones WHERE uid=?', (row['id'],))
    REC_FILE.unlink(missing_ok=True); FALLOS.pop('rec' + ip, None)
    resp = JSONResponse(publico(dict(row))); abrir_sesion(resp, row['id']); return resp

@app.get('/api/yo')
async def yo(request: Request):
    u = usuario_de(request)
    return publico(u) if u else err('unauthenticated', 'Inicia sesión.', 401)

@app.post('/api/clave')
async def cambiar_clave(request: Request):
    u = usuario_de(request)
    if not u: return err('unauthenticated', 'Inicia sesión.', 401)
    b = await request.json()
    if not clave_ok(str(b.get('actual', '')), u['hash']): return err('denied', 'La contraseña actual no es correcta.', 403)
    nueva = str(b.get('nueva', ''))
    if len(nueva) < 8: return err('invalid_argument', 'La contraseña nueva debe tener al menos 8 caracteres.', 400)
    db.execute('UPDATE usuarios SET hash=? WHERE id=?', (hash_clave(nueva), u['id']))
    return {'ok': True}

# ---------- usuarios (solo administradores) ----------
@app.get('/api/usuarios')
async def lista_usuarios(request: Request):
    u = usuario_de(request)
    if not u: return err('unauthenticated', 'Inicia sesión.', 401)
    if u['rol'] != 'admin': return err('not_granted', 'Solo un administrador puede ver los usuarios.', 403)
    return [{**publico(dict(r)), 'activo': bool(r['activo']), 'creado': r['creado']} for r in db.execute('SELECT * FROM usuarios ORDER BY nombre')]

@app.post('/api/usuarios')
async def crear_usuario(request: Request):
    u = usuario_de(request)
    if not u or u['rol'] != 'admin': return err('not_granted', 'Solo un administrador puede crear usuarios.', 403)
    b = await request.json()
    usuario = str(b.get('usuario', '')).strip().lower(); nombre = str(b.get('nombre', '')).strip()[:80]
    clave = str(b.get('clave', '')); rol = 'admin' if b.get('rol') == 'admin' else 'puerta'
    if not valida_usuario(usuario): return err('invalid_argument', 'El usuario debe tener de 3 a 40 letras minúsculas, números, punto o guion.', 400)
    if not nombre or len(clave) < 8: return err('invalid_argument', 'Falta el nombre o la contraseña tiene menos de 8 caracteres.', 400)
    if db.execute('SELECT 1 FROM usuarios WHERE usuario=?', (usuario,)).fetchone(): return err('invalid_argument', 'Ese usuario ya existe.', 400)
    db.execute('INSERT INTO usuarios VALUES(?,?,?,?,?,1,?)', (nuevo_id(), usuario, nombre, hash_clave(clave), rol, ahora()))
    return {'ok': True}

@app.patch('/api/usuarios/{uid}')
async def editar_usuario(uid: str, request: Request):
    u = usuario_de(request)
    if not u or u['rol'] != 'admin': return err('not_granted', 'Solo un administrador puede cambiar usuarios.', 403)
    r = db.execute('SELECT * FROM usuarios WHERE id=?', (uid,)).fetchone()
    if not r: return err('invalid_argument', 'Ese usuario no existe.', 404)
    b = await request.json()
    rol = r['rol'] if 'rol' not in b else ('admin' if b['rol'] == 'admin' else 'puerta')
    activo = r['activo'] if 'activo' not in b else (1 if b['activo'] else 0)
    if r['rol'] == 'admin' and (rol != 'admin' or not activo):
        n = db.execute("SELECT COUNT(*) FROM usuarios WHERE rol='admin' AND activo=1").fetchone()[0]
        if n <= 1: return err('invalid_argument', 'Debe quedar al menos un administrador activo.', 400)
    nombre = str(b.get('nombre', r['nombre'])).strip()[:80] or r['nombre']
    db.execute('UPDATE usuarios SET nombre=?, rol=?, activo=? WHERE id=?', (nombre, rol, activo, uid))
    if 'clave' in b:
        if len(str(b['clave'])) < 8: return err('invalid_argument', 'La contraseña debe tener al menos 8 caracteres.', 400)
        db.execute('UPDATE usuarios SET hash=? WHERE id=?', (hash_clave(str(b['clave'])), uid))
    if not activo or 'clave' in b: db.execute('DELETE FROM sesiones WHERE uid=?', (uid,))
    return {'ok': True}

@app.get('/api/perfiles')
async def perfiles(request: Request, ids: str = ''):
    if not usuario_de(request): return err('unauthenticated', 'Inicia sesión.', 401)
    l = [i for i in ids.split(',') if i][:200]
    if not l: return {}
    rows = db.execute(f'SELECT id, nombre FROM usuarios WHERE id IN ({",".join("?" * len(l))})', l).fetchall()
    return {r['id']: {'name': r['nombre']} for r in rows}

# ---------- documentos ----------
OYENTES: set = set()

# ---------- quién está en línea ----------
# Una entrada por pestaña/equipo conectado al flujo de cambios. Solo en memoria:
# al reiniciar el servidor todos se reconectan solos y vuelven a aparecer.
EN_LINEA: dict = {}
PANTALLAS = {'eventos', 'inscribir', 'pagos', 'puerta', 'asistencia', 'personas'}
CID = re.compile(r'^[A-Za-z0-9]{8,40}$')

def equipo(ua):
    ua = (ua or '').lower()
    if 'ipad' in ua or 'tablet' in ua: return 'Tableta'
    if 'mobile' in ua or 'android' in ua or 'iphone' in ua: return 'Celular'
    return 'Computador'

def poner_lugar(c, pantalla, evento):
    if pantalla in PANTALLAS: c['pantalla'] = pantalla
    if evento == '' or (isinstance(evento, str) and SEG.match(evento)): c['evento'] = evento

@app.post('/api/presencia')
async def presencia(request: Request):
    u = usuario_de(request)
    if not u: return err('unauthenticated', 'Inicia sesión.', 401)
    d, e = await leer_json(request)
    if e: return e
    c = EN_LINEA.get(str(d.get('cid', '')))
    if c and c['uid'] == u['id']:
        poner_lugar(c, d.get('pantalla'), d.get('evento'))
        c['visto'] = ahora()
    return {'ok': True}

@app.get('/api/enlinea')
async def en_linea(request: Request):
    u = usuario_de(request)
    if not u: return err('unauthenticated', 'Inicia sesión.', 401)
    if u['rol'] != 'admin': return err('not_granted', 'Solo un administrador puede ver esto.', 403)
    ids = list({c['uid'] for c in EN_LINEA.values()})
    nom = {}
    if ids:
        for r in db.execute(f'SELECT id, nombre, usuario, rol FROM usuarios WHERE id IN ({",".join("?" * len(ids))})', ids):
            nom[r['id']] = dict(r)
    return [{'uid': c['uid'], 'nombre': nom.get(c['uid'], {}).get('nombre', '?'), 'usuario': nom.get(c['uid'], {}).get('usuario', ''),
             'rol': nom.get(c['uid'], {}).get('rol', ''), 'equipo': c['equipo'], 'pantalla': c.get('pantalla', ''),
             'evento': c.get('evento', ''), 'desde': c['desde'], 'accion': c.get('accion', '')}
            for c in sorted(EN_LINEA.values(), key=lambda c: c['desde'])]

def ruta_valida(path):
    p = path.split('/')
    return len(p) == 2 and p[0] in COLECCIONES and SEG.match(p[1]) is not None

def merge(a, b):
    o = dict(a)
    for k, v in b.items():
        o[k] = merge(o[k], v) if isinstance(v, dict) and isinstance(o.get(k), dict) else v
    return o

def registrar(path, data, uid):
    txt = None if data is None else json.dumps(data, ensure_ascii=False)
    f = ahora()
    if data is None: db.execute('DELETE FROM docs WHERE path=?', (path,))
    else: db.execute('INSERT INTO docs VALUES(?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET data=excluded.data, actualizado=excluded.actualizado, por=excluded.por',
                     (path, path.split('/')[0], txt, f, uid))
    seq = db.execute('INSERT INTO cambios(path,data,fecha,por) VALUES(?,?,?,?)', (path, txt, f, uid)).lastrowid
    if seq % 500 == 0: db.execute('DELETE FROM cambios WHERE seq < ?', (seq - 20000,))
    for c in EN_LINEA.values():
        if c['uid'] == uid: c['accion'] = f
    msg = json.dumps({'seq': seq, 'path': path, 'data': data}, ensure_ascii=False)
    for q in list(OYENTES): q.put_nowait(msg)
    return seq

def permiso(u, path):
    if not u: return err('unauthenticated', 'Inicia sesión.', 401)
    if not ruta_valida(path): return err('invalid_argument', 'Ruta no válida.', 400)
    if u['rol'] != 'admin' and path.split('/')[0] not in ESCRIBE_PUERTA:
        return err('not_granted', 'Tu usuario no tiene permiso para esto: pídeselo a un administrador.', 403)
    return None

@app.get('/api/todo')
async def todo(request: Request):
    if not usuario_de(request): return err('unauthenticated', 'Inicia sesión.', 401)
    seq = db.execute('SELECT COALESCE(MAX(seq),0) FROM cambios').fetchone()[0]
    return {'seq': seq, 'docs': {r['path']: json.loads(r['data']) for r in db.execute('SELECT path, data FROM docs')}}

async def leer_json(request):
    b = await request.body()
    if len(b) > 1_000_000: return None, err('invalid_argument', 'El registro es demasiado grande.', 413)
    try:
        d = json.loads(b)
        if not isinstance(d, dict): raise ValueError
        return d, None
    except Exception:
        return None, err('invalid_argument', 'Datos no válidos.', 400)

@app.put('/api/doc/{path:path}')
async def poner(path: str, request: Request):
    u = usuario_de(request); e = permiso(u, path)
    if e: return e
    d, e = await leer_json(request)
    if e: return e
    return {'seq': registrar(path, d, u['id'])}

@app.patch('/api/doc/{path:path}')
async def actualizar(path: str, request: Request):
    u = usuario_de(request); e = permiso(u, path)
    if e: return e
    d, e = await leer_json(request)
    if e: return e
    r = db.execute('SELECT data FROM docs WHERE path=?', (path,)).fetchone()
    if not r: return err('invalid_argument', 'El registro no existe.', 404)
    return {'seq': registrar(path, merge(json.loads(r['data']), d), u['id'])}

@app.delete('/api/doc/{path:path}')
async def borrar(path: str, request: Request):
    u = usuario_de(request); e = permiso(u, path)
    if e: return e
    return {'seq': registrar(path, None, u['id'])}

@app.get('/api/cambios')
async def cambios(request: Request, desde: int = 0, cid: str = '', pantalla: str = '', evento: str = ''):
    u = usuario_de(request)
    if not u: return err('unauthenticated', 'Inicia sesión.', 401)
    q: asyncio.Queue = asyncio.Queue()
    OYENTES.add(q)
    clave = cid if CID.match(cid) else nuevo_id()
    if clave in EN_LINEA and EN_LINEA[clave]['uid'] != u['id']: clave = nuevo_id()
    yo = {'uid': u['id'], 'equipo': equipo(request.headers.get('user-agent')), 'desde': EN_LINEA.get(clave, {}).get('desde') or ahora(),
          'visto': ahora(), 'accion': EN_LINEA.get(clave, {}).get('accion', ''), 'q': q}
    poner_lugar(yo, pantalla, evento)
    EN_LINEA[clave] = yo
    async def flujo():
        try:
            minimo = db.execute('SELECT COALESCE(MIN(seq),0) FROM cambios').fetchone()[0]
            if desde and minimo and desde < minimo - 1:
                yield 'data: {"reset": true}\n\n'
            else:
                for r in db.execute('SELECT seq, path, data FROM cambios WHERE seq>? ORDER BY seq', (desde,)):
                    yield 'data: ' + json.dumps({'seq': r['seq'], 'path': r['path'], 'data': None if r['data'] is None else json.loads(r['data'])}, ensure_ascii=False) + '\n\n'
            while True:
                if await request.is_disconnected(): break
                try:
                    m = await asyncio.wait_for(q.get(), timeout=20)
                    yield 'data: ' + m + '\n\n'
                except asyncio.TimeoutError:
                    yield ': sigue\n\n'
        finally:
            OYENTES.discard(q)
            if EN_LINEA.get(clave, {}).get('q') is q: EN_LINEA.pop(clave, None)
    return StreamingResponse(flujo(), media_type='text/event-stream', headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

# ---------- archivos (comprobantes e imágenes) ----------
@app.post('/api/archivos')
async def subir(request: Request):
    u = usuario_de(request)
    if not u: return err('unauthenticated', 'Inicia sesión.', 401)
    tipo = (request.headers.get('content-type') or '').split(';')[0].strip().lower()
    if not TIPOS_ARCHIVO.match(tipo): return err('unsupported_type', 'Sube una foto o un PDF.', 415)
    b = await request.body()
    if len(b) > 20 * 1024 * 1024: return err('too_large', 'El archivo es muy pesado (máximo 20 MB).', 413)
    if not b: return err('invalid_argument', 'El archivo está vacío.', 400)
    fid = nuevo_id(32)
    (ARCH / fid).write_bytes(b)
    db.execute('INSERT INTO archivos VALUES(?,?,?,?,?)', (fid, tipo, len(b), u['id'], ahora()))
    return {'id': fid, 'url': '/_blob/' + fid, 'sizeBytes': len(b), 'contentType': tipo}

@app.get('/_blob/{fid}')
async def archivo(fid: str, request: Request):
    if not usuario_de(request): return err('unauthenticated', 'Inicia sesión.', 401)
    if not re.fullmatch(r'[A-Za-z0-9]{8,64}', fid): return err('invalid_argument', 'No válido.', 400)
    r = db.execute('SELECT tipo FROM archivos WHERE id=?', (fid,)).fetchone()
    f = ARCH / fid
    if not r or not f.exists(): return err('invalid_argument', 'No se encontró el archivo.', 404)
    return FileResponse(f, media_type=r['tipo'], headers={'Cache-Control': 'private, max-age=86400', 'Content-Disposition': 'inline'})

# ---------- página ----------
@app.get('/salud')
async def salud(): return {'ok': True}

@app.get('/')
async def inicio(): return FileResponse(STATIC / 'index.html', headers={'Cache-Control': 'no-cache'})

@app.get('/{nombre}')
async def estatico(nombre: str):
    if nombre in {'logo.png', 'logo-blanco.png', 'simbolo.png', 'icono.png', 'manifest.json'} and (STATIC / nombre).exists():
        return FileResponse(STATIC / nombre, headers={'Cache-Control': 'public, max-age=86400'})
    return err('not_found', 'No existe.', 404)
