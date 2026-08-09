---
target: desktop-ui (critique)
total_score: 30
max_score: 40
na_heuristics: 
p0_count: 1
p1_count: 1
timestamp: 2026-08-09T05-29-29Z
slug: desktop-ui-index-html
---
# Critique — desktop-ui (Relay)

Method: dual-agent (A: agent-0 · B: agent-1)

## Design Health Score: 30/40 — Good

| # | Heurística | Puntaje | Problema clave |
|---|-----------|---------|----------------|
| 1 | Visibilidad del estado del sistema | 4 | Sólido: anillo + stats tabulares + log + chips + hints del dock; los resultados parciales se conservan al cancelar |
| 2 | Coincidencia sistema/mundo real | 3 | Copy español llano; pero filtra jerga: `reimport`, `config.yml`, `HTTP 429`, y líneas de log en inglés dentro de una UI española |
| 3 | Control y libertad del usuario | 3 | Volver/Cancelar en cada paso; el fallo de auth restaura el botón con explicación. Volver a mitad de sync descarta resultados parciales (demo); fallo de carga de playlists sin reintentar |
| 4 | Consistencia y estándares | 3 | Tokens, radios y focus admirablemente uniformes; pero el subtítulo de la barra dice «Spotify a Tidal» en todas las rutas, los botones de export mutan a «Abrir archivo», cancelar en demo se pinta como error |
| 5 | Prevención de errores | 3 | Continuar deshabilitado con razón; gating de URI/nombre. El paso 1 anuncia «Todo listo para continuar» sin botón; el sync largo arranca sin confirmación ni ETA |
| 6 | Reconocimiento en vez de recuerdo | 4 | Chips de cuenta persistentes, hint del dock con conteos vivos («9 playlists seleccionadas»), stepper con done-states. Excelente soporte de memoria |
| 7 | Flexibilidad y eficiencia | 3 | Seleccionar todo/nada, datos tabulares. Sin atajos, sin «repetir con la misma selección», sin ETA — un power user recorre 9 checkboxes en cada ciclo |
| 8 | Diseño estético y minimalista | 3 | Sistema de un solo accent, disciplinado; pero el paso 1 mezcla dos decisiones, tt deja ~170px muertos, y el modo real muestra una franja de debug de entorno |
| 9 | Reconocer, diagnosticar y recuperar errores | 2 | Fallo de auth explicado y recuperable; fallo de lista YT solo cambia un subtítulo sin reintentar; sync fallido dice «Revisa el registro»; las no encontradas se recuperan con comando de terminal fuera de la app |
| 10 | Ayuda y documentación | 2 | Buenos hints de campo; cero ayuda para el flujo reimport — justo donde el usuario necesita guía se suelta un comando de terminal |
| **Total** | | **30/40** | **Good (75%)** |

## Verdicto de especificidad

**LLM**: mitad anclado. El esqueleto es genuinamente de este producto: el wizard de 4 pasos replica el pipeline real del CLI; las route tiles y provider cards cargan la semántica real (incluido el split Tidal→Tidal origen/destino); la telemetría del paso 3 (Encontradas / No encontradas / Velocidad, el amber `--warn`, la línea de backoff 429) sale de los modos de fallo reales; el principio «cero pérdida silenciosa» está encarnado en el loop export/reimport; el accent chartreuse está documentado como no-colisón deliberada con los verdes de Spotify/Tidal. Pero la piel es intercambiable: Space Grotesk + JetBrains Mono sobre zinc off-black, micro-labels caps mono, un log CLI en vivo como pieza central y `reimport`/`config.yml` en el copy — es el skin «dark dev-tool» estándar que cualquier wrapper de CLI podría vestir. La tensión es estructural: PRODUCT.md define al usuario primario como explícitamente NO el operador técnico, y la UI le habla al operador.

**Escaneo determinista**: `detect.mjs --json desktop-ui` → exit 2, 2 hallazgos:
- `overused-font` (warning, slop) — `desktop-ui/index.html:10`: Space Grotesk desde Google Fonts. Confirmado, bajo riesgo de falso positivo.
- `codex-grid-background` (advisory, slop) — `desktop-ui/styles.css:46`: fondo de cuadrícula hairline (linear-gradient tiled). Plausible, no verificable visualmente sin navegador.
Ambos refuerzan un hallazgo del LLM (el skin genérico dev-tool), y el primero además contradice la promesa «local y privado» (CDN de Google).

**Overlays visuales**: no disponibles — sin Playwright/Puppeteer en raíz, `electron/`, Python sistema ni `.venv`; el navegador remoto no alcanza localhost. Fallback: 9 capturas Electron (1200×900) verificadas por análisis de píxeles (renders válidos, no vacíos, no idénticos; paleta dominante `#080809`/`#0b0b0c` — tema oscuro consistente). Nota: las capturas (8 ago) preceden a algunos fixes del código actual (8-9 ago).

## Impresión general

La mecánica es de un nivel raro para un prototipo: telemetría honesta, estado persistente, motion restringida y un accent con razón documentada. Pero el producto «local y privado para gente con miles de canciones» está vestido de herramienta para desarrolladores, y esa brecha tiene un costo real: la única salida del paso 1 no existe y la única salida para pistas perdidas es un comando de terminal. La oportunidad más grande no es visual — es decidir a quién le habla la superficie.

## Lo que funciona

1. **La pantalla de sync (paso 3)** — anillo, stats tabulares, velocidad en vivo, conciencia de backoff, cancelar con preservación de resultados parciales. Una sola composición coherente que muestra exactamente lo que un migrador de miles de pistas necesita (velocidad, pérdida, progreso) y nada más. La cota alta del diseño.
2. **Chips de cuenta en la titlebar + hints del dock** — estado siempre visible que sobrevive cada transición de paso; el dock repite los conteos de selección en vivo. Reconocimiento sobre recuerdo, ejecutado con mesura.
3. **Disciplina de tokens e interacción** — un accent con rationale documentado, una regla de radios, numerales tabulares donde los números se mueven, `prefers-reduced-motion` colapsando todo el motion, `focus-visible` en cada elemento interactivo, botones deshabilitados que siempre dicen por qué.

## Problemas prioritarios

1. **[P0] El wizard muere en el paso 1: no hay forma de avanzar.** Verificado: `app.js:202-205` oculta `btnNext` en el paso 1; el único handler 1→2 es el click de ese botón (`app.js:828`). El usuario conecta ambas cuentas, ve «Todo listo para continuar» y no hay botón. Solo la navegación por hash de QA/demo avanza. **Por qué importa:** impide completar la tarea principal — bloquea el flujo completo en modo real. **Fix:** mostrar «Continuar» en el paso 1, habilitado cuando `needConnected()`, y que el hint del dock narre la única acción siguiente. Comando: `layout`.

2. **[P1] La superficie habla operador; el producto sirve a no técnicos.** El log CLI en vivo es la pieza central del paso 3 (líneas en inglés: `Analyzed`, `Match:`), las micro-labels caps en JetBrains Mono visten texto que debería ser prosa, y la única recuperación de no encontradas es «Exporta la lista y usa `reimport`» en `<code>`. El usuario primario declarado no es operador del CLI. **Por qué importa:** el momento de mayor ansiedad (el resumen de pérdidas) termina en jerga de terminal; la promesa «Elige la ruta y conecta las cuentas» se rompe en el final del flujo. **Fix:** colapsar el log tras «Ver registro», convertir reimport en un botón «Reintentar» o frase llana, sacar `config.yml`/`HTTP 429` del copy visible. Comando: `distill`.

3. **[P2] Resultados truncados sin aviso.** Demo: 4 de 21 no encontradas sin «y 17 más» (`app.js:901`); modo real: corte en 50 líneas sin discloser (`app.js:959`). Un usuario con 10.000 pistas verá 50 y creerá que esa es la pérdida. **Por qué importa:** viola el principio «cero pérdida silenciosa» en el propio resumen. **Fix:** pie «Mostrando X de Y» con expandir, u ocultar la sección completa cuando el conteo es 0. Comando: `clarify`.

4. **[P2] Estados de fallo y vacíos inexistentes.** Fallo de lista YT = solo swap de subtítulo (`app.js:432`) sin Reintentar, mientras el dock dice «Elige al menos una playlist» (la razón equivocada — el usuario nunca recibió la lista); cuenta con 0 playlists → área en blanco bajo el skeleton; refresh a mitad de sync deja huérfano el proceso CLI sin re-enganche. **Por qué importa:** son los momentos donde el usuario pierde confianza y abandona. **Fix:** estado de error inline con «Reintentar», fila de empty-state, y re-attach del sync al arrancar. Comando: `harden`.

5. **[P3] Afirmaciones que no corresponden a la realidad.** Badge «Más usada» en Spotify→Tidal (PRODUCT.md: no existen métricas — reescribir a «Recomendada»); subtítulo «Spotify a Tidal» en las 3 rutas (incluida Tidal→Tidal); en tt la tarjeta «Estado» muestra «150/s» (una velocidad bajo un label de estado); en modo real ambos botones de export mutan a «Abrir archivo», borrando la distinción CSV/TXT. **Por qué importa:** pequeñas mentiras que erosionan la confianza en un producto cuya promesa es honestidad local. **Fix:** título y labels por ruta, botones estables entre modos. Comando: `polish`.

## Red flags por persona

**Alex (power user impaciente)**
- Paso 1 sin «Continuar»: tras dos round-trips de OAuth, Alex mira «Todo listo para continuar» sin nada que clicar.
- Sin ETA en el paso 3: para una migración de 10k pistas el anillo + «55/s» exige aritmética mental; el modo real arranca en «En vivo» con `0 / 0` hasta el primer resumen.
- «Nueva sincronización» (paso 4) vuelve a Seleccionar, no a re-ejecutar: Alex re-verifica 9 checkboxes en cada ciclo; no hay «repetir con la misma selección».
- Cada re-run es todo-o-nada: no hay forma de reintentar solo las «No encontradas» desde la app.

**Jordan (primerizo confundido)**
- «Exporta la lista y usa `reimport` para reintentarlas más tarde» — un comando de terminal dentro de un wizard, con estilo `<code>`, para alguien a quien le prometieron «Elige la ruta y conecta las cuentas».
- El hint del dock del paso 1 («Conecta las cuentas para continuar») referencia una acción de continuar que no existe — una contradicción que Jordan no puede resolver.
- «Se crea o actualiza en cada ejecución» usa la palabra «ejecución» sin definir; el placeholder `spotify:playlist:1ABCDEqsABCD6EaABCDa0a` parece una cadena corrupta.
- El fallo de auth le dice «Revisa la configuración en config.yml» — un archivo del que nunca le hablaron.

**Sam (dependiente de accesibilidad)**
- El focus nunca se mueve en las transiciones de paso: tras «Continuar», el focus queda en un botón que acaba de quedar `hidden`; sin gestión de focus del heading en ningún cambio de pantalla.
- El anillo de progreso es `role="img"` con aria-label envolviendo hijos de texto vivos — el porcentaje corre riesgo de aplanarse en el label de imagen, mientras el `aria-live` del log anuncia cada línea del CLI (decenas de anuncios polite en un sync largo).
- Los `<li>` del stepper no son focusables: sin salto ni posición por teclado; no hay skip-nav.
- `text-faint` (#8b8b91, ~5.5:1) y placeholders pasan contraste, pero las caps mono de 11px («VELOCIDAD MEDIA») son hostiles a la lectura.

## Observaciones menores

- Google Fonts CDN en una app «local y privada, nada sale de tu máquina» es una contradicción de privacidad; el comentario CSS lo reconoce («auto-hospedar») — hacerlo antes de publicar. (Detector: `overused-font` coincide.)
- El `page-note` en modo real se vuelve franja de debug («App real · CLI OK · config Spotify OK · …») — instrumentación de desarrollo en una superficie de consumo.
- Cancelar en demo se registra «Sincronización cancelada por el usuario» con la clase roja de error — la propia elección del usuario pintada como fallo.
- `renderResultsReal` construye `li.innerHTML` desde salida del CLI (`app.js:963`): nombres de pistas del usuario podrían traer markup — usar `textContent`.
- La ruta tt tiene un solo chip «Tidal» que no distingue sesión origen vs destino — conectar solo el origen implica ambas.
- El log demo muestra strings CLI en inglés (`Analyzed`, `Match:`) en UI española; el modo real también lo hará — decidir si el log es «consola» (inglés OK) o UI (traducir), y etiquetarlo.
- tt paso 2: ~170px muertos de espacio vertical.
- Las parejas `Analyzed/Match` duplicadas y chips sueltos de las capturas ya están corregidos en el código actual.

## Preguntas a considerar

1. La pieza central del paso 3 es un log CLI en inglés y la única recuperación es el comando `reimport` — si el usuario primario es genuinamente no técnico, ¿qué perdería la UI reemplazando el log por una lista de progreso y `reimport` por un botón? ¿El estético «dev tool» decora el producto para sus creadores o para sus usuarios?
2. Nada en el flujo vuelve a la elección de ruta del paso 1 («Nueva sincronización» va a Seleccionar) y el paso 1 no tiene Continuar — ¿es la ruta una decisión de una sola vez, o el wizard asumió calladamente que los usuarios nunca cambian de ruta?
3. El frame final de toda migración con pérdidas es «559 / 580» seguido de una lista de fallos y un comando de terminal — la regla peak-end dice que lo último que se ve es lo que se recuerda; ¿serviría mejor «cero pérdida silenciosa» un botón «Reintentar las no encontradas» que el loop export-reimport que el CLI soporta?

## Run Notes

- Slug: `desktop-ui-index-html` (target resuelto: `desktop-ui/index.html`)
- Lista de ignores: no existe `.impeccable/critique/ignore.md`
- Independencia de assessments: A y B en subagentes aislados, en paralelo (agent-0, agent-1)
- Detector CLI: `detect.mjs --json desktop-ui` → exit 2, 2 hallazgos (overused-font, codex-grid-background)
- Visibilidad del navegador: no disponible (sin Playwright/Puppeteer en raíz, electron/, Python sistema ni .venv; instalación fuera de alcance)
- Inyección de overlay: no intentada (sin navegador); fallback signal: 9 capturas Electron verificadas por análisis de píxeles (renders válidos, tema oscuro consistente)
- live-server: nunca iniciado; nada que detener
- Limpieza de temporales: body temporal eliminado tras persistir
