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

function obtenerCotizacion() {
    return JSON.parse(localStorage.getItem('foton_cotizacion') || '[]');
}

function obtenerMetaCotizacion() {
    return JSON.parse(localStorage.getItem('foton_cotizacion_meta') || '{"cliente":"","referencia":"","asesor":""}');
}

function guardarMetaCotizacion() {
    const cli = document.getElementById('cot-meta-cliente');
    const ref = document.getElementById('cot-meta-ref');
    const ase = document.getElementById('cot-meta-asesor');
    if (!cli) return;
    localStorage.setItem('foton_cotizacion_meta', JSON.stringify({
        cliente: cli.value.trim(),
        referencia: ref.value.trim(),
        asesor: ase.value.trim()
    }));
}

function guardarCotizacion(lista) {
    localStorage.setItem('foton_cotizacion', JSON.stringify(lista));
    const badge = document.getElementById('badge-cotizacion-count');
    if (badge) badge.textContent = lista.reduce((acc, it) => acc + (parseInt(it.cantidad) || 1), 0);
    renderTablaCotizacion();
}

function agregarACotizacion(codigo, nombre, cantidad = 1) {
    if (!codigo) return;
    const lista = obtenerCotizacion();
    const vinRef = vinActivo || 'GENERAL';
    const idx = lista.findIndex(x => x.codigo === codigo && x.vin === vinRef);
    if (idx >= 0) {
        lista[idx].cantidad = (parseInt(lista[idx].cantidad) || 1) + (parseInt(cantidad) || 1);
    } else {
        lista.push({
            vin: vinRef,
            modelo: (vehiculoInfoActual && vehiculoInfoActual.modelo_comercial) ? vehiculoInfoActual.modelo_comercial : '',
            codigo: codigo,
            nombre: nombre || codigo,
            cantidad: parseInt(cantidad) || 1
        });
    }
    guardarCotizacion(lista);
    mostrarToast(`Agregado a pedido: ${codigo}`, 'success');
}

function eliminarDeCotizacion(i) {
    const lista = obtenerCotizacion();
    lista.splice(i, 1);
    guardarCotizacion(lista);
}

function vaciarCotizacion() {
    guardarCotizacion([]);
    mostrarToast('Lista de pedido vaciada');
}

function toggleModalCotizacion() {
    let m = document.getElementById('modal-cotizacion');
    if (!m) {
        const meta = obtenerMetaCotizacion();
        m = document.createElement('div');
        m.id = 'modal-cotizacion';
        m.style.cssText = 'display:none; position:fixed; inset:0; background:rgba(0,0,0,0.85); z-index:15000; align-items:center; justify-content:center; backdrop-filter:blur(4px);';
        m.innerHTML = `
            <div style="width:820px; max-width:96vw; max-height:88vh; background:var(--bg-surface); border:1px solid var(--border-strong); border-radius:8px; display:flex; flex-direction:column; overflow:hidden;">
                <div style="height:50px; background:var(--bg-elevated); padding:0 16px; display:flex; align-items:center; justify-content:space-between; border-bottom:1px solid var(--border-subtle);">
                    <strong style="color:var(--amber-400); font-size:13px;">🛒 ORDEN DE PEDIDO / COTIZACIÓN TÉCNICA DE REPUESTOS</strong>
                    <button onclick="toggleModalCotizacion()" style="background:none; border:none; color:#fff; font-size:20px; cursor:pointer;">×</button>
                </div>
                <div style="padding:12px 16px; background:var(--bg-canvas); border-bottom:1px solid var(--border-subtle); display:grid; grid-template-columns:repeat(3, 1fr); gap:8px;">
                    <input type="text" id="cot-meta-cliente" class="input-glass" placeholder="Cliente / Taller / Razón Social" value="${escHtml(meta.cliente)}" oninput="guardarMetaCotizacion()">
                    <input type="text" id="cot-meta-ref" class="input-glass" placeholder="Placa / OT / Orden de Trabajo" value="${escHtml(meta.referencia)}" oninput="guardarMetaCotizacion()">
                    <input type="text" id="cot-meta-asesor" class="input-glass" placeholder="Asesor de Repuestos" value="${escHtml(meta.asesor)}" oninput="guardarMetaCotizacion()">
                </div>
                <div style="flex:1; overflow-y:auto; padding:12px;">
                    <table class="table-enterprise">
                        <thead>
                            <tr>
                                <th>VIN / Chasis</th>
                                <th>Código OEM</th>
                                <th>Descripción Técnica</th>
                                <th style="width:80px;">Cant.</th>
                                <th style="width:60px; text-align:center;">Quitar</th>
                            </tr>
                        </thead>
                        <tbody id="cotizacion-tbody"></tbody>
                    </table>
                </div>
                <div style="padding:12px 16px; background:var(--bg-elevated); border-top:1px solid var(--border-subtle); display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px;">
                    <button class="btn-copy" onclick="vaciarCotizacion()">🗑️ Vaciar Lista</button>
                    <div style="display:flex; gap:8px; flex-wrap:wrap;">
                        <button class="btn-copy" onclick="copiarCotizacionPortapapeles()">📋 Copiar WhatsApp</button>
                        <button class="btn-copy" onclick="exportarCotizacionCSV()">📥 Excel (CSV)</button>
                        <button class="btn-action-primary" onclick="imprimirCotizacionPDF()">🖨️ Generar Orden PDF</button>
                    </div>
                </div>
            </div>
        `;
        document.body.appendChild(m);
    }
    const visible = m.style.display === 'flex';
    m.style.display = visible ? 'none' : 'flex';
    if (!visible) renderTablaCotizacion();
}

function renderTablaCotizacion() {
    const tbody = document.getElementById('cotizacion-tbody');
    if (!tbody) return;
    const lista = obtenerCotizacion();
    if (!lista.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="placeholder-box">Aún no has agregado repuestos. Usa el botón "+ Pedido" en cualquier pieza, lista o plano vectorial.</td></tr>';
        return;
    }
    tbody.innerHTML = lista.map((it, i) => `
        <tr>
            <td style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${escHtml(it.vin)}</td>
            <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400); cursor:pointer;" onclick="toggleModalCotizacion(); mostrarDetalle('${escHtml(it.codigo)}')">${escHtml(it.codigo)}</td>
            <td>${escHtml(it.nombre)}</td>
            <td><input type="number" min="1" value="${escHtml(it.cantidad)}" style="width:62px; background:var(--bg-card); color:#fff; border:1px solid var(--border-subtle); padding:3px 6px; border-radius:3px;" onchange="actualizarCantCotizacion(${i}, this.value)"></td>
            <td style="text-align:center;"><button class="btn-copy" onclick="eliminarDeCotizacion(${i})">✕</button></td>
        </tr>
    `).join('');
}

function actualizarCantCotizacion(i, val) {
    const lista = obtenerCotizacion();
    if (lista[i]) {
        lista[i].cantidad = Math.max(1, parseInt(val) || 1);
        guardarCotizacion(lista);
    }
}

function copiarCotizacionPortapapeles() {
    const lista = obtenerCotizacion();
    if (!lista.length) return;
    const meta = obtenerMetaCotizacion();
    const enc = [
        '📦 *SOLICITUD DE REPUESTOS FOTON*',
        meta.cliente ? `👤 Cliente: ${meta.cliente}` : '',
        meta.referencia ? `🚛 Ref/Placa: ${meta.referencia}` : ''
    ].filter(Boolean).join('\n');
    const txt = enc + '\n\n' + lista.map((it, idx) =>
        `${idx + 1}. *${it.codigo}* — ${it.nombre} (Cant: ${it.cantidad}) [VIN: ${it.vin}]`
    ).join('\n');
    navigator.clipboard.writeText(txt).then(() => {
        mostrarToast('Lista copiada lista para WhatsApp o Correo', 'success');
    });
}

function exportarCotizacionCSV() {
    const lista = obtenerCotizacion();
    if (!lista.length) return;
    const sep = ';';
    const cab = ['Item', 'VIN', 'Codigo_OEM', 'Descripcion', 'Cantidad'].join(sep);
    const filas = lista.map((it, i) => [
        i + 1,
        it.vin,
        `"${(it.codigo || '').replace(/"/g, '""')}"`,
        `"${(it.nombre || '').replace(/"/g, '""')}"`,
        it.cantidad
    ].join(sep));
    descargarArchivoCSV([cab, ...filas].join('\r\n'), 'Cotizacion_Repuestos_FOTON.csv');
    mostrarToast('Archivo CSV descargado', 'success');
}

function imprimirCotizacionPDF() {
    const lista = obtenerCotizacion();
    if (!lista.length) {
        mostrarToast('Agrega al menos un repuesto antes de generar el PDF', 'error');
        return;
    }
    guardarMetaCotizacion();
    const meta = obtenerMetaCotizacion();
    const fecha = new Date().toLocaleString('es-PE');
    const nroOrden = 'COT-' + Date.now().toString().slice(-6);
    const totalUnidades = lista.reduce((a, b) => a + (parseInt(b.cantidad) || 1), 0);

    const win = window.open('', '_blank', 'width=900,height=750');
    if (!win) {
        mostrarToast('Permite ventanas emergentes para generar el PDF', 'error');
        return;
    }
    win.document.write(`<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8"><title>Orden ${nroOrden} - FOTON EPC</title>
<style>
    body { font-family: 'Segoe UI', Arial, sans-serif; color: #0f172a; margin: 32px; font-size: 12px; }
    .top { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 3px solid #f59e0b; padding-bottom: 14px; margin-bottom: 18px; }
    .brand { font-size: 20px; font-weight: 800; letter-spacing: 0.02em; }
    .brand span { background: #f59e0b; color: #000; padding: 2px 8px; border-radius: 4px; margin-right: 6px; }
    .meta-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; background: #f8fafc; border: 1px solid #e2e8f0; padding: 12px; border-radius: 6px; margin-bottom: 18px; }
    .meta-grid div b { display: block; font-size: 10px; text-transform: uppercase; color: #64748b; margin-bottom: 2px; }
    table { width: 100%; border-collapse: collapse; margin-top: 8px; }
    th { background: #0f172a; color: #fff; text-transform: uppercase; font-size: 10px; padding: 8px 10px; text-align: left; }
    td { padding: 8px 10px; border-bottom: 1px solid #cbd5e1; }
    tr:nth-child(even) td { background: #f8fafc; }
    .mono { font-family: Consolas, monospace; font-weight: 700; }
    .totales { margin-top: 16px; text-align: right; font-size: 13px; font-weight: 700; }
    .firmas { margin-top: 56px; display: flex; justify-content: space-around; text-align: center; color: #475569; }
    .firmas div { width: 220px; border-top: 1px solid #94a3b8; padding-top: 6px; }
    @media print { body { margin: 14mm; } }
</style></head><body>
    <div class="top">
        <div>
            <div class="brand"><span>FOTON</span> EPC ENTERPRISE</div>
            <div style="color:#475569; margin-top:4px;">Especificación Técnica de Repuestos Originales (OEM)</div>
        </div>
        <div style="text-align:right;">
            <div style="font-size:16px; font-weight:800;">${escHtml(nroOrden)}</div>
            <div style="color:#64748b;">Fecha: ${escHtml(fecha)}</div>
        </div>
    </div>
    <div class="meta-grid">
        <div><b>Cliente / Taller</b>${escHtml(meta.cliente || '—')}</div>
        <div><b>Placa / OT / Referencia</b>${escHtml(meta.referencia || '—')}</div>
        <div><b>Asesor Comercial</b>${escHtml(meta.asesor || '—')}</div>
    </div>
    <table>
        <thead>
            <tr>
                <th style="width:6%;">#</th>
                <th style="width:24%;">VIN / Chasis</th>
                <th style="width:22%;">Código OEM</th>
                <th style="width:38%;">Descripción Técnica</th>
                <th style="width:10%; text-align:right;">Cant.</th>
            </tr>
        </thead>
        <tbody>
            ${lista.map((it, i) => `
                <tr>
                    <td>${i + 1}</td>
                    <td class="mono" style="font-size:11px;">${escHtml(it.vin)}</td>
                    <td class="mono">${escHtml(it.codigo)}</td>
                    <td>${escHtml(it.nombre)}</td>
                    <td style="text-align:right; font-weight:700;">${escHtml(it.cantidad)}</td>
                </tr>
            `).join('')}
        </tbody>
    </table>
    <div class="totales">Total de ítems: ${lista.length} · Total unidades solicitadas: ${totalUnidades}</div>
    <div class="firmas">
        <div>Solicitado por (Cliente / Taller)</div>
        <div>Validado por Almacén / Repuestos</div>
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
        cerrarModalC3D();
        cerrarLightbox();
        if (typeof cerrarModalCompatibilidad === 'function') cerrarModalCompatibilidad();
        if (typeof cerrarOmnibarDropdown === 'function') cerrarOmnibarDropdown();
        const mCot = document.getElementById('modal-cotizacion');
        if (mCot && mCot.style.display === 'flex') mCot.style.display = 'none';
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
});
