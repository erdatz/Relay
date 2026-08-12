import { describe, it, expect } from 'vitest';
import YtSetup from '../yt-setup.js';

describe('extractCookieValue', () => {
  it('toma el valor de la línea "Cookie:" de un bloque de headers', () => {
    const raw = 'Host: music.youtube.com\nCookie: __Secure-3PAPISID=abc; SID=xyz\nUser-Agent: Chrome';
    expect(YtSetup.extractCookieValue(raw)).toBe('__Secure-3PAPISID=abc; SID=xyz');
  });

  it('tolera "cookie:" en minúsculas y espacios', () => {
    expect(YtSetup.extractCookieValue('  cookie:  valor  ')).toBe('valor');
  });

  it('usa el texto tal cual cuando no hay línea cookie (ya es la cookie)', () => {
    expect(YtSetup.extractCookieValue('  __Secure-3PAPISID=abc  ')).toBe('__Secure-3PAPISID=abc');
  });

  it('devuelve vacío con entrada nula o vacía', () => {
    expect(YtSetup.extractCookieValue('')).toBe('');
    expect(YtSetup.extractCookieValue(null)).toBe('');
    expect(YtSetup.extractCookieValue(undefined)).toBe('');
  });
});

describe('isYtAuthCookie', () => {
  it('reconoce una cookie autenticada por __Secure-3PAPISID', () => {
    expect(YtSetup.isYtAuthCookie('__Secure-3PAPISID=abc; SID=xyz')).toBe(true);
  });

  it('rechaza cookies sin __Secure-3PAPISID', () => {
    expect(YtSetup.isYtAuthCookie('SID=xyz; HSID=1')).toBe(false);
  });
});

describe('buildYtCookieBlock', () => {
  it('arma el bloque de headers que espera el backend', () => {
    expect(YtSetup.buildYtCookieBlock('__Secure-3PAPISID=abc')).toBe(
      'Cookie: __Secure-3PAPISID=abc\nX-Goog-AuthUser: 0\nauthorization: SAPISIDHASH 0_dummy'
    );
  });
});
