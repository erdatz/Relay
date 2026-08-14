import { describe, it, expect } from 'vitest';
import SpotifySetup from '../spotify-setup.js';

describe('needsSpotifySetup', () => {
  it('abre el modal cuando faltan credenciales reales', () => {
    expect(SpotifySetup.needsSpotifySetup({ spotifyOk: false })).toBe(true);
  });

  it('no abre cuando las credenciales ya están configuradas', () => {
    expect(SpotifySetup.needsSpotifySetup({ spotifyOk: true })).toBe(false);
  });

  it('nunca abre sin snapshot de entorno (modo demo)', () => {
    expect(SpotifySetup.needsSpotifySetup(null)).toBe(false);
    expect(SpotifySetup.needsSpotifySetup(undefined)).toBe(false);
  });
});

describe('validateSpotifyCredentials', () => {
  const valid = { clientId: 'a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6', clientSecret: 'sec123', username: 'usuario' };

  it('acepta credenciales completas', () => {
    expect(SpotifySetup.validateSpotifyCredentials(valid)).toBeNull();
  });

  it('recorta espacios alrededor de cada campo', () => {
    expect(
      SpotifySetup.validateSpotifyCredentials({ ...valid, clientId: '  a1b2  ', username: ' usuario ' })
    ).toBeNull();
  });

  it('rechaza campos vacíos indicando el campo', () => {
    expect(SpotifySetup.validateSpotifyCredentials({ ...valid, clientId: '' })).toContain('client_id');
    expect(SpotifySetup.validateSpotifyCredentials({ ...valid, clientSecret: '   ' })).toContain('client_secret');
    expect(SpotifySetup.validateSpotifyCredentials({ ...valid, username: '' })).toContain('username');
  });

  it('rechaza los placeholders de ejemplo', () => {
    expect(
      SpotifySetup.validateSpotifyCredentials({ ...valid, clientId: 'your_client_id' })
    ).toContain('ejemplo');
    expect(
      SpotifySetup.validateSpotifyCredentials({ ...valid, clientSecret: 'your_client_secret' })
    ).toContain('ejemplo');
  });

  it('rechaza caracteres que romperían el YAML', () => {
    expect(SpotifySetup.validateSpotifyCredentials({ ...valid, username: 'a:b' })).toContain('no válidos');
    expect(SpotifySetup.validateSpotifyCredentials({ ...valid, clientId: 'linea1\nlinea2' })).toContain('no válidos');
  });
});
