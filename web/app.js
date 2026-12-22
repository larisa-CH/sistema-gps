let map = null, mapProvider = 'leaflet', originMarker = null, destinationMarker = null, routeLine = null;
const state = { origin: null, destination: null, labels: {origin:null,destination:null}, route: null, picking: 'destination', addAt: null, user: null, places: [], geofenced: new Set(), markers: [], geoWatch: null, config: {} };
const $ = id => document.getElementById(id);
const originInput = $('origin'), destinationInput = $('destination');
let toastTimer;
function toast(text) { const el=$('toast'); el.textContent=text; el.classList.add('show'); clearTimeout(toastTimer); toastTimer=setTimeout(()=>el.classList.remove('show'),3300); }
function setStatus(text) { $('status').textContent=text; }
async function api(url, options={}) {
  const {signal,timeoutMs=15000,...requestOptions}=options;
  const controller=new AbortController();
  const abortFromCaller=()=>controller.abort();
  if(signal?.aborted)controller.abort();
  else signal?.addEventListener('abort',abortFromCaller,{once:true});
  const timeout=setTimeout(()=>controller.abort(),timeoutMs);
  try{
    const response=await fetch(url,{...requestOptions,signal:controller.signal,headers:{'Content-Type':'application/json',...(options.headers||{})}});
    const data=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(data.detail||'No se pudo completar la solicitud.');
    return data;
  }catch(error){
    if(error.name==='AbortError')throw new Error('El servidor tardó demasiado. Intenta de nuevo.');
    if(error instanceof TypeError)throw new Error('No se pudo conectar con el servidor. Comprueba que la app esté en línea.');
    throw error;
  }finally{clearTimeout(timeout);signal?.removeEventListener('abort',abortFromCaller);}
}
function coordsText(point) { return `${point.lat.toFixed(5)}, ${point.lon.toFixed(5)}`; }
function addMarker(marker) { if(mapProvider==='google') marker.setMap(map); else marker.addTo(map); }
function removeMarker(marker) { if(!marker)return; if(mapProvider==='google')marker.setMap(null);else map.removeLayer(marker); }
function hasMarker(marker) { return mapProvider==='google'?marker.getMap()===map:map.hasLayer(marker); }
function pointMarker(which) { return which==='origin'?originMarker:destinationMarker; }
function pointLatLng(point) { return mapProvider==='google'?{lat:point.lat,lng:point.lon}:[point.lat,point.lon]; }
function mapCenter() { const center=map.getCenter();return mapProvider==='google'?{lat:center.lat(),lon:center.lng()}:{lat:center.lat,lon:center.lng}; }
function centerMap(point,zoom) { if(mapProvider==='google'){map.panTo(pointLatLng(point));if(zoom)map.setZoom(zoom);}else{map.panTo([point.lat,point.lon]);if(zoom)map.setZoom(zoom);} }
function zoomMap(delta) { if(mapProvider==='google')map.setZoom(map.getZoom()+delta);else delta>0?map.zoomIn():map.zoomOut(); }
function renderMap() {
  if(mapProvider==='google'){
    map=new google.maps.Map($('map'),{center:{lat:-17.6433,lng:-71.3411},zoom:15,mapTypeControl:true,streetViewControl:false,fullscreenControl:true});
    originMarker=new google.maps.Marker({map:null,title:'Punto de partida',icon:{path:google.maps.SymbolPath.CIRCLE,scale:8,fillColor:'#648a62',fillOpacity:1,strokeColor:'#fff',strokeWeight:3}});
    destinationMarker=new google.maps.Marker({map:null,title:'Destino',icon:{path:google.maps.SymbolPath.CIRCLE,scale:8,fillColor:'#e77c63',fillOpacity:1,strokeColor:'#fff',strokeWeight:3}});
    routeLine=new google.maps.Polyline({map:null,strokeColor:'#507354',strokeWeight:6,strokeOpacity:.88});
  }else{
    map=L.map('map',{zoomControl:false}).setView([-17.6433,-71.3411],15);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(map);
    originMarker=L.circleMarker([0,0],{radius:8,color:'#fff',weight:3,fillColor:'#648a62',fillOpacity:1}).bindPopup('Punto de partida');
    destinationMarker=L.circleMarker([0,0],{radius:8,color:'#fff',weight:3,fillColor:'#e77c63',fillOpacity:1}).bindPopup('Destino');
    routeLine=L.polyline([],{color:'#507354',weight:6,opacity:.88,lineCap:'round',lineJoin:'round'});
  }
}
function loadGoogleMaps(key) {
  return new Promise((resolve,reject)=>{
    window.__gpsMapsLoaded=resolve;
    const script=document.createElement('script');script.async=true;script.defer=true;
    script.src=`https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}&callback=__gpsMapsLoaded&v=weekly`;
    script.onerror=()=>reject(new Error('Google Maps no cargó; se mostrará el mapa de OpenStreetMap.'));
    document.head.append(script);
  });
}
function initializeMapEvents() {
  const handler=latlng=>{
    const point={lat:latlng.lat,lon:latlng.lng};
    if(state.picking==='origin'){updatePoint('origin',point);clearRoute();$('mapHint').textContent='Origen fijado';}
    else if(state.picking==='place'){state.addAt=point;$('placeDialog').showModal();$('placeName').focus();}
    else{updatePoint('destination',point);clearRoute();$('mapHint').textContent='Destino fijado';}
  };
  if(mapProvider==='google')map.addListener('click',event=>handler(event.latLng));else map.on('click',event=>handler(event.latlng));
}
async function initializeMap() {
  // El mapa OSM se dibuja primero para no dejar una pantalla vacía si el backend tarda.
  renderMap();initializeMapEvents();$('mapProvider').textContent='OpenStreetMap';
  try{
    state.config=await api('/api/config');
    if(!state.config.google_maps_browser_key)return;
    await loadGoogleMaps(state.config.google_maps_browser_key);mapProvider='google';
    renderMap();initializeMapEvents();$('mapProvider').textContent='Google Maps';
  }catch(error){console.warn(error);$('mapProvider').textContent='OpenStreetMap';toast('OpenStreetMap sigue disponible; no se pudo conectar con la configuración del servidor.');}
}
function updatePoint(which, point, pan=true, label=null) {
  state[which]=point;
  state.labels[which]=label;
  const marker=pointMarker(which);
  if(mapProvider==='google')marker.setPosition(pointLatLng(point));else marker.setLatLng([point.lat,point.lon]);
  if(!hasMarker(marker))addMarker(marker);
  (which==='origin'?originInput:destinationInput).value=label||coordsText(point);
  if(pan)centerMap(point);
}
function clearRoute() { state.route=null;if(routeLine){if(mapProvider==='google')routeLine.setMap(null);else routeLine.remove();}$('routeSummary').classList.add('hidden'); }
function placeRoute(data) {
  const same=(a,b)=>a&&b&&Math.abs(a.lat-b.lat)<0.00001&&Math.abs(a.lon-b.lon)<0.00001;
  const originLabel=same(state.origin,data.origin)?state.labels.origin:null;
  const destinationLabel=same(state.destination,data.destination)?state.labels.destination:null;
  state.route=data; updatePoint('origin',data.origin,false,originLabel); updatePoint('destination',data.destination,false,destinationLabel);
  if(mapProvider==='google'){routeLine.setPath(data.coordinates.map(p=>({lat:p[0],lng:p[1]})));routeLine.setMap(map);const bounds=new google.maps.LatLngBounds();data.coordinates.forEach(p=>bounds.extend({lat:p[0],lng:p[1]}));map.fitBounds(bounds,48);}
  else{routeLine.setLatLngs(data.coordinates).addTo(map);map.fitBounds(routeLine.getBounds(),{padding:[50,50]});}
  $('distance').textContent=data.distance_m>=1000?`${(data.distance_m/1000).toFixed(1)} km`:`${data.distance_m} m`;
  $('duration').textContent=formatDuration(data.duration_s);$('algorithmInfo').textContent=`Cálculo: ${data.algorithm}`;
  $('directions').replaceChildren(...(data.steps||[]).map(text=>{const li=document.createElement('li');li.textContent=text;return li;}));
  $('routeSummary').classList.remove('hidden');
}
function formatDuration(seconds){const minutes=Math.max(1,Math.round(seconds/60));return minutes>=60?`${Math.floor(minutes/60)} h ${minutes%60} min`:`${minutes} min`;}
function setupAutocomplete(which,input,optionsBox) {
  let timer=null, searchId=0, active=-1, pendingSearch=null;
  const searchCache=new Map();
  async function searchPhotonFromBrowser(query,center,signal){
    const params=new URLSearchParams({q:query,limit:'8',lat:center.lat,lon:center.lon,zoom:'13',location_bias_scale:'0.25'});
    const response=await fetch(`https://photon.komoot.io/api/?${params}`,{signal,headers:{Accept:'application/json'}});
    if(!response.ok)throw new Error(`Photon respondió ${response.status}`);
    const data=await response.json();
    return (data.features||[]).flatMap(feature=>{
      const props=feature.properties||{},coords=feature.geometry?.coordinates||[];
      if(coords.length!==2)return [];
      const name=props.name||props.street||props.city||'Lugar',detail=[];
      for(const part of [props.district,props.city,props.state,props.country])if(part&&part!==name&&!detail.includes(part))detail.push(part);
      return [{name,detail:detail.join(', '),label:[name,...detail].join(', '),lon:coords[0],lat:coords[1]}];
    });
  }
  function close(){optionsBox.classList.add('hidden');optionsBox.replaceChildren();input.setAttribute('aria-expanded','false');active=-1;}
  function showMessage(message){optionsBox.replaceChildren();const item=document.createElement('div');item.className='suggestion-status';item.textContent=message;optionsBox.append(item);optionsBox.classList.remove('hidden');input.setAttribute('aria-expanded','true');}
  function choose(item){updatePoint(which,{lat:item.lat,lon:item.lon},true,item.label);clearRoute();close();setStatus(`${item.label} seleccionado.`);$('mapHint').textContent=`${which==='origin'?'Origen':'Destino'} seleccionado`;}
  function render(items){
    optionsBox.replaceChildren();active=-1;
    if(!items.length){showMessage('No encontramos lugares. Prueba con más palabras.');return;}
    active=0;items.forEach((item,index)=>{const button=document.createElement('button');button.type='button';button.className='suggestion';button.setAttribute('role','option');button.setAttribute('aria-selected',String(index===0));
      const icon=document.createElement('span');icon.className='suggestion-icon';icon.textContent='⌖';const copy=document.createElement('span');copy.className='suggestion-copy';const name=document.createElement('strong');name.textContent=item.name;copy.append(name);if(item.detail){const detail=document.createElement('small');detail.textContent=item.detail;copy.append(detail);}button.append(icon,copy);
      button.addEventListener('mousedown',event=>event.preventDefault());button.addEventListener('click',()=>choose(item));optionsBox.append(button);
    });
    optionsBox.classList.remove('hidden');input.setAttribute('aria-expanded','true');
  }
  input.addEventListener('input',()=>{
    const query=input.value.trim();state[which]=null;state.labels[which]=null;clearRoute();
    const marker=pointMarker(which);if(hasMarker(marker))removeMarker(marker);
    clearTimeout(timer);pendingSearch?.abort();pendingSearch=null;const id=++searchId;
    if(query.length<3){close();return;}
    showMessage('Buscando lugares…');
    timer=setTimeout(async()=>{
      const center=mapCenter();const key=`${query.toLocaleLowerCase()}|${center.lat.toFixed(2)}|${center.lon.toFixed(2)}`;
      const cached=searchCache.get(key);
      if(cached){if(id===searchId&&input.value.trim()===query)render(cached);return;}
      const params=new URLSearchParams({q:query,lat:center.lat,lon:center.lon});
      pendingSearch=new AbortController();
      try{
        let results;
        try{
          results=await api(`/api/search?${params.toString()}`,{signal:pendingSearch.signal});
        }catch(error){
          if(pendingSearch.signal.aborted)throw error;
          results=await searchPhotonFromBrowser(query,center,pendingSearch.signal);
        }
        if(id===searchId&&input.value.trim()===query){
          searchCache.set(key,results);if(searchCache.size>40)searchCache.delete(searchCache.keys().next().value);
          render(results);
        }
      }catch(error){if(id===searchId){showMessage(pendingSearch?.signal.aborted?'Búsqueda cancelada.':'No se pudo conectar al servicio de búsqueda. Inténtalo de nuevo.');}}
      finally{if(id===searchId)pendingSearch=null;}
    },650);
  });
  input.addEventListener('keydown',event=>{
    const options=[...optionsBox.querySelectorAll('.suggestion')];
    if(event.key==='ArrowDown'&&options.length){event.preventDefault();active=Math.min(active+1,options.length-1);options.forEach((o,i)=>{o.setAttribute('aria-selected',String(i===active));});options[active].scrollIntoView({block:'nearest'});}
    else if(event.key==='ArrowUp'&&options.length){event.preventDefault();active=Math.max(active-1,0);options.forEach((o,i)=>o.setAttribute('aria-selected',String(i===active)));options[active].scrollIntoView({block:'nearest'});}
    else if(event.key==='Enter'&&active>=0&&options[active]){event.preventDefault();options[active].click();}
    else if(event.key==='Escape')close();
  });
  input.addEventListener('blur',()=>setTimeout(close,150));
}
setupAutocomplete('origin',originInput,$('originOptions'));
setupAutocomplete('destination',destinationInput,$('destinationOptions'));
async function calculateRoute() {
  if(!state.origin || !state.destination) { toast('Indica el origen y el destino.'); return; }
  const mode=$('modeSelect').value;
  $('routeBtn').disabled=true; $('routeBtn').firstChild.textContent='Calculando…'; setStatus('Calculando la ruta óptima…');
  try { const route=await api('/api/route',{method:'POST',body:JSON.stringify({origin:state.origin,destination:state.destination,mode,provider:'auto'}),timeoutMs:90000}); placeRoute(route); setStatus('Ruta lista. ¡Buen paseo!'); $('mapHint').textContent='Ruta calculada'; }
  catch(err) { setStatus(err.message); toast(err.message); }
  finally { $('routeBtn').disabled=false; $('routeBtn').firstChild.textContent='Buscar ruta '; }
}
$('routeBtn').addEventListener('click',calculateRoute);
$('pickDest').addEventListener('click',()=>{state.picking='destination';$('mapHint').textContent='Haz clic en el mapa para elegir el destino';toast('Haz clic en el mapa para fijar el destino.');});
$('manualOrigin').addEventListener('click',()=>{state.picking='origin';$('mapHint').textContent='Haz clic en el mapa para fijar el origen';toast('Haz clic en el mapa para fijar el origen.');});
$('swap').addEventListener('click',()=>{const a=state.origin,b=state.destination,la=state.labels.origin,lb=state.labels.destination;if(a&&b){updatePoint('origin',b,false,lb);updatePoint('destination',a,false,la);clearRoute();}});
$('zoomIn').addEventListener('click',()=>zoomMap(1)); $('zoomOut').addEventListener('click',()=>zoomMap(-1));
$('locate').addEventListener('click',()=>{
  if(!navigator.geolocation){toast('Este navegador no admite geolocalización.');return;}
  setStatus('Solicitando permiso de ubicación…');
  navigator.geolocation.getCurrentPosition(pos=>{const p={lat:pos.coords.latitude,lon:pos.coords.longitude};updatePoint('origin',p,false);clearRoute();centerMap(p,16);setStatus('Ubicación actual fijada.');toast('Tu ubicación se usará como origen.');startGeofencing();},err=>{const msg=err.code===1?'Permite el acceso a la ubicación en el navegador.':'No se pudo obtener tu ubicación. Puedes fijarla en el mapa.';setStatus(msg);toast(msg);},{enableHighAccuracy:true,timeout:12000,maximumAge:15000});
});

async function refreshPlaces() {
  try { state.places=await api('/api/places'); renderPlaces(); drawPlaceMarkers(); } catch(e) { console.warn(e); }
}
function renderPlaces() {
  const container=$('places'); container.replaceChildren();
  if(!state.places.length){container.innerHTML='<div class="empty">Los lugares que agregues aparecerán aquí.</div>';return;}
  for(const place of state.places){
    const row=document.createElement('div'); row.className='place-item';
    const icon=document.createElement('span');icon.className='place-icon';icon.textContent='⌖';
    const info=document.createElement('span');info.className='place-info';
    const title=document.createElement('strong');title.textContent=place.name;
    const sub=document.createElement('small');sub.textContent=`Aviso a ${place.radius_m} m${place.description?' · '+place.description:''}${place.note?' · Nota: '+place.note:''}`;info.append(title,sub);
    const routeButton=document.createElement('button');routeButton.className='place-route';routeButton.type='button';routeButton.title=`Usar ${place.name} como destino`;routeButton.setAttribute('aria-label',`Usar ${place.name} como destino`);routeButton.textContent='➜';
    routeButton.addEventListener('click',event=>{event.stopPropagation();updatePoint('destination',{lat:place.lat,lon:place.lon},true,place.name);clearRoute();state.picking='destination';setStatus(`Destino: ${place.name}. Pulsa Buscar ruta.`);$('mapHint').textContent='Lugar guardado seleccionado como destino';toast(`${place.name} seleccionado como destino.`);});
    const favorite=document.createElement('button');favorite.className=place.favorite?'active':'';favorite.title=state.user?'Guardar en favoritos':'Inicia sesión para guardar';favorite.textContent=place.favorite?'★':'☆';
    favorite.addEventListener('click',async()=>{if(!state.user){openAccount();return;}try{if(place.favorite) await api(`/api/favorites/${place.id}`,{method:'DELETE'});else await api(`/api/favorites/${place.id}`,{method:'POST',body:JSON.stringify({note:''})});await refreshPlaces();}catch(e){toast(e.message);}});
    const noteButton=document.createElement('button');noteButton.textContent='✎';noteButton.title=place.favorite?'Editar nota':'Guardar con nota';
    noteButton.addEventListener('click',async event=>{event.stopPropagation();if(!state.user){openAccount();return;}const note=window.prompt('Nota personal para este lugar:',place.note||'');if(note===null)return;try{await api(`/api/favorites/${place.id}`,{method:'POST',body:JSON.stringify({note})});await refreshPlaces();}catch(e){toast(e.message);}});
    row.append(icon,info,routeButton,noteButton,favorite);row.addEventListener('click',event=>{if(event.target===favorite||event.target===noteButton||event.target===routeButton)return;centerMap({lat:place.lat,lon:place.lon},17);});container.append(row);
  }
}
function drawPlaceMarkers(places=state.places) {
  state.markers.forEach(removeMarker);state.markers=[];
  for(const p of places){
    let marker;
    if(mapProvider==='google')marker=new google.maps.Circle({map,center:{lat:p.lat,lng:p.lon},radius:p.radius_m,strokeColor:'#d49a4f',strokeOpacity:.8,strokeWeight:1,fillColor:'#e8bb76',fillOpacity:.12});
    else marker=L.circle([p.lat,p.lon],{radius:p.radius_m,color:'#d49a4f',weight:1,fillColor:'#e8bb76',fillOpacity:.12}).bindPopup(`<strong>${escapeHtml(p.name)}</strong><br>Radio de aviso: ${p.radius_m} m`).addTo(map);
    state.markers.push(marker);
  }
}
function escapeHtml(text){const el=document.createElement('span');el.textContent=text;return el.innerHTML;}
$('addPlace').addEventListener('click',()=>{state.picking='place';toast('Haz clic en el mapa donde está el lugar.');$('mapHint').textContent='Haz clic para ubicar el lugar importante';});
$('placeForm').addEventListener('submit',async event=>{event.preventDefault();if(!state.addAt)return;try{await api('/api/places',{method:'POST',body:JSON.stringify({name:$('placeName').value.trim(),description:$('placeDescription').value.trim(),lat:state.addAt.lat,lon:state.addAt.lon,radius_m:Number($('placeRadius').value)})});$('placeDialog').close();$('placeForm').reset();state.picking='destination';await refreshPlaces();toast('Lugar agregado.');}catch(e){toast(e.message);}});
async function startGeofencing(){
  if(!navigator.geolocation||state.geoWatch!==null)return;
  state.geoWatch=navigator.geolocation.watchPosition(pos=>{
    const here={lat:pos.coords.latitude,lon:pos.coords.longitude};updatePoint('origin',here,false,state.labels.origin);centerMap(here);
    const watchedPlaces=[...state.places,...(state.sharedPlaces||[])];
    for(const place of watchedPlaces){const d=distanceMeters(here,{lat:place.lat,lon:place.lon});if(d<=place.radius_m&&!state.geofenced.has(place.id)){state.geofenced.add(place.id);toast(`Has entrado a la zona de ${place.name}`);if('vibrate'in navigator)navigator.vibrate([120,60,120]);playAlert();}else if(d>place.radius_m*1.25)state.geofenced.delete(place.id);}
  },()=>{}, {enableHighAccuracy:true,maximumAge:5000});
}
function playAlert(){try{const context=new AudioContext(),osc=context.createOscillator(),gain=context.createGain();osc.frequency.value=740;gain.gain.value=.07;osc.connect(gain);gain.connect(context.destination);osc.start();osc.stop(context.currentTime+.18);osc.onended=()=>context.close();}catch{}}
function distanceMeters(a,b){const R=6371000,rad=x=>x*Math.PI/180,dl=rad(b.lat-a.lat),dn=rad(b.lon-a.lon),h=Math.sin(dl/2)**2+Math.cos(rad(a.lat))*Math.cos(rad(b.lat))*Math.sin(dn/2)**2;return 2*R*Math.atan2(Math.sqrt(h),Math.sqrt(1-h));}

const accountDialog=$('accountDialog');let registering=false;
function openAccount(){accountDialog.showModal();}
$('accountBtn').addEventListener('click',openAccount);
$('accountClose').addEventListener('click',()=>accountDialog.close());
$('authToggle').addEventListener('click',()=>{registering=!registering;$('accountTitle').textContent=registering?'Crear cuenta':'Inicia sesión';$('nameLabel').classList.toggle('hidden',!registering);$('nameInput').required=registering;$('authSubmit').textContent=registering?'Crear cuenta':'Entrar';$('authToggle').textContent=registering?'Ya tengo cuenta':'Crear una cuenta';$('passwordInput').autocomplete=registering?'new-password':'current-password';});
$('accountForm').addEventListener('submit',async event=>{event.preventDefault();try{const body={email:$('emailInput').value,password:$('passwordInput').value};if(registering)body.name=$('nameInput').value;state.user=await api(registering?'/api/register':'/api/login',{method:'POST',body:JSON.stringify(body)});accountDialog.close();await updateAccount();toast(`Hola, ${state.user.name}`);}catch(e){toast(e.message);}});
$('logout').addEventListener('click',async()=>{const button=$('logout');button.disabled=true;try{await api('/api/logout',{method:'POST'});state.user=null;registering=false;accountDialog.close();await updateAccount();toast('Sesión cerrada.');}catch(error){toast(`No se pudo cerrar sesión: ${error.message}`);}finally{button.disabled=false;}});
async function updateAccount(){try{const data=await api('/api/me');state.user=data.user;}catch{state.user=null;} $('accountLabel').textContent=state.user?state.user.name:'Ingresar';$('accountTitle').textContent=state.user?'Sesión iniciada':'Inicia sesión';$('logout').classList.toggle('hidden',!state.user);$('authToggle').classList.toggle('hidden',!!state.user);$('authSubmit').classList.toggle('hidden',!!state.user);$('emailLabel').classList.toggle('hidden',!!state.user);$('passwordLabel').classList.toggle('hidden',!!state.user);$('emailInput').required=!state.user;$('passwordInput').required=!state.user;$('nameInput').required=registering&&!state.user;$('nameLabel').classList.toggle('hidden',!registering||!!state.user);await refreshPlaces();}
$('placeClose').addEventListener('click',()=>$('placeDialog').close());

const shareDialog=$('shareDialog');
$('share').addEventListener('click',async()=>{
  if(!state.route)return;
  if(!state.user){toast('Inicia sesión para compartir la ruta.');openAccount();return;}
  const button=$('share');button.disabled=true;button.textContent='Preparando enlace…';
  try{
    const route=state.route;
    const data=await api('/api/share',{method:'POST',body:JSON.stringify({origin:route.origin,destination:route.destination,mode:route.mode,provider:'auto',places:state.places,coordinates:route.coordinates,distance_m:route.distance_m,duration_s:route.duration_s,steps:route.steps||[],algorithm:route.algorithm})});
    const url=new URL(data.path,location.origin).href;
    $('shareUrl').value=url;$('openShare').href=url;shareDialog.showModal();
    try{await navigator.clipboard.writeText(url);toast('Enlace creado y copiado.');}catch{ $('shareUrl').focus();$('shareUrl').select();toast('Enlace creado. Puedes copiarlo desde el cuadro.'); }
  }catch(e){toast(e.message);}
  finally{button.disabled=false;button.textContent='Compartir ruta ↗';}
});
$('shareClose').addEventListener('click',()=>shareDialog.close());
$('copyShare').addEventListener('click',async()=>{const input=$('shareUrl');try{await navigator.clipboard.writeText(input.value);toast('Enlace copiado.');}catch{input.focus();input.select();document.execCommand('copy');toast('Enlace seleccionado para copiar.');}});
async function loadSharedRoute(){const match=location.pathname.match(/^\/ruta\/([^/]+)/);const token=match?.[1]||new URLSearchParams(location.search).get('ruta');if(!token)return;try{const data=await api(`/api/share/${encodeURIComponent(token)}`);placeRoute(data);state.sharedPlaces=data.places||[];drawPlaceMarkers([...state.places,...state.sharedPlaces]);$('mapHint').textContent='Ruta compartida';toast('Ruta compartida cargada.');}catch(e){toast(e.message);}}

const sidebar=document.querySelector('.sidebar');
function setSheetOpen(open){sidebar.classList.toggle('open',open);$('sheetHandle').setAttribute('aria-expanded',String(open));$('sheetHandle').setAttribute('aria-label',open?'Cerrar panel de rutas':'Abrir panel de rutas');$('menuOpen').setAttribute('aria-expanded',String(open));}
$('menuOpen').addEventListener('click',()=>setSheetOpen(true));
$('menuClose').addEventListener('click',()=>setSheetOpen(false));
let sheetPointerY=null,sheetWasDragged=false;
$('sheetHandle').addEventListener('pointerdown',event=>{sheetPointerY=event.clientY;sheetWasDragged=false;});
$('sheetHandle').addEventListener('pointerup',event=>{if(sheetPointerY===null)return;const delta=event.clientY-sheetPointerY;sheetPointerY=null;if(Math.abs(delta)>35){setSheetOpen(delta<0);sheetWasDragged=true;}});
$('sheetHandle').addEventListener('pointercancel',()=>{sheetPointerY=null;});
$('sheetHandle').addEventListener('click',()=>{if(sheetWasDragged){sheetWasDragged=false;return;}setSheetOpen(!sidebar.classList.contains('open'));});
async function init(){await initializeMap();await updateAccount();await loadSharedRoute();}
init();
