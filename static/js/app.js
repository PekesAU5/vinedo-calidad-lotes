/* Utilidades comunes. Sin innerHTML con datos del usuario: solo textContent. */
"use strict";

window.Vin = (() => {
  const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || "";

  /** fetch JSON con token CSRF; devuelve {ok, status, data}. Nunca lanza por errores de red. */
  async function api(url, { method = "GET", body, headers = {}, sesion = true } = {}) {
    const opts = { method, credentials: "same-origin", headers: { "X-CSRF-Token": csrf(), ...headers } };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    try {
      const r = await fetch(url, opts);
      let data = null;
      if (r.status !== 204) { try { data = await r.json(); } catch { data = null; } }
      if (r.status === 401 && sesion) { location.href = "/login?expiro=1"; }
      return { ok: r.ok, status: r.status, data };
    } catch {
      return { ok: false, status: 0, data: { error: "No pudimos conectar con el servidor. Revisa tu conexión e intenta de nuevo." } };
    }
  }

  /** Estado de carga en un botón: el indicador aparece solo si tarda más de 100 ms. */
  function cargando(btn, on, texto) {
    const txt = btn.querySelector("[data-txt]");
    if (on) {
      btn.dataset.txtOriginal = txt ? txt.textContent : "";
      btn.setAttribute("aria-busy", "true");
      btn._t = setTimeout(() => { btn.classList.add("cargando"); if (txt && texto) txt.textContent = texto; }, 100);
    } else {
      clearTimeout(btn._t);
      btn.removeAttribute("aria-busy");
      btn.classList.remove("cargando");
      if (txt && btn.dataset.txtOriginal) txt.textContent = btn.dataset.txtOriginal;
    }
  }

  /** Mensaje con icono dentro de un contenedor (texto escapado vía textContent). */
  function mensaje(el, texto, tipo = "error") {
    el.replaceChildren();
    if (!texto) { el.hidden = true; return; }
    el.className = `aviso ${tipo}`;
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "i");
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", tipo === "ok" ? "#i-circle-check" : tipo === "info" ? "#i-info" : "#i-circle-alert");
    svg.append(use);
    const span = document.createElement("span");
    span.textContent = texto;
    el.append(svg, span);
    el.hidden = false;
  }

  /** Validación de campo: error tras el primer blur; se limpia al enfocar o escribir. */
  function campoError(input, texto) {
    const err = document.getElementById(input.id + "-error");
    if (texto) {
      input.setAttribute("aria-invalid", "true");
      if (err) {
        err.replaceChildren();
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("class", "i"); svg.setAttribute("aria-hidden", "true");
        const use = document.createElementNS(ns, "use"); use.setAttribute("href", "#i-circle-alert");
        svg.append(use);
        const s = document.createElement("span"); s.textContent = texto;
        err.append(svg, s); err.hidden = false;
      }
    } else {
      input.removeAttribute("aria-invalid");
      if (err) { err.hidden = true; err.replaceChildren(); }
    }
  }

  function enlazarValidacion(input, validar) {
    input.addEventListener("blur", () => { input.dataset.tocado = "1"; campoError(input, validar(input)); });
    input.addEventListener("focus", () => { if (input.getAttribute("aria-invalid")) campoError(input, ""); });
    input.addEventListener("input", () => { if (input.getAttribute("aria-invalid")) campoError(input, ""); });
  }

  /** Diálogo modal nativo: foco en Cancelar, Escape cierra, el foco vuelve al disparador. */
  function abrirDialogo(dlg, disparador, alConfirmar) {
    const cancelar = dlg.querySelector("[data-cancelar]");
    const confirmar = dlg.querySelector("[data-confirmar]");
    const err = dlg.querySelector("[data-error]");
    if (err) { err.hidden = true; err.textContent = ""; }
    const cerrar = () => dlg.close();
    const alCerrar = () => {
      cancelar.removeEventListener("click", cerrar);
      confirmar.removeEventListener("click", ejecutar);
      dlg.removeEventListener("close", alCerrar);
      disparador?.focus();
    };
    async function ejecutar() {
      cargando(confirmar, true);
      const res = await alConfirmar();
      cargando(confirmar, false);
      if (res && res.error && err) { err.textContent = res.error; err.hidden = false; }
    }
    cancelar.addEventListener("click", cerrar);
    confirmar.addEventListener("click", ejecutar);
    dlg.addEventListener("close", alCerrar);
    dlg.showModal();
    cancelar.focus();
  }

  return { api, cargando, mensaje, campoError, enlazarValidacion, abrirDialogo };
})();

document.addEventListener("DOMContentLoaded", () => {
  // Menú en pantallas angostas
  const btnMenu = document.querySelector("[data-menu-btn]");
  if (btnMenu) {
    const cont = btnMenu.closest("[data-menu]");
    btnMenu.addEventListener("click", () => {
      const abierto = cont.classList.toggle("abierto");
      btnMenu.setAttribute("aria-expanded", String(abierto));
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && cont.classList.contains("abierto")) {
        cont.classList.remove("abierto"); btnMenu.setAttribute("aria-expanded", "false"); btnMenu.focus();
      }
    });
  }

  // Paneles que se abren y cierran (p. ej. Filtros)
  document.querySelectorAll("[data-toggle]").forEach((b) => {
    b.addEventListener("click", () => {
      const panel = document.getElementById(b.dataset.toggle);
      panel.hidden = !panel.hidden;
      b.setAttribute("aria-expanded", String(!panel.hidden));
      if (!panel.hidden) panel.querySelector("select, input")?.focus();
    });
  });

  // Atajo "/" para ir a la búsqueda
  const busc = document.querySelector('[data-atajo="/"]');
  if (busc) {
    document.addEventListener("keydown", (e) => {
      const t = e.target;
      const escribiendo = t instanceof HTMLInputElement || t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement || t.isContentEditable;
      if (e.key === "/" && !escribiendo && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); busc.focus(); }
    });
  }

  // Enfocar avisos de éxito tras una redirección
  document.querySelector("[data-enfocar]")?.focus();
});
