import { describe, it, expect } from 'vitest';
import Format from '../format.js';

describe('fmtTime', () => {
  it('formatea segundos sin minutos', () => {
    expect(Format.fmtTime(45)).toBe('45s');
  });

  it('formatea con minutos y segundos con pad', () => {
    expect(Format.fmtTime(125.5)).toBe('2m 06s');
  });

  it('redondea segundos sueltos al siguiente minuto', () => {
    expect(Format.fmtTime(59.6)).toBe('60s');
  });

  it('maneja exactamente un minuto', () => {
    expect(Format.fmtTime(60)).toBe('1m 00s');
  });

  it('maneja cero', () => {
    expect(Format.fmtTime(0)).toBe('0s');
  });
});

describe('now', () => {
  it('devuelve la hora en formato HH:MM:SS', () => {
    expect(Format.now()).toMatch(/^\d{2}:\d{2}:\d{2}$/);
  });
});
