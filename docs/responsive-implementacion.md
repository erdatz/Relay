# UI responsive de ventana (R1) — resumen de implementación

> **Nota de preservación (2026-08-12):** este documento es el resumen de la sesión que implementó el
> responsive de ventana (R1). Ocupaba el nombre `docs/responsive-ui.md`, reservado para la
> investigación de técnicas responsive/fluid (ver `docs/responsive-ui.md`); se preserva aquí
> íntegro, sin cambios.

# UI responsive de ventana (R1)

Investigación y enfoque aplicado para que la UI de Relay sea fluida en todo el rango de la ventana: **980×700 (mínimo) → pantalla completa (sin máximo)**. La ventana es el viewport real: `WebviewWindowBuilder` en `src-tauri/src/lib.rs` (`inner_size`/`min_inner_size` 980×700, `resizable(true)`, `decorations(false)`).

Motor: Tauri v2 sobre WebView2 (Chromium evergreen en Windows) — CSS moderno disponible sin polyfills.

## Técnicas evaluadas

### 1. `clamp()` — tipografía y dimensiones fluidas

`clamp(MIN, PREF, MAX)` fija un valor que crece con el viewport entre un mínimo y un máximo, sin media queries. Verificado contra MDN: «Baseline: widely available… available across browsers since July 2020» (https://developer.mozilla.org/en-US/docs/Web/CSS/clamp).

- **Se aplica**: títulos (`h1` 26→34px, hero de resultados 44→64px), padding del contenido (`.screen`, `.dock`, `.titlebar`), anillo de progreso (160→200px), y los `max-width` de las columnas de contenido (720→1080px).
- Fórmula usada para tipografía: `clamp(min, <base px> + <vw slope>, max)` — la pendiente se calcula sobre el rango real (980→1920px) para que el crecimiento sea perceptible pero contenido.

### 2. Container queries

CQs permiten que un componente responda al tamaño de su contenedor, no del viewport (https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries; soporte Chromium 105+, es decir WebView2 evergreen ✓).

- **NO se aplica**: Relay es un flujo guiado de una sola columna (wizard de 4 pasos) — no hay componentes reutilizables que deban adaptarse al tamaño de un panel propio. El rango de viewport es fijo y conocido (980px+), así que los `clamp()` sobre el viewport cubren el caso con menos complejidad. Revisitar si aparecen paneles embebidos (p. ej. un split con lista + detalle).

### 3. Columnas fluidas: `max-width` + `clamp()` + centrado

El defecto detectado (QA visual): los contenedores con `max-width: 720px` fijo dejaban ~50% de la pantalla vacía a 1920×1080 (https://developer.mozilla.org/en-US/docs/Web/CSS/max-width).

- **Se aplica**: `.connect-section`, `.select-tools`, `.selection-summary`, `.route-select`, `.result-grid`, `.missing`, etc. pasan a `max-width: clamp(720px, 80vw, 1080px)` con `margin-inline: auto`. El mínimo de la ventana (980px) entrega ≈780px de contenido (≈ el diseño original de 720px + margen), y en pantallas grandes el tope de 1080px mantiene la **longitud de línea legible** (la guía tipográfica recomienda ~45–90 caracteres por línea; ver unidad `ch` en https://developer.mozilla.org/en-US/docs/Web/CSS/length).
- Excepción: `.connect-grid` (tarjeta → flecha → tarjeta) crece menos (tope 900px) — tarjetas de proveedor muy anchas se ven estiradas.

### 4. Unidades de viewport: `dvh` y alto disponible

`dvh` = dynamic viewport height (sigue el alto visible real, clave en webviews; https://developer.mozilla.org/en-US/docs/Web/CSS/length — soporte Chrome 108+).

- **Ya se usaba** en `.desktop { height: 100dvh }` y en los modales (`max-height: min(620px, calc(100dvh - 64px))` + `overflow-y: auto`). Correcto: a 700px de alto el contenido interno scrollea, nunca la ventana.
- `.app-body { min-height: 480px; overflow-y: auto }` sigue siendo el piso del contenido con scroll interno para ventanas chicas.

### 5. Overflow horizontal

- El `scrollWidth` del documento debe ser ≤ `clientWidth` (chequeo del smoke test en los 4 viewports). Reglas clave: `box-sizing: border-box` global (ya presente), `min-width: 0` implícito en los grids flexibles, y `overflow: hidden` en `body`/`.desktop` (https://developer.mozilla.org/en-US/docs/Web/CSS/overflow).
- `scrollbar-width: thin` + `scrollbar-color` ya presentes en `.app-body` (https://developer.mozilla.org/en-US/docs/Web/CSS/scrollbar-width).

### 6. Grids: `repeat()` + `1fr` con cierres conocidos

`grid-template-columns: repeat(3, 1fr)` (rutas) y `repeat(4, 1fr)` (estadísticas de resultados) con contenedor fluido: las tarjetas crecen con el ancho sin cambiar el número de columnas — correcto porque la cuenta de ítems es conocida (3 rutas, 4 stats). `auto-fit`/`auto-fill` (https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_grid_layout/Grid_layout_using_named_grid_lines / `repeat()`) **no aporta** acá: el número de columnas no depende de la cantidad de ítems.

## Qué NO se aplicó y por qué

| Técnica | Decisión | Razón |
|---|---|---|
| Container queries | No | Flujo de una columna, sin componentes que respondan a su propio contenedor; el viewport ES el contenedor |
| `auto-fit`/`auto-fill` en grids | No | Conteo de columnas fijo y conocido (3 rutas, 4 stats) |
| Media queries nuevas | No | El rango de la ventana es fijo (980px+): los `clamp()` cubren todo el rango; las media queries a 720px existentes son solo para el prototipo en navegador estrecho |
| Lista de playlists en 2 columnas | No | Las listas de selección escanean mejor en una columna (checkbox + nombre + conteo); el ancho fluido ya aprovecha el espacio |

## Cambios aplicados

1. `src-tauri/src/lib.rs` — `inner_size` inicial 1180×880 → **980×700** (el mínimo).
2. `src-tauri/ui/styles.css` — bloque «Responsive de ventana (R1)» al final del archivo: padding fluido (`.screen`, `.dock`, `.titlebar`), columnas de contenido `clamp(720px, 80vw, 1080px)` centradas, tipografía fluida (`h1`, hero de resultados), anillo de sync fluido, `.connect-grid` con tope propio de 900px. Las cabeceras (`.screen__head`) y el selector de rutas (`.route-select`) comparten el mismo clamp de las columnas para que sus bordes izquierdos alineen con el contenido centrado en pantallas grandes.
3. Modales (`.review-panel`, `.yt-setup`): ya eran fluidos (`width: min()`, `max-height` con `dvh`, scroll interno) — sin cambios.
4. `PRODUCT.md` — actualizada la descripción del tamaño de ventana.
5. `src-tauri/ui/tests/smoke-demo.py` — parametrizado por viewport (980×700, 1180×880, 1440×900, 1920×1080) con detección de overflow horizontal y flujo completo en mínimo y máximo.

## Verificación

- `node --check` en todos los módulos JS.
- `npx vitest run` (128 tests de lógica pura).
- Smoke test demo en los 4 viewports: flujo completo st, rutas yt/tt, previews por hash, modales, sin errores de consola ni overflow.
- QA visual (screenshots + revisión) en 980×700 y 1920×1080.
