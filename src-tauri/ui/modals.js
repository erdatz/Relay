/* ============================================================
   Relay - modals.js
   Diálogos: review (resumen antes de sincronizar) y setup de
   YouTube Music (OAuth Desktop + cookie manual). Incluye las
   trampas de foco Tab (a11y) — antes duplicadas verbatim en los
   dos paneles, ahora un único helper compartido.
   ============================================================ */

"use strict";

/* ---------- Review ---------- */

function openReview() {
  if (state.syncStarting || !reviewScopeReady()) return;
  const summary = Selection.selectionScope({
    route: state.route,
    real: REAL,
    stMode: state.stMode,
    selected: state.selected,
    ttSource: state.ttSource,
    ttSourcePlaylists: state.ttSourcePlaylists,
    favoritesSentinel: TT_SOURCE_FAVORITES,
    demoData: DemoData,
    demoFavorites: DemoData.TIDAL_FAVORITES,
  });
  const route = ROUTES[state.route];
  const SERVICE_LABELS = { spotify: "Spotify", ytmusic: "YouTube Music", tidal: "Tidal" };
  const accountCopy = state.route === "tt" || state.route === "ss";
  $("reviewRoute").textContent = route.label;
  $("reviewOrigin").textContent = accountCopy
    ? `Cuenta origen de ${SERVICE_LABELS[route.source]}`
    : SERVICE_LABELS[route.source];
  $("reviewDestination").textContent = accountCopy
    ? `Cuenta destino de ${SERVICE_LABELS[route.target]}`
    : SERVICE_LABELS[route.target];
  $("reviewPlaylists").textContent = Selection.scopeLabel(summary);
  $("reviewSongs").textContent = summary.songs ? `${summary.songs.toLocaleString("es-ES")} canciones` : "Se calculará durante la sincronización";
  const targetRowShown = accountCopy || state.route === "ts" || state.route === "ys" || state.route === "ty" || state.route === "sy";
  $("reviewTargetRow").hidden = !targetRowShown;
  $("reviewTarget").textContent = Selection.ttTargetLabel({
    real: REAL,
    ttTargetMode: state.ttTargetMode,
    ttTargetName: state.ttTargetName,
    playlistName: state.playlistName,
  });
  $("reviewBackdrop").hidden = false;
  $("reviewPanel").hidden = false;
  $("reviewPanel").setAttribute("tabindex", "-1");
  $("reviewPanel").focus();
  state.reviewOpen = true;
}

function closeReview() {
  $("reviewPanel").hidden = true;
  $("reviewBackdrop").hidden = true;
  state.reviewOpen = false;
  $("btnNext").focus();
}

function confirmReview() {
  if (state.syncStarting || !state.reviewOpen || !reviewScopeReady()) return;
  state.syncStarting = true;
  closeReview();
  goTo(3);
  startSync();
  state.syncStarting = false;
}

$("btnReviewCancel").addEventListener("click", closeReview);
$("btnReviewBack").addEventListener("click", closeReview);
$("btnReviewConfirm").addEventListener("click", confirmReview);
$("reviewBackdrop").addEventListener("click", closeReview);
$("reviewPanel").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeReview();
    return;
  }
  trapTabFocus($("reviewPanel"), event);
});

/* ---------- Conexión YouTube Music ----------
   Flujo principal: inicio de sesión con Google en una ventana de la propia
   app (método de zuno: webview + cookie de sesión, acceso completo). La
   cookie manual y el OAuth de escritorio quedan como opciones avanzadas. */
let ytSetupBusy = false;
let ytOAuthBusy = false;
let ytLoginBusy = false;

function openYtSetupModal() {
  const panel = $("ytSetupPanel");
  $("ytCookieInput").value = "";
  $("btnYtSetupSave").disabled = true;
  $("ytAdvanced").open = false;
  setYtOAuthBusy(false);
  setYtLoginBusy(false);
  setYtSetupStatus("");
  $("ytSetupBackdrop").hidden = false;
  panel.hidden = false;
  panel.setAttribute("tabindex", "-1");
  panel.focus();
}

function closeYtSetupModal() {
  if (ytOAuthBusy && REAL) adapter.ytmusicOAuthCancel().catch(() => {});
  if (ytLoginBusy && REAL) adapter.ytmusicLoginCancel().catch(() => {});
  ytOAuthBusy = false;
  ytLoginBusy = false;
  $("ytSetupPanel").hidden = true;
  $("ytSetupBackdrop").hidden = true;
  $("btnConnectYouTube").focus();
}

function setYtSetupStatus(msg, kind) {
  const st = $("ytSetupStatus");
  const wrap = $("ytSetupStatusWrap");
  st.textContent = msg;
  wrap.hidden = !msg;
  if (msg) wrap.dataset.kind = kind || "neutral";
  else delete wrap.dataset.kind;
}

function setYtOAuthBusy(busy) {
  ytOAuthBusy = busy;
  const button = $("btnYtOAuthStart");
  button.disabled = busy;
  button.textContent = busy ? "Esperando confirmación…" : "Continuar con Google";
  $("btnYtOAuthCancel").hidden = !busy;
  $("ytOAuthCard").dataset.busy = String(busy);
}

function setYtLoginBusy(busy) {
  ytLoginBusy = busy;
  const button = $("btnYtLoginStart");
  button.disabled = busy;
  button.textContent = busy ? "Esperando confirmación…" : "Iniciar sesión con Google";
  $("btnYtLoginCancel").hidden = !busy;
  $("ytLoginCard").dataset.busy = String(busy);
}

async function startYtWebviewLogin() {
  if (ytLoginBusy) return;
  setYtLoginBusy(true);
  setYtSetupStatus("Se abrió la ventana de Google. Inicia sesión y elige la cuenta.", "busy");

  let res;
  try {
    res = await adapter.ytmusicLoginStart();
  } catch (err) {
    res = { ok: false, error: err && err.message ? err.message : String(err) };
  }

  if (res.ok) {
    setYtSetupStatus("Cuenta conectada. Preparando tu biblioteca…", "ok");
    try {
      await refreshEnv();
    } catch {
      // El estado visible ya confirma la conexión.
    }
    applyEnvToConnect();
    markConnected("ytmusic", res.label || "Conectado con Google");
    $("dockHint").textContent = "";
    setYtLoginBusy(false);
    setTimeout(closeYtSetupModal, REDUCED ? 0 : 320);
    return;
  }

  setYtLoginBusy(false);
  if (res.cancelled) {
    setYtSetupStatus("Conexión cancelada. No se guardó ningún acceso.");
    return;
  }
  setYtSetupStatus(res.error || "No se pudo completar la conexión con Google.", "error");
}

async function cancelYtWebviewLogin() {
  if (!ytLoginBusy) return;
  if (REAL) {
    try { await adapter.ytmusicLoginCancel(); } catch { /* La ventana también se cierra sola. */ }
  }
  setYtLoginBusy(false);
  setYtSetupStatus("Conexión cancelada. No se guardó ningún acceso.");
}

async function startYtOAuth() {
  if (ytOAuthBusy) return;
  setYtOAuthBusy(true);
  setYtSetupStatus("Se abrió tu navegador. Elige una cuenta y autoriza el acceso de solo lectura.", "busy");

  let res;
  try {
    res = await adapter.ytmusicOAuthStart();
  } catch (err) {
    res = { ok: false, error: err && err.message ? err.message : String(err) };
  }

  if (res.ok) {
    setYtSetupStatus("Cuenta conectada. Preparando tu biblioteca…", "ok");
    try {
      await refreshEnv();
    } catch {
      // El estado visible ya confirma la conexión.
    }
    applyEnvToConnect();
    markConnected("ytmusic", res.label || "Conectado con Google");
    $("dockHint").textContent = "";
    setYtOAuthBusy(false);
    setTimeout(closeYtSetupModal, REDUCED ? 0 : 320);
    return;
  }

  setYtOAuthBusy(false);
  if (res.cancelled) {
    setYtSetupStatus("Conexión cancelada. No se guardó ningún acceso.");
    return;
  }
  if (res.code === "oauth_not_configured") $("ytAdvanced").open = true;
  setYtSetupStatus(res.error || "No se pudo completar la conexión con Google.", "error");
}

async function cancelYtOAuth() {
  if (!ytOAuthBusy) return;
  if (REAL) {
    try { await adapter.ytmusicOAuthCancel(); } catch { /* El flujo también se cancela al cerrar. */ }
  }
  setYtOAuthBusy(false);
  setYtSetupStatus("Conexión cancelada. No se guardó ningún acceso.");
}

async function saveYtSetup() {
  if (ytSetupBusy) return;
  const cookieValue = YtSetup.extractCookieValue($("ytCookieInput").value);
  if (!cookieValue) return;
  // Validación temprana sin Python: ytmusicapi exige __Secure-3PAPISID para
  // recalcular el SAPISIDHASH (sapisid_from_cookie); sin él la sesión falla
  // en el backend con un mensaje confuso.
  if (!YtSetup.isYtAuthCookie(cookieValue)) {
    setYtSetupStatus("Esa cookie no parece de una sesión autenticada de YouTube (falta __Secure-3PAPISID). Revisa que tengas la sesión iniciada en YouTube Music y copia el valor de una petición a music.youtube.com/youtubei.", "error");
    return;
  }
  // X-Goog-AuthUser va fijo en 0 (cuenta única; ytmusicapi solo exige que el
  // header exista). El authorization se genera con el marcador SAPISIDHASH:
  // ytmusicapi lo recalcula real en cada request (el valor no importa).
  const block = YtSetup.buildYtCookieBlock(cookieValue);
  ytSetupBusy = true;
  const btn = $("btnYtSetupSave");
  btn.disabled = true;
  setYtSetupStatus("Guardando y verificando la conexión manual…", "busy");
  let res;
  try {
    res = await adapter.ytmusicSetup(block);
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  }
  if (res.ok) {
    try {
      await refreshEnv();
    } catch {
      // El chequeo de entorno falló: dejar la UI en el estado actual.
    }
    applyEnvToConnect();
    if (envState && envState.ytmusicOk) markConnected("ytmusic", "Conexión manual");
    closeYtSetupModal();
    $("dockHint").textContent = "";
  } else {
    const detail = res.detail ? ` ${res.detail}` : "";
    setYtSetupStatus(
      res.error ? `${res.error}${detail}` : "No se pudo verificar la conexión manual.",
      "error"
    );
    btn.disabled = false;
  }
  ytSetupBusy = false;
}

$("ytCookieInput").addEventListener("input", (e) => {
  $("btnYtSetupSave").disabled = !e.target.value.trim() || ytSetupBusy;
});

$("btnYtOAuthStart").addEventListener("click", startYtOAuth);
$("btnYtOAuthCancel").addEventListener("click", cancelYtOAuth);
$("btnYtLoginStart").addEventListener("click", startYtWebviewLogin);
$("btnYtLoginCancel").addEventListener("click", cancelYtWebviewLogin);
$("btnYtSetupSave").addEventListener("click", saveYtSetup);
$("btnYtSetupClose").addEventListener("click", closeYtSetupModal);
$("ytSetupBackdrop").addEventListener("click", closeYtSetupModal);

/* "Abrir YouTube Music": abre el navegador del sistema en music.youtube.com
   (el handler shell:openExternal solo permite esa URL). */
$("btnYtSetupOpen").addEventListener("click", () => {
  if (REAL) {
    adapter.openExternal("https://music.youtube.com");
  } else {
    window.open("https://music.youtube.com", "_blank");
  }
});
$("ytSetupPanel").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeYtSetupModal();
    return;
  }
  trapTabFocus($("ytSetupPanel"), event);
});

/* ---------- Configuración de Spotify ----------
   Se abre desde realAuth (render-connect) cuando faltan credenciales
   reales (vacías o placeholders de ejemplo). Guarda vía
   spotify_configure — el backend escribe la sección spotify: de
   config.yml — y reanuda el flujo de conexión que la abrió. */
let spotifySetupBusy = false;
let spotifySetupOnSaved = null;

function openSpotifySetupModal(onSaved) {
  spotifySetupBusy = false;
  spotifySetupOnSaved = onSaved || null;
  const panel = $("spotifySetupPanel");
  $("spotifyClientIdInput").value = "";
  $("spotifyClientSecretInput").value = "";
  $("spotifyClientSecretInput").type = "password";
  $("spotifyUsernameInput").value = (envState && envState.spotifyUsername) || "";
  $("btnSpotifySetupSave").disabled = true;
  setSpotifySetupStatus("");
  $("spotifySetupBackdrop").hidden = false;
  panel.hidden = false;
  panel.setAttribute("tabindex", "-1");
  panel.focus();
}

function closeSpotifySetupModal() {
  $("spotifySetupPanel").hidden = true;
  $("spotifySetupBackdrop").hidden = true;
  spotifySetupOnSaved = null;
}

function setSpotifySetupStatus(msg, kind) {
  const st = $("spotifySetupStatus");
  const wrap = $("spotifySetupStatusWrap");
  st.textContent = msg;
  wrap.hidden = !msg;
  if (msg) wrap.dataset.kind = kind || "neutral";
  else delete wrap.dataset.kind;
}

async function saveSpotifySetup() {
  if (spotifySetupBusy) return;
  const error = SpotifySetup.validateSpotifyCredentials({
    clientId: $("spotifyClientIdInput").value,
    clientSecret: $("spotifyClientSecretInput").value,
    username: $("spotifyUsernameInput").value,
  });
  if (error) {
    setSpotifySetupStatus(error, "error");
    return;
  }
  spotifySetupBusy = true;
  const btn = $("btnSpotifySetupSave");
  btn.disabled = true;
  setSpotifySetupStatus("Guardando configuración…", "busy");
  let res;
  try {
    res = await adapter.spotifyConfigure({
      client_id: $("spotifyClientIdInput").value.trim(),
      client_secret: $("spotifyClientSecretInput").value.trim(),
      username: $("spotifyUsernameInput").value.trim(),
    });
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  }
  if (res.ok) {
    try {
      await refreshEnv();
    } catch {
      // El chequeo de entorno falló: realAuth vuelve a chequear al continuar.
    }
    applyEnvToConnect();
    const onSaved = spotifySetupOnSaved;
    closeSpotifySetupModal();
    if (onSaved) onSaved();
  } else {
    setSpotifySetupStatus(res.error || "No se pudo guardar la configuración.", "error");
    spotifySetupBusy = false;
    btn.disabled = false;
  }
}

$("btnSpotifySetupSave").addEventListener("click", saveSpotifySetup);
$("btnSpotifySetupClose").addEventListener("click", closeSpotifySetupModal);
$("spotifySetupBackdrop").addEventListener("click", closeSpotifySetupModal);
$("btnSpotifySetupOpen").addEventListener("click", () => {
  if (REAL) {
    adapter.openExternal("https://developer.spotify.com/dashboard");
  } else {
    window.open("https://developer.spotify.com/dashboard", "_blank");
  }
});

/* Copiar Redirect URI de Spotify con 1 clic */
const copyRedirectBtn = $("btnCopyRedirectUri");
if (copyRedirectBtn) {
  copyRedirectBtn.addEventListener("click", async () => {
    const uriEl = $("spotifyRedirectUri");
    const uri = uriEl ? uriEl.textContent.trim() : "http://127.0.0.1:8888/callback";
    try {
      await navigator.clipboard.writeText(uri);
      const prev = copyRedirectBtn.textContent;
      copyRedirectBtn.textContent = "¡Copiado!";
      copyRedirectBtn.classList.add("btn--copied");
      setTimeout(() => {
        copyRedirectBtn.textContent = prev;
        copyRedirectBtn.classList.remove("btn--copied");
      }, 2000);
    } catch {
      // fallback si clipboard API no está permitida
    }
  });
}

/* Mostrar/ocultar Client Secret */
const toggleSecretBtn = $("btnToggleSecret");
if (toggleSecretBtn) {
  toggleSecretBtn.addEventListener("click", () => {
    const input = $("spotifyClientSecretInput");
    if (!input) return;
    const isPassword = input.type === "password";
    input.type = isPassword ? "text" : "password";
    toggleSecretBtn.setAttribute("aria-pressed", String(isPassword));
  });
}

$("spotifySetupPanel").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeSpotifySetupModal();
    return;
  }
  trapTabFocus($("spotifySetupPanel"), event);
});
["spotifyClientIdInput", "spotifyClientSecretInput", "spotifyUsernameInput"].forEach((id) => {
  $(id).addEventListener("input", (e) => {
    $("btnSpotifySetupSave").disabled = !e.target.value.trim() || spotifySetupBusy;
  });
});

/* ---------- Trampa de foco compartida ----------
   Tab cicla dentro del diálogo (a11y). Antes este bloque estaba
   duplicado verbatim en reviewPanel y ytSetupPanel. */
function trapTabFocus(panel, event) {
  if (event.key !== "Tab") return;
  const focusables = panel.querySelectorAll(
    "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])"
  );
  if (!focusables.length) return;
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
