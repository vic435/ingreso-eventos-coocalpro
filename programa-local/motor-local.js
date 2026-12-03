/* Motor local: guarda todo en este computador (IndexedDB del navegador). */
(function(){
const DBN='coocalpro-ingreso-eventos';
const clone=o=>o==null?o:JSON.parse(JSON.stringify(o));
function merge(a,b){const o={...a};for(const k in b){const v=b[k];o[k]=v&&typeof v==='object'&&!Array.isArray(v)&&o[k]&&typeof o[k]==='object'&&!Array.isArray(o[k])?merge(o[k],v):v}return o}
function abrir(){return new Promise((ok,ko)=>{const r=indexedDB.open(DBN,1);r.onupgradeneeded=()=>{const d=r.result;d.createObjectStore('docs');d.createObjectStore('archivos')};r.onsuccess=()=>ok(r.result);r.onerror=()=>ko(r.error)})}
let idb=null;const store=new Map();const subs=new Set();
const canal='BroadcastChannel' in window?new BroadcastChannel(DBN):null;
function tx(st,modo,fn){return new Promise((ok,ko)=>{const t=idb.transaction(st,modo);const o=t.objectStore(st);const r=fn(o);t.oncomplete=()=>ok(r&&r.result);t.onerror=()=>ko(t.error);t.onabort=()=>ko(t.error||{code:'quota_exceeded'})})}
function cargarTodo(){return new Promise((ok,ko)=>{const t=idb.transaction('docs','readonly');const r=t.objectStore('docs').openCursor();store.clear();r.onsuccess=()=>{const c=r.result;if(c){store.set(c.key,c.value);c.continue()}else ok()};r.onerror=()=>ko(r.error)})}
function avisar(){setTimeout(()=>subs.forEach(f=>{try{f()}catch(e){console.error(e)}}),0)}
async function guardar(path,data){if(data===undefined){store.delete(path);await tx('docs','readwrite',o=>o.delete(path))}else{store.set(path,clone(data));await tx('docs','readwrite',o=>o.put(clone(data),path))}
  canal&&canal.postMessage({path});avisar()}
if(canal)canal.onmessage=async m=>{const p=m.data&&m.data.path;if(!p)return;const v=await tx('docs','readonly',o=>o.get(p));if(v===undefined)store.delete(p);else store.set(p,v);avisar()};
const nuevoId=()=>{const a='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';let s='';const r=crypto.getRandomValues(new Uint8Array(20));for(const b of r)s+=a[b%62];return s};
function snap(path){const d=store.get(path);return{id:path.split('/').pop(),exists:d!==undefined,data:()=>clone(d),metadata:{fromCache:false,hasPendingWrites:false}}}
function docRef(path){return{id:path.split('/').pop(),path,
  get:async()=>snap(path),
  set:async d=>guardar(path,d),
  update:async d=>{if(!store.has(path))throw{code:'invalid_argument',message:'El registro no existe'};await guardar(path,merge(store.get(path),clone(d)))},
  delete:async()=>guardar(path,undefined),
  onSnapshot(f){const g=()=>f(snap(path));subs.add(g);setTimeout(g,0);return()=>subs.delete(g)}}}
function query(col,filtros=[],lim=0){
  const correr=()=>{const n=col.split('/').length+1;let docs=[...store.keys()].filter(k=>k.startsWith(col+'/')&&k.split('/').length===n).map(snap).filter(s=>{const d=s.data();return filtros.every(([f,op,v])=>op==='=='?d[f]===v:true)});if(lim)docs=docs.slice(0,lim);return{docs,size:docs.length,empty:!docs.length,metadata:{fromCache:false}}};
  return{path:col,where:(f,op,v)=>query(col,[...filtros,[f,op,v]],lim),limit:l=>query(col,filtros,l),orderBy:()=>query(col,filtros,lim),
    get:async()=>correr(),
    onSnapshot(f){const g=()=>f(correr());subs.add(g);setTimeout(g,0);return()=>subs.delete(g)},
    doc:id=>docRef(col+'/'+(id||nuevoId())),
    add:async d=>{const r=docRef(col+'/'+nuevoId());await r.set(d);return r}}}
const db={doc:docRef,collection:c=>query(c)};
const user={id:async()=>'local',can:async()=>true,isOwner:async()=>true,
  profiles:async ids=>Object.fromEntries(ids.map(i=>[i,{name:i==='local'?(localStorage.getItem('equipoNombre')||'Este computador'):''}]))};
const downloads={save:async({filename,data})=>{const b=data instanceof Blob?data:new Blob([data],{type:/\.json$/.test(filename)?'application/json':/\.csv$/.test(filename)?'text/csv;charset=utf-8':'application/octet-stream'});
  const u=URL.createObjectURL(b),a=document.createElement('a');a.href=u;a.download=filename;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),60000);return{status:'saved'}}};
const assets={upload:async(blob,o)=>{const id=nuevoId()+nuevoId();await tx('archivos','readwrite',s=>s.put(blob,id));return{id,url:'/_blob/'+id,sizeBytes:blob.size,contentType:(o&&o.type)||blob.type}}};
/* abrir comprobantes guardados en el equipo */
document.addEventListener('click',async e=>{const a=e.target.closest&&e.target.closest('a[href^="/_blob/"]');if(!a)return;e.preventDefault();
  const w=window.open('','_blank');const id=a.getAttribute('href').slice(7);try{const b=await tx('archivos','readonly',s=>s.get(id));if(!b)throw 0;const u=URL.createObjectURL(b);if(w)w.location=u;else location.href=u}catch{if(w)w.close();alert('No se encontró el comprobante en este computador.')}},true);
/* mostrar imágenes guardadas en el equipo (<img src="/_blob/...">) */
const urls=new Map();
window.__blobURL=async id=>{if(urls.has(id))return urls.get(id);await iniciar();const b=await tx('archivos','readonly',s=>s.get(id));if(!b)return null;const u=URL.createObjectURL(b);urls.set(id,u);return u};
async function hidratar(img){const id=(img.getAttribute('src')||'').slice(7);img.dataset.blob=id;const u=await window.__blobURL(id).catch(()=>null);if(u&&img.dataset.blob===id)img.src=u;else if(!u)img.alt='Imagen no encontrada en este computador'}
new MutationObserver(ms=>{for(const m of ms){if(m.type==='attributes'){const t=m.target;if(t.tagName==='IMG'&&(t.getAttribute('src')||'').startsWith('/_blob/'))hidratar(t);continue}
  for(const n of m.addedNodes){if(n.nodeType!==1)continue;const l=n.tagName==='IMG'?[n]:n.querySelectorAll('img');for(const i of l)if((i.getAttribute('src')||'').startsWith('/_blob/'))hidratar(i)}}})
  .observe(document.documentElement,{subtree:true,childList:true,attributes:true,attributeFilter:['src']});
let listo=null;
const iniciar=()=>listo||(listo=(async()=>{if(navigator.storage&&navigator.storage.persist)try{await navigator.storage.persist()}catch{}idb=await abrir();await cargarTodo()})());
window.claude={use:async n=>{await iniciar();return({db,user,downloads,assets})[n]||null}};
})();
