---
timestamp: 2026-08-09T07-26-22Z
slug: desktop-ui-index-html
---
# Critique /impeccable — Relay (desktop-ui + electron)

Method: dual-agent (A: agent-0 design review · B: agent-1 detector/browser)
Target: desktop-ui/index.html (slug: desktop-ui-index-html) · ignore.md: none
Branch: slice-b/tt-wiring · Fecha: 2026-08-09

## Design Health

| # | Heurística | Score | Hallazgo clave |
|---|---|---|---|
| 1 | Visibilidad de estado | 4 | Ring/stats/skeletons sólidos; fase "En vivo" indeterminada hasta el primer SUMMARY en bibliotecas grandes |
| 2 | Match sistema/mundo real | 4 | Español idiomático; los fallos rompen con códigos de salida ("código 1") |
| 3 | Control y libertad | 3 | "Volver" durante sync mata el proceso sin marcar cancelRequested; auth en curso no es cancelable |
| 4 | Consistencia | 3 | Dos cancelar con semántica distinta; stepper inerte que parece navegable; botón que se renombra |
| 5 | Prevención de errores | 3 | URI sin validar; nombre de playlist vacío cae a "Mis favoritos" |
| 6 | Reconocer vs recordar | 4 | Chips, summary y review recomputan todo |
| 7 | Flexibilidad/eficiencia | 3 | Sin búsqueda en listas largas (persona tiene cientos) |
| 8 | Estética minimalista | 4 | Paleta disciplinada, un acento, progresiva disclosure |
| 9 | Recuperación de errores | 2 | Errores opacos de credenciales/config sin camino accionable |
| 10 | Ayuda y docs | 1 | Cero ayuda in-app; todo vive en el README en inglés |

## Evidencia del detector (B)

- CLI: index.html y app.js limpios (exit 0). exit 2 solo por `codex-grid-background` en styles.css:46 — **falso positivo** (es una textura de puntos 0.035 alpha, no la grilla de líneas que busca la regla; además el overlay de browser no la marcó). Quirk del registro: regla declarada advisory pero sin flag `advisory: true`, por eso cuenta como primaria.
- Browser overlay (injectado en live server): 8 hallazgos — REALES: `undersized-ui-text` (badge "Recomendada" 9.5px < floor 11px), `skipped-heading` (h1 Resultados → h3 sin h2), `line-length`/`tiny-text` en #pageNote (~116 chars, 11.5px), `text-occlusion` (badge 85% cubierto por route-tile seleccionado). FALSOS POSITIVOS: `gpt-thin-border-wide-shadow` en #reviewPanel (oculto, elevation intencional en tema oscuro), `kicker-above-heading` (editorial, no aplica a SPA frameless). `codex-grid-background`: FP (ver arriba).
- Demo click-through (Playwright, modo web sin relay): 4 pasos completados, 9 playlists, review, sync 580/580, resultados — **cero errores de consola, cero page errors, cero requests fallidos**.
- Cleanup verificado: live server detenido, puertos libres, repo sin tocar por B.

## Hallazgos prioritarios (weaving A+B + auditoría de código)

1. **Trampa "Configurado" sin sesión (crítico, persona)**: app.js:372 marca Spotify "Configurado" con config pero sin token; markConnected DESHABILITA Conectar (app.js:336) contradiciendo su propio comentario (app.js:369-370). El usuario no puede reconectar; Continue se desbloquea y el sync muere con código opaco. Igual con sesión YT expirada (~1h): único camino es reiniciar la app.
2. **Logout inexistente (pedido explícito del usuario)**: no hay IPC auth:logout ni botón; sesiones/oauth solo se borran a mano. F2 lo implementa (borrado por cuenta: .session.yml, .session_source.yml, .session_target.yml, oauth.json, .ytmusic_headers.json, .cache-*).
3. **Errores opacos**: main.js:251 y app.js:433-435 muestran "El proceso terminó con código 1"; el bloqueo real (client_id/secret faltantes, PRODUCT.md:24) nunca se diagnostica. Sin ayuda in-app (H10=1) es un callejón sin salida para el público no técnico.
4. **"Volver" durante sync = kill sin marca**: app.js:954-961 mata el child sin cancelRequested → el exit resuelve como error (summary-parser.js:134-136) y la UI de fallo muta la pantalla oculta. Contradice "se conservan los resultados parciales".
5. **Review panel in-flow, bajo el fold y staleable**: index.html:305-326 renderiza tras la lista; con bibliotecas grandes queda fuera de vista; los checkboxes siguen interactivos detrás y el snapshot (app.js:168-183) no se revalida al confirmar → se puede confirmar un alcance distinto al mostrado. "Cancelar" ambiguo junto a "Volver a seleccionar".
6. **Summary "0 playlists" en modo Todo real**: selectionScope() (app.js:147-159) cae a set vacío → contradice el radio "Todo" elegido, en el punto donde se construye confianza.
7. **Auditoría de código electron (equivalente a las 9 de C:, adaptadas)**: pythonOk `|| true` (main.js:193); list:ytmusic pierde el mensaje de error (main.js:145); sync fail-open — modo desconocido o `mode:"uri"` sin uri → ¡sync completo por defecto! (main.js:279-280); sin busy-guard; sin will-quit kill; --shot relativo a CWD (main.js:94); doble whenReady (main.js:372-374); auth:start sin detalle de stderr en el error final (main.js:251). POSITIVO: per-account sessions (REQ-107) y SUMMARY contract ya resueltos; tt route con targetName bien guardado (tt-copy.js:56).
8. **Promesa de reimport no cumplida en UI**: "Exporta la lista para reintentar más tarde" (index.html:438) → el reintento es solo CLI (PRODUCT.md:34); la persona no puede actuar → final en callejón. Copy debe decir qué SÍ puede hacer el usuario.
9. **Accesibilidad**: ring con role="img" oculta el % (index.html:336); sin focus management en goTo() (app.js:245-264); route tiles role="radio" sin navegación de teclado; stepper <nav> inerte sin handlers.
10. **Menores**: badge 9.5px; #pageNote 11.5px/116 chars; h1→h3; demo con 96.5% fijo y pausa 429 teatral (app.js:890-892); timestamps sin hora (app.js:127-130); chip Tidal compartido source/target (app.js:328-329); dead code (dock--solo, btnExportTxt real, opacity inline); sin escala de spacing/type (11 tamaños hardcodeados); fuentes no embarcadas (index.html:7).

## Fortalezas

1. Copy nativo español calibrado a la persona + promesa de privacidad en los 3 momentos de ansiedad (entrada, post-auth, mid-sync).
2. Disciplina de estados de la operación peligrosa: máquina de estados ok/incidencias/cancelado/fallo, cancelación preserva parciales, log auto-expande en fallo, ring+stats modelo.
3. Token discipline rara: un acento documentado, radios con excepción explícita, sombras tintadas, motion solo transform/opacity, prefers-reduced-motion completo.

## Persona red flags

- Credenciales de app de desarrollador de Spotify invisibles hasta el fallo.
- Reimport CLI no accionable desde UI (promesa rota).
- Diagnósticos de ingeniería ("CLI OK · config Spotify OK") visibles en demo; overflow:hidden en Electron.
- Demo optimista (96.5%) vs resultados reales sin educación sobre ISRC/fuzzy/por qué faltan pistas.
- "Una playlist" (pegar URI) = lo más técnico del producto para la persona menos técnica, sin validación ni ejemplo.

## Preguntas provocativas

1. Si "nada se sube a un servidor" es la promesa central, ¿por qué es solo copy pequeña — y qué ve un usuario escéptico cuando se abre el navegador en "Conectar"?
2. ¿La UI está diseñada para su peor hora honesta (400 misses, 429 real) o para su hora demo?
3. ¿El producto apuesta a que cada usuario migra una sola vez? ¿Qué aspecto tiene un usuario repetido?
4. ¿"Una playlist" (URI) debería existir en la UI de un producto no técnico?
5. ¿Por qué la pantalla que más reasegura (resultados) muestra solo 50 misses y no ofrece reintento in-app?

## Layout 980×700

Pasa, con 2 salvedades: el stepper no es sticky (se pierde contexto en scrolls largos) y el marco demo puede "flotar" sobre el viewport. Layout JS robusto (solo class toggles, sin px por JS).

## Run notes

slug: desktop-ui-index-html · ignore: ninguno · independencia A/B: sí (subagentes aislados) · CLI detector: sí (index.html exit 0) · browser: sí (live-server + overlay inyectado, preflight mutable OK) · cleanup: live server detenido, puertos libres, temp eliminado · fallbacks: consola vía window.impeccableDetectAsync (Playwright suprime console.group), servidor estático propio para servir la app.
