import { describe, it, expect } from 'vitest';
import OneShots from '../one-shots.js';

const baseState = () => ({
  reimportName: null,
  ytMode: 'sync',
  shareFavorites: false,
  lastJobKind: 'sync',
});

describe('captureSyncOneShots', () => {
  it('sin one-shots: no captura nada y deja el estado intacto', () => {
    const s = baseState();
    const r = OneShots.captureSyncOneShots(s);
    expect(r).toEqual({ reimportName: null, ytMode: 'sync', shareFavorites: false });
    expect(s.lastJobKind).toBe('sync');
  });

  it('reimport: captura el nombre y lo resetea', () => {
    const s = { ...baseState(), reimportName: 'Canciones recuperadas' };
    const r = OneShots.captureSyncOneShots(s);
    expect(r.reimportName).toBe('Canciones recuperadas');
    expect(s.reimportName).toBeNull();
  });

  it('analyze: captura el modo y lo resetea a sync', () => {
    const s = { ...baseState(), ytMode: 'analyze' };
    const r = OneShots.captureSyncOneShots(s);
    expect(r.ytMode).toBe('analyze');
    expect(s.ytMode).toBe('sync');
    expect(s.lastJobKind).toBe('analyze');
  });

  it('shareFavorites: captura y marca lastJobKind favorites-export', () => {
    const s = { ...baseState(), shareFavorites: true };
    const r = OneShots.captureSyncOneShots(s);
    expect(r.shareFavorites).toBe(true);
    expect(s.shareFavorites).toBe(false);
    expect(s.lastJobKind).toBe('favorites-export');
  });
});
