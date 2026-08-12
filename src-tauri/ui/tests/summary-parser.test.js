import { describe, it, expect } from 'vitest';
import SummaryParser from '../summary-parser.js';

describe('parseSummaryLine', () => {
  it('parsea la línea SUMMARY <json>', () => {
    const payload = SummaryParser.parseSummaryLine('SUMMARY {"matched":1,"total":2}');
    expect(payload).toEqual({ matched: 1, total: 2 });
  });

  it('devuelve null para líneas sin el prefijo SUMMARY', () => {
    expect(SummaryParser.parseSummaryLine('hola')).toBeNull();
  });

  it('devuelve null para JSON inválido', () => {
    expect(SummaryParser.parseSummaryLine('SUMMARY {no es json')).toBeNull();
  });
});

describe('createStats', () => {
  it('arranca con el acumulador vacío', () => {
    const s = SummaryParser.createStats();
    expect(s).toEqual({
      jobs: {},
      currentJob: 0,
      matched: 0,
      total: 0,
      not_found: 0,
      skipped: 0,
      failed: [],
      failed_count: 0,
      rate: 0,
      status: null,
      playlists: 0,
    });
  });
});

describe('handleLine', () => {
  it('el banner [i/N] cambia el bucket en curso', () => {
    const s = SummaryParser.createStats();
    expect(SummaryParser.handleLine(s, '[2/3]')).toBe(true);
    expect(s.currentJob).toBe(1);
  });

  it('PROGRESS actualiza el bucket en vivo sin esperar el SUMMARY', () => {
    const s = SummaryParser.createStats();
    expect(SummaryParser.handleLine(s, 'PROGRESS 10 20 2')).toBe(true);
    expect(s.matched).toBe(10);
    expect(s.total).toBe(20);
    expect(s.not_found).toBe(2);
    expect(s.rate).toBe(0); // sin rate conocido aún
  });

  it('PROGRESS tolera \r embebido (pisado de barra tqdm)', () => {
    const s = SummaryParser.createStats();
    expect(SummaryParser.handleLine(s, 'PROGRESS 1 2 0\r')).toBe(true);
    expect(s.matched).toBe(1);
  });

  it('SUMMARY aplica el payload al bucket actual', () => {
    const s = SummaryParser.createStats();
    expect(
      SummaryParser.handleLine(s, 'SUMMARY {"matched":5,"total":10,"not_found":2,"rate":1.5,"status":"ok"}')
    ).toBe(true);
    expect(s.matched).toBe(5);
    expect(s.total).toBe(10);
    expect(s.not_found).toBe(2);
    expect(s.rate).toBe(1.5);
    expect(s.status).toBe('ok');
    expect(s.playlists).toBe(1);
  });

  it('multi-playlist: los banners y SUMMARYs acumulan y mezclan el rate', () => {
    const s = SummaryParser.createStats();
    SummaryParser.handleLine(s, '[1/2]');
    SummaryParser.handleLine(s, 'SUMMARY {"matched":10,"total":10,"not_found":0,"rate":10}');
    SummaryParser.handleLine(s, '[2/2]');
    SummaryParser.handleLine(s, 'SUMMARY {"matched":5,"total":10,"not_found":2,"rate":5}');
    expect(s.matched).toBe(15);
    expect(s.total).toBe(20);
    expect(s.not_found).toBe(2);
    expect(s.playlists).toBe(2);
    expect(s.rate).toBe(7.5); // 15 / (10/10 + 5/5)
  });

  it('fallback legacy: líneas "Analyzed N tracks..."', () => {
    const s = SummaryParser.createStats();
    expect(SummaryParser.handleLine(s, 'Analyzed 12 tracks in 3.00s: 10 matched, 2 not found')).toBe(true);
    expect(s.matched).toBe(10);
    expect(s.total).toBe(12);
    expect(s.not_found).toBe(2);
  });

  it('fallback legacy: líneas "Synced to Tidal playlist..."', () => {
    const s = SummaryParser.createStats();
    expect(SummaryParser.handleLine(s, "Synced to Tidal playlist 'X': 8/10 tracks added")).toBe(true);
    expect(s.matched).toBe(8);
    expect(s.total).toBe(10);
    expect(s.not_found).toBe(2);
  });

  it('líneas sin contrato no cambian el estado', () => {
    const s = SummaryParser.createStats();
    expect(SummaryParser.handleLine(s, 'INFO:worker: cualquier cosa')).toBe(false);
    expect(s.total).toBe(0);
  });

  it('applySummary: el detalle de fallidas viaja capado con failed_count', () => {
    const s = SummaryParser.createStats();
    const failed = [{ id: '1', name: 'A', artist: 'B' }];
    SummaryParser.handleLine(s, `SUMMARY ${JSON.stringify({ matched: 1, total: 3, not_found: 2, failed, failed_count: 200 })}`);
    expect(s.failed).toEqual(failed);
    expect(s.failed_count).toBe(200);
  });
});

describe('progressPct', () => {
  it('devuelve 0 sin total', () => {
    expect(SummaryParser.progressPct(SummaryParser.createStats())).toBe(0);
  });

  it('calcula el porcentaje redondeado', () => {
    const s = SummaryParser.createStats();
    SummaryParser.handleLine(s, 'SUMMARY {"matched":5,"total":10,"not_found":0}');
    expect(SummaryParser.progressPct(s)).toBe(50);
  });

  it('nunca supera 100', () => {
    const s = SummaryParser.createStats();
    SummaryParser.handleLine(s, 'SUMMARY {"matched":12,"total":10,"not_found":0}');
    expect(SummaryParser.progressPct(s)).toBe(100);
  });
});

describe('resolveExitStatus', () => {
  it('un SUMMARY con status cancelled manda', () => {
    const s = SummaryParser.createStats();
    SummaryParser.handleLine(s, 'SUMMARY {"matched":1,"total":2,"status":"cancelled"}');
    expect(SummaryParser.resolveExitStatus(s, { ok: false, code: 0 }, false)).toBe('cancelled');
  });

  it('exit fallido tras pedir cancelación es cancelación', () => {
    expect(SummaryParser.resolveExitStatus(null, { ok: false, code: -1 }, true)).toBe('cancelled');
  });

  it('status error del SUMMARY es error', () => {
    const s = SummaryParser.createStats();
    SummaryParser.handleLine(s, 'SUMMARY {"matched":0,"total":1,"status":"error"}');
    expect(SummaryParser.resolveExitStatus(s, { ok: false, code: 1 }, false)).toBe('error');
  });

  it('exit fallido sin cancelación es error', () => {
    expect(SummaryParser.resolveExitStatus(null, { ok: false, code: 1 }, false)).toBe('error');
  });

  it('sin señales de fallo es ok', () => {
    expect(SummaryParser.resolveExitStatus(null, { ok: true }, false)).toBe('ok');
  });
});

describe('deriveResultsStatus', () => {
  it('cancelación previa es cancelled', () => {
    expect(
      SummaryParser.deriveResultsStatus({ lastStatus: 'cancelled', statsStatus: 'ok', exitOk: true, missing: 0 })
    ).toBe('cancelled');
  });

  it('status error del SUMMARY es failed', () => {
    expect(
      SummaryParser.deriveResultsStatus({ lastStatus: null, statsStatus: 'error', exitOk: true, missing: 0 })
    ).toBe('failed');
  });

  it('exit fallido es failed', () => {
    expect(
      SummaryParser.deriveResultsStatus({ lastStatus: null, statsStatus: 'ok', exitOk: false, missing: 0 })
    ).toBe('failed');
  });

  it('sin exit registrado (exitOk indefinido) no es fallo', () => {
    expect(
      SummaryParser.deriveResultsStatus({ lastStatus: null, statsStatus: 'ok', exitOk: undefined, missing: 0 })
    ).toBe('completed');
  });

  it('no encontradas > 0 es completed-with-issues', () => {
    expect(
      SummaryParser.deriveResultsStatus({ lastStatus: null, statsStatus: 'ok', exitOk: true, missing: 3 })
    ).toBe('completed-with-issues');
  });

  it('todo limpio es completed', () => {
    expect(
      SummaryParser.deriveResultsStatus({ lastStatus: null, statsStatus: 'ok', exitOk: true, missing: 0 })
    ).toBe('completed');
  });
});
