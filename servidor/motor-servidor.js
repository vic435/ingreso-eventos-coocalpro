/* Motor del servidor: la app guarda en el servidor de Coocalpro, con usuario y contraseña,
   y recibe los cambios de los demás equipos al instante. */
(function(){
const clone=o=>o==null?o:JSON.parse(JSON.stringify(o));
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function merge(a,b){const o={...a};for(const k in b){const v=b[k];o[k]=v&&typeof v==='object'&&!Array.isArray(v)&&o[k]&&typeof o[k]==='object'&&!Array.isArray(o[k])?merge(o[k],v):v}return o}
let YO=null;const store=new Map(),subs=new Set();let seq=0,es=null,listo=null;

/* ---------- red ---------- */
async function api(metodo,url,cuerpo,tipo){let r;
  try{r=await fetch(url,{method:metodo,credentials:'same-origin',headers:cuerpo===undefined?{}:{'Content-Type':tipo||'application/json'},body:cuerpo===undefined?undefined:(tipo?cuerpo:JSON.stringify(cuerpo))})}
  catch{throw{code:'unavailable',message:'Sin conexión con el servidor'}}
  let d=null;try{d=await r.json()}catch{}
  if(r.status===401&&!/\/api\/(login|configurar|yo|estado)/.test(url)){pedirLogin();throw{code:'unavailable',message:'La sesión se cerró'}}
  if(!r.ok)throw{code:(d&&d.code)||(r.status>=500?'unavailable':'invalid_argument'),message:(d&&d.message)||'Error '+r.status};
  return d}

/* ---------- pantalla de acceso ---------- */
const css=document.createElement('style');css.textContent=`
#srvLogin{position:fixed;inset:0;z-index:9999;background:#0b1324;display:grid;place-items:center;padding:16px;font-family:Ubuntu,system-ui,sans-serif}
#srvLogin form{background:#fff;color:#1d2b3a;border-radius:12px;padding:28px 24px;width:min(400px,100%);display:grid;gap:14px;box-shadow:0 10px 40px #0006}
#srvLogin img{height:64px;justify-self:center}#srvLogin h1{margin:0;font-size:22px;text-align:center;color:#044593}
#srvLogin label{display:grid;gap:6px;font-weight:500;font-size:15px}#srvLogin input{font:inherit;padding:11px 12px;border:1px solid #b8c4d3;border-radius:8px;background:#fff;color:#1d2b3a;width:100%;box-sizing:border-box}
#srvLogin button{font:inherit;font-weight:700;padding:12px;border:0;border-radius:8px;background:#044593;color:#fff;cursor:pointer}#srvLogin button:disabled{opacity:.6}
#srvLogin .e{color:#b3261e;font-size:14px;min-height:1em;margin:0}#srvLogin small{color:#536b85;text-align:center}
#srvBox{position:fixed;inset:0;z-index:9000;background:#0009;display:grid;place-items:center;padding:10px}
#srvBox>div{background:var(--panel,#fff);color:var(--ink,#1d2b3a);border:1px solid var(--line,#ccd);border-radius:12px;padding:22px 18px;width:min(720px,100%);max-height:92vh;overflow:auto;display:grid;gap:12px;position:relative}
#srvBox h2{margin:0}.uIt{display:grid;gap:8px;padding:10px 0;border-bottom:1px solid var(--line,#ddd)}.uIt select{font:inherit;padding:7px;border-radius:6px;max-width:100%}#srvBox table{width:100%;border-collapse:collapse;font-size:15px}#srvBox td,#srvBox th{padding:8px 6px;border-bottom:1px solid var(--line,#ddd);text-align:left;vertical-align:middle}
#srvBox .x{position:absolute;top:8px;right:10px;font-size:26px;background:none;border:0;color:inherit;cursor:pointer}
#srvBox form{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));align-items:end}#srvBox .e{color:#c62828;margin:0;font-size:14px}
.srvYo{font-size:13px;color:#cfdcef;white-space:nowrap}
body.rol-puerta #nuevoEv,body.rol-puerta #ejBtn,body.rol-puerta #bkBtn,body.rol-puerta #evList [data-ed],body.rol-puerta #evList [data-dup],body.rol-puerta #evList [data-del],body.rol-puerta #evList [data-ejdel],
body.rol-puerta #asoPanel label.btn,body.rol-puerta #asoDel,body.rol-puerta [data-x],body.rol-puerta #perX{display:none!important}`;
document.head.appendChild(css);

let resolverLogin=null;
function pantallaLogin(modo,error){let el=document.getElementById('srvLogin');if(!el){el=document.createElement('div');el.id='srvLogin';document.body.appendChild(el)}
  el.innerHTML=modo==='config'?`<form><img src="logo.png" alt="Coocalpro"><h1>Configurar Ingreso a eventos</h1>
    <small>Es la primera vez que se abre. Crea el usuario administrador con el código de activación.</small>
    <label>Código de activación<input name=codigo required autocomplete=off autocapitalize=characters></label>
    <label>Tu nombre<input name=nombre required autocomplete=name></label>
    <label>Usuario (sin espacios)<input name=usuario required autocapitalize=none autocomplete=username placeholder="ej. maria.gomez"></label>
    <label>Contraseña (mínimo 8 caracteres)<input name=clave type=password required minlength=8 autocomplete=new-password></label>
    <p class=e>${esc(error||'')}</p><button>Crear administrador y entrar</button></form>`
  :`<form><img src="logo.png" alt="Coocalpro"><h1>Ingreso a eventos</h1>
    <label>Usuario<input name=usuario required autocapitalize=none autocomplete=username></label>
    <label>Contraseña<input name=clave type=password required autocomplete=current-password></label>
    <p class=e>${esc(error||'')}</p><button>Entrar</button><small>Si no tienes usuario, pídelo al administrador de la app.</small></form>`;
  const f=el.querySelector('form');f.elements[0].focus();
  f.onsubmit=async x=>{x.preventDefault();const b=f.querySelector('button');b.disabled=true;const v=n=>f.elements[n]?.value.trim()||'';
    try{if(modo==='config')await api('POST','/api/configurar',{codigo:v('codigo'),nombre:v('nombre'),usuario:v('usuario').toLowerCase(),clave:f.elements.clave.value});
      else await api('POST','/api/login',{usuario:v('usuario').toLowerCase(),clave:f.elements.clave.value});
      YO=await api('GET','/api/yo');el.remove();despuesLogin()}
    catch(e){b.disabled=false;f.querySelector('.e').textContent=e.message||'No se pudo entrar.'}}}
function pedirLogin(){if(document.getElementById('srvLogin'))return;if(es){es.close();es=null}pantallaLogin('login','Tu sesión terminó. Vuelve a entrar.')}
async function asegurarSesion(){try{YO=await api('GET','/api/yo');return}catch{}
  let est={configurado:true};try{est=await api('GET','/api/estado')}catch{}
  await new Promise(r=>{resolverLogin=r;pantallaLogin(est.configurado?'login':'config')})}
function despuesLogin(){document.body.classList.toggle('rol-puerta',YO.rol!=='admin');ponerMenu();if(resolverLogin){const r=resolverLogin;resolverLogin=null;r()}else{cargarTodo().then(conectar).catch(()=>{})}}

/* ---------- menú del usuario ---------- */
function ponerMenu(){let m=document.getElementById('srvYo');const brand=document.querySelector('.brand');if(!brand)return;
  if(!m){m=document.createElement('button');m.id='srvYo';m.type='button';m.className='chip';const ay=document.getElementById('ayudaBtn');brand.insertBefore(m,ay)}
  m.textContent=YO.nombre.split(' ')[0]+(YO.rol==='admin'?' · Admin':'');m.onclick=menu}
function caja(html){cerrarCaja();const d=document.createElement('div');d.id='srvBox';d.innerHTML=`<div role=dialog aria-modal=true><button class=x type=button aria-label=Cerrar>×</button>${html}</div>`;document.body.appendChild(d);
  d.addEventListener('click',e=>{if(e.target===d||e.target.classList.contains('x'))cerrarCaja()});return d.firstElementChild}
function cerrarCaja(){document.getElementById('srvBox')?.remove()}
function menu(){const b=caja(`<h2>${esc(YO.nombre)}</h2><p class=muted style="margin:0">Usuario <b>${esc(YO.usuario)}</b> · ${YO.rol==='admin'?'Administrador':'Puerta e inscripción'}</p>
  <div class=row>${YO.rol==='admin'?'<button class="btn pri" id=mUs type=button>Usuarios del equipo</button>':''}<button class=btn id=mCl type=button>Cambiar mi contraseña</button><button class="btn ghost" id=mSa type=button>Cerrar sesión</button></div>`);
  b.querySelector('#mSa').onclick=async()=>{try{await api('POST','/api/salir')}catch{}location.reload()};
  b.querySelector('#mCl').onclick=()=>{const c=caja(`<h2>Cambiar mi contraseña</h2><form><label>Contraseña actual<input name=a type=password required autocomplete=current-password></label><label>Nueva (mínimo 8)<input name=n type=password required minlength=8 autocomplete=new-password></label><button class="btn pri">Guardar</button></form><p class=e></p>`);
    c.querySelector('form').onsubmit=async x=>{x.preventDefault();const f=x.target;try{await api('POST','/api/clave',{actual:f.elements.a.value,nueva:f.elements.n.value});c.innerHTML='<h2>Listo</h2><p>Tu contraseña cambió.</p>'}catch(e){c.querySelector('.e').textContent=e.message}}};
  const u=b.querySelector('#mUs');if(u)u.onclick=usuarios}
async function usuarios(){const b=caja('<h2>Usuarios del equipo</h2><p class=muted>Cargando…</p>');let l=[];try{l=await api('GET','/api/usuarios')}catch(e){b.querySelector('p').textContent=e.message;return}
  b.innerHTML=`<button class=x type=button aria-label=Cerrar>×</button><h2>Usuarios del equipo</h2>
  <p class=muted style="margin:0;font-size:14px"><b>Administrador</b>: todo. <b>Puerta e inscripción</b>: inscribe, verifica pagos, registra ingresos y entregas; no crea ni cambia eventos, no carga la base de asociados ni descarga Excel.</p>
  <div class=uLista>${l.map(x=>`<div class=uIt data-id="${esc(x.id)}"><div><b>${esc(x.nombre)}</b> ${x.activo?'<span class="tag ok">Activo</span>':'<span class="tag bad">Desactivado</span>'}<br><small class=muted>Usuario: ${esc(x.usuario)}</small></div>
    <div class=row style="gap:6px"><select data-k=rol aria-label="Rol de ${esc(x.nombre)}"><option value=puerta ${x.rol!=='admin'?'selected':''}>Puerta e inscripción</option><option value=admin ${x.rol==='admin'?'selected':''}>Administrador</option></select>
    <button class="btn sm" data-k=clave type=button>Nueva contraseña</button><button class="btn sm ghost" data-k=activo type=button>${x.activo?'Desactivar':'Activar'}</button></div></div>`).join('')}</div>
  <h3 style="margin:6px 0 0">Agregar usuario</h3>
  <form><label>Nombre<input name=nombre required></label><label>Usuario<input name=usuario required autocapitalize=none placeholder="ej. puerta1"></label><label>Contraseña (mín. 8)<input name=clave type=password required minlength=8 autocomplete=new-password></label>
  <label>Rol<select name=rol><option value=puerta>Puerta e inscripción</option><option value=admin>Administrador</option></select></label><button class="btn pri">Agregar</button></form><p class=e></p>`;
  const e=b.querySelector('.e');
  b.querySelector('form').onsubmit=async x=>{x.preventDefault();const f=x.target;try{await api('POST','/api/usuarios',{nombre:f.elements.nombre.value.trim(),usuario:f.elements.usuario.value.trim().toLowerCase(),clave:f.elements.clave.value,rol:f.elements.rol.value});usuarios()}catch(er){e.textContent=er.message}};
  b.querySelector('.uLista').addEventListener('change',async x=>{if(x.target.dataset.k!=='rol')return;const id=x.target.closest('.uIt').dataset.id;try{await api('PATCH','/api/usuarios/'+id,{rol:x.target.value});e.textContent='Rol actualizado.'}catch(er){e.textContent=er.message;usuarios()}});
  b.querySelector('.uLista').addEventListener('click',async x=>{const k=x.target.dataset.k;if(!k||x.target.tagName!=='BUTTON')return;const tr=x.target.closest('.uIt'),id=tr.dataset.id,it=l.find(i=>i.id===id);
    try{if(k==='activo'){await api('PATCH','/api/usuarios/'+id,{activo:!it.activo});usuarios()}
      if(k==='clave'){const n=prompt('Nueva contraseña para '+it.nombre+' (mínimo 8 caracteres):');if(!n)return;await api('PATCH','/api/usuarios/'+id,{clave:n});e.textContent='Contraseña cambiada. Su sesión se cerró: debe entrar con la nueva.'}}catch(er){e.textContent=er.message}})}

/* ---------- datos en tiempo real ---------- */
function avisar(){setTimeout(()=>subs.forEach(f=>{try{f()}catch(e){console.error(e)}}),0)}
async function cargarTodo(){const d=await api('GET','/api/todo');store.clear();for(const[p,v]of Object.entries(d.docs))store.set(p,v);seq=d.seq;avisar()}
function conectar(){if(es)es.close();es=new EventSource('/api/cambios?desde='+seq);
  es.onmessage=ev=>{let m;try{m=JSON.parse(ev.data)}catch{return}if(m.reset){cargarTodo().then(conectar).catch(()=>{});return}
    if(m.seq<=seq)return;seq=m.seq;if(m.data==null)store.delete(m.path);else store.set(m.path,m.data);avisar()};
  es.onerror=()=>{es.close();es=null;setTimeout(async()=>{if(es||document.getElementById('srvLogin'))return;try{await api('GET','/api/yo');conectar()}catch{setTimeout(conectar,5000)}},3000)}}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!es&&YO)conectar()});
const nuevoId=()=>{const a='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';let s='';for(const b of crypto.getRandomValues(new Uint8Array(20)))s+=a[b%62];return s};
function snap(path){const d=store.get(path);return{id:path.split('/').pop(),exists:d!==undefined,data:()=>clone(d),metadata:{fromCache:false,hasPendingWrites:false}}}
const enc=p=>p.split('/').map(encodeURIComponent).join('/');
function docRef(path){return{id:path.split('/').pop(),path,
  get:async()=>snap(path),
  set:async d=>{await api('PUT','/api/doc/'+enc(path),d);store.set(path,clone(d));avisar()},
  update:async d=>{if(!store.has(path))throw{code:'invalid_argument',message:'El registro no existe'};await api('PATCH','/api/doc/'+enc(path),d);store.set(path,merge(store.get(path),clone(d)));avisar()},
  delete:async()=>{await api('DELETE','/api/doc/'+enc(path));store.delete(path);avisar()},
  onSnapshot(f){const g=()=>f(snap(path));subs.add(g);setTimeout(g,0);return()=>subs.delete(g)}}}
function query(col,filtros=[],lim=0){
  const correr=()=>{const n=col.split('/').length+1;let docs=[...store.keys()].filter(k=>k.startsWith(col+'/')&&k.split('/').length===n).map(snap).filter(s=>{const d=s.data();return filtros.every(([f,op,v])=>op==='=='?d[f]===v:true)});if(lim)docs=docs.slice(0,lim);return{docs,size:docs.length,empty:!docs.length,metadata:{fromCache:false}}};
  return{path:col,where:(f,op,v)=>query(col,[...filtros,[f,op,v]],lim),limit:l=>query(col,filtros,l),orderBy:()=>query(col,filtros,lim),
    get:async()=>correr(),onSnapshot(f){const g=()=>f(correr());subs.add(g);setTimeout(g,0);return()=>subs.delete(g)},
    doc:id=>docRef(col+'/'+(id||nuevoId())),add:async d=>{const r=docRef(col+'/'+nuevoId());await r.set(d);return r}}}
const db={doc:docRef,collection:c=>query(c)};
const user={id:async()=>YO.id,can:async()=>true,isOwner:async()=>YO.rol==='admin',
  profiles:async ids=>{try{return await api('GET','/api/perfiles?ids='+encodeURIComponent(ids.join(',')))}catch{return{}}}};
const downloads={save:async({filename,data})=>{const b=data instanceof Blob?data:new Blob([data],{type:/\.json$/.test(filename)?'application/json':/\.csv$/.test(filename)?'text/csv;charset=utf-8':'application/octet-stream'});
  const u=URL.createObjectURL(b),a=document.createElement('a');a.href=u;a.download=filename;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),60000);return{status:'saved'}}};
const assets={upload:async(blob,o)=>api('POST','/api/archivos',blob,(o&&o.type)||blob.type||'application/octet-stream')};
const iniciar=()=>listo||(listo=(async()=>{await asegurarSesion();document.body.classList.toggle('rol-puerta',YO.rol!=='admin');ponerMenu();await cargarTodo();conectar()})());
window.claude={use:async n=>{await iniciar();return({db,user,downloads,assets})[n]||null}};
})();
