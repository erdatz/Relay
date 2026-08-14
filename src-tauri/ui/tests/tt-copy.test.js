import { describe, it, expect } from 'vitest';
import TidalCopy from '../tt-copy.js';

describe('tt-copy', () => {
  it('FAVORITES_SENTINEL es la string que espera el backend', () => {
    expect(TidalCopy.FAVORITES_SENTINEL).toBe('Favorites / Tracks');
  });

  it('SPOTIFY_LIKED_SENTINEL es la string que espera el backend', () => {
    expect(TidalCopy.SPOTIFY_LIKED_SENTINEL).toBe('Liked Songs');
  });

  it('YT_LIKED_ID es la playlist especial de Me gusta', () => {
    expect(TidalCopy.YT_LIKED_ID).toBe('LM');
  });
});
