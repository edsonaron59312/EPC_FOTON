/* static/js/detalle-visor.js — Ficha técnica, visor vectorial C3D con auto-foco en globo, búsqueda y tabla maestra */

let paginaBusquedaActual = 1;
let totalPaginasBusqueda = 1;
let maestroPag = 1, maestroTotal = 1;

let svgScale = 1, svgPanX = 0, svgPanY = 0, isPanning = false, startPanX = 0, startPanY = 0;
let subgrupoActivoModal = null;
let hojasDisponibles = [];
let hojaIndiceActual = 0;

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

function debouncedBuscarGeneral() {
    clearTimeout(busquedaGeneralTimeout);
    busquedaGeneralTimeout = setTimeout(() => {
        const q = $('#buscador').value.trim();
        if (q.length >= 2) {
            if (modoActual !== 'buscar') cambiarTab('buscar');
            buscarPiezas(1);
        }
    }, 300);
}

async function buscarPiezas(pag = 1) {
    paginaBusquedaActual = pag;
    const q = $('#buscador').value.trim();
    const com = $('#buscar-filtro-comercial').value;
    const rama = $('#buscar-filtro-rama').value;
    const soloDiag = $('#buscar-check-diag').checked ? '1' : '0';
    const soloFoto = $('#buscar-check-foto').checked ? '1' : '0';
    const tbody = $('#buscar-tbody');

    tbody.innerHTML = '<tr><td colspan="5" class="placeholder-box">Consultando catálogo en Supabase...</td></tr>';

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
            tbody.innerHTML = '<tr><td colspan="5" class="placeholder-box">No se encontraron piezas con esos criterios.</td></tr>';
            return;
        }

        tbody.innerHTML = d.items.map(p => `
            <tr onclick="mostrarDetalle('${escHtml(p.codigo)}')">
                <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400);">${escHtml(p.codigo)}</td>
                <td>${escHtml(p.nombre || '—')}</td>
                <td style="font-size:11px; color:var(--text-muted);">${escHtml(p.rama_ejemplo || '—')}</td>
                <td style="font-size:11px;">
                    ${p.tiene_diagrama ? '<span class="media-pill diag">SVG</span> ' : ''}${p.tiene_imagen ? '<span class="media-pill foto">FOTO</span> ' : ''}
                    ${escHtml((p.comerciales || []).slice(0, 2).join(', '))}${(p.comerciales || []).length > 2 ? '...' : ''}
                </td>
                <td style="text-align:center; white-space:nowrap;">
                    <button class="btn-copy">Ver</button>
                    <button class="btn-copy" style="color:var(--amber-400);" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(p.nombre || '')}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom)">+</button>
                </td>
            </tr>
        `).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="5" class="placeholder-box">Error al consultar el catálogo.</td></tr>';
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
                        <button class="btn-action-primary" style="padding:5px 10px;" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(nombrePrincipal)}" onclick="agregarACotizacion(this.dataset.cod, this.dataset.nom)">+ Pedido</button>
                    </div>
                </div>
                <div style="display:flex; gap:10px; flex-wrap:wrap; margin-top:8px; font-size:11px; color:var(--text-secondary);">
                    ${p.rama ? `<span>Sistema: <b style="color:#fff;">${escHtml(p.rama)}</b></span>` : ''}
                    <span>Compatibilidad: <b style="color:#fff;">${Number(p.num_modelos || 0)} modelos · ${Number(p.num_vins || 0).toLocaleString()} VINs</b></span>
                    ${vinActivo ? `<a href="#" style="color:#60a5fa; text-decoration:none; margin-left:auto;" onclick="event.preventDefault(); enfocarCodigoEnArbol('${escHtml(p.codigo)}')">Ver en árbol ↵</a>` : ''}
                </div>
            </div>

            ${p.imagen_urls && p.imagen_urls.length ? `
                <div class="photo-gallery-box">
                    <div style="font-size:11px; text-transform:uppercase; color:var(--text-muted); margin-bottom:6px; display:flex; justify-content:space-between;">
                        <span>Galería Fotográfica Oficial</span>
                        <span style="color:var(--amber-400); font-family:var(--font-mono);">${p.imagen_urls.length} foto${p.imagen_urls.length === 1 ? '' : 's'}</span>
                    </div>
                    <div class="photo-main-frame" id="galeria-main-wrap" onclick="abrirLightbox(document.getElementById('galeria-main-img').src)">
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
                        <button class="btn-action-blueprint" onclick="abrirModalC3DConHojas('${escHtml(codPlano)}', '${escHtml(calloutPieza)}', '${escHtml(viewPieza)}')">
                            ${textoBtnPlano}
                        </button>
                    </div>
                    <div style="background:#fff; border-radius:6px; padding:10px; display:flex; justify-content:center; cursor:pointer;" onclick="abrirModalC3DConHojas('${escHtml(codPlano)}', '${escHtml(calloutPieza)}', '${escHtml(viewPieza)}')">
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
                                <th style="width:18%;"># Globo</th>
                                <th style="width:36%;">Código OEM</th>
                                <th style="width:36%;">Nombre de Parte</th>
                                <th style="width:10%; text-align:center;">+</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${bomData.map(b => {
                                const esActual = (b.codigo_parte || '').toUpperCase() === p.codigo.toUpperCase();
                                return `
                                    <tr class="${esActual ? 'selected-bom-row' : ''}" onclick="mostrarDetalle('${escHtml(b.codigo_parte)}')">
                                        <td>
                                            <span class="callout-badge" title="Ver este globo en el plano" onclick="event.stopPropagation(); abrirModalC3DConHojas('${escHtml(codPlano)}', '${escHtml(b.callout)}', '${escHtml((b.vistas && b.vistas[0]) || b.view_id || '')}')">${escHtml(b.callout)}</span>
                                        </td>
                                        <td style="font-family:var(--font-mono); font-weight:600; color:var(--amber-400);">${escHtml(b.codigo_parte)}</td>
                                        <td style="font-size:11.5px;">${escHtml(b.nombre_parte)}</td>
                                        <td style="text-align:center;">
                                            <button class="btn-copy" style="padding:1px 6px; color:var(--amber-400);" data-cod="${escHtml(b.codigo_parte)}" data-nom="${escHtml(b.nombre_parte)}" data-cant="${escHtml(b.cantidad || '1')}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant)">+</button>
                                        </td>
                                    </tr>
                                `;
                            }).join('')}
                        </tbody>
                    </table>
                ` : '<div style="color:var(--text-muted); font-size:12px;">No hay piezas adicionales indexadas en este subgrupo.</div>'}
            </div>
        `;
    } catch (e) {
        if (e && e.name === 'AbortError') return;
        panel.innerHTML = `<div class="placeholder-box">Error al cargar detalle: ${escHtml(e.message)}</div>`;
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

// ---------- MODAL C3D CON SANITIZACIÓN SVG Y AUTO-FOCO EN GLOBO ----------
async function abrirModalC3DConHojas(codigoSubgrupo, calloutInicial = '', viewInicial = '') {
    subgrupoActivoModal = codigoSubgrupo;
    $('#modal-c3d-titulo').textContent = `Plano de Despiece · ${codigoSubgrupo}`;
    $('#modal-bom-tbody').innerHTML = '<tr><td colspan="4" class="placeholder-box">Cargando piezas...</td></tr>';
    $('#modal-sheet-wrap').style.display = 'none';
    const wrapper = $('#modal-svg-wrapper');
    wrapper.querySelectorAll('svg, .placeholder-box').forEach(n => n.remove());
    wrapper.insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#334155;">Cargando plano vectorial...</div>');
    $('#modal-c3d').classList.add('active');

    resetZoomSvg();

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
                const encontrado = hojasDisponibles.findIndex(h => (h.view_id || '').toLowerCase() === viewInicial.toLowerCase());
                if (encontrado >= 0) idxElegido = encontrado;
            }
            sel.value = String(idxElegido);
            await cargarHojaEnModal(idxElegido, calloutInicial);
        } else {
            $('#modal-svg-wrapper').querySelectorAll('svg, .placeholder-box').forEach(n => n.remove());
            $('#modal-svg-wrapper').insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#000;">No hay planos SVG registrados para este ensamble.</div>');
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

async function cargarHojaEnModal(indice, calloutPreseleccion = '') {
    hojaIndiceActual = indice;
    const hoja = hojasDisponibles[indice];
    if (!hoja) return;

    resetZoomSvg();
    const wrapper = $('#modal-svg-wrapper');
    wrapper.querySelectorAll('svg, .placeholder-box').forEach(s => s.remove());
    wrapper.insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#334155;">Cargando lámina vectorial...</div>');
    $('#modal-bom-tbody').innerHTML = '<tr><td colspan="4" class="placeholder-box">Cargando piezas de la lámina...</td></tr>';

    try {
        const resSvg = await fetch(hoja.url);
        const svgText = await resSvg.text();

        wrapper.querySelectorAll('svg, .placeholder-box').forEach(s => s.remove());

        const svgLimpio = sanitizarSvgTexto(svgText);
        if (svgLimpio) {
            svgLimpio.id = 'diagrama-svg-interactivo';
            wrapper.appendChild(svgLimpio);
            vincularEventosSvg(svgLimpio);
        } else {
            wrapper.insertAdjacentHTML('beforeend', '<div class="placeholder-box" style="color:#000;">No se pudo procesar el dibujo vectorial.</div>');
        }

        const viewParam = encodeURIComponent(hoja.view_id || '');
        const codParam = encodeURIComponent(subgrupoActivoModal);
        const vinParam = encodeURIComponent(vinActivo || '');

        const resBom = await fetch(`/api/bom/${codParam}?vin=${vinParam}&view_id=${viewParam}`);
        const dataBom = await resBom.json();

        if (dataBom.bom && dataBom.bom.length) {
            $('#modal-bom-tbody').innerHTML = dataBom.bom.map(b => `
                <tr id="bom-row-${escHtml(b.callout)}" onclick="resaltarDesdeTabla('${escHtml(b.callout)}')">
                    <td><span class="callout-badge">${escHtml(b.callout)}</span></td>
                    <td style="font-family:var(--font-mono); font-weight:600; color:var(--amber-400);">
                        ${escHtml(b.codigo_parte)}
                        <button class="btn-copy" style="margin-left:6px; padding:1px 5px; font-size:9.5px;" title="Ver foto y ficha técnica" onclick="event.stopPropagation(); cerrarModalC3D(); mostrarDetalle('${escHtml(b.codigo_parte)}')">Ficha ↗</button>
                    </td>
                    <td>${escHtml(b.nombre_parte)}</td>
                    <td style="white-space:nowrap;">
                        ${escHtml(b.cantidad || 1)}
                        <button class="btn-copy" style="margin-left:4px; padding:1px 5px; font-size:10px; color:var(--amber-400);" title="Agregar a Lista de Pedido" data-cod="${escHtml(b.codigo_parte)}" data-nom="${escHtml(b.nombre_parte)}" data-cant="${escHtml(b.cantidad || 1)}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant)">+</button>
                    </td>
                </tr>
            `).join('');

            if (calloutPreseleccion) {
                setTimeout(() => resaltarDesdeTabla(calloutPreseleccion), 120);
            }
        } else {
            $('#modal-bom-tbody').innerHTML = '<tr><td colspan="4" class="placeholder-box">No se encontraron piezas exclusivas para esta vista.</td></tr>';
        }
    } catch (e) {
        console.error('Error cargando hoja y tabla:', e);
        $('#modal-bom-tbody').innerHTML = '<tr><td colspan="4" class="placeholder-box">Error al cargar piezas.</td></tr>';
    }
}

function buscarElementoCallout(svg, callout) {
    const cStr = String(callout || '').trim();
    if (!cStr) return null;
    const textos = Array.from(svg.querySelectorAll('text, tspan'));

    for (const t of textos) {
        if (t.textContent.trim() === cStr) return t;
    }
    for (const t of textos) {
        const limpio = t.textContent.trim().replace(/[^0-9A-Za-z]/g, '');
        if (limpio === cStr) return t;
    }
    const regexPalabra = new RegExp(`\\b${cStr.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`);
    for (const t of textos) {
        if (regexPalabra.test(t.textContent.trim())) return t;
    }
    const contenedores = Array.from(svg.querySelectorAll('[id*="callout" i], [id*="hotspot" i], [data-callout], [data-item]'));
    for (const c of contenedores) {
        const idVal = (c.getAttribute('id') || c.getAttribute('data-callout') || c.getAttribute('data-item') || '').toLowerCase();
        if (idVal.endsWith(`_${cStr.toLowerCase()}`) || idVal.endsWith(`-${cStr.toLowerCase()}`) || idVal === cStr.toLowerCase()) {
            return c.querySelector('text, tspan') || c;
        }
    }
    return null;
}

function resaltarDesdeTabla(callout) {
    $$('#modal-bom-tbody tr').forEach(r => r.classList.remove('selected-bom-row'));
    const fila = document.getElementById(`bom-row-${callout}`);
    if (fila) {
        fila.classList.add('selected-bom-row');
        fila.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    const svg = $('#modal-svg-wrapper svg');
    if (!svg) return;
    const nodoEncontrado = buscarElementoCallout(svg, callout);
    if (!nodoEncontrado) return;

    const elemRect = nodoEncontrado.getBoundingClientRect();
    const screenX = elemRect.left + elemRect.width / 2;
    const screenY = elemRect.top + elemRect.height / 2;

    const pt = svg.createSVGPoint();
    pt.x = screenX;
    pt.y = screenY;

    let cx = pt.x, cy = pt.y, radio = 18;
    try {
        const svgCTM = svg.getScreenCTM();
        if (svgCTM) {
            const rootPt = pt.matrixTransform(svgCTM.inverse());
            cx = rootPt.x;
            cy = rootPt.y;
            const ptRad = svg.createSVGPoint();
            ptRad.x = screenX + 18;
            ptRad.y = screenY;
            const rootPtRad = ptRad.matrixTransform(svgCTM.inverse());
            radio = Math.max(Math.abs(rootPtRad.x - cx), 14);
        }
    } catch (err) { /* ignore CTM fallback */ }

    let overlay = svg.querySelector('#epc-radar-layer');
    if (!overlay) {
        overlay = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        overlay.id = 'epc-radar-layer';
        svg.appendChild(overlay);
    }

    overlay.innerHTML = `
        <circle cx="${cx}" cy="${cy}" r="${radio * 0.4}" fill="#f59e0b" stroke="#ffffff" stroke-width="2" filter="drop-shadow(0 0 6px #f59e0b)" pointer-events="none" />
        <circle cx="${cx}" cy="${cy}" r="${radio}" fill="none" stroke="#f59e0b" pointer-events="none">
            <animate attributeName="r" values="${radio * 0.4};${radio * 2.2}" dur="1.4s" repeatCount="indefinite" />
            <animate attributeName="stroke-opacity" values="1;0" dur="1.4s" repeatCount="indefinite" />
            <animate attributeName="stroke-width" values="3;0.5" dur="1.4s" repeatCount="indefinite" />
        </circle>
        <circle cx="${cx}" cy="${cy}" r="${radio}" fill="none" stroke="#f59e0b" pointer-events="none">
            <animate attributeName="r" values="${radio * 0.4};${radio * 2.2}" dur="1.4s" begin="0.45s" repeatCount="indefinite" />
            <animate attributeName="stroke-opacity" values="1;0" dur="1.4s" begin="0.45s" repeatCount="indefinite" />
            <animate attributeName="stroke-width" values="3;0.5" dur="1.4s" begin="0.45s" repeatCount="indefinite" />
        </circle>
        <line x1="${cx - radio * 2}" y1="${cy}" x2="${cx + radio * 2}" y2="${cy}" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="3, 3" pointer-events="none" />
        <line x1="${cx}" y1="${cy - radio * 2}" x2="${cx}" y2="${cy + radio * 2}" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="3, 3" pointer-events="none" />
    `;

    svg.querySelectorAll('text, tspan').forEach(t => t.classList.remove('svg-callout-highlight'));
    nodoEncontrado.classList.add('svg-callout-highlight');
    autoCentrarEnElemento(nodoEncontrado);
}

function autoCentrarEnElemento(targetElem) {
    const wrapper = $('#modal-svg-wrapper');
    const svg = $('#modal-svg-wrapper svg');
    if (!wrapper || !svg || !targetElem) return;

    const wrapperRect = wrapper.getBoundingClientRect();
    const elemRect = targetElem.getBoundingClientRect();

    const currElemX = elemRect.left + elemRect.width / 2;
    const currElemY = elemRect.top + elemRect.height / 2;
    const wrapperCenterX = wrapperRect.left + wrapperRect.width / 2;
    const wrapperCenterY = wrapperRect.top + wrapperRect.height / 2;

    const dx = (currElemX - wrapperCenterX - svgPanX) / svgScale;
    const dy = (currElemY - wrapperCenterY - svgPanY) / svgScale;

    const targetScale = 1.75;
    svgScale = targetScale;
    svgPanX = -dx * targetScale;
    svgPanY = -dy * targetScale;

    svg.style.transition = 'transform 0.35s cubic-bezier(0.2, 0.8, 0.2, 1)';
    aplicarTransformSvg();
    setTimeout(() => {
        if (svg) svg.style.transition = 'transform 0.05s ease-out';
    }, 360);
}

function vincularEventosSvg(svg) {
    svg.querySelectorAll('text, tspan').forEach(txt => {
        txt.style.cursor = 'pointer';
        txt.addEventListener('click', e => {
            e.stopPropagation();
            const callout = txt.textContent.trim().replace(/[^0-9A-Za-z]/g, '');
            if (callout) resaltarDesdeTabla(callout);
        });
    });

    const wrapper = $('#modal-svg-wrapper');
    wrapper.onmousedown = e => {
        if (e.target.tagName === 'BUTTON') return;
        isPanning = true;
        startPanX = e.clientX - svgPanX;
        startPanY = e.clientY - svgPanY;
    };
    window.onmousemove = e => {
        if (!isPanning) return;
        svgPanX = e.clientX - startPanX;
        svgPanY = e.clientY - startPanY;
        aplicarTransformSvg();
    };
    window.onmouseup = () => { isPanning = false; };

    wrapper.onwheel = e => {
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.15 : 0.87;
        zoomSvg(factor);
    };
}

function zoomSvg(factor) {
    svgScale = Math.min(Math.max(0.3, svgScale * factor), 8);
    aplicarTransformSvg();
}

function resetZoomSvg() {
    svgScale = 1; svgPanX = 0; svgPanY = 0;
    const svg = $('#modal-svg-wrapper svg');
    if (svg) {
        svg.style.transition = 'transform 0.25s ease-out';
        aplicarTransformSvg();
        const overlay = svg.querySelector('#epc-radar-layer');
        if (overlay) overlay.innerHTML = '';
    }
}

function aplicarTransformSvg() {
    const svg = $('#modal-svg-wrapper svg');
    if (svg) {
        svg.style.transform = `translate(${svgPanX}px, ${svgPanY}px) scale(${svgScale})`;
        svg.style.transformOrigin = 'center center';
    }
}

function cerrarModalC3D() {
    $('#modal-c3d').classList.remove('active');
    const overlay = $('#modal-svg-wrapper #epc-radar-layer');
    if (overlay) overlay.innerHTML = '';
}

function abrirLightbox(url) {
    if (!url) return;
    const img = document.getElementById('lightbox-img');
    img.src = '';
    img.src = url;
    document.getElementById('lightbox-modal').classList.add('active');
}
function cerrarLightbox() {
    const modal = document.getElementById('lightbox-modal');
    if (modal) modal.classList.remove('active');
    const img = document.getElementById('lightbox-img');
    if (img) img.removeAttribute('src');
}
