import { describe, it, expect } from 'vitest';
import SyncRequest from '../sync-request.js';

describe('isValidSpotifyUri', () => {
  it('acepta URI spotify:playlist:<id>', () => {
    expect(SyncRequest.isValidSpotifyUri('spotify:playlist:1aBcD9')).toBe(true);
  });

  it('acepta enlaces open.spotify.com/playlist/<id> (http y https)', () => {
    expect(SyncRequest.isValidSpotifyUri('https://open.spotify.com/playlist/abc123')).toBe(true);
    expect(SyncRequest.isValidSpotifyUri('http://open.spotify.com/playlist/ABC')).toBe(true);
  });

  it('acepta el ID pelado de 22 caracteres', () => {
    expect(SyncRequest.isValidSpotifyUri('abcdefghijklmnopqrstuv')).toBe(true);
  });

  it('rechaza cadenas vacías y nulas', () => {
    expect(SyncRequest.isValidSpotifyUri('')).toBe(false);
    expect(SyncRequest.isValidSpotifyUri(null)).toBe(false);
    expect(SyncRequest.isValidSpotifyUri(undefined)).toBe(false);
  });

  it('rechaza URIs de otro tipo y enlaces sin esquema', () => {
    expect(SyncRequest.isValidSpotifyUri('spotify:album:123')).toBe(false);
    expect(SyncRequest.isValidSpotifyUri('https://open.spotify.com/track/1')).toBe(false);
    expect(SyncRequest.isValidSpotifyUri('open.spotify.com/playlist/1')).toBe(false);
  });

  it('rechaza IDs pelados con longitud distinta de 22', () => {
    expect(SyncRequest.isValidSpotifyUri('abcdefghijklmnopqrstu')).toBe(false);
    expect(SyncRequest.isValidSpotifyUri('abcdefghijklmnopqrstuvw')).toBe(false);
  });
});

describe('buildSyncOptions', () => {
  const base = {
    route: 'st',
    reimportName: null,
    stMode: 'all',
    stUri: '',
    selected: new Set(),
    ytMode: 'sync',
    ytTargetName: '',
    shareFavorites: false,
    shareFavoritesName: '',
    ttSource: '',
    ttTargetMode: 'favorites',
    ttTargetName: '',
    playlistName: '',
    favoritesSentinel: 'Favorites / Tracks',
  };

  it('st en modo reimport: payload con playlistName', () => {
    const options = SyncRequest.buildSyncOptions({ ...base, reimportName: 'Canciones recuperadas' });
    expect(options).toEqual({ mode: 'reimport', playlistName: 'Canciones recuperadas' });
  });

  it('st en modo uri: payload con la URI recortada', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      stMode: 'uri',
      stUri: '  https://open.spotify.com/playlist/abc123  ',
    });
    expect(options).toEqual({ mode: 'uri', uri: 'https://open.spotify.com/playlist/abc123' });
  });

  it('st en modo playlists: payload con los ids seleccionados', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      stMode: 'playlists',
      selected: new Set(['p1', 'p2']),
    });
    expect(options).toEqual({ mode: 'playlists', playlistIds: ['p1', 'p2'] });
  });

  it('st en modos all/favorites: payload con el modo pelado', () => {
    expect(SyncRequest.buildSyncOptions({ ...base, stMode: 'all' })).toEqual({ mode: 'all' });
    expect(SyncRequest.buildSyncOptions({ ...base, stMode: 'favorites' })).toEqual({ mode: 'favorites' });
  });

  it('yt: payload con modo y playlists, sin targetName si viene vacío', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'yt',
      ytMode: 'analyze',
      selected: new Set(['a']),
      ytTargetName: '  ',
    });
    expect(options).toEqual({ mode: 'analyze', playlists: ['a'] });
  });

  it('yt: incluye targetName recortado cuando hay nombre', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'yt',
      ytMode: 'sync',
      selected: new Set(['a']),
      ytTargetName: '  Mi lista  ',
    });
    expect(options).toEqual({ mode: 'sync', playlists: ['a'], targetName: 'Mi lista' });
  });

  it('tt con shareFavorites: payload favorites-export con nombre por defecto', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'tt',
      shareFavorites: true,
      shareFavoritesName: ' ',
    });
    expect(options).toEqual({ mode: 'favorites-export', playlistName: 'Mis favoritos' });
  });

  it('tt con shareFavorites: usa el nombre escrito (recortado)', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'tt',
      shareFavorites: true,
      shareFavoritesName: '  Top 2025  ',
    });
    expect(options).toEqual({ mode: 'favorites-export', playlistName: 'Top 2025' });
  });

  it('tt destino favoritos: targetName es el sentinel y source por defecto también', () => {
    const options = SyncRequest.buildSyncOptions({ ...base, route: 'tt' });
    expect(options).toEqual({ source: 'Favorites / Tracks', targetName: 'Favorites / Tracks' });
  });

  it('tt destino existente: targetName es la playlist elegida', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'tt',
      ttTargetMode: 'existing',
      ttTargetName: 'Playlist X',
    });
    expect(options).toEqual({ source: 'Favorites / Tracks', targetName: 'Playlist X' });
  });

  it('tt destino nuevo: targetName es el nombre escrito', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'tt',
      ttTargetMode: 'new',
      playlistName: 'Mi nueva lista',
    });
    expect(options).toEqual({ source: 'Favorites / Tracks', targetName: 'Mi nueva lista' });
  });

  it('tt con origen nombrado: source lleva el nombre elegido', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'tt',
      ttSource: 'Playlist de origen',
    });
    expect(options.source).toBe('Playlist de origen');
  });

  it('ss destino nuevo: payload con source y targetName', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'ss',
      ttSource: 'Liked Songs',
      ttTargetMode: 'new',
      playlistName: 'Mi copia',
    });
    expect(options).toEqual({ source: 'Liked Songs', targetName: 'Mi copia' });
  });

  it('ss destino existente: payload con targetId', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'ss',
      ttSource: '37i9dQZF1DXcBWIGoYBM5M',
      ttTargetMode: 'existing',
      ttTargetName: 'pl-existente',
    });
    expect(options).toEqual({ source: '37i9dQZF1DXcBWIGoYBM5M', targetId: 'pl-existente' });
  });

  it('ts (Tidal → Spotify): source + targetName por defecto', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'ts',
      ttSource: 'Favorites / Tracks',
      playlistName: '  Mis favoritos  ',
    });
    expect(options).toEqual({ source: 'Favorites / Tracks', targetName: 'Mis favoritos' });
  });

  it('ys (YT Music → Spotify): multi-select con playlists y targetName', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'ys',
      selected: new Set(['yt-liked', 'yt-mix1']),
      playlistName: 'Playlist destino',
    });
    expect(options).toEqual({
      mode: 'sync',
      playlists: ['yt-liked', 'yt-mix1'],
      targetName: 'Playlist destino',
    });
  });

  it('ty (Tidal → YT Music): source sentinel', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'ty',
      ttSource: 'Favorites / Tracks',
      playlistName: 'Mi lista YT',
    });
    expect(options).toEqual({ source: 'Favorites / Tracks', targetName: 'Mi lista YT' });
  });

  it('sy (Spotify → YT Music): multi-select con playlists', () => {
    const options = SyncRequest.buildSyncOptions({
      ...base,
      route: 'sy',
      selected: new Set(['37i9dQZF1DXcBWIGoYBM5M']),
      playlistName: 'Mi lista YT',
    });
    expect(options).toEqual({
      mode: 'sync',
      playlists: ['37i9dQZF1DXcBWIGoYBM5M'],
      targetName: 'Mi lista YT',
    });
  });
});
