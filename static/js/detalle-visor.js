/* static/js/detalle-visor.js — Ficha técnica, visor vectorial C3D con auto-foco en globo, búsqueda y tabla maestra */

let paginaBusquedaActual = 1;
let totalPaginasBusqueda = 1;
let maestroPag = 1, maestroTotal = 1;

let svgScale = 1, svgPanX = 0, svgPanY = 0, isPanning = false, startPanX = 0, startPanY = 0;
let _panMoved = false, _downClientX = 0, _downClientY = 0;
let subgrupoActivoModal = null;
let hojasDisponibles = [];
let hojaIndiceActual = 0;
let bomLaminaActual = [];
let mapaHotspotsActual = new Map();
let calloutSeleccionadoActual = '';
let filaBomSeleccionadaIdx = -1;
let instanciaCalloutIdx = 0;
let _buscandoHojaAlterna = false;

// ---------- BÚSQUEDA GENERAL ----------
async function inicializarFiltrosBusqueda() {
    try {
        const res = await fetch('/api/filtros');
        const d = await res.json();
        const selCom = $('#buscar-filtro-comercial');
        const selRama = $('#buscar-filtro-rama');

        (d.comerciales || []).forEach(c => {
            const valorLimpio = (c.nombre || '').split(' (')[0].trim();
            selCom.insertAdjacentHTML('beforeend', `<option value="${escHtml(valorLimpio)}">${escHtml(c.nombre)} (${c.n_vins} VINs)</option>`);
        });
        (d.ramas || []).forEach(r => {
            selRama.insertAdjacentHTML('beforeend', `<option value="${escHtml(r)}">${escHtml(r)}</option>`);
        });
    } catch (e) {
        console.error(e);
    }
}

let _omniAbortCtrl = null;
let _omniTimeout = null;

function cerrarOmnibarDropdown() {
    const dd = document.getElementById('omnibar-dropdown');
    if (dd) dd.style.display = 'none';
}

function debouncedBuscarGeneral() {
    const input = $('#buscador');
    const q = (input && input.value || '').trim();
    clearTimeout(_omniTimeout);
    if (q.length < 2) {
        cerrarOmnibarDropdown();
        return;
    }
    _omniTimeout = setTimeout(() => ejecutarAutocompletadoOmnibar(q), 160);
    if (modoActual === 'buscar') {
        clearTimeout(busquedaGeneralTimeout);
        busquedaGeneralTimeout = setTimeout(() => buscarPiezas(1), 320);
    }
}

async function ejecutarAutocompletadoOmnibar(q) {
    const dd = document.getElementById('omnibar-dropdown');
    if (!dd) return;
    if (_omniAbortCtrl) {
        try { _omniAbortCtrl.abort(); } catch (e) {}
    }
    _omniAbortCtrl = new AbortController();
    try {
        const res = await fetch(
            `/api/autocompletar?q=${encodeURIComponent(q)}&vin=${encodeURIComponent(vinActivo || '')}`,
            { signal: _omniAbortCtrl.signal }
        );
        if (!res.ok) return;
        const d = await res.json();
        const partes = d.partes || [];
        const vins = d.vins || [];

        if (!partes.length && !vins.length) {
            dd.innerHTML = `<div style="padding:12px; font-size:12px; color:var(--text-muted); text-align:center;">Sin coincidencias rápidas para «${escHtml(q)}». Pulsa <b>Enter</b> para búsqueda profunda.</div>`;
            dd.style.display = 'block';
            return;
        }

        let html = '';
        if (vins.length) {
            html += `<div class="omni-section-label">Vehículos en Flota</div>`;
            html += vins.map(v => `
                <div class="omni-item" onclick="cerrarOmnibarDropdown(); cargarVinDirecto('${escHtml(v.vin)}')">
                    <div class="omni-thumb" style="background:rgba(59,130,246,0.12); color:#60a5fa; font-size:15px;">🚛</div>
                    <div style="flex:1; min-width:0;">
                        <div style="font-weight:700; font-size:12px; color:var(--text-primary);">${escHtml(v.modelo)} ${v.placa ? `<span class="vspec-placa" style="margin-left:4px;">${escHtml(v.placa)}</span>` : ''}</div>
                        <div style="font-family:var(--font-mono); font-size:10.5px; color:var(--text-muted);">${escHtml(v.vin)} · ${escHtml(v.codigo_vehiculo)}</div>
                    </div>
                    <span style="font-size:11px; color:var(--amber-400); font-weight:700;">Abrir VIN →</span>
                </div>
            `).join('');
        }

        if (partes.length) {
            html += `<div class="omni-section-label">Repuestos y Ensambles Sugeridos</div>`;
            html += partes.map(p => {
                const stkPill = (p.stock != null && p.stock > 0)
                    ? `<span class="media-pill foto" style="font-size:9.5px;">📦 ${p.stock}</span>`
                    : '';
                const precioPill = (p.precio_pen != null && p.precio_pen > 0)
                    ? `<span style="font-family:var(--font-mono); font-size:10.5px; font-weight:700; color:var(--emerald-500);">S/ ${Number(p.precio_pen).toFixed(2)}</span>`
                    : '';
                return `
                    <div class="omni-item" onclick="cerrarOmnibarDropdown(); mostrarDetalle('${escHtml(p.codigo)}')">
                        <div class="omni-thumb">
                            ${p.foto_url
                                ? `<img src="${escHtml(p.foto_url)}" alt="OEM">`
                                : `<span style="font-size:9.5px; font-weight:700; color:#64748b;">OEM</span>`}
                        </div>
                        <div style="flex:1; min-width:0;">
                            <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                                <span style="font-family:var(--font-mono); font-weight:700; font-size:12px; color:var(--amber-400);">${escHtml(p.codigo)}</span>
                                ${p.compatible_vin_activo ? `<span class="media-pill foto" style="font-size:9.5px;">✓ Tu Chasis</span>` : ''}
                                ${p.tiene_plano ? `<span class="media-pill diag" style="font-size:9.5px;">SVG</span>` : ''}
                                ${stkPill}
                                ${precioPill}
                            </div>
                            <div style="font-size:12px; color:var(--text-primary); overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escHtml(p.nombre)}</div>
                        </div>
                        <span style="font-size:10.5px; color:var(--text-muted); flex-shrink:0;">${escHtml(p.rama)}</span>
                    </div>
                `;
            }).join('');
        }

        html += `
            <div style="border-top:1px solid var(--border-subtle); margin-top:4px; padding:6px 8px; display:flex; justify-content:space-between; align-items:center; font-size:11px; color:var(--amber-400); cursor:pointer; font-weight:600;"
                 onclick="cerrarOmnibarDropdown(); cambiarTab('buscar'); buscarPiezas(1);">
                <span>🔎 Ver todos los resultados en Búsqueda Global</span>
                <span style="font-family:var(--font-mono); font-size:10px; color:var(--text-muted);">Enter ↵</span>
            </div>
        `;
        dd.innerHTML = html;
        dd.style.display = 'block';
    } catch (e) {
        if (e && e.name === 'AbortError') return;
    }
}

async function buscarPiezas(pag = 1) {
    paginaBusquedaActual = pag;
    const q = $('#buscador').value.trim();
    const com = $('#buscar-filtro-comercial').value;
    const rama = $('#buscar-filtro-rama').value;
    const soloDiag = $('#buscar-check-diag').checked ? '1' : '0';
    const soloFoto = $('#buscar-check-foto').checked ? '1' : '0';
    const tbody = $('#buscar-tbody');

    tbody.innerHTML = '<tr><td colspan="6" class="placeholder-box">Consultando catálogo en Supabase...</td></tr>';

    try {
        const url = `/api/buscar?q=${encodeURIComponent(q)}&comercial=${encodeURIComponent(com)}&rama=${encodeURIComponent(rama)}&solo_diagrama=${soloDiag}&solo_foto=${soloFoto}&page=${pag}&per_page=50`;
        const res = await fetch(url);
        const d = await res.json();

        totalPaginasBusqueda = d.pages || 1;
        $('#buscar-contador').textContent = `${d.total.toLocaleString()} piezas encontradas · Página ${d.page} de ${totalPaginasBusqueda}`;
        $('#buscar-pagina-num').textContent = `Pág. ${d.page}`;
        $('#buscar-btn-prev').disabled = d.page <= 1;
        $('#buscar-btn-next').disabled = d.page >= totalPaginasBusqueda;

        const chipsBox = $('#buscar-vins-chips');
        const sugeridosBox = $('#buscar-vins-sugeridos');
        if (d.vins && d.vins.length) {
            chipsBox.innerHTML = d.vins.map(v => `
                <span class="chip-oem" style="background:var(--bg-elevated); color:#60a5fa;" onclick="cargarVinDirecto('${escHtml(v.vin)}')">
                    🚛 ${escHtml(v.vin)} (${escHtml(v.comercial || v.codigo_vehiculo)})
                </span>
            `).join('');
            sugeridosBox.style.display = 'block';
        } else {
            sugeridosBox.style.display = 'none';
        }

        if (!d.items || !d.items.length) {
            tbody.innerHTML = '<tr><td colspan="6" class="placeholder-box">No se encontraron piezas con esos criterios.</td></tr>';
            return;
        }

        tbody.innerHTML = d.items.map(p => {
            const thumb = p.foto_url
                ? `<img src="${escHtml(p.foto_url)}" loading="lazy" alt="OEM" style="width:36px; height:36px; object-fit:contain; background:#fff; border-radius:4px; border:1px solid var(--border-subtle); display:block;">`
                : `<div style="width:36px; height:36px; border-radius:4px; background:var(--bg-elevated); border:1px solid var(--border-subtle); display:flex; align-items:center; justify-content:center; font-size:9px; color:var(--text-muted); font-weight:700;">OEM</div>`;
            const stockHtml = (p.stock != null && p.stock > 0)
                ? `<span class="media-pill foto" title="Disponible en almacén">📦 ${p.stock}</span> `
                : '';
            const precioHtml = (p.precio_pen != null && p.precio_pen > 0)
                ? `<span style="font-family:var(--font-mono); font-weight:700; color:var(--emerald-500); margin-right:4px;">S/ ${Number(p.precio_pen).toFixed(2)}</span>`
                : '';
            return `
                <tr onclick="mostrarDetalle('${escHtml(p.codigo)}')">
                    <td>${thumb}</td>
                    <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400);">${escHtml(p.codigo)}</td>
                    <td style="font-weight:500;">${escHtml(p.nombre || '—')}</td>
                    <td style="font-size:11px; color:var(--text-muted);">${escHtml(p.rama_ejemplo || '—')}</td>
                    <td style="font-size:11px;">
                        ${precioHtml}${stockHtml}${p.tiene_diagrama ? '<span class="media-pill diag">SVG</span> ' : ''}${(!p.foto_url && p.tiene_imagen) ? '<span class="media-pill foto">FOTO</span> ' : ''}
                        <span style="color:var(--text-secondary);">${escHtml((p.comerciales || []).slice(0, 2).join(', '))}${(p.comerciales || []).length > 2 ? '...' : ''}</span>
                    </td>
                    <td style="text-align:center; white-space:nowrap;">
                        <button type="button" class="btn-copy">Ver</button>
                        <button type="button" class="btn-action-primary" style="padding:3px 8px;" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(p.nombre || '')}" data-foto="${escHtml(p.foto_url || '')}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom, 1, null, this.dataset.foto)">+ Pedido</button>
                    </td>
                </tr>
            `;
        }).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="6" class="placeholder-box">Error al consultar el catálogo.</td></tr>';
    }
}

function cambiarPaginaBusqueda(delta) {
    const nueva = paginaBusquedaActual + delta;
    if (nueva >= 1 && nueva <= totalPaginasBusqueda) buscarPiezas(nueva);
}

// ---------- TABLA MAESTRA (84k) ----------
async function inicializarFiltrosMaestro() {
    try {
        const res = await fetch('/api/maestro/filtros');
        const d = await res.json();
        d.divisiones.forEach(v => $('#maestro-filtro-division').insertAdjacentHTML('beforeend', `<option value="${escHtml(v)}">${escHtml(v)}</option>`));
        d.modelos_bj.forEach(v => $('#maestro-filtro-bj').insertAdjacentHTML('beforeend', `<option value="${escHtml(v)}">${escHtml(v)}</option>`));
    } catch (e) { console.error(e); }
}

function debouncedBuscarMaestro() {
    clearTimeout(buscarTimeout);
    buscarTimeout = setTimeout(() => buscarMaestro(1), 300);
}

async function buscarMaestro(pag = 1) {
    maestroPag = pag;
    const q = $('#maestro-busqueda').value;
    const div = $('#maestro-filtro-division').value;
    const bj = $('#maestro-filtro-bj').value;
    const tbody = $('#maestro-tbody');

    tbody.innerHTML = '<tr><td colspan="7" class="placeholder-box">Consultando padrón maestro en Supabase...</td></tr>';

    try {
        const res = await fetch(`/api/maestro/buscar?page=${pag}&per_page=50&q=${encodeURIComponent(q)}&division=${encodeURIComponent(div)}&modelo_bj=${encodeURIComponent(bj)}`);
        const data = await res.json();

        maestroTotal = data.pages || 1;
        $('#maestro-contador').textContent = `Total: ${data.total.toLocaleString()} registros · 50 por página`;
        $('#maestro-pagina-num').textContent = `Pág. ${data.page} de ${maestroTotal}`;
        $('#maestro-btn-prev').disabled = data.page <= 1;
        $('#maestro-btn-next').disabled = data.page >= maestroTotal;

        tbody.innerHTML = data.items.map(r => `
            <tr>
                <td style="font-family:var(--font-mono); font-weight:600; color:${r.vin ? '#60a5fa' : '#64748b'}">${escHtml(r.vin || 'Sin VIN')}</td>
                <td>${escHtml(r.estado_vin || 'N/A')}</td>
                <td style="color:var(--amber-400); font-weight:700;">${escHtml(r.modelo_bj || '—')}</td>
                <td>${escHtml(r.division || '—')}</td>
                <td>${escHtml(r.linea_producto_es || '—')}</td>
                <td style="font-family:var(--font-mono);">${escHtml(r.id_producto || '—')}</td>
                <td style="text-align:center;">
                    ${r.tiene_catalogo_epc && r.vin ? `
                        <button class="btn-copy" style="background:var(--blue-500); color:#fff; border-color:var(--blue-500);" onclick="cargarVinDirecto('${escHtml(r.vin)}')">Ver EPC</button>
                    ` : '<span style="color:#555; font-size:11px;">Solo Maestro</span>'}
                </td>
            </tr>
        `).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="7" class="placeholder-box">Error al cargar datos.</td></tr>';
    }
}

function cambiarPaginaMaestro(delta) {
    const p = maestroPag + delta;
    if (p >= 1 && p <= maestroTotal) buscarMaestro(p);
}

// ---------- DETALLE DE PIEZA Y GALERÍA ----------
let _detalleReqToken = 0;
let _detalleAbortCtrl = null;

function limpiarPanelDetalle(mensaje = '') {
    _detalleReqToken++;
    if (_detalleAbortCtrl) {
        try { _detalleAbortCtrl.abort(); } catch (e) {}
        _detalleAbortCtrl = null;
    }
    parteActiva = null;
    cerrarLightbox();
    cerrarModalC3D();
    const panel = document.getElementById('panel-detalle');
    if (panel) {
        const txt = mensaje || 'Selecciona un subgrupo o pieza para ver su ficha técnica, galería fotográfica y plano vectorial.';
        panel.innerHTML = `<div class="placeholder-box">${escHtml(txt)}</div>`;
    }
    sincronizarUrlEstado();
}

async function mostrarDetalle(codigo) {
    if (!codigo) return;
    const reqToken = ++_detalleReqToken;
    if (_detalleAbortCtrl) {
        try { _detalleAbortCtrl.abort(); } catch (e) {}
    }
    _detalleAbortCtrl = new AbortController();

    parteActiva = codigo;
    sincronizarUrlEstado();

    const panel = document.getElementById('panel-detalle');
    panel.innerHTML = '<div class="placeholder-box">Cargando especificaciones técnicas...</div>';

    try {
        const res = await fetch(
            `/api/parte/${encodeURIComponent(codigo)}?vin=${encodeURIComponent(vinActivo || '')}`,
            { signal: _detalleAbortCtrl.signal }
        );
        if (reqToken !== _detalleReqToken) return;
        if (!res.ok) {
            panel.innerHTML = '<div class="placeholder-box">No hay ficha técnica registrada para este código.</div>';
            return;
        }
        const p = await res.json();
        if (reqToken !== _detalleReqToken) return;
        const bomData = p.bom || [];
        window._bomDetalleActual = bomData;
        window._fichaFotosActual = {
            urls: p.imagen_urls || [],
            codigo: p.codigo,
            nombre: (p.nombres && p.nombres[0]) || 'Repuesto FOTON',
            callout: p.callout_pieza || ''
        };
        const nombrePrincipal = (p.nombres && p.nombres[0]) || 'Repuesto FOTON';
        const codPlano = p.subgrupo_codigo || p.codigo;
        const calloutPieza = p.callout_pieza || '';
        const viewPieza = p.view_pieza || '';

        const textoBtnPlano = calloutPieza
            ? `📐 Ubicar Globo #${escHtml(calloutPieza)} en Plano`
            : `📐 Abrir Plano y Despiece (${(p.diagramas || []).length})`;

        panel.innerHTML = `
            <div class="part-card-hero">
                <div style="display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:6px; gap:8px;">
                    <div>
                        <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                            <span class="part-oem-code">${escHtml(p.codigo)}</span>
                            ${calloutPieza ? `<span class="callout-badge" title="Número de globo en el diagrama">Globo #${escHtml(calloutPieza)}</span>` : ''}
                        </div>
                        <div style="font-size:14px; color:var(--text-primary); font-weight:600; margin-top:4px;">${escHtml(nombrePrincipal)}</div>
                    </div>
                    <div style="display:flex; gap:5px; flex-shrink:0;">
                        <button class="btn-copy" onclick="copiarTextoSeguro('${escHtml(p.codigo)}', 'OEM copiado')">Copiar</button>
                        <button class="btn-action-primary" style="padding:5px 10px;" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(nombrePrincipal)}" data-foto="${escHtml((p.imagen_urls && p.imagen_urls[0]) || '')}" onclick="agregarACotizacion(this.dataset.cod, this.dataset.nom, 1, null, this.dataset.foto)">+ Pedido</button>
                    </div>
                </div>
                <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-top:8px; font-size:11px; color:var(--text-secondary);">
                    ${p.rama ? `<span>Sistema: <b style="color:var(--text-primary);">${escHtml(p.rama)}</b></span>` : ''}
                    <button type="button" class="compat-pill-btn" onclick="abrirModalCompatibilidad('${escHtml(p.codigo)}')" title="Ver matriz completa de modelos Foton, series BJ y variantes compatibles">
                        🔄 ${Number(p.num_modelos || 0)} modelo${Number(p.num_modelos) === 1 ? '' : 's'} · ${Number(p.num_vins || 0).toLocaleString()} VINs ↗
                    </button>
                    ${vinActivo ? `<a href="#" style="color:#60a5fa; text-decoration:none; margin-left:auto; font-weight:600;" onclick="event.preventDefault(); enfocarCodigoEnArbol('${escHtml(p.codigo)}')">Ver en árbol ↵</a>` : ''}
                </div>
                <div id="detalle-stock-bar" style="margin-top:8px; padding-top:8px; border-top:1px dashed var(--border-subtle); display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; font-size:11.5px;">
                    <span style="color:var(--text-muted); font-size:11px;">Consultando stock y precio...</span>
                </div>
            </div>

            ${p.imagen_urls && p.imagen_urls.length ? `
                <div class="photo-gallery-box">
                    <div style="font-size:11px; text-transform:uppercase; color:var(--text-muted); margin-bottom:6px; display:flex; justify-content:space-between;">
                        <span>Galería Fotográfica Oficial</span>
                        <span style="color:var(--amber-400); font-family:var(--font-mono);">${p.imagen_urls.length} foto${p.imagen_urls.length === 1 ? '' : 's'}</span>
                    </div>
                    <div class="photo-main-frame" id="galeria-main-wrap" onclick="abrirLightboxFichaActual()">
                        <img id="galeria-main-img" src="${escHtml(p.imagen_urls[0])}" alt="Foto de pieza">
                    </div>
                    <div class="photo-carousel">
                        ${p.imagen_urls.map((u, i) => `
                            <div class="photo-thumb ${i === 0 ? 'active' : ''}" data-url="${escHtml(u)}" onclick="seleccionarFoto(this.dataset.url, this)">
                                <img src="${escHtml(u)}" alt="Miniatura">
                            </div>
                        `).join('')}
                    </div>
                </div>
            ` : ''}

            ${p.diagramas && p.diagramas.length ? `
                <div style="padding:14px 16px; border-bottom:1px solid var(--border-subtle);">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; gap:8px;">
                        <span style="font-size:11px; text-transform:uppercase; color:var(--text-muted);">
                            Plano Vectorial (${p.diagramas.length} hoja${p.diagramas.length === 1 ? '' : 's'})
                        </span>
                        <button class="btn-action-blueprint" onclick="abrirModalC3DConHojas('${escHtml(codPlano)}', '${escHtml(calloutPieza)}', '${escHtml(viewPieza)}', '${escHtml(p.codigo)}')">
                            ${textoBtnPlano}
                        </button>
                    </div>
                    <div style="background:#fff; border-radius:6px; padding:10px; display:flex; justify-content:center; cursor:pointer;" onclick="abrirModalC3DConHojas('${escHtml(codPlano)}', '${escHtml(calloutPieza)}', '${escHtml(viewPieza)}', '${escHtml(p.codigo)}')">
                        <img src="${escHtml(p.diagramas[0].url)}" style="max-width:100%; max-height:210px; object-fit:contain;" alt="Vista previa del plano">
                    </div>
                </div>
            ` : ''}

            ${p.piezas_comunes_es && p.piezas_comunes_es.length ? `
                <div style="padding:14px 16px; border-bottom:1px solid var(--border-subtle);">
                    <div style="font-size:11px; text-transform:uppercase; color:var(--emerald-500); font-weight:700; margin-bottom:8px;">
                        ⚡ Elementos de Fijación y Montaje Asociados
                    </div>
                    <div style="display:flex; flex-direction:column; gap:5px;">
                        ${p.piezas_comunes_es.map(h => {
                            const idxSep = h.indexOf(' - ');
                            const codH = idxSep > -1 ? h.slice(0, idxSep) : h;
                            const nomH = idxSep > -1 ? h.slice(idxSep + 3) : '';
                            return `
                                <div style="background:var(--bg-card); border:1px solid var(--border-subtle); padding:6px 8px; border-radius:4px; font-size:11.5px; display:flex; justify-content:space-between; align-items:center; cursor:pointer;" onclick="mostrarDetalle('${escHtml(codH)}')">
                                    <span>${escHtml(nomH)}</span>
                                    <span style="font-family:var(--font-mono); color:var(--emerald-500); font-weight:600;">${escHtml(codH)}</span>
                                </div>
                            `;
                        }).join('')}
                    </div>
                </div>
            ` : ''}

            <div style="padding:14px 16px;">
                <div style="font-size:11px; text-transform:uppercase; color:var(--amber-400); font-weight:700; margin-bottom:8px;">
                    📋 Despiece del Ensamble (${bomData.length} piezas)
                </div>
                ${bomData.length ? `
                    <table class="table-enterprise">
                        <thead>
                            <tr>
                                <th style="width:15%;"># Globo</th>
                                <th style="width:14%;">Foto</th>
                                <th style="width:31%;">Código OEM</th>
                                <th style="width:30%;">Nombre de Parte</th>
                                <th style="width:10%; text-align:center;">+</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${bomData.map((b, bIdx) => {
                                const esActual = (b.codigo_parte || '').toUpperCase() === p.codigo.toUpperCase();
                                const fList = (b.fotos_urls && b.fotos_urls.length) ? b.fotos_urls : (b.foto_url ? [b.foto_url] : []);
                                const thumbCelda = fList.length
                                    ? `<div class="bom-row-thumb-wrap" title="Clic para ampliar foto de ${escHtml(b.codigo_parte)} (${fList.length} foto${fList.length === 1 ? '' : 's'})" onclick="event.stopPropagation(); abrirLightboxBomDetalle(${bIdx})">
                                           <img src="${escHtml(fList[0])}" loading="lazy" alt="Foto OEM">
                                           ${fList.length > 1 ? `<span class="bom-row-thumb-count">${fList.length}</span>` : ''}
                                       </div>`
                                    : `<span class="bom-row-no-photo" title="Sin fotografía registrada">—</span>`;
                                return `
                                    <tr class="${esActual ? 'selected-bom-row' : ''}" onclick="mostrarDetalle('${escHtml(b.codigo_parte)}')">
                                        <td>
                                            <span class="callout-badge" title="Ver este globo en el plano" onclick="event.stopPropagation(); abrirModalC3DConHojas('${escHtml(codPlano)}', '${escHtml(b.callout)}', '${escHtml((b.vistas && b.vistas[0]) || b.view_id || '')}', '${escHtml(b.codigo_parte)}')">${escHtml(b.callout)}</span>
                                        </td>
                                        <td>${thumbCelda}</td>
                                        <td style="font-family:var(--font-mono); font-weight:600; color:var(--amber-400);">${escHtml(b.codigo_parte)}</td>
                                        <td style="font-size:11.5px;">${escHtml(b.nombre_parte)}</td>
                                        <td style="text-align:center;">
                                            <button class="btn-copy" style="padding:1px 6px; color:var(--amber-400);" data-cod="${escHtml(b.codigo_parte)}" data-nom="${escHtml(b.nombre_parte)}" data-cant="${escHtml(b.cantidad || '1')}" data-foto="${escHtml(fList[0] || '')}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant, null, this.dataset.foto)">+</button>
                                        </td>
                                    </tr>
                                `;
                            }).join('')}
                        </tbody>
                    </table>
                ` : '<div style="color:var(--text-muted); font-size:12px;">No hay piezas adicionales indexadas en este subgrupo.</div>'}
            </div>
        `;
        _cargarBarraStockDetalle(p.codigo);
    } catch (e) {
        if (e && e.name === 'AbortError') return;
        panel.innerHTML = `<div class="placeholder-box">Error al cargar detalle: ${escHtml(e.message)}</div>`;
    }
}

async function _cargarBarraStockDetalle(codigo) {
    const box = document.getElementById('detalle-stock-bar');
    if (!box || !codigo) return;
    try {
        const res = await fetch(`/api/inventario/consultar?codigos=${encodeURIComponent(codigo)}`);
        const d = await res.json();
        const inv = (d.inventario && d.inventario[codigo]) || null;
        if (typeof _inventarioCacheMemoria !== 'undefined' && inv) {
            _inventarioCacheMemoria[codigo] = inv;
        }
        const stk = inv ? inv.stock : null;
        const pPen = inv ? inv.precio_pen : 0;
        const pUsd = inv ? inv.precio_usd : 0;
        const ubi = inv ? (inv.ubicacion || '') : '';
        box.innerHTML = `
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                ${stk != null
                    ? (stk > 0
                        ? `<span class="media-pill foto">📦 Stock: ${stk} und</span>`
                        : `<span style="color:#f87171; font-weight:700; font-size:11px;">📦 Sin stock (0)</span>`)
                    : `<span style="color:var(--text-muted); font-size:11px;">📦 Stock / precio no asignado</span>`}
                ${pPen > 0 ? `<span style="font-family:var(--font-mono); font-weight:800; color:var(--emerald-500);">S/ ${Number(pPen).toFixed(2)}</span>` : ''}
                ${pUsd > 0 ? `<span style="font-family:var(--font-mono); color:var(--text-secondary);">US$ ${Number(pUsd).toFixed(2)}</span>` : ''}
                ${ubi ? `<span style="font-size:10.5px; color:var(--text-muted);">📍 ${escHtml(ubi)}</span>` : ''}
            </div>
            <button type="button" class="btn-copy" style="font-size:10.5px; padding:2px 7px;" onclick="abrirEditorRapidoPrecio('${escHtml(codigo)}')">✏️ Asignar Stock / Precio</button>
        `;
    } catch (e) {
        box.innerHTML = '';
    }
}

function abrirEditorRapidoPrecio(codigo) {
    const box = document.getElementById('detalle-stock-bar');
    if (!box) return;
    const prev = (typeof _inventarioCacheMemoria !== 'undefined' && _inventarioCacheMemoria[codigo]) || { stock: 0, precio_pen: 0, precio_usd: 0, ubicacion: '' };
    box.innerHTML = `
        <div style="display:grid; grid-template-columns:repeat(4, 1fr); gap:5px; width:100%;">
            <input type="number" id="ed-stk-cant" class="input-glass" style="padding:4px 6px; font-size:11px;" placeholder="Stock" value="${prev.stock || 0}">
            <input type="number" step="0.5" id="ed-stk-pen" class="input-glass" style="padding:4px 6px; font-size:11px;" placeholder="S/ Soles" value="${prev.precio_pen || ''}">
            <input type="number" step="0.5" id="ed-stk-usd" class="input-glass" style="padding:4px 6px; font-size:11px;" placeholder="US$ Dólar" value="${prev.precio_usd || ''}">
            <input type="text" id="ed-stk-ubi" class="input-glass" style="padding:4px 6px; font-size:11px;" placeholder="Ubicación" value="${escHtml(prev.ubicacion || '')}">
        </div>
        <div style="display:flex; gap:5px; margin-left:auto; margin-top:4px;">
            <button type="button" class="btn-copy" onclick="_cargarBarraStockDetalle('${escHtml(codigo)}')">Cancelar</button>
            <button type="button" class="btn-action-primary" style="padding:3px 9px;" onclick="guardarEditorRapidoPrecio('${escHtml(codigo)}')">💾 Guardar</button>
        </div>
    `;
}

async function guardarEditorRapidoPrecio(codigo) {
    const payload = {
        codigo_parte: codigo,
        stock: parseInt((document.getElementById('ed-stk-cant') || {}).value) || 0,
        precio_pen: parseFloat((document.getElementById('ed-stk-pen') || {}).value) || 0,
        precio_usd: parseFloat((document.getElementById('ed-stk-usd') || {}).value) || 0,
        ubicacion: ((document.getElementById('ed-stk-ubi') || {}).value || '').trim()
    };
    try {
        const res = await fetch('/api/inventario/guardar-item', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        if (res.ok) {
            mostrarToast(`Stock y precio guardados para ${codigo}`, 'success');
            await _cargarBarraStockDetalle(codigo);
        }
    } catch (e) {
        mostrarToast('No se pudo guardar el precio', 'error');
    }
}

function seleccionarFoto(url, thumbEl) {
    const main = document.getElementById('galeria-main-img');
    if (main && main.src !== url) {
        main.style.opacity = '0.25';
        main.style.transition = 'opacity 0.15s ease';
        main.onload = () => { main.style.opacity = '1'; };
        main.onerror = () => { main.style.opacity = '1'; };
        main.src = url;
    }
    $$('.photo-thumb').forEach(t => t.classList.remove('active'));
    if (thumbEl) thumbEl.classList.add('active');
}

// ============================================================================
// MOTOR CAD VECTORIAL C3D: INDEXACIÓN CORTONA2D (<a vm2d:name>), ZOOM Y HUD
// ============================================================================
function _normCallout(val) {
    const s = String(val == null ? '' : val).trim();
    if (!s) return '';
    if (/^\d+$/.test(s)) return String(parseInt(s, 10));
    return s.toUpperCase();
}

function _extraerTokensCallout(raw) {
    const txt = String(raw || '').trim();
    if (!txt) return [];
    // Soporta globos simples ("25") y compuestos ("25/32", "18/38", "/39", "12,14", "5-6")
    const partes = txt.split(/[\/,;&\s]+/).map(x => x.replace(/^[(\[]+|[)\].]+$/g, '').trim()).filter(Boolean);
    const out = [];
    for (const p of partes) {
        if (/^\d{1,4}[A-Za-z]?$/.test(p)) {
            const k = _normCallout(p);
            if (k && !out.includes(k)) out.push(k);
        }
    }
    return out;
}

function obtenerViewBoxSvg(svg) {
    if (!svg) return { x: 0, y: 0, width: 911, height: 590 };
    try {
        if (svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.width > 0 && svg.viewBox.baseVal.height > 0) {
            const b = svg.viewBox.baseVal;
            return { x: b.x, y: b.y, width: b.width, height: b.height };
        }
    } catch (e) {}
    const vbAttr = (svg.getAttribute('viewBox') || '').trim();
    if (vbAttr) {
        const nums = vbAttr.split(/[\s,]+/).map(Number);
        if (nums.length === 4 && nums[2] > 0 && nums[3] > 0 && nums.every(Number.isFinite)) {
            return { x: nums[0], y: nums[1], width: nums[2], height: nums[3] };
        }
    }
    const w = parseFloat(svg.getAttribute('width')) || 911;
    const h = parseFloat(svg.getAttribute('height')) || 590;
    svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
    return { x: 0, y: 0, width: w, height: h };
}

function _parsearTransformAttr(attrStr) {
    // Matriz identidad 2D [a, b, c, d, e, f]
    let m = [1, 0, 0, 1, 0, 0];
    if (!attrStr) return m;
    const mult = (m1, m2) => [
        m1[0] * m2[0] + m1[2] * m2[1],
        m1[1] * m2[0] + m1[3] * m2[1],
        m1[0] * m2[2] + m1[2] * m2[3],
        m1[1] * m2[2] + m1[3] * m2[3],
        m1[0] * m2[4] + m1[2] * m2[5] + m1[4],
        m1[1] * m2[4] + m1[3] * m2[5] + m1[5],
    ];
    const re = /(matrix|translate|scale)\s*\(([^)]+)\)/gi;
    let match;
    while ((match = re.exec(attrStr)) !== null) {
        const fn = match[1].toLowerCase();
        const vals = match[2].trim().split(/[\s,]+/).map(Number);
        if (fn === 'matrix' && vals.length >= 6) {
            m = mult(m, vals.slice(0, 6));
        } else if (fn === 'translate') {
            m = mult(m, [1, 0, 0, 1, vals[0] || 0, vals[1] || 0]);
        } else if (fn === 'scale') {
            const sx = vals[0] ?? 1;
            const sy = vals.length > 1 ? vals[1] : sx;
            m = mult(m, [sx, 0, 0, sy, 0, 0]);
        }
    }
    return m;
}

function _matrizAcumuladaHaciaSvg(svg, elem) {
    const mult = (m1, m2) => [
        m1[0] * m2[0] + m1[2] * m2[1],
        m1[1] * m2[0] + m1[3] * m2[1],
        m1[0] * m2[2] + m1[2] * m2[3],
        m1[1] * m2[2] + m1[3] * m2[3],
        m1[0] * m2[4] + m1[2] * m2[5] + m1[4],
        m1[1] * m2[4] + m1[3] * m2[5] + m1[5],
    ];
    let total = [1, 0, 0, 1, 0, 0];
    let cur = elem;
    while (cur && cur !== svg && cur.nodeType === 1) {
        let localM = null;
        try {
            if (cur.transform && cur.transform.baseVal && cur.transform.baseVal.numberOfItems > 0) {
                const cons = cur.transform.baseVal.consolidate();
                if (cons && cons.matrix) {
                    const mx = cons.matrix;
                    localM = [mx.a, mx.b, mx.c, mx.d, mx.e, mx.f];
                }
            }
        } catch (e) {}
        if (!localM) {
            const tAttr = cur.getAttribute('transform');
            if (tAttr) localM = _parsearTransformAttr(tAttr);
        }
        if (localM) total = mult(localM, total);
        cur = cur.parentNode;
    }
    return total;
}

function _cajaDesdePathD(dStr) {
    if (!dStr) return null;
    // Extrae pares numéricos en comandos absolutos M/L/C típicos de Cortona2D
    const tokens = dStr.match(/[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?/gi);
    if (!tokens) return null;
    let cmd = 'M', cx = 0, cy = 0;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    const regPt = (px, py) => {
        if (!Number.isFinite(px) || !Number.isFinite(py)) return;
        if (px < minX) minX = px;
        if (py < minY) minY = py;
        if (px > maxX) maxX = px;
        if (py > maxY) maxY = py;
    };
    let i = 0;
    while (i < tokens.length) {
        const tk = tokens[i];
        if (/^[A-Za-z]$/.test(tk)) {
            cmd = tk;
            i++;
            if (cmd === 'Z' || cmd === 'z') continue;
        }
        if (cmd === 'M' || cmd === 'L' || cmd === 'T') {
            cx = parseFloat(tokens[i++]); cy = parseFloat(tokens[i++]);
            regPt(cx, cy);
            if (cmd === 'M') cmd = 'L';
        } else if (cmd === 'm' || cmd === 'l' || cmd === 't') {
            cx += parseFloat(tokens[i++]); cy += parseFloat(tokens[i++]);
            regPt(cx, cy);
            if (cmd === 'm') cmd = 'l';
        } else if (cmd === 'H') {
            cx = parseFloat(tokens[i++]); regPt(cx, cy);
        } else if (cmd === 'h') {
            cx += parseFloat(tokens[i++]); regPt(cx, cy);
        } else if (cmd === 'V') {
            cy = parseFloat(tokens[i++]); regPt(cx, cy);
        } else if (cmd === 'v') {
            cy += parseFloat(tokens[i++]); regPt(cx, cy);
        } else if (cmd === 'C') {
            regPt(parseFloat(tokens[i++]), parseFloat(tokens[i++]));
            regPt(parseFloat(tokens[i++]), parseFloat(tokens[i++]));
            cx = parseFloat(tokens[i++]); cy = parseFloat(tokens[i++]);
            regPt(cx, cy);
        } else if (cmd === 'c') {
            regPt(cx + parseFloat(tokens[i++]), cy + parseFloat(tokens[i++]));
            regPt(cx + parseFloat(tokens[i++]), cy + parseFloat(tokens[i++]));
            cx += parseFloat(tokens[i++]); cy += parseFloat(tokens[i++]);
            regPt(cx, cy);
        } else {
            i++;
        }
    }
    if (!Number.isFinite(minX) || !Number.isFinite(minY)) return null;
    return { x: minX, y: minY, width: Math.max(maxX - minX, 2), height: Math.max(maxY - minY, 2) };
}

function calcularCajaEnViewBox(svg, elem) {
    if (!svg || !elem) return null;
    let localBox = null;
    try {
        if (typeof elem.getBBox === 'function') {
            const b = elem.getBBox();
            if (b && Number.isFinite(b.x) && Number.isFinite(b.y) && (b.width > 0 || b.height > 0)) {
                localBox = { x: b.x, y: b.y, width: Math.max(b.width, 2), height: Math.max(b.height, 2) };
            }
        }
    } catch (e) {}

    const tag = (elem.localName || elem.tagName || '').toLowerCase();
    if (!localBox && tag === 'path') {
        localBox = _cajaDesdePathD(elem.getAttribute('d'));
    }
    if (!localBox && (elem.hasAttribute('x') || elem.hasAttribute('cx'))) {
        const x = parseFloat(elem.getAttribute('x') || elem.getAttribute('cx') || '0');
        const y = parseFloat(elem.getAttribute('y') || elem.getAttribute('cy') || '0');
        const w = parseFloat(elem.getAttribute('width') || elem.getAttribute('r') || '12');
        const h = parseFloat(elem.getAttribute('height') || elem.getAttribute('r') || '12');
        localBox = { x, y: tag === 'text' ? y - h : y, width: Math.max(w, 4), height: Math.max(h, 4) };
    }
    if (!localBox) return null;

    const m = _matrizAcumuladaHaciaSvg(svg, elem);
    const esquinas = [
        [localBox.x, localBox.y],
        [localBox.x + localBox.width, localBox.y],
        [localBox.x + localBox.width, localBox.y + localBox.height],
        [localBox.x, localBox.y + localBox.height],
    ].map(([px, py]) => [
        m[0] * px + m[2] * py + m[4],
        m[1] * px + m[3] * py + m[5],
    ]);

    const xs = esquinas.map(p => p[0]);
    const ys = esquinas.map(p => p[1]);
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    const w = Math.max(maxX - minX, 4);
    const h = Math.max(maxY - minY, 4);
    return { x: minX, y: minY, w, h, cx: minX + w / 2, cy: minY + h / 2 };
}

function indexarHotspotsSvg(svg) {
    const mapa = new Map();
    if (!svg) return mapa;

    obtenerViewBoxSvg(svg);
    if (!svg.getAttribute('preserveAspectRatio')) {
        svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    }

    const registrar = (calloutKey, anchorEl, shapeEl, fuente) => {
        if (!calloutKey) return;
        const caja = calcularCajaEnViewBox(svg, shapeEl || anchorEl);
        if (!caja) return;
        if (!mapa.has(calloutKey)) mapa.set(calloutKey, []);
        const lista = mapa.get(calloutKey);
        // Evitar duplicados exactos en la misma coordenada (<2 unidades de distancia)
        if (lista.some(it => Math.hypot(it.cx - caja.cx, it.cy - caja.cy) < 2.5)) return;
        lista.push({ callout: calloutKey, el: anchorEl, shapeEl: shapeEl || anchorEl, fuente, ...caja });
    };

    // CAPA 1 (PRIORIDAD MÁXIMA): Nodos <a> nativos de ParallelGraphics Cortona2D (vm2d:name / name)
    svg.querySelectorAll('a').forEach(a => {
        const raw = (
            a.getAttribute('data-vm2d-callout') ||
            a.getAttribute('vm2d:name') ||
            a.getAttributeNS('http://www.cortona3d.com/vm2d', 'name') ||
            a.getAttribute('name') ||
            a.getAttribute('xlink:title') ||
            ''
        ).trim();
        const tokens = _extraerTokensCallout(raw);
        if (!tokens.length) return;
        const shape = a.querySelector('path, rect, circle, ellipse, polygon, polyline, text') || a;
        shape.style.pointerEvents = 'all';
        shape.style.cursor = 'pointer';
        a.style.cursor = 'pointer';
        a.setAttribute('data-epc-callouts', tokens.join(','));
        tokens.forEach(tk => registrar(tk, a, shape, 'cortona_a'));
    });

    // CAPA 2: Contenedores explícitos [id*="callout"], [id*="hotspot"], [data-callout], [data-item]
    svg.querySelectorAll('[id*="callout" i], [id*="hotspot" i], [data-callout], [data-item]').forEach(c => {
        const idRaw = (c.getAttribute('data-callout') || c.getAttribute('data-item') || c.getAttribute('id') || '').trim();
        const m = idRaw.match(/(?:^|[_\-\s])(\d{1,4}[A-Za-z]?)$/);
        if (!m) return;
        const tk = _normCallout(m[1]);
        if (tk && !mapa.has(tk)) {
            const shape = c.querySelector('text, tspan, path, rect, circle') || c;
            c.style.cursor = 'pointer';
            c.setAttribute('data-epc-callouts', tk);
            registrar(tk, c, shape, 'grupo_id');
        }
    });

    // CAPA 3 (FALLBACK VECTORIAL): Etiquetas <text> y <tspan> para globos simples o compuestos (ej. "18/38")
    svg.querySelectorAll('text, tspan').forEach(t => {
        if (t.tagName.toLowerCase() === 'text' && t.querySelector('tspan')) return;
        const raw = (t.textContent || '').trim();
        if (!raw || raw.length > 14) return;
        const tokens = _extraerTokensCallout(raw);
        if (!tokens.length) return;
        t.style.cursor = 'pointer';
        t.setAttribute('data-epc-callouts', tokens.join(','));
        tokens.forEach(tk => {
            // Solo agregar de <text> si Cortona2D <a> no proveyó ya su rectángulo individual exacto
            if (!mapa.has(tk)) {
                registrar(tk, t, t, 'svg_text');
            }
        });
    });

    return mapa;
}

async function abrirModalC3DConHojas(codigoSubgrupo, calloutInicial = '', viewInicial = '', codigoOemPreferido = '') {
    subgrupoActivoModal = codigoSubgrupo;
    calloutSeleccionadoActual = '';
    filaBomSeleccionadaIdx = -1;
    instanciaCalloutIdx = 0;

    $('#modal-c3d-titulo').textContent = `Plano de Despiece · ${codigoSubgrupo}`;
    $('#modal-bom-tbody').innerHTML = '<tr><td colspan="5" class="placeholder-box">Cargando piezas...</td></tr>';
    $('#modal-sheet-wrap').style.display = 'none';
    const stripEl0 = $('#modal-bom-photo-strip');
    if (stripEl0) stripEl0.style.display = 'none';
    const statsPill = $('#modal-c3d-stats-pill');
    if (statsPill) statsPill.style.display = 'none';
    const buscadorInput = $('#modal-bom-search');
    if (buscadorInput) buscadorInput.value = '';
    const clearBtn = $('#modal-bom-search-clear');
    if (clearBtn) clearBtn.style.display = 'none';
    ocultarHudYTooltipSvg();

    const wrapper = $('#modal-svg-wrapper');
    wrapper.querySelectorAll('svg, .placeholder-box').forEach(n => n.remove());
    wrapper.insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#334155;">Cargando plano vectorial...</div>');
    $('#modal-c3d').classList.add('active');

    resetZoomSvg(false);

    try {
        const resHojas = await fetch(`/api/parte/${encodeURIComponent(codigoSubgrupo)}?vin=${encodeURIComponent(vinActivo || '')}`);
        const dataParte = await resHojas.json();
        hojasDisponibles = dataParte.diagramas || [];

        if (hojasDisponibles.length > 0) {
            const sel = $('#modal-sheet-select');
            sel.innerHTML = '';
            hojasDisponibles.forEach((h, idx) => {
                sel.insertAdjacentHTML('beforeend', `<option value="${idx}">${idx + 1}. ${escHtml(h.etiqueta || `Hoja ${idx + 1}`)}</option>`);
            });
            $('#modal-sheet-wrap').style.display = hojasDisponibles.length > 1 ? 'flex' : 'none';

            let idxElegido = 0;
            if (viewInicial) {
                const vLow = viewInicial.toLowerCase();
                const encontrado = hojasDisponibles.findIndex(h => (h.view_id || '').toLowerCase() === vLow);
                if (encontrado >= 0) idxElegido = encontrado;
            }
            sel.value = String(idxElegido);
            await cargarHojaEnModal(idxElegido, calloutInicial, codigoOemPreferido);
        } else {
            wrapper.querySelectorAll('svg, .placeholder-box').forEach(n => n.remove());
            wrapper.insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#000;">No hay planos SVG registrados para este ensamble.</div>');
        }
    } catch (e) {
        console.error('Error abriendo modal C3D:', e);
    }
}

async function cambiarHojaC3D(indice) {
    await cargarHojaEnModal(parseInt(indice, 10));
}

function navegarHojaDelta(delta) {
    if (!hojasDisponibles.length) return;
    const nuevo = (hojaIndiceActual + delta + hojasDisponibles.length) % hojasDisponibles.length;
    const sel = $('#modal-sheet-select');
    if (sel) sel.value = String(nuevo);
    cargarHojaEnModal(nuevo);
}

function ocultarHudYTooltipSvg() {
    const hud = $('#svg-selected-hud');
    if (hud) hud.style.display = 'none';
    const pCard = $('#svg-photo-card');
    if (pCard) pCard.style.display = 'none';
    const tt = $('#svg-hover-tooltip');
    if (tt) tt.style.display = 'none';
    const btnRec = $('#btn-svg-recentrar');
    if (btnRec) btnRec.style.display = 'none';
}

async function cargarHojaEnModal(indice, calloutPreseleccion = '', codigoOemPreferido = '') {
    hojaIndiceActual = indice;
    const hoja = hojasDisponibles[indice];
    if (!hoja) return;

    calloutSeleccionadoActual = '';
    filaBomSeleccionadaIdx = -1;
    instanciaCalloutIdx = 0;
    mapaHotspotsActual = new Map();
    bomLaminaActual = [];
    ocultarHudYTooltipSvg();
    resetZoomSvg(false);

    const wrapper = $('#modal-svg-wrapper');
    wrapper.querySelectorAll('svg, .placeholder-box').forEach(s => s.remove());
    wrapper.insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#334155;">Cargando lámina vectorial...</div>');
    $('#modal-bom-tbody').innerHTML = '<tr><td colspan="5" class="placeholder-box">Cargando piezas de la lámina...</td></tr>';

    try {
        const viewParam = encodeURIComponent(hoja.view_id || '');
        const codParam = encodeURIComponent(subgrupoActivoModal);
        const vinParam = encodeURIComponent(vinActivo || '');

        const [resSvg, resBom] = await Promise.all([
            fetch(hoja.url),
            fetch(`/api/bom/${codParam}?vin=${vinParam}&view_id=${viewParam}`),
        ]);
        const [svgText, dataBom] = await Promise.all([resSvg.text(), resBom.json()]);

        wrapper.querySelectorAll('svg, .placeholder-box').forEach(s => s.remove());

        const svgLimpio = sanitizarSvgTexto(svgText);
        if (svgLimpio) {
            svgLimpio.id = 'diagrama-svg-interactivo';
            wrapper.appendChild(svgLimpio);
            mapaHotspotsActual = indexarHotspotsSvg(svgLimpio);
            vincularEventosSvg(svgLimpio);
        } else {
            wrapper.insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#000;">No se pudo procesar el dibujo vectorial.</div>');
        }

        bomLaminaActual = dataBom.bom || [];
        const statsPill = $('#modal-c3d-stats-pill');
        if (statsPill) {
            const conFotoLamina = bomLaminaActual.filter(b => b.foto_url || (b.fotos_urls && b.fotos_urls.length)).length;
            const extraFotoTxt = conFotoLamina > 0 ? ` · 📸 ${conFotoLamina} con foto` : '';
            statsPill.textContent = `🎯 ${mapaHotspotsActual.size} globos interactivos${extraFotoTxt}`;
            statsPill.style.display = (mapaHotspotsActual.size > 0 || conFotoLamina > 0) ? 'inline-block' : 'none';
        }

        renderizarTiraFotosBomModal();
        renderizarTablaBomModal();

        if (calloutPreseleccion || codigoOemPreferido) {
            let kPre = _normCallout(calloutPreseleccion);
            if (!kPre && codigoOemPreferido) {
                const codUp0 = codigoOemPreferido.trim().toUpperCase();
                const hit0 = bomLaminaActual.find(b => (b.codigo_parte || '').trim().toUpperCase() === codUp0);
                if (hit0 && hit0.callout) kPre = _normCallout(hit0.callout);
            }
            // Si hay múltiples hojas y el globo pedido vive en otra lámina, saltar automáticamente
            if (kPre && !mapaHotspotsActual.has(kPre) && hojasDisponibles.length > 1 && !_buscandoHojaAlterna) {
                const otraIdx = await _buscarIndiceHojaConCallout(kPre, indice);
                if (otraIdx >= 0) {
                    _buscandoHojaAlterna = true;
                    const sel = $('#modal-sheet-select');
                    if (sel) sel.value = String(otraIdx);
                    await cargarHojaEnModal(otraIdx, kPre, codigoOemPreferido);
                    _buscandoHojaAlterna = false;
                    return;
                }
            }

            let idxFilaObjetivo = -1;
            if (codigoOemPreferido) {
                const codUp = codigoOemPreferido.trim().toUpperCase();
                idxFilaObjetivo = bomLaminaActual.findIndex(
                    b => (b.codigo_parte || '').trim().toUpperCase() === codUp && (!kPre || _normCallout(b.callout) === kPre)
                );
                if (idxFilaObjetivo < 0) {
                    idxFilaObjetivo = bomLaminaActual.findIndex(b => (b.codigo_parte || '').trim().toUpperCase() === codUp);
                }
            }
            if (idxFilaObjetivo < 0 && kPre) {
                idxFilaObjetivo = bomLaminaActual.findIndex(b => _normCallout(b.callout) === kPre);
            }
            const calloutFinal = idxFilaObjetivo >= 0 ? bomLaminaActual[idxFilaObjetivo].callout : (calloutPreseleccion || kPre);
            if (calloutFinal) {
                requestAnimationFrame(() => resaltarDesdeTabla(calloutFinal, idxFilaObjetivo, true));
            }
        }
    } catch (e) {
        console.error('Error cargando hoja y tabla:', e);
        $('#modal-bom-tbody').innerHTML = '<tr><td colspan="5" class="placeholder-box">Error al cargar piezas.</td></tr>';
    }
}

function renderizarTiraFotosBomModal() {
    const strip = $('#modal-bom-photo-strip');
    if (!strip) return;
    const itemsConFoto = bomLaminaActual
        .map((b, idx) => ({ b, idx }))
        .filter(x => (x.b.fotos_urls && x.b.fotos_urls.length) || x.b.foto_url);

    if (!itemsConFoto.length) {
        strip.style.display = 'none';
        strip.innerHTML = '';
        return;
    }

    strip.style.display = 'flex';
    strip.innerHTML = itemsConFoto.map(({ b, idx }) => {
        const u0 = (b.fotos_urls && b.fotos_urls[0]) || b.foto_url;
        const cStr = String(b.callout || '').trim();
        return `
            <div class="bom-strip-item" id="bom-strip-idx-${idx}" data-row-idx="${idx}"
                 title="Globo #${escHtml(cStr)} · ${escHtml(b.codigo_parte)} — ${escHtml(b.nombre_parte)} (clic para ubicar, doble clic para zoom)"
                 onclick="resaltarDesdeTabla('${escHtml(cStr)}', ${idx}, true)"
                 ondblclick="event.stopPropagation(); abrirLightboxPiezaModal(${idx})">
                <div class="strip-img-box">
                    <img src="${escHtml(u0)}" loading="lazy" alt="OEM">
                </div>
                <span class="strip-lbl">#${escHtml(cStr)}</span>
            </div>
        `;
    }).join('');
}

async function _buscarIndiceHojaConCallout(calloutNorm, excluirIdx) {
    for (let i = 0; i < hojasDisponibles.length; i++) {
        if (i === excluirIdx) continue;
        try {
            const r = await fetch(hojasDisponibles[i].url);
            if (!r.ok) continue;
            const txt = await r.text();
            const svgTmp = sanitizarSvgTexto(txt);
            if (!svgTmp) continue;
            // Escaneo ligero sobre atributos data-vm2d-callout y textos
            for (const a of svgTmp.querySelectorAll('a')) {
                const tks = _extraerTokensCallout(a.getAttribute('data-vm2d-callout') || a.getAttribute('name') || '');
                if (tks.includes(calloutNorm)) return i;
            }
            for (const t of svgTmp.querySelectorAll('text, tspan')) {
                if (_extraerTokensCallout(t.textContent || '').includes(calloutNorm)) return i;
            }
        } catch (e) {}
    }
    return -1;
}

function renderizarTablaBomModal() {
    const tbody = $('#modal-bom-tbody');
    const statusEl = $('#modal-bom-filter-status');
    const qRaw = (($('#modal-bom-search') && $('#modal-bom-search').value) || '').trim();
    const qLow = qRaw.toLowerCase();
    const qNorm = qRaw.replace(/[^A-Za-z0-9]/g, '').toUpperCase();

    if (!bomLaminaActual.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="placeholder-box">No se encontraron piezas registradas para esta lámina.</td></tr>';
        if (statusEl) statusEl.innerHTML = '<span>0 piezas en esta lámina</span>';
        return;
    }

    let visibles = 0;
    const calloutsCoincidentesFiltro = new Set();

    tbody.innerHTML = bomLaminaActual.map((b, idx) => {
        const cStr = String(b.callout || '').trim();
        const cNorm = _normCallout(cStr);
        const cod = String(b.codigo_parte || '').trim();
        const nom = String(b.nombre_parte || '').trim();
        const tieneHotspot = mapaHotspotsActual.has(cNorm);
        const fList = (b.fotos_urls && b.fotos_urls.length) ? b.fotos_urls : (b.foto_url ? [b.foto_url] : []);

        let pasaFiltro = true;
        if (qRaw) {
            const codClean = cod.replace(/[^A-Za-z0-9]/g, '').toUpperCase();
            pasaFiltro = (
                cStr.toLowerCase().includes(qLow) ||
                cNorm === _normCallout(qRaw) ||
                cod.toLowerCase().includes(qLow) ||
                (qNorm.length >= 2 && codClean.includes(qNorm)) ||
                nom.toLowerCase().includes(qLow)
            );
        }
        if (!pasaFiltro) return '';
        visibles++;
        if (qRaw && tieneHotspot) calloutsCoincidentesFiltro.add(cNorm);

        const badgeCls = tieneHotspot ? 'callout-badge' : 'callout-badge unmapped';
        const badgeTitle = tieneHotspot
            ? `Globo #${cStr} ubicado en plano (clic para enfocar)`
            : `Ítem #${cStr} sin globo dibujado en esta lámina`;

        const celdaFoto = fList.length
            ? `<div class="bom-row-thumb-wrap" title="🔍 Clic para ver en grande (${fList.length} foto${fList.length === 1 ? '' : 's'})" onclick="event.stopPropagation(); abrirLightboxPiezaModal(${idx})">
                   <img src="${escHtml(fList[0])}" loading="lazy" alt="Foto OEM">
                   ${fList.length > 1 ? `<span class="bom-row-thumb-count">${fList.length}</span>` : ''}
               </div>`
            : `<span class="bom-row-no-photo" title="Sin foto registrada">—</span>`;

        return `
            <tr id="bom-row-idx-${idx}" data-row-idx="${idx}" data-callout-norm="${escHtml(cNorm)}" onclick="resaltarDesdeTabla('${escHtml(cStr)}', ${idx}, true)">
                <td><span class="${badgeCls}" title="${escHtml(badgeTitle)}">${tieneHotspot ? '' : '○ '}${escHtml(cStr)}</span></td>
                <td>${celdaFoto}</td>
                <td style="font-family:var(--font-mono); font-weight:600; color:var(--amber-400);">
                    ${escHtml(cod)}
                    <button class="btn-copy" style="margin-left:5px; padding:1px 5px; font-size:9.5px;" title="Abrir ficha técnica completa" onclick="event.stopPropagation(); cerrarModalC3D(); mostrarDetalle('${escHtml(cod)}')">Ficha ↗</button>
                </td>
                <td>${escHtml(nom)}</td>
                <td style="white-space:nowrap;">
                    ${escHtml(b.cantidad || 1)}
                    <button class="btn-copy" style="margin-left:4px; padding:1px 5px; font-size:10px; color:var(--amber-400);" title="Agregar a Proforma" data-cod="${escHtml(cod)}" data-nom="${escHtml(nom)}" data-cant="${escHtml(b.cantidad || 1)}" data-foto="${escHtml(fList[0] || '')}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant, null, this.dataset.foto)">+</button>
                </td>
            </tr>
        `;
    }).join('');

    if (visibles === 0) {
        tbody.innerHTML = `<tr><td colspan="5" class="placeholder-box">Ninguna pieza de esta lámina coincide con «${escHtml(qRaw)}».</td></tr>`;
    }

    if (statusEl) {
        if (qRaw) {
            statusEl.innerHTML = `<span style="color:var(--amber-400); font-weight:600;">${visibles} coincidencia${visibles === 1 ? '' : 's'} de ${bomLaminaActual.length}</span><span>Enter para enfocar</span>`;
        } else {
            const conGlobo = bomLaminaActual.filter(b => mapaHotspotsActual.has(_normCallout(b.callout))).length;
            statusEl.innerHTML = `<span>${bomLaminaActual.length} piezas (${conGlobo} con globo activo en dibujo)</span>`;
        }
    }

    dibujarFiltroMultipleEnSvg(qRaw ? [...calloutsCoincidentesFiltro] : []);

    // Re-aplicar resaltado visual en tabla si había selección activa
    if (calloutSeleccionadoActual) {
        _marcarFilasSeleccionadas(calloutSeleccionadoActual, filaBomSeleccionadaIdx, false);
    }
}

function filtrarBomEnPlano(valor, limpiarInput = false) {
    const inp = $('#modal-bom-search');
    if (limpiarInput && inp) inp.value = '';
    const v = limpiarInput ? '' : valor;
    const clearBtn = $('#modal-bom-search-clear');
    if (clearBtn) clearBtn.style.display = v && v.trim() ? 'block' : 'none';
    renderizarTablaBomModal();
}

function manejarTeclasBuscadorPlano(ev) {
    if (ev.key === 'Enter') {
        ev.preventDefault();
        const primera = $('#modal-bom-tbody tr[data-row-idx]');
        if (primera) {
            const rIdx = parseInt(primera.dataset.rowIdx, 10);
            const item = bomLaminaActual[rIdx];
            if (item) resaltarDesdeTabla(item.callout, rIdx, true);
        }
    } else if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault();
        navegarFilaBomDelta(ev.key === 'ArrowDown' ? 1 : -1);
    }
}

function navegarFilaBomDelta(delta) {
    const filas = $$('#modal-bom-tbody tr[data-row-idx]');
    if (!filas.length) return;
    let posActual = filas.findIndex(tr => parseInt(tr.dataset.rowIdx, 10) === filaBomSeleccionadaIdx);
    if (posActual < 0) posActual = delta > 0 ? -1 : 0;
    const nuevaPos = Math.max(0, Math.min(filas.length - 1, posActual + delta));
    const rIdx = parseInt(filas[nuevaPos].dataset.rowIdx, 10);
    const item = bomLaminaActual[rIdx];
    if (item) resaltarDesdeTabla(item.callout, rIdx, true);
}

function _asegurarCapaSvg(svg, idCapa) {
    let g = svg.querySelector(`#${idCapa}`);
    if (!g) {
        g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        g.id = idCapa;
        g.style.pointerEvents = 'none';
        svg.appendChild(g);
    }
    return g;
}

function dibujarFiltroMultipleEnSvg(calloutKeys) {
    const svg = $('#modal-svg-wrapper svg');
    if (!svg) return;
    const layer = _asegurarCapaSvg(svg, 'epc-filter-layer');
    if (!calloutKeys || !calloutKeys.length) {
        layer.innerHTML = '';
        return;
    }
    const vb = obtenerViewBoxSvg(svg);
    const u = Math.max(vb.width, vb.height) / 900;
    const pad = 3.5 * u;
    const sw = 1.8 * u;

    const fragmentos = [];
    calloutKeys.forEach(k => {
        const pts = mapaHotspotsActual.get(k) || [];
        pts.forEach(pt => {
            fragmentos.push(
                `<rect x="${pt.x - pad}" y="${pt.y - pad}" width="${pt.w + pad * 2}" height="${pt.h + pad * 2}" rx="${3 * u}" fill="rgba(16, 185, 129, 0.22)" stroke="#10b981" stroke-width="${sw}" />`
            );
        });
    });
    layer.innerHTML = fragmentos.join('');
}

function _marcarFilasSeleccionadas(cNorm, rowIdxPreferido, hacerScroll = true) {
    $$('#modal-bom-tbody tr').forEach(r => {
        r.classList.remove('selected-bom-row', 'secondary-bom-match');
    });
    $$('#modal-bom-photo-strip .bom-strip-item').forEach(s => s.classList.remove('active'));
    let filaPrincipal = null;
    if (rowIdxPreferido >= 0) {
        filaPrincipal = document.getElementById(`bom-row-idx-${rowIdxPreferido}`);
        const stripItem = document.getElementById(`bom-strip-idx-${rowIdxPreferido}`);
        if (stripItem) {
            stripItem.classList.add('active');
            stripItem.scrollIntoView({ behavior: 'smooth', inline: 'nearest', block: 'nearest' });
        }
    }
    $$('#modal-bom-tbody tr[data-callout-norm]').forEach(tr => {
        if (tr.dataset.calloutNorm === cNorm) {
            if (!filaPrincipal) filaPrincipal = tr;
            if (tr === filaPrincipal) tr.classList.add('selected-bom-row');
            else tr.classList.add('secondary-bom-match');
        }
    });
    if (filaPrincipal && hacerScroll) {
        filaPrincipal.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
}

async function resaltarDesdeTabla(callout, rowIdx = -1, autoZoom = true) {
    const cStr = String(callout || '').trim();
    const cNorm = _normCallout(cStr);
    if (!cNorm) return;

    // Si el usuario vuelve a hacer clic en la misma pieza y existen varios globos iguales en el plano, ciclar entre instancias
    const puntosEnHoja = mapaHotspotsActual.get(cNorm) || [];
    if (
        cNorm === calloutSeleccionadoActual &&
        (rowIdx < 0 || rowIdx === filaBomSeleccionadaIdx) &&
        puntosEnHoja.length > 1
    ) {
        instanciaCalloutIdx = (instanciaCalloutIdx + 1) % puntosEnHoja.length;
    } else {
        instanciaCalloutIdx = 0;
    }

    calloutSeleccionadoActual = cNorm;
    if (rowIdx < 0) {
        rowIdx = bomLaminaActual.findIndex(b => _normCallout(b.callout) === cNorm);
    }
    filaBomSeleccionadaIdx = rowIdx;

    _marcarFilasSeleccionadas(cNorm, rowIdx, true);

    const svg = $('#modal-svg-wrapper svg');
    if (!svg) return;

    const radarLayer = _asegurarCapaSvg(svg, 'epc-radar-layer');

    // Si el globo NO existe en esta lámina: limpiar SIEMPRE cualquier radar viejo (nunca dejar otro globo marcado por error)
    if (!puntosEnHoja.length) {
        radarLayer.innerHTML = '';
        svg.querySelectorAll('.svg-callout-highlight').forEach(t => t.classList.remove('svg-callout-highlight'));

        if (hojasDisponibles.length > 1 && !_buscandoHojaAlterna) {
            const otraHoja = await _buscarIndiceHojaConCallout(cNorm, hojaIndiceActual);
            if (otraHoja >= 0) {
                mostrarToast(`Globo #${cStr} ubicado en Lámina ${otraHoja + 1}`, 'info');
                _buscandoHojaAlterna = true;
                const sel = $('#modal-sheet-select');
                if (sel) sel.value = String(otraHoja);
                const codOem = rowIdx >= 0 && bomLaminaActual[rowIdx] ? bomLaminaActual[rowIdx].codigo_parte : '';
                await cargarHojaEnModal(otraHoja, cStr, codOem);
                _buscandoHojaAlterna = false;
                return;
            }
        }
        actualizarHudSeleccionado(cStr, rowIdx, 0, 0);
        return;
    }

    const ptActivo = puntosEnHoja[instanciaCalloutIdx] || puntosEnHoja[0];
    dibujarRadarCadEnSvg(svg, puntosEnHoja, instanciaCalloutIdx, cStr);

    svg.querySelectorAll('.svg-callout-highlight').forEach(t => t.classList.remove('svg-callout-highlight'));
    if ((ptActivo.el.localName || '').toLowerCase() === 'text' || (ptActivo.el.localName || '').toLowerCase() === 'tspan') {
        ptActivo.el.classList.add('svg-callout-highlight');
    }

    actualizarHudSeleccionado(cStr, rowIdx, instanciaCalloutIdx + 1, puntosEnHoja.length);
    const btnRec = $('#btn-svg-recentrar');
    if (btnRec) btnRec.style.display = 'inline-block';

    if (autoZoom) {
        centrarCamaraEnPuntoViewBox(svg, ptActivo.cx, ptActivo.cy, Math.max(svgScale, 2.15));
    }
}

function dibujarRadarCadEnSvg(svg, puntos, idxFoco, etiquetaGlobo) {
    const radarLayer = _asegurarCapaSvg(svg, 'epc-radar-layer');
    const vb = obtenerViewBoxSvg(svg);
    const u = Math.max(vb.width, vb.height) / 900;

    const partesSvg = [];

    puntos.forEach((pt, idx) => {
        const esFoco = idx === idxFoco;
        const pad = (esFoco ? 4.5 : 3.2) * u;
        const rx = pt.x - pad;
        const ry = pt.y - pad;
        const rw = pt.w + pad * 2;
        const rh = pt.h + pad * 2;
        const radio = Math.max(rw, rh) * 0.85;
        const brk = Math.max(5 * u, Math.min(rw, rh) * 0.38);

        if (!esFoco) {
            // Instancias adicionales del mismo globo en la lámina
            partesSvg.push(`
                <rect x="${rx}" y="${ry}" width="${rw}" height="${rh}" rx="${3 * u}"
                      fill="rgba(245, 158, 11, 0.16)" stroke="#f59e0b" stroke-width="${1.8 * u}" stroke-dasharray="${3 * u},${2 * u}" />
            `);
            return;
        }

        const pillTxt = `#${etiquetaGlobo}`;
        const pillW = Math.max(20 * u, (pillTxt.length * 6.8 + 10) * u);
        const pillH = 14.5 * u;
        const pillX = pt.cx - pillW / 2;
        const pillY = Math.max(vb.y + 2 * u, ry - pillH - 4.5 * u);

        partesSvg.push(`
            <!-- Ondas sonar exteriores (NO tapan el número interior) -->
            <circle cx="${pt.cx}" cy="${pt.cy}" r="${radio}" fill="none" stroke="#f59e0b">
                <animate attributeName="r" values="${radio * 0.75};${radio * 2.35}" dur="1.35s" repeatCount="indefinite" />
                <animate attributeName="stroke-opacity" values="0.95;0" dur="1.35s" repeatCount="indefinite" />
                <animate attributeName="stroke-width" values="${2.8 * u};${0.5 * u}" dur="1.35s" repeatCount="indefinite" />
            </circle>
            <circle cx="${pt.cx}" cy="${pt.cy}" r="${radio}" fill="none" stroke="#fbbf24">
                <animate attributeName="r" values="${radio * 0.75};${radio * 2.35}" dur="1.35s" begin="0.45s" repeatCount="indefinite" />
                <animate attributeName="stroke-opacity" values="0.85;0" dur="1.35s" begin="0.45s" repeatCount="indefinite" />
                <animate attributeName="stroke-width" values="${2.4 * u};${0.4 * u}" dur="1.35s" begin="0.45s" repeatCount="indefinite" />
            </circle>

            <!-- Caja translúcida exacta sobre el rectángulo Cortona2D (el número queda 100% legible adentro) -->
            <rect x="${rx}" y="${ry}" width="${rw}" height="${rh}" rx="${3.2 * u}"
                  fill="rgba(245, 158, 11, 0.18)" stroke="#f59e0b" stroke-width="${2.1 * u}" />

            <!-- Escuadras de precisión CAD en las 4 esquinas -->
            <path d="M${rx - 2 * u},${ry + brk} L${rx - 2 * u},${ry - 2 * u} L${rx + brk},${ry - 2 * u}
                     M${rx + rw - brk},${ry - 2 * u} L${rx + rw + 2 * u},${ry - 2 * u} L${rx + rw + 2 * u},${ry + brk}
                     M${rx + rw + 2 * u},${ry + rh - brk} L${rx + rw + 2 * u},${ry + rh + 2 * u} L${rx + rw - brk},${ry + rh + 2 * u}
                     M${rx + brk},${ry + rh + 2 * u} L${rx - 2 * u},${ry + rh + 2 * u} L${rx - 2 * u},${ry + rh - brk}"
                  fill="none" stroke="#ea580c" stroke-width="${2.2 * u}" stroke-linecap="round" />

            <!-- Etiqueta flotante superior con el número exacto seleccionado -->
            <rect x="${pillX}" y="${pillY}" width="${pillW}" height="${pillH}" rx="${3.5 * u}"
                  fill="#0f172a" stroke="#f59e0b" stroke-width="${1.3 * u}" />
            <text x="${pt.cx}" y="${pillY + pillH * 0.74}" text-anchor="middle"
                  fill="#fbbf24" font-family="JetBrains Mono, monospace" font-weight="800" font-size="${9.5 * u}">${escHtml(pillTxt)}</text>
        `);
    });

    radarLayer.innerHTML = partesSvg.join('');
}

function actualizarHudSeleccionado(calloutStr, rowIdx, instActual, instTotal) {
    const hud = $('#svg-selected-hud');
    const pCard = $('#svg-photo-card');
    if (!hud) return;
    const idxReal = rowIdx >= 0 ? rowIdx : bomLaminaActual.findIndex(b => _normCallout(b.callout) === _normCallout(calloutStr));
    const item = idxReal >= 0 ? bomLaminaActual[idxReal] : null;
    const variantesMismoGlobo = bomLaminaActual
        .map((b, idx) => ({ b, idx }))
        .filter(x => _normCallout(x.b.callout) === _normCallout(calloutStr));

    if (!item) {
        if (pCard) pCard.style.display = 'none';
        hud.style.display = 'flex';
        hud.innerHTML = `
            <div>
                <span class="callout-badge">Globo #${escHtml(calloutStr)}</span>
                <span style="margin-left:8px; font-size:12px; color:var(--text-secondary);">Seleccionado directamente en el plano</span>
            </div>
        `;
        return;
    }

    const cod = item.codigo_parte || '';
    const nom = item.nombre_parte || '';
    const cant = item.cantidad || '1';
    const fotosLista = (item.fotos_urls && item.fotos_urls.length) ? item.fotos_urls : (item.foto_url ? [item.foto_url] : []);
    const fotoUrl = fotosLista[0] || '';

    // Tarjeta fotográfica flotante en la esquina superior derecha del plano C3D
    if (pCard) {
        if (fotosLista.length) {
            pCard.style.display = 'block';
            pCard.innerHTML = `
                <div class="svg-photo-card-head">
                    <span><b style="color:var(--amber-400);">#${escHtml(calloutStr)}</b> · <span style="font-family:var(--font-mono);">${escHtml(cod)}</span></span>
                    <span style="color:#94a3b8; font-family:var(--font-mono);">${fotosLista.length} foto${fotosLista.length === 1 ? '' : 's'}</span>
                </div>
                <div class="svg-photo-card-frame" onclick="abrirLightboxPiezaModal(${idxReal}, Number(this.dataset.fotoIdx || 0))" id="svg-photo-card-main-wrap" data-foto-idx="0" title="Clic para abrir foto en alta resolución">
                    <img id="svg-photo-card-main-img" src="${escHtml(fotoUrl)}" alt="Foto OEM">
                    <span class="svg-photo-zoom-pill">🔍 Clic ampliar</span>
                </div>
                ${fotosLista.length > 1 ? `
                    <div class="svg-photo-card-thumbs">
                        ${fotosLista.map((u, fIdx) => `
                            <img src="${escHtml(u)}" class="${fIdx === 0 ? 'active' : ''}" alt=" ángulo ${fIdx + 1}"
                                 onclick="event.stopPropagation(); cambiarFotoTarjetaPlano(this, '${escHtml(u)}', ${fIdx})"
                                 ondblclick="event.stopPropagation(); abrirLightboxPiezaModal(${idxReal}, ${fIdx})"
                                 title="Vista ${fIdx + 1} (doble clic para zoom)">
                        `).join('')}
                    </div>
                ` : ''}
            `;
        } else {
            pCard.style.display = 'none';
            pCard.innerHTML = '';
        }
    }

    const selectorInstancias = instTotal > 1
        ? `<button class="btn-copy" style="padding:2px 7px; font-size:10.5px; color:var(--amber-400); border-color:rgba(245,158,11,0.45);" onclick="resaltarDesdeTabla('${escHtml(calloutStr)}', ${idxReal}, true)" title="Este globo aparece ${instTotal} veces en el plano. Clic para ir al siguiente.">🎯 Ubicación ${instActual}/${instTotal} ↻</button>`
        : (instTotal === 0 ? `<span style="font-size:10.5px; color:#fca5a5;">○ Sin globo dibujado en esta vista</span>` : '');

    const posVar = variantesMismoGlobo.findIndex(x => x.idx === idxReal);
    const nextVarIdx = variantesMismoGlobo.length > 1 ? variantesMismoGlobo[(posVar + 1) % variantesMismoGlobo.length].idx : -1;
    const btnVariantes = variantesMismoGlobo.length > 1
        ? `<button class="btn-copy" style="padding:2px 7px; font-size:10.5px;" onclick="resaltarDesdeTabla('${escHtml(calloutStr)}', ${nextVarIdx}, false)" title="Cambiar entre variantes OEM que comparten este globo">Variante ${(posVar >= 0 ? posVar + 1 : 1)}/${variantesMismoGlobo.length} ⇄</button>`
        : '';

    hud.style.display = 'flex';
    hud.innerHTML = `
        <div style="display:flex; align-items:center; gap:9px; min-width:0; flex-wrap:wrap;">
            ${fotoUrl ? `<img class="hud-part-photo" src="${escHtml(fotoUrl)}" alt="Foto OEM" title="🔍 Clic para ver galería fotográfica en grande" onclick="abrirLightboxPiezaModal(${idxReal}, 0)">` : ''}
            <span class="callout-badge">#${escHtml(calloutStr)}</span>
            <span style="font-family:var(--font-mono); font-weight:800; font-size:13px; color:#fbbf24;">${escHtml(cod)}</span>
            <span style="font-size:12px; color:#f8fafc; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:270px;">${escHtml(nom)}</span>
            <span style="font-size:11px; color:#94a3b8;">Cant: <b style="color:#fff;">${escHtml(cant)}</b></span>
            ${selectorInstancias}
            ${btnVariantes}
        </div>
        <div style="display:flex; align-items:center; gap:6px; flex-shrink:0;">
            ${fotoUrl ? `<button class="btn-copy" style="color:#fbbf24; border-color:rgba(245,158,11,0.45);" onclick="abrirLightboxPiezaModal(${idxReal}, 0)">🔍 Zoom Foto</button>` : ''}
            <button class="btn-copy" onclick="copiarTextoSeguro('${escHtml(cod)}', 'Código OEM copiado')">Copiar</button>
            <button class="btn-copy" style="color:#93c5fd; border-color:rgba(59,130,246,0.4);" onclick="cerrarModalC3D(); mostrarDetalle('${escHtml(cod)}')">Ficha ↗</button>
            <button class="btn-action-primary" style="padding:5px 10px;" data-cod="${escHtml(cod)}" data-nom="${escHtml(nom)}" data-cant="${escHtml(cant)}" data-foto="${escHtml(fotoUrl)}" onclick="agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant, null, this.dataset.foto)">+ Pedido</button>
        </div>
    `;
}

function cambiarFotoTarjetaPlano(thumbEl, url, idx) {
    const img = document.getElementById('svg-photo-card-main-img');
    const wrap = document.getElementById('svg-photo-card-main-wrap');
    if (img) img.src = url;
    if (wrap) wrap.dataset.fotoIdx = String(idx);
    $$('#svg-photo-card .svg-photo-card-thumbs img').forEach(t => t.classList.remove('active'));
    if (thumbEl) thumbEl.classList.add('active');
}

function centrarCamaraEnPuntoViewBox(svg, targetVbX, targetVbY, escalaDeseada = 2.15) {
    const wrapper = $('#modal-svg-wrapper');
    if (!wrapper || !svg) return;

    const W = wrapper.clientWidth || wrapper.getBoundingClientRect().width;
    const H = wrapper.clientHeight || wrapper.getBoundingClientRect().height;
    if (!W || !H) return;

    const vb = obtenerViewBoxSvg(svg);
    // Escala base de preserveAspectRatio="xMidYMid meet" cuando svgScale = 1
    const fitScale = Math.min(W / vb.width, H / vb.height);
    const vbCenterX = vb.x + vb.width / 2;
    const vbCenterY = vb.y + vb.height / 2;

    const offsetUnscaledX = (targetVbX - vbCenterX) * fitScale;
    const offsetUnscaledY = (targetVbY - vbCenterY) * fitScale;

    const targetScale = Math.min(Math.max(1.35, escalaDeseada), 5.5);
    // Pequeño desplazamiento vertical (-18px) para dejar espacio libre a la barra HUD inferior
    svgScale = targetScale;
    svgPanX = -offsetUnscaledX * targetScale;
    svgPanY = -offsetUnscaledY * targetScale - 18;

    svg.style.transition = 'transform 0.32s cubic-bezier(0.22, 1, 0.36, 1)';
    aplicarTransformSvg();
    setTimeout(() => {
        if (svg) svg.style.transition = 'transform 0.05s ease-out';
    }, 340);
}

function recentrarCalloutActivo() {
    if (!calloutSeleccionadoActual) return;
    const pts = mapaHotspotsActual.get(calloutSeleccionadoActual) || [];
    const svg = $('#modal-svg-wrapper svg');
    if (!svg || !pts.length) return;
    const pt = pts[instanciaCalloutIdx] || pts[0];
    centrarCamaraEnPuntoViewBox(svg, pt.cx, pt.cy, 2.35);
}

function vincularEventosSvg(svg) {
    const wrapper = $('#modal-svg-wrapper');
    const hoverLayer = _asegurarCapaSvg(svg, 'epc-hover-layer');
    const tooltip = $('#svg-hover-tooltip');
    const vb = obtenerViewBoxSvg(svg);
    const u = Math.max(vb.width, vb.height) / 900;

    // Vincular hover y clic bidireccional sobre TODOS los globos indexados (Cortona2D <a> + <text>)
    mapaHotspotsActual.forEach((listaPts, cNorm) => {
        listaPts.forEach(pt => {
            const nodo = pt.el;
            nodo.addEventListener('mouseenter', ev => {
                if (isPanning) return;
                const pad = 3.2 * u;
                hoverLayer.innerHTML = `<rect x="${pt.x - pad}" y="${pt.y - pad}" width="${pt.w + pad * 2}" height="${pt.h + pad * 2}" rx="${3 * u}" fill="rgba(59, 130, 246, 0.18)" stroke="#3b82f6" stroke-width="${1.8 * u}" />`;
                if (tooltip) {
                    const coincidencias = bomLaminaActual.filter(b => _normCallout(b.callout) === cNorm);
                    if (coincidencias.length) {
                        const p0 = coincidencias[0];
                        const extra = coincidencias.length > 1 ? ` <span style="color:#93c5fd;">(+${coincidencias.length - 1} var.)</span>` : '';
                        const f0 = (p0.fotos_urls && p0.fotos_urls[0]) || p0.foto_url || '';
                        tooltip.innerHTML = `
                            <div style="display:flex; align-items:center; gap:8px;">
                                ${f0 ? `<img src="${escHtml(f0)}" style="width:42px; height:42px; object-fit:contain; background:#fff; border-radius:5px; border:1px solid var(--amber-500); flex-shrink:0;" alt="OEM">` : ''}
                                <div style="min-width:0;">
                                    <div><span class="callout-badge" style="padding:1px 5px; font-size:10px;">#${escHtml(p0.callout)}</span> <strong style="color:var(--amber-400); font-family:var(--font-mono); margin-left:4px;">${escHtml(p0.codigo_parte)}</strong>${extra}</div>
                                    <div style="color:#e2e8f0; margin-top:2px;">${escHtml(p0.nombre_parte)}</div>
                                </div>
                            </div>
                        `;
                    } else {
                        tooltip.innerHTML = `<span class="callout-badge" style="padding:1px 5px; font-size:10px;">Globo #${escHtml(cNorm)}</span> <span style="margin-left:5px; color:#cbd5e1;">Clic para seleccionar</span>`;
                    }
                    tooltip.style.display = 'block';
                    _posicionarTooltipSvg(ev, wrapper, tooltip);
                }
            });

            nodo.addEventListener('mousemove', ev => {
                if (tooltip && tooltip.style.display === 'block') {
                    _posicionarTooltipSvg(ev, wrapper, tooltip);
                }
            });

            nodo.addEventListener('mouseleave', () => {
                hoverLayer.innerHTML = '';
                if (tooltip) tooltip.style.display = 'none';
            });

            nodo.addEventListener('click', ev => {
                ev.preventDefault();
                ev.stopPropagation();
                if (_panMoved) return;
                // Si hay múltiples variantes en BOM con ese globo y ya estaba seleccionado, rotar entre ellas
                const filasMismo = bomLaminaActual
                    .map((b, idx) => ({ b, idx }))
                    .filter(x => _normCallout(x.b.callout) === cNorm);
                let targetRowIdx = filasMismo.length ? filasMismo[0].idx : -1;
                if (calloutSeleccionadoActual === cNorm && filasMismo.length > 1) {
                    const pos = filasMismo.findIndex(x => x.idx === filaBomSeleccionadaIdx);
                    targetRowIdx = filasMismo[(pos + 1) % filasMismo.length].idx;
                }
                const etiqueta = targetRowIdx >= 0 ? bomLaminaActual[targetRowIdx].callout : cNorm;
                // Al hacer clic directo en el dibujo NO forzamos re-zoom brusco si el usuario ya está mirando esa zona
                resaltarDesdeTabla(etiqueta, targetRowIdx, svgScale < 1.25);
            });
        });
    });

    wrapper.onmousedown = e => {
        if (e.target.closest('.svg-zoom-controls, .svg-selected-hud, .svg-photo-card, button')) return;
        isPanning = true;
        _panMoved = false;
        _downClientX = e.clientX;
        _downClientY = e.clientY;
        startPanX = e.clientX - svgPanX;
        startPanY = e.clientY - svgPanY;
    };

    window.onmousemove = e => {
        if (!isPanning) return;
        if (Math.hypot(e.clientX - _downClientX, e.clientY - _downClientY) > 4) {
            _panMoved = true;
        }
        svgPanX = e.clientX - startPanX;
        svgPanY = e.clientY - startPanY;
        aplicarTransformSvg();
    };

    window.onmouseup = () => {
        isPanning = false;
        setTimeout(() => { _panMoved = false; }, 30);
    };

    wrapper.ondblclick = e => {
        if (e.target.closest('.svg-zoom-controls, .svg-selected-hud, .svg-photo-card, a, text, tspan')) return;
        resetZoomSvg(false);
    };

    wrapper.onwheel = e => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.18 : 0.85;
        zoomSvgEnPunto(factor, e.clientX, e.clientY);
    };
}

function _posicionarTooltipSvg(ev, wrapper, tooltip) {
    const r = wrapper.getBoundingClientRect();
    const x = Math.min(Math.max(12, ev.clientX - r.left), Math.max(20, r.width - 280));
    const y = Math.min(Math.max(24, ev.clientY - r.top), Math.max(30, r.height - 70));
    tooltip.style.left = `${x}px`;
    tooltip.style.top = `${y}px`;
}

function zoomSvgEnPunto(factor, clientX, clientY) {
    const wrapper = $('#modal-svg-wrapper');
    if (!wrapper) return;
    const rect = wrapper.getBoundingClientRect();
    const mx = clientX - (rect.left + rect.width / 2);
    const my = clientY - (rect.top + rect.height / 2);

    const oldScale = svgScale;
    const newScale = Math.min(Math.max(0.4, oldScale * factor), 9);
    const ratio = newScale / oldScale;

    svgPanX = mx - (mx - svgPanX) * ratio;
    svgPanY = my - (my - svgPanY) * ratio;
    svgScale = newScale;
    aplicarTransformSvg();
}

function zoomSvg(factor) {
    const wrapper = $('#modal-svg-wrapper');
    if (!wrapper) return;
    const rect = wrapper.getBoundingClientRect();
    zoomSvgEnPunto(factor, rect.left + rect.width / 2, rect.top + rect.height / 2);
}

function resetZoomSvg(limpiarSeleccion = false) {
    svgScale = 1; svgPanX = 0; svgPanY = 0;
    const svg = $('#modal-svg-wrapper svg');
    if (svg) {
        svg.style.transition = 'transform 0.25s ease-out';
        aplicarTransformSvg();
        if (limpiarSeleccion) {
            const overlay = svg.querySelector('#epc-radar-layer');
            if (overlay) overlay.innerHTML = '';
            calloutSeleccionadoActual = '';
            filaBomSeleccionadaIdx = -1;
            ocultarHudYTooltipSvg();
        }
    }
    const pctBtn = $('#btn-svg-zoom-pct');
    if (pctBtn) pctBtn.textContent = '100%';
}

function aplicarTransformSvg() {
    const svg = $('#modal-svg-wrapper svg');
    if (svg) {
        svg.style.transform = `translate(${svgPanX}px, ${svgPanY}px) scale(${svgScale})`;
        svg.style.transformOrigin = 'center center';
    }
    const pctBtn = $('#btn-svg-zoom-pct');
    if (pctBtn) pctBtn.textContent = `${Math.round(svgScale * 100)}%`;
}

function cerrarModalC3D() {
    $('#modal-c3d').classList.remove('active');
    const overlay = $('#modal-svg-wrapper #epc-radar-layer');
    if (overlay) overlay.innerHTML = '';
    ocultarHudYTooltipSvg();
}

// Atajos de teclado globales cuando el modal C3D está activo (↑/↓ navegar piezas, +/-/0 zoom, Esc cerrar)
document.addEventListener('keydown', ev => {
    const lb = document.getElementById('lightbox-modal');
    if (lb && lb.classList.contains('active')) return;
    const modal = document.getElementById('modal-c3d');
    if (!modal || !modal.classList.contains('active')) return;
    const tag = (ev.target && ev.target.tagName || '').toUpperCase();
    if (ev.key === 'Escape') {
        cerrarModalC3D();
        return;
    }
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (ev.key === 'ArrowDown') {
        ev.preventDefault();
        navegarFilaBomDelta(1);
    } else if (ev.key === 'ArrowUp') {
        ev.preventDefault();
        navegarFilaBomDelta(-1);
    } else if (ev.key === '+' || ev.key === '=') {
        ev.preventDefault();
        zoomSvg(1.2);
    } else if (ev.key === '-') {
        ev.preventDefault();
        zoomSvg(0.84);
    } else if (ev.key === '0') {
        ev.preventDefault();
        resetZoomSvg(false);
    }
});

// ---------- VISOR LIGHTBOX GALERÍA FOTOGRÁFICA HD (CON NAVEGACIÓN Y PEDIDO DIRECTO) ----------
let _lightboxState = {
    urls: [],
    idx: 0,
    codigo: '',
    nombre: '',
    callout: '',
    cantidad: '1'
};

function abrirLightbox(urlOrLista, idxInicial = 0, meta = null) {
    const lista = Array.isArray(urlOrLista) ? urlOrLista.filter(Boolean) : [urlOrLista].filter(Boolean);
    if (!lista.length) return;
    const m = meta || {};
    _lightboxState = {
        urls: lista,
        idx: Math.max(0, Math.min(lista.length - 1, parseInt(idxInicial, 10) || 0)),
        codigo: m.codigo || '',
        nombre: m.nombre || '',
        callout: m.callout || '',
        cantidad: m.cantidad || '1'
    };
    _renderLightboxActual();
    document.getElementById('lightbox-modal').classList.add('active');
}

function abrirLightboxPiezaModal(rowIdx, fotoIdx = 0) {
    const item = bomLaminaActual[rowIdx];
    if (!item) return;
    const lista = (item.fotos_urls && item.fotos_urls.length) ? item.fotos_urls : (item.foto_url ? [item.foto_url] : []);
    if (!lista.length) return;
    // También iluminamos su globo en el plano detrás para mantener contexto visual total
    if (_normCallout(item.callout) !== calloutSeleccionadoActual || filaBomSeleccionadaIdx !== rowIdx) {
        resaltarDesdeTabla(item.callout, rowIdx, false);
    }
    abrirLightbox(lista, fotoIdx, {
        codigo: item.codigo_parte || '',
        nombre: item.nombre_parte || '',
        callout: item.callout || '',
        cantidad: item.cantidad || '1'
    });
}

function abrirLightboxBomDetalle(bIdx) {
    const listaBom = window._bomDetalleActual || [];
    const item = listaBom[bIdx];
    if (!item) return;
    const lista = (item.fotos_urls && item.fotos_urls.length) ? item.fotos_urls : (item.foto_url ? [item.foto_url] : []);
    if (!lista.length) return;
    abrirLightbox(lista, 0, {
        codigo: item.codigo_parte || '',
        nombre: item.nombre_parte || '',
        callout: item.callout || '',
        cantidad: item.cantidad || '1'
    });
}

function abrirLightboxFichaActual() {
    const f = window._fichaFotosActual;
    const imgMain = document.getElementById('galeria-main-img');
    if (!f || !f.urls || !f.urls.length) {
        if (imgMain && imgMain.src) abrirLightbox(imgMain.src);
        return;
    }
    const idxAct = imgMain ? Math.max(0, f.urls.indexOf(imgMain.src)) : 0;
    abrirLightbox(f.urls, idxAct, {
        codigo: f.codigo,
        nombre: f.nombre,
        callout: f.callout,
        cantidad: '1'
    });
}

function cambiarFotoLightboxDelta(delta) {
    if (_lightboxState.urls.length <= 1) return;
    _lightboxState.idx = (_lightboxState.idx + delta + _lightboxState.urls.length) % _lightboxState.urls.length;
    _renderLightboxActual();
}

function seleccionarFotoLightboxIdx(nuevoIdx) {
    if (nuevoIdx < 0 || nuevoIdx >= _lightboxState.urls.length) return;
    _lightboxState.idx = nuevoIdx;
    _renderLightboxActual();
}

function _renderLightboxActual() {
    const { urls, idx, codigo, nombre, callout, cantidad } = _lightboxState;
    const img = document.getElementById('lightbox-img');
    const cap = document.getElementById('lightbox-caption');
    const acts = document.getElementById('lightbox-actions');
    const btnPrev = document.getElementById('lightbox-prev');
    const btnNext = document.getElementById('lightbox-next');
    const thumbs = document.getElementById('lightbox-thumbs');

    if (img) img.src = urls[idx] || '';

    if (cap) {
        if (codigo) {
            cap.innerHTML = `
                ${callout ? `<span class="callout-badge">#${escHtml(callout)}</span>` : ''}
                <span style="font-family:var(--font-mono); font-weight:800; font-size:14px; color:var(--amber-400);">${escHtml(codigo)}</span>
                <span style="font-weight:600; color:var(--text-primary); font-size:13px;">${escHtml(nombre)}</span>
                ${urls.length > 1 ? `<span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">(${idx + 1} / ${urls.length} fotos)</span>` : ''}
            `;
        } else {
            cap.innerHTML = `<span style="color:var(--amber-400); font-weight:700;">Fotografía Ampliada HD</span>`;
        }
    }

    if (acts) {
        if (codigo) {
            acts.innerHTML = `
                <button type="button" class="btn-copy" onclick="copiarTextoSeguro('${escHtml(codigo)}', 'Código OEM copiado')">Copiar OEM</button>
                <button type="button" class="btn-action-primary" style="padding:5px 11px;" data-cod="${escHtml(codigo)}" data-nom="${escHtml(nombre)}" data-cant="${escHtml(cantidad)}" data-foto="${escHtml(urls[0] || '')}" onclick="agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant, null, this.dataset.foto)">+ Agregar a Proforma</button>
            `;
        } else {
            acts.innerHTML = '';
        }
    }

    const multi = urls.length > 1;
    if (btnPrev) btnPrev.style.display = multi ? 'flex' : 'none';
    if (btnNext) btnNext.style.display = multi ? 'flex' : 'none';

    if (thumbs) {
        if (multi) {
            thumbs.style.display = 'flex';
            thumbs.innerHTML = urls.map((u, i) => `
                <div class="lightbox-thumb-item ${i === idx ? 'active' : ''}" onclick="seleccionarFotoLightboxIdx(${i})">
                    <img src="${escHtml(u)}" alt="Vista ${i + 1}">
                </div>
            `).join('');
        } else {
            thumbs.style.display = 'none';
            thumbs.innerHTML = '';
        }
    }
}

function cerrarLightbox() {
    const modal = document.getElementById('lightbox-modal');
    if (modal) modal.classList.remove('active');
    const img = document.getElementById('lightbox-img');
    if (img) img.removeAttribute('src');
}

// ---------- MODAL DE MATRIZ DE COMPATIBILIDAD CRUZADA Y VARIANTES OEM ----------
async function abrirModalCompatibilidad(codigo) {
    const modal = document.getElementById('modal-compatibilidad');
    const sub = document.getElementById('compat-subtitulo');
    const body = document.getElementById('compat-body');
    if (!modal || !body) return;

    if (sub) sub.textContent = codigo;
    body.innerHTML = '<div class="placeholder-box">Consultando compatibilidad cruzada en toda la flota FOTON...</div>';
    modal.classList.add('active');

    try {
        const res = await fetch(`/api/compatibilidad/${encodeURIComponent(codigo)}`);
        const d = await res.json();
        if (!res.ok || d.error) {
            body.innerHTML = `<div class="placeholder-box">${escHtml(d.error || 'No se pudo consultar compatibilidad.')}</div>`;
            return;
        }
        if (sub) sub.textContent = `${d.codigo} · ${d.nombre || ''}`;

        const kpisHtml = `
            <div style="display:grid; grid-template-columns:repeat(3, 1fr); gap:10px; margin-bottom:14px;">
                <div style="background:var(--bg-elevated); border:1px solid var(--border-subtle); border-radius:7px; padding:10px 12px;">
                    <div style="font-size:10.5px; color:var(--text-muted); text-transform:uppercase;">Modelos Comerciales</div>
                    <div style="font-size:20px; font-weight:800; color:var(--amber-400); font-family:var(--font-mono);">${d.total_modelos}</div>
                </div>
                <div style="background:var(--bg-elevated); border:1px solid var(--border-subtle); border-radius:7px; padding:10px 12px;">
                    <div style="font-size:10.5px; color:var(--text-muted); text-transform:uppercase;">Plataformas Técnicas</div>
                    <div style="font-size:20px; font-weight:800; color:#60a5fa; font-family:var(--font-mono);">${d.total_plataformas}</div>
                </div>
                <div style="background:var(--bg-elevated); border:1px solid var(--border-subtle); border-radius:7px; padding:10px 12px;">
                    <div style="font-size:10.5px; color:var(--text-muted); text-transform:uppercase;">Unidades VIN Compatibles</div>
                    <div style="font-size:20px; font-weight:800; color:var(--emerald-500); font-family:var(--font-mono);">${Number(d.total_vins || 0).toLocaleString()}</div>
                </div>
            </div>
        `;

        let variantesHtml = '';
        if (d.variantes_mismo_globo && d.variantes_mismo_globo.length) {
            variantesHtml = `
                <div style="margin-bottom:16px; border:1px solid rgba(245,158,11,0.35); border-radius:8px; overflow:hidden;">
                    <div style="background:rgba(245,158,11,0.12); padding:8px 12px; font-size:11.5px; font-weight:700; color:var(--amber-400);">
                        🔁 Códigos Hermanos / Variantes en la misma posición del plano (${d.variantes_mismo_globo.length})
                    </div>
                    <table class="table-enterprise">
                        <thead>
                            <tr>
                                <th style="width:12%;">Foto</th>
                                <th style="width:14%;">Globo</th>
                                <th style="width:28%;">Código Variante</th>
                                <th style="width:34%;">Descripción</th>
                                <th style="width:12%; text-align:center;">Ver</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${d.variantes_mismo_globo.map(v => `
                                <tr onclick="cerrarModalCompatibilidad(); mostrarDetalle('${escHtml(v.codigo_parte)}')">
                                    <td>${v.foto_url ? `<img src="${escHtml(v.foto_url)}" style="width:32px; height:32px; object-fit:contain; background:#fff; border-radius:4px;">` : '<span style="font-size:10px; color:var(--text-muted);">OEM</span>'}</td>
                                    <td><span class="callout-badge">#${escHtml(v.globo)}</span></td>
                                    <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400);">${escHtml(v.codigo_parte)}</td>
                                    <td>${escHtml(v.nombre)}</td>
                                    <td style="text-align:center;"><button type="button" class="btn-copy">Ficha ↗</button></td>
                                </tr>
                            `).join('')}
                        </tbody>
                    </table>
                </div>
            `;
        }

        const tablaPlat = (d.plataformas && d.plataformas.length) ? `
            <div style="font-size:11px; font-weight:700; color:var(--text-muted); text-transform:uppercase; margin-bottom:6px;">
                Modelos y Series BJ donde aplica este código OEM
            </div>
            <table class="table-enterprise">
                <thead>
                    <tr>
                        <th>Modelo Comercial</th>
                        <th>Serie BJ</th>
                        <th>Plataforma</th>
                        <th>Sistema</th>
                        <th>Flota</th>
                        <th style="text-align:center;">Acción</th>
                    </tr>
                </thead>
                <tbody>
                    ${d.plataformas.map(pl => `
                        <tr>
                            <td style="font-weight:700; color:var(--text-primary);">${escHtml(pl.comercial)}</td>
                            <td>${pl.modelo_bj ? `<span class="vspec-bj">${escHtml(pl.modelo_bj)}</span>` : '—'}</td>
                            <td style="font-family:var(--font-mono); font-size:11px;">${escHtml(pl.codigo_vehiculo)}</td>
                            <td style="font-size:11px; color:var(--text-secondary);">${escHtml(pl.rama)}</td>
                            <td style="font-family:var(--font-mono); font-weight:700;">${Number(pl.n_vins || 0).toLocaleString()}</td>
                            <td style="text-align:center;">
                                ${pl.vin_ejemplo ? `<button type="button" class="btn-action-primary" style="padding:4px 9px;" onclick="cerrarModalCompatibilidad(); cargarVinDirecto('${escHtml(pl.vin_ejemplo)}', true)">Abrir Modelo</button>` : '—'}
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        ` : '<div class="placeholder-box">Sin registros adicionales de plataformas.</div>';

        body.innerHTML = kpisHtml + variantesHtml + tablaPlat;
    } catch (e) {
        body.innerHTML = `<div class="placeholder-box">Error de red al cargar matriz de compatibilidad.</div>`;
    }
}

function cerrarModalCompatibilidad() {
    const modal = document.getElementById('modal-compatibilidad');
    if (modal) modal.classList.remove('active');
}
