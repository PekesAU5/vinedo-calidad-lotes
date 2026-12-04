"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("form-login");
  const correo = document.getElementById("correo");
  const clave = document.getElementById("clave");
  const btn = document.getElementById("btn-entrar");
  const errorGeneral = document.getElementById("login-error");
  const RE_CORREO = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  const validarCorreo = (i) => {
    const v = i.value.trim();
    if (!v) return "Escribe tu correo.";
    if (!RE_CORREO.test(v)) return "Escribe un correo con el formato nombre@dominio.mx.";
    return "";
  };
  const validarClave = (i) => (i.value ? "" : "Escribe tu contraseña.");
  Vin.enlazarValidacion(correo, validarCorreo);
  Vin.enlazarValidacion(clave, validarClave);

  // Mostrar u ocultar contraseña
  const ver = document.getElementById("ver-clave");
  ver.addEventListener("click", () => {
    const mostrar = clave.type === "password";
    clave.type = mostrar ? "text" : "password";
    const etiqueta = mostrar ? "Ocultar contraseña" : "Mostrar contraseña";
    ver.setAttribute("aria-label", etiqueta);
    ver.setAttribute("aria-pressed", String(mostrar));
    ver.querySelector(".tip").textContent = etiqueta;
    ver.querySelector("[data-icono-ver]").hidden = mostrar;
    ver.querySelector("[data-icono-ocultar]").hidden = !mostrar;
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (btn.getAttribute("aria-busy")) return;
    Vin.mensaje(errorGeneral, "");
    const errores = [[correo, validarCorreo(correo)], [clave, validarClave(clave)]];
    errores.forEach(([i, m]) => Vin.campoError(i, m));
    const primero = errores.find(([, m]) => m);
    if (primero) { primero[0].focus(); primero[0].scrollIntoView({ block: "center" }); Vin.campoError(primero[0], primero[1]); return; }

    Vin.cargando(btn, true, "Entrando…");
    const r = await Vin.api("/api/login", {
      method: "POST",
      sesion: false,
      headers: { "X-CSRF-Token": form.dataset.precsrf },
      body: { correo: correo.value.trim(), clave: clave.value },
    });
    if (r.ok && r.data && r.data.destino && r.data.destino.startsWith("/") && !r.data.destino.startsWith("//")) {
      location.assign(r.data.destino);
      return;
    }
    Vin.cargando(btn, false);
    clave.value = "";
    Vin.mensaje(errorGeneral, (r.data && r.data.error) || "No pudimos iniciar sesión. Intenta de nuevo.");
    errorGeneral.scrollIntoView({ block: "nearest" });
    (r.status === 401 ? clave : correo).focus();
  });
});
