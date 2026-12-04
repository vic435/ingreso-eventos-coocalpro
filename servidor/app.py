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

# ---------- asistencia virtual (página pública con palabra clave) ----------
BOGOTA = timezone(timedelta(hours=-5))
ALF_COD = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
def solo_digitos(v): return re.sub(r'\D', '', str(v or ''))
def clave_norm(v):
    import unicodedata
    v = unicodedata.normalize('NFD', str(v or '')).encode('ascii', 'ignore').decode()
    return re.sub(r'[^A-Z0-9]', '', v.upper())
def hora_local(v):
    try: return datetime.fromisoformat(v).replace(tzinfo=BOGOTA)
    except Exception: return None

def evento_virtual(eid):
    if not SEG.match(eid or ''): return None
    r = db.execute('SELECT data FROM docs WHERE path=?', ('eventos/' + eid,)).fetchone()
    if not r: return None
    e = json.loads(r['data'])
    return e if (e.get('virtual') or {}).get('on') else None

def ventana(e):
    v = e['virtual']; a, c = hora_local(v.get('abre')), hora_local(v.get('cierra')); n = datetime.now(BOGOTA)
    if a and n < a: return 'antes'
    if c and n > c: return 'despues'
    return 'abierta'

def en_base(doc):
    for r in db.execute("SELECT data FROM docs WHERE col='asociados' AND path!='asociados/lote-ejemplo'"):  # la de ejemplo es ficticia
        for it in json.loads(r['data']).get('items', []):
            k, *resto = str(it).split('|')
            if k == doc: return {'n': resto[0] if resto else '', 'est': resto[1] if len(resto) > 1 else ''}
    return None

def es_asociado(doc):
    a = en_base(doc)
    return bool(a) and not re.search(r'(inact|retir|exclu|suspend|cancel|bloq|fallec)', clave_norm(a['est']).lower())

def pila(nombre, doc):
    # igual que en la app: en la base el nombre viene con los apellidos primero
    w = str(nombre or '').split()
    if not w: return ''
    a = en_base(doc)
    if not a or clave_norm(a['n']) != clave_norm(nombre) or len(w) < 2: return w[0]
    t, pre = [], ''
    for x in w:
        if re.fullmatch(r'(de|del|la|las|los|y|san|da|van|von|mc)', x.lower()): pre += x + ' '; continue
        t.append(pre + x); pre = ''
    return t[2] if len(t) >= 3 else t[-1]

def total_evento(e, aso):
    va = e.get('valorAso')
    return int(float(va or 0) if aso and va not in ('', None) else float(e.get('valor') or 0))

@app.get('/api/asistencia/{eid}')
async def asistencia_info(eid: str):
    e = evento_virtual(eid)
    if not e: return err('not_found', 'Este enlace de asistencia no existe o ya no está activo.', 404)
    v = e['virtual']
    return {'nombre': e.get('nombre', ''), 'fecha': e.get('fecha', ''), 'hora': e.get('hora', ''), 'estado': ventana(e),
            'abre': v.get('abre', ''), 'cierra': v.get('cierra', ''), 'dos': bool(v.get('clave2')), 'nuevos': bool(v.get('nuevos')),
            'imagen': bool(e.get('imagen'))}

@app.post('/api/asistencia/{eid}')
async def asistencia_marcar(eid: str, request: Request):
    ip = request.client.host if request.client else '?'
    if bloqueado('asis' + ip): return err('denied', 'Demasiados intentos con la palabra equivocada. Espera 5 minutos.', 429)
    e = evento_virtual(eid)
    if not e: return err('not_found', 'Este enlace de asistencia no existe o ya no está activo.', 404)
    st = ventana(e)
    if st == 'antes': return err('denied', 'El registro de asistencia todavía no está abierto.', 403)
    if st == 'despues': return err('denied', 'El registro de asistencia ya se cerró.', 403)
    d, er = await leer_json(request)
    if er: return er
    v = e['virtual']; pal = clave_norm(d.get('palabra'))
    cual = 'inicio' if pal and pal == clave_norm(v.get('clave1')) else 'fin' if pal and v.get('clave2') and pal == clave_norm(v.get('clave2')) else None
    if not cual:
        # varias personas pueden compartir internet (misma IP): se bloquea a los 10 errores, no a los 5
        n = FALLOS.get('asis' + ip, (0, 0))[0] + 1
        FALLOS['asis' + ip] = (n, time.time() + 300 if n >= 10 else 0)
        return err('invalid_argument', 'La palabra clave no es correcta. Escríbela tal como la dijeron en la capacitación.', 400)
    FALLOS.pop('asis' + ip, None)
    doc = solo_digitos(d.get('documento'))
    if len(doc) < 4: return err('invalid_argument', 'Escribe tu número de cédula, solo números.', 400)
    hora = ahora(); p = None
    for r in db.execute("SELECT path, data FROM docs WHERE col='inscritos' AND json_extract(data,'$.eventoId')=?", (eid,)):
        x = json.loads(r['data'])
        if (x.get('docN') or solo_digitos(x.get('documento'))) == doc: p = (r['path'], x); break
    if not p:
        if not v.get('nuevos'):
            return err('not_found', 'No encontramos tu cédula entre los inscritos de esta capacitación. Revisa el número o escríbele a Coocalpro.', 404)
        nom = re.sub(r'\s+', ' ', str(d.get('nombre') or '')).strip()[:80]
        if not nom:
            return {'faltan': True, 'mensaje': 'No estás en la lista de inscritos. Completa tus datos para registrar tu asistencia.'}
        if not d.get('autoriza'): return err('invalid_argument', 'Falta la autorización de tratamiento de datos personales.', 400)
        aso = es_asociado(doc); t = total_evento(e, aso)
        usados = {json.loads(r['data']).get('codigo') for r in db.execute("SELECT data FROM docs WHERE col='inscritos' AND json_extract(data,'$.eventoId')=?", (eid,))}
        while True:
            cod = ''.join(secrets.choice(ALF_COD) for _ in range(6))
            if cod not in usados: break
        rec = {'eventoId': eid, 'codigo': cod, 'nombre': nom, 'documento': doc, 'docN': doc,
               'celular': str(d.get('celular') or '').strip()[:30], 'correo': str(d.get('correo') or '').strip()[:80],
               'extra': {}, 'acomp': [], 'asociado': aso,
               'pago': {'estado': 'pendiente', 'valor': t} if t > 0 else {'estado': 'no_aplica', 'valor': 0},
               'autoriza': {'fecha': hora, 'por': 'virtual', 'via': 'virtual'},
               'ingreso': {'hora': hora, 'por': 'virtual', 'acompIn': 0, 'punto': 'Virtual'},
               'virtual': {cual: hora}, 'origen': 'virtual', 'creado': hora, 'creadoPor': 'virtual'}
        registrar('inscritos/' + nuevo_id(), rec, 'virtual')
        return {'ok': True, 'nombre': nom.split(' ')[0], 'cual': cual, 'dos': bool(v.get('clave2')), 'completa': not v.get('clave2')}
    path, x = p
    vx = dict(x.get('virtual') or {})
    ya = cual in vx
    if not ya: vx[cual] = hora
    cambio = {'virtual': vx}
    if not x.get('ingreso'): cambio['ingreso'] = {'hora': hora, 'por': 'virtual', 'acompIn': 0, 'punto': 'Virtual'}
    if not ya or 'ingreso' in cambio: registrar(path, merge(x, cambio), 'virtual')
    dos = bool(v.get('clave2'))
    return {'ok': True, 'ya': ya, 'nombre': pila(x.get('nombre'), doc), 'cual': cual, 'dos': dos,
            'completa': (not dos) or ('inicio' in vx and 'fin' in vx)}

@app.get('/api/asistencia/{eid}/imagen')
async def asistencia_imagen(eid: str):
    e = evento_virtual(eid)
    m = re.match(r'^([A-Za-z0-9_-]{6,60})$', str((e or {}).get('imagen') or ''))
    f = ARCH / m.group(1) if m else None
    if not f or not f.exists(): return err('not_found', 'No existe.', 404)
    r = db.execute('SELECT tipo FROM archivos WHERE id=?', (m.group(1),)).fetchone()
    return FileResponse(f, media_type=r['tipo'] if r else 'image/jpeg', headers={'Cache-Control': 'public, max-age=3600'})

@app.get('/asistencia/{eid}')
async def asistencia_pagina(eid: str):
    return FileResponse(STATIC / 'asistencia.html', headers={'Cache-Control': 'no-cache'})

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
