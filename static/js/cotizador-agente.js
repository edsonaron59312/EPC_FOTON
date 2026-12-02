/* static/js/cotizador-agente.js — Cotizador con PDF corporativo, exportación CSV, Asistente Gemini e init */

function filtrarTablaListaVin(q) {
    const term = (q || '').trim().toLowerCase();
    $$('#tabla-lista-vin tbody tr').forEach(r => {
        r.style.display = r.textContent.toLowerCase().includes(term) ? '' : 'none';
    });
}

function exportarListaVinCSV() {
    const piezas = window._piezasVinActual || [];
    if (!piezas.length) return;
    const sep = ';';
    const cab = ['VIN', 'Subsistema', 'Codigo_OEM', 'Descripcion_Tecnica'].join(sep);
    const lineas = piezas.map(p => [
        vinActivo || '',
        `"${(p.ruta || '').replace(/"/g, '""')}"`,
        `"${(p.codigo || '').replace(/"/g, '""')}"`,
        `"${(p.nombre || '').replace(/"/g, '""')}"`
    ].join(sep));
    descargarArchivoCSV([cab, ...lineas].join('\r\n'), `Catalogo_${vinActivo || 'FOTON'}.csv`);
    mostrarToast('Catálogo CSV descargado', 'success');
}

function descargarArchivoCSV(contenido, nombreArchivo) {
    const blob = new Blob(['\uFEFF' + contenido], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = nombreArchivo;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
}

let _inventarioCacheMemoria = {};
let _codigoCotizacionActiva = '';
let _tabCotizadorActiva = 'actual'; // 'actual' | 'historial' | 'stock'

function obtenerCotizacion() {
    return JSON.parse(localStorage.getItem('foton_cotizacion') || '[]');
}

function obtenerMetaCotizacion() {
    const def = { cliente: '', telefono: '', referencia: '', asesor: '', moneda: 'PEN', incluye_igv: true, descuento_pct: 0, notas: '' };
    try {
        return { ...def, ...JSON.parse(localStorage.getItem('foton_cotizacion_meta') || '{}') };
    } catch (e) {
        return def;
    }
}

function guardarMetaCotizacion() {
    const prev = obtenerMetaCotizacion();
    const cli = document.getElementById('cot-meta-cliente');
    const tel = document.getElementById('cot-meta-telefono');
    const ref = document.getElementById('cot-meta-ref');
    const ase = document.getElementById('cot-meta-asesor');
    const mon = document.getElementById('cot-meta-moneda');
    const igv = document.getElementById('cot-meta-igv');
    const dsc = document.getElementById('cot-meta-desc');
    const nts = document.getElementById('cot-meta-notas');
    if (!cli) return prev;
    const nueva = {
        cliente: cli.value.trim(),
        telefono: tel ? tel.value.trim() : prev.telefono,
        referencia: ref ? ref.value.trim() : prev.referencia,
        asesor: ase ? ase.value.trim() : prev.asesor,
        moneda: mon ? mon.value : (prev.moneda || 'PEN'),
        incluye_igv: igv ? Boolean(igv.checked) : Boolean(prev.incluye_igv),
        descuento_pct: dsc ? Math.min(100, Math.max(0, parseFloat(dsc.value) || 0)) : (prev.descuento_pct || 0),
        notas: nts ? nts.value.trim() : (prev.notas || '')
    };
    localStorage.setItem('foton_cotizacion_meta', JSON.stringify(nueva));
    return nueva;
}

function _simboloMoneda(moneda) {
    return moneda === 'USD' ? 'US$' : 'S/';
}

function calcularTotalesCotizacion(lista, meta) {
    const m = meta || obtenerMetaCotizacion();
    const bruto = lista.reduce((acc, it) => {
        const cant = Math.max(1, parseInt(it.cantidad) || 1);
        const pu = Math.max(0, parseFloat(it.precio_unit) || 0);
        return acc + (cant * pu);
    }, 0);
    const descPct = Math.min(100, Math.max(0, parseFloat(m.descuento_pct) || 0));
    const montoDesc = +(bruto * (descPct / 100)).toFixed(2);
    const subtotal = +(bruto - montoDesc).toFixed(2);
    const igv = m.incluye_igv ? +(subtotal * 0.18).toFixed(2) : 0;
    const total = +(subtotal + igv).toFixed(2);
    const unidades = lista.reduce((a, b) => a + (Math.max(1, parseInt(b.cantidad) || 1)), 0);
    return { bruto, descPct, montoDesc, subtotal, igv, total, unidades, simbolo: _simboloMoneda(m.moneda) };
}

function guardarCotizacion(lista) {
    localStorage.setItem('foton_cotizacion', JSON.stringify(lista));
    const badge = document.getElementById('badge-cotizacion-count');
    if (badge) badge.textContent = lista.reduce((acc, it) => acc + (parseInt(it.cantidad) || 1), 0);
    renderTablaCotizacion();
}

async function sincronizarPreciosCotizacionDesdeInventario(forzarReemplazoMoneda = false) {
    const lista = obtenerCotizacion();
    if (!lista.length) return;
    const meta = obtenerMetaCotizacion();
    const codigos = [...new Set(lista.map(x => x.codigo).filter(Boolean))];
    try {
        const res = await fetch('/api/inventario/consultar', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ codigos })
        });
        if (!res.ok) return;
        const d = await res.json();
        const inv = d.inventario || {};
        Object.assign(_inventarioCacheMemoria, inv);
        let huboCambio = false;
        lista.forEach(it => {
            const info = inv[it.codigo];
            if (!info) return;
            it.stock_ref = info.stock;
            it.ubicacion_ref = info.ubicacion || '';
            const sugerido = meta.moneda === 'USD' ? (info.precio_usd || 0) : (info.precio_pen || 0);
            if (sugerido > 0 && (forzarReemplazoMoneda || !parseFloat(it.precio_unit))) {
                it.precio_unit = sugerido;
                huboCambio = true;
            }
        });
        if (huboCambio) {
            localStorage.setItem('foton_cotizacion', JSON.stringify(lista));
        }
        renderTablaCotizacion();
    } catch (e) {}
}

async function agregarACotizacion(codigo, nombre, cantidad = 1, precioOpcional = null, fotoUrl = '') {
    if (!codigo) return;
    const lista = obtenerCotizacion();
    const meta = obtenerMetaCotizacion();
    const vinRef = vinActivo || 'GENERAL';
    const idx = lista.findIndex(x => x.codigo === codigo && x.vin === vinRef);
    let precioInicial = precioOpcional != null ? parseFloat(precioOpcional) || 0 : 0;
    const cacheInv = _inventarioCacheMemoria[codigo];
    if (!precioInicial && cacheInv) {
        precioInicial = meta.moneda === 'USD' ? (cacheInv.precio_usd || 0) : (cacheInv.precio_pen || 0);
    }

    // Autocompletar cliente/placa si el VIN tiene etiqueta en flota
    if (vinActivo && window._etiquetasFlotaCache && window._etiquetasFlotaCache[vinActivo.toUpperCase()]) {
        const etq = window._etiquetasFlotaCache[vinActivo.toUpperCase()];
        const metaAct = obtenerMetaCotizacion();
        let metaMod = false;
        if (!metaAct.cliente && etq.cliente_nombre) { metaAct.cliente = etq.cliente_nombre; metaMod = true; }
        if (!metaAct.telefono && etq.telefono) { metaAct.telefono = etq.telefono; metaMod = true; }
        if (!metaAct.referencia && etq.placa_actual) { metaAct.referencia = etq.placa_actual; metaMod = true; }
        if (metaMod) localStorage.setItem('foton_cotizacion_meta', JSON.stringify(metaAct));
    }

    if (idx >= 0) {
        lista[idx].cantidad = (parseInt(lista[idx].cantidad) || 1) + (parseInt(cantidad) || 1);
        if (fotoUrl && !lista[idx].foto_url) lista[idx].foto_url = fotoUrl;
    } else {
        lista.push({
            vin: vinRef,
            modelo: (vehiculoInfoActual && vehiculoInfoActual.modelo_comercial) ? vehiculoInfoActual.modelo_comercial : '',
            codigo: codigo,
            nombre: nombre || codigo,
            cantidad: parseInt(cantidad) || 1,
            precio_unit: precioInicial,
            foto_url: fotoUrl || ''
        });
    }
    guardarCotizacion(lista);
    mostrarToast(`Agregado a proforma: ${codigo}`, 'success');
    sincronizarPreciosCotizacionDesdeInventario(false);
}

function eliminarDeCotizacion(i) {
    const lista = obtenerCotizacion();
    lista.splice(i, 1);
    guardarCotizacion(lista);
}

function vaciarCotizacion() {
    _codigoCotizacionActiva = '';
    const chip = document.getElementById('cot-chip-codigo');
    if (chip) chip.style.display = 'none';
    guardarCotizacion([]);
    mostrarToast('Proforma reiniciada');
}

function cambiarTabCotizador(tab) {
    _tabCotizadorActiva = tab;
    ['actual', 'historial', 'stock'].forEach(t => {
        const btn = document.getElementById(`cot-tab-btn-${t}`);
        const pane = document.getElementById(`cot-pane-${t}`);
        if (btn) btn.classList.toggle('active', t === tab);
        if (pane) pane.style.display = (t === tab) ? 'flex' : 'none';
    });
    if (tab === 'historial') cargarHistorialCotizacionesNube();
    if (tab === 'stock') cargarResumenStockModal();
}

function toggleModalCotizacion(tabInicial = '') {
    let m = document.getElementById('modal-cotizacion');
    if (!m) {
        const meta = obtenerMetaCotizacion();
        m = document.createElement('div');
        m.id = 'modal-cotizacion';
        m.style.cssText = 'display:none; position:fixed; inset:0; background:rgba(3,7,18,0.84); z-index:15000; align-items:center; justify-content:center; backdrop-filter:blur(5px);';
        m.onclick = ev => { if (ev.target === m) toggleModalCotizacion(); };
        m.innerHTML = `
            <div style="width:1020px; max-width:96vw; height:88vh; max-height:88vh; background:var(--bg-surface); border:1px solid var(--border-strong); border-radius:10px; display:flex; flex-direction:column; overflow:hidden; box-shadow:0 25px 60px rgba(0,0,0,0.65);">
                <div style="min-height:52px; background:var(--bg-elevated); padding:8px 16px; display:flex; align-items:center; justify-content:space-between; border-bottom:1px solid var(--border-subtle); gap:10px; flex-wrap:wrap;">
                    <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
                        <strong style="color:var(--amber-400); font-size:13.5px; letter-spacing:0.02em;">💼 CENTRO COMERCIAL Y PROFORMAS FOTON</strong>
                        <span id="cot-chip-codigo" class="vspec-bj" style="display:none;"></span>
                        <div class="view-mode-switch" style="margin-left:6px;">
                            <button type="button" id="cot-tab-btn-actual" class="vmode-btn active" onclick="cambiarTabCotizador('actual')">🛒 Proforma Actual</button>
                            <button type="button" id="cot-tab-btn-historial" class="vmode-btn" onclick="cambiarTabCotizador('historial')">☁️ Historial en Nube</button>
                            <button type="button" id="cot-tab-btn-stock" class="vmode-btn" onclick="cambiarTabCotizador('stock')">📦 Stock y Precios CSV</button>
                        </div>
                    </div>
                    <button type="button" class="btn-copy" onclick="toggleModalCotizacion()">✕ Cerrar</button>
                </div>

                <!-- PESTAÑA 1: PROFORMA COMERCIAL ACTUAL -->
                <div id="cot-pane-actual" style="display:flex; flex-direction:column; flex:1; min-height:0;">
                    <div style="padding:10px 16px; background:var(--bg-canvas); border-bottom:1px solid var(--border-subtle); display:grid; grid-template-columns:1.3fr 0.9fr 1fr 0.9fr; gap:8px;">
                        <input type="text" id="cot-meta-cliente" class="input-glass" placeholder="👤 Cliente / Razón Social / RUC" value="${escHtml(meta.cliente)}" oninput="guardarMetaCotizacion()">
                        <input type="text" id="cot-meta-telefono" class="input-glass" placeholder="📲 WhatsApp (ej: 51999888777)" value="${escHtml(meta.telefono)}" oninput="guardarMetaCotizacion()">
                        <input type="text" id="cot-meta-ref" class="input-glass" placeholder="🚛 Placa / OT / Orden Compra" value="${escHtml(meta.referencia)}" oninput="guardarMetaCotizacion()">
                        <input type="text" id="cot-meta-asesor" class="input-glass" placeholder="🧑‍💼 Asesor Comercial" value="${escHtml(meta.asesor)}" oninput="guardarMetaCotizacion()">
                    </div>
                    <div style="padding:7px 16px; background:var(--bg-elevated); border-bottom:1px solid var(--border-subtle); display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; font-size:11.5px;">
                        <div style="display:flex; align-items:center; gap:12px; flex-wrap:wrap;">
                            <label style="display:flex; align-items:center; gap:5px; color:var(--text-secondary);">
                                Moneda:
                                <select id="cot-meta-moneda" class="input-glass" style="width:110px; padding:3px 7px; font-size:11.5px;" onchange="cambiarMonedaCotizacion()">
                                    <option value="PEN" ${meta.moneda !== 'USD' ? 'selected' : ''}>Soles (S/)</option>
                                    <option value="USD" ${meta.moneda === 'USD' ? 'selected' : ''}>Dólares (US$)</option>
                                </select>
                            </label>
                            <label style="display:flex; align-items:center; gap:5px; cursor:pointer; color:var(--text-secondary);">
                                <input type="checkbox" id="cot-meta-igv" ${meta.incluye_igv ? 'checked' : ''} onchange="guardarMetaCotizacion(); renderTablaCotizacion();">
                                + IGV (18%)
                            </label>
                            <label style="display:flex; align-items:center; gap:5px; color:var(--text-secondary);">
                                Desc. %:
                                <input type="number" id="cot-meta-desc" min="0" max="100" step="0.5" value="${escHtml(meta.descuento_pct || 0)}" style="width:58px; padding:3px 6px;" class="input-glass" oninput="guardarMetaCotizacion(); renderTablaCotizacion();">
                            </label>
                        </div>
                        <input type="text" id="cot-meta-notas" class="input-glass" style="max-width:340px; padding:4px 9px; font-size:11px;" placeholder="Condición comercial (ej: Validez 7 días · Entrega inmediata)" value="${escHtml(meta.notas || '')}" oninput="guardarMetaCotizacion()">
                    </div>

                    <div style="flex:1; overflow-y:auto; padding:10px 14px;">
                        <table class="table-enterprise">
                            <thead>
                                <tr>
                                    <th style="width:15%;">VIN / Modelo</th>
                                    <th style="width:18%;">Código OEM</th>
                                    <th style="width:29%;">Descripción Técnica</th>
                                    <th style="width:8%;">Stock</th>
                                    <th style="width:8%;">Cant.</th>
                                    <th style="width:11%;">P. Unitario</th>
                                    <th style="width:8%; text-align:right;">Importe</th>
                                    <th style="width:3%; text-align:center;"></th>
                                </tr>
                            </thead>
                            <tbody id="cotizacion-tbody"></tbody>
                        </table>
                    </div>

                    <div id="cot-resumen-totales" style="padding:8px 16px; background:var(--bg-canvas); border-top:1px solid var(--border-subtle); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px; font-size:12px;"></div>

                    <div style="padding:10px 16px; background:var(--bg-elevated); border-top:1px solid var(--border-subtle); display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px;">
                        <div style="display:flex; gap:6px; align-items:center;">
                            <button type="button" class="btn-copy" onclick="vaciarCotizacion()">🗑️ Nueva / Vaciar</button>
                            <button type="button" class="btn-action-blueprint" style="padding:5px 10px;" onclick="guardarCotizacionEnNube()">☁️ Guardar Proforma + Link</button>
                        </div>
                        <div style="display:flex; gap:7px; flex-wrap:wrap;">
                            <button type="button" class="btn-copy" style="border-color:rgba(16,185,129,0.5); color:#6ee7b7;" onclick="enviarCotizacionWhatsAppDirecto()">📲 Enviar a WhatsApp</button>
                            <button type="button" class="btn-copy" onclick="copiarCotizacionPortapapeles()">📋 Copiar Texto</button>
                            <button type="button" class="btn-copy" onclick="exportarCotizacionCSV()">📥 Excel (CSV)</button>
                            <button type="button" class="btn-action-primary" onclick="imprimirCotizacionPDF()">🖨️ Proforma PDF</button>
                        </div>
                    </div>
                </div>

                <!-- PESTAÑA 2: HISTORIAL DE COTIZACIONES EN SUPABASE -->
                <div id="cot-pane-historial" style="display:none; flex-direction:column; flex:1; min-height:0; padding:14px 16px; gap:10px;">
                    <div style="display:flex; gap:8px; align-items:center;">
                        <input type="text" id="cot-hist-buscar" class="input-glass" placeholder="🔍 Buscar proforma por código COT-..., cliente, placa/OT o asesor..." oninput="cargarHistorialCotizacionesNube(this.value)">
                        <button type="button" class="btn-copy" onclick="cargarHistorialCotizacionesNube()">↻ Actualizar</button>
                    </div>
                    <div style="flex:1; overflow-y:auto; border:1px solid var(--border-subtle); border-radius:6px;">
                        <table class="table-enterprise">
                            <thead>
                                <tr>
                                    <th>Código</th>
                                    <th>Fecha</th>
                                    <th>Cliente / Taller</th>
                                    <th>Placa / Ref.</th>
                                    <th>Ítems</th>
                                    <th style="text-align:right;">Total</th>
                                    <th style="text-align:center;">Acciones</th>
                                </tr>
                            </thead>
                            <tbody id="cot-hist-tbody">
                                <tr><td colspan="7" class="placeholder-box">Cargando proformas guardadas...</td></tr>
                            </tbody>
                        </table>
                    </div>
                </div>

                <!-- PESTAÑA 3: IMPORTACIÓN Y GESTIÓN DE STOCK / PRECIOS -->
                <div id="cot-pane-stock" style="display:none; flex-direction:column; flex:1; min-height:0; padding:14px 16px; gap:12px; overflow-y:auto;">
                    <div id="cot-stock-kpis" style="display:grid; grid-template-columns:repeat(3, 1fr); gap:10px;"></div>
                    <div style="background:var(--bg-canvas); border:1px solid var(--border-subtle); border-radius:8px; padding:12px;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; flex-wrap:wrap; gap:6px;">
                            <strong style="font-size:12px; color:var(--amber-400);">📥 Pegar o Subir Lista de Stock y Precios desde Excel / CSV</strong>
                            <div style="display:flex; gap:6px;">
                                <input type="file" id="cot-csv-file" accept=".csv,.txt,.tsv" style="display:none;" onchange="cargarArchivoStockCSV(this.files)">
                                <button type="button" class="btn-copy" onclick="document.getElementById('cot-csv-file').click()">📂 Cargar archivo .CSV</button>
                                <button type="button" class="btn-copy" onclick="insertarEjemploStockCSV()">✨ Ver ejemplo</button>
                            </div>
                        </div>
                        <div style="font-size:11px; color:var(--text-muted); margin-bottom:6px;">
                            Copia columnas directamente desde Excel o escribe: <code>CODIGO_OEM ; STOCK ; PRECIO_SOLES ; PRECIO_USD ; UBICACION</code>
                        </div>
                        <textarea id="cot-stock-textarea" class="input-glass" rows="5" style="font-family:var(--font-mono); font-size:11.5px; resize:vertical;" placeholder="V1161020001A0;12;380.00;102.00;ESTANTE-A2&#10;H4342051101A0;5;145.50;39.00;MOSTRADOR-1"></textarea>
                        <div style="display:flex; justify-content:flex-end; margin-top:8px;">
                            <button type="button" class="btn-action-primary" onclick="importarStockPreciosMasivo()">⚡ Guardar Stock y Precios en Supabase</button>
                        </div>
                    </div>
                    <div style="flex:1; min-height:180px; border:1px solid var(--border-subtle); border-radius:6px; overflow-y:auto;">
                        <table class="table-enterprise">
                            <thead>
                                <tr>
                                    <th>Código OEM</th>
                                    <th>Descripción</th>
                                    <th>Stock</th>
                                    <th>Precio S/</th>
                                    <th>Precio US$</th>
                                    <th>Ubicación</th>
                                </tr>
                            </thead>
                            <tbody id="cot-stock-tbody"></tbody>
                        </table>
                    </div>
                </div>
            </div>
        `;
        document.body.appendChild(m);
    }
    const visible = m.style.display === 'flex';
    if (visible && !tabInicial) {
        m.style.display = 'none';
        return;
    }
    m.style.display = 'flex';
    sincronizarInputsMetaCotizacion();
    cambiarTabCotizador(tabInicial || _tabCotizadorActiva || 'actual');
    sincronizarPreciosCotizacionDesdeInventario(false);
}

function sincronizarInputsMetaCotizacion() {
    const meta = obtenerMetaCotizacion();
    const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v == null ? '' : v; };
    setVal('cot-meta-cliente', meta.cliente);
    setVal('cot-meta-telefono', meta.telefono);
    setVal('cot-meta-ref', meta.referencia);
    setVal('cot-meta-asesor', meta.asesor);
    setVal('cot-meta-moneda', meta.moneda || 'PEN');
    setVal('cot-meta-desc', meta.descuento_pct || 0);
    setVal('cot-meta-notas', meta.notas || '');
    const chk = document.getElementById('cot-meta-igv');
    if (chk) chk.checked = Boolean(meta.incluye_igv);
    const chip = document.getElementById('cot-chip-codigo');
    if (chip) {
        chip.textContent = _codigoCotizacionActiva;
        chip.style.display = _codigoCotizacionActiva ? 'inline-block' : 'none';
    }
}

function cambiarMonedaCotizacion() {
    guardarMetaCotizacion();
    sincronizarPreciosCotizacionDesdeInventario(true);
    renderTablaCotizacion();
}

function renderTablaCotizacion() {
    const tbody = document.getElementById('cotizacion-tbody');
    const resBox = document.getElementById('cot-resumen-totales');
    if (!tbody) return;
    const lista = obtenerCotizacion();
    const meta = obtenerMetaCotizacion();
    const calc = calcularTotalesCotizacion(lista, meta);

    if (!lista.length) {
        tbody.innerHTML = '<tr><td colspan="8" class="placeholder-box">Aún no has agregado repuestos. Pulsa «+ Pedido» en cualquier pieza, Kit Rápido o Plano Vectorial.</td></tr>';
        if (resBox) resBox.innerHTML = '<span style="color:var(--text-muted);">0 ítems en la proforma actual</span>';
        return;
    }

    tbody.innerHTML = lista.map((it, i) => {
        const cant = Math.max(1, parseInt(it.cantidad) || 1);
        const pu = Math.max(0, parseFloat(it.precio_unit) || 0);
        const imp = (cant * pu).toFixed(2);
        const infoInv = _inventarioCacheMemoria[it.codigo];
        const stk = infoInv ? infoInv.stock : it.stock_ref;
        const badgeStock = stk == null
            ? '<span style="color:var(--text-muted); font-size:10.5px;">—</span>'
            : (stk > 0
                ? `<span class="media-pill foto" title="${escHtml(infoInv && infoInv.ubicacion ? 'Ubicación: ' + infoInv.ubicacion : 'Disponible')}">${stk} und</span>`
                : `<span style="color:#f87171; font-size:10.5px; font-weight:700;">Sin stock</span>`);
        return `
            <tr>
                <td style="font-family:var(--font-mono); font-size:10.5px; color:var(--text-muted);">
                    <div>${escHtml(it.vin)}</div>
                    ${it.modelo ? `<div style="font-size:10px; color:var(--text-secondary);">${escHtml(it.modelo)}</div>` : ''}
                </td>
                <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400); cursor:pointer;" onclick="toggleModalCotizacion(); mostrarDetalle('${escHtml(it.codigo)}')">${escHtml(it.codigo)}</td>
                <td style="font-size:12px;">${escHtml(it.nombre)}</td>
                <td>${badgeStock}</td>
                <td><input type="number" min="1" value="${cant}" class="input-glass" style="width:60px; padding:3px 6px; font-family:var(--font-mono);" onchange="actualizarCantCotizacion(${i}, this.value)"></td>
                <td>
                    <input type="number" min="0" step="0.50" value="${pu ? pu.toFixed(2) : ''}" placeholder="0.00" class="input-glass" style="width:92px; padding:3px 6px; font-family:var(--font-mono); text-align:right;" onchange="actualizarPrecioCotizacion(${i}, this.value)">
                </td>
                <td style="text-align:right; font-family:var(--font-mono); font-weight:700; color:var(--text-primary);">${calc.simbolo} ${imp}</td>
                <td style="text-align:center;"><button type="button" class="btn-copy" onclick="eliminarDeCotizacion(${i})">✕</button></td>
            </tr>
        `;
    }).join('');

    if (resBox) {
        resBox.innerHTML = `
            <div style="color:var(--text-secondary);">
                Ítems: <b>${lista.length}</b> · Unidades: <b>${calc.unidades}</b>
                ${_codigoCotizacionActiva ? ` · Nube: <b style="color:var(--amber-400); font-family:var(--font-mono);">${escHtml(_codigoCotizacionActiva)}</b>` : ''}
            </div>
            <div style="display:flex; align-items:center; gap:14px; flex-wrap:wrap; font-family:var(--font-mono);">
                ${calc.montoDesc > 0 ? `<span style="color:#f87171;">Desc. (${calc.descPct}%): -${calc.simbolo} ${calc.montoDesc.toFixed(2)}</span>` : ''}
                <span>Subtotal: <b>${calc.simbolo} ${calc.subtotal.toFixed(2)}</b></span>
                ${meta.incluye_igv ? `<span>IGV 18%: <b>${calc.simbolo} ${calc.igv.toFixed(2)}</b></span>` : ''}
                <span style="font-size:14.5px; font-weight:800; color:var(--amber-400); background:rgba(245,158,11,0.12); padding:4px 10px; border-radius:6px; border:1px solid rgba(245,158,11,0.35);">
                    TOTAL: ${calc.simbolo} ${calc.total.toFixed(2)}
                </span>
            </div>
        `;
    }
}

function actualizarCantCotizacion(i, val) {
    const lista = obtenerCotizacion();
    if (lista[i]) {
        lista[i].cantidad = Math.max(1, parseInt(val) || 1);
        guardarCotizacion(lista);
    }
}

async function actualizarPrecioCotizacion(i, val) {
    const lista = obtenerCotizacion();
    if (!lista[i]) return;
    const nuevoPrecio = Math.max(0, parseFloat(val) || 0);
    lista[i].precio_unit = nuevoPrecio;
    guardarCotizacion(lista);

    // Persistir también el precio referencial en inventario_precios para futuras cotizaciones
    if (nuevoPrecio > 0 && lista[i].codigo) {
        const meta = obtenerMetaCotizacion();
        const cod = lista[i].codigo;
        const prev = _inventarioCacheMemoria[cod] || { stock: 0, precio_pen: 0, precio_usd: 0, ubicacion: '' };
        const payload = {
            codigo_parte: cod,
            stock: prev.stock || 0,
            precio_pen: meta.moneda === 'USD' ? (prev.precio_pen || 0) : nuevoPrecio,
            precio_usd: meta.moneda === 'USD' ? nuevoPrecio : (prev.precio_usd || 0),
            ubicacion: prev.ubicacion || ''
        };
        _inventarioCacheMemoria[cod] = payload;
        try {
            await fetch('/api/inventario/guardar-item', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
        } catch (e) {}
    }
}

function _generarTextoCotizacionWhatsApp() {
    const lista = obtenerCotizacion();
    const meta = guardarMetaCotizacion();
    const calc = calcularTotalesCotizacion(lista, meta);
    const tienePrecios = calc.total > 0;
    const urlCot = _codigoCotizacionActiva ? `${window.location.origin}/?cot=${encodeURIComponent(_codigoCotizacionActiva)}` : '';

    const lineasCab = [
        `🚛 *PROFORMA DE REPUESTOS FOTON${_codigoCotizacionActiva ? ' · ' + _codigoCotizacionActiva : ''}*`,
        meta.cliente ? `👤 Cliente: *${meta.cliente}*` : '',
        meta.referencia ? `🔖 Placa / Ref: *${meta.referencia}*` : '',
        meta.asesor ? `🧑‍💼 Asesor: ${meta.asesor}` : ''
    ].filter(Boolean);

    const lineasItems = lista.map((it, idx) => {
        const cant = Math.max(1, parseInt(it.cantidad) || 1);
        const pu = Math.max(0, parseFloat(it.precio_unit) || 0);
        const precioTxt = pu > 0 ? ` · ${calc.simbolo} ${(cant * pu).toFixed(2)} (${calc.simbolo} ${pu.toFixed(2)} c/u)` : '';
        return `${idx + 1}. *${it.codigo}* — ${it.nombre} | Cant: *${cant}*${precioTxt}`;
    });

    const lineasPie = [];
    if (tienePrecios) {
        lineasPie.push('────────────────────');
        if (calc.montoDesc > 0) lineasPie.push(`Descuento (${calc.descPct}%): -${calc.simbolo} ${calc.montoDesc.toFixed(2)}`);
        if (meta.incluye_igv) {
            lineasPie.push(`Subtotal: ${calc.simbolo} ${calc.subtotal.toFixed(2)}`);
            lineasPie.push(`IGV (18%): ${calc.simbolo} ${calc.igv.toFixed(2)}`);
        }
        lineasPie.push(`💰 *TOTAL: ${calc.simbolo} ${calc.total.toFixed(2)}*`);
    }
    if (meta.notas) lineasPie.push(`📌 _${meta.notas}_`);
    if (urlCot) lineasPie.push(`🔗 Ver proforma interactiva: ${urlCot}`);

    return [...lineasCab, '', ...lineasItems, ...(lineasPie.length ? ['', ...lineasPie] : [])].join('\n');
}

function copiarCotizacionPortapapeles() {
    const lista = obtenerCotizacion();
    if (!lista.length) return;
    const txt = _generarTextoCotizacionWhatsApp();
    copiarTextoSeguro(txt, 'Proforma copiada lista para WhatsApp o Correo');
}

async function enviarCotizacionWhatsAppDirecto() {
    const lista = obtenerCotizacion();
    if (!lista.length) {
        mostrarToast('Agrega al menos un repuesto a la proforma', 'error');
        return;
    }
    // Guardar automáticamente en la nube para incluir el link interactivo en el mensaje
    if (!_codigoCotizacionActiva) {
        await guardarCotizacionEnNube(true);
    }
    const meta = guardarMetaCotizacion();
    const txt = _generarTextoCotizacionWhatsApp();
    let fono = (meta.telefono || '').replace(/[^0-9]/g, '');
    if (fono.length === 9 && fono.startsWith('9')) fono = '51' + fono;
    const baseWa = fono.length >= 10 ? `https://wa.me/${fono}` : `https://wa.me/`;
    window.open(`${baseWa}?text=${encodeURIComponent(txt)}`, '_blank');
}

async function guardarCotizacionEnNube(silencioso = false) {
    const lista = obtenerCotizacion();
    if (!lista.length) {
        if (!silencioso) mostrarToast('Agrega repuestos antes de guardar la proforma', 'error');
        return null;
    }
    const meta = guardarMetaCotizacion();
    try {
        const res = await fetch('/api/cotizaciones/guardar', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                codigo_cot: _codigoCotizacionActiva || '',
                ...meta,
                items: lista
            })
        });
        const d = await res.json();
        if (!res.ok || d.error) {
            if (!silencioso) mostrarToast(d.error || 'Error guardando proforma', 'error');
            return null;
        }
        _codigoCotizacionActiva = d.codigo_cot;
        sincronizarInputsMetaCotizacion();
        renderTablaCotizacion();
        const link = `${window.location.origin}/?cot=${encodeURIComponent(d.codigo_cot)}`;
        if (!silencioso) {
            copiarTextoSeguro(link, `☁️ Proforma ${d.codigo_cot} guardada y enlace copiado`);
        }
        return d.codigo_cot;
    } catch (e) {
        if (!silencioso) mostrarToast('No se pudo conectar para guardar la proforma', 'error');
        return null;
    }
}

async function cargarHistorialCotizacionesNube(q = '') {
    const tbody = document.getElementById('cot-hist-tbody');
    if (!tbody) return;
    tbody.innerHTML = '<tr><td colspan="7" class="placeholder-box">Consultando proformas en Supabase...</td></tr>';
    try {
        const res = await fetch(`/api/cotizaciones/listar?q=${encodeURIComponent(q || '')}`);
        const d = await res.json();
        const filas = d.cotizaciones || [];
        if (!filas.length) {
            tbody.innerHTML = '<tr><td colspan="7" class="placeholder-box">Aún no hay proformas guardadas en la nube. Usa «☁️ Guardar Proforma + Link».</td></tr>';
            return;
        }
        tbody.innerHTML = filas.map(c => {
            const fecha = c.creado_en ? new Date(c.creado_en).toLocaleString('es-PE', { dateStyle: 'short', timeStyle: 'short' }) : '—';
            const simb = _simboloMoneda(c.moneda);
            return `
                <tr>
                    <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400);">${escHtml(c.codigo_cot)}</td>
                    <td style="font-size:11px; color:var(--text-muted);">${escHtml(fecha)}</td>
                    <td style="font-weight:600;">${escHtml(c.cliente)}</td>
                    <td style="font-family:var(--font-mono); font-size:11px;">${escHtml(c.referencia || '—')}</td>
                    <td>${c.num_items} ítem${c.num_items === 1 ? '' : 's'}</td>
                    <td style="text-align:right; font-family:var(--font-mono); font-weight:700;">${simb} ${Number(c.total || 0).toFixed(2)}</td>
                    <td style="text-align:center; white-space:nowrap;">
                        <button type="button" class="btn-action-primary" style="padding:3px 8px;" onclick="abrirCotizacionDesdeNube('${escHtml(c.codigo_cot)}')">Cargar</button>
                        <button type="button" class="btn-copy" onclick="copiarTextoSeguro(window.location.origin + '/?cot=${escHtml(c.codigo_cot)}', 'Link de proforma copiado')">🔗 Link</button>
                    </td>
                </tr>
            `;
        }).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="7" class="placeholder-box">Error al consultar el historial.</td></tr>';
    }
}

async function abrirCotizacionDesdeNube(codigoCot, abrirModal = true) {
    if (!codigoCot) return;
    try {
        const res = await fetch(`/api/cotizaciones/${encodeURIComponent(codigoCot)}`);
        if (!res.ok) {
            mostrarToast(`Proforma ${codigoCot} no encontrada`, 'error');
            return;
        }
        const d = await res.json();
        _codigoCotizacionActiva = d.codigo_cot;
        localStorage.setItem('foton_cotizacion_meta', JSON.stringify({
            cliente: d.cliente || '',
            telefono: d.telefono || '',
            referencia: d.referencia || '',
            asesor: d.asesor || '',
            moneda: d.moneda || 'PEN',
            incluye_igv: Boolean(d.incluye_igv),
            descuento_pct: d.descuento_pct || 0,
            notas: d.notas || ''
        }));
        guardarCotizacion(d.items || []);
        if (abrirModal) {
            toggleModalCotizacion('actual');
        }
        sincronizarInputsMetaCotizacion();
        mostrarToast(`☁️ Proforma ${d.codigo_cot} cargada (${(d.items || []).length} ítems)`, 'success');
    } catch (e) {
        mostrarToast('Error al cargar proforma de la nube', 'error');
    }
}

async function cargarResumenStockModal() {
    const kpiBox = document.getElementById('cot-stock-kpis');
    const tbody = document.getElementById('cot-stock-tbody');
    if (!tbody) return;
    tbody.innerHTML = '<tr><td colspan="6" class="placeholder-box">Cargando maestro de stock y precios...</td></tr>';
    try {
        const res = await fetch('/api/inventario/resumen');
        const d = await res.json();
        const r = d.resumen || {};
        if (kpiBox) {
            kpiBox.innerHTML = `
                <div style="background:var(--bg-elevated); border:1px solid var(--border-subtle); border-radius:7px; padding:9px 12px;">
                    <div style="font-size:10.5px; color:var(--text-muted); text-transform:uppercase;">Códigos OEM con Precio/Stock</div>
                    <div style="font-size:19px; font-weight:800; color:var(--amber-400); font-family:var(--font-mono);">${Number(r.total_skus || 0).toLocaleString()}</div>
                </div>
                <div style="background:var(--bg-elevated); border:1px solid var(--border-subtle); border-radius:7px; padding:9px 12px;">
                    <div style="font-size:10.5px; color:var(--text-muted); text-transform:uppercase;">SKUs Disponibles (&gt;0)</div>
                    <div style="font-size:19px; font-weight:800; color:var(--emerald-500); font-family:var(--font-mono);">${Number(r.con_stock || 0).toLocaleString()}</div>
                </div>
                <div style="background:var(--bg-elevated); border:1px solid var(--border-subtle); border-radius:7px; padding:9px 12px;">
                    <div style="font-size:10.5px; color:var(--text-muted); text-transform:uppercase;">Unidades Físicas Totales</div>
                    <div style="font-size:19px; font-weight:800; color:#60a5fa; font-family:var(--font-mono);">${Number(r.unidades_totales || 0).toLocaleString()}</div>
                </div>
            `;
        }
        const items = d.items || [];
        if (!items.length) {
            tbody.innerHTML = '<tr><td colspan="6" class="placeholder-box">Aún no se han importado precios ni stock. Pega tu tabla de Excel arriba o pulsa «✨ Ver ejemplo».</td></tr>';
            return;
        }
        items.forEach(u => { _inventarioCacheMemoria[u.codigo_parte] = u; });
        tbody.innerHTML = items.map(u => `
            <tr onclick="toggleModalCotizacion(); mostrarDetalle('${escHtml(u.codigo_parte)}')">
                <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400);">${escHtml(u.codigo_parte)}</td>
                <td>${escHtml(u.nombre || u.codigo_parte)}</td>
                <td><span class="media-pill ${u.stock > 0 ? 'foto' : ''}">${u.stock} und</span></td>
                <td style="font-family:var(--font-mono);">S/ ${Number(u.precio_pen || 0).toFixed(2)}</td>
                <td style="font-family:var(--font-mono);">US$ ${Number(u.precio_usd || 0).toFixed(2)}</td>
                <td style="font-size:11px; color:var(--text-muted);">${escHtml(u.ubicacion || '—')}</td>
            </tr>
        `).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="6" class="placeholder-box">Error consultando inventario.</td></tr>';
    }
}

function insertarEjemploStockCSV() {
    const ta = document.getElementById('cot-stock-textarea');
    if (!ta) return;
    ta.value = [
        'CODIGO_OEM;STOCK;PRECIO_SOLES;PRECIO_USD;UBICACION',
        'V1161020001A0;8;420.00;112.00;ANAQUEL-A1',
        'V1161030001A0;6;485.00;129.00;ANAQUEL-A1',
        'V1163030001A0;14;165.00;44.00;MOSTRADOR-B2',
        'H4342051101A0;5;190.00;51.00;CARROCERIA-C4'
    ].join('\n');
}

function cargarArchivoStockCSV(files) {
    if (!files || !files.length) return;
    const reader = new FileReader();
    reader.onload = ev => {
        const ta = document.getElementById('cot-stock-textarea');
        if (ta) ta.value = String(ev.target.result || '');
        mostrarToast('Archivo cargado. Pulsa «Guardar Stock y Precios en Supabase»', 'info');
    };
    reader.readAsText(files[0], 'utf-8');
}

async function importarStockPreciosMasivo() {
    const ta = document.getElementById('cot-stock-textarea');
    const txt = (ta && ta.value || '').trim();
    if (!txt) {
        mostrarToast('Pega al menos una fila de códigos con stock/precios', 'error');
        return;
    }
    try {
        const res = await fetch('/api/inventario/importar', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ csv_texto: txt })
        });
        const d = await res.json();
        if (!res.ok || d.error) {
            mostrarToast(d.error || 'Error importando stock', 'error');
            return;
        }
        mostrarToast(`✅ ${d.importados} códigos OEM actualizados en Supabase`, 'success');
        if (ta) ta.value = '';
        await cargarResumenStockModal();
        await sincronizarPreciosCotizacionDesdeInventario(false);
    } catch (e) {
        mostrarToast('Error de red al importar inventario', 'error');
    }
}

function exportarCotizacionCSV() {
    const lista = obtenerCotizacion();
    if (!lista.length) return;
    const meta = guardarMetaCotizacion();
    const sep = ';';
    const cab = ['Item', 'VIN', 'Codigo_OEM', 'Descripcion', 'Cantidad', `Precio_Unit_${meta.moneda}`, `Importe_${meta.moneda}`].join(sep);
    const filas = lista.map((it, i) => {
        const cant = Math.max(1, parseInt(it.cantidad) || 1);
        const pu = Math.max(0, parseFloat(it.precio_unit) || 0);
        return [
            i + 1,
            it.vin,
            `"${(it.codigo || '').replace(/"/g, '""')}"`,
            `"${(it.nombre || '').replace(/"/g, '""')}"`,
            cant,
            pu.toFixed(2),
            (cant * pu).toFixed(2)
        ].join(sep);
    });
    descargarArchivoCSV([cab, ...filas].join('\r\n'), `${_codigoCotizacionActiva || 'Proforma_FOTON'}.csv`);
    mostrarToast('Archivo Excel (CSV) descargado', 'success');
}

function imprimirCotizacionPDF() {
    const lista = obtenerCotizacion();
    if (!lista.length) {
        mostrarToast('Agrega al menos un repuesto antes de generar el PDF', 'error');
        return;
    }
    const meta = guardarMetaCotizacion();
    const calc = calcularTotalesCotizacion(lista, meta);
    const mostrarPrecios = calc.total > 0;
    const fecha = new Date().toLocaleString('es-PE');
    const nroOrden = _codigoCotizacionActiva || ('COT-' + Date.now().toString().slice(-6));

    const win = window.open('', '_blank', 'width=940,height=780');
    if (!win) {
        mostrarToast('Permite ventanas emergentes para generar el PDF', 'error');
        return;
    }
    win.document.write(`<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8"><title>Proforma ${escHtml(nroOrden)} - FOTON EPC</title>
<style>
    body { font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; margin: 28px; font-size: 12px; }
    .top { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 3px solid #f59e0b; padding-bottom: 14px; margin-bottom: 16px; }
    .brand { font-size: 20px; font-weight: 800; letter-spacing: 0.02em; }
    .brand span { background: #f59e0b; color: #000; padding: 2px 8px; border-radius: 4px; margin-right: 6px; }
    .meta-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; background: #f8fafc; border: 1px solid #e2e8f0; padding: 12px; border-radius: 6px; margin-bottom: 16px; }
    .meta-grid div b { display: block; font-size: 10px; text-transform: uppercase; color: #64748b; margin-bottom: 2px; }
    table { width: 100%; border-collapse: collapse; margin-top: 6px; }
    th { background: #0f172a; color: #fff; text-transform: uppercase; font-size: 10px; padding: 8px 9px; text-align: left; }
    td { padding: 7px 9px; border-bottom: 1px solid #cbd5e1; vertical-align: middle; }
    tr:nth-child(even) td { background: #f8fafc; }
    .mono { font-family: Consolas, monospace; font-weight: 700; }
    .totales-box { margin-top: 14px; margin-left: auto; width: 290px; border: 1px solid #cbd5e1; border-radius: 6px; overflow: hidden; }
    .tot-row { display: flex; justify-content: space-between; padding: 6px 12px; font-size: 12px; border-bottom: 1px solid #e2e8f0; }
    .tot-row.grand { background: #0f172a; color: #fbbf24; font-weight: 800; font-size: 14px; border-bottom: none; }
    .notas { margin-top: 12px; padding: 8px 12px; background: #fffbeb; border-left: 3px solid #f59e0b; font-size: 11px; color: #475569; }
    .firmas { margin-top: 48px; display: flex; justify-content: space-around; text-align: center; color: #475569; }
    .firmas div { width: 220px; border-top: 1px solid #94a3b8; padding-top: 6px; }
    @media print { body { margin: 12mm; } }
</style></head><body>
    <div class="top">
        <div>
            <div class="brand"><span>FOTON</span> PROFORMA COMERCIAL DE REPUESTOS</div>
            <div style="color:#475569; margin-top:4px;">Catálogo Electrónico Oficial OEM · Moneda: ${meta.moneda === 'USD' ? 'Dólares Americanos (US$)' : 'Soles (S/)'}</div>
        </div>
        <div style="text-align:right;">
            <div style="font-size:16px; font-weight:800;">${escHtml(nroOrden)}</div>
            <div style="color:#64748b;">Fecha: ${escHtml(fecha)}</div>
        </div>
    </div>
    <div class="meta-grid">
        <div><b>Cliente / Razón Social</b>${escHtml(meta.cliente || 'Mostrador General')}</div>
        <div><b>Teléfono / WhatsApp</b>${escHtml(meta.telefono || '—')}</div>
        <div><b>Placa / OT / Referencia</b>${escHtml(meta.referencia || '—')}</div>
        <div><b>Asesor de Repuestos</b>${escHtml(meta.asesor || '—')}</div>
    </div>
    <table>
        <thead>
            <tr>
                <th style="width:5%;">#</th>
                <th style="width:19%;">VIN / Chasis</th>
                <th style="width:20%;">Código OEM</th>
                <th style="width:${mostrarPrecios ? '32%' : '46%'};">Descripción Técnica</th>
                <th style="width:8%; text-align:right;">Cant.</th>
                ${mostrarPrecios ? `<th style="width:8%; text-align:right;">P. Unit.</th><th style="width:8%; text-align:right;">Importe</th>` : ''}
            </tr>
        </thead>
        <tbody>
            ${lista.map((it, i) => {
                const cant = Math.max(1, parseInt(it.cantidad) || 1);
                const pu = Math.max(0, parseFloat(it.precio_unit) || 0);
                return `
                    <tr>
                        <td>${i + 1}</td>
                        <td class="mono" style="font-size:10.5px;">${escHtml(it.vin)}</td>
                        <td class="mono">${escHtml(it.codigo)}</td>
                        <td>${escHtml(it.nombre)}</td>
                        <td style="text-align:right; font-weight:700;">${cant}</td>
                        ${mostrarPrecios ? `<td class="mono" style="text-align:right;">${calc.simbolo} ${pu.toFixed(2)}</td><td class="mono" style="text-align:right;">${calc.simbolo} ${(cant * pu).toFixed(2)}</td>` : ''}
                    </tr>
                `;
            }).join('')}
        </tbody>
    </table>
    ${mostrarPrecios ? `
        <div class="totales-box">
            ${calc.montoDesc > 0 ? `<div class="tot-row"><span>Descuento (${calc.descPct}%)</span><span class="mono">-${calc.simbolo} ${calc.montoDesc.toFixed(2)}</span></div>` : ''}
            <div class="tot-row"><span>Subtotal (${calc.unidades} und.)</span><span class="mono">${calc.simbolo} ${calc.subtotal.toFixed(2)}</span></div>
            ${meta.incluye_igv ? `<div class="tot-row"><span>I.G.V. (18%)</span><span class="mono">${calc.simbolo} ${calc.igv.toFixed(2)}</span></div>` : ''}
            <div class="tot-row grand"><span>TOTAL A PAGAR</span><span class="mono">${calc.simbolo} ${calc.total.toFixed(2)}</span></div>
        </div>
    ` : `<div style="margin-top:14px; text-align:right; font-weight:700;">Total de ítems: ${lista.length} · Total unidades solicitadas: ${calc.unidades}</div>`}
    ${meta.notas ? `<div class="notas"><b>Condiciones comerciales:</b> ${escHtml(meta.notas)}</div>` : ''}
    <div class="firmas">
        <div>Conformidad Cliente / Taller</div>
        <div>Área Comercial de Repuestos FOTON</div>
    </div>
    <script>window.onload = () => setTimeout(() => window.print(), 250);<\/script>
</body></html>`);
    win.document.close();
}

// ---------- COPILOT TÉCNICO IA (ASESOR EXPERTO DE VENTAS FOTON) ----------
let _historialAgente = [];
let _agenteOcupado = false;
let _familiasBjCache = null;
let _kitsRespuestaCache = {};
let _textosRespuestaCache = {};
let _msgAgenteSeq = 0;
let _imagenesPendientesAgente = []; // [{ id, dataUrl, mime_type, data_base64, nombre }]

function abrirEscanerFotoIA() {
    const p = document.getElementById('agente-panel');
    if (p && !p.classList.contains('open')) {
        p.classList.add('open');
        p.classList.remove('minimized');
        actualizarContextoAgenteUI();
    } else if (p && p.classList.contains('minimized')) {
        minimizarAgente(false);
    }
    _sincronizarVisibilidadLauncherAgente();
    dispararSelectorImagenAgente();
}

function dispararSelectorImagenAgente() {
    const p = document.getElementById('agente-panel');
    if (p && p.classList.contains('minimized')) minimizarAgente(false);
    const fi = document.getElementById('agente-file-input');
    if (fi) {
        fi.value = '';
        fi.click();
    }
}

function _comprimirArchivoImagen(file, maxLado = 1600, calidad = 0.84) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onerror = () => reject(new Error('No se pudo leer la imagen'));
        reader.onload = ev => {
            const img = new Image();
            img.onerror = () => reject(new Error('Formato de imagen inválido'));
            img.onload = () => {
                let w = img.naturalWidth || img.width;
                let h = img.naturalHeight || img.height;
                if (w > maxLado || h > maxLado) {
                    if (w >= h) {
                        h = Math.round((h * maxLado) / w);
                        w = maxLado;
                    } else {
                        w = Math.round((w * maxLado) / h);
                        h = maxLado;
                    }
                }
                const canvas = document.createElement('canvas');
                canvas.width = w;
                canvas.height = h;
                const ctx = canvas.getContext('2d');
                ctx.fillStyle = '#ffffff';
                ctx.fillRect(0, 0, w, h);
                ctx.imageSmoothingEnabled = true;
                ctx.imageSmoothingQuality = 'high';
                ctx.drawImage(img, 0, 0, w, h);
                const dataUrl = canvas.toDataURL('image/jpeg', calidad);
                const comaIdx = dataUrl.indexOf(',');
                resolve({
                    id: `img_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
                    dataUrl,
                    mime_type: 'image/jpeg',
                    data_base64: comaIdx >= 0 ? dataUrl.slice(comaIdx + 1) : dataUrl,
                    nombre: file.name || 'foto_whatsapp.jpg',
                });
            };
            img.src = ev.target.result;
        };
        reader.readAsDataURL(file);
    });
}

async function manejarArchivosImagenAgente(fileList) {
    const archivos = [...(fileList || [])].filter(f => f && f.type && f.type.startsWith('image/'));
    if (!archivos.length) return;

    const p = document.getElementById('agente-panel');
    if (p && !p.classList.contains('open')) {
        p.classList.add('open');
        p.classList.remove('minimized');
        actualizarContextoAgenteUI();
    } else if (p && p.classList.contains('minimized')) {
        minimizarAgente(false);
    }
    _sincronizarVisibilidadLauncherAgente();

    for (const f of archivos) {
        if (_imagenesPendientesAgente.length >= 3) {
            mostrarToast('Máximo 3 fotos por consulta', 'info');
            break;
        }
        try {
            const procesada = await _comprimirArchivoImagen(f);
            _imagenesPendientesAgente.push(procesada);
        } catch (err) {
            mostrarToast('No se pudo procesar una de las imágenes', 'error');
        }
    }
    renderizarBarraAdjuntosAgente();
    const inp = document.getElementById('agente-input');
    if (inp) inp.focus();
}

function quitarImagenPendienteAgente(idImg) {
    _imagenesPendientesAgente = _imagenesPendientesAgente.filter(x => x.id !== idImg);
    renderizarBarraAdjuntosAgente();
}

function renderizarBarraAdjuntosAgente() {
    const bar = document.getElementById('agente-adjuntos-bar');
    const btnEnviar = document.getElementById('agente-btn-enviar');
    if (!bar) return;
    if (!_imagenesPendientesAgente.length) {
        bar.style.display = 'none';
        bar.innerHTML = '';
        if (btnEnviar) btnEnviar.textContent = 'Consultar';
        return;
    }
    bar.style.display = 'flex';
    if (btnEnviar) btnEnviar.textContent = `Escanear (${_imagenesPendientesAgente.length})`;
    bar.innerHTML = `
        ${_imagenesPendientesAgente.map(im => `
            <div class="agente-adjunto-item" title="Foto lista para escanear con IA">
                <img src="${im.dataUrl}" alt="Vista previa" onclick="abrirLightbox('${im.dataUrl}')">
                <button type="button" class="agente-adjunto-remove" onclick="quitarImagenPendienteAgente('${im.id}')" title="Quitar foto">✕</button>
            </div>
        `).join('')}
        <div style="font-size:11px; color:var(--text-secondary); line-height:1.35;">
            <strong style="color:var(--amber-400);">${_imagenesPendientesAgente.length}/3 foto${_imagenesPendientesAgente.length === 1 ? '' : 's'} lista${_imagenesPendientesAgente.length === 1 ? '' : 's'}</strong><br>
            Pulsa <b>Enter</b> o <b>Escanear</b> (o agrega una nota opcional).
        </div>
    `;
}

function actualizarContextoAgenteUI() {
    const bar = document.getElementById('agente-ctx-bar');
    const txt = document.getElementById('agente-ctx-texto');
    const topTit = document.getElementById('agente-topbar-titulo');
    if (!bar || !txt) return;
    if (vinActivo) {
        const mod = (vehiculoInfoActual && vehiculoInfoActual.modelo_comercial) ? `${vehiculoInfoActual.modelo_comercial}` : 'FOTON';
        const bj = (vehiculoInfoActual && vehiculoInfoActual.modelo_bj) ? ` · ${vehiculoInfoActual.modelo_bj}` : '';
        bar.style.background = 'rgba(16, 185, 129, 0.12)';
        txt.innerHTML = `🚛 <strong style="color:var(--emerald-500); font-family:var(--font-mono);">${escHtml(mod + bj)}</strong> <span style="opacity:0.8;">(${escHtml(vinActivo)})</span>`;
        if (topTit && document.getElementById('agente-panel').classList.contains('minimized')) {
            topTit.textContent = `Asesor IA · ${mod}${bj}`;
        } else if (topTit) {
            topTit.textContent = 'Asesor Experto Ventas FOTON';
        }
    } else {
        bar.style.background = 'rgba(245, 158, 11, 0.08)';
        txt.textContent = '🌐 Modo Flota Global (sin chasis activo)';
        if (topTit) topTit.textContent = 'Asesor Experto Ventas FOTON';
    }
}

function _sincronizarVisibilidadLauncherAgente() {
    const p = document.getElementById('agente-panel');
    const launcher = document.getElementById('agente-launcher');
    if (!p) return;
    const abierto = p.classList.contains('open');
    const minimizado = p.classList.contains('minimized');
    document.body.classList.toggle('ai-panel-open', abierto && !minimizado);
    // Cuando la ventana del agente está abierta (o minimizada), ocultar la píldora inferior para cero solapamiento
    if (launcher) launcher.style.display = abierto ? 'none' : 'flex';
}

function toggleDockAgente(forzarDock) {
    const p = document.getElementById('agente-panel');
    const btnDock = document.getElementById('agente-btn-dock');
    const btnExp = document.getElementById('agente-btn-exp');
    const nuevoEstado = typeof forzarDock === 'boolean' ? forzarDock : !document.body.classList.contains('ai-docked');
    document.body.classList.toggle('ai-docked', nuevoEstado);
    localStorage.setItem('foton_ai_dock', nuevoEstado ? '1' : '0');
    if (nuevoEstado && p) p.classList.remove('expanded', 'minimized');
    if (btnDock) {
        btnDock.style.color = nuevoEstado ? 'var(--amber-400)' : '';
        btnDock.style.borderColor = nuevoEstado ? 'var(--amber-500)' : '';
        btnDock.title = nuevoEstado ? 'Desacoplar a ventana flotante' : 'Acoplar como columna lateral fija';
    }
    if (btnExp) btnExp.style.display = nuevoEstado ? 'none' : 'inline-block';
    _sincronizarVisibilidadLauncherAgente();
}

function toggleAgente() {
    const p = document.getElementById('agente-panel');
    const abierto = p.classList.contains('open');
    if (abierto) {
        p.classList.remove('open', 'minimized');
    } else {
        p.classList.add('open');
        p.classList.remove('minimized');
        const btnMin = document.getElementById('agente-btn-min');
        if (btnMin) btnMin.textContent = '−';
        actualizarContextoAgenteUI();
        setTimeout(() => {
            const inp = document.getElementById('agente-input');
            if (inp) inp.focus();
        }, 80);
    }
    _sincronizarVisibilidadLauncherAgente();
}

function minimizarAgente(forzarEstado) {
    const p = document.getElementById('agente-panel');
    const btnMin = document.getElementById('agente-btn-min');
    const minAhora = typeof forzarEstado === 'boolean' ? forzarEstado : !p.classList.contains('minimized');
    if (minAhora && document.body.classList.contains('ai-docked')) {
        toggleDockAgente(false);
    }
    p.classList.toggle('minimized', minAhora);
    if (minAhora) {
        p.classList.remove('expanded');
        if (btnMin) btnMin.textContent = '▲';
    } else {
        if (btnMin) btnMin.textContent = '−';
    }
    _sincronizarVisibilidadLauncherAgente();
    actualizarContextoAgenteUI();
}

function toggleExpandirAgente() {
    const p = document.getElementById('agente-panel');
    if (p.classList.contains('minimized')) minimizarAgente(false);
    p.classList.toggle('expanded');
}

async function toggleSelectorModelosAgente() {
    const drawer = document.getElementById('agente-modelos-drawer');
    if (!drawer) return;
    const abrir = !drawer.classList.contains('open');
    drawer.classList.toggle('open', abrir);
    if (abrir) {
        if (!_familiasBjCache) {
            try {
                const res = await fetch('/api/agente/modelos-bj');
                const d = await res.json();
                _familiasBjCache = d.familias || {};
            } catch (e) {
                _familiasBjCache = {};
            }
        }
        renderSelectorModelosAgente('');
        const inp = document.getElementById('agente-filtro-bj');
        if (inp) { inp.value = ''; inp.focus(); }
    }
}

function renderSelectorModelosAgente(filtro = '') {
    const cont = document.getElementById('agente-modelos-lista');
    if (!cont || !_familiasBjCache) return;
    const f = (filtro || '').trim().toLowerCase();
    const bloques = [];
    Object.entries(_familiasBjCache).forEach(([marca, items]) => {
        const filtrados = items.filter(it => {
            if (!f) return true;
            const blob = `${marca} ${it.sub_marca} ${it.modelo_bj} ${it.codigo_vehiculo} ${it.division}`.toLowerCase();
            return blob.includes(f);
        });
        if (!filtrados.length) return;
        bloques.push(`
            <div class="modelo-familia-titulo">${escHtml(marca)}</div>
            <div class="modelo-bj-grid">
                ${filtrados.map(it => `
                    <button type="button" class="modelo-bj-chip" onclick="seleccionarModeloDesdeAgente('${escHtml(it.vin_ejemplo)}', '${escHtml(it.sub_marca)}', '${escHtml(it.modelo_bj || '')}')">
                        <span>${escHtml(it.sub_marca)}</span>
                        ${it.modelo_bj ? `<span class="bj-tag">${escHtml(it.modelo_bj)}</span>` : ''}
                        <span style="font-size:9.5px; color:var(--text-muted);">${escHtml(it.codigo_vehiculo.slice(0, 10))}</span>
                    </button>
                `).join('')}
            </div>
        `);
    });
    cont.innerHTML = bloques.length ? bloques.join('') : '<div style="color:var(--text-muted); font-size:11px;">Sin modelos coincidentes.</div>';
}

function filtrarSelectorModelosAgente(val) {
    renderSelectorModelosAgente(val);
}

async function seleccionarModeloDesdeAgente(vin, subMarca, modeloBj) {
    const drawer = document.getElementById('agente-modelos-drawer');
    if (drawer) drawer.classList.remove('open');
    await cargarVinDirecto(vin);
    actualizarContextoAgenteUI();
    mostrarToast(`Modelo activo: ${subMarca}${modeloBj ? ' · ' + modeloBj : ''}`, 'success');
}

function agregarKitCompletoCotizacion(msgId) {
    const lista = _kitsRespuestaCache[msgId] || [];
    if (!lista.length) return;
    lista.forEach(p => agregarACotizacion(p.codigo, p.nombre, p.cantidad || 1));
    mostrarToast(`Se agregaron ${lista.length} repuestos del kit a tu Lista de Pedido`, 'success');
}

function copiarRespuestaWhatsApp(msgId) {
    const txt = _textosRespuestaCache[msgId] || '';
    if (!txt) return;
    const cabecera = vinActivo
        ? `📦 *ASESORÍA DE REPUESTOS FOTON* (${(vehiculoInfoActual && vehiculoInfoActual.modelo_comercial) || ''} · VIN: ${vinActivo})\n\n`
        : `📦 *ASESORÍA DE REPUESTOS FOTON*\n\n`;
    const limpio = txt.replace(/^#{1,4}\s+/gm, '*').replace(/\*\*/g, '*');
    navigator.clipboard.writeText(cabecera + limpio).then(() => {
        mostrarToast('Cotización técnica copiada lista para WhatsApp', 'success');
    });
}

function limpiarChatAgente() {
    _historialAgente = [];
    _imagenesPendientesAgente = [];
    renderizarBarraAdjuntosAgente();
    const box = document.getElementById('agente-mensajes');
    if (box) {
        box.innerHTML = `
            <div class="msg-bubble bot">
                <strong>Conversación reiniciada.</strong><br>
                Pega una foto con <strong><code>Ctrl + V</code></strong> (tarjeta VIN, código OEM o pieza usada), usa <strong>📷</strong> o elige un modelo en <strong>«🎯 Elegir Modelo / BJ»</strong>.
            </div>
        `;
    }
}

function lanzarPromptRapido(textoPrompt) {
    const inp = document.getElementById('agente-input');
    if (!inp || _agenteOcupado) return;
    const p = document.getElementById('agente-panel');
    if (p && p.classList.contains('minimized')) minimizarAgente(false);
    inp.value = textoPrompt;
    enviarConsultaAgente();
}

function _formatearMarkdownAgente(textoRaw) {
    let s = escHtml(textoRaw || '');
    s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');

    const lineas = s.split('\n');
    const out = [];
    let enLista = false;
    for (const rawL of lineas) {
        const l = rawL.trim();
        if (/^#{1,4}\s+/.test(l)) {
            if (enLista) { out.push('</ul>'); enLista = false; }
            const titulo = l.replace(/^#{1,4}\s+/, '');
            out.push(`<div style="font-weight:700; color:var(--amber-400); margin-top:8px; margin-bottom:3px; font-size:12.5px;">${titulo}</div>`);
        } else if (/^[-*•]\s+/.test(l)) {
            if (!enLista) { out.push('<ul>'); enLista = true; }
            out.push(`<li>${l.replace(/^[-*•]\s+/, '')}</li>`);
        } else {
            if (enLista) { out.push('</ul>'); enLista = false; }
            if (l === '') out.push('<div style="height:6px;"></div>');
            else out.push(`<div>${rawL}</div>`);
        }
    }
    if (enLista) out.push('</ul>');
    return out.join('');
}

async function enviarConsultaAgente() {
    if (_agenteOcupado) return;
    const input = document.getElementById('agente-input');
    const btn = document.getElementById('agente-btn-enviar');
    const txt = input.value.trim();
    const fotosEnviar = [..._imagenesPendientesAgente];

    if (!txt && !fotosEnviar.length) return;

    _agenteOcupado = true;
    if (btn) btn.disabled = true;
    _imagenesPendientesAgente = [];
    renderizarBarraAdjuntosAgente();
    actualizarContextoAgenteUI();

    const box = document.getElementById('agente-mensajes');
    const userBubble = document.createElement('div');
    userBubble.className = 'msg-bubble user';

    let htmlUser = '';
    if (fotosEnviar.length) {
        htmlUser += `<div class="user-photos-row">${fotosEnviar.map(f => `<img src="${f.dataUrl}" alt="Foto enviada" onclick="abrirLightbox('${f.dataUrl}')" title="Clic para ampliar foto enviada">`).join('')}</div>`;
    }
    if (txt) {
        htmlUser += `<div>${escHtml(txt)}</div>`;
    } else if (fotosEnviar.length) {
        htmlUser += `<div style="font-size:11.5px; opacity:0.9;">📸 Escanear fotografía${fotosEnviar.length > 1 ? 's' : ''} con IA</div>`;
    }
    userBubble.innerHTML = htmlUser;
    box.appendChild(userBubble);
    input.value = '';

    const bot = document.createElement('div');
    bot.className = 'msg-bubble bot';
    const leyendaCarga = fotosEnviar.length
        ? 'Escaneando fotografía con Visión IA (OCR VIN ISO-3779 / códigos OEM / geometría de pieza)...'
        : 'Analizando serie BJ, traduciendo términos y consultando Supabase...';
    bot.innerHTML = `<span class="typing-dots"><span></span><span></span><span></span></span> <span style="color:var(--text-secondary);">${leyendaCarga}</span>`;
    box.appendChild(bot);
    box.scrollTop = box.scrollHeight;

    try {
        const payloadImagenes = fotosEnviar.map(f => ({
            mime_type: f.mime_type,
            data_base64: f.data_base64,
        }));
        const res = await fetch('/api/agente/consultar', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                consulta: txt,
                vin_contexto: vinActivo || '',
                parte_contexto: parteActiva || '',
                historial: _historialAgente.slice(-6),
                imagenes: payloadImagenes,
            })
        });
        const d = await res.json();
        if (!res.ok || d.error) {
            bot.innerHTML = `<span style="color:var(--rose-500); font-weight:600;">⚠ ${escHtml(d.error || 'Error en la consulta')}</span>`;
        } else {
            const msgId = `m${++_msgAgenteSeq}`;
            const respTxt = d.respuesta || 'Sin respuesta.';
            const histUserTxt = txt || (fotosEnviar.length ? '[Fotografía enviada al escáner IA]' : '');
            _historialAgente.push({ role: 'user', text: histUserTxt });
            _historialAgente.push({ role: 'model', text: respTxt });
            _textosRespuestaCache[msgId] = respTxt;

            // Ejecutar acción automática inteligente en pantalla (ej. activar VIN leído en tarjeta o abrir ficha OEM)
            if (d.accion_automatica) {
                if (d.accion_automatica.tipo === 'seleccionar_vin' && d.accion_automatica.vin) {
                    const nuevoVin = d.accion_automatica.vin;
                    if (!vinActivo || vinActivo.toUpperCase() !== nuevoVin.toUpperCase()) {
                        cargarVinDirecto(nuevoVin).then(() => {
                            actualizarContextoAgenteUI();
                            mostrarToast(`🚛 Chasis activado por IA: ${d.accion_automatica.modelo_comercial || nuevoVin}`, 'success');
                        });
                    }
                } else if (d.accion_automatica.tipo === 'mostrar_parte' && d.accion_automatica.codigo) {
                    mostrarDetalle(d.accion_automatica.codigo);
                }
            }

            let htmlFinal = '';
            if (d.escaneo_ia && d.escaneo_ia.titulo) {
                htmlFinal += `
                    <div class="escaneo-ia-banner">
                        <span style="font-size:16px;">${escHtml(d.escaneo_ia.icono || '📸')}</span>
                        <div style="min-width:0;">
                            <div style="font-weight:700; color:#6ee7b7;">${escHtml(d.escaneo_ia.titulo)}</div>
                            ${d.escaneo_ia.detalle ? `<div style="color:var(--text-secondary); font-size:10.5px; overflow:hidden; text-overflow:ellipsis;">${escHtml(d.escaneo_ia.detalle)}</div>` : ''}
                        </div>
                    </div>
                `;
            }

            htmlFinal += _formatearMarkdownAgente(respTxt);

            if (d.vins_sugeridos && d.vins_sugeridos.length) {
                htmlFinal += `
                    <div style="margin-top:10px; padding-top:8px; border-top:1px dashed var(--border-strong);">
                        <div style="font-size:10.5px; color:#60a5fa; font-weight:700; text-transform:uppercase; margin-bottom:5px;">Modelos / Chasis sugeridos (clic para seleccionar):</div>
                        <div style="display:flex; flex-wrap:wrap; gap:5px;">
                            ${d.vins_sugeridos.map(v => `
                                <span class="chip-oem" style="color:#93c5fd;" onclick="seleccionarModeloDesdeAgente('${escHtml(v.vin)}', '${escHtml(v.modelo_comercial || 'FOTON')}', '${escHtml(v.modelo_bj || '')}')">
                                    🚛 ${escHtml(v.modelo_comercial || v.codigo_vehiculo)} ${v.placa ? `· ${escHtml(v.placa)}` : ''}
                                </span>
                            `).join('')}
                        </div>
                    </div>
                `;
            }

            if (d.partes && d.partes.length) {
                _kitsRespuestaCache[msgId] = d.partes;
                htmlFinal += `
                    <div class="agent-cards-grid">
                        <div style="display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap;">
                            <span style="font-size:10.5px; color:var(--amber-400); font-weight:700; text-transform:uppercase;">
                                Repuestos verificados (${d.partes.length})
                            </span>
                            ${d.partes.length >= 2 ? `<button class="btn-action-primary" style="padding:3px 9px; font-size:10.5px;" onclick="agregarKitCompletoCotizacion('${msgId}')">🛒 Agregar todo el Kit (${d.partes.length})</button>` : ''}
                        </div>
                        ${d.partes.map(p => `
                            <div class="agent-part-card">
                                <div class="agent-part-thumb" onclick="${p.foto_url ? `abrirLightbox('${escHtml(p.foto_url)}')` : `mostrarDetalle('${escHtml(p.codigo)}')`}">
                                    ${p.foto_url
                                        ? `<img src="${escHtml(p.foto_url)}" alt="Foto OEM">`
                                        : `<span style="font-size:10px; color:#64748b; font-weight:700;">OEM</span>`}
                                </div>
                                <div class="agent-part-info">
                                    <div class="agent-part-code">
                                        <span>${escHtml(p.codigo)}</span>
                                        ${p.callout ? `<span class="callout-badge" style="font-size:9.5px; padding:1px 5px;">#${escHtml(p.callout)}</span>` : ''}
                                    </div>
                                    <div class="agent-part-name" title="${escHtml(p.nombre)}">${escHtml(p.nombre)}</div>
                                    <div class="agent-part-sub">${escHtml(p.rama || 'Catálogo Oficial FOTON')}</div>
                                </div>
                                <div class="agent-part-actions">
                                    <button class="btn-copy" onclick="mostrarDetalle('${escHtml(p.codigo)}')" title="Ver ficha completa">Ficha</button>
                                    ${p.tiene_plano && p.subgrupo_codigo ? `<button class="btn-copy" style="color:#93c5fd;" onclick="abrirModalC3DConHojas('${escHtml(p.subgrupo_codigo)}', '${escHtml(p.callout || '')}', '', '${escHtml(p.codigo)}')" title="Abrir plano vectorial y ubicar globo">📐</button>` : ''}
                                    <button class="btn-action-primary" style="padding:4px 8px; font-size:11px;" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(p.nombre)}" data-cant="${escHtml(p.cantidad || '1')}" onclick="agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant)" title="Agregar a Lista de Pedido">+ Pedido</button>
                                </div>
                            </div>
                        `).join('')}
                    </div>
                `;
            }

            if (d.followups && d.followups.length) {
                htmlFinal += `
                    <div class="agent-followups-wrap">
                        ${d.followups.map(f => `<button type="button" class="agent-followup-btn" data-q="${escHtml(f)}" onclick="lanzarPromptRapido(this.dataset.q)">💬 ${escHtml(f)}</button>`).join('')}
                    </div>
                `;
            }

            htmlFinal += `
                <div class="agent-bubble-toolbar">
                    <span style="font-size:10px; color:var(--text-muted); font-family:var(--font-mono);">Verificado en Supabase · ${escHtml(d.modelo || 'Gemini IA')}</span>
                    <button type="button" class="btn-copy" style="font-size:10.5px; padding:2px 8px;" onclick="copiarRespuestaWhatsApp('${msgId}')">📋 Copiar para WhatsApp</button>
                </div>
            `;

            bot.innerHTML = htmlFinal;
        }
    } catch (e) {
        bot.innerHTML = '<span style="color:var(--rose-500);">Error de red al conectar con el asesor técnico.</span>';
    } finally {
        _agenteOcupado = false;
        if (btn) btn.disabled = false;
        box.scrollTop = box.scrollHeight;
    }
}

// ---------- INICIALIZACIÓN Y RESTAURACIÓN DESDE URL ----------
document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        const busc = document.getElementById('buscador');
        if (busc) { busc.focus(); busc.select(); }
        return;
    }
    if (e.key === 'Escape') {
        const lbModal = document.getElementById('lightbox-modal');
        if (lbModal && lbModal.classList.contains('active')) {
            cerrarLightbox();
            return;
        }
        cerrarModalC3D();
        if (typeof cerrarModalCompatibilidad === 'function') cerrarModalCompatibilidad();
        if (typeof cerrarOmnibarDropdown === 'function') cerrarOmnibarDropdown();
        const mCot = document.getElementById('modal-cotizacion');
        if (mCot && mCot.style.display === 'flex') mCot.style.display = 'none';
        return;
    }
    const lbActivo = document.getElementById('lightbox-modal');
    if (lbActivo && lbActivo.classList.contains('active')) {
        if (e.key === 'ArrowLeft' && typeof cambiarFotoLightboxDelta === 'function') {
            e.preventDefault();
            cambiarFotoLightboxDelta(-1);
        } else if (e.key === 'ArrowRight' && typeof cambiarFotoLightboxDelta === 'function') {
            e.preventDefault();
            cambiarFotoLightboxDelta(1);
        }
        return;
    }
    const modalC3D = document.getElementById('modal-c3d');
    if (modalC3D && modalC3D.classList.contains('active')) {
        const tag = document.activeElement ? document.activeElement.tagName : '';
        if (tag !== 'INPUT' && tag !== 'SELECT') {
            if (e.key === 'ArrowLeft') { e.preventDefault(); navegarHojaDelta(-1); }
            if (e.key === 'ArrowRight') { e.preventDefault(); navegarHojaDelta(1); }
        }
    }
});

document.addEventListener('DOMContentLoaded', async () => {
    if (typeof aplicarTemaVisual === 'function') {
        aplicarTemaVisual(localStorage.getItem('foton_tema') || 'dark');
    }
    if (localStorage.getItem('foton_ai_dock') === '1') {
        toggleDockAgente(true);
    }
    initSplitters();
    guardarCotizacion(obtenerCotizacion());
    renderRecientes();

    const buscInput = $('#buscador');
    buscInput.addEventListener('input', debouncedBuscarGeneral);
    buscInput.addEventListener('keydown', ev => {
        if (ev.key === 'Enter') {
            ev.preventDefault();
            cerrarOmnibarDropdown();
            if (buscInput.value.trim().length >= 2) {
                cambiarTab('buscar');
                buscarPiezas(1);
            }
        }
    });
    document.addEventListener('click', ev => {
        if (!ev.target.closest('.search-input-wrap')) {
            cerrarOmnibarDropdown();
        }
    });
    $('#filtro-vehiculo').addEventListener('input', e => filtrarVehiculosSidebar(e.target.value));

    // Escucha global de Ctrl+V para pegar capturas/fotos de WhatsApp directo al Escáner IA
    document.addEventListener('paste', ev => {
        const items = ev.clipboardData && ev.clipboardData.items ? [...ev.clipboardData.items] : [];
        const imgFiles = items
            .filter(it => it.kind === 'file' && it.type && it.type.startsWith('image/'))
            .map(it => it.getAsFile())
            .filter(Boolean);
        if (imgFiles.length) {
            ev.preventDefault();
            manejarArchivosImagenAgente(imgFiles);
            mostrarToast('📸 Imagen pegada desde portapapeles lista para escanear', 'info');
        }
    });

    // Soporte Drag & Drop sobre el panel del Asesor IA
    const panelAg = document.getElementById('agente-panel');
    if (panelAg) {
        panelAg.addEventListener('dragover', ev => {
            ev.preventDefault();
            panelAg.classList.add('drag-over');
        });
        panelAg.addEventListener('dragleave', ev => {
            if (!panelAg.contains(ev.relatedTarget)) {
                panelAg.classList.remove('drag-over');
            }
        });
        panelAg.addEventListener('drop', ev => {
            ev.preventDefault();
            panelAg.classList.remove('drag-over');
            if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files.length) {
                manejarArchivosImagenAgente(ev.dataTransfer.files);
            }
        });
    }

    const params = new URLSearchParams(window.location.search);
    const urlVin = params.get('vin');
    const urlParte = params.get('parte');
    const urlTab = params.get('tab');
    const urlCot = params.get('cot');

    await cargarVins();

    if (urlTab && ['arbol', 'kits', 'lista', 'buscar', 'inventario', 'tabla-maestra'].includes(urlTab)) {
        cambiarTab(urlTab);
    }
    if (urlVin) {
        await cargarVinDirecto(urlVin, Boolean(urlParte));
    }
    if (urlParte) {
        await mostrarDetalle(urlParte);
    }
    if (urlCot) {
        await abrirCotizacionDesdeNube(urlCot, true);
    }
});
