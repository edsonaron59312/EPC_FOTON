from pathlib import Path

html_path = Path("templates/index.html")
html = html_path.read_text(encoding="utf-8")

# 1. Agregar botón de Carrito/Cotización en el Header
old_header = """        <div style="font-size: 12px; color: var(--text-secondary);">
            Vehículo Activo: <strong id="chip-vin-activo" style="color: var(--amber-400); font-family: var(--font-mono);">NINGUNO</strong>
        </div>"""

new_header = """        <div style="display: flex; align-items: center; gap: 16px; font-size: 12px; color: var(--text-secondary);">
            <div>Vehículo Activo: <strong id="chip-vin-activo" style="color: var(--amber-400); font-family: var(--font-mono);">NINGUNO</strong></div>
            <button class="btn-action-primary" onclick="toggleModalCotizacion()" style="display:flex; align-items:center; gap:6px; padding:5px 10px;">
                🛒 Lista de Pedido (<span id="badge-cotizacion-count">0</span>)
            </button>
        </div>"""

if old_header in html:
    html = html.replace(old_header, new_header, 1)

# 2. Mostrar iconos 📐 (Diagrama) y 📷 (Foto) en cada fila del Árbol EPC
old_tree_code = """            if (nodo.codigo) {
                row.insertAdjacentHTML('beforeend', `<span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${nodo.codigo}</span>`);
            }"""

new_tree_code = """            const badgesMedia = `${nodo.tiene_imagen ? '<span title="Tiene plano de despiece" style="font-size:11px;">📐</span>' : ''}${nodo.tiene_foto ? '<span title="Tiene fotografía real" style="font-size:11px;">📷</span>' : ''}`;
            if (badgesMedia) {
                row.insertAdjacentHTML('beforeend', `<span style="display:flex; gap:3px; margin-right:4px;">${badgesMedia}</span>`);
            }
            if (nodo.codigo) {
                row.insertAdjacentHTML('beforeend', `<span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${nodo.codigo}</span>`);
            }"""

if old_tree_code in html:
    html = html.replace(old_tree_code, new_tree_code, 1)

# 3. Corregir el value del filtro comercial en Búsqueda (quitar paréntesis del modelo_bj para que matchee en PostgreSQL)
old_filtro_com = """                (d.comerciales || []).forEach(c => {
                    selCom.insertAdjacentHTML('beforeend', `<option value="${c.nombre}">${c.nombre} (${c.n_vins} VINs)</option>`);
                });"""

new_filtro_com = """                (d.comerciales || []).forEach(c => {
                    const valorLimpio = (c.nombre || '').split(' (')[0].trim();
                    selCom.insertAdjacentHTML('beforeend', `<option value="${valorLimpio}">${c.nombre} (${c.n_vins} VINs)</option>`);
                });"""

if old_filtro_com in html:
    html = html.replace(old_filtro_com, new_filtro_com, 1)

# 4. Mejorar "Lista por VIN" con buscador interno en vivo y botón Exportar CSV
old_lista_vin = """            const piezas = aplanarArbol(arbolActual);
            cont.innerHTML = `
                <table class="table-enterprise">"""

new_lista_vin = """            const piezas = aplanarArbol(arbolActual);
            window._piezasVinActual = piezas;
            cont.innerHTML = `
                <div style="display:flex; gap:10px; margin-bottom:10px; align-items:center;">
                    <input type="text" class="input-glass" placeholder="Filtrar dentro de las ${piezas.length} piezas de este VIN..." oninput="filtrarTablaListaVin(this.value)" style="flex:1;">
                    <button class="btn-action-primary" onclick="exportarListaVinCSV()">📥 Exportar Excel (CSV)</button>
                </div>
                <table class="table-enterprise" id="tabla-lista-vin">"""

if old_lista_vin in html:
    html = html.replace(old_lista_vin, new_lista_vin, 1)

# 5. En el detalle de la pieza, agregar botón "+ Agregar al Pedido" al lado de Copiar
old_copy_btn = """                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px;">
                            <span class="part-oem-code">${p.codigo}</span>
                            <button class="btn-copy" onclick="navigator.clipboard.writeText('${p.codigo}')">Copiar</button>
                        </div>"""

new_copy_btn = """                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; gap:6px;">
                            <span class="part-oem-code">${p.codigo}</span>
                            <div style="display:flex; gap:6px;">
                                <button class="btn-copy" onclick="navigator.clipboard.writeText('${p.codigo}'); this.textContent='¡Copiado!'; setTimeout(()=>this.textContent='Copiar OEM', 1200)">Copiar OEM</button>
                                <button class="btn-action-primary" style="padding:3px 8px; font-size:11px;" onclick="agregarACotizacion('${p.codigo}', '${(p.nombres[0] || 'Repuesto FOTON').replace(/'/g, "\\'")}')">+ Pedido</button>
                            </div>
                        </div>"""

if old_copy_btn in html:
    html = html.replace(old_copy_btn, new_copy_btn, 1)

# 6. En el Modal C3D, permitir ir a la ficha de la pieza o agregarla al pedido
old_modal_bom_row = """                        <tr id="bom-row-${b.callout}" onclick="resaltarDesdeTabla('${b.callout}')">
                            <td><span class="callout-badge">${b.callout}</span></td>
                            <td style="font-family:var(--font-mono); font-weight:600; color:var(--amber-400);">${b.codigo_parte}</td>
                            <td>${b.nombre_parte}</td>
                            <td>${b.cantidad || 1}</td>
                        </tr>"""

new_modal_bom_row = """                        <tr id="bom-row-${b.callout}" onclick="resaltarDesdeTabla('${b.callout}')">
                            <td><span class="callout-badge">${b.callout}</span></td>
                            <td style="font-family:var(--font-mono); font-weight:600; color:var(--amber-400);">
                                ${b.codigo_parte}
                                <button class="btn-copy" style="margin-left:6px; padding:1px 5px; font-size:9.5px;" title="Ver foto y ficha técnica" onclick="event.stopPropagation(); cerrarModalC3D(); mostrarDetalle('${b.codigo_parte}')">Ficha ↗</button>
                            </td>
                            <td>${b.nombre_parte}</td>
                            <td>
                                ${b.cantidad || 1}
                                <button class="btn-copy" style="margin-left:4px; padding:1px 5px; font-size:10px; color:var(--amber-400);" title="Agregar a Lista de Pedido" onclick="event.stopPropagation(); agregarACotizacion('${b.codigo_parte}', '${(b.nombre_parte || '').replace(/'/g, "\\'")}', '${b.cantidad || 1}')">+</button>
                            </td>
                        </tr>"""

if old_modal_bom_row in html:
    html = html.replace(old_modal_bom_row, new_modal_bom_row, 1)

# 7. Inyectar Modal de Cotización y funciones auxiliares antes de </script>
extra_js = """
        // ---------- 13. FUNCIONES ENTERPRISE: FILTRO LISTA VIN, EXPORTACIÓN CSV Y CARRITO DE PEDIDO ----------
        function filtrarTablaListaVin(q) {
            const term = (q || '').trim().toLowerCase();
            const rows = $$('#tabla-lista-vin tbody tr');
            rows.forEach(r => {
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
            descargarArchivoCSV([cab, ...lineas].join('\\r\\n'), `Catalogo_${vinActivo || 'FOTON'}.csv`);
        }

        function descargarArchivoCSV(contenido, nombreArchivo) {
            const blob = new Blob(['\\uFEFF' + contenido], { type: 'text/csv;charset=utf-8;' });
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

        function guardarCotizacion(lista) {
            localStorage.setItem('foton_cotizacion', JSON.stringify(lista));
            const badge = document.getElementById('badge-cotizacion-count');
            if (badge) badge.textContent = lista.reduce((acc, it) => acc + (parseInt(it.cantidad) || 1), 0);
            renderTablaCotizacion();
        }

        function agregarACotizacion(codigo, nombre, cantidad = 1) {
            if (!codigo) return;
            const lista = obtenerCotizacion();
            const idx = lista.findIndex(x => x.codigo === codigo && x.vin === (vinActivo || 'GENERAL'));
            if (idx >= 0) {
                lista[idx].cantidad = (parseInt(lista[idx].cantidad) || 1) + (parseInt(cantidad) || 1);
            } else {
                lista.push({
                    vin: vinActivo || 'GENERAL',
                    codigo: codigo,
                    nombre: nombre || codigo,
                    cantidad: parseInt(cantidad) || 1
                });
            }
            guardarCotizacion(lista);
        }

        function eliminarDeCotizacion(i) {
            const lista = obtenerCotizacion();
            lista.splice(i, 1);
            guardarCotizacion(lista);
        }

        function vaciarCotizacion() {
            guardarCotizacion([]);
        }

        function toggleModalCotizacion() {
            let m = document.getElementById('modal-cotizacion');
            if (!m) {
                m = document.createElement('div');
                m.id = 'modal-cotizacion';
                m.style.cssText = 'display:none; position:fixed; inset:0; background:rgba(0,0,0,0.85); z-index:15000; align-items:center; justify-content:center; backdrop-filter:blur(4px);';
                m.innerHTML = `
                    <div style="width:760px; max-width:95vw; max-height:85vh; background:var(--bg-surface); border:1px solid var(--border-strong); border-radius:8px; display:flex; flex-direction:column; overflow:hidden;">
                        <div style="height:48px; background:var(--bg-elevated); padding:0 16px; display:flex; align-items:center; justify-content:space-between; border-bottom:1px solid var(--border-subtle);">
                            <strong style="color:var(--amber-400); font-size:13px;">🛒 LISTA DE PEDIDO / COTIZACIÓN DE REPUESTOS</strong>
                            <button onclick="toggleModalCotizacion()" style="background:none; border:none; color:#fff; font-size:20px; cursor:pointer;">×</button>
                        </div>
                        <div style="flex:1; overflow-y:auto; padding:12px;">
                            <table class="table-enterprise">
                                <thead>
                                    <tr>
                                        <th>VIN / Chasis</th>
                                        <th>Código OEM</th>
                                        <th>Descripción</th>
                                        <th style="width:80px;">Cant.</th>
                                        <th style="width:60px; text-align:center;">Quitar</th>
                                    </tr>
                                </thead>
                                <tbody id="cotizacion-tbody"></tbody>
                            </table>
                        </div>
                        <div style="padding:12px 16px; background:var(--bg-elevated); border-top:1px solid var(--border-subtle); display:flex; justify-content:space-between; gap:8px;">
                            <button class="btn-copy" onclick="vaciarCotizacion()">🗑️ Vaciar Lista</button>
                            <div style="display:flex; gap:8px;">
                                <button class="btn-copy" onclick="copiarCotizacionPortapapeles()">📋 Copiar para WhatsApp / Correo</button>
                                <button class="btn-action-primary" onclick="exportarCotizacionCSV()">📥 Descargar Excel (CSV)</button>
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
                tbody.innerHTML = '<tr><td colspan="5" class="placeholder-box">Aún no has agregado repuestos. Usa el botón "+ Pedido" en cualquier pieza o plano.</td></tr>';
                return;
            }
            tbody.innerHTML = lista.map((it, i) => `
                <tr>
                    <td style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${it.vin}</td>
                    <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400); cursor:pointer;" onclick="toggleModalCotizacion(); mostrarDetalle('${it.codigo}')">${it.codigo}</td>
                    <td>${it.nombre}</td>
                    <td><input type="number" min="1" value="${it.cantidad}" style="width:60px; background:var(--bg-card); color:#fff; border:1px solid var(--border-subtle); padding:3px 6px; border-radius:3px;" onchange="actualizarCantCotizacion(${i}, this.value)"></td>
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
            const txt = "📦 *SOLICITUD DE REPUESTOS FOTON*\\n" + lista.map((it, idx) =>
                `${idx + 1}. *${it.codigo}* - ${it.nombre} (Cant: ${it.cantidad}) [VIN: ${it.vin}]`
            ).join("\\n");
            navigator.clipboard.writeText(txt);
            alert("¡Lista copiada al portapapeles lista para pegar en WhatsApp o Correo!");
        }

        function exportarCotizacionCSV() {
            const lista = obtenerCotizacion();
            if (!lista.length) return;
            const sep = ';';
            const cab = ['Item', 'VIN', 'Codigo_OEM', 'Descripcion', 'Cantidad'].join(sep);
            const filas = lista.map((it, i) => [
                i + 1,
                it.vin,
                `"${it.codigo}"`,
                `"${(it.nombre || '').replace(/"/g, '""')}"`,
                it.cantidad
            ].join(sep));
            descargarArchivoCSV([cab, ...filas].join('\\r\\n'), 'Cotizacion_Repuestos_FOTON.csv');
        }
"""

if "obtenerCotizacion()" not in html:
    html = html.replace("        document.addEventListener('DOMContentLoaded', () => {", extra_js + "\n        document.addEventListener('DOMContentLoaded', () => {\n            guardarCotizacion(obtenerCotizacion());", 1)

html_path.write_text(html, encoding="utf-8")
print("[OK] ¡templates/index.html actualizado con las 5 mejoras Enterprise!")
