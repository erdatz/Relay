---
target: desktop-ui/index.html
total_score: 25
max_score: 40
na_heuristics: 
p0_count: 0
p1_count: 4
timestamp: 2026-08-09T05-58-29Z
slug: desktop-ui-index-html
---
## Design Health Score

| # | Heuristic | Score | Key Issue |
|---|---|---:|---|
| 1 | Visibility of System Status | 3/4 | Stepper, estados de cuenta y progreso son claros; faltan estados accesibles y una semántica explícita para resultados parciales. |
| 2 | Match System / Real World | 3/4 | El lenguaje principal es comprensible, pero aparecen logs en inglés y términos ambiguos como “playlist actualizada”. |
| 3 | User Control and Freedom | 2/4 | Hay volver/cancelar, pero cancelar en una sincronización real no explica consecuencias ni confirma el abandono. |
| 4 | Consistency and Standards | 2/4 | La visual es consistente, pero el producto mezcla español e inglés y alterna etiquetas de cuenta origen/destino. |
| 5 | Error Prevention | 3/4 | Se deshabilitan acciones inválidas y se validan URI/nombre; falta confirmar alcance y volumen antes de una migración masiva. |
| 6 | Recognition Rather Than Recall | 3/4 | Las rutas, cuentas y cantidades se mantienen visibles; falta un resumen final de lo que se va a sincronizar antes de iniciar. |
| 7 | Flexibility and Efficiency | 3/4 | Hay selección total, modos Spotify y exportación; faltan reanudación e historial visibles para bibliotecas grandes. |
| 8 | Aesthetic and Minimalist Design | 3/4 | La dirección dark/chartreuse está bien resuelta, aunque footer, chips y metadatos compiten con la tarea. |
| 9 | Error Recovery | 2/4 | Existe reintento para playlists, pero OAuth, CLI ausente, rate limits y fallos de sync no ofrecen suficiente guía accionable. |
| 10 | Help and Documentation | 1/4 | No hay ayuda contextual para configurar Spotify, resolver sesiones expiradas o interpretar coincidencias y pistas no encontradas. |
| **Total** | | **25/40** | Base visual fuerte; la confianza operativa y la recuperación son el mayor déficit. |

## Design Specificity Verdict

**LLM assessment:** Relay se siente bastante específico: utilidad de escritorio dark, acento chartreuse, tipografía técnica y flujo explícito de cuatro etapas. No es un formulario intercambiable. La especificidad se debilita cuando el producto real muestra estados y logs de demo, mezcla idiomas y usa “Spotify a Tidal” como título aunque soporta tres rutas.

**Deterministic scan:** El detector encontró 1 warning en `desktop-ui/index.html:10`: regla `overused-font`, por importar `Space Grotesk` desde Google Fonts. Es una señal heurística, no un defecto confirmado: la tipografía puede ser una elección intencional de marca. No se detectaron errores adicionales.

**Visual/browser evidence:** La inspección de navegador no pudo ejecutarse porque Playwright no está disponible (`require('playwright')` falló); por tanto no hay overlay [Human] ni conclusiones de viewport. El servidor local se inició como parte del intento, pero el proceso ya había terminado cuando se intentó detenerlo.

## Overall Impression

Relay tiene una base visual coherente y una secuencia comprensible, pero todavía comunica “prototipo confiable” en vez de “herramienta segura para mover miles de pistas”. La mayor oportunidad no es decorar más: es hacer que privacidad, alcance, progreso parcial y recuperación sean inequívocos en el momento de mayor riesgo.

## What's Working

- **Dirección visual reconocible:** los tokens de `desktop-ui/styles.css:13-35` crean una identidad contenida y técnica, apropiada para una herramienta local-first.
- **Flujo estructurado:** el stepper de `desktop-ui/index.html:43-63` divide una tarea compleja en Conectar → Seleccionar → Sincronizar → Resultados.
- **Honestidad sobre pérdidas:** la pantalla final lista canciones no encontradas y ofrece exportación (`desktop-ui/index.html:398-411`), alineada con el principio de cero pérdida silenciosa.

## Priority Issues

### [P1] La promesa de privacidad contradice el estado de sesión

**Qué:** `desktop-ui/index.html:224` dice “Sin credenciales guardadas”, mientras `desktop-ui/app.js:297-301` muestra “Sesión guardada”.

**Por qué importa:** para un usuario que elige Relay por privacidad, esa contradicción puede parecer una violación de la promesa central y detener la migración antes de empezar.

**Fix:** usar lenguaje preciso como “Sesión disponible durante esta ejecución” o explicar qué archivo temporal existe, cuándo expira y qué se elimina al cerrar. Alinear el copy de todas las rutas.

**Suggested command:** `$impeccable clarify`

### [P1] La interfaz real conserva señales visibles de prototipo

**Qué:** `desktop-ui/index.html:425` afirma que la UI no conecta cuentas reales, aunque Electron sí ejecuta operaciones reales; `desktop-ui/app.js:781-839` muestra logs demo en inglés.

**Por qué importa:** destruye credibilidad, rompe el compromiso de español y hace difícil distinguir simulación, operación real y error.

**Fix:** ocultar la nota solo en modo demo, retirar cualquier disclaimer falso del modo real y localizar los mensajes de progreso y resultado.

**Suggested command:** `$impeccable polish`

### [P1] Los resultados no expresan claramente éxito parcial, cancelación o recuperación

**Qué:** `desktop-ui/index.html:356-410` prioriza `matched / total`, pero “Listo” puede sonar completo aunque falten pistas; `desktop-ui/app.js:971-980` puede mostrar “—” sin explicación.

**Por qué importa:** bibliotecas grandes necesitan saber si la copia es utilizable, qué quedó fuera y cuál es el siguiente paso. Documentar la pérdida sin facilitar la recuperación deja incompleto el producto.

**Fix:** crear estados explícitos “Completado”, “Completado con pistas no encontradas” y “Cancelado”; mostrar alcance, duplicados, playlists parciales, causa de datos ausentes y acciones “Exportar”/“Reintentar”.

**Suggested command:** `$impeccable harden`

### [P1] Falta confirmación de alcance antes de una migración masiva

**Qué:** en demo todo aparece seleccionado por defecto (`desktop-ui/app.js:515-524`) y el CTA no muestra un resumen final del volumen.

**Por qué importa:** un migrador con miles de pistas puede iniciar una operación demasiado amplia sin entender el coste ni la duración.

**Fix:** antes de sincronizar, mostrar playlists, pistas totales y una estimación de duración; pedir confirmación solo cuando el alcance sea grande o incluya favoritos completos.

**Suggested command:** `$impeccable onboard`

### [P2] El stepper comunica progreso visual, pero no suficiente control accesible

**Qué:** `desktop-ui/index.html:44-61` usa elementos visuales no interactivos y no expone `aria-current` ni estado completado; `desktop-ui/app.js:175-185` solo cambia clases.

**Por qué importa:** usuarios de teclado y lectores de pantalla no reciben una representación fiable del paso actual ni de qué pueden revisar.

**Fix:** añadir `aria-current="step"`, estados accesibles de completado y navegación hacia atrás solo en pasos seguros; retirar o justificar `role="application"` en `desktop-ui/index.html:15`.

**Suggested command:** `$impeccable audit`

## Persona Red Flags

**Jordan, primerizo no técnico**

- Debe interpretar “Sesión guardada” frente a “Sin credenciales guardadas”.
- No recibe una instrucción clara de qué hacer después de autorizar en el navegador (`desktop-ui/app.js:316-360`).
- Los logs técnicos y mensajes en inglés durante sincronización reducen comprensión y confianza.

**Alex, migrador de biblioteca grande**

- Puede iniciar “Todo” sin ver antes el volumen total ni una confirmación de alcance.
- “Velocidad” y logs reciben más protagonismo que tiempo restante, ETA o reanudación.
- Si faltan pistas, el resultado no explica de forma suficientemente accionable cómo reintentarlas.

**Usuario Tidal→Tidal preocupado por no equivocarse de cuenta**

- “Tidal · Origen” y “Tidal · Destino” tienen diferenciación visual insuficiente (`desktop-ui/index.html:190-219`).
- Autorizar la cuenta equivocada es un error de alto coste y debería requerir confirmación explícita del rol de cada cuenta.

## Minor Observations

- `desktop-ui/index.html:6` titula la app “Spotify a Tidal” aunque existen tres rutas.
- El import de `Space Grotesk` en `desktop-ui/index.html:10` activa el detector `overused-font`; validar si la tipografía es realmente distintiva o sustituirla solo si la marca lo permite.
- El SVG del logo no tiene nombre accesible, aunque los controles principales sí tienen texto.
- `role="application"` puede perjudicar navegación asistiva.
- El badge “Recomendada” usa pill aunque la regla de estilos documenta pills para chips de estado.
- La exportación real cambia “Exportar CSV” por “Abrir lista” y oculta TXT, comportamiento válido pero inesperado sin explicación.

## Questions to Consider

- ¿Qué evidencia concreta debería ver alguien para confiar en Relay más que en un migrador web, además del copy local-first?
- ¿“Listo” sigue siendo honesto cuando falta el 5% de las pistas, o debería convertirse automáticamente en “Completado con incidencias”?
- ¿Por qué mostrar velocidad antes que una predicción de tiempo restante para bibliotecas de miles de pistas?
- ¿Qué debe ocurrir si el usuario cierra la app a mitad de una migración de 20.000 pistas?
