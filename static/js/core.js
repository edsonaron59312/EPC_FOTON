/* static/js/core.js — Núcleo de utilidades, estado, URL deep-linking, toasts e iconos SVG */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

let vinActivo = null;
let parteActiva = null;
let vehiculoInfoActual = null;
let arbolActual = null;
let modoActual = 'arbol';
let modoCatalogoVista = localStorage.getItem('foton_vista_epc') || 'mosaico';
let rutaMosaicoIndices = [];
let inventarioVins = [];
let buscarTimeout = null;
let busquedaGeneralTimeout = null;

function toggleSidebarFlota() {
    document.body.classList.toggle('sidebar-collapsed');
}

function aplicarTemaVisual(tema) {
    const esClaro = tema === 'light';
    document.body.classList.toggle('theme-light', esClaro);
    const btn = document.getElementById('btn-tema-toggle');
    if (btn) btn.textContent = esClaro ? '🌙 Oscuro' : '☀️ Claro';
}

function toggleTemaVisual() {
    const nuevo = document.body.classList.contains('theme-light') ? 'dark' : 'light';
    localStorage.setItem('foton_tema', nuevo);
    aplicarTemaVisual(nuevo);
}

function escHtml(str) {
    return String(str == null ? '' : str).replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[c]));
}

function sanitizarSvgTexto(svgText) {
    try {
        const doc = new DOMParser().parseFromString(svgText, 'image/svg+xml');
        if (doc.querySelector('parsererror')) return null;
        const svg = doc.documentElement;
        svg.querySelectorAll('script, foreignObject, iframe, object, embed').forEach(n => n.remove());
        svg.querySelectorAll('*').forEach(n => {
            const tagLocal = (n.localName || n.tagName || '').toLowerCase();
            [...n.attributes].forEach(a => {
                const name = a.name.toLowerCase();
                const localAttr = (a.localName || name).toLowerCase();
                if (name.startsWith('on')) {
                    n.removeAttribute(a.name);
                } else if (name === 'href' || name === 'xlink:href') {
                    // Preservar vm2d:name -> data-vm2d-callout en enlaces <a> de Cortona2D y quitar salto '#'
                    if (tagLocal === 'a') {
                        n.removeAttribute(a.name);
                    } else if (/^\s*javascript:/i.test(a.value)) {
                        n.removeAttribute(a.name);
                    }
                } else if ((localAttr === 'name' || name === 'name' || name.endsWith(':name')) && tagLocal === 'a' && a.value) {
                    n.setAttribute('data-vm2d-callout', a.value.trim());
                }
            });
        });
        return document.importNode(svg, true);
    } catch (e) {
        return null;
    }
}

function mostrarToast(mensaje, tipo = 'info') {
    let cont = document.getElementById('toast-container');
    if (!cont) {
        cont = document.createElement('div');
        cont.id = 'toast-container';
        document.body.appendChild(cont);
    }
    const toast = document.createElement('div');
    toast.className = `epc-toast ${tipo}`;
    const icono = tipo === 'success' ? '✓' : (tipo === 'error' ? '⚠' : 'ℹ');
    toast.innerHTML = `<strong style="color:var(--amber-400);">${icono}</strong> <span>${escHtml(mensaje)}</span>`;
    cont.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transition = 'opacity 0.25s';
        setTimeout(() => toast.remove(), 260);
    }, 2800);
}

function copiarTextoSeguro(texto, etiqueta = 'Código copiado') {
    navigator.clipboard.writeText(texto).then(() => {
        mostrarToast(`${etiqueta}: ${texto}`, 'success');
    }).catch(() => {
        mostrarToast('No se pudo copiar al portapapeles', 'error');
    });
}

function sincronizarUrlEstado() {
    const params = new URLSearchParams(window.location.search);
    if (vinActivo) params.set('vin', vinActivo); else params.delete('vin');
    if (parteActiva) params.set('parte', parteActiva); else params.delete('parte');
    if (modoActual && modoActual !== 'arbol') params.set('tab', modoActual); else params.delete('tab');
    const qs = params.toString();
    const nuevaUrl = window.location.pathname + (qs ? `?${qs}` : '');
    window.history.replaceState(null, '', nuevaUrl);
}

function compartirEnlaceActual() {
    sincronizarUrlEstado();
    navigator.clipboard.writeText(window.location.href).then(() => {
        mostrarToast('Enlace directo copiado al portapapeles', 'success');
    });
}

const _ICONOS_SISTEMA = {
    motor: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="8" width="14" height="10" rx="2"/><path d="M9 8V5h6v3M2 13h3M19 13h3M12 18v3"/></svg>',
    admision: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 12h13a4 4 0 1 0-4-4M3 16h9a3 3 0 1 1-3 3"/></svg>',
    combustible: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 22V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M3 22h12M15 10h2a2 2 0 0 1 2 2v4a2 2 0 0 0 2 2V9l-3-3"/></svg>',
    refrigeracion: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2v20M2 12h20M4.93 4.93l14.14 14.14M19.07 4.93L4.93 19.07"/></svg>',
    transmision: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="6" cy="6" r="2"/><circle cx="12" cy="6" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="12" cy="18" r="2"/><path d="M6 8v8M12 8v8M18 8v4H6"/></svg>',
    ejes: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="7" width="3" height="10" rx="1"/><rect x="19" y="7" width="3" height="10" rx="1"/><circle cx="12" cy="12" r="3"/><path d="M5 12h4M15 12h4"/></svg>',
    ruedas: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/></svg>',
    suspension: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2v3l-4 2 8 3-8 3 8 3-4 2v4"/></svg>',
    direccion: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2"/><path d="M12 14v7M3.5 9h17"/></svg>',
    frenos: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="8"/><path d="M16 4a10 10 0 0 1 4 8 10 10 0 0 1-4 8"/></svg>',
    chasis: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7h18M3 17h18M7 7v10M17 7v10"/></svg>',
    carga: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="7" width="20" height="11" rx="1"/><path d="M6 7v11M12 7v11M18 7v11"/></svg>',
    cabina: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 17V9l4-4h9a3 3 0 0 1 3 3v9H4z"/><path d="M9 5v6h11"/></svg>',
    electrico: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
    clima: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z"/></svg>',
    accesorios: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>',
    subgrupo: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>',
    pieza: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 21 7 21 17 12 22 3 17 3 7 12 2"/></svg>',
    general: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>'
};

function iconoSistemaSvg(cat) {
    return _ICONOS_SISTEMA[cat] || _ICONOS_SISTEMA.general;
}

function initSplitters() {
    const colVins = document.getElementById('col-vins');
    const colDetalle = document.getElementById('col-detalle');
    const s1 = document.getElementById('splitter-1');
    const s2 = document.getElementById('splitter-2');
    if (!s1 || !s2) return;
    let dragging = null, startX = 0, wVins = 0, wDetalle = 0;

    function start(e, id, el) {
        dragging = id;
        startX = e.clientX;
        wVins = colVins.offsetWidth;
        wDetalle = colDetalle.offsetWidth;
        el.classList.add('dragging');
        document.body.style.cursor = 'col-resize';
        e.preventDefault();
    }

    s1.addEventListener('mousedown', e => start(e, 'splitter-1', s1));
    s2.addEventListener('mousedown', e => start(e, 'splitter-2', s2));

    document.addEventListener('mousemove', e => {
        if (!dragging) return;
        const d = e.clientX - startX;
        if (dragging === 'splitter-1') colVins.style.width = Math.max(190, wVins + d) + 'px';
        if (dragging === 'splitter-2') colDetalle.style.width = Math.max(280, wDetalle - d) + 'px';
    });

    document.addEventListener('mouseup', () => {
        if (!dragging) return;
        dragging = null;
        s1.classList.remove('dragging');
        s2.classList.remove('dragging');
        document.body.style.cursor = '';
    });
}

function cambiarTab(modo) {
    modoActual = modo;
    $$('.tab-nav-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === modo));
    $$('.view-pane').forEach(p => p.classList.remove('active'));

    const pane = document.getElementById(`pane-${modo}`);
    if (pane) pane.classList.add('active');

    const ctrlsEpc = document.getElementById('controles-vista-epc');
    if (ctrlsEpc) ctrlsEpc.style.display = modo === 'arbol' ? 'flex' : 'none';

    if (modo === 'arbol') renderizarArbol();
    else if (modo === 'kits') {
        if (typeof cargarYRenderizarKitsVehiculo === 'function') cargarYRenderizarKitsVehiculo();
    } else if (modo === 'lista') renderizarListaVin();
    else if (modo === 'buscar') {
        if (!window._busquedaFiltrosInit) {
            inicializarFiltrosBusqueda();
            window._busquedaFiltrosInit = true;
        }
    } else if (modo === 'inventario') renderizarInventario();
    else if (modo === 'tabla-maestra' && !window._maestroInit) {
        inicializarFiltrosMaestro();
        buscarMaestro(1);
        window._maestroInit = true;
    }
    sincronizarUrlEstado();
}
