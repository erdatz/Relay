---
target: desktop-ui/index.html
total_score: 25
max_score: 40
na_heuristics: 
p0_count: 0
p1_count: 4
timestamp: 2026-08-09T06-13-40Z
slug: desktop-ui-index-html
---
## Design Health Score

| # | Heurística | Score | Problema clave |
|---|---|---:|---|
| 1 | Visibilidad del estado | 3/4 | Stepper, progreso y estados mejoraron; el progreso real puede quedar en “En vivo” sin ETA. |
| 2 | Correspondencia con el mundo real | 3/4 | Rutas claras, pero URI, rate y fuzzy matching no están explicados. |
| 3 | Control y libertad | 3/4 | Volver/cancelar/exportar existen; volver durante sincronización cancela inmediatamente. |
| 4 | Consistencia | 3/4 | Buen sistema visual; demo y Electron difieren en selección y exportación. |
| 5 | Prevención de errores | 2/4 | Falta revisión final con origen, destino, volumen y consecuencias. |
| 6 | Reconocimiento sobre recuerdo | 3/4 | Resúmenes y conteos ayudan, pero no se identifican cuentas concretas. |
| 7 | Flexibilidad y eficiencia | 2/4 | Falta búsqueda, filtros y selección por lotes para bibliotecas grandes. |
| 8 | Diseño minimalista | 3/4 | Buena densidad, aunque la pantalla inicial concentra muchas señales. |
| 9 | Recuperación ante errores | 2/4 | Hay retry y exportación, pero no una acción directa para reintentar/reimportar. |
| 10 | Ayuda/documentación | 1/4 | Falta ayuda sobre OAuth, Spotify Developer, sesiones YouTube y rate limits. |
| **Total** | | **25/40** | La madurez operativa subió, pero no la puntuación global por las brechas de escala y recuperación. |

## Design Specificity Verdict

Relay sigue teniendo una dirección específica: utilidad de escritorio dark/chartreuse, flujo de cuatro pasos, lenguaje local-first y estados explícitos. No es una interfaz intercambiable. La última implementación mejoró privacidad, estados, cancelación, logs y alcance visible.

La especificidad y confianza todavía se debilitan porque el HTML conserva el texto de prototipo como valor inicial (`desktop-ui/index.html:432`), aunque `app.js` lo reemplaza en Electron (`app.js:1100-1105`), y porque las fuentes se cargan desde Google Fonts (`index.html:7-10`), lo que es frágil para una app local/offline.

## Overall Impression

La interfaz pasó de prototipo técnico endurecido a una base bastante más madura. El siguiente salto no es cosmético: debe hacer inequívoco qué cuenta se usa, qué se va a copiar, qué ocurrirá con lo existente y cómo recuperar las pistas que no coincidan.

## What's Working

- **Estados y transparencia:** “Completada”, “Completada con incidencias”, “Cancelada” y “Fallida” hacen más honesto el cierre (`app.js:756-793`, `app.js:959-1028`).
- **Control durante la operación:** el registro es colapsable, los errores lo expanden y la cancelación conserva resultados parciales (`app.js:682-693`, `app.js:775-784`).
- **Sistema visual coherente:** tokens, foco visible, contraste de estados y acento chartreuse forman una identidad reconocible sin copiar literalmente a Spotify o Tidal.

## Priority Issues

### [P1] Falta una revisión final antes de iniciar

**Qué:** la selección pasa directamente a sincronización (`app.js:902-909`); la confirmación solo aparece por encima de 500 canciones mediante `window.confirm`.

**Por qué importa:** una migración masiva puede iniciarse hacia la cuenta equivocada o con un alcance no comprendido.

**Fix:** añadir una revisión explícita con origen, destino, cuentas/sesiones, playlists, total de canciones, nombre de playlist destino, tratamiento de playlists existentes y advertencia de duración.

**Suggested command:** `$impeccable onboard`

### [P1] La escala principal del producto no está representada

**Qué:** la pantalla de selección es una lista lineal con “Seleccionar todo/Ninguna” (`index.html:284-303`).

**Por qué importa:** usuarios con miles de pistas necesitan encontrar, filtrar y seleccionar por grupos sin recorrer una lista enorme.

**Fix:** añadir búsqueda, filtros por favoritos/playlist, conteo global, selección por lotes y una estrategia de carga/virtualización para bibliotecas grandes.

**Suggested command:** `$impeccable optimize`

### [P1] Las pistas no encontradas no desembocan en recuperación directa

**Qué:** los resultados muestran/exportan la lista, pero no ofrecen “Reintentar” ni una acción conectada con `reimport`; en modo real se cambia “Exportar CSV” por “Abrir lista” y se oculta TXT (`app.js:1046-1057`).

**Por qué importa:** Relay documenta la pérdida pero deja al usuario solo para resolverla.

**Fix:** ofrecer “Reintentar ahora” cuando sea seguro, “Guardar para reintentar” y copy que explique el flujo `reimport`; alinear los botones con la capacidad real del bridge.

**Suggested command:** `$impeccable harden`

### [P1] La identidad de las cuentas conectadas es insuficiente

**Qué:** la UI muestra “Conectado” o “Sesión disponible”, pero no nombre/identificador de cuenta; solo Tidal→Tidal diferencia origen y destino (`index.html:190-218`).

**Por qué importa:** en migraciones entre cuentas, autorizar la cuenta incorrecta es un error de alto coste.

**Fix:** mostrar servicio, cuenta identificada si la API lo permite, rol origen/destino y una acción clara para volver a autorizar/cambiar.

**Suggested command:** `$impeccable clarify`

### [P2] La promesa local-first necesita un cierre técnico

**Qué:** la app real reemplaza el disclaimer de prototipo en runtime, pero el HTML conserva el valor inicial; además, la tipografía depende de Google Fonts.

**Por qué importa:** una carga offline o un fallo de red puede cambiar la apariencia, y el texto inicial puede aparecer durante el arranque.

**Fix:** eliminar el disclaimer del markup de producción o hacerlo explícitamente demo-only, y auto-hospedar las fuentes si la privacidad/offline es un requisito operativo.

**Suggested command:** `$impeccable polish`

## Persona Red Flags

**Migrador de biblioteca grande**

- No tiene búsqueda ni filtros para cientos de playlists.
- Ve velocidad, pero no ETA ni estimación útil.
- Puede iniciar una operación larga sin revisión completa de destino y consecuencias.

**Usuario preocupado por pérdida o duplicados**

- “Pistas en Tidal” no explica si las playlists se crearon, actualizaron o duplicaron.
- La lista de no encontradas se exporta, pero no tiene reintento directo.

**Usuario Tidal→Tidal**

- Origen/destino están rotulados, pero no muestran identidad concreta de cuenta.
- “Volver” durante una sync cancela sin confirmación.

## Minor Observations

- “Recomendada” no explica por qué Spotify→Tidal es la ruta recomendada.
- La nota de privacidad se repite en tres momentos; puede reservarse el detalle para el inicio y usar una versión breve durante sync.
- El stepper parece navegación, pero sus `<li>` no son interactivos; debe decidirse si es indicador o navegación real.
- La UI mínima de 980px deja poco margen frente a la ventana prevista de aproximadamente 1180px.
- La demo muestra como máximo cuatro pistas no encontradas aunque el conteo pueda ser mayor.
- `Space Grotesk` activa el detector `overused-font`; es una advertencia heurística y puede conservarse si forma parte de la identidad.

## Questions to Consider

- ¿Qué debe ver el usuario en una revisión final para confiar en el destino elegido?
- ¿Relay quiere ser una herramienta tranquila para usuarios no técnicos o una consola para operadores avanzados?
- ¿Qué significa exactamente “copiada” cuando una playlist ya existe?
- Si la solución es reintentar más tarde, ¿por qué no aparece esa acción en el cierre?
- ¿La interfaz está diseñada para la biblioteca de ejemplo o para las bibliotecas de miles de pistas del producto?
