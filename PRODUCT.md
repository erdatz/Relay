# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Personas que migran su música desde Spotify o YouTube Music a Tidal — o entre dos cuentas Tidal — con bibliotecas grandes (miles de pistas) y que no quieren perder playlists ni favoritos en el cambio. Confirmado por el usuario: el público primario son migradores con bibliotecas grandes, no el usuario técnico que operaría el CLI directamente.

## Product Purpose

Relay es la app de escritorio sobre el CLI `spotify_to_tidal`: mueve playlists y favoritos entre Spotify, YouTube Music y Tidal con tres rutas (Spotify→Tidal, YouTube Music→Tidal, Tidal→Tidal entre dos cuentas). El éxito de una sincronización es que la biblioteca del usuario quede copiada en la cuenta destino con la mínima pérdida posible, sabiendo exactamente qué canciones no se encontraron y pudiendo reintentarlas más tarde.

## Positioning

Local y privado — confirmado por el usuario como la promesa central. Toda la sincronización ocurre en la máquina del usuario: nada se sube a un servidor y las credenciales no se guardan (la autorización expira al cerrar la app). A diferencia de herramientas web de migración que reciben acceso a la cuenta del usuario a través de un servidor, Relay nunca ve ni retiene la música de nadie. La velocidad con bibliotecas grandes (ISRC + fuzzy matching + paralelismo) es un atributo de ingeniería, no la promesa de cabecera.

## Operating Context

- App de escritorio Tauri v2 (ventana inicial y mínima 980×700, sin máximo — resizable hasta pantalla completa; shell Rust en `src-tauri/`) que envuelve el CLI Python; el CLI sigue disponible por terminal para uso avanzado (scripts `spotify_to_tidal` y `spotify_to_tidal_reimport`).
- El usuario tiene cuentas reales: Spotify (requiere app de desarrollador con `client_id`/`client_secret` en `config.yml`), Tidal y/o YouTube Music.
- Flujo guiado de 4 pasos: Conectar → Seleccionar → Sincronizar → Resultados, con estados de conexión por servicio visibles desde el inicio.
- Los flujos de autenticación abren el navegador del usuario (OAuth de Spotify, `tidalapi`, OAuth de YouTube Music).
- Windows es el entorno primario conocido (rutas `.venv\Scripts`); el shell contempla `.venv/bin` en Linux/macOS y el motor empaquetado (PyInstaller) para la distribución.

## Capabilities and Constraints

Capacidades confirmadas:
- Rutas (8 pares entre Spotify, YouTube Music y Tidal): Spotify→Tidal (todo, solo favoritos, o una playlist por URI), YouTube Music→Tidal (playlists o Me gusta), Tidal→Tidal entre dos cuentas (favoritos de la cuenta origen o una playlist nombrada, con nombre de playlist destino configurable), Spotify→Spotify entre dos cuentas (favoritos o playlist por id; destino por nombre reutilizado/creado o playlist existente), Tidal→Spotify, YouTube Music→Spotify, Tidal→YouTube Music y Spotify→YouTube Music (destino por nombre).
- Selección de ruta por modelo "Desde → Hacia" en la UI: dos grupos de tarjetas de servicio (origen/destino) en lugar de una lista de rutas; el resto del flujo guiado (Conectar → Seleccionar → Sincronizar → Resultados) se reutiliza.
- Emparejamiento: fast-path ISRC + fuzzy matching para pares con búsqueda (destinos Spotify/YouTube); copia directa por id entre cuentas del mismo servicio (Tidal→Tidal, Spotify→Spotify); manejo de reintentos y rate limits; procesamiento paralelo; pensado para bibliotecas grandes.
- Las pistas no encontradas se listan al final y se exportan (CSV/TXT); el script `reimport` las reintenta después en una playlist de Tidal.
- La ruta Tidal→Tidal usa sesiones separadas por cuenta (`.session_source.yml` / `.session_target.yml`); Spotify→Spotify usa caches de token por cuenta (`.cache-spotify-source` / `.cache-spotify-target`); los demás servicios usan sus propios archivos de sesión.

Restricciones:
- Requiere Python ≥3.10 y el CLI instalado en un venv del proyecto.
- Las sesiones de YouTube Music por headers expiran (~1 h); `oauth.json` cubre sesiones largas.
- Rate limits de Tidal (HTTP 429): se mitigan bajando `max_concurrency` / `rate_limit` en `config.yml`.
- **YouTube Music como destino exige la conexión manual por headers**: el OAuth oficial de Google solo pide `youtube.readonly` y no puede crear playlists; la UI avisa cuando la ruta hacia YouTube está seleccionada con conexión oficial.
- La UI declara que las credenciales no se guardan y la autorización expira al cerrar la app.
- Sin decidir: empaquetado/distribución de la app de escritorio (instalador, firmado, plataformas de lanzamiento) — no hay evidencia de un build publicado.

## Brand Commitments

- Nombre del producto: **Relay** (`productName` en `src-tauri/tauri.conf.json`, título de ventana y cabecera de la UI). El repo y el CLI conservan el nombre `spotify_to_tidal`.
- Idioma de la UI: español únicamente (confirmado por el usuario). El README técnico está en inglés.
- Copy de privacidad ya comprometido y vigente en la UI: «Todo ocurre en tu máquina: nada se sube a un servidor» y «Tu sesión queda guardada en este equipo. Puedes cerrarla cuando quieras con Desconectar» (el logout por servicio es parte del flujo, F2).
- Tono del copy: español llano, directo, sin jerga técnica innecesaria («Conecta las cuentas», «Elige qué mover», «Listo»).

## Evidence on Hand

- `README.md`: documentación completa del CLI (rutas, configuración, troubleshooting).
- `src-tauri/` (shell Rust): 14 comandos IPC al CLI real (env check, auth, sync, export, listados), OAuth Desktop de Google (PKCE + loopback) y token store sobre keyring; `src-tauri/ui/` tiene el frontend completo (index.html, app.js, styles.css, summary-parser.js, tt-copy.js, relay-adapter.js).
- `src/spotify_to_tidal/`: arquitectura por capas (domain / providers / services / infrastructure / config / cli / scripts) con tests en `tests/` (unit + integration, pytest).
- No hay testimonios, clientes, prensa ni métricas de uso. No fabricar ninguno.

## Product Principles

1. **Local-first**: la sincronización vive en la máquina del usuario; el producto nunca transmite datos de la biblioteca a un servidor.
2. **Fiabilidad a escala**: está construido para bibliotecas grandes — fast-path ISRC, fuzzy matching, reintentos/rate limits y procesamiento paralelo.
3. **El escritorio guía, el CLI manda**: la app estructura el motor en un flujo de 4 pasos con estados claros; el CLI queda disponible para el uso avanzado.
4. **Cero pérdida silenciosa**: toda sincronización termina con un desglose explícito de encontradas/no encontradas, y lo no encontrado es exportable y reintentable.
