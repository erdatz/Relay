#!/usr/bin/env python
"""Smoke test del prototipo demo de Relay (src-tauri/ui).

Carga index.html vía file:// en Chromium headless y verifica en
varios viewports (el rango de la ventana real: 980×700 mínimo →
1920×1080+):
- Flujo completo st (pantallas 1-4) en el mínimo y el máximo.
- Cambio de ruta (yt/tt) y previews por hash #1-#4 en los 4 viewports.
- Sin overflow horizontal en ningún paso (responsivo).
- Cero errores de consola.

Uso (desde la raíz del repo):
    .venv/Scripts/python.exe src-tauri/ui/tests/smoke-demo.py
Requiere: pip install playwright + playwright install chromium --only-shell
dentro del .venv.
"""
import pathlib
import sys
import tempfile
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[3]
URL = "file:///" + (ROOT / "src-tauri" / "ui" / "index.html").as_posix()
SHOT_DIR = pathlib.Path(tempfile.gettempdir()) / "relay-smoke"
SHOT_DIR.mkdir(exist_ok=True)

# Rango real de la ventana (lib.rs): mínimo 980×700, sin máximo.
VIEWPORTS = [(980, 700), (1180, 880), (1440, 900), (1920, 1080)]
FULL_FLOW_VPS = [(980, 700), (1920, 1080)]  # flujo completo en min y max

console_errors = []
fails = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, detail)
    if not cond:
        fails.append(name)


def no_h_overflow(page):
    """Sin scroll horizontal: el contenido no excede el ancho del viewport."""
    return page.evaluate(
        "document.documentElement.scrollWidth - document.documentElement.clientWidth <= 1"
    )


def fresh_page(browser, vp, fragment=""):
    page = browser.new_page(viewport={"width": vp[0], "height": vp[1]})
    page.on(
        "console",
        lambda m: console_errors.append(m.text) if m.type == "error" else None,
    )
    page.on("pageerror", lambda e: console_errors.append(str(e)))
    page.goto(URL + fragment)
    page.wait_for_load_state("load")
    return page


def step_visible(page, n):
    return page.locator(f'[data-step="{n}"]').is_visible()


def run_full_flow(browser, vp):
    """Pantalla connect + flujo completo st (selección → revisión → sync → resultados)."""
    tag = f"{vp[0]}×{vp[1]}"
    page = fresh_page(browser, vp)
    check(f"1a[{tag}] demo activa (pageNote)", "Prototipo" in page.locator("#pageNote").inner_text())
    check(f"1b[{tag}] pantalla 1 visible", step_visible(page, 1))
    check(f"1c[{tag}] Continuar deshabilitado", page.locator("#btnNext").is_visible()
          and page.locator("#btnNext").is_disabled())
    check(f"1d[{tag}] hint inicial", "Conecta las cuentas" in page.locator("#dockHint").inner_text())
    check(f"1e[{tag}] ruta st seleccionada",
          page.locator('.service-option.is-selected[data-picker-option="source"][data-service="spotify"]').count() == 1
          and page.locator('.service-option.is-selected[data-picker-option="target"][data-service="tidal"]').count() == 1)
    check(f"1f[{tag}] tarjetas st", page.locator("#cardSpotify").is_visible()
          and page.locator("#cardYouTube").is_hidden()
          and page.locator("#cardTidal").is_visible()
          and page.locator("#cardTidalSource").is_hidden())
    check(f"1f2[{tag}] sin overflow (connect)", no_h_overflow(page))

    page.click("#btnConnectSpotify")
    page.wait_for_timeout(1600)
    check(f"1g[{tag}] Spotify conectado",
          page.locator("#btnConnectSpotify").inner_text() == "Conectar de nuevo"
          and page.locator("#stateSpotify").get_attribute("data-state") == "on"
          and "is-on" in page.locator("#chipSpotify").get_attribute("class"))
    page.click("#btnConnectTidal")
    page.wait_for_timeout(1600)
    check(f"1h[{tag}] Tidal conectado + cuenta strip",
          page.locator("#btnConnectTidal").inner_text() == "Conectar de nuevo"
          and page.locator("#accountStrip").is_visible())
    check(f"1i[{tag}] Continuar habilitado", not page.locator("#btnNext").is_disabled())

    page.click("#btnNext")
    page.wait_for_selector("#playlistList li", timeout=5000)
    check(f"1j[{tag}] pantalla 2 con playlists", step_visible(page, 2)
          and page.locator("#playlistList li").count() > 0)
    n_total = page.locator("#playlistList li").count()

    page.click("#btnSelectNone")
    check(f"1k[{tag}] seleccionar ninguna",
          "0 playlists" in page.locator("#selectionSummaryText").inner_text()
          and page.locator("#btnNext").is_disabled())
    page.click("#btnSelectAll")
    summary = page.locator("#selectionSummaryText").inner_text()
    check(f"1l[{tag}] seleccionar todo", f"{n_total} playlists" in summary
          and not page.locator("#btnNext").is_disabled())
    check(f"1l2[{tag}] sin overflow (select)", no_h_overflow(page))

    page.click("#btnNext")
    page.wait_for_selector("#reviewPanel:not([hidden])", timeout=5000)
    check(f"1m[{tag}] modal de revisión", page.locator("#reviewPanel").is_visible()
          and len(page.locator("#reviewPlaylists").inner_text()) > 0)
    check(f"1m2[{tag}] sin overflow (modal revisión)", no_h_overflow(page))
    page.click("#btnReviewConfirm")
    check(f"1n[{tag}] pantalla 3 (sync)", step_visible(page, 3))

    page.wait_for_selector("#btnShowResults:not([hidden])", timeout=180000)
    page.click("#btnShowResults")
    check(f"1o[{tag}] pantalla 4 (results)", step_visible(page, 4)
          and page.locator("#resultBig").inner_text() != "0 / 0"
          and "pendiente" not in page.locator("#resultStatus").inner_text())
    check(f"1p[{tag}] botón nueva sincronización",
          page.locator("#btnNext").inner_text() == "Nueva sincronización")
    check(f"1p2[{tag}] sin overflow (results)", no_h_overflow(page))
    page.screenshot(path=str(SHOT_DIR / f"screen4-{vp[0]}x{vp[1]}.png"))
    page.close()


def run_routes(browser, vp):
    tag = f"{vp[0]}×{vp[1]}"
    page = fresh_page(browser, vp)

    # st → yt: cambiar el ORIGEN a YouTube Music (destino sigue Tidal).
    page.click('.service-option[data-picker-option="source"][data-service="ytmusic"]')
    check(f"2a[{tag}] ruta yt", page.locator("#cardYouTube").is_visible()
          and page.locator("#cardSpotify").is_hidden()
          and "YouTube Music" in page.locator("#connectSub").inner_text())
    page.click("#btnConnectYouTube")
    page.wait_for_timeout(1600)
    # En demo el modal YT setup es solo del modo real (initReal);
    # aquí Conectar simula la conexión directa.
    check(f"2b[{tag}] YT conectado (demo)",
          page.locator("#btnConnectYouTube").inner_text() == "Conectar de nuevo"
          and page.locator("#stateYouTube").get_attribute("data-state") == "on")

    # yt → tt: origen Tidal + destino Tidal (dos cuentas).
    page.click('.service-option[data-picker-option="source"][data-service="tidal"]')
    check(f"2d[{tag}] ruta tt", page.locator("#cardTidal").is_hidden()
          and page.locator("#cardTidalSource").is_visible()
          and page.locator("#cardTidalTarget").is_visible()
          and "origen" in page.locator("#connectSub").inner_text())
    check(f"2d2[{tag}] sin overflow (ruta tt)", no_h_overflow(page))

    # tt → ss: origen Spotify + destino Spotify (dos cuentas).
    page.click('.service-option[data-picker-option="source"][data-service="spotify"]')
    page.click('.service-option[data-picker-option="target"][data-service="spotify"]')
    check(f"2d3[{tag}] ruta ss", page.locator("#cardSpotify").is_hidden()
          and page.locator("#cardSpotifySource").is_visible()
          and page.locator("#cardSpotifyTarget").is_visible()
          and "origen" in page.locator("#connectSub").inner_text())

    # ss → ty: origen Tidal + destino YouTube Music (cuentas únicas).
    page.click('.service-option[data-picker-option="source"][data-service="tidal"]')
    page.click('.service-option[data-picker-option="target"][data-service="ytmusic"]')
    check(f"2d4[{tag}] ruta ty", page.locator("#cardTidal").is_visible()
          and page.locator("#cardYouTube").is_visible()
          and page.locator("#cardSpotifySource").is_hidden())

    # ty → ys: primero destino Spotify, luego origen YouTube Music.
    page.click('.service-option[data-picker-option="target"][data-service="spotify"]')
    page.click('.service-option[data-picker-option="source"][data-service="ytmusic"]')
    check(f"2d5[{tag}] ruta ys", page.locator("#cardYouTube").is_visible()
          and page.locator("#cardSpotify").is_visible())

    # Par inválido: con origen YouTube, el destino YouTube queda deshabilitado.
    page.click('.service-option[data-picker-option="source"][data-service="ytmusic"]')
    check(f"2d6[{tag}] ytmusic a ytmusic deshabilitado",
          page.locator('.service-option[data-picker-option="target"][data-service="ytmusic"]').is_disabled())

    # vuelta a st: origen Spotify + destino Tidal.
    page.click('.service-option[data-picker-option="source"][data-service="spotify"]')
    page.click('.service-option[data-picker-option="target"][data-service="tidal"]')
    check(f"2e[{tag}] vuelta a st", page.locator("#cardSpotify").is_visible()
          and page.locator("#cardTidalSource").is_hidden())
    page.close()


def run_hashes(browser, vp):
    tag = f"{vp[0]}×{vp[1]}"
    page = fresh_page(browser, vp, "#1")
    check(f"3a[{tag}] #1 conectado", page.locator("#btnConnectSpotify").inner_text() == "Conectar de nuevo"
          and not page.locator("#btnNext").is_disabled()
          and step_visible(page, 1))
    page.close()

    page = fresh_page(browser, vp, "#2")
    page.wait_for_selector("#playlistList li", timeout=5000)
    check(f"3b[{tag}] #2 selección con playlists", step_visible(page, 2)
          and page.locator("#playlistList li").count() > 0)
    check(f"3b2[{tag}] sin overflow (#2)", no_h_overflow(page))
    page.close()

    page = fresh_page(browser, vp, "#3")
    page.wait_for_selector("#btnShowResults:not([hidden])", timeout=180000)
    log = page.locator("#syncLog").inner_text()
    check(f"3c[{tag}] #3 sync completada", step_visible(page, 3)
          and "Sincronización completada" in log)
    page.close()

    page = fresh_page(browser, vp, "#4")
    check(f"3d[{tag}] #4 resultados", step_visible(page, 4)
          and page.locator("#resultBig").inner_text() != "0 / 0"
          and page.locator("#btnNext").inner_text() == "Nueva sincronización")
    check(f"3d2[{tag}] sin overflow (#4)", no_h_overflow(page))
    if vp == (980, 700):
        page.screenshot(path=str(SHOT_DIR / "screen4-hash4-980x700.png"))
    page.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        for vp in FULL_FLOW_VPS:
            run_full_flow(browser, vp)
        for vp in VIEWPORTS:
            run_routes(browser, vp)
            run_hashes(browser, vp)

        # ---------- Consola ----------
        check("consola sin errores", len(console_errors) == 0,
              "; ".join(console_errors[:5]))
        browser.close()

    print(f"\n{len(fails)} fallos" if fails else "\nSmoke test OK")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
