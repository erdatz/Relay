import { describe, it, expect } from 'vitest';
import SyncLog from '../sync-log.js';

describe('cleanLogLine', () => {
  it('quita el prefijo INFO:worker: de las líneas del CLI', () => {
    expect(SyncLog.cleanLogLine('INFO:worker: something')).toBe('something');
  });

  it('quita prefijos WARNING/ERROR/DEBUG y recorta espacios', () => {
    expect(SyncLog.cleanLogLine('  WARNING:main:  msg  ')).toBe('msg');
    expect(SyncLog.cleanLogLine('ERROR:sync:boom')).toBe('boom');
    expect(SyncLog.cleanLogLine('DEBUG:runner:detalle')).toBe('detalle');
  });

  it('deja pasar líneas sin prefijo (solo recorta)', () => {
    expect(SyncLog.cleanLogLine('  hola mundo  ')).toBe('hola mundo');
  });
});

describe('parseTidalGuard', () => {
  it('reconoce el guard activo', () => {
    expect(SyncLog.parseTidalGuard('Tidal request guard: active')).toEqual({
      state: 'active',
      label: 'Protección adaptativa de Tidal activa',
    });
  });

  it('reconoce rate limit y "Too many requests" como cooldown', () => {
    const expected = { state: 'cooldown', label: 'Tidal pidió una pausa · ajustando velocidad automáticamente' };
    expect(SyncLog.parseTidalGuard('Tidal rate limit: 429')).toEqual(expected);
    expect(SyncLog.parseTidalGuard('Too many requests')).toEqual(expected);
  });

  it('reconoce errores transitorios como cooldown', () => {
    expect(SyncLog.parseTidalGuard('Transient Tidal error: timeout')).toEqual({
      state: 'cooldown',
      label: 'Conexión inestable · reintentando sin perder el progreso',
    });
  });

  it('resumen con pausas: estado activo y detalle con conteos', () => {
    expect(SyncLog.parseTidalGuard('Tidal request summary: 120 requests, 3 rate limits, final 8.5 req/s')).toEqual({
      state: 'active',
      label: 'Protección Tidal · 120 solicitudes · 3 pausas · 8.5/s final',
    });
  });

  it('resumen sin pausas: menciona que no hubo límites', () => {
    expect(SyncLog.parseTidalGuard('Tidal request summary: 50 requests, 0 rate limits, final 10.0 req/s')).toEqual({
      state: 'active',
      label: 'Protección Tidal · 50 solicitudes · sin límites detectados',
    });
  });

  it('líneas sin relación devuelven null', () => {
    expect(SyncLog.parseTidalGuard('INFO:worker: procesando pistas')).toBeNull();
    expect(SyncLog.parseTidalGuard('')).toBeNull();
  });
});
