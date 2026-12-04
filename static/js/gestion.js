/* Usuarios, Mi cuenta y datos del viñedo. Solo textContent con datos del servidor. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const RE_CORREO = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  const errGeneral = document.querySelector("[data-error-general]");

  /** Envía un formulario por la API con validación previa y errores por campo. */
  function enlazarFormulario(form, { campos, cuerpo, metodo = "POST", boton, textoCarga, alTerminar }) {
    Object.entries(campos).forEach(([id, validar]) => {
      const el = document.getElementById(id);
      if (el) Vin.enlazarValidacion(el, validar);
    });
    let enviando = false;
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (enviando) return;
      if (errGeneral) Vin.mensaje(errGeneral, "");
      let primero = null;
      Object.entries(campos).forEach(([id, validar]) => {
        const el = document.getElementById(id);
        if (!el) return;
        const msg = validar(el);
        Vin.campoError(el, msg);
        if (msg && !primero) primero = el;
      });
      if (primero) { primero.focus(); primero.scrollIntoView({ block: "center" }); Vin.campoError(primero, campos[primero.id](primero)); return; }
      enviando = true;
      Vin.cargando(boton, true, textoCarga);
      const r = await Vin.api(form.dataset.api, { method: metodo, body: cuerpo() });
      Vin.cargando(boton, false);
      enviando = false;
      if (r.ok) { alTerminar(r.data); return; }
      const campo = r.data?.campo && document.getElementById(r.data.campo);
      const texto = r.data?.error || "No pudimos guardar los cambios. Intenta de nuevo.";
      if (campo) { Vin.campoError(campo, texto); campo.focus(); }
      else if (errGeneral) { Vin.mensaje(errGeneral, texto); errGeneral.scrollIntoView({ block: "center" }); }
    });
  }

  /** Muestra la contraseña temporal en su panel y la selecciona para copiarla. */
  function mostrarClave(panelId, clave) {
    const panel = document.getElementById(panelId);
    document.getElementById(panelId + "-valor").value = clave;
    panel.hidden = false;
    panel.focus();
  }

  document.querySelectorAll("[data-copiar]").forEach((b) => {
    b.addEventListener("click", async () => {
      const input = document.getElementById(b.dataset.copiar);
      const aviso = b.closest(".clave-temporal")?.querySelector("[data-copiado]");
      let ok = false;
      try { await navigator.clipboard.writeText(input.value); ok = true; } catch { input.select(); }
      if (aviso) aviso.textContent = ok ? "Copiada. Pégala en un mensaje privado." : "Selecciónala y cópiala con Ctrl+C.";
    });
  });

  document.querySelectorAll("[data-ver]").forEach((b) => {
    const input = document.getElementById(b.dataset.ver);
    const tip = b.querySelector(".tip");
    b.addEventListener("click", () => {
      const ver = input.type === "password";
      input.type = ver ? "text" : "password";
      const txt = ver ? "Ocultar contraseña" : "Mostrar contraseña";
      b.setAttribute("aria-pressed", String(ver));
      b.setAttribute("aria-label", txt);
      if (tip) tip.textContent = txt;
      b.querySelector("use")?.setAttribute("href", ver ? "#i-eye-off" : "#i-eye");
    });
  });

  /* ---------- Agregar usuario ---------- */
  const formUsuario = document.getElementById("form-usuario");
  if (formUsuario) {
    const rol = document.getElementById("rol");
    const campoVinedo = document.querySelector("[data-campo-vinedo]");
    const ayudaRol = document.querySelector("[data-ayuda-rol]");
    const sincronizarRol = () => {
      campoVinedo.hidden = rol.value !== "encargado";
      if (ayudaRol) ayudaRol.textContent = ayudaRol.dataset[rol.value];
    };
    const editando = formUsuario.dataset.metodo === "PUT";
    rol.addEventListener("change", sincronizarRol);
    sincronizarRol();
    enlazarFormulario(formUsuario, {
      boton: document.getElementById("btn-crear"),
      textoCarga: editando ? "Guardando…" : "Creando cuenta…",
      metodo: formUsuario.dataset.metodo,
      campos: {
        nombre: (el) => el.value.trim() ? "" : "Escribe el nombre de la persona.",
        correo: (el) => RE_CORREO.test(el.value.trim()) ? "" : "Escribe un correo con el formato nombre@dominio.mx.",
      },
      cuerpo: () => ({
        nombre: document.getElementById("nombre").value,
        correo: document.getElementById("correo").value,
        rol: rol.value,
        vinedo_id: document.getElementById("vinedo")?.value ?? null,
      }),
      alTerminar: (d) => {
        if (editando) { location.assign(d.url); return; }  // URL generada por el servidor
        formUsuario.hidden = true;
        document.querySelector(".descripcion").hidden = true;
        const listo = document.querySelector("[data-creado]");
        listo.querySelector("[data-creado-txt]").textContent =
          `Creaste la cuenta de ${document.getElementById("nombre").value.trim()}. Ya puede iniciar sesión con su correo y esta contraseña.`;
        listo.querySelector("[data-ver-cuenta]").href = d.url;  // URL generada por el servidor
        listo.hidden = false;
        mostrarClave("clave-nueva", d.clave);
      },
    });
  }

  /* ---------- Detalle de usuario: restablecer, desactivar, reactivar ---------- */
  const acciones = document.querySelector("[data-acciones]");
  if (acciones) {
    const resultado = document.querySelector("[data-resultado]");
    const abrir = (id, alConfirmar) => {
      const btn = acciones.querySelector(`[data-abrir="${id}"]`);
      if (!btn) return;
      btn.addEventListener("click", () => Vin.abrirDialogo(document.getElementById(id), btn, alConfirmar));
    };
    abrir("dlg-clave", async () => {
      const r = await Vin.api(acciones.dataset.apiClave, { method: "POST" });
      if (!r.ok) return { error: r.data?.error || "No pudimos restablecer la contraseña. Intenta de nuevo." };
      document.getElementById("dlg-clave").close();
      Vin.mensaje(resultado, "Restableciste la contraseña. La anterior ya no funciona.", "ok");
      mostrarClave("clave-restablecida", r.data.clave);
      return null;
    });
    const estado = (activo) => async () => {
      const r = await Vin.api(acciones.dataset.apiEstado, { method: "POST", body: { activo } });
      if (!r.ok) return { error: r.data?.error || "No pudimos cambiar el acceso. Intenta de nuevo." };
      location.reload();
      return null;
    };
    abrir("dlg-desactivar", estado(false));
    abrir("dlg-reactivar", estado(true));
  }

  /* ---------- Mi cuenta: cambiar contraseña ---------- */
  const formClave = document.getElementById("form-clave");
  if (formClave) {
    const min = Number(formClave.dataset.min);
    enlazarFormulario(formClave, {
      boton: document.getElementById("btn-clave"),
      textoCarga: "Guardando…",
      campos: {
        actual: (el) => el.value ? "" : "Escribe tu contraseña actual.",
        nueva: (el) => el.value.length >= min ? "" : `Usa al menos ${min} caracteres. Una frase corta que recuerdes funciona bien.`,
      },
      cuerpo: () => ({ actual: document.getElementById("actual").value, nueva: document.getElementById("nueva").value }),
      alTerminar: (d) => {
        formClave.reset();
        const ok = document.querySelector("[data-guardado]");
        ok.hidden = false;
        ok.focus();
        setTimeout(() => location.assign(d.destino), 1200);  // URL generada por el servidor
      },
    });
  }

  /* ---------- Datos del viñedo ---------- */
  const formVinedo = document.getElementById("form-vinedo");
  if (formVinedo) {
    enlazarFormulario(formVinedo, {
      boton: document.getElementById("btn-vinedo"),
      textoCarga: "Guardando…",
      metodo: formVinedo.dataset.metodo,
      campos: { nombre: (el) => el.value.trim() ? "" : "Escribe el nombre del viñedo." },
      cuerpo: () => ({
        nombre: document.getElementById("nombre").value,
        ubicacion: document.getElementById("ubicacion").value,
        variedad: document.getElementById("variedad").value,
      }),
      alTerminar: (d) => location.assign(d.url),  // URL generada por el servidor
    });
  }
});
