import { describe, it, expect } from 'vitest';
import RouteModel from '../route-model.js';

describe('ROUTES', () => {
  it('cubre los 8 pares entre los tres servicios', () => {
    const pairs = Object.values(RouteModel.ROUTES).map((r) => [r.source, r.target]);
    expect(pairs).toEqual([
      ['spotify', 'tidal'],
      ['ytmusic', 'tidal'],
      ['tidal', 'tidal'],
      ['spotify', 'spotify'],
      ['tidal', 'spotify'],
      ['ytmusic', 'spotify'],
      ['tidal', 'ytmusic'],
      ['spotify', 'ytmusic'],
    ]);
  });

  it('cada par expone connect y textos de UI', () => {
    for (const r of Object.values(RouteModel.ROUTES)) {
      expect(r.connect.length).toBeGreaterThan(0);
      expect(typeof r.syncSub).toBe('string');
      expect(r.label).toContain('→');
    }
  });
});

describe('routeFor / isValidPair', () => {
  it('resuelve los 8 pares válidos', () => {
    expect(RouteModel.routeFor('spotify', 'tidal')).toBe('st');
    expect(RouteModel.routeFor('ytmusic', 'tidal')).toBe('yt');
    expect(RouteModel.routeFor('tidal', 'tidal')).toBe('tt');
    expect(RouteModel.routeFor('spotify', 'spotify')).toBe('ss');
    expect(RouteModel.routeFor('tidal', 'spotify')).toBe('ts');
    expect(RouteModel.routeFor('ytmusic', 'spotify')).toBe('ys');
    expect(RouteModel.routeFor('tidal', 'ytmusic')).toBe('ty');
    expect(RouteModel.routeFor('spotify', 'ytmusic')).toBe('sy');
  });

  it('YouTube → YouTube no existe (par inválido)', () => {
    expect(RouteModel.routeFor('ytmusic', 'ytmusic')).toBeNull();
    expect(RouteModel.isValidPair('ytmusic', 'ytmusic')).toBe(false);
    expect(RouteModel.isValidPair('spotify', 'ytmusic')).toBe(true);
  });

  it('servicios desconocidos no producen ruta', () => {
    expect(RouteModel.routeFor('mars', 'tidal')).toBeNull();
  });
});

describe('routeKind (taxonomía para los renderers)', () => {
  it('tt/ss: dos cuentas + selector de cuenta; ss no es multi-source', () => {
    expect(RouteModel.routeKind('tt')).toMatchObject({
      accountSource: true,
      twoAccounts: true,
      multiSource: false,
    });
    expect(RouteModel.routeKind('ss')).toMatchObject({
      accountSource: true,
      twoAccounts: true,
      multiSource: false,
    });
  });

  it('ts/ty: selector de cuenta única, destino por nombre', () => {
    expect(RouteModel.routeKind('ts')).toMatchObject({
      accountSource: true,
      nameDestination: true,
      twoAccounts: false,
    });
    expect(RouteModel.routeKind('ty')).toMatchObject({
      accountSource: true,
      nameDestination: true,
    });
  });

  it('yt/ys/sy: multi-select; ys/sy con destino por nombre', () => {
    expect(RouteModel.routeKind('yt')).toMatchObject({ multiSource: true, nameDestination: false });
    expect(RouteModel.routeKind('ys')).toMatchObject({ multiSource: true, nameDestination: true });
    expect(RouteModel.routeKind('sy')).toMatchObject({ multiSource: true, nameDestination: true });
  });

  it('rutas hacia YouTube exigen conexión manual (ytDestination)', () => {
    expect(RouteModel.routeKind('ty').ytDestination).toBe(true);
    expect(RouteModel.routeKind('sy').ytDestination).toBe(true);
    expect(RouteModel.routeKind('ts').ytDestination).toBe(false);
  });
});

describe('sourceSentinel', () => {
  it('sigue al servicio ORIGEN del par', () => {
    expect(RouteModel.sourceSentinel('tt')).toBe('Favorites / Tracks');
    expect(RouteModel.sourceSentinel('ts')).toBe('Favorites / Tracks');
    expect(RouteModel.sourceSentinel('ss')).toBe('Liked Songs');
    expect(RouteModel.sourceSentinel('sy')).toBe('Liked Songs');
    expect(RouteModel.sourceSentinel('yt')).toBe('LM');
    expect(RouteModel.sourceSentinel('ys')).toBe('LM');
  });
});
