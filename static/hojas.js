/* hojas.js — Visor de hojas del EPC: selector de hoja + dibujo + tabla de piezas
 * Se carga después de buscador.js (static/hojas.js). Usa de index.html:
 *   vinActivo, irARama(), mostrarDetalle(), cambiarModo(), modoActual
 * Usa de app.py:  GET /api/hojas/<codigo>?vin=...   y   /c3d/<carpeta>/<archivo>.svg
 * Expone: window.abrirHojas(codigo)
 */
(function () {
  'use strict';

  const ESTILOS = `
    .btn-hojas { display:block; width:100%; margin-top:16px; padding:10px 12px; cursor:pointer;
      background:var(--amber-dim); color:var(--text); border:1px solid var(--amber); border-radius:4px;
      font:600 13px var(--sans); text-align:left; }
    .btn-hojas:hover { background:var(--amber); color:#000; }

    #hojas-modal { display:none; position:fixed; inset:0; z-index:9990; background:var(--bg);
      flex-direction:column; }
    #hojas-modal.activo { display:flex; }
    .hojas-header { display:flex; align-items:center; gap:14px; flex-wrap:wrap; padding:8px 14px;
      background:var(--panel); border-bottom:1px solid var(--border); flex-shrink:0; }
    .hojas-titulo { font-size:13px; min-width:180px; flex:1; }
    .hojas-titulo b { color:var(--amber); font-family:var(--mono); }
    .hojas-titulo small { display:block; color:var(--muted); font-size:11px; margin-top:2px; }
    .hojas-ctl { display:flex; align-items:center; gap:6px; font-size:12px; color:var(--muted); }
    .hojas-ctl select { background:var(--panel-2); color:var(--text); border:1px solid var(--border);
      padding:6px 8px; border-radius:3px; font-size:13px; max-width:360px; }
    .hojas-ctl select:focus { outline:none; border-color:var(--amber); }
    .hojas-ctl input[type=checkbox] { accent-color:var(--amber); cursor:pointer; }
    .hojas-btn { background:var(--panel-2); color:var(--text); border:1px solid var(--border);
      border-radius:3px; padding:5px 10px; cursor:pointer; font-size:14px; }
    .hojas-btn:hover { background:var(--amber-dim); border-color:var(--amber); }
    #hojas-cerrar { font-size:16px; }

    .hojas-cuerpo { flex:1; display:flex; min-height:0; }
    .hojas-visor { flex:3; min-width:0; background:#fff; overflow:auto; position:relative; }
    .hojas-visor svg { display:block; background:#fff; }
    .hojas-visor text.globo-sel, .hojas-visor tspan.globo-sel { fill:#d32f2f !important; font-weight:700; }
    .hojas-visor text[data-globo] { cursor:pointer; }
    .hojas-msg { color:#666; padding:40px 20px; text-align:center; font:13px var(--sans); }
    .hojas-tabla-wrap { flex:2; min-width:340px; overflow:auto; border-left:1px solid var(--border);
      background:var(--bg); }
    .hojas-tabla { width:100%; border-collapse:collapse; font-size:12px; }
    .hojas-tabla th { position:sticky; top:0; z-index:2; background:var(--panel); color:var(--muted);
      text-transform:uppercase; font-size:10px; letter-spacing:.06em; text-align:left; padding:7px 8px;
      border-bottom:1px solid var(--border); }
    .hojas-tabla td { padding:5px 8px; border-bottom:1px solid var(--border); vertical-align:top; }
    .hojas-tabla tbody tr { cursor:pointer; }
    .hojas-tabla tbody tr:hover td { background:var(--panel-2); }
    .hojas-tabla tr.sel td { background:var(--amber-dim); }
    .hojas-tabla tr.otra td { color:var(--muted); }
    .hojas-tabla td.num { text-align:right; white-space:nowrap; }
    .hojas-tabla a.hojas-cod { color:var(--amber); font-family:var(--mono); text-decoration:none; white-space:nowrap; }
    .hojas-tabla a.hojas-cod:hover { text-decoration:underline; }
    .hojas-vacio td { color:var(--muted); text-align:center; padding:30px 12px; cursor:default; }
    @media (max-width: 900px) {
      .hojas-cuerpo { flex-direction:column; }
      .hojas-visor { flex:1; min-height:40vh; }
      .hojas-tabla-wrap { min-width:0; border-left:none; border-top:1px solid var(--border); flex:1; }
    }
  `;

  const HTML_MODAL = `
    <div class="hojas-header">
      <button type="button" class="hojas-btn" id="hojas-cerrar" title="Cerrar (Esc)">✕</button>
      <div class="hojas-titulo" id="hojas-titulo"></div>
      <label class="hojas-ctl" id="hojas-ctl-paquete" style="display:none">Paquete
        <select id="hojas-paquete"></select></label>
      <label class="hojas-ctl">Hoja
        <button type="button" class="hojas-btn" id="hojas-prev" title="Hoja anterior (←)">◀</button>
        <select id="hojas-select"></select>
        <button type="button" class="hojas-btn" id="hojas-next" title="Hoja siguiente (→)">▶</button></label>
      <label class="hojas-ctl"><input type="checkbox" id="hojas-completa"> Tabla completa</label>
      <span class="hojas-ctl">
        <button type="button" class="hojas-btn" id="hojas-zoom-menos" title="Alejar">−</button>
        <button type="button" class="hojas-btn" id="hojas-zoom-reset" title="Tamaño original">100%</button>
        <button type="button" class="hojas-btn" id="hojas-zoom-mas" title="Acercar">+</button></span>
    </div>
    <div class="hojas-cuerpo">
      <div class="hojas-visor" id="hojas-visor"></div>
      <div class="hojas-tabla-wrap">
        <table class="hojas-tabla" id="hojas-tabla">
          <thead><tr><th>N.º</th><th>Código</th><th>Nombre</th><th>Niv.</th><th>Cant.</th><th>Ed.</th><th></th></tr></thead>
          <tbody></tbody>
        </table>
      </div>
    </div>`;

  const $ = (s, el) => (el || document).querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  const E = { codigo: null, nombre: '', paquetes: [], pi: 0, hoja: null, filaSel: null, zoom: 1,
              svgEl: null, globos: new Map(), svgToken: 0 };

  // ---------- UI ----------
  function inyectarUI() {
    const st = document.createElement('style');
    st.textContent = ESTILOS;
    document.head.appendChild(st);
    const modal = document.createElement('div');
    modal.id = 'hojas-modal';
    modal.innerHTML = HTML_MODAL;
    document.body.appendChild(modal);

    $('#hojas-cerrar').addEventListener('click', cerrar);
    $('#hojas-paquete').addEventListener('change', (e) => cargarPaquete(parseInt(e.target.value, 10)));
    $('#hojas-select').addEventListener('change', (e) => { E.filaSel = null; mostrarHoja(e.target.value); });
    $('#hojas-prev').addEventListener('click', () => cambiarHoja(-1));
    $('#hojas-next').addEventListener('click', () => cambiarHoja(1));
    $('#hojas-completa').addEventListener('change', () => { renderTabla(); reseleccionar(); });
    $('#hojas-zoom-menos').addEventListener('click', () => zoom(E.zoom / 1.25));
    $('#hojas-zoom-mas').addEventListener('click', () => zoom(E.zoom * 1.25));
    $('#hojas-zoom-reset').addEventListener('click', () => zoom(1));
    $('#hojas-tabla tbody').addEventListener('click', clicTabla);
    document.addEventListener('keydown', teclas, true);
  }

  function abierto() { return $('#hojas-modal').classList.contains('activo'); }
  function mostrarModal() {
    $('#hojas-modal').classList.add('activo');
    document.body.classList.add('modal-hojas-abierto');
    document.body.style.overflow = 'hidden';
  }
  function cerrar() {
    $('#hojas-modal').classList.remove('activo');
    document.body.classList.remove('modal-hojas-abierto');
    document.body.style.overflow = '';
  }
  function mensaje(txt) {
    $('#hojas-visor').innerHTML = '<div class="hojas-msg">' + esc(txt) + '</div>';
    $('#hojas-tabla tbody').innerHTML = '';
  }

  // ---------- carga ----------
  async function abrir(codigo) {
    E.codigo = codigo; E.filaSel = null; E.paquetes = []; E.zoom = 1;
    $('#hojas-completa').checked = false;
    $('#hojas-titulo').innerHTML = '<b>' + esc(codigo) + '</b>';
    $('#hojas-select').innerHTML = '';
    mostrarModal();
    mensaje('Cargando hojas…');
    try {
      const vin = (typeof vinActivo !== 'undefined' && vinActivo) ? vinActivo : '';
      const r = await fetch('/api/hojas/' + encodeURIComponent(codigo) + '?vin=' + encodeURIComponent(vin));
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const d = await r.json();
      E.paquetes = d.paquetes || [];
      E.nombre = d.nombre || '';
    } catch (e) { mensaje('Error al cargar las hojas: ' + e.message); return; }
    if (!E.paquetes.length) { mensaje('Este código no tiene hojas de diagrama.'); return; }

    const selP = $('#hojas-paquete');
    selP.innerHTML = E.paquetes.map((p, i) =>
      '<option value="' + i + '">' + esc(p.titulo) + ' · ' + esc(p.part_id) + '</option>').join('');
    $('#hojas-ctl-paquete').style.display = E.paquetes.length > 1 ? '' : 'none';
    cargarPaquete(0);
  }

  const paquete = () => E.paquetes[E.pi];
  const hojaActual = () => (paquete() ? paquete().hojas.find((h) => h.view_id === E.hoja) : null);

  function cargarPaquete(i) {
    E.pi = i; E.filaSel = null;
    $('#hojas-paquete').value = String(i);
    const p = paquete();
    $('#hojas-titulo').innerHTML = '<b>' + esc(E.codigo) + '</b> ' + esc(E.nombre !== E.codigo ? '· ' + E.nombre : '') +
      '<small>' + esc(p.titulo) + (p.rama ? ' — ' + esc(p.rama) : '') + ' · ' + p.hojas.length + ' hoja(s) · ' +
      p.bom.length + ' filas</small>';
    $('#hojas-select').innerHTML = p.hojas.map((h) =>
      '<option value="' + esc(h.view_id) + '">' + (h.indice + 1) + '. ' + esc(h.titulo) +
      (h.n_items ? ' (' + h.n_items + ')' : '') + '</option>').join('');
    if (!p.hojas.length) { mensaje('Este paquete no tiene hojas.'); return; }
    mostrarHoja(p.hoja_inicial || p.hojas[0].view_id, true);
  }

  function mostrarHoja(viewId, preseleccionar) {
    E.hoja = viewId;
    $('#hojas-select').value = viewId;
    renderTabla();
    if (preseleccionar) seleccionarPorCodigo(E.codigo);
    renderSvg();
  }

  function cambiarHoja(delta) {
    const p = paquete(); if (!p || !p.hojas.length) return;
    const i = p.hojas.findIndex((h) => h.view_id === E.hoja);
    const n = (i + delta + p.hojas.length) % p.hojas.length;
    E.filaSel = null;
    mostrarHoja(p.hojas[n].view_id);
  }

  // ---------- tabla ----------
  function filasVisibles() {
    const p = paquete(); if (!p) return [];
    const todas = $('#hojas-completa').checked;
    return p.bom.map((b, i) => ({ b, i })).filter(({ b }) => todas || b.vistas.indexOf(E.hoja) !== -1);
  }

  function renderTabla() {
    const tbody = $('#hojas-tabla tbody');
    const filas = filasVisibles();
    const todas = $('#hojas-completa').checked;
    if (!filas.length) {
      tbody.innerHTML = '<tr class="hojas-vacio"><td colspan="7">Esta hoja no trae tabla propia. ' +
        'Activa «Tabla completa» para ver todas las piezas del paquete.</td></tr>';
      return;
    }
    tbody.innerHTML = filas.map(({ b, i }) =>
      '<tr data-i="' + i + '"' + (todas && b.vistas.indexOf(E.hoja) === -1 ? ' class="otra"' : '') + '>' +
      '<td class="num">' + esc(b.globo) + '</td>' +
      '<td><a href="#" class="hojas-cod" title="Ver ficha">' + esc(b.codigo) + '</a></td>' +
      '<td' + (b.nombre_en && b.nombre_en !== b.nombre ? ' title="' + esc(b.nombre_en) + '"' : '') + '>' + esc(b.nombre) + '</td>' +
      '<td class="num">' + esc(b.nivel) + '</td>' +
      '<td class="num">' + esc(b.cantidad) + '</td>' +
      '<td>' + esc(b.rev) + '</td>' +
      '<td title="' + (b.tiene_foto ? 'Tiene fotos' : '') + '">' + (b.tiene_foto ? '📷' : '') + '</td></tr>').join('');
  }

  function clicTabla(ev) {
    const tr = ev.target.closest('tr[data-i]'); if (!tr) return;
    const fila = paquete().bom[parseInt(tr.dataset.i, 10)];
    if (ev.target.closest('.hojas-cod')) { ev.preventDefault(); irAFicha(fila.codigo); return; }
    seleccionarFila(parseInt(tr.dataset.i, 10), true);
  }

  function filaDom(i) { return $('#hojas-tabla tbody tr[data-i="' + i + '"]'); }

  function seleccionarFila(i, saltarDeHoja) {
    const fila = paquete().bom[i];
    // una pieza que está en otra hoja lleva a esa hoja (como en el EPC)
    if (saltarDeHoja && fila.vistas.length && fila.vistas.indexOf(E.hoja) === -1) {
      mostrarHoja(fila.vistas[0]);
    }
    const tr = filaDom(i);
    document.querySelectorAll('#hojas-tabla tr.sel').forEach((x) => x.classList.remove('sel'));
    E.filaSel = i;
    if (tr) { tr.classList.add('sel'); tr.scrollIntoView({ block: 'nearest' }); }
    resaltarGlobo(fila.globo);
  }

  function seleccionarPorCodigo(codigo) {
    const p = paquete(); if (!p) return;
    const item = filasVisibles().find(({ b }) => b.codigo === codigo);
    if (item) seleccionarFila(item.i, false);
  }

  function reseleccionar() {   // al cambiar "Tabla completa" se conserva la fila elegida si sigue visible
    if (E.filaSel == null) return;
    const tr = filaDom(E.filaSel);
    if (tr) tr.classList.add('sel'); else E.filaSel = null;
  }

  // ---------- dibujo ----------
  function limpiarSvg(texto) {
    const doc = new DOMParser().parseFromString(texto, 'image/svg+xml');
    if (doc.querySelector('parsererror')) return null;
    const svg = doc.documentElement;
    svg.querySelectorAll('script,foreignObject,iframe,object,embed').forEach((n) => n.remove());
    svg.querySelectorAll('*').forEach((n) => {
      Array.from(n.attributes).forEach((a) => {
        const nombre = a.name.toLowerCase();
        if (nombre.indexOf('on') === 0) n.removeAttribute(a.name);
        else if ((nombre === 'href' || nombre === 'xlink:href') && /^\s*javascript:/i.test(a.value)) n.removeAttribute(a.name);
      });
    });
    return document.importNode(svg, true);
  }

  function ajustarSvg(svg) {
    if (!svg.getAttribute('viewBox')) {
      const w = parseFloat(svg.getAttribute('width')), h = parseFloat(svg.getAttribute('height'));
      if (w > 0 && h > 0) svg.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
    }
    svg.removeAttribute('width'); svg.removeAttribute('height');
    svg.style.height = 'auto';
  }

  function indexarGlobos(svg) {
    E.globos = new Map();
    svg.querySelectorAll('text').forEach((t) => {
      const txt = (t.textContent || '').trim();
      if (!/^\d{1,3}$/.test(txt)) return;
      t.setAttribute('data-globo', txt);
      if (!E.globos.has(txt)) E.globos.set(txt, []);
      E.globos.get(txt).push(t);
      t.addEventListener('click', () => seleccionarGlobo(txt));
    });
  }

  function seleccionarGlobo(g) {
    const item = filasVisibles().find(({ b }) => b.globo === g);
    if (item) seleccionarFila(item.i, false);
  }

  function resaltarGlobo(globo) {
    document.querySelectorAll('#hojas-visor .globo-sel').forEach((n) => n.classList.remove('globo-sel'));
    const lista = globo ? E.globos.get(String(globo)) : null;
    if (!lista || !lista.length) return;
    lista.forEach((n) => n.classList.add('globo-sel'));
    try { lista[0].scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' }); } catch (e) { /* sin scroll */ }
  }

  async function renderSvg() {
    const h = hojaActual(), visor = $('#hojas-visor');
    const token = ++E.svgToken;
    E.globos = new Map(); E.svgEl = null;
    if (!h || !h.svg_url) { visor.innerHTML = '<div class="hojas-msg">Esta hoja no tiene dibujo descargado.</div>'; return; }
    visor.innerHTML = '<div class="hojas-msg">Cargando dibujo…</div>';
    let svg = null;
    try {
      const r = await fetch(h.svg_url);
      if (!r.ok) throw new Error('HTTP ' + r.status);
      svg = limpiarSvg(await r.text());
    } catch (e) { svg = null; }
    if (token !== E.svgToken) return;            // cambió de hoja mientras cargaba
    visor.innerHTML = '';
    if (svg) {
      ajustarSvg(svg);
      visor.appendChild(svg);
      E.svgEl = svg;
      indexarGlobos(svg);
      aplicarZoom();
      if (E.filaSel != null) resaltarGlobo(paquete().bom[E.filaSel].globo);
    } else {
      const img = new Image();
      img.src = h.svg_url; img.alt = h.titulo; img.style.maxWidth = '100%';
      visor.appendChild(img);
    }
  }

  function zoom(z) { E.zoom = Math.min(8, Math.max(0.25, z)); aplicarZoom(); }
  function aplicarZoom() {
    if (E.svgEl) E.svgEl.style.width = (E.zoom * 100) + '%';
    $('#hojas-zoom-reset').textContent = Math.round(E.zoom * 100) + '%';
  }

  // ---------- navegación ----------
  function irAFicha(codigo) {
    cerrar();
    if (typeof modoActual !== 'undefined' && modoActual !== 'arbol' && typeof cambiarModo === 'function') cambiarModo('arbol');
    if (typeof irARama === 'function' && typeof vinActivo !== 'undefined' && vinActivo) irARama(vinActivo, codigo);
    else if (typeof mostrarDetalle === 'function') mostrarDetalle(codigo);
  }

  function teclas(e) {
    if (!abierto()) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cerrar(); return; }
    const tag = document.activeElement ? document.activeElement.tagName : '';
    if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && tag !== 'SELECT' && tag !== 'INPUT') {
      e.preventDefault(); e.stopPropagation();
      cambiarHoja(e.key === 'ArrowRight' ? 1 : -1);
    }
  }

  inyectarUI();
  window.abrirHojas = abrir;
})();