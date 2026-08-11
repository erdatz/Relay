# Alternativas de conexión a YouTube Music desde Electron

Fecha de investigación: 2026-08-11

## Resumen ejecutivo

Relay puede ofrecer al usuario un botón normal de **Conectar con Google** sin pedirle que cree un proyecto de Google Cloud ni que edite `config.yml`. La configuración de Google debe realizarla una sola vez el publicador de Relay. Para una aplicación Electron distribuida, el flujo oficial es OAuth 2.0 para aplicaciones de escritorio: navegador del sistema, Authorization Code, PKCE, `state` y callback loopback en `127.0.0.1` con puerto aleatorio.

No existe una API pública de YouTube Music equivalente a la superficie que consume `ytmusicapi`. La opción oficial general es YouTube Data API v3, que puede enumerar playlists, sus elementos y los videos marcados con Me gusta, pero devuelve metadatos de video y no garantiza la misma biblioteca ni los metadatos musicales ricos de YouTube Music. Por eso, antes de migrar el backend, conviene hacer una prueba comparativa con cuentas reales.

Google Data Portability API es el mejor encaje conceptual para una herramienta de migración: puede exportar la biblioteca de YouTube Music y playlists, incluyendo título, álbum y artista. Sin embargo, requiere aprobación de Google, genera archivos de forma asíncrona y actualmente solo está disponible en la UE, Reino Unido y Suiza. No sirve como método global ni para usuarios en Bolivia.

El login embebido y la captura de cookies actuales deben considerarse un modo heredado/de desarrollo, no el camino principal de un producto público. Google prohíbe dirigir OAuth a un user-agent embebido, exige registrar el tipo de cliente correcto y las políticas de YouTube prohíben APIs no documentadas y scraping.

## Estado actual de Relay

- `electron/app.js` presenta primero el copiado manual de cookie y deja el login embebido como alternativa.
- `electron/main.js` deshabilita Client Hints, suplanta un User-Agent de Chrome, abre `music.youtube.com` dentro de un `BrowserWindow` y captura `Cookie` y `SAPISIDHASH` de peticiones a `/youtubei/v1/*`.
- El OAuth existente delega al usuario la provisión de `client_id` y `client_secret` en `config.yml` y llama a `ytmusicapi.setup_oauth`.
- `ytmusicapi` se presenta como una API no oficial. Su OAuth documentado usa credenciales de tipo **TVs and Limited Input devices**, no un cliente Desktop.

Esto explica la fricción actual: Relay está trasladando al usuario final una tarea que corresponde al publicador, y el atajo embebido depende de una sesión web y de endpoints internos.

## Alternativas evaluadas

### 1. YouTube Data API + OAuth Desktop (recomendación global)

Experiencia del usuario:

1. Clic en **Conectar con Google**.
2. Se abre el navegador predeterminado, donde el usuario elige su cuenta y acepta acceso de solo lectura.
3. Google redirige a `http://127.0.0.1:<puerto-aleatorio>`; Relay recibe el código y termina automáticamente.

La app debe generar PKCE y `state`, escuchar solo en loopback y abrir la autorización con `shell.openExternal`. El proyecto, pantalla de consentimiento y cliente OAuth pertenecen a Relay. El usuario nunca ve el Client ID ni toca YAML. Google documenta el loopback para Desktop y recomienda PKCE; el `client_secret` es opcional en el intercambio de una app instalada y no puede tratarse como un secreto confidencial.

Capacidad oficial relevante:

- `playlists.list(mine=true)` enumera las playlists de la cuenta autorizada.
- `playlistItems.list` obtiene los videos de cada playlist.
- `videos.list(myRating=like)` o la playlist `relatedPlaylists.likes` obtiene los videos que el usuario marcó con Me gusta.
- `videos.list` aporta título, canal y duración.

Limitación: son entidades de YouTube, no entidades musicales. No hay campos contractuales equivalentes a `artists[]` y `album` para cada canción. Relay tendría que adaptar títulos/canales y podría perder calidad de matching frente a `ytmusicapi`.

Prueba previa recomendada: comparar en 3-5 cuentas (a) número e IDs de playlists, (b) tamaño de Me gusta, (c) canciones visibles en YouTube Music pero ausentes en Data API, y (d) tasa de matches Tidal usando ambos proveedores.

Fuentes:

- [OAuth 2.0 for iOS & Desktop Apps](https://developers.google.com/identity/protocols/oauth2/native-app)
- [OAuth 2.0 for Mobile & Desktop Apps — YouTube Data API](https://developers.google.com/youtube/v3/guides/auth/installed-apps)
- [YouTube Data API: playlists](https://developers.google.com/youtube/v3/guides/implementation/playlists)
- [YouTube Data API: ratings/liked videos](https://developers.google.com/youtube/v3/guides/implementation/ratings)
- [PlaylistItems resource](https://developers.google.com/youtube/v3/docs/playlistItems)
- [Videos resource](https://developers.google.com/youtube/v3/docs/videos)

### 2. Google Data Portability API (mejor fidelidad, alcance regional)

La API está diseñada para que una aplicación mueva una copia de datos de Google. Los scopes `dataportability.youtube.music` y los scopes de playlists públicas, privadas y no listadas coinciden con el caso de uso de Relay. El esquema de `music library songs` incluye `Video ID`, `Song Title`, `Album Title` y `Artist Name`, mejores datos para el matcher de Tidal que la Data API genérica.

Desventajas:

- Google debe aprobar la aplicación antes de publicarla y puede requerir verificación de marca, caso de uso, video y evaluación de seguridad.
- El usuario autoriza una copia única o acceso por 30/180 días; la exportación es un job y puede tardar horas o días.
- Los scopes de Data Portability no se pueden mezclar con scopes OAuth normales en la misma solicitud.
- La disponibilidad actual está limitada a la UE, Reino Unido y Suiza; Bolivia y el resto de Latinoamérica no figuran.

Conclusión: excelente integración regional/futura para **Importar biblioteca completa**, pero no reemplaza hoy el método global.

Fuentes:

- [Data Portability API](https://developers.google.com/data-portability)
- [Configuración OAuth de Data Portability](https://developers.google.com/data-portability/user-guide/configure-oauth)
- [Esquema de YouTube y YouTube Music](https://developers.google.com/data-portability/schema-reference/youtube)
- [Disponibilidad por país y experiencia del usuario](https://support.google.com/accounts/answer/14452558)

### 3. OAuth de `ytmusicapi` con credenciales de Relay (solo beta/interno)

Relay podría dejar de pedir credenciales a cada usuario, administrar un único cliente y automatizar el Device Flow: abrir la URL, mostrar el código y sondear hasta completar. Esto mejora mucho la UX y conserva los metadatos ricos de `ytmusicapi`.

No es recomendable para una publicación amplia:

- La documentación de `ytmusicapi` exige un cliente **TVs and Limited Input devices** y usa Device Flow.
- La política OAuth de Google exige escoger el tipo de cliente correspondiente a la plataforma; Electron es Desktop, no TV.
- `ytmusicapi` usa endpoints internos/no documentados de YouTube Music. Las políticas de YouTube prohíben usar APIs no documentadas, reverse engineering y scraping.

También se podría experimentar con un token obtenido mediante Desktop OAuth + PKCE y adaptarlo al formato de `ytmusicapi`; el refresh grant es técnicamente compatible, pero el acceso a InnerTube seguiría siendo no documentado. Debe tratarse como un spike, no como solución de cumplimiento.

Fuentes:

- [`ytmusicapi`: OAuth authentication](https://ytmusicapi.readthedocs.io/en/stable/setup/oauth.html)
- [`ytmusicapi`: Browser authentication](https://ytmusicapi.readthedocs.io/en/stable/setup/browser.html)
- [`ytmusicapi` se define como API no oficial](https://github.com/sigma67/ytmusicapi)
- [YouTube API Services Developer Policies](https://developers.google.com/youtube/terms/developer-policies)

### 4. Extensión de navegador compañera (posible, no preferida)

Una extensión con permiso `cookies` y host permission para YouTube podría leer cookies de la sesión y entregarlas a Relay mediante Native Messaging. Para el usuario sería un clic después de instalar la extensión.

El coste es alto: hay que mantener extensiones por navegador, pasar revisión de tienda, registrar el native messaging host durante la instalación y custodiar una credencial que equivale a una sesión de Google. Además, el backend continuaría usando la API no oficial. Solo tendría sentido para un despliegue controlado donde OAuth/Data API no cubra la biblioteca.

Fuentes:

- [Chrome `cookies` API](https://developer.chrome.com/docs/extensions/reference/api/cookies)
- [Chrome Native Messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging)

### 5. Importación sin cuenta

Como vía de baja fricción, Relay puede aceptar la URL de una playlist pública/no listada y migrarla sin conectar toda la cuenta. No cubre playlists privadas ni Me gusta, pero elimina OAuth para migraciones puntuales y funciona como fallback cuando el usuario no desea autorizar acceso.

## Riesgos del login embebido actual

Google establece que una aplicación no debe dirigir OAuth a un user-agent embebido controlado por el desarrollador. El código actual además suplanta Chrome y captura cookies de sesión, lo que explica errores como “This browser or app may not be secure” y crea una superficie sensible de seguridad. No es conveniente seguir invirtiendo en evadir esa detección.

Fuentes:

- [Google OAuth 2.0 Policies](https://developers.google.com/identity/protocols/oauth2/policies)
- [Electron security checklist](https://www.electronjs.org/docs/latest/tutorial/security)

## Arquitectura y UX recomendadas

1. Botón principal **Conectar con Google**.
2. OAuth Desktop en el proceso principal de Electron: Authorization Code + PKCE + `state`, navegador del sistema y loopback aleatorio.
3. Solicitar inicialmente solo `youtube.readonly` y usar YouTube Data API.
4. Guardar refresh/access tokens bajo `app.getPath("userData")`, cifrados con `safeStorage`; no dejar `oauth.json` o cookies legibles en la raíz del proyecto.
5. Al desconectar, revocar el grant y borrar el material local.
6. Añadir **Importar por enlace** como opción sin cuenta.
7. Mover el pegado manual de cookie a **Opciones avanzadas / método heredado**, con una advertencia clara; retirar el login Google embebido del camino principal.
8. Ejecutar el benchmark de cobertura antes de reemplazar `ytmusicapi`.
9. Si el producto apunta a Europa, evaluar Data Portability como flujo de máxima fidelidad.

Electron ofrece `safeStorage` para proteger strings en disco con mecanismos del sistema operativo: [documentación oficial](https://www.electronjs.org/docs/latest/api/safe-storage).

## Decisión sugerida

- **Producto público/global:** OAuth Desktop + YouTube Data API, sujeto al benchmark de cobertura.
- **Europa y máxima fidelidad:** Data Portability API como flujo adicional asíncrono.
- **Beta técnica/personal:** conservar `ytmusicapi` y cookies solo como fallback explícito.
- **No recomendar:** login de Google dentro de `BrowserWindow`, suplantación de User-Agent o pedir al usuario que cree su propio Client ID/Secret.
