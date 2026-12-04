"use strict";
document.addEventListener("DOMContentLoaded", () => {
  /* ---------- Cata: edición en línea, sin mover nada alrededor ---------- */
  const caja = document.querySelector("[data-cata]");
  if (caja) {
    const mostrar = caja.querySelector("[data-mostrar]");
    const input = caja.querySelector("[data-input]");
    const valor = caja.querySelector("[data-valor]");
    const estado = document.querySelector("[data-estado]");
    let original = input.value;

    const abrir = () => {
      mostrar.hidden = true; input.hidden = false; input.focus(); input.select();
    };
    const cerrar = (restaurar) => {
      if (restaurar) input.value = original;
      Vin.campoError(input, "");
      input.hidden = true; mostrar.hidden = false; mostrar.focus();
    };
    const validar = (v) => {
      if (v === "") return "";
      const n = Number(v.replace(",", "."));
      if (!Number.isFinite(n) || n < 0 || n > 10) return "Escribe una calificación de 0 a 10, por ejemplo 7.5.";
      return "";
    };
    async function guardar() {
      const v = input.value.trim();
      const err = validar(v);
      if (err) { Vin.campoError(input, err); return; }
      if (v === original) { cerrar(false); return; }
      input.setAttribute("aria-busy", "true");
      const r = await Vin.api(caja.dataset.url, { method: "PUT", body: { cata: v } });
      input.removeAttribute("aria-busy");
      if (!r.ok) { Vin.campoError(input, r.data?.error || "No pudimos guardar la calificación. Intenta de nuevo."); return; }
      original = v;
      valor.textContent = r.data.cata === null ? "Sin calificar" : Number(r.data.cata).toFixed(1);
      estado.textContent = r.data.cata === null ? "Quitaste la calificación." : "Calificación guardada.";
      cerrar(false);
    }
    mostrar.addEventListener("click", abrir);
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); guardar(); }
      if (e.key === "Escape") { e.preventDefault(); cerrar(true); }
    });
    input.addEventListener("input", () => Vin.campoError(input, ""));
    input.addEventListener("blur", () => { if (!input.hidden && !input.getAttribute("aria-busy")) guardar(); });
  }

  /* ---------- Eliminar lote: diálogo con el nombre del lote ---------- */
  const btnBorrar = document.querySelector('[data-abrir="dlg-borrar"]');
  if (btnBorrar) {
    const dlg = document.getElementById("dlg-borrar");
    const datos = document.querySelector("[data-borrar-url]");
    btnBorrar.addEventListener("click", () => {
      Vin.abrirDialogo(dlg, btnBorrar, async () => {
        const r = await Vin.api(datos.dataset.borrarUrl, { method: "DELETE" });
        if (r.ok) { location.assign(datos.dataset.volver); return null; }  // URL generada por el servidor
        return { error: r.data?.error || "No pudimos eliminar el lote. Intenta de nuevo." };
      });
    });
  }

  /* ---------- Reentrenar modelo ---------- */
  const btnRe = document.getElementById("btn-reentrenar");
  if (btnRe) {
    const msg = document.getElementById("reentrenar-msg");
    const parrafo = (texto, clase = "") => {
      const p = document.createElement("p");
      p.textContent = texto;
      if (clase) p.className = clase;
      return p;
    };
    btnRe.addEventListener("click", async () => {
      if (btnRe.getAttribute("aria-busy")) return;
      const minimo = Number(btnRe.dataset.minimo), cal = Number(btnRe.dataset.calificados);
      msg.replaceChildren();
      if (cal < minimo) {
        const d = document.createElement("div");
        Vin.mensaje(d, `Faltan ${minimo - cal} lotes con cata para reentrenar. Califícalos desde la lista de lotes.`, "info");
        msg.append(d);
        return;
      }
      Vin.cargando(btnRe, true, "Reentrenando… unos segundos");
      const r = await Vin.api("/api/reentrenar", { method: "POST" });
      Vin.cargando(btnRe, false);
      const d = document.createElement("div");
      if (!r.ok) { Vin.mensaje(d, r.data?.error || "No pudimos reentrenar. Intenta de nuevo.", "error"); msg.append(d); return; }
      const x = r.data;
      if (x.aceptado) {
        Vin.mensaje(d, `Listo: el modelo pasó a la versión ${x.version} con ${x.lotes} lotes de tus viñedos.`, "ok");
        msg.append(d);
        if (x.previo) msg.append(parrafo(`Antes de reentrenar acertó en ${x.previo.aciertos} de ${x.previo.n} lotes con cata que no había visto.`, "nota"));
        msg.append(parrafo(`F1 en los vinos de prueba: de ${x.f1_anterior.toFixed(2)} a ${x.f1_nuevo.toFixed(2)}. Recarga la página para ver la nueva versión.`, "nota"));
      } else {
        Vin.mensaje(d, `No publicamos el modelo nuevo: su F1 bajó de ${x.f1_anterior.toFixed(2)} a ${x.f1_nuevo.toFixed(2)}. Sigues con el modelo actual; califica más lotes y vuelve a intentarlo.`, "info");
        msg.append(d);
      }
    });
  }
});
