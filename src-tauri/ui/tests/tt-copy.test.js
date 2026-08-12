import { describe, it, expect } from 'vitest';
import TidalCopy from '../tt-copy.js';

describe('tt-copy', () => {
  it('FAVORITES_SENTINEL es la string que espera el backend', () => {
    expect(TidalCopy.FAVORITES_SENTINEL).toBe('Favorites / Tracks');
  });
});
