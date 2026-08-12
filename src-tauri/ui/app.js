/* ============================================================
   Relay - app.js (punto de entrada)
   Detecta el shell (window.relay = RealAdapter) o construye el
   DemoAdapter, y arranca el init del modo correspondiente.

   El resto de la lógica vive en módulos por responsabilidad
   (render-*, modals, navigation) y en los módulos puros
   (selection, sync-request, sync-log, summary-parser, ...).
   ============================================================ */

"use strict";

const adapter = window.relay || DemoAdapter.createDemoAdapter({
  demoData: DemoData,
  favoritesSentinel: TT_SOURCE_FAVORITES,
  reduced: REDUCED,
});
const REAL = adapter.mode === "real";

/* ---------- Init ---------- */
if (REAL) {
  // En la app la ventana ES el shell: sin marco fingido ni fondo de demo.
  initReal();
} else {
  $("pageNote").textContent = "Prototipo de UI. Interacción simulada con datos de ejemplo. No conecta cuentas reales.";
  initDemo();
  selectRoute("st");
  updateDock();

  /* Vista previa por hash (solo demo): #N[-ruta] */
  (function initFromHash() {
    const parts = location.hash.replace("#", "").split("-");
    const n = parseInt(parts[0], 10);
    const route = parts[1] || "st";
    if (!Number.isInteger(n) || n < 1 || n > 4) return;
    selectRoute(ROUTES[route] ? route : "st");
    if (n >= 1) ROUTES[state.route].connect.forEach((s) => markConnected(s));
    if (n >= 2) {
      state.played = true;
      if (state.route === "tt") goTo(2);
      else {
        loadPlaylists();
        goTo(2);
      }
    }
    if (n >= 3) {
      Selection.playlistDataFor(state.route, DemoData).forEach((p) => state.selected.add(p.id));
      goTo(3);
      startSyncDemo();
    }
    if (n === 4) {
      Selection.playlistDataFor(state.route, DemoData).forEach((p) => state.selected.add(p.id));
      state.syncDone = true;
      goTo(4);
    }
  })();
}
