# UI responsive/fluid para Relay (Tauri v2 + WebView2)

Investigación sobre técnicas modernas de diseño responsive/fluid para la UI de una app de
escritorio basada en webview, verificada contra fuentes primarias el 2026-08-12: MDN Web Docs,
especificaciones CSSWG/W3C (drafts.csswg.org, html.spec.whatwg.org, w3.org), web.dev, caniuse y
documentación de Microsoft para WebView2. Cada afirmación cita su URL. Las afirmaciones que **no**
se pudieron confirmar en una fuente primaria están marcadas como `UNVERIFIED` (y la regla práctica
es no basarse en ellas).

> Nota: una implementación de referencia de estas técnicas ya se aplicó al repo (bloque
> «Responsive de ventana (R1)» en `src-tauri/ui/styles.css`); su resumen vive en
> `docs/responsive-implementacion.md`. Este documento es la investigación que la fundamenta.

## Contexto del proyecto (relevado del repo)

- App Tauri v2 en Windows, motor WebView2 (Chromium evergreen). La ventana se crea con
  `inner_size(980, 700)` y `min_inner_size(980, 700)` sin máximo (`src-tauri/src/lib.rs:180-181`):
  el rango real de viewport es **980px → fullscreen**.
- Frontend CSS plano, sin bundler ni preprocesador (`docs/adr/0001-frontend-scripts-clasicos-umd-dual.md`).
- `src-tauri/ui/styles.css` (1508 líneas): shell `.desktop` (100dvh) + `.titlebar` (44px fijos) +
  `.app-body` (scroll interno `overflow-y: auto`) + `.stepper` sticky + 4 `.screen` + `.dock` sticky.
  El contenido estaba anclado a columnas `max-width: 720px` / `560px` centradas, con dos
  `@media (max-width: 720px)` (`styles.css:1090,1489`).
- **Hallazgo clave**: las media queries a 720px **nunca se disparan en producción** — el mínimo de
  la ventana es 980px, así que solo aplican al prototipo demo en navegador angosto. La app no tenía
  ninguna estrategia responsive para su rango real.

## 0. Motor y soporte: WebView2 (verificación 2026-08-12)

- El runtime WebView2 es evergreen: se actualiza automáticamente a la última versión (aunque un
  usuario/IT puede bloquear la actualización) ([WebView2 versioning — Microsoft Learn](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/versioning)).
- Release notes (fecha de verificación): el último Release SDK es **1.0.4129.50 ↔ Runtime 151**
  (3 ago 2026) y el prerelease apunta a **Runtime 152**; las versiones del runtime se corresponden
  con las de Microsoft Edge/Chromium ("requires the WebView2 Runtime that ships with Microsoft
  Edge version 151.0.4126.0 or higher"), y desde v152 el runtime pasa a cadencia quincenal
  alineada con Edge ([WebView2 Release Notes — Microsoft Learn](https://learn.microsoft.com/en-us/microsoft-edge/webview2/release-notes/)).
- `tauri.conf.json` no fija `webviewInstallMode` → la app corre sobre el runtime evergreen del
  sistema: un "~130" es una máquina con actualizaciones bloqueadas; un equipo actual está en ~151.
- Conclusión de soporte: **todas** las técnicas de este documento son baseline en Chromium ≥108
  (muy por debajo del mínimo 130 y del actual 151). Sin gaps, sin `@supports` necesario:

| Feature | Primer soporte completo (Chrome/Edge) | Fuente |
|---|---|---|
| `clamp()` / `min()` / `max()` | 79 / 79 | [caniuse css-math-functions](https://caniuse.com/css-math-functions) |
| Container queries (size) | 106 (105 parcial) / 106 | [caniuse css-container-queries](https://caniuse.com/css-container-queries) |
| `dvh`/`svh`/`lvh` | 108 / 108 | [caniuse viewport-unit-variants](https://caniuse.com/viewport-unit-variants) |
| `scrollbar-gutter` | 94 / 94 | [caniuse scrollbar-gutter](https://caniuse.com/mdn-css_properties_scrollbar-gutter) |
| `scrollbar-width`/`scrollbar-color` | 121 / 121 | [caniuse css-scrollbar](https://caniuse.com/css-scrollbar) |
| CSS Grid + `auto-fit`/`auto-fill` | 57 / 16 | [caniuse css-grid](https://caniuse.com/css-grid) |
| `position: sticky` (completo) | 91 / 91 | [caniuse css-sticky](https://caniuse.com/css-sticky) |
| `<dialog>` + `::backdrop` | 37 / 79 | [caniuse dialog](https://caniuse.com/dialog) |

## 1. Tipografía fluida: `clamp()`, `cqi`, `cqw`

### Cómo funciona `clamp()`

- `clamp(MIN, VAL, MAX)` se resuelve como `max(MIN, min(VAL, MAX))`: fija un valor preferido con
  piso y techo. Permite tamaños que crecen con el viewport sin media queries ("It has the same
  effect as the code in Fluid Typography but in one line, and without the use of media queries")
  ([MDN clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp)). Especificación:
  [CSS Values and Units L4 §funcdef-clamp](https://drafts.csswg.org/css-values-4/#funcdef-clamp).
- Patrón documentado por MDN para tipo fluido: `font-size: clamp(1.8rem, 2.5vw, 2.8rem)` — el
  término medio en `vw` escala con el ancho, los extremos en `rem` acotan; y para limitar el largo
  de línea: `width: min(1000px, calc(70% + 100px))` ([MDN clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp)).
- Patrón reforzado por web.dev: **anclar el término medio a `rem`** — `clamp(2rem, 1rem + 3vw, 3rem)` —
  porque un `vw` puro "is the same size regardless of zoom": el término `rem` le da al cálculo un
  punto de referencia relativo al tamaño de fuente raíz, que responde al zoom de texto y a las
  preferencias de tamaño de fuente del usuario ([web.dev Learn CSS: Functions](https://web.dev/learn/css/functions)).
  La fórmula recomendada queda `clamp(mín-rem, rem + vw, máx-rem)` con máx ≥ 2× mín (regla MDN abajo).
- `UNVERIFIED`: una regla de "tope de contribución vw (p. ej. 25% del viewport)" — no existe en
  css-values-4, MDN ni web.dev. El único límite cuantitativo documentado es la regla 2× de MDN.

### Accesibilidad / zoom (regla obligatoria)

- MDN, sección Accessibility de `clamp()`: al usarlo para texto, el **máximo debe ser una unidad
  relativa no menor al doble del mínimo** — `clamp(1rem, 2.5vw, 2rem)` — "This helps to ensure that
  text size can scale to at least 200% if the page is zoomed"
  ([MDN clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp)).
- La base es WCAG 1.4.4 Resize Text (AA): "text can be resized without assistive technology up to
  200 percent without loss of content or functionality"
  ([Understanding SC 1.4.4 — W3C](https://www.w3.org/WAI/WCAG21/Understanding/resize-text.html)).
  Bajo zoom de página completo todo escala uniformemente (vw incluido); el riesgo real es el zoom
  de solo texto, que el término `rem` cubre y el `vw` puro no ([web.dev Learn CSS: Functions](https://web.dev/learn/css/functions)).
- Las longitudes absolutas (`px`) no escalan con las preferencias de tamaño de fuente del usuario;
  MDN recomienda unidades relativas (`em`/`rem`) para `font-size`
  ([MDN <length> — nota de accesibilidad](https://developer.mozilla.org/en-US/docs/Web/CSS/length)).
  En `styles.css` los tokens de tipo (`--text-base: 14px` … `--text-hero: 56px`, `styles.css:38-45`)
  eran px fijos: el cuerpo puede quedarse en rem, pero los tamaños display son los candidatos a fluidez.

### `cqi`/`cqw` y cuándo usarlos

- `cqi` = 1% del inline size del query container; `cqw` = 1% del ancho (en escritura horizontal,
  `cqi` ≡ `cqw`). **Si no hay un contenedor elegible, la unidad cae a la unidad de small viewport
  (`sv*`)** ([MDN <length> — container query length units](https://developer.mozilla.org/en-US/docs/Web/CSS/length),
  [MDN CSS container queries](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries)).
- MDN documenta tipografía basada en contenedor, p. ej. dentro de un `@container`:
  `font-size: max(1.5em, 1.23em + 2cqi)` ([MDN CSS container queries](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries)).
- **vw vs cqi en esta app**: el viewport mínimo es conocido (980px), así que `vw` es predecible
  (1vw ∈ 9.8px…19.2px entre 980px y 1920px). `cqi` solo aporta cuando el tamaño del contenedor es
  independiente del viewport (p. ej. un panel redimensionable). Para la arquitectura de una
  columna centrada, `vw` es la unidad correcta y simple.

### Media queries vs fluid type

- Para *tipo y spacing*, `clamp()` reemplaza breakpoints: MDN lo presenta como sustituto directo
  de las media queries de tipografía ([MDN clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp)).
  Las media queries siguen siendo la herramienta para *cambios de layout* (columnas, densidad).

## 2. Container queries

### Semántica

- Hogar especificativo actual: `@container`, `container-type` y las unidades `cq*` se definen en
  **CSS Conditional Rules Module Level 5** (CSS Containment L3 quedó como placeholder)
  ([css-conditional-5 §container-queries](https://drafts.csswg.org/css-conditional-5/#container-queries),
  [css-conditional-5 §container-lengths](https://drafts.csswg.org/css-conditional-5/#container-lengths)).
- `container-type: inline-size` crea un contexto de contención consultable por ancho (aplica
  layout, style e inline-size containment); `container-type: size` consulta ambas dimensiones pero
  **colapsa el contenedor si sus dos ejes no tienen tamaño definido por contexto o explícito**;
  `normal` no es consultable por tamaño ([MDN CSS container queries](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries),
  [MDN container-type](https://developer.mozilla.org/en-US/docs/Web/CSS/container-type)).
- Las queries de tamaño **miden el content box** del contenedor
  ([MDN @container](https://developer.mozilla.org/en-US/docs/Web/CSS/@container)).
- Se pueden nombrar (`container-name`) y anidar (no se puede targetear más de un contenedor en una
  query; se anida) ([MDN @container](https://developer.mozilla.org/en-US/docs/Web/CSS/@container)).
- El caso de uso canónico: componentes reutilizables que se adaptan al ancho donde están colocados,
  "without needing to know specifically where it will be placed each time"
  ([MDN CSS container queries](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries)).
- MDN documenta el fallback sin soporte: grid + media query de viewport
  ([MDN CSS container queries](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries)).

### Limitaciones y guardas

- **Sin contenedor elegible**: las condiciones `@container` simplemente no matchean y las unidades
  `cq*` caen silenciosamente a `sv*`. El spec recomienda definir el valor fuera de la query y
  aplicarlo dentro de un guard `@container (inline-size >= 0px) { … }`
  ([css-conditional-5 §container-lengths](https://drafts.csswg.org/css-conditional-5/#container-lengths)).
- **Unidades por eje**: `cqi` y `cqb` pueden resolver contra contenedores distintos (cada eje elige
  su ancestro elegible más cercano); `cqmin`/`cqmax` comparan valores de contenedores posiblemente
  distintos. Además, el contenedor mismo no puede dimensionarse con sus propias unidades (nunca es
  su propio ancestro) ([css-conditional-5 §container-lengths](https://drafts.csswg.org/css-conditional-5/#container-lengths)).
- **`em` dentro de condiciones**: en una query de contenedor, `em` es relativo al `font-size`
  **del contenedor**, no de la raíz — cuidado al mezclar breakpoints en `em` entre contenedores
  con tamaños de fuente distintos ([css-conditional-5 §container-type](https://drafts.csswg.org/css-conditional-5/#container-type)).

### ¿Container queries o media queries para esta app?

- La regla práctica que emerge de las fuentes: las **media queries consultan el viewport**; las
  **container queries consultan un ancestro con tamaño propio**. El spec lo enmarca como: media
  queries consultan "aspects of the user agent or device environment… (such as viewport
  dimensions)", container queries "aspects of elements within the document (such as box
  dimensions)" ([css-conditional-5 §container-queries](https://drafts.csswg.org/css-conditional-5/#container-queries)).
- En Relay, el layout es una columna centrada cuyo ancho **es** función directa del viewport (mínimo
  980px): media queries de viewport y grid fluido cubren el 100% de los casos reales. Container
  queries agregan valor solo si mañana un panel se vuelve independiente (p. ej. lista de resultados
  redimensionable junto a un detalle). **No aplicarlas por moda** — ver Recomendación 8.

## 3. Layout fluido: grid, flex y el riesgo de estirar

### Grid: `minmax()`, `auto-fit`/`auto-fill`

- `minmax(min, max)` define un rango de track; si `max < min`, se ignora `max`; un valor `fr` **no
  es válido como mínimo** (solo como máximo, donde fija el factor flexible)
  ([MDN grid-template-columns](https://developer.mozilla.org/en-US/docs/Web/CSS/grid-template-columns),
  [CSS Grid L2 §track-sizing](https://drafts.csswg.org/css-grid-2/#track-sizing)).
- `repeat(auto-fill, …)` repite "the largest number of repetitions that does not cause overflow";
  `repeat(auto-fit, …)` se comporta igual **pero colapsa los tracks vacíos tras colocar los items**
  ("any empty repeated tracks are collapsed") — `auto-fit` es el que evita huecos al final de la
  fila ([MDN repeat()](https://developer.mozilla.org/en-US/docs/Web/CSS/repeat),
  [CSS Grid L2 §repeat-notation](https://drafts.csswg.org/css-grid-2/#repeat-notation)).
- Patrón de tarjetas: `grid-template-columns: repeat(auto-fit, minmax(260px, 1fr))` — cada tarjeta
  tiene un piso (~260px) y crece con `1fr`; las columnas aumentan con el ancho disponible.

### Flex: el piso de min-content (causa #1 de overflow horizontal)

- "By default flex items don't shrink below their min-content size. To change this, set the item's
  min-width or min-height" ([MDN flex](https://developer.mozilla.org/en-US/docs/Web/CSS/flex));
  y "Small items will not shrink to less than their min-content size"
  ([MDN Controlling ratios of flex items](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_flexible_box_layout/Controlling_ratios_of_flex_items_along_the_main_axis)).
- Base normativa: CSS Flexbox L1 §4.5 "Automatic Minimum Size of Flex Items" — el mínimo automático
  (`min-width: auto`) de un item con overflow no scrolleable es su **content-based minimum size**;
  el fix es `min-width: 0` ([css-flexbox-1 §4.5](https://drafts.csswg.org/css-flexbox-1/#min-size-auto)).
- Equivalente en grid: `auto` como mínimo del track "represents the largest minimum size of items
  in that track (specified by the min-width/min-height properties of the items)" → `minmax(0, 1fr)`
  elimina el piso ([MDN grid-template-columns](https://developer.mozilla.org/en-US/docs/Web/CSS/grid-template-columns),
  [MDN minmax()](https://developer.mozilla.org/en-US/docs/Web/CSS/minmax)).
- Regla práctica: cualquier panel con texto largo/tabla dentro de un flex/grid debe tener
  `min-width: 0` (flex) o estar en un track `minmax(0, 1fr)` (grid).

### Riesgo de estiramiento en pantallas grandes y mitigación

- Líneas muy largas: WCAG 1.4.8 Visual Presentation (AAA) exige bloques de texto de "no more than
  80 characters or glyphs (40 if CJK)"
  ([Understanding SC 1.4.8 — W3C](https://www.w3.org/WAI/WCAG21/Understanding/visual-presentation.html));
  el mismo criterio exige que el texto pueda escalar a 200% sin scroll horizontal en ventana completa.
  `UNVERIFIED`: el rango "60–80ch" (o 45–75ch) como recomendación de fuentes primarias — las fuentes
  primarias solo sostienen el tope de 80ch; el piso es convención tipográfica. La app ya usa
  límites en `ch` (`.screen__sub` 46ch, `styles.css:305`; 52ch en `styles.css:545`): correcto.
- Tarjetas gigantes: mitigar con tope de contenedor + centrado (`max-width` + `margin-inline: auto`,
  patrón ya usado en la app) **o** distribución en más columnas con `auto-fit`. El ejemplo de MDN de
  longitud de línea usa `width: min(1000px, calc(70% + 100px))`: crecer hasta un tope, nunca sin tope
  ([MDN clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp)).

## 4. Unidades de viewport

### `vh` vs `svh`/`lvh`/`dvh`

- Definiciones: `svh` = smallest viewport (barras de browser visibles), `lvh` = largest (ocultas),
  `dvh` = dinámico (se recalcula mientras la UI del browser se expande/contrae). **Hoy todos los
  navegadores implementan `vh`/`vw` como equivalentes a `lvh`/`lvw`** ("Currently, all default
  viewport units (vh, vw, etc.) are equivalent to their large viewport counterparts (lvh, lvw, etc.)")
  ([MDN <length> — viewport units](https://developer.mozilla.org/en-US/docs/Web/CSS/length)).
- `dvh` es **inestable por diseño**: "The sizes of the dynamic viewport-percentage units are not
  stable, even when the viewport itself is unchanged", y MDN advierte degradación de UI y costo de
  performance ([MDN <length>](https://developer.mozilla.org/en-US/docs/Web/CSS/length)).
- **En un webview de escritorio no hay barra de URL que colapse**: el `100dvh` de `.desktop`
  (`styles.css:79`) es correcto y equivalente a `100vh` en la práctica. No hace falta el baile
  svh/dvh de la web móvil. `vmin`/`vmax` = menor/mayor de `vw`/`vh`
  ([MDN <length>](https://developer.mozilla.org/en-US/docs/Web/CSS/length)) — no aportan nada
  específico a este layout.

### Alto mínimo 700px: scroll interno vs layout fijo

- El patrón de app shell es: el documento raíz **no** scrollea (la app ocupa la ventana) y cada
  región con contenido largo es un scroll container propio (`overflow-y: auto`)
  ([web.dev Learn CSS Overflow](https://web.dev/learn/css/overflow)).
- `.app-body` ya implementa esto (`overflow-y: auto`, `styles.css:148`) y el `.stepper`/`.dock`
  sticky ya son el patrón correcto: `position: sticky` fija el elemento a su ancestro scrolleable
  más cercano ([MDN position](https://developer.mozilla.org/en-US/docs/Web/CSS/position)).
- Regla: en 700px de alto **no** convertir a layout fijo sin scroll; mantener el scroll interno y
  que los controles de navegación (stepper/dock, `flex: none`) nunca se compriman.

## 5. Overflow y scroll

### Prevenir scroll horizontal

- Causa raíz: piso de min-content en flex/grid → `min-width: 0` y `minmax(0, 1fr)` (sección 3).
- `overflow-x: hidden` recorta **y crea un scroll container** (el contenido sigue siendo
  programáticamente scrolleable); `overflow-x: clip` recorta **y prohíbe todo scroll, incluso
  programático**, sin crear scroll container
  ([MDN overflow-x](https://developer.mozilla.org/en-US/docs/Web/CSS/overflow-x),
  [CSS Overflow L3 §overflow-properties](https://drafts.csswg.org/css-overflow-3/#overflow-properties)).
- **Trampa de computed value**: si `overflow-y` es `auto`/`scroll`/`hidden` y `overflow-x` es
  `visible` (default), el lado `visible` **computa a `auto`** — un panel con `overflow-y: auto`
  (p. ej. `.app-body`, `.review-panel`) es silenciosamente scrolleable en X; usar
  `overflow-x: clip` para mantener scroll vertical sin scroll horizontal
  ([MDN overflow-x](https://developer.mozilla.org/en-US/docs/Web/CSS/overflow-x)).

### `scrollbar-gutter: stable`

- Con scrollbars clásicas (que consumen espacio), `scrollbar-gutter: stable` reserva el gutter
  aunque no haya overflow ("the gutter will be present if overflow is auto, scroll, or hidden even
  if the box is not overflowing") → evita saltos de layout al aparecer/desaparecer la barra;
  `both-edges` mantiene simetría. Con **overlay scrollbars** (no consumen espacio) no tiene efecto
  ([MDN scrollbar-gutter](https://developer.mozilla.org/en-US/docs/Web/CSS/scrollbar-gutter),
  [CSS Overflow L3 §scrollbar-gutter-property](https://drafts.csswg.org/css-overflow-3/#scrollbar-gutter-property)).
  Soporte: Chrome/Edge 94+ ([caniuse](https://caniuse.com/mdn-css_properties_scrollbar-gutter)).
- En Relay: al cambiar de pantalla (connect sin scroll → resultados con scroll), `.app-body` togglea
  la barra y el contenido se corre ~15px. `scrollbar-gutter: stable` en `.app-body` (y en `.log`)
  elimina el salto; en sistemas con overlay scrollbars es no-op inofensivo.
  `UNVERIFIED`: "Chromium usa overlay scrollbars por default en Windows 11" — no está en MDN/W3C/
  web.dev/caniuse/MS Learn; el comportamiento depende de la configuración del sistema operativo.

### Cuándo el scroll vertical interno es correcto

- Scroll interno por región (`.log` con `max-height: 168px` + `overflow-y: auto`, `styles.css:1231`;
  `.review-panel` con `max-height` + `overflow-y: auto`, `styles.css:876-877`) es el patrón
  correcto para paneles densos y modales
  ([web.dev Learn CSS Overflow](https://web.dev/learn/css/overflow)).
- Detalles que las fuentes recomiendan: las regiones scrolleables deben ser alcanzables por teclado
  (`tabindex="0"` + `role="region"` + `aria-labelledby`) ([web.dev Learn CSS Overflow](https://web.dev/learn/css/overflow)),
  y un scroll interno no debe "encadenar" el scroll de atrás: `overscroll-behavior: contain` en
  modales ([web.dev Learn CSS Overflow](https://web.dev/learn/css/overflow)).
- `scrollbar-width: thin` + `scrollbar-color` (ya usados en la app) son Chrome/Edge 121+
  ([caniuse css-scrollbar](https://caniuse.com/css-scrollbar)); cuidado con `scrollbar-width: none`
  (oculta la barra pero sigue scrolleable — riesgo de accesibilidad)
  ([MDN scrollbar-width](https://developer.mozilla.org/en-US/docs/Web/CSS/scrollbar-width)).

## 6. Casos concretos de esta UI

### Tablas/listas densas (resultados, "No encontradas")

- Para datos tabulares, `<table>` real con `table-layout: fixed`, `width: 100%`, `border-collapse:
  collapse`, `thead/tbody/tfoot`, headers sticky (`position: sticky` en `th`, que funciona en
  "table-related elements"), y wrapper con `overflow-x: auto` si puede desbordar
  ([MDN HTML table basics](https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content/HTML_table_basics),
  [MDN Styling tables](https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics/Tables),
  [MDN position](https://developer.mozilla.org/en-US/docs/Web/CSS/position)).
- Hoy la app renderiza `.missing__list` como `<ul>` con filas flex (`styles.css:1387-1401`): funciona
  para pares título/artista; si el listado crece en columnas (estado, duración, acciones), conviene
  `<table>` — grid/flex no transmiten semántica tabular
  ([MDN HTML table basics](https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content/HTML_table_basics)).
- Para celdas de una línea con elipsis: `text-overflow: ellipsis` requiere `overflow: hidden` +
  `white-space: nowrap` ([MDN overflow-x](https://developer.mozilla.org/en-US/docs/Web/CSS/overflow-x)).

### Grids de tarjetas (connect, results)

- `.route-select` (`repeat(3, 1fr)`, `styles.css:374-375`) y `.result-grid` (`repeat(4, 1fr)`,
  `styles.css:1350-1352`) crecen sin tope hasta `max-width: 760px`/`720px`. Alternativa fluida:
  `repeat(auto-fit, minmax(240px, 1fr))` — más columnas en pantallas anchas en vez de tarjetas
  gigantes, sin media queries ([MDN repeat()](https://developer.mozilla.org/en-US/docs/Web/CSS/repeat)).
  Con la cuenta de ítems fija y conocida (3 rutas, 4 stats), `repeat(3|4, minmax(0, 1fr))` sobre un
  contenedor fluido con tope es igualmente correcto y más simple.
- `.connect-grid` (`1fr auto 1fr`, `styles.css:458-459`) es una estructura semántica de 2 cards +
  flecha: acá `auto-fit` no aplica; se resuelve con tope superior fluido + centrado.

### Stepper y dock

- Son barras flex de una fila con `flex: none` y sticky (`.stepper` `styles.css:186-194`, `.dock`
  `styles.css:1444-1456`) — correcto según [MDN position](https://developer.mozilla.org/en-US/docs/Web/CSS/position).
  Si en el futuro el ancho mínimo baja o los labels crecen, las opciones documentadas son
  `flex-wrap: wrap`, `min-width: 0` en los items, o scroll horizontal propio
  ([css-flexbox-1 §4.5](https://drafts.csswg.org/css-flexbox-1/#min-size-auto)).
  `.stepper__label` con `white-space: nowrap` (`styles.css:263`) es hoy seguro porque 980px
  garantiza espacio.

### Modales (`.review-panel`, `.yt-setup`)

- El patrón actual — `width: min(720px, calc(100% - 48px))` + `max-height: min(620px, calc(100dvh - 64px))`
  + `overflow-y: auto` (`styles.css:875-877, 911-912`) — coincide con la recomendación: ancho acotado
  al viewport, alto acotado y scroll interno al panel. La referencia canónica de ese comportamiento
  es la hoja de estilos UA de `<dialog>`: centrado en ambos ejes y
  `max-width: calc(100% - 6px - 2em); max-height: calc(100% - 6px - 2em); overflow: auto` — el
  browser mismo clampa el modal al viewport y scrollea adentro
  ([HTML Standard — Rendering, flow content](https://html.spec.whatwg.org/multipage/rendering.html#flow-content-3),
  [MDN <dialog>](https://developer.mozilla.org/en-US/docs/Web/HTML/Element/dialog)).
- La app usa divs custom con `role="dialog"`; migrar a `<dialog>`/`showModal()` es opcional (top
  layer, `::backdrop`, `Esc` nativo) ([MDN <dialog>](https://developer.mozilla.org/en-US/docs/Web/HTML/Element/dialog)),
  pero no es requisito del problema responsive.

## 7. Riesgos de UX

- **Líneas > 80ch** en texto de lectura (WCAG 1.4.8 AAA, ver sección 3). Mitigación ya presente en
  la app (límites en `ch`).
- **Modales que exceden el viewport chico**: en 980×700 el modal debe clamar su alto al viewport y
  scrollear internamente (patrón UA de `<dialog>`, sección 6). No fijar altos en px por encima del
  viewport.
- **Targets de interacción**: WCAG 2.5.8 Target Size (Minimum) AA exige objetivos de **al menos
  24×24 CSS px**, o la excepción de spacing (círculos de 24px centrados sin intersección). El texto
  del criterio cubre explícitamente "mouse or pen users"
  ([Understanding SC 2.5.8 — W3C](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)).
  Nivel AAA: 44×44 CSS px (WCAG 2.5.5) ([Understanding SC 2.5.5 — W3C](https://www.w3.org/WAI/WCAG21/Understanding/target-size-enhanced.html)).
  En la app, `.win-btn` (36×30, `styles.css:128-129`) y `.stepper__num` (26px, `styles.css:253-254`)
  cumplen; `.link-btn` con padding 4px 6px queda cerca del piso (alto ~25px) — verificar.
  `UNVERIFIED`: el claim de "soporte Chrome 123+" para 2.5.8 — no existe tal feature de browser en
  ninguna fuente primaria; 2.5.8 es un requisito de diseño, no del motor.
- **Zoom 200% sin scroll horizontal** (WCAG 1.4.8): al crecer el texto, las filas flex con
  `white-space: nowrap` o sin `min-width: 0` desbordan; el layout debe tolerar reflow
  ([Understanding SC 1.4.8 — W3C](https://www.w3.org/WAI/WCAG21/Understanding/visual-presentation.html)).

## 8. Enfoque recomendado para Relay

Recomendaciones accionables, ordenadas por impacto (qué aplicar, dónde, y qué **no** aplicar).
Nota: la implementación R1 ya aplicó las recs. 1-2 y 4 en su forma de `clamp(720px, 80vw, 1080px)`
+ centrado (ver `docs/responsive-implementacion.md`); las recs. 3, 5, 7, 9 quedan como verificación
pendiente o trabajo futuro.

1. **Eliminar el ancho fijo de columna en pantallas anchas (todas las pantallas).**
   Reemplazar `max-width: 720px` por un tope fluido (`max-width: clamp(720px, 80vw, 1080px)` o
   `width: min(100%, 1080px)`) + `margin-inline: auto` en `.connect-section`, `.connect-grid`,
   `.mode-block`, `.name-block`, `.tt-result`, `.missing` y `.result-grid` (manteniendo el centrado
   existente). Resultado: el contenido aprovecha el rango 980→fullscreen sin tarjetas ni líneas
   descomunales (tope 80ch según [WCAG 1.4.8](https://www.w3.org/WAI/WCAG21/Understanding/visual-presentation.html);
   técnica `min()` de [MDN clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp)). Qué NO:
   dejar que las columnas crezcan sin tope — es el riesgo de estiramiento de la sección 3.

2. **Grids de tarjetas con ancho fluido.** `.route-select` y `.result-grid`: con cuenta de ítems
   fija y conocida, `repeat(3|4, minmax(0, 1fr))` sobre el contenedor con tope de la rec. 1
   ([MDN grid-template-columns](https://developer.mozilla.org/en-US/docs/Web/CSS/grid-template-columns));
   si la cuenta llegara a ser variable, `repeat(auto-fit, minmax(240px, 1fr))`
   ([MDN repeat()](https://developer.mozilla.org/en-US/docs/Web/CSS/repeat)). Qué NO: aplicar
   `auto-fit` al `.connect-grid` — su estructura `1fr auto 1fr` es semántica (2 cards + flecha).

3. **`min-width: 0` en todo item flex/grid con texto variable.** `.playlist-item__name`,
   `.missing__song`, `.dock__hint`, `.field-label-row`, filas de `.review-list` y cualquier celda
   con texto largo: es la causa raíz de overflow horizontal en app shells
   ([MDN flex](https://developer.mozilla.org/en-US/docs/Web/CSS/flex),
   [css-flexbox-1 §4.5](https://drafts.csswg.org/css-flexbox-1/#min-size-auto)). En grid, tracks
   `minmax(0, 1fr)` ([MDN grid-template-columns](https://developer.mozilla.org/en-US/docs/Web/CSS/grid-template-columns)).

4. **Tipografía fluida solo en tamaños display.** Convertir a `clamp()` con término medio `rem + vw`
   los tamaños grandes (`h1` de `.screen__head`, `.result-hero__big` 56px, tokens `--text-lg/xl/hero`),
   con piso y techo en `rem` y **máximo ≥ 2× mínimo** para zoom 200%
   ([MDN clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp),
   [web.dev Learn CSS: Functions](https://web.dev/learn/css/functions),
   [WCAG 1.4.4](https://www.w3.org/WAI/WCAG21/Understanding/resize-text.html)). Cuerpo de texto
   (11–14px): de px a `rem`, sin fluidez — el texto de lectura no debe escalar con la ventana
   ([MDN <length>](https://developer.mozilla.org/en-US/docs/Web/CSS/length)). Qué NO: `cqi` hoy —
   sin contenedores independientes, `vw` es equivalente y más simple (sección 1).

5. **`scrollbar-gutter: stable` en `.app-body` y `.log`.** Elimina el salto de layout al togglear
   scrollbar entre pantallas (Chrome 94+; no-op con overlay scrollbars)
   ([MDN scrollbar-gutter](https://developer.mozilla.org/en-US/docs/Web/CSS/scrollbar-gutter),
   [caniuse](https://caniuse.com/mdn-css_properties_scrollbar-gutter)).

6. **Mantener el shell actual y documentarlo como patrón.** `.desktop` 100dvh + `.app-body`
   `overflow-y: auto` + `.stepper`/`.dock` sticky + `flex: none` es exactamente el patrón de app
   shell que recomiendan las fuentes ([web.dev Learn CSS Overflow](https://web.dev/learn/css/overflow),
   [MDN position](https://developer.mozilla.org/en-US/docs/Web/CSS/position)). Qué NO: layout fijo
   sin scroll en 700px, ni `overflow-x: hidden` en el shell (crea scroll container; usar
   `overflow-x: clip` si hiciera falta — [MDN overflow-x](https://developer.mozilla.org/en-US/docs/Web/CSS/overflow-x)).

7. **Modales: conservar el patrón actual y verificar en 980×700.** El `min()`/`max-height` dvh/
   `overflow-y: auto` ya cumple el clamp UA de `<dialog>`
   ([HTML Standard — Rendering](https://html.spec.whatwg.org/multipage/rendering.html#flow-content-3));
   testear `.review-panel` y `.yt-setup` a 980×700 (el más alto de los dos es `.yt-setup`:
   `min(740px, 100dvh - 48px)`). Sumar `overscroll-behavior: contain` al panel para cortar el
   scroll chaining ([web.dev Learn CSS Overflow](https://web.dev/learn/css/overflow)). Qué NO:
   fijar altos en px que excedan el viewport.

8. **No adoptar container queries en esta fase.** El único "contenedor" cuyo tamaño importa es el
   viewport (mín. 980px, layout de una columna): media queries de viewport + grid fluido cubren el
   rango completo. Si mañana un panel es redimensionable independiente (split pane, dock lateral),
   ahí sí: `container-type: inline-size` en el panel y `@container` para densidad/columnas, con el
   guard `(inline-size >= 0px)` para las unidades `cq*`
   ([MDN CSS container queries](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries),
   [css-conditional-5 §container-lengths](https://drafts.csswg.org/css-conditional-5/#container-lengths)).

9. **Barrer targets chicos contra WCAG 2.5.8 (24×24 CSS px).** `.link-btn` (padding 4px 6px) y
   controles icono son los candidatos; el criterio aplica también a mouse
   ([Understanding SC 2.5.8 — W3C](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)).
   Qué NO: achicar controles en ventanas chicas — 980×700 sobra espacio si el layout es fluido.

10. **Limpiar las media queries muertas.** Las dos `@media (max-width: 720px)` (`styles.css:1090,
    1489`) nunca se disparan en la app (mínimo 980px): si se conservan para el demo en navegador,
    documentarlo; el CSS responsive real de la app debe vivir en el rango ≥980px (media queries de
    viewport solo si hacen falta cambios de densidad, o directamente fluido con las recs. 1-2).

## Fuentes principales

- MDN Web Docs: [clamp()](https://developer.mozilla.org/en-US/docs/Web/CSS/clamp), [@container](https://developer.mozilla.org/en-US/docs/Web/CSS/@container), [container-type](https://developer.mozilla.org/en-US/docs/Web/CSS/container-type), [CSS container queries (guía)](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries), [<length>](https://developer.mozilla.org/en-US/docs/Web/CSS/length), [grid-template-columns](https://developer.mozilla.org/en-US/docs/Web/CSS/grid-template-columns), [repeat()](https://developer.mozilla.org/en-US/docs/Web/CSS/repeat), [minmax()](https://developer.mozilla.org/en-US/docs/Web/CSS/minmax), [flex](https://developer.mozilla.org/en-US/docs/Web/CSS/flex), [Controlling ratios of flex items](https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_flexible_box_layout/Controlling_ratios_of_flex_items_along_the_main_axis), [overflow-x](https://developer.mozilla.org/en-US/docs/Web/CSS/overflow-x), [scrollbar-gutter](https://developer.mozilla.org/en-US/docs/Web/CSS/scrollbar-gutter), [scrollbar-width](https://developer.mozilla.org/en-US/docs/Web/CSS/scrollbar-width), [position](https://developer.mozilla.org/en-US/docs/Web/CSS/position), [<dialog>](https://developer.mozilla.org/en-US/docs/Web/HTML/Element/dialog), [HTML table basics](https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content/HTML_table_basics), [Styling tables](https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics/Tables)
- Especificaciones CSSWG/W3C: [css-values-4 §funcdef-clamp](https://drafts.csswg.org/css-values-4/#funcdef-clamp), [css-values-4 §lengths](https://drafts.csswg.org/css-values-4/#lengths), [css-conditional-5 §container-queries](https://drafts.csswg.org/css-conditional-5/#container-queries), [css-conditional-5 §container-lengths](https://drafts.csswg.org/css-conditional-5/#container-lengths), [css-grid-2 §track-sizing](https://drafts.csswg.org/css-grid-2/#track-sizing), [css-grid-2 §repeat-notation](https://drafts.csswg.org/css-grid-2/#repeat-notation), [css-flexbox-1 §flex-property](https://drafts.csswg.org/css-flexbox-1/#flex-property), [css-flexbox-1 §min-size-auto](https://drafts.csswg.org/css-flexbox-1/#min-size-auto), [css-overflow-3 §overflow-properties](https://drafts.csswg.org/css-overflow-3/#overflow-properties), [css-overflow-3 §scrollbar-gutter-property](https://drafts.csswg.org/css-overflow-3/#scrollbar-gutter-property), [css-position-3 §position-property](https://drafts.csswg.org/css-position-3/#position-property), [HTML Standard — Rendering (dialog UA)](https://html.spec.whatwg.org/multipage/rendering.html#flow-content-3)
- W3C/WAI: [SC 1.4.4 Resize Text (AA)](https://www.w3.org/WAI/WCAG21/Understanding/resize-text.html), [SC 1.4.8 Visual Presentation (AAA)](https://www.w3.org/WAI/WCAG21/Understanding/visual-presentation.html), [SC 2.5.5 Target Size Enhanced (AAA)](https://www.w3.org/WAI/WCAG21/Understanding/target-size-enhanced.html), [SC 2.5.8 Target Size Minimum (AA)](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)
- caniuse: [css-math-functions](https://caniuse.com/css-math-functions), [css-container-queries](https://caniuse.com/css-container-queries), [viewport-unit-variants](https://caniuse.com/viewport-unit-variants), [scrollbar-gutter](https://caniuse.com/mdn-css_properties_scrollbar-gutter), [css-scrollbar](https://caniuse.com/css-scrollbar), [css-grid](https://caniuse.com/css-grid), [css-sticky](https://caniuse.com/css-sticky), [dialog](https://caniuse.com/dialog)
- Microsoft Learn: [WebView2 Release Notes](https://learn.microsoft.com/en-us/microsoft-edge/webview2/release-notes/), [WebView2 versioning](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/versioning)
- web.dev: [Learn CSS Overflow](https://web.dev/learn/css/overflow), [Learn CSS: Functions](https://web.dev/learn/css/functions), [Learn CSS: Container queries](https://web.dev/learn/css/container-queries)
