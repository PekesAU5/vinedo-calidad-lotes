/* Asistente de captura de lote (vista de campo).
   - Valida al salir de cada campo y al avanzar de paso; los errores se limpian al volver a escribir.
   - Rellena con los valores del último lote del viñedo para que solo cambies lo distinto.
   - Guarda un borrador en el teléfono (sessionStorage) para no perder nada si la página se recarga. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("form-lote");
  if (!form) return;
  const extra = document.querySelector("[data-limites]");
  const LIM = JSON.parse(extra.dataset.limites);
  const TITULOS = JSON.parse(extra.dataset.titulos);
  const PREVIOS = JSON.parse(form.dataset.previos || "{}");
  const pasos = [...form.querySelectorAll("[data-paso]")];
  const marcas = [...document.querySelectorAll("[data-pasos] li")];
  const btnSig = form.querySelector("[data-siguiente]");
  const btnAtras = form.querySelector("[data-atras]");
  const btnCancelar = form.querySelector("[data-cancelar]");
  const txtSig = btnSig.querySelector("[data-txt]");
  const errorGeneral = document.querySelector("[data-error-general]");
  const avisoPrevio = document.querySelector("[data-aviso-previo]");
  const avisoBorrador = document.querySelector("[data-aviso-borrador]");
  const selVinedo = document.getElementById("vinedo_id");
  const nombre = document.getElementById("nombre");
  const notas = document.getElementById("notas");
  const mediciones = [...form.querySelectorAll("[data-medicion]")];
  const CLAVE = `borrador-lote:${form.dataset.usuario}`;
  let paso = 0;
  let enviando = false;

  /* ---------- validación ---------- */
  const aNumero = (v) => Number(String(v).trim().replace(",", "."));
  function validarMedicion(i) {
    const v = i.value.trim();
    const nom = i.dataset.etiqueta;
    if (!v) return `Escribe ${nom === "pH" ? "el pH" : "un valor"} del análisis (por ejemplo ${i.dataset.ejemplo}).`;
    const n = aNumero(v);
    const [lo, hi] = LIM[i.name];
    if (!Number.isFinite(n)) return `Escribe solo números, por ejemplo ${i.dataset.ejemplo}.`;
    if (n < lo || n > hi) return `Revisa el valor: ${nom} suele estar entre ${lo} y ${hi}.`;
    return "";
  }
  const validarNombre = (i) => (i.value.trim() ? "" : "Escribe un nombre para el lote, por ejemplo «Tanque 3».");
  mediciones.forEach((i) => Vin.enlazarValidacion(i, validarMedicion));
  Vin.enlazarValidacion(nombre, validarNombre);

  const mensajeDe = (i) => (i === nombre ? validarNombre(i) : validarMedicion(i));
  function validarPaso(n, enfocar = true) {
    const campos = n === 0 ? [nombre] : [...pasos[n].querySelectorAll("[data-medicion]")];
    let primero = null;
    for (const i of campos) {
      const m = mensajeDe(i);
      Vin.campoError(i, m);
      if (m && !primero) primero = i;
    }
    if (primero && enfocar) {
      primero.focus();  // enfocar limpia el error visual; se vuelve a pintar para que se lea
      Vin.campoError(primero, mensajeDe(primero));
      primero.scrollIntoView({ block: "center" });
    }
    return !primero;
  }

  /* ---------- navegación entre pasos ---------- */
  function mostrar(n, enfocar = true) {
    paso = n;
    pasos.forEach((p, k) => { p.hidden = k !== n; });
    marcas.forEach((m, k) => { m.dataset.estado = k < n ? "hecho" : k === n ? "actual" : "pendiente"; });
    btnAtras.hidden = n === 0;
    btnCancelar.hidden = n !== 0;
    txtSig.textContent = n === pasos.length - 1 ? "Evaluar lote" : `Siguiente: ${TITULOS[n + 1]}`;
    if (enfocar) {
      const t = pasos[n].querySelector(".paso-titulo");
      t.focus({ preventScroll: true });
      window.scrollTo({ top: 0 });
    }
    guardarBorrador();
  }
  btnAtras.addEventListener("click", () => mostrar(Math.max(0, paso - 1)));

  /* ---------- valores por defecto y borrador ---------- */
  function rellenarConPrevio() {
    const vid = selVinedo.value;
    const previo = PREVIOS[vid];
    if (previo) {
      mediciones.forEach((i) => { i.value = previo.datos[i.name]; Vin.campoError(i, ""); });
      Vin.mensaje(avisoPrevio, `Llenamos los campos con el lote del ${previo.creado}. Cambia solo lo que sea distinto.`, "info");
    } else {
      mediciones.forEach((i) => { i.value = ""; });
      avisoPrevio.hidden = true;
    }
  }
  function leerForm() {
    const datos = {};
    mediciones.forEach((i) => { datos[i.name] = i.value; });
    return { vinedo_id: selVinedo.value, nombre: nombre.value, notas: notas.value, datos, paso, t: Date.now() };
  }
  let tBorrador;
  function guardarBorrador() {
    clearTimeout(tBorrador);
    tBorrador = setTimeout(() => {
      try { sessionStorage.setItem(CLAVE, JSON.stringify(leerForm())); } catch { /* almacenamiento lleno o bloqueado */ }
    }, 400);
  }
  function borrarBorrador() { try { sessionStorage.removeItem(CLAVE); } catch { /* sin acceso */ } }
  function restaurar() {
    let b = null;
    try { b = JSON.parse(sessionStorage.getItem(CLAVE) || "null"); } catch { b = null; }
    if (!b || Date.now() - b.t > 12 * 3600 * 1000) return false;
    const opcion = [...(selVinedo.options || [])].some((o) => o.value === String(b.vinedo_id));
    if (selVinedo.tagName === "SELECT" && opcion) selVinedo.value = b.vinedo_id;
    else if (String(b.vinedo_id) !== selVinedo.value) return false;
    nombre.value = b.nombre || nombre.value;
    notas.value = b.notas || "";
    mediciones.forEach((i) => { if (b.datos && b.datos[i.name] !== undefined) i.value = b.datos[i.name]; });
    avisoBorrador.hidden = false;
    mostrar(Math.min(b.paso || 0, pasos.length - 1), false);
    return true;
  }
  avisoBorrador.querySelector("[data-descartar]").addEventListener("click", () => {
    borrarBorrador();
    avisoBorrador.hidden = true;
    rellenarConPrevio();
    mostrar(0);
  });
  form.addEventListener("input", guardarBorrador);
  if (selVinedo.tagName === "SELECT") selVinedo.addEventListener("change", rellenarConPrevio);

  if (!restaurar()) rellenarConPrevio();

  /* ---------- envío ---------- */
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (enviando) return;
    if (!validarPaso(paso)) return;
    if (paso < pasos.length - 1) { mostrar(paso + 1); return; }
    for (let n = 0; n < pasos.length; n++) {
      if (!validarPaso(n, false)) { mostrar(n, false); validarPaso(n); return; }
    }
    enviando = true;
    Vin.mensaje(errorGeneral, "");
    Vin.cargando(btnSig, true, "Evaluando…");
    const f = leerForm();
    const datos = {};
    Object.entries(f.datos).forEach(([k, v]) => { datos[k] = aNumero(v); });
    const r = await Vin.api(form.dataset.api, {
      method: "POST",
      body: { vinedo_id: Number(f.vinedo_id), nombre: f.nombre.trim(), notas: f.notas.trim(), datos },
    });
    if (r.ok && r.data && typeof r.data.url === "string" && r.data.url.startsWith("/") && !r.data.url.startsWith("//")) {
      borrarBorrador();
      location.assign(r.data.url);
      return;
    }
    enviando = false;
    Vin.cargando(btnSig, false);
    Vin.mensaje(errorGeneral, `${(r.data && r.data.error) || "No pudimos guardar el lote."} Tus datos siguen aquí.`);
    errorGeneral.scrollIntoView({ block: "center" });
  });
});
