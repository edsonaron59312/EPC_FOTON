/* FOTON EPC - Buscador con filtros (modelo comercial, código de modelo, rama, foto, diagrama)
 * Se carga DESPUÉS del script principal de index.html y reemplaza su búsqueda.
 * Requiere el backend nuevo: /api/filtros y /api/buscar (paginado). */
(function () {
    'use strict';

    const POR_PAGINA = 50;
    const el = (id) => document.getElementById(id);
    const qInput = el('buscador');
    const chkFoto = el('filtro-imagen');
    const chk3d = el('filtro-3d');
    const btnLimpiar = el('btn-limpiar-busqueda');
    const contenido = el('contenido-modo');
    if (!qInput || !contenido) return;

    // ---------- quitar los manejadores de la búsqueda antigua ----------
    const dispAntiguo = window.dispararBusqueda;
    const limpiarAntiguo = window.limpiarBusqueda;
    if (dispAntiguo) {
        qInput.removeEventListener('input', dispAntiguo);
        chkFoto.removeEventListener('change', dispAntiguo);
        chk3d.removeEventListener('change', dispAntiguo);
    }
    if (limpiarAntiguo) btnLimpiar.removeEventListener('click', limpiarAntiguo);

    // ---------- estilos ----------
    const css = document.createElement('style');
    css.textContent = `
        [data-oculto-filtro] { display: none !important; }
        .filtros-modelo { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; align-items: center; }
        .filtros-modelo select, .filtros-modelo input[type="text"] {
            background: var(--panel-2); border: 1px solid var(--border); color: var(--text);
            padding: 5px 8px; border-radius: 3px; font-size: 12px; font-family: var(--sans);
            width: auto; flex: 1 1 140px; min-width: 0; outline: none;
        }
        .filtros-modelo select:focus, .filtros-modelo input[type="text"]:focus { border-color: var(--amber); }
        .filtros-modelo select.activo, .filtros-modelo input[type="text"].activo { border-color: var(--amber); color: var(--amber); }
        .btn-filtros-limpiar {
            background: none; border: 1px solid var(--border); color: var(--muted); border-radius: 3px;
            font-size: 11px; padding: 5px 8px; cursor: pointer; font-family: var(--sans);
        }
        .btn-filtros-limpiar:hover { color: var(--text); border-color: var(--amber); }
        .badge-mini.diag { background: #5b8fc9; }
        .res-resumen { padding: 6px 8px 8px; font-size: 11.5px; color: var(--muted); }
        .res-resumen b { color: var(--text); }
        .res-leyenda { margin-left: 8px; }
        .res-leyenda .badge-mini { margin: 0 3px 0 8px; vertical-align: middle; }
        .search-item { border-bottom: 1px solid var(--border); }
        .search-item.activo { background: var(--amber-dim); }
        .search-item-rama { display: flex; justify-content: space-between; gap: 8px; align-items: center; }
        .search-item-rama .txt { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .res-tag {
            font-family: var(--sans); font-size: 9px; text-transform: uppercase; letter-spacing: .04em;
            background: var(--border); color: var(--muted); padding: 0 5px; border-radius: 8px; margin-left: 6px;
        }
        .res-arbol {
            flex-shrink: 0; background: none; border: 1px solid var(--border); color: var(--muted);
            border-radius: 10px; font-size: 10px; padding: 1px 8px; cursor: pointer; font-family: var(--sans);
        }
        .res-arbol:hover { color: var(--amber); border-color: var(--amber); }
        .res-mas {
            display: block; width: calc(100% - 16px); margin: 10px 8px; padding: 9px; background: var(--panel-2);
            border: 1px solid var(--border); color: var(--text); border-radius: 4px; cursor: pointer;
            font-family: var(--sans); font-size: 12.5px;
        }
        .res-mas:hover { border-color: var(--amber); color: var(--amber); }
        .res-mas:disabled { opacity: .5; cursor: default; }
    `;
    document.head.appendChild(css);

    // ---------- interfaz de filtros ----------
    const contFiltros = qInput.closest('.buscador-wrap').querySelector('.filtros');

    const labelDiag = document.createElement('label');
    labelDiag.className = 'filtro-check';
    labelDiag.innerHTML = '<input type="checkbox" id="filtro-diagrama"> Solo con diagrama';
    contFiltros.appendChild(labelDiag);
    const chkDiag = labelDiag.querySelector('input');

    const panel = document.createElement('div');
    panel.className = 'filtros-modelo';
    panel.innerHTML = `
        <select id="f-comercial" title="Modelo comercial"><option value="">Modelo comercial: todos</option></select>
        <input type="text" id="f-modelo" list="dl-modelos" placeholder="Código de modelo (ej: 1065VDJDA)" title="Código de modelo (parcial)">
        <datalist id="dl-modelos"></datalist>
        <select id="f-rama" title="Rama"><option value="">Rama: todas</option></select>
        <button type="button" class="btn-filtros-limpiar" id="f-limpiar" title="Quitar todos los filtros">Quitar filtros</button>
    `;
    contFiltros.after(panel);
    const selCom = el('f-comercial');
    const inpModelo = el('f-modelo');
    const dlModelos = el('dl-modelos');
    const selRama = el('f-rama');

    const fmt = (n) => Number(n || 0).toLocaleString('es-PE');
    const norm = (s) => (s || '').toUpperCase();

    let catalogoFiltros = { comerciales: [], ramas: [] };

    function llenarModelos() {
        dlModelos.innerHTML = '';
        const sel = selCom.value;
        catalogoFiltros.comerciales
            .filter((c) => !sel || c.nombre === sel)
            .forEach((c) => c.modelos.forEach((m) => {
                const o = document.createElement('option');
                o.value = m.codigo;
                o.label = `${c.nombre} · ${fmt(m.n_vins)} VINs`;
                dlModelos.appendChild(o);
            }));
    }

    async function cargarFiltros() {
        try {
            const r = await fetch('/api/filtros');
            if (!r.ok) throw new Error('filtros');
            catalogoFiltros = await r.json();
        } catch (e) {
            return;
        }
        catalogoFiltros.comerciales.forEach((c) => {
            const o = document.createElement('option');
            o.value = c.nombre;
            o.textContent = `${c.nombre} · ${fmt(c.n_vins)} VINs · ${c.modelos.length} cód.`;
            selCom.appendChild(o);
        });
        catalogoFiltros.ramas.forEach((r) => {
            const o = document.createElement('option');
            o.value = r;
            o.textContent = r;
            selRama.appendChild(o);
        });
        llenarModelos();
    }

    function filtros() {
        return {
            comercial: selCom.value,
            modelo: inpModelo.value.trim(),
            rama: selRama.value,
            solo_foto: chkFoto.checked,
            solo_diagrama: chkDiag.checked,
        };
    }
    const hayFiltros = (f) => !!(f.comercial || f.modelo || f.rama || f.solo_foto || f.solo_diagrama);

    function marcarActivos() {
        selCom.classList.toggle('activo', !!selCom.value);
        inpModelo.classList.toggle('activo', !!inpModelo.value.trim());
        selRama.classList.toggle('activo', !!selRama.value);
    }

    // ---------- filtrar la lista de VINs de la izquierda (comercial / código) ----------
    function filtrarListaVins() {
        const f = filtros();
        const activo = !!(f.comercial || f.modelo);
        const mUp = norm(f.modelo);
        document.querySelectorAll('.comercial-grupo').forEach((g) => {
            const cab = g.querySelector('.comercial-cabecera');
            const nombre = cab && cab.firstChild ? cab.firstChild.textContent.trim() : '';
            const okCom = !f.comercial || norm(nombre) === norm(f.comercial);
            let alguno = false;
            g.querySelectorAll('.modelo-grupo').forEach((m) => {
                const ok = okCom && (!mUp || norm(m.dataset.modelo).includes(mUp));
                if (ok) { m.removeAttribute('data-oculto-filtro'); alguno = true; }
                else m.setAttribute('data-oculto-filtro', '1');
                if (activo && ok && mUp) m.classList.add('abierto');
            });
            if (alguno) g.removeAttribute('data-oculto-filtro');
            else g.setAttribute('data-oculto-filtro', '1');
            if (activo && alguno) g.classList.add('abierto');
        });
    }

    // ---------- búsqueda ----------
    let timer = null;
    let controlador = null;
    let ultima = null;   // { params, pagina, total }

    function parametros(q, f, pagina) {
        const p = new URLSearchParams();
        p.set('q', q);
        p.set('page', String(pagina));
        p.set('per_page', String(POR_PAGINA));
        if (f.comercial) p.set('comercial', f.comercial);
        if (f.modelo) p.set('modelo', f.modelo);
        if (f.rama) p.set('rama', f.rama);
        if (f.solo_foto) p.set('solo_foto', '1');
        if (f.solo_diagrama) p.set('solo_diagrama', '1');
        if (chk3d.checked) p.set('solo_3d', '1');
        return p;
    }

    function disparar() {
        clearTimeout(timer);
        const q = qInput.value.trim();
        const f = filtros();
        marcarActivos();
        btnLimpiar.classList.toggle('visible', q.length > 0 || hayFiltros(f));
        timer = setTimeout(() => {
            const modo = typeof modoActual !== 'undefined' ? modoActual : 'arbol';
            if (modo === 'lista' && q.length >= 2 && !hayFiltros(f) && typeof filtrarTabla === 'function') {
                filtrarTabla(q);   // en "Lista por VIN" se filtra la tabla, como antes
                return;
            }
            buscarNuevo();
        }, 250);
    }

    function volverAlModo() {
        ultima = null;
        if (typeof renderizarModoActual === 'function') renderizarModoActual();
    }

    async function buscarNuevo() {
        const q = qInput.value.trim();
        const f = filtros();
        if (q.length < 2 && !hayFiltros(f)) { volverAlModo(); return; }
        if (typeof modoActual !== 'undefined' && modoActual !== 'arbol' && typeof cambiarModo === 'function') {
            cambiarModo('arbol');
        }
        contenido.innerHTML = '<div class="vacio">Buscando…</div>';
        await cargarPagina(q, f, 1, false);
    }

    async function cargarPagina(q, f, pagina, agregar) {
        if (controlador) controlador.abort();
        controlador = new AbortController();
        const params = parametros(q, f, pagina);
        try {
            const resp = await fetch('/api/buscar?' + params.toString(), { signal: controlador.signal });
            if (!resp.ok) throw new Error('Error en búsqueda');
            const data = await resp.json();
            ultima = { q, f, pagina: data.page, total: data.total, truncado: data.truncado, pages: data.pages, mostrados: 0 };
            pintar(data, agregar);
        } catch (e) {
            if (e.name === 'AbortError') return;
            contenido.innerHTML = `<div class="vacio">Error: ${e.message}</div>`;
        }
    }

    function resumenTexto(total, mostrados, truncado, f, q) {
        const partes = [];
        if (f.comercial) partes.push(f.comercial);
        if (f.modelo) partes.push('código ' + f.modelo);
        if (f.rama) partes.push(f.rama);
        if (f.solo_foto) partes.push('con foto');
        if (f.solo_diagrama) partes.push('con diagrama');
        const filtrosTxt = partes.length ? ` · ${partes.join(' · ')}` : '';
        const mas = truncado ? '+' : '';
        return `<b>${fmt(total)}${mas}</b> resultado${total === 1 ? '' : 's'} · mostrando ${fmt(mostrados)}${filtrosTxt}` +
            `<span class="res-leyenda"><span class="badge-mini img"></span>foto<span class="badge-mini diag"></span>diagrama</span>` +
            (truncado ? '<br>Hay demasiados resultados: escribe más texto o agrega filtros.' : '');
    }

    function etiquetaClase(clase) {
        return { subgrupo: 'Subgrupo', contenedor: 'Ensamble', hojas_c3d: 'Solo hojas', foto: 'Ensamble' }[clase] || '';
    }

    function abrirGruposDe(div) {
        let n = div.parentElement;
        while (n && n.id !== 'lista-vins') {
            if (n.classList && (n.classList.contains('modelo-grupo') || n.classList.contains('comercial-grupo'))) {
                n.classList.add('abierto');
            }
            n = n.parentElement;
        }
    }

    function itemVin(v) {
        const div = document.createElement('div');
        div.className = 'search-item-vin';
        const a = document.createElement('span');
        a.className = 'vin-codigo';
        a.textContent = '🚛 ' + v.vin;
        const b = document.createElement('span');
        b.className = 'vin-tag';
        b.textContent = (v.comercial ? v.comercial + ' · ' : '') + v.codigo_vehiculo;
        div.append(a, b);
        div.onclick = async () => {
            const vinDiv = document.querySelector(`.vin-item[data-vin="${CSS.escape(v.vin)}"]`);
            if (vinDiv) {
                abrirGruposDe(vinDiv);
                vinDiv.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
            await seleccionarVin(v.vin, vinDiv);
        };
        return div;
    }

    function itemParte(r) {
        const div = document.createElement('div');
        div.className = 'search-item';
        div.dataset.codigo = r.codigo;

        const top = document.createElement('div');
        top.className = 'search-item-top';
        const izq = document.createElement('span');
        if (r.tiene_imagen) { const b = document.createElement('span'); b.className = 'badge-mini img'; b.title = 'Tiene foto'; b.style.marginRight = '4px'; izq.appendChild(b); }
        if (r.tiene_diagrama) { const b = document.createElement('span'); b.className = 'badge-mini diag'; b.title = 'Tiene diagrama'; b.style.marginRight = '4px'; izq.appendChild(b); }
        izq.appendChild(document.createTextNode(r.nombre || '(sin nombre)'));
        const tag = etiquetaClase(r.clase);
        if (tag) { const t = document.createElement('span'); t.className = 'res-tag'; t.textContent = tag; izq.appendChild(t); }
        const cod = document.createElement('span');
        cod.className = 'tree-codigo';
        cod.textContent = r.codigo;
        top.append(izq, cod);

        const rama = document.createElement('div');
        rama.className = 'search-item-rama';
        const txt = document.createElement('span');
        txt.className = 'txt';
        const meta = [];
        if (r.rama_ejemplo) meta.push(r.rama_ejemplo);
        meta.push(`${fmt(r.num_modelos)} modelo${r.num_modelos === 1 ? '' : 's'}`);
        meta.push(`${fmt(r.num_vins)} VINs`);
        if (r.comerciales && r.comerciales.length) meta.push(r.comerciales.join(', '));
        txt.textContent = meta.join(' · ');
        txt.title = txt.textContent;
        rama.appendChild(txt);
        if (r.vin_ejemplo) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'res-arbol';
            btn.textContent = 'Ver en árbol →';
            btn.title = 'Abrir en el árbol del VIN ' + r.vin_ejemplo;
            btn.onclick = (ev) => { ev.stopPropagation(); irARama(r.vin_ejemplo, r.codigo); };
            rama.appendChild(btn);
        }

        div.append(top, rama);
        div.onclick = () => {
            document.querySelectorAll('#contenido-modo .search-item.activo').forEach((x) => x.classList.remove('activo'));
            div.classList.add('activo');
            mostrarDetalle(r.codigo);
        };
        return div;
    }

    function pintar(data, agregar) {
        let resumen, lista, vinsBox;
        if (!agregar) {
            contenido.innerHTML = '';
            resumen = document.createElement('div');
            resumen.className = 'res-resumen';
            vinsBox = document.createElement('div');
            lista = document.createElement('div');
            lista.className = 'res-lista';
            contenido.append(resumen, vinsBox, lista);
            (data.vins || []).forEach((v) => vinsBox.appendChild(itemVin(v)));
            if (!data.items.length && !(data.vins || []).length) {
                contenido.innerHTML = '<div class="vacio">Sin resultados.</div>';
                return;
            }
        } else {
            resumen = contenido.querySelector('.res-resumen');
            lista = contenido.querySelector('.res-lista');
            const viejo = contenido.querySelector('.res-mas');
            if (viejo) viejo.remove();
        }
        data.items.forEach((r) => lista.appendChild(itemParte(r)));
        const mostrados = lista.children.length;
        resumen.innerHTML = resumenTexto(data.total, mostrados, data.truncado, ultima.f, ultima.q);

        if (mostrados < data.total) {
            const mas = document.createElement('button');
            mas.type = 'button';
            mas.className = 'res-mas';
            mas.textContent = `Cargar más (${fmt(Math.min(POR_PAGINA, data.total - mostrados))} de ${fmt(data.total - mostrados)} restantes)`;
            mas.onclick = async () => {
                mas.disabled = true;
                mas.textContent = 'Cargando…';
                await cargarPagina(ultima.q, ultima.f, ultima.pagina + 1, true);
            };
            contenido.appendChild(mas);
        }
    }

    // ---------- limpiar ----------
    function quitarFiltros(buscar) {
        selCom.value = '';
        inpModelo.value = '';
        selRama.value = '';
        chkFoto.checked = false;
        chkDiag.checked = false;
        chk3d.checked = false;
        llenarModelos();
        marcarActivos();
        filtrarListaVins();
        if (buscar) disparar();
    }

    function limpiarTodo() {
        if (typeof limpiarAntiguo === 'function') limpiarAntiguo();   // vacía el buscador y deselecciona el VIN
        quitarFiltros(false);
        btnLimpiar.classList.remove('visible');
        ultima = null;
    }

    // ---------- eventos ----------
    qInput.addEventListener('input', disparar);
    chkFoto.addEventListener('change', disparar);
    chk3d.addEventListener('change', disparar);
    chkDiag.addEventListener('change', disparar);
    selRama.addEventListener('change', disparar);
    selCom.addEventListener('change', () => {
        llenarModelos();
        const comercial = catalogoFiltros.comerciales.find((c) => c.nombre === selCom.value);
        const m = norm(inpModelo.value.trim());
        if (comercial && m && !comercial.modelos.some((x) => norm(x.codigo).includes(m))) inpModelo.value = '';
        filtrarListaVins();
        disparar();
    });
    inpModelo.addEventListener('input', () => { filtrarListaVins(); disparar(); });
    el('f-limpiar').addEventListener('click', () => quitarFiltros(true));
    btnLimpiar.addEventListener('click', limpiarTodo);

    // reemplazos globales por si otro código llama a la versión antigua
    window.dispararBusqueda = disparar;
    window.buscar = () => buscarNuevo();
    window.limpiarBusqueda = limpiarTodo;

    // la lista de VINs se carga de forma asíncrona: reaplicar el filtro cuando aparezca
    const listaVins = el('lista-vins');
    if (listaVins && 'MutationObserver' in window) {
        new MutationObserver(() => { if (hayFiltros(filtros())) filtrarListaVins(); })
            .observe(listaVins, { childList: true });
    }

    cargarFiltros();
})();