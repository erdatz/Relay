import { describe, it, expect, vi } from 'vitest';
import DemoAdapter from '../demo-adapter.js';

const demoData = {
  TIDAL_FAVORITES: 342,
  PLAYLISTS_SPOTIFY: [
    { id: 'fav', name: 'Favoritos', count: 128, liked: true },
    { id: 'chill', name: 'Chill Focus', count: 84 },
  ],
  PLAYLISTS_YT: [{ id: 'yt-liked', name: 'Me gusta', count: 213, liked: true }],
  PLAYLISTS_TIDAL: [
    { id: 't-fav', name: 'Mis favoritos', count: 342, isFavorites: true },
    { id: 't-chill', name: 'Chill Vibes', count: 64 },
    { id: 't-workout', name: 'Workout Mix', count: 51 },
    { id: 't-90s', name: '90s Classics', count: 96 },
  ],
};
const SENTINEL = 'Favorites / Tracks';
const create = (overrides = {}) =>
  DemoAdapter.createDemoAdapter({ demoData, favoritesSentinel: SENTINEL, reduced: true, ...overrides });

describe('createDemoAdapter', () => {
  it('marca el modo demo', () => {
    expect(create().mode).toBe('demo');
  });

  it('envCheck resuelve null (sin entorno real)', async () => {
    expect(await create().envCheck()).toBeNull();
  });

  it('authStart y authLogout resuelven ok', async () => {
    const a = create();
    expect(await a.authStart('spotify')).toEqual({ ok: true });
    expect(await a.authLogout('spotify')).toEqual({ ok: true, removed: [] });
  });

  it('las suscripciones de canal devuelven un unsubscribe que no rompe', () => {
    const a = create();
    expect(a.onAuthLine(() => {})).toBeTypeOf('function');
    expect(a.onSyncLine(() => {})).toBeTypeOf('function');
    expect(a.onSyncExit(() => {})).toBeTypeOf('function');
  });

  it('listSpotify devuelve la lista demo de Spotify', async () => {
    const res = await create().listSpotify();
    expect(res.ok).toBe(true);
    expect(res.items).toHaveLength(2);
    expect(res.items[0].id).toBe('fav');
  });

  it('listYtmusic devuelve la lista demo de YouTube', async () => {
    const res = await create().listYtmusic();
    expect(res.ok).toBe(true);
    expect(res.items).toHaveLength(1);
  });

  it('listTidalPlaylists devuelve favoritos y playlists demo', async () => {
    const res = await create().listTidalPlaylists('source');
    expect(res.ok).toBe(true);
    expect(res.items[0]).toEqual({ isFavorites: true, count: 342 });
    expect(res.items.length).toBe(4);
  });

  it('readNotFound devuelve líneas vacías', async () => {
    expect(await create().readNotFound()).toEqual({ lines: [] });
  });

  it('syncStart/syncCancel/exportOpen/ytmusicSetup resuelven ok', async () => {
    const a = create();
    expect(await a.syncStart({ route: 'st', options: {} })).toEqual({ ok: true });
    expect(await a.syncCancel()).toEqual({ ok: true });
    expect(await a.exportOpen()).toBeUndefined();
    expect(await a.ytmusicSetup('Cookie: x')).toEqual({ ok: true });
  });

  it('ytmusicOAuthStart resuelve ok con cuenta de prueba', async () => {
    const res = await create().ytmusicOAuthStart();
    expect(res).toEqual({ ok: true, label: 'Cuenta de prueba' });
  });

  it('openExternal abre la URL en una ventana nueva', async () => {
    const open = vi.fn();
    vi.stubGlobal('open', open);
    try {
      await create().openExternal('https://music.youtube.com');
      expect(open).toHaveBeenCalledWith('https://music.youtube.com', '_blank');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('las operaciones de ventana no rompen sin shell', async () => {
    const a = create();
    expect(await a.winMinimize()).toBeUndefined();
    expect(await a.winMaximize()).toBeUndefined();
    expect(await a.winClose()).toBeUndefined();
  });
});
