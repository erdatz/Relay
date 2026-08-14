import { describe, it, expect } from 'vitest';
import Selection from '../selection.js';

const demoData = {
  PLAYLISTS_SPOTIFY: [
    { id: 'fav', name: 'Favoritos', count: 128, liked: true },
    { id: 'chill', name: 'Chill Focus', count: 84 },
    { id: 'gym', name: 'Gym Rotation', count: 57 },
  ],
  PLAYLISTS_YT: [
    { id: 'yt-liked', name: 'Me gusta', count: 213, liked: true },
    { id: 'yt-mix1', name: 'Mix de descubrimiento', count: 50 },
  ],
  PLAYLISTS_TIDAL: [
    { id: 't-fav', name: 'Mis favoritos', count: 342, isFavorites: true },
    { id: 't-chill', name: 'Chill Vibes', count: 64 },
  ],
};
const demoFavorites = 342;
const SENTINEL = 'Favorites / Tracks';
const selected = (ids) => new Set(ids);

describe('playlistDataFor', () => {
  it('devuelve la lista de YouTube para las rutas con origen ytmusic', () => {
    expect(Selection.playlistDataFor('yt', demoData)).toBe(demoData.PLAYLISTS_YT);
    expect(Selection.playlistDataFor('ys', demoData)).toBe(demoData.PLAYLISTS_YT);
  });

  it('devuelve la lista de Spotify para las rutas con origen spotify', () => {
    expect(Selection.playlistDataFor('st', demoData)).toBe(demoData.PLAYLISTS_SPOTIFY);
    expect(Selection.playlistDataFor('ss', demoData)).toBe(demoData.PLAYLISTS_SPOTIFY);
    expect(Selection.playlistDataFor('sy', demoData)).toBe(demoData.PLAYLISTS_SPOTIFY);
  });

  it('devuelve la lista de Tidal para las rutas con origen tidal', () => {
    expect(Selection.playlistDataFor('tt', demoData)).toBe(demoData.PLAYLISTS_TIDAL);
    expect(Selection.playlistDataFor('ts', demoData)).toBe(demoData.PLAYLISTS_TIDAL);
    expect(Selection.playlistDataFor('ty', demoData)).toBe(demoData.PLAYLISTS_TIDAL);
  });
});

describe('selectedPlaylists', () => {
  it('filtra por los ids seleccionados', () => {
    const result = Selection.selectedPlaylists({
      route: 'st',
      selected: selected(['fav', 'gym']),
      demoData,
    });
    expect(result.map((p) => p.id)).toEqual(['fav', 'gym']);
  });

  it('devuelve lista vacía sin selección', () => {
    const result = Selection.selectedPlaylists({
      route: 'yt',
      selected: selected([]),
      demoData,
    });
    expect(result).toEqual([]);
  });
});

describe('routeTotal', () => {
  it('suma los counts de las playlists seleccionadas (st)', () => {
    const total = Selection.routeTotal({
      route: 'st',
      selected: selected(['fav', 'chill']),
      demoData,
      demoFavorites,
    });
    expect(total).toBe(212);
  });

  it('usa el número de favoritos demo para la ruta tt', () => {
    const total = Selection.routeTotal({
      route: 'tt',
      selected: selected([]),
      demoData,
      demoFavorites,
    });
    expect(total).toBe(342);
  });
});

describe('selectionScope', () => {
  it('demo st: cuenta playlists y canciones seleccionadas', () => {
    const scope = Selection.selectionScope({
      route: 'st',
      real: false,
      stMode: 'all',
      selected: selected(['fav', 'chill']),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 2, songs: 212 });
  });

  it('demo st sin selección: alcance vacío', () => {
    const scope = Selection.selectionScope({
      route: 'st',
      real: false,
      stMode: 'all',
      selected: selected([]),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 0, songs: 0 });
  });

  it('demo tt: una playlist, favoritos demo', () => {
    const scope = Selection.selectionScope({
      route: 'tt',
      real: false,
      stMode: 'all',
      selected: selected([]),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 342 });
  });

  it('real tt sin listas cargadas: canciones desconocidas (0)', () => {
    const scope = Selection.selectionScope({
      route: 'tt',
      real: true,
      stMode: 'all',
      selected: selected([]),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 0 });
  });

  it('real tt con listas: cuenta los favoritos de la cuenta origen', () => {
    const scope = Selection.selectionScope({
      route: 'tt',
      real: true,
      stMode: 'all',
      selected: selected([]),
      ttSource: SENTINEL,
      ttSourcePlaylists: [
        { isFavorites: true, count: 77 },
        { name: 'Playlist X', count: 5 },
      ],
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 77 });
  });

  it('real tt con listas: cuenta la playlist elegida por nombre', () => {
    const scope = Selection.selectionScope({
      route: 'tt',
      real: true,
      stMode: 'all',
      selected: selected([]),
      ttSource: 'Playlist X',
      ttSourcePlaylists: [
        { isFavorites: true, count: 77 },
        { name: 'Playlist X', count: 5 },
      ],
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 5 });
  });

  it('real tt con listas y nombre inexistente: canciones 0', () => {
    const scope = Selection.selectionScope({
      route: 'tt',
      real: true,
      stMode: 'all',
      selected: selected([]),
      ttSource: 'No existe',
      ttSourcePlaylists: [{ isFavorites: true, count: 77 }],
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 0 });
  });

  it('real st modo "all": toda la biblioteca', () => {
    const scope = Selection.selectionScope({
      route: 'st',
      real: true,
      stMode: 'all',
      selected: selected([]),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: null, songs: 0 });
  });

  it('real st modo favorites y uri: una playlist, canciones por conocer', () => {
    const base = {
      route: 'st',
      real: true,
      selected: selected([]),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    };
    expect(Selection.selectionScope({ ...base, stMode: 'favorites' })).toEqual({ playlists: 1, songs: 0 });
    expect(Selection.selectionScope({ ...base, stMode: 'uri' })).toEqual({ playlists: 1, songs: 0 });
  });

  it('real st modo playlists: cuenta las seleccionadas', () => {
    const scope = Selection.selectionScope({
      route: 'st',
      real: true,
      stMode: 'playlists',
      selected: selected(['a', 'b', 'c']),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 3, songs: 0 });
  });

  it('real yt: cuenta las playlists seleccionadas', () => {
    const scope = Selection.selectionScope({
      route: 'yt',
      real: true,
      stMode: 'all',
      selected: selected(['p1', 'p2']),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 2, songs: 0 });
  });

  it('demo yt: cuenta con los datos demo', () => {
    const scope = Selection.selectionScope({
      route: 'yt',
      real: false,
      stMode: 'all',
      selected: selected(['yt-liked', 'yt-mix1']),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 2, songs: 263 });
  });
});

describe('scopeLabel', () => {
  it('modo "todo": etiqueta de biblioteca completa', () => {
    expect(Selection.scopeLabel({ playlists: null })).toBe('Toda tu biblioteca');
  });

  it('singular con una playlist', () => {
    expect(Selection.scopeLabel({ playlists: 1 })).toBe('1 playlist');
  });

  it('plural con varias playlists', () => {
    expect(Selection.scopeLabel({ playlists: 3 })).toBe('3 playlists');
  });
});

describe('selectionScope: rutas nuevas', () => {
  const demoData = {
    PLAYLISTS_SPOTIFY: [
      { id: 'fav', name: 'Favoritos', count: 128, liked: true },
      { id: 'chill', name: 'Chill Focus', count: 84 },
    ],
    PLAYLISTS_YT: [{ id: 'yt-liked', name: 'Me gusta', count: 213, liked: true }],
    PLAYLISTS_TIDAL: [
      { id: 't-fav', name: 'Mis favoritos', count: 342, isFavorites: true },
      { id: 't-chill', name: 'Chill Vibes', count: 64 },
    ],
  };
  const demoFavorites = 342;
  const SENTINEL = 'Favorites / Tracks';

  it('ss real con listas cargadas: cuenta con el ítem origen', () => {
    const scope = Selection.selectionScope({
      route: 'ss',
      real: true,
      stMode: 'all',
      selected: new Set(),
      ttSource: 'Chill Vibes',
      ttSourcePlaylists: demoData.PLAYLISTS_TIDAL,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 64 });
  });

  it('ts real sin listas cargadas: alcance por cuenta', () => {
    const scope = Selection.selectionScope({
      route: 'ts',
      real: true,
      stMode: 'all',
      selected: new Set(),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 0 });
  });

  it('ts demo: cuenta con los favoritos de la cuenta origen', () => {
    const scope = Selection.selectionScope({
      route: 'ts',
      real: false,
      stMode: 'all',
      selected: new Set(),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 342 });
  });

  it('ys real: cuenta las playlists seleccionadas', () => {
    const scope = Selection.selectionScope({
      route: 'ys',
      real: true,
      stMode: 'all',
      selected: new Set(['yt-liked']),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 1, songs: 0 });
  });

  it('sy demo: suma los counts de las playlists seleccionadas', () => {
    const scope = Selection.selectionScope({
      route: 'sy',
      real: false,
      stMode: 'all',
      selected: new Set(['fav', 'chill']),
      ttSource: SENTINEL,
      ttSourcePlaylists: null,
      favoritesSentinel: SENTINEL,
      demoData,
      demoFavorites,
    });
    expect(scope).toEqual({ playlists: 2, songs: 212 });
  });
});

describe('ttTargetLabel', () => {
  it('demo: el nombre escrito o el default', () => {
    expect(Selection.ttTargetLabel({ real: false, playlistName: 'Mi copia' })).toBe('Mi copia');
    expect(Selection.ttTargetLabel({ real: false, playlistName: '' })).toBe('Mis favoritos');
  });

  it('real favoritos: "Mis favoritos"', () => {
    expect(
      Selection.ttTargetLabel({ real: true, ttTargetMode: 'favorites', ttTargetName: '', playlistName: 'X' })
    ).toBe('Mis favoritos');
  });

  it('real playlist existente: el nombre elegido', () => {
    expect(
      Selection.ttTargetLabel({ real: true, ttTargetMode: 'existing', ttTargetName: 'Playlist X', playlistName: '' })
    ).toBe('Playlist X');
  });

  it('real playlist nueva: el nombre escrito', () => {
    expect(
      Selection.ttTargetLabel({ real: true, ttTargetMode: 'new', ttTargetName: '', playlistName: 'Nueva' })
    ).toBe('Nueva');
  });
});
