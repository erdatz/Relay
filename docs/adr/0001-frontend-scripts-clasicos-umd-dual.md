# Frontend de Relay: scripts clásicos + módulos UMD duales, sin bundler

El frontend (`src-tauri/ui/`) se construye sin bundler: `index.html` carga scripts clásicos en orden de dependencia y los módulos puros (selection, sync-request, summary-parser, demo-data, ...) usan el patrón UMD dual — global en el navegador, `module.exports` para vitest. Se eligió así por tres razones: la CSP del shell (`script-src 'self'`) prohíbe inline/unsafe-eval y exige URLs estáticas; la UI se empaqueta tal cual (`frontendDist: "ui"`) sin paso de build; y vitest consume los módulos puros sin DOM. A cambio, el orden de carga en `index.html` es manual y los módulos se acoplan por globals — los módulos de DOM (render-*, navigation, modals) no tienen unit tests y se cubren con el smoke test del prototipo demo (`src-tauri/ui/tests/smoke-demo.py`).

Status: accepted

Considered Options:
- **Bundler (vite/rollup) con ESM**: build previo a cada cambio y política CSP menos directa; descartado por el empaquetado sin build y la CSP.
- **ES modules nativos (`<script type="module">`)**: descartado por la restricción `file://` del prototipo demo (CORS bloquea módulos por file) y porque el smoke test carga la UI directo del disco.
- **Un solo `app.js` monolítico**: era el estado previo; descartado por falta de testabilidad y de separación por responsabilidad.

Consequences:
- El orden de `<script>` en `index.html` es parte del contrato: `app.js` siempre al final; `dom.js` después de los módulos que definen sus dependencias.
- Todo módulo nuevo con lógica pura debe seguir el patrón UMD dual para poder testearse con vitest.
- Los módulos de DOM se verifican con el smoke test de navegador, no con unit tests.
