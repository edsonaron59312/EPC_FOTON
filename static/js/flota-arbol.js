/* static/js/flota-arbol.js — Flota 5 niveles (Lazy DOM), barra técnica del vehículo, árbol EPC diferido y listas */

window._etiquetasFlotaCache = {};

function _hidratarProductoVins(prodBox) {
    if (!prodBox || prodBox.dataset.hydrated === '1') return;
    const lista = prodBox._vinsData || [];
    const frag = document.createDocumentFragment();
    lista.forEach(v => {
        const vUp = v.vin.toUpperCase();
        const etq = window._etiquetasFlotaCache[vUp] || null;
        const placaMostrar = (etq && etq.placa_actual) || v.placa || '';
        const clienteMostrar = (etq && etq.cliente_nombre) || '';

        const vinRow = document.createElement('div');
        vinRow.className = 'vin-row h-vin-row';
        if (vinActivo && vUp === vinActivo.toUpperCase()) vinRow.classList.add('active');
        vinRow.dataset.vin = vUp;
        vinRow.dataset.busqueda = `${vUp} ${placaMostrar} ${clienteMostrar}`.toLowerCase();
        vinRow.innerHTML = `
            <span style="display:flex; flex-direction:column; min-width:0; overflow:hidden;">
                <span style="display:flex; align-items:center; gap:6px;">
                    <span style="color:var(--text-muted); font-size:9px;">•</span>
                    <span>${escHtml(v.vin)}</span>
                </span>
                ${clienteMostrar ? `<span style="color:#6ee7b7; font-size:9.5px; font-family:var(--font-ui); font-weight:600; margin-left:11px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">👤 ${escHtml(clienteMostrar)}</span>` : ''}
            </span>
            ${placaMostrar ? `<span style="color:var(--amber-400); font-size:9.5px; font-weight:700; flex-shrink:0;">${escHtml(placaMostrar)}</span>` : ''}
        `;
        vinRow.onclick = () => seleccionarVin(v.vin, vinRow);
        frag.appendChild(vinRow);
    });
    prodBox.appendChild(frag);
    prodBox.dataset.hydrated = '1';
}

async function cargarVins() {
    try {
        const [res, resEtq] = await Promise.all([
            fetch('/api/vins'),
            fetch('/api/flota/etiquetas').catch(() => null)
        ]);
        inventarioVins = await res.json();
        if (resEtq && resEtq.ok) {
            const dEtq = await resEtq.json();
            window._etiquetasFlotaCache = dEtq.etiquetas || {};
        }
        document.getElementById('total-vins-count').textContent = inventarioVins.length.toLocaleString();

        const cont = document.getElementById('lista-vins');
        cont.innerHTML = '';

        const mapaJerarquia = new Map();

        inventarioVins.forEach(v => {
            const div = v.division || 'DIVISIÓN GENERAL';
            const marca = v.marca || v.modelo_comercial || 'FOTON';
            const subMarca = v.sub_marca || marca;

            let prodKey = v.id_producto || v.codigo_vehiculo || 'SIN ID';
            if (v.modelo_bj && v.modelo_bj.trim()) {
                prodKey = `${v.modelo_bj} · ${prodKey}`;
            }

            if (!mapaJerarquia.has(div)) mapaJerarquia.set(div, new Map());
            const mDiv = mapaJerarquia.get(div);

            if (!mDiv.has(marca)) mDiv.set(marca, new Map());
            const mMarca = mDiv.get(marca);

            if (!mMarca.has(subMarca)) mMarca.set(subMarca, new Map());
            const mSub = mMarca.get(subMarca);

            if (!mSub.has(prodKey)) mSub.set(prodKey, []);
            mSub.get(prodKey).push(v);
        });

        const fragRoot = document.createDocumentFragment();

        mapaJerarquia.forEach((marcas, divNombre) => {
            let totalDiv = 0;
            marcas.forEach(subs => subs.forEach(prods => prods.forEach(vList => totalDiv += vList.length)));

            const divWrap = document.createElement('div');
            divWrap.className = 'h-item h-division-item';
            divWrap.innerHTML = `
                <button class="h-btn h-div-btn" onclick="toggleNivel(this)">
                    <span style="display:flex; align-items:center; gap:6px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
                        <span class="h-caret">▸</span> ${escHtml(divNombre)}
                    </span>
                    <span style="font-family:var(--font-mono); font-size:10px; margin-left:6px;">${totalDiv.toLocaleString()}</span>
                </button>
                <div class="h-box h-division-box"></div>
            `;
            const divBox = divWrap.querySelector('.h-division-box');

            marcas.forEach((subMarcas, marcaNombre) => {
                let totalMarca = 0;
                subMarcas.forEach(prods => prods.forEach(vList => totalMarca += vList.length));

                const marcaWrap = document.createElement('div');
                marcaWrap.className = 'h-item h-marca-item';
                marcaWrap.innerHTML = `
                    <button class="h-btn h-marca-btn" onclick="toggleNivel(this)">
                        <span style="display:flex; align-items:center; gap:6px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
                            <span class="h-caret">▸</span> ${escHtml(marcaNombre)}
                        </span>
                        <span style="font-family:var(--font-mono); font-size:10px; color:var(--text-muted);">${totalMarca.toLocaleString()}</span>
                    </button>
                    <div class="h-box h-marca-box"></div>
                `;
                const marcaBox = marcaWrap.querySelector('.h-marca-box');

                subMarcas.forEach((productos, subMarcaNombre) => {
                    let totalSub = 0;
                    productos.forEach(vList => totalSub += vList.length);

                    const subWrap = document.createElement('div');
                    subWrap.className = 'h-item h-submarca-item';
                    subWrap.innerHTML = `
                        <button class="h-btn h-submarca-btn" onclick="toggleNivel(this)">
                            <span style="display:flex; align-items:center; gap:6px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
                                <span class="h-caret">▸</span> ${escHtml(subMarcaNombre)}
                            </span>
                            <span style="font-family:var(--font-mono); font-size:10px; color:var(--text-muted);">${totalSub.toLocaleString()}</span>
                        </button>
                        <div class="h-box h-submarca-box"></div>
                    `;
                    const subBox = subWrap.querySelector('.h-submarca-box');

                    productos.forEach((vinsLista, prodNombre) => {
                        const prodWrap = document.createElement('div');
                        prodWrap.className = 'h-item h-producto-item';
                        prodWrap.innerHTML = `
                            <button class="h-btn h-prod-btn" onclick="toggleNivel(this)">
                                <span style="display:flex; align-items:center; gap:6px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
                                    <span class="h-caret">▸</span> ${escHtml(prodNombre)}
                                </span>
                                <span style="font-size:10px; color:var(--text-muted); margin-left:6px;">${vinsLista.length}</span>
                            </button>
                            <div class="h-box h-producto-box"></div>
                        `;
                        const prodBox = prodWrap.querySelector('.h-producto-box');
                        prodBox._vinsData = vinsLista;
                        prodBox._metaTexto = `${divNombre} ${marcaNombre} ${subMarcaNombre} ${prodNombre}`.toLowerCase();
                        subBox.appendChild(prodWrap);
                    });

                    marcaBox.appendChild(subWrap);
                });

                divBox.appendChild(marcaWrap);
            });

            fragRoot.appendChild(divWrap);
        });

        cont.appendChild(fragRoot);
    } catch (e) {
        console.error('Error cargando VINs:', e);
    }
}

function toggleNivel(btnEl) {
    const item = btnEl.closest('.h-item');
    if (!item) return;
    const willOpen = !item.classList.contains('open');
    if (willOpen && item.classList.contains('h-producto-item')) {
        _hidratarProductoVins(item.querySelector('.h-producto-box'));
    }
    item.classList.toggle('open', willOpen);
    const caret = btnEl.querySelector('.h-caret');
    if (caret) caret.textContent = willOpen ? '▾' : '▸';
}

function filtrarVehiculosSidebar(q) {
    const term = (q || '').trim().toLowerCase();
    const divs = $$('.h-division-item');

    if (!term) {
        $$('.h-item').forEach(el => {
            el.style.display = '';
            el.classList.remove('open');
            const c = el.querySelector(':scope > button .h-caret');
            if (c) c.textContent = '▸';
        });
        $$('.h-vin-row').forEach(r => r.style.display = '');
        return;
    }

    divs.forEach(d => {
        let divVisible = false;
        d.querySelectorAll('.h-marca-item').forEach(m => {
            let marcaVisible = false;
            m.querySelectorAll('.h-submarca-item').forEach(s => {
                let subVisible = false;
                s.querySelectorAll('.h-producto-item').forEach(p => {
                    const prodBox = p.querySelector('.h-producto-box');
                    const lista = (prodBox && prodBox._vinsData) || [];
                    const metaMatch = prodBox && prodBox._metaTexto.includes(term);
                    const hayCoincidencia = metaMatch || lista.some(v => {
                        const etqV = window._etiquetasFlotaCache[v.vin.toUpperCase()] || null;
                        return v.vin.toLowerCase().includes(term)
                            || (v.placa || '').toLowerCase().includes(term)
                            || (etqV && (
                                (etqV.cliente_nombre || '').toLowerCase().includes(term)
                                || (etqV.placa_actual || '').toLowerCase().includes(term)
                            ));
                    });

                    if (hayCoincidencia) {
                        _hidratarProductoVins(prodBox);
                        let prodVisible = false;
                        prodBox.querySelectorAll('.h-vin-row').forEach(vRow => {
                            const vStr = vRow.dataset.vin.toLowerCase();
                            const bStr = (vRow.dataset.busqueda || vRow.textContent || '').toLowerCase();
                            const match = metaMatch || vStr.includes(term) || bStr.includes(term);
                            vRow.style.display = match ? '' : 'none';
                            if (match) prodVisible = true;
                        });
                        if (prodVisible) {
                            p.style.display = '';
                            p.classList.add('open');
                            const c = p.querySelector(':scope > button .h-caret');
                            if (c) c.textContent = '▾';
                            subVisible = true;
                        } else p.style.display = 'none';
                    } else {
                        p.style.display = 'none';
                    }
                });
                if (subVisible) {
                    s.style.display = '';
                    s.classList.add('open');
                    const c = s.querySelector(':scope > button .h-caret');
                    if (c) c.textContent = '▾';
                    marcaVisible = true;
                } else s.style.display = 'none';
            });
            if (marcaVisible) {
                m.style.display = '';
                m.classList.add('open');
                const c = m.querySelector(':scope > button .h-caret');
                if (c) c.textContent = '▾';
                divVisible = true;
            } else m.style.display = 'none';
        });
        if (divVisible) {
            d.style.display = '';
            d.classList.add('open');
            const c = d.querySelector(':scope > button .h-caret');
            if (c) c.textContent = '▾';
        } else d.style.display = 'none';
    });
}

let _planosPorSubgrupoActual = {};
let _kitsCachePorVin = {};

function renderBarraVehiculo(info) {
    const bar = document.getElementById('vehicle-spec-bar');
    if (!bar) return;
    if (!info || info.error) {
        bar.classList.remove('active');
        return;
    }
    vehiculoInfoActual = info;
    const vUp = (info.vin || vinActivo || '').toUpperCase();
    const etq = (window._etiquetasFlotaCache && window._etiquetasFlotaCache[vUp]) || null;
    const placaMostrar = (etq && etq.placa_actual) || info.placa || '';
    const clienteTxt = (etq && etq.cliente_nombre) || '';

    bar.classList.add('active');
    bar.innerHTML = `
        <div class="vspec-main">
            <span class="vspec-model">${escHtml(info.modelo_comercial || 'FOTON')}</span>
            ${info.modelo_bj ? `<span class="vspec-bj">${escHtml(info.modelo_bj)}</span>` : ''}
            <span class="vspec-cv" title="Código técnico de vehículo / plataforma">${escHtml(info.codigo_vehiculo || '')}</span>
            ${placaMostrar ? `<span class="vspec-placa">${escHtml(placaMostrar)}</span>` : ''}
            ${clienteTxt
                ? `<button type="button" class="compat-pill-btn" style="background:rgba(16,185,129,0.14); border-color:rgba(16,185,129,0.4); color:#6ee7b7;" onclick="abrirEditorEtiquetaClienteVin()" title="Editar datos del cliente o empresa propietaria de este VIN">👤 ${escHtml(clienteTxt)} ✎</button>`
                : `<button type="button" class="btn-copy" style="font-size:10.5px; padding:2px 7px;" onclick="abrirEditorEtiquetaClienteVin()" title="Asignar nombre de cliente, empresa, placa o WhatsApp a este VIN">🏷️ Asignar Cliente / Placa</button>`}
            ${info.rango_gvw ? `<span style="color:var(--text-muted); font-size:11px;">GVW: ${escHtml(info.rango_gvw)}</span>` : ''}
        </div>
        <div class="vspec-kpis">
            <span class="vspec-kpi">Piezas: <b>${Number(info.piezas_total || 0).toLocaleString()}</b></span>
            <span class="vspec-kpi">Planos: <b style="color:#93c5fd;">${Number(info.diagramas_disponibles || 0).toLocaleString()}</b></span>
            <span class="vspec-kpi">Con foto: <b style="color:#6ee7b7;">${Number(info.piezas_con_foto || 0).toLocaleString()}</b></span>
            <span class="vspec-kpi" title="VINs de tu flota que comparten este mismo catálogo">Flota igual: <b>${Number(info.vins_mismo_modelo || 1).toLocaleString()}</b></span>
            <button class="btn-copy" onclick="compartirEnlaceActual()" title="Copiar enlace directo a este vehículo / pieza">🔗 Compartir</button>
        </div>
        <div id="vspec-crm-editor" style="display:none; width:100%; padding-top:6px; border-top:1px dashed var(--border-subtle);"></div>
        <div class="vspec-kits-strip">
            <span style="font-size:10px; font-weight:700; color:var(--amber-400); text-transform:uppercase; letter-spacing:0.05em; margin-right:4px;">Kits Rápidos:</span>
            <button type="button" class="kit-quick-chip" onclick="abrirKitRapido('filtros')">Filtros y Afinamiento</button>
            <button type="button" class="kit-quick-chip" onclick="abrirKitRapido('embrague')">Kit Embrague</button>
            <button type="button" class="kit-quick-chip" onclick="abrirKitRapido('frenos')">Frenos</button>
            <button type="button" class="kit-quick-chip" onclick="abrirKitRapido('refrigeracion')">Refrigeración y Correas</button>
            <button type="button" class="kit-quick-chip" onclick="abrirKitRapido('suspension')">Suspensión y Dirección</button>
        </div>
    `;
}

function abrirEditorEtiquetaClienteVin() {
    const box = document.getElementById('vspec-crm-editor');
    if (!box || !vinActivo) return;
    if (box.style.display === 'block') {
        box.style.display = 'none';
        return;
    }
    const vUp = vinActivo.toUpperCase();
    const etq = (window._etiquetasFlotaCache && window._etiquetasFlotaCache[vUp]) || {
        cliente_nombre: '',
        placa_actual: (vehiculoInfoActual && vehiculoInfoActual.placa) || '',
        telefono: '',
        notas: ''
    };
    box.style.display = 'block';
    box.innerHTML = `
        <div style="display:grid; grid-template-columns:1.4fr 0.8fr 0.9fr 1.2fr auto; gap:6px; align-items:center;">
            <input type="text" id="crm-vin-cliente" class="input-glass" style="padding:5px 8px; font-size:11.5px;" placeholder="👤 Cliente / Empresa (ej: Transportes Sur SAC)" value="${escHtml(etq.cliente_nombre || '')}">
            <input type="text" id="crm-vin-placa" class="input-glass" style="padding:5px 8px; font-size:11.5px; text-transform:uppercase;" placeholder="Placa (ABC-123)" value="${escHtml(etq.placa_actual || '')}">
            <input type="text" id="crm-vin-fono" class="input-glass" style="padding:5px 8px; font-size:11.5px;" placeholder="📲 WhatsApp" value="${escHtml(etq.telefono || '')}">
            <input type="text" id="crm-vin-notas" class="input-glass" style="padding:5px 8px; font-size:11.5px;" placeholder="Nota técnica / flota" value="${escHtml(etq.notas || '')}">
            <div style="display:flex; gap:5px;">
                <button type="button" class="btn-action-primary" style="padding:5px 10px;" onclick="guardarEtiquetaClienteVin()">💾 Guardar</button>
                <button type="button" class="btn-copy" onclick="document.getElementById('vspec-crm-editor').style.display='none'">✕</button>
            </div>
        </div>
    `;
}

async function guardarEtiquetaClienteVin() {
    if (!vinActivo) return;
    const vUp = vinActivo.toUpperCase();
    const payload = {
        vin: vUp,
        cliente_nombre: ((document.getElementById('crm-vin-cliente') || {}).value || '').trim(),
        placa_actual: ((document.getElementById('crm-vin-placa') || {}).value || '').trim().toUpperCase(),
        telefono: ((document.getElementById('crm-vin-fono') || {}).value || '').trim(),
        notas: ((document.getElementById('crm-vin-notas') || {}).value || '').trim()
    };
    try {
        const res = await fetch('/api/flota/etiquetar', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const d = await res.json();
        if (!res.ok || d.error) {
            mostrarToast(d.error || 'Error guardando cliente', 'error');
            return;
        }
        if (d.eliminado) {
            delete window._etiquetasFlotaCache[vUp];
            mostrarToast('Etiqueta de cliente eliminada');
        } else {
            window._etiquetasFlotaCache[vUp] = d.etiqueta;
            mostrarToast(`👤 Cliente vinculado al chasis ${vUp}`, 'success');
        }
        // Refrescar fila del sidebar si ya estaba hidratada
        const rowDom = document.querySelector(`.h-vin-row[data-vin="${vUp}"]`);
        if (rowDom && rowDom.parentElement) {
            rowDom.parentElement.dataset.hydrated = '0';
            rowDom.parentElement.innerHTML = '';
            _hidratarProductoVins(rowDom.parentElement);
        }
        renderBarraVehiculo(vehiculoInfoActual);
    } catch (e) {
        mostrarToast('No se pudo guardar la etiqueta en Supabase', 'error');
    }
}

async function seleccionarVin(vin, elDom, conservarParte = false) {
    const cambioDeVin = (vinActivo !== vin);
    vinActivo = vin;
    document.getElementById('chip-vin-activo').textContent = vin;
    $$('.vin-row, .h-vin-row').forEach(e => e.classList.remove('active'));
    if (elDom) elDom.classList.add('active');

    if (cambioDeVin) {
        rutaMosaicoIndices = [];
        _planosPorSubgrupoActual = {};
        if (!conservarParte) {
            if (typeof limpiarPanelDetalle === 'function') {
                limpiarPanelDetalle(`Chasis ${vin} seleccionado. Elige un sistema, tarjeta o pieza para ver su fotografía y despiece.`);
            }
            actualizarBreadcrumb([]);
        }
    }

    const contArbol = document.getElementById('contenido-arbol');
    if (contArbol && modoActual === 'arbol') {
        contArbol.innerHTML = '<div class="placeholder-box">Cargando estructura técnica y planos del vehículo...</div>';
    }

    try {
        const [resTree, resVeh, resPrev] = await Promise.all([
            fetch(`/api/tree/${encodeURIComponent(vin)}`),
            fetch(`/api/vehiculo/${encodeURIComponent(vin)}`),
            fetch(`/api/sistemas-resumen/${encodeURIComponent(vin)}`),
        ]);
        arbolActual = await resTree.json();
        if (resVeh.ok) {
            const infoVeh = await resVeh.json();
            renderBarraVehiculo(infoVeh);
        }
        if (resPrev.ok) {
            const dataPrev = await resPrev.json();
            _planosPorSubgrupoActual = dataPrev.planos_por_subgrupo || {};
        }
        renderizarArbol();
        if (modoActual === 'lista') renderizarListaVin();
        else if (modoActual === 'kits') cargarYRenderizarKitsVehiculo();
        guardarReciente(vin);
        if (typeof actualizarContextoAgenteUI === 'function') actualizarContextoAgenteUI();
        sincronizarUrlEstado();
    } catch (e) {
        console.error(e);
        mostrarToast('Error al cargar el catálogo del VIN', 'error');
    }
}

function _hidratarSublistaArbol(childrenBox) {
    if (!childrenBox || childrenBox.dataset.hydrated === '1') return;
    const hijos = childrenBox._nodosHijos || [];
    const nivelHijo = childrenBox._nivelHijo || 1;
    const rutaPadre = childrenBox._rutaActual || [];
    const frag = document.createDocumentFragment();
    hijos.forEach(h => frag.appendChild(renderNodo(h, nivelHijo, rutaPadre)));
    childrenBox.appendChild(frag);
    childrenBox.dataset.hydrated = '1';
}

function renderNodo(nodo, nivel = 0, ruta = []) {
    const wrap = document.createElement('div');
    const row = document.createElement('div');
    row.className = 'tree-row';
    if (nodo.codigo) row.dataset.codigo = nodo.codigo;

    const tieneHijos = nodo.children && nodo.children.length > 0;
    const caret = document.createElement('span');
    caret.className = 'tree-caret';
    caret.textContent = tieneHijos ? '▸' : '•';
    row.appendChild(caret);

    const iconSpan = document.createElement('span');
    iconSpan.className = 'tree-icon';
    if (nivel === 0 && nodo.icono_sistema) {
        iconSpan.innerHTML = iconoSistemaSvg(nodo.icono_sistema);
    } else if (tieneHijos) {
        iconSpan.innerHTML = iconoSistemaSvg('subgrupo');
    } else {
        iconSpan.innerHTML = iconoSistemaSvg('pieza');
    }
    row.appendChild(iconSpan);

    const tipoTxt = nodo.es_ensamble ? (nivel === 0 ? 'SISTEMA' : 'SUBGRUPO') : 'PIEZA';
    const tipoCls = nodo.es_ensamble ? (nivel === 0 ? 'pill-rama' : 'pill-ensamble') : 'pill-pieza';

    row.insertAdjacentHTML('beforeend', `<span class="tree-type-pill ${tipoCls}">${tipoTxt}</span>`);
    row.insertAdjacentHTML('beforeend', `<span style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escHtml(nodo.nombre)}</span>`);

    if (nodo.tiene_imagen || nodo.tiene_foto) {
        const pills = `${nodo.tiene_imagen ? '<span class="media-pill diag" title="Tiene plano vectorial de despiece">SVG</span>' : ''}${nodo.tiene_foto ? '<span class="media-pill foto" title="Tiene fotografía real">FOTO</span>' : ''}`;
        row.insertAdjacentHTML('beforeend', `<span style="display:flex; gap:4px; margin-right:4px;">${pills}</span>`);
    }
    if (nodo.codigo) {
        row.insertAdjacentHTML('beforeend', `<span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${escHtml(nodo.codigo)}</span>`);
    }

    const rutaActual = [...ruta, nodo];
    let childrenBox = null;
    if (tieneHijos) {
        childrenBox = document.createElement('div');
        childrenBox.className = 'tree-sublist';
        childrenBox._nodosHijos = nodo.children;
        childrenBox._nivelHijo = nivel + 1;
        childrenBox._rutaActual = rutaActual;
    }

    row.onclick = e => {
        e.stopPropagation();
        if (tieneHijos && childrenBox) {
            const willOpen = !childrenBox.classList.contains('open');
            if (willOpen) _hidratarSublistaArbol(childrenBox);
            childrenBox.classList.toggle('open', willOpen);
            caret.textContent = willOpen ? '▾' : '▸';
        }
        $$('.tree-row.selected').forEach(r => r.classList.remove('selected'));
        row.classList.add('selected');
        actualizarBreadcrumb(rutaActual);
        if (nodo.codigo) {
            mostrarDetalle(nodo.codigo);
        } else if (typeof limpiarPanelDetalle === 'function') {
            limpiarPanelDetalle(`Sistema "${nodo.nombre}" activo. Despliega y selecciona un subgrupo o pieza para ver sus fotos y planos.`);
        }
    };

    wrap.appendChild(row);
    if (childrenBox) wrap.appendChild(childrenBox);
    return wrap;
}

function cambiarModoCatalogo(modoVista) {
    modoCatalogoVista = modoVista === 'arbol' ? 'arbol' : 'mosaico';
    localStorage.setItem('foton_vista_epc', modoCatalogoVista);
    _sincronizarBotonesModoCatalogo();
    renderizarArbol();
}

function _sincronizarBotonesModoCatalogo() {
    const bMos = document.getElementById('btn-modo-mosaico');
    const bArb = document.getElementById('btn-modo-arbol');
    const bExp = document.getElementById('btn-tree-expand');
    const bCol = document.getElementById('btn-tree-collapse');
    const esArb = modoCatalogoVista === 'arbol';
    if (bMos) bMos.classList.toggle('active', !esArb);
    if (bArb) bArb.classList.toggle('active', esArb);
    if (bExp) bExp.style.display = esArb ? 'inline-block' : 'none';
    if (bCol) bCol.style.display = esArb ? 'inline-block' : 'none';
}

function _contarMetricasNodo(nodo) {
    let piezas = 0, planos = 0, fotos = 0, primerSvg = '';
    const caminar = n => {
        if (n.codigo && _planosPorSubgrupoActual[n.codigo] && !primerSvg) {
            primerSvg = _planosPorSubgrupoActual[n.codigo];
        }
        if (n.tiene_imagen) planos++;
        if (n.tiene_foto) fotos++;
        if (!n.children || !n.children.length) {
            if (!n.es_ensamble) piezas++;
            return;
        }
        n.children.forEach(caminar);
    };
    caminar(nodo);
    return { piezas, planos, fotos, primerSvg };
}

function navegarMosaicoRuta(nuevosIndices) {
    rutaMosaicoIndices = nuevosIndices;
    renderizarMosaicoCatalogo();
}

function renderizarMosaicoCatalogo() {
    const cont = document.getElementById('contenido-arbol');
    if (!cont) return;
    cont.innerHTML = '';

    if (!arbolActual || !vinActivo) {
        cont.innerHTML = `
            <div class="empty-hero-state">
                <div class="empty-hero-icon">🚛</div>
                <div class="empty-hero-title">Selecciona un vehículo FOTON o escanea una foto</div>
                <div class="empty-hero-sub">Elige un chasis en la barra izquierda, busca con <b>Ctrl + K</b> en la Omnibar o pulsa <b>📸 Escáner Foto / VIN</b>.</div>
            </div>
        `;
        return;
    }

    // Resolver ruta actual dentro de arbolActual
    let listaActual = arbolActual;
    const nodosRuta = [];
    for (const idx of rutaMosaicoIndices) {
        const nodo = listaActual && listaActual[idx];
        if (!nodo) {
            rutaMosaicoIndices = [];
            listaActual = arbolActual;
            nodosRuta.length = 0;
            break;
        }
        nodosRuta.push(nodo);
        listaActual = nodo.children || [];
    }

    actualizarBreadcrumb(nodosRuta);

    // Barra superior de navegación cuando estamos dentro de un Sistema o Subgrupo
    let headerNavHtml = '';
    if (nodosRuta.length > 0) {
        const ultimo = nodosRuta[nodosRuta.length - 1];
        const rutaPadreStr = JSON.stringify(rutaMosaicoIndices.slice(0, -1));
        headerNavHtml = `
            <div style="display:flex; align-items:center; justify-content:space-between; gap:10px; margin-bottom:12px; padding:8px 12px; background:var(--bg-surface); border:1px solid var(--border-subtle); border-radius:7px; flex-wrap:wrap;">
                <div style="display:flex; align-items:center; gap:8px;">
                    <button type="button" class="btn-copy" onclick='navegarMosaicoRuta(${rutaPadreStr})'>← Volver</button>
                    ${nodosRuta.length > 1 ? `<button type="button" class="btn-copy" onclick="navegarMosaicoRuta([])">🏠 Sistemas</button>` : ''}
                    <strong style="font-size:13px; color:var(--amber-400);">${escHtml(ultimo.nombre)}</strong>
                    ${ultimo.codigo ? `<span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${escHtml(ultimo.codigo)}</span>` : ''}
                </div>
                <div style="display:flex; align-items:center; gap:6px;">
                    ${ultimo.tiene_imagen && ultimo.codigo ? `<button type="button" class="btn-action-blueprint" style="padding:4px 10px;" onclick="abrirModalC3DConHojas('${escHtml(ultimo.codigo)}')">📐 Abrir Plano Interactivo</button>` : ''}
                    <span style="font-size:11px; color:var(--text-muted);">${listaActual.length} elemento${listaActual.length === 1 ? '' : 's'}</span>
                </div>
            </div>
        `;
    }

    // Si todos los hijos son piezas hojas (sin sub-hijos), mostrar grilla compacta de piezas + acciones rápidas
    const sonTodasPiezasHoja = listaActual.length > 0 && listaActual.every(n => !n.children || n.children.length === 0);
    if (sonTodasPiezasHoja && nodosRuta.length > 0) {
        cont.innerHTML = `
            ${headerNavHtml}
            <table class="table-enterprise">
                <thead>
                    <tr>
                        <th style="width:26%;">Código OEM</th>
                        <th style="width:46%;">Descripción Técnica</th>
                        <th style="width:14%;">Multimedia</th>
                        <th style="width:14%; text-align:center;">Acciones</th>
                    </tr>
                </thead>
                <tbody>
                    ${listaActual.map(p => `
                        <tr onclick="mostrarDetalle('${escHtml(p.codigo || '')}')">
                            <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400);">${escHtml(p.codigo || '—')}</td>
                            <td style="font-weight:500;">${escHtml(p.nombre)}</td>
                            <td>
                                ${p.tiene_foto ? '<span class="media-pill foto">FOTO</span> ' : ''}
                                ${p.tiene_imagen ? '<span class="media-pill diag">SVG</span>' : ''}
                            </td>
                            <td style="text-align:center; white-space:nowrap;">
                                <button type="button" class="btn-copy" onclick="event.stopPropagation(); mostrarDetalle('${escHtml(p.codigo || '')}')">Ficha</button>
                                ${p.codigo ? `<button type="button" class="btn-copy" style="color:var(--amber-400);" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(p.nombre)}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom)">+</button>` : ''}
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;
        return;
    }

    // Renderizar Mosaico Visual de Sistemas (nivel 0) o Subgrupos/Contenedores (nivel >= 1)
    const tarjetasHtml = listaActual.map((nodo, idx) => {
        const met = _contarMetricasNodo(nodo);
        const nuevaRuta = JSON.stringify([...rutaMosaicoIndices, idx]);
        const tieneHijos = nodo.children && nodo.children.length > 0;
        const svgPreviewUrl = (nodo.codigo && _planosPorSubgrupoActual[nodo.codigo]) || met.primerSvg || '';
        const iconoCat = nodo.icono_sistema || (tieneHijos ? 'subgrupo' : 'pieza');
        const subEjemplos = (nodo.children || []).slice(0, 3).map(h => h.nombre);

        return `
            <div class="mosaic-card" onclick='${tieneHijos ? `navegarMosaicoRuta(${nuevaRuta});` : ''}${nodo.codigo ? ` mostrarDetalle("${escHtml(nodo.codigo)}");` : ''}'>
                <div class="mosaic-card-head">
                    <div style="display:flex; align-items:center; gap:8px; min-width:0;">
                        <span class="mosaic-icon-box">${iconoSistemaSvg(iconoCat)}</span>
                        <div style="min-width:0;">
                            <div class="mosaic-title">${escHtml(nodo.nombre)}</div>
                            ${nodo.codigo ? `<div style="font-family:var(--font-mono); font-size:10.5px; color:var(--text-muted); margin-top:1px;">${escHtml(nodo.codigo)}</div>` : ''}
                        </div>
                    </div>
                    <div style="display:flex; gap:4px; flex-shrink:0;">
                        ${(nodo.tiene_imagen || met.planos > 0) ? `<span class="media-pill diag">${nodosRuta.length === 0 ? `${met.planos} SVG` : 'SVG'}</span>` : ''}
                        ${nodo.tiene_foto ? '<span class="media-pill foto">FOTO</span>' : ''}
                    </div>
                </div>

                ${svgPreviewUrl ? `
                    <div class="mosaic-preview-frame">
                        <img src="${escHtml(svgPreviewUrl)}" loading="lazy" alt="Plano ${escHtml(nodo.nombre)}">
                    </div>
                ` : ''}

                ${nodosRuta.length === 0 && subEjemplos.length ? `
                    <div class="mosaic-sub-tags">
                        ${subEjemplos.map(s => `<span class="mosaic-sub-tag">${escHtml(s)}</span>`).join('')}
                    </div>
                ` : ''}

                <div class="mosaic-meta">
                    <span>${tieneHijos ? `<b>${nodo.children.length}</b> ${nodosRuta.length === 0 ? 'subgrupos' : 'ítems'} · ` : ''}<b>${met.piezas}</b> piezas</span>
                    ${nodo.tiene_imagen && nodo.codigo
                        ? `<button type="button" class="btn-copy" style="padding:2px 7px; font-size:10px; color:#93c5fd;" onclick="event.stopPropagation(); abrirModalC3DConHojas('${escHtml(nodo.codigo)}')">📐 Plano</button>`
                        : `<span style="color:var(--amber-400); font-weight:700;">Abrir →</span>`}
                </div>
            </div>
        `;
    }).join('');

    cont.innerHTML = `${headerNavHtml}<div class="mosaic-grid">${tarjetasHtml}</div>`;
}

function renderizarArbol() {
    _sincronizarBotonesModoCatalogo();
    if (modoCatalogoVista !== 'arbol') {
        renderizarMosaicoCatalogo();
        return;
    }
    const cont = document.getElementById('contenido-arbol');
    cont.innerHTML = '';
    if (!arbolActual || !vinActivo) {
        cont.innerHTML = '<div class="placeholder-box">Selecciona un VIN de la izquierda para desplegar sus sistemas, subgrupos y piezas.</div>';
        return;
    }
    const frag = document.createDocumentFragment();
    arbolActual.forEach(n => frag.appendChild(renderNodo(n, 0)));
    cont.appendChild(frag);
}

function abrirKitRapido(kitId) {
    if (!vinActivo) {
        mostrarToast('Primero selecciona un vehículo para armar sus kits exactos', 'info');
        return;
    }
    cambiarTab('kits');
    cargarYRenderizarKitsVehiculo(kitId);
}

async function cargarYRenderizarKitsVehiculo(kitFocusId = '') {
    const cont = document.getElementById('contenido-kits');
    if (!cont) return;
    if (!vinActivo) {
        cont.innerHTML = '<div class="placeholder-box">Selecciona un chasis a la izquierda para generar sus Kits Comerciales de Mostrador.</div>';
        return;
    }

    let data = _kitsCachePorVin[vinActivo];
    if (!data) {
        cont.innerHTML = '<div class="placeholder-box">Generando kits exactos para este chasis desde Supabase...</div>';
        try {
            const res = await fetch(`/api/kits/${encodeURIComponent(vinActivo)}`);
            data = await res.json();
            _kitsCachePorVin[vinActivo] = data;
        } catch (e) {
            cont.innerHTML = '<div class="placeholder-box">Error al consultar kits del vehículo.</div>';
            return;
        }
    }

    const kits = (data.kits || []).filter(k => k.piezas && k.piezas.length > 0);
    if (!kits.length) {
        cont.innerHTML = '<div class="placeholder-box">No se encontraron kits pre-armados para esta plataforma.</div>';
        return;
    }

    window._kitsActivosMap = {};
    kits.forEach(k => { window._kitsActivosMap[k.id] = k.piezas; });

    cont.innerHTML = kits.map(k => `
        <div class="kit-section-card" id="kit-box-${escHtml(k.id)}">
            <div class="kit-section-head">
                <div>
                    <div style="font-size:13.5px; font-weight:700; color:var(--text-primary);">${escHtml(k.icono)} ${escHtml(k.titulo)} <span style="font-family:var(--font-mono); font-size:11px; color:var(--amber-400);">(${k.piezas.length})</span></div>
                    <div style="font-size:11px; color:var(--text-muted); margin-top:2px;">${escHtml(k.descripcion)}</div>
                </div>
                <button type="button" class="btn-action-primary" onclick="cotizarKitCompletoMostrador('${escHtml(k.id)}', '${escHtml(k.titulo)}')">
                    🛒 Agregar todo el Kit (${k.piezas.length})
                </button>
            </div>
            <table class="table-enterprise">
                <thead>
                    <tr>
                        <th style="width:9%;">Foto</th>
                        <th style="width:23%;">Código OEM</th>
                        <th style="width:40%;">Descripción</th>
                        <th style="width:16%;">Sistema</th>
                        <th style="width:12%; text-align:center;">Acciones</th>
                    </tr>
                </thead>
                <tbody>
                    ${k.piezas.map(p => `
                        <tr onclick="mostrarDetalle('${escHtml(p.codigo)}')">
                            <td>
                                ${p.foto_url
                                    ? `<img src="${escHtml(p.foto_url)}" alt="Foto" style="width:36px; height:36px; object-fit:contain; background:#fff; border-radius:4px; border:1px solid var(--border-subtle);" onclick="event.stopPropagation(); abrirLightbox('${escHtml(p.foto_url)}')">`
                                    : `<span style="font-size:10px; color:var(--text-muted);">OEM</span>`}
                            </td>
                            <td style="font-family:var(--font-mono); font-weight:700; color:var(--amber-400);">${escHtml(p.codigo)}</td>
                            <td>${escHtml(p.nombre)}</td>
                            <td style="font-size:11px; color:var(--text-muted);">${escHtml(p.rama)}</td>
                            <td style="text-align:center; white-space:nowrap;">
                                ${p.subgrupo_codigo ? `<button type="button" class="btn-copy" style="color:#93c5fd;" title="Ver en plano" onclick="event.stopPropagation(); abrirModalC3DConHojas('${escHtml(p.subgrupo_codigo)}', '${escHtml(p.callout || '')}', '', '${escHtml(p.codigo)}')">📐</button>` : ''}
                                <button type="button" class="btn-copy" style="color:var(--amber-400);" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(p.nombre)}" data-cant="${escHtml(p.cantidad || '1')}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom, this.dataset.cant)">+ Pedido</button>
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        </div>
    `).join('');

    if (kitFocusId) {
        setTimeout(() => {
            const box = document.getElementById(`kit-box-${kitFocusId}`);
            if (box) box.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 60);
    }
}

function cotizarKitCompletoMostrador(kitId, tituloKit) {
    const piezas = (window._kitsActivosMap && window._kitsActivosMap[kitId]) || [];
    if (!piezas.length) return;
    piezas.forEach(p => agregarACotizacion(p.codigo, p.nombre, p.cantidad || 1));
    mostrarToast(`Kit agregado (${piezas.length} ítems): ${tituloKit}`, 'success');
}

function _buscarRutaEnDatos(nodos, codigoObjetivo, camino = []) {
    for (let i = 0; i < nodos.length; i++) {
        const n = nodos[i];
        const nuevoCamino = [...camino, i];
        if (n.codigo === codigoObjetivo) return nuevoCamino;
        if (n.children && n.children.length) {
            const sub = _buscarRutaEnDatos(n.children, codigoObjetivo, nuevoCamino);
            if (sub) return sub;
        }
    }
    return null;
}

function enfocarCodigoEnArbol(codigo) {
    if (!codigo || !arbolActual) return;
    if (modoCatalogoVista !== 'arbol') {
        modoCatalogoVista = 'arbol';
        localStorage.setItem('foton_vista_epc', 'arbol');
    }
    if (modoActual !== 'arbol') cambiarTab('arbol');
    else renderizarArbol();
    const camino = _buscarRutaEnDatos(arbolActual, codigo);
    if (!camino) return;

    let contenedor = document.getElementById('contenido-arbol');
    let targetRow = null;
    for (let step = 0; step < camino.length; step++) {
        const idx = camino[step];
        const wrap = contenedor.children[idx];
        if (!wrap) break;
        targetRow = wrap.querySelector(':scope > .tree-row');
        const subBox = wrap.querySelector(':scope > .tree-sublist');
        if (subBox && step < camino.length - 1) {
            _hidratarSublistaArbol(subBox);
            subBox.classList.add('open');
            const c = targetRow && targetRow.querySelector('.tree-caret');
            if (c) c.textContent = '▾';
            contenedor = subBox;
        }
    }
    if (targetRow) {
        $$('.tree-row.selected').forEach(r => r.classList.remove('selected'));
        targetRow.classList.add('selected');
        targetRow.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
}

function actualizarBreadcrumb(ruta) {
    const bar = document.getElementById('breadcrumb-wrap');
    if (!ruta || !ruta.length) {
        bar.innerHTML = '<span>Ruta técnica del catálogo</span>';
        return;
    }
    bar.innerHTML = ruta.map(r => `<span class="breadcrumb-tag">${r.codigo ? 'OEM' : 'SISTEMA'}</span> <span style="color:#fff;">${escHtml(r.nombre)}</span>`).join(' <span style="color:var(--border-strong);">›</span> ');
}

function aplanarArbol(nodos, ruta = []) {
    let res = [];
    for (const n of nodos) {
        const rAct = [...ruta, n.nombre || ''];
        if (!n.children || n.children.length === 0) {
            res.push({
                codigo: n.codigo || '',
                nombre: n.nombre || '(Sin descripción)',
                ruta: rAct.slice(0, -1).join(' › ') || 'General'
            });
        } else {
            res = res.concat(aplanarArbol(n.children, rAct));
        }
    }
    return res;
}

function renderizarListaVin() {
    const cont = document.getElementById('contenido-lista');
    cont.innerHTML = '';
    if (!arbolActual || !vinActivo) {
        cont.innerHTML = '<div class="placeholder-box">Selecciona un VIN en la barra lateral para ver su lista plana de repuestos.</div>';
        return;
    }

    const piezas = aplanarArbol(arbolActual);
    window._piezasVinActual = piezas;
    cont.innerHTML = `
        <div style="display:flex; gap:10px; margin-bottom:10px; align-items:center;">
            <input type="text" class="input-glass" placeholder="Filtrar dentro de las ${piezas.length.toLocaleString()} piezas de este VIN..." oninput="filtrarTablaListaVin(this.value)" style="flex:1;">
            <button class="btn-action-primary" onclick="exportarListaVinCSV()">📥 Exportar CSV</button>
        </div>
        <table class="table-enterprise" id="tabla-lista-vin">
            <thead>
                <tr>
                    <th style="width:30%;">Subsistema</th>
                    <th style="width:22%;">Código OEM</th>
                    <th style="width:34%;">Descripción Técnica</th>
                    <th style="width:14%; text-align:center;">Acciones</th>
                </tr>
            </thead>
            <tbody>
                ${piezas.map(p => `
                    <tr onclick="mostrarDetalle('${escHtml(p.codigo)}')">
                        <td style="color:var(--text-muted); font-size:11px;">${escHtml(p.ruta)}</td>
                        <td style="font-family:var(--font-mono); font-weight:600; color:var(--amber-400);">${escHtml(p.codigo)}</td>
                        <td>${escHtml(p.nombre)}</td>
                        <td style="text-align:center; white-space:nowrap;">
                            <button class="btn-copy" onclick="event.stopPropagation(); mostrarDetalle('${escHtml(p.codigo)}')">Ficha</button>
                            <button class="btn-copy" style="color:var(--amber-400);" title="Agregar a Lista de Pedido" data-cod="${escHtml(p.codigo)}" data-nom="${escHtml(p.nombre)}" onclick="event.stopPropagation(); agregarACotizacion(this.dataset.cod, this.dataset.nom)">+</button>
                        </td>
                    </tr>
                `).join('')}
            </tbody>
        </table>
    `;
}

function renderizarInventario() {
    const cont = document.getElementById('contenido-inventario');
    cont.innerHTML = '';
    if (!inventarioVins.length) {
        cont.innerHTML = '<div class="placeholder-box">No hay modelos cargados.</div>';
        return;
    }

    const grupos = new Map();
    inventarioVins.forEach(v => {
        const com = v.marca || v.modelo_comercial || 'FOTON';
        const mod = v.codigo_vehiculo || 'SIN CÓDIGO';
        if (!grupos.has(com)) grupos.set(com, new Map());
        const m = grupos.get(com);
        if (!m.has(mod)) m.set(mod, []);
        m.get(mod).push(v);
    });

    grupos.forEach((modelos, comNombre) => {
        const total = [...modelos.values()].reduce((a, b) => a + b.length, 0);
        const card = document.createElement('div');
        card.style.cssText = 'background:var(--bg-surface); border:1px solid var(--border-subtle); border-radius:6px; margin-bottom:14px; overflow:hidden;';
        card.innerHTML = `
            <div style="background:var(--bg-elevated); padding:10px 14px; border-bottom:1px solid var(--border-subtle); display:flex; justify-content:space-between;">
                <strong style="color:var(--amber-400);">${escHtml(comNombre)}</strong>
                <span style="font-family:var(--font-mono); font-size:11px; color:var(--text-muted);">${total.toLocaleString()} VINs</span>
            </div>
            <table class="table-enterprise">
                <thead>
                    <tr>
                        <th>Código Plataforma</th>
                        <th>Serie BJ / División</th>
                        <th>Unidades</th>
                        <th style="text-align:center;">Acción</th>
                    </tr>
                </thead>
                <tbody>
                    ${[...modelos.entries()].map(([codPlataforma, vins]) => `
                        <tr>
                            <td style="font-family:var(--font-mono); font-weight:600;">${escHtml(codPlataforma)}</td>
                            <td>${escHtml(vins[0].modelo_bj || '—')} (${escHtml(vins[0].division || 'Foton')})</td>
                            <td>${vins.length.toLocaleString()}</td>
                            <td style="text-align:center;">
                                <button class="btn-action-primary" onclick="cargarVinDirecto('${escHtml(vins[0].vin)}')">Abrir Catálogo</button>
                            </td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        `;
        cont.appendChild(card);
    });
}

async function cargarVinDirecto(vin, conservarParte = false) {
    cambiarTab('arbol');
    const vinNorm = (vin || '').trim().toUpperCase();

    // Si el producto donde vive este VIN aún no fue hidratado en DOM, hidratarlo ahora
    $$('.h-producto-box').forEach(pb => {
        if (pb._vinsData && pb._vinsData.some(v => v.vin.toUpperCase() === vinNorm)) {
            _hidratarProductoVins(pb);
        }
    });

    const row = $(`.h-vin-row[data-vin="${CSS.escape(vinNorm)}"]`) || $(`.vin-row[data-vin="${CSS.escape(vinNorm)}"]`);
    if (row) {
        let parentItem = row.closest('.h-item');
        while (parentItem) {
            parentItem.classList.add('open');
            const caret = parentItem.querySelector(':scope > button .h-caret');
            if (caret) caret.textContent = '▾';
            parentItem = parentItem.parentElement ? parentItem.parentElement.closest('.h-item') : null;
        }
        row.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
    await seleccionarVin(vinNorm, row, conservarParte);
}

function guardarReciente(vin) {
    let rec = JSON.parse(localStorage.getItem('foton_rec') || '[]');
    rec = rec.filter(x => x !== vin);
    rec.unshift(vin);
    if (rec.length > 6) rec.pop();
    localStorage.setItem('foton_rec', JSON.stringify(rec));
    renderRecientes();
}

function renderRecientes() {
    const box = document.getElementById('recent-vins-wrap');
    if (!box) return;
    const rec = JSON.parse(localStorage.getItem('foton_rec') || '[]');
    box.innerHTML = rec.map(v => `<span class="btn-copy" style="font-family:var(--font-mono); font-size:10.5px;" onclick="cargarVinDirecto('${escHtml(v)}')">${escHtml(v)}</span>`).join('');
}

function expandirTodo() {
    const hidratarRecursivo = (root) => {
        root.querySelectorAll('.tree-sublist').forEach(sub => {
            _hidratarSublistaArbol(sub);
            sub.classList.add('open');
            hidratarRecursivo(sub);
        });
    };
    const cont = document.getElementById('contenido-arbol');
    if (cont) hidratarRecursivo(cont);
    $$('.tree-caret').forEach(c => { if (c.textContent !== '•') c.textContent = '▾'; });
}

function colapsarTodo() {
    $$('.tree-sublist').forEach(el => el.classList.remove('open'));
    $$('.tree-caret').forEach(c => { if (c.textContent !== '•') c.textContent = '▸'; });
}
