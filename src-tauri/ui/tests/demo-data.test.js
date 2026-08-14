import { describe, it, expect } from 'vitest';
import DemoData from '../demo-data.js';

describe('demo-data', () => {
  it('playlistsFor devuelve la lista demo de Spotify para st', () => {
    const list = DemoData.playlistsFor('st');
    expect(list.length).toBe(9);
    expect(list[0]).toMatchObject({ id: 'fav', name: 'Favoritos', count: 128, liked: true });
  });

  it('playlistsFor devuelve la lista demo de YouTube para yt', () => {
    const list = DemoData.playlistsFor('yt');
    expect(list.length).toBe(7);
    expect(list[0]).toMatchObject({ id: 'yt-liked', name: 'Me gusta', liked: true });
  });

  it('playlistsFor mapea por servicio ORIGEN: ys → YT, ts/ty/tt → Tidal', () => {
    expect(DemoData.playlistsFor('ys')[0]).toMatchObject({ id: 'yt-liked' });
    expect(DemoData.playlistsFor('sy')[0]).toMatchObject({ id: 'fav' });
    expect(DemoData.playlistsFor('ss')[0]).toMatchObject({ id: 'fav' });
    expect(DemoData.playlistsFor('ts')[0]).toMatchObject({ id: 't-fav', isFavorites: true });
    expect(DemoData.playlistsFor('ty')[0]).toMatchObject({ id: 't-fav', isFavorites: true });
    expect(DemoData.playlistsFor('tt')[0]).toMatchObject({ id: 't-fav', isFavorites: true });
  });

  it('PLAYLISTS_TIDAL expone favoritos primero con isFavorites', () => {
    expect(DemoData.PLAYLISTS_TIDAL[0]).toMatchObject({
      id: 't-fav',
      name: 'Mis favoritos',
      count: 342,
      isFavorites: true,
    });
  });

  it('TIDAL_FAVORITES es el número de favoritos demo', () => {
    expect(DemoData.TIDAL_FAVORITES).toBe(342);
  });

  it('MISSING_SONGS trae 4 canciones demo con song y artist', () => {
    expect(DemoData.MISSING_SONGS).toHaveLength(4);
    for (const m of DemoData.MISSING_SONGS) {
      expect(typeof m.song).toBe('string');
      expect(typeof m.artist).toBe('string');
    }
  });
});
