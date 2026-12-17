/*
 * Formulario de registro del apartamento: residente titular, personas que viven
 * ahí (cada una con su foto) y vehículos. Lo usan el portal /residente y el panel.
 *
 *   const reg = RegistroHogar.montar(contenedor, { avisar: (mensaje, tipo) => {} });
 *   reg.datos()      -> objeto listo para POST /api/residentes (lanza Error si falta algo)
 *   reg.reiniciar()  -> deja el formulario vacío
 */
(function () {
    'use strict';

    const PARENTESCOS = ['Esposo(a) / Pareja', 'Hijo(a)', 'Padre / Madre', 'Hermano(a)', 'Abuelo(a)', 'Otro familiar', 'Empleada doméstica', 'Arrendatario(a)', 'Otro'];
    const TIPOS = ['Carro', 'Moto', 'Bicicleta', 'Otro'];

    const ICONOS = {
        user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
        users: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
        car: '<path d="M5 17h14M5 17a2 2 0 1 0 4 0M15 17a2 2 0 1 0 4 0M3 17v-5l2-5h14l2 5v5"/><path d="M3 12h18"/>',
        cam: '<path d="M23 7l-7 5 7 5V7z"/><rect x="1" y="5" width="15" height="14" rx="2"/>',
        plus: '<path d="M12 5v14M5 12h14"/>',
        x: '<path d="M18 6 6 18M6 6l12 12"/>',
        img: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>'
    };
    const icono = n => `<svg viewBox="0 0 24 24">${ICONOS[n]}</svg>`;

    function crear(html) {
        const t = document.createElement('template');
        t.innerHTML = html.trim();
        return t.content.firstElementChild;
    }

    function campo(etiqueta, nombre, { placeholder = '', opcional = false, clase = '', tipo = 'text', extra = '' } = {}) {
        return `<div class="rh-campo ${clase}"><label>${etiqueta}${opcional ? ' <span class="opt">(opcional)</span>' : ''}</label>` +
            `<input type="${tipo}" data-campo="${nombre}" placeholder="${placeholder}" ${extra}></div>`;
    }

    function lista(etiqueta, nombre, opciones, { opcional = false, clase = '' } = {}) {
        return `<div class="rh-campo ${clase}"><label>${etiqueta}${opcional ? ' <span class="opt">(opcional)</span>' : ''}</label>` +
            `<select data-campo="${nombre}">${opcional ? '<option value="">Seleccione...</option>' : ''}` +
            opciones.map(o => `<option>${o}</option>`).join('') + '</select></div>';
    }

    function bloqueFoto() {
        return `<div class="rh-foto">
            <div class="rh-marco" data-marco>Sin foto</div>
            <button type="button" class="rh-btn mini" data-tomar>${icono('cam')}Tomar foto</button>
            <button type="button" class="rh-btn mini" data-archivo>${icono('img')}Subir foto</button>
        </div>`;
    }

    // ---------------- Fotos ----------------
    // Reduce la foto a 320x240 (unos 20-30 KB) para que el registro sea rápido.
    function reducir(fuente, ancho, alto, espejo) {
        const canvas = document.createElement('canvas');
        canvas.width = 320;
        canvas.height = 240;
        const ctx = canvas.getContext('2d');
        // Recorte centrado 4:3.
        const escala = Math.max(320 / ancho, 240 / alto);
        const w = 320 / escala, h = 240 / escala;
        const sx = (ancho - w) / 2, sy = (alto - h) / 2;
        if (espejo) { ctx.translate(320, 0); ctx.scale(-1, 1); }
        ctx.drawImage(fuente, sx, sy, w, h, 0, 0, 320, 240);
        return canvas.toDataURL('image/jpeg', 0.8);
    }

    function ponerFoto(tarjeta, dataUrl) {
        tarjeta.dataset.foto = dataUrl || '';
        const marco = tarjeta.querySelector('[data-marco]');
        if (dataUrl) {
            marco.innerHTML = `<img src="${dataUrl}" alt="Foto">`;
            marco.classList.add('ok');
            tarjeta.querySelector('[data-tomar]').lastChild.textContent = 'Repetir foto';
        } else {
            marco.textContent = 'Sin foto';
            marco.classList.remove('ok');
            tarjeta.querySelector('[data-tomar]').lastChild.textContent = 'Tomar foto';
        }
    }

    // Celular o tableta: «Tomar foto» abre la cámara propia del teléfono (la forma más confiable).
    // PC o portátil: se usa la cámara web dentro de la página, con selector si hay varias.
    function esCelular() {
        const ua = navigator.userAgent || '';
        return /Android|iPhone|iPad|iPod|Mobile|Tablet/i.test(ua) || (navigator.maxTouchPoints > 1 && /Macintosh/.test(ua));
    }

    // camara = true: abre directo la cámara del celular. false: elegir una foto guardada (galería o archivos del PC).
    function elegirArchivo(tarjeta, avisar, camara) {
        const input = document.createElement('input');
        input.type = 'file';
        input.accept = 'image/*';
        if (camara) input.setAttribute('capture', 'user');
        input.style.display = 'none';
        document.body.appendChild(input);
        input.onchange = () => {
            const archivo = input.files && input.files[0];
            input.remove();
            if (!archivo) return;
            if (archivo.type && !archivo.type.startsWith('image/')) { avisar('El archivo elegido no es una imagen.', 'aviso'); return; }
            const url = URL.createObjectURL(archivo);
            const img = new Image();
            img.onload = () => { ponerFoto(tarjeta, reducir(img, img.naturalWidth, img.naturalHeight, false)); URL.revokeObjectURL(url); };
            img.onerror = () => { avisar('No se pudo leer la imagen. Intente con otra foto.', 'aviso'); URL.revokeObjectURL(url); };
            img.src = url;
        };
        input.click();
    }

    const CLAVE_CAMARA = 'vigia_camara_elegida';
    const CAUSAS = {
        NotFoundError: 'No se encontró ninguna cámara en este equipo. En un portátil, revise que la cámara no esté tapada ni apagada (algunos tienen una tecla o tapa de privacidad). En un PC de escritorio, conecte una cámara web. También puede usar «Subir foto».',
        DevicesNotFoundError: 'No se encontró ninguna cámara en este equipo. Puede usar «Subir foto».',
        NotReadableError: 'La cámara está ocupada por otro programa (WhatsApp, Zoom, Teams, la app Cámara...). Ciérrelo y vuelva a intentar.',
        TrackStartError: 'La cámara está ocupada por otro programa. Ciérrelo y vuelva a intentar.',
        NotAllowedError: 'El permiso de cámara está bloqueado. En el navegador, toque el candado junto a la dirección y permita la cámara; en Windows revise Configuración → Privacidad y seguridad → Cámara.',
        PermissionDeniedError: 'El permiso de cámara está bloqueado. Permita la cámara en el navegador o en Windows.',
        SecurityError: 'Este equipo no permite usar la cámara en esta página. Use «Subir foto».'
    };

    function abrirCamara(tarjeta, quien, avisar) {
        if (esCelular()) return elegirArchivo(tarjeta, avisar, true);

        const fondo = crear(`<div class="rh-cam-fondo" role="dialog" aria-modal="true">
            <div class="rh-cam">
              <h4>Foto de ${quien.replace(/[<>&"]/g, '')}</h4>
              <p>Ubique el rostro dentro del óvalo, con buena luz y sin gafas oscuras ni gorra.</p>
              <div class="rh-video"><span data-estado>Activando cámara...</span><video autoplay playsinline muted></video><div class="rh-ovalo"></div></div>
              <div class="rh-campo" data-zona-lista style="display:none;margin-top:12px"><label>Cámara</label><select data-lista></select></div>
              <div class="rh-acciones">
                <button type="button" class="rh-btn" data-subir>${icono('img')}Subir foto</button>
                <span style="flex:1"></span>
                <button type="button" class="rh-btn" data-cancelar>Cancelar</button>
                <button type="button" class="rh-btn principal" data-capturar disabled>${icono('cam')}Capturar</button>
              </div>
            </div></div>`);
        document.body.appendChild(fondo);
        const video = fondo.querySelector('video');
        const estado = fondo.querySelector('[data-estado]');
        const capturar = fondo.querySelector('[data-capturar]');
        const lista = fondo.querySelector('[data-lista]');
        let stream = null;
        const detener = () => { if (stream) stream.getTracks().forEach(t => t.stop()); stream = null; };
        const cerrar = () => {
            detener();
            document.removeEventListener('keydown', alEscape);
            fondo.remove();
        };
        const alEscape = e => { if (e.key === 'Escape') cerrar(); };
        document.addEventListener('keydown', alEscape);
        fondo.querySelector('[data-cancelar]').onclick = cerrar;
        fondo.querySelector('[data-subir]').onclick = () => { cerrar(); elegirArchivo(tarjeta, avisar, false); };
        fondo.addEventListener('click', e => { if (e.target === fondo) cerrar(); });
        capturar.onclick = () => {
            if (!video.videoWidth) return;
            ponerFoto(tarjeta, reducir(video, video.videoWidth, video.videoHeight, true));
            cerrar();
        };

        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            estado.textContent = 'Este equipo no permite usar la cámara aquí. Use «Subir foto».';
            return;
        }

        // Muestra la lista de cámaras si el equipo tiene más de una (portátil + cámara externa, etc.).
        async function llenarLista(actual) {
            try {
                const camaras = (await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === 'videoinput');
                if (camaras.length < 2) return;
                lista.innerHTML = camaras.map((c, i) => `<option value="${c.deviceId}">${(c.label || `Cámara ${i + 1}`).replace(/[<>&"]/g, '')}</option>`).join('');
                if (actual) lista.value = actual;
                fondo.querySelector('[data-zona-lista]').style.display = 'flex';
            } catch (e) { /* sin lista: se usa la cámara principal */ }
        }

        async function iniciar(idCamara) {
            detener();
            capturar.disabled = true;
            estado.textContent = 'Activando cámara...';
            const tamano = { width: { ideal: 640 }, height: { ideal: 480 } };
            try {
                const s = await navigator.mediaDevices.getUserMedia({
                    video: idCamara ? { deviceId: { exact: idCamara }, ...tamano } : { facingMode: 'user', ...tamano }
                });
                if (!fondo.isConnected) { s.getTracks().forEach(t => t.stop()); return; }
                stream = s;
                video.srcObject = s;
                estado.textContent = '';
                capturar.disabled = false;
                const actual = (s.getVideoTracks()[0].getSettings() || {}).deviceId || idCamara;
                try { if (actual) localStorage.setItem(CLAVE_CAMARA, actual); } catch (e) { /* sin almacenamiento */ }
                llenarLista(actual);
            } catch (err) {
                // Si la cámara guardada ya no está (se desconectó), se intenta con la principal.
                if (idCamara && err && (err.name === 'NotFoundError' || err.name === 'OverconstrainedError')) {
                    try { localStorage.removeItem(CLAVE_CAMARA); } catch (e) { /* nada */ }
                    return iniciar('');
                }
                const texto = CAUSAS[err && err.name] || 'No se pudo activar la cámara. Revise que esté conectada y con permiso, o use «Subir foto».';
                estado.textContent = texto;
                avisar(texto, 'aviso');
            }
        }
        lista.onchange = () => iniciar(lista.value);

        let guardada = '';
        try { guardada = localStorage.getItem(CLAVE_CAMARA) || ''; } catch (e) { /* sin almacenamiento */ }
        iniciar(guardada);
    }

    // ---------------- Formulario ----------------
    function montar(contenedor, opciones = {}) {
        const avisar = opciones.avisar || ((m) => alert(m));
        contenedor.classList.add('rh');
        contenedor.innerHTML = `
          <div class="rh-bloque">
            <div class="rh-sec"><h3>${icono('user')}Residente titular</h3></div>
            <div class="rh-tarjeta" data-titular>
              ${bloqueFoto()}
              <div class="rh-grid">
                ${campo('Nombre completo', 'nombre', { placeholder: 'Ej: Carlos Andrés Pérez', clase: 'full', extra: 'autocomplete="name"' })}
                ${campo('Documento de identidad', 'documento', { placeholder: 'Número de cédula', opcional: true, extra: 'inputmode="numeric"' })}
                ${campo('Celular', 'telefono', { placeholder: 'Ej: 300 123 4567', opcional: true, tipo: 'tel', extra: 'autocomplete="tel"' })}
                ${campo('Torre / bloque', 'torre', { placeholder: 'Ej: 2' })}
                ${campo('Apartamento', 'apto', { placeholder: 'Ej: 301' })}
              </div>
            </div>
          </div>
          <div class="rh-bloque">
            <div class="rh-sec"><h3>${icono('users')}Personas que viven en el apartamento <small>(sin contar al titular)</small></h3>
              <button type="button" class="rh-btn agregar" data-agregar-persona>${icono('plus')}Agregar persona</button></div>
            <div data-personas></div>
          </div>
          <div class="rh-bloque">
            <div class="rh-sec"><h3>${icono('car')}Vehículos del apartamento</h3>
              <button type="button" class="rh-btn agregar" data-agregar-vehiculo>${icono('plus')}Agregar vehículo</button></div>
            <div data-vehiculos></div>
          </div>`;

        const personas = contenedor.querySelector('[data-personas]');
        const vehiculos = contenedor.querySelector('[data-vehiculos]');

        function numerar() {
            personas.querySelectorAll('.rh-tarjeta').forEach((t, i) => t.querySelector('.rh-num').textContent = `Persona ${i + 1}`);
            vehiculos.querySelectorAll('.rh-tarjeta').forEach((t, i) => t.querySelector('.rh-num').textContent = `Vehículo ${i + 1}`);
            if (!personas.children.length) personas.innerHTML = '<div class="rh-vacio">Si vive alguien más con usted (familia, pareja, empleada), agréguelo con su foto.</div>';
            if (!vehiculos.children.length) vehiculos.innerHTML = '<div class="rh-vacio">Si tiene carro, moto o bicicleta, agréguelos aquí con su placa.</div>';
        }

        function agregarPersona() {
            personas.querySelector('.rh-vacio')?.remove();
            if (personas.children.length >= 15) { avisar('Máximo 15 personas por apartamento.', 'aviso'); return; }
            const t = crear(`<div class="rh-tarjeta" data-persona>
                <span class="rh-num"></span>
                <button type="button" class="rh-quitar" title="Quitar persona" data-quitar>${icono('x')}</button>
                ${bloqueFoto()}
                <div class="rh-grid">
                  ${campo('Nombre completo', 'nombre', { placeholder: 'Nombre y apellidos', clase: 'full' })}
                  ${lista('Parentesco', 'parentesco', PARENTESCOS, { opcional: true })}
                  ${campo('Documento', 'documento', { placeholder: 'Cédula o T.I.', opcional: true, extra: 'inputmode="numeric"' })}
                </div></div>`);
            personas.appendChild(t);
            numerar();
            t.querySelector('[data-campo="nombre"]').focus();
        }

        function agregarVehiculo() {
            vehiculos.querySelector('.rh-vacio')?.remove();
            if (vehiculos.children.length >= 10) { avisar('Máximo 10 vehículos por apartamento.', 'aviso'); return; }
            const t = crear(`<div class="rh-tarjeta sin-foto" data-vehiculo>
                <span class="rh-num"></span>
                <button type="button" class="rh-quitar" title="Quitar vehículo" data-quitar>${icono('x')}</button>
                <div class="rh-grid tres">
                  ${lista('Tipo', 'tipo', TIPOS)}
                  ${campo('Placa', 'placa', { placeholder: 'Ej: ABC123', extra: 'class="rh-placa" maxlength="8" autocomplete="off"' })}
                  ${campo('Puesto de parqueadero', 'puesto', { placeholder: 'Ej: P-45', opcional: true })}
                  ${campo('Marca', 'marca', { placeholder: 'Ej: Mazda', opcional: true })}
                  ${campo('Color', 'color', { placeholder: 'Ej: Rojo', opcional: true })}
                </div></div>`);
            vehiculos.appendChild(t);
            numerar();
            t.querySelector('[data-campo="placa"]').focus();
        }

        contenedor.addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b || !contenedor.contains(b)) return;
            if (b.hasAttribute('data-agregar-persona')) return agregarPersona();
            if (b.hasAttribute('data-agregar-vehiculo')) return agregarVehiculo();
            const tarjeta = b.closest('.rh-tarjeta');
            if (b.hasAttribute('data-quitar')) { tarjeta.remove(); numerar(); return; }
            if (b.hasAttribute('data-tomar')) {
                const nombre = tarjeta.querySelector('[data-campo="nombre"]').value.trim();
                abrirCamara(tarjeta, nombre || (tarjeta.hasAttribute('data-titular') ? 'el residente titular' : 'la persona'), avisar);
            }
            if (b.hasAttribute('data-archivo')) elegirArchivo(tarjeta, avisar, false);
        });

        // Las placas se escriben en mayúscula y sin espacios.
        contenedor.addEventListener('input', e => {
            if (e.target.matches('.rh-placa')) {
                const pos = e.target.selectionStart;
                e.target.value = e.target.value.toUpperCase().replace(/\s+/g, '');
                try { e.target.setSelectionRange(pos, pos); } catch (err) { /* sin cursor */ }
            }
        });

        const valor = (t, c) => (t.querySelector(`[data-campo="${c}"]`)?.value || '').trim();

        function datos() {
            const titular = contenedor.querySelector('[data-titular]');
            const d = {
                nombre: valor(titular, 'nombre'), documento: valor(titular, 'documento'), telefono: valor(titular, 'telefono'),
                torre: valor(titular, 'torre'), apto: valor(titular, 'apto'), foto_rostro: titular.dataset.foto || '',
                personas: [], vehiculos: []
            };
            const enfocar = (t, c, msg) => { const el = t.querySelector(`[data-campo="${c}"]`); el?.focus(); throw new Error(msg); };
            if (!d.nombre) enfocar(titular, 'nombre', 'Escriba el nombre completo del residente titular.');
            if (!d.torre) enfocar(titular, 'torre', 'Escriba la torre o bloque.');
            if (!d.apto) enfocar(titular, 'apto', 'Escriba el número de apartamento.');
            personas.querySelectorAll('[data-persona]').forEach((t, i) => {
                const p = { nombre: valor(t, 'nombre'), parentesco: valor(t, 'parentesco'), documento: valor(t, 'documento'), foto_rostro: t.dataset.foto || '' };
                if (!p.nombre && !p.documento && !p.foto_rostro && !p.parentesco) return; // tarjeta vacía: se ignora
                if (!p.nombre) enfocar(t, 'nombre', `Escriba el nombre de la persona ${i + 1}.`);
                d.personas.push(p);
            });
            const placas = new Set();
            vehiculos.querySelectorAll('[data-vehiculo]').forEach((t, i) => {
                const v = { tipo: valor(t, 'tipo'), placa: valor(t, 'placa').toUpperCase().replace(/[^A-Z0-9]/g, ''), marca: valor(t, 'marca'), color: valor(t, 'color'), puesto: valor(t, 'puesto') };
                if (!v.placa && !v.marca && !v.color && !v.puesto) return;
                if (!v.placa && (v.tipo === 'Carro' || v.tipo === 'Moto')) enfocar(t, 'placa', `Escriba la placa del vehículo ${i + 1}.`);
                if (v.placa && (v.placa.length < 5 || v.placa.length > 7)) enfocar(t, 'placa', `La placa del vehículo ${i + 1} no es válida. Ejemplos: ABC123 (carro) o ABC12D (moto).`);
                if (v.placa && placas.has(v.placa)) enfocar(t, 'placa', `La placa ${v.placa} está repetida.`);
                if (v.placa) placas.add(v.placa);
                d.vehiculos.push(v);
            });
            return d;
        }

        function reiniciar() {
            contenedor.querySelectorAll('[data-titular] input').forEach(i => i.value = '');
            ponerFoto(contenedor.querySelector('[data-titular]'), '');
            personas.innerHTML = '';
            vehiculos.innerHTML = '';
            numerar();
        }

        numerar();
        return { datos, reiniciar };
    }

    // Foto suelta (visitantes, domiciliarios): mismo «Tomar foto» / «Subir foto» del registro.
    function foto(contenedor, opciones = {}) {
        const avisar = opciones.avisar || ((m) => alert(m));
        contenedor.innerHTML = '';
        const tarjeta = crear(`<div class="rh rh-foto-sola">${bloqueFoto()}</div>`);
        contenedor.appendChild(tarjeta);
        tarjeta.addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b) return;
            if (b.hasAttribute('data-tomar')) abrirCamara(tarjeta, opciones.quien || 'la persona', avisar);
            if (b.hasAttribute('data-archivo')) elegirArchivo(tarjeta, avisar, false);
        });
        return {
            valor: () => tarjeta.dataset.foto || '',
            reiniciar: () => ponerFoto(tarjeta, '')
        };
    }

    window.RegistroHogar = { montar, foto };
})();
