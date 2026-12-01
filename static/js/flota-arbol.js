/* static/js/flota-arbol.js — Flota 5 niveles (Lazy DOM), barra técnica del vehículo, árbol EPC diferido y listas */

function _hidratarProductoVins(prodBox) {
    if (!prodBox || prodBox.dataset.hydrated === '1') return;
    const lista = prodBox._vinsData || [];
    const frag = document.createDocumentFragment();
    lista.forEach(v => {
        const vinRow = document.createElement('div');
        vinRow.className = 'vin-row h-vin-row';
        if (vinActivo && v.vin.toUpperCase() === vinActivo.toUpperCase()) vinRow.classList.add('active');
        vinRow.dataset.vin = v.vin.toUpperCase();
        vinRow.innerHTML = `
            <span style="display:flex; align-items:center; gap:6px;">
                <span style="color:var(--text-muted); font-size:9px;">•</span>
                <span>${escHtml(v.vin)}</span>
            </span>
            ${v.placa ? `<span style="color:var(--amber-400); font-size:9.5px; font-weight:700;">${escHtml(v.placa)}</span>` : ''}
        `;
        vinRow.onclick = () => seleccionarVin(v.vin, vinRow);
        frag.appendChild(vinRow);
    });
    prodBox.appendChild(frag);
    prodBox.dataset.hydrated = '1';
}

async function cargarVins() {
    try {
        const res = await fetch('/api/vins');
        inventarioVins = await res.json();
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
                    const hayCoincidencia = metaMatch || lista.some(v =>
                        v.vin.toLowerCase().includes(term) || (v.placa || '').toLowerCase().includes(term)
                    );

                    if (hayCoincidencia) {
                        _hidratarProductoVins(prodBox);
                        let prodVisible = false;
                        prodBox.querySelectorAll('.h-vin-row').forEach(vRow => {
                            const vStr = vRow.dataset.vin.toLowerCase();
                            const pStr = vRow.textContent.toLowerCase();
                            const match = metaMatch || vStr.includes(term) || pStr.includes(term);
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

function renderBarraVehiculo(info) {
    const bar = document.getElementById('vehicle-spec-bar');
    if (!bar) return;
    if (!info || info.error) {
        bar.classList.remove('active');
        return;
    }
    vehiculoInfoActual = info;
    bar.classList.add('active');
    bar.innerHTML = `
        <div class="vspec-main">
            <span class="vspec-model">${escHtml(info.modelo_comercial || 'FOTON')}</span>
            ${info.modelo_bj ? `<span class="vspec-bj">${escHtml(info.modelo_bj)}</span>` : ''}
            <span class="vspec-cv" title="Código técnico de vehículo / plataforma">${escHtml(info.codigo_vehiculo || '')}</span>
            ${info.placa ? `<span class="vspec-placa">${escHtml(info.placa)}</span>` : ''}
            ${info.rango_gvw ? `<span style="color:var(--text-muted); font-size:11px;">GVW: ${escHtml(info.rango_gvw)}</span>` : ''}
        </div>
        <div class="vspec-kpis">
            <span class="vspec-kpi">Piezas: <b>${Number(info.piezas_total || 0).toLocaleString()}</b></span>
            <span class="vspec-kpi">Planos: <b style="color:#93c5fd;">${Number(info.diagramas_disponibles || 0).toLocaleString()}</b></span>
            <span class="vspec-kpi">Con foto: <b style="color:#6ee7b7;">${Number(info.piezas_con_foto || 0).toLocaleString()}</b></span>
            <span class="vspec-kpi" title="VINs de tu flota que comparten este mismo catálogo">Flota igual: <b>${Number(info.vins_mismo_modelo || 1).toLocaleString()}</b></span>
            <button class="btn-copy" onclick="compartirEnlaceActual()" title="Copiar enlace directo a este vehículo / pieza">🔗 Compartir</button>
        </div>
    `;
}

async function seleccionarVin(vin, elDom, conservarParte = false) {
    const cambioDeVin = (vinActivo !== vin);
    vinActivo = vin;
    document.getElementById('chip-vin-activo').textContent = vin;
    $$('.vin-row, .h-vin-row').forEach(e => e.classList.remove('active'));
    if (elDom) elDom.classList.add('active');

    if (cambioDeVin && !conservarParte) {
        if (typeof limpiarPanelDetalle === 'function') {
            limpiarPanelDetalle(`Chasis ${vin} seleccionado. Elige un subgrupo o pieza del árbol para ver su fotografía y despiece.`);
        }
        actualizarBreadcrumb([]);
    }

    const contArbol = document.getElementById('contenido-arbol');
    if (contArbol && modoActual === 'arbol') {
        contArbol.innerHTML = '<div class="placeholder-box">Cargando estructura técnica del vehículo...</div>';
    }

    try {
        const [resTree, resVeh] = await Promise.all([
            fetch(`/api/tree/${encodeURIComponent(vin)}`),
            fetch(`/api/vehiculo/${encodeURIComponent(vin)}`)
        ]);
        arbolActual = await resTree.json();
        if (resVeh.ok) {
            const infoVeh = await resVeh.json();
            renderBarraVehiculo(infoVeh);
        }
        renderizarArbol();
        if (modoActual === 'lista') renderizarListaVin();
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

function renderizarArbol() {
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
    if (modoActual !== 'arbol') cambiarTab('arbol');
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
