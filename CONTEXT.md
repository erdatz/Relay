# Relay (UI de escritorio)

Contexto del producto Relay: la app de escritorio (Tauri) que guía la migración de playlists y favoritos entre Spotify, YouTube Music y Tidal a través del CLI `spotify_to_tidal`. El lenguaje de este contexto es el de la UI (español); los identificadores en código conservan su forma en inglés.

## Rutas

**Ruta**:
Cada dirección de migración soportada: Spotify→Tidal (`st`), YouTube Music→Tidal (`yt`) y Tidal→Tidal (`tt`).
_Avoid_: ruta de migración, ruta de copia

**st**:
La ruta que mueve playlists o favoritos de Spotify a Tidal. Puede mover toda la biblioteca, solo favoritos, o una playlist individual por enlace/URI.

**yt**:
La ruta que mueve playlists o Me gusta de YouTube Music a Tidal.

**tt**:
La ruta que copia entre dos cuentas Tidal: los favoritos de la cuenta origen o una playlist nombrada, hacia favoritos, una playlist existente o una playlist nueva con nombre configurable.

## Cuentas y sesiones

**Cuenta origen**:
La cuenta desde la que se saca la música. En st es Spotify; en yt es YouTube Music; en tt es la cuenta Tidal origen.

**Cuenta destino**:
La cuenta Tidal donde se crean o actualizan las playlists. En tt es una segunda cuenta Tidal, distinta de la origen.

**Sesión**:
Autorización guardada localmente para un servicio (archivo de sesión u OAuth). Existe por servicio, y las cuentas origen y destino de tt tienen sesiones separadas. Cerrar la sesión desconecta el servicio.
_Avoid_: login, token

**Configurado sin sesión**:
Estado de un servicio que tiene credenciales de configuración (p. ej. Spotify con `client_id`/`client_secret`) pero ninguna autorización activa: la tarjeta queda en «Configurado, sin sesión» y Conectar sigue disponible.

## Contenido musical

**Playlist**:
Una lista de pistas de una cuenta; la unidad de selección y de creación en el destino.

**Favoritos**:
La colección de Me gusta de una cuenta; cuenta como una playlist virtual (sentinel «Favorites / Tracks» en tt).
_Avoid_: likes, gustados

**Alcance de la selección**:
Lo que el usuario elige mover en una sincronización: playlists seleccionadas, toda la biblioteca (st), favoritos, o una playlist por URI. Se resume y se confirma antes de sincronizar.

## Sincronización y resultados

**Sincronización**:
La corrida que copia el alcance a la cuenta destino, creando o actualizando playlists. Termina con un desglose explícito de coincidencias y no encontradas.
_Avoid_: sync, corrida

**Coincidencia**:
Pista del alcance que se empareja con una pista de Tidal y queda copiada.
_Avoid_: match, encontrada

**No encontrada**:
Pista que no se pudo emparejar; se lista en los resultados, es exportable (CSV/TXT) y reintentable.
_Avoid_: faltante, missing

**Reimport**:
Reintento de las no encontradas de una sincronización previa, en una playlist nueva de Tidal.

**Preview / Analizar**:
Modo de la ruta yt que analiza el alcance y muestra lo que se movería sin tocar la cuenta destino.

## El flujo

**Paso**:
Cada etapa del flujo guiado: Conectar → Seleccionar (Configurar en tt) → Sincronizar → Resultados.
_Avoid_: screen, pantalla

**Revisión del alcance**:
La confirmación previa a sincronizar que resume ruta, origen, destino y el alcance (playlists y canciones).
