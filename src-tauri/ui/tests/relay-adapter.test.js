import { describe, it, expect, vi, beforeEach } from 'vitest';
import RelayAdapter from '../relay-adapter.js';

let calls;
let listeners;
let windowMock;
let adapter;

beforeEach(() => {
  calls = [];
  listeners = {};
  windowMock = {
    minimize: vi.fn(),
    toggleMaximize: vi.fn(),
    close: vi.fn(),
  };
  const fakeT = {
    core: {
      invoke: (cmd, args) => {
        calls.push({ cmd, args });
        return Promise.resolve({ ok: true });
      },
    },
    event: {
      listen: (channel, cb) => {
        listeners[channel] = cb;
        return Promise.resolve(() => {
          delete listeners[channel];
        });
      },
    },
    window: {
      getCurrentWindow: () => windowMock,
    },
  };
  adapter = RelayAdapter.createRelayAdapter(fakeT);
});

describe('createRelayAdapter', () => {
  it('marca el modo real', () => {
    expect(adapter.mode).toBe('real');
  });

  it('envCheck invoca env_check', async () => {
    await adapter.envCheck();
    expect(calls).toContainEqual({ cmd: 'env_check', args: undefined });
  });

  it('authStart invoca auth_start con service y options', async () => {
    await adapter.authStart('tidal', { account: 'source' });
    expect(calls).toContainEqual({ cmd: 'auth_start', args: { service: 'tidal', options: { account: 'source' } } });
  });

  it('authLogout invoca auth_logout', async () => {
    await adapter.authLogout('spotify', undefined);
    expect(calls).toContainEqual({ cmd: 'auth_logout', args: { service: 'spotify', options: undefined } });
  });

  it('syncStart invoca sync_start con el request completo', async () => {
    await adapter.syncStart({ route: 'st', options: { mode: 'all' } });
    expect(calls).toContainEqual({ cmd: 'sync_start', args: { req: { route: 'st', options: { mode: 'all' } } } });
  });

  it('syncCancel invoca sync_cancel', async () => {
    await adapter.syncCancel();
    expect(calls).toContainEqual({ cmd: 'sync_cancel', args: undefined });
  });

  it('listTidalPlaylists pasa la cuenta', async () => {
    await adapter.listTidalPlaylists('target');
    expect(calls).toContainEqual({ cmd: 'list_tidal_playlists', args: { account: 'target' } });
  });

  it('listSpotify acepta cuenta opcional; listYtmusic sin args', async () => {
    await adapter.listSpotify();
    await adapter.listSpotify('source');
    await adapter.listYtmusic();
    expect(calls).toContainEqual({ cmd: 'list_spotify', args: { account: null } });
    expect(calls).toContainEqual({ cmd: 'list_spotify', args: { account: 'source' } });
    expect(calls).toContainEqual({ cmd: 'list_ytmusic', args: undefined });
  });

  it('ytmusicSetup pasa headersRaw; openExternal pasa url', async () => {
    await adapter.ytmusicSetup('Cookie: x');
    await adapter.openExternal('https://music.youtube.com');
    expect(calls).toContainEqual({ cmd: 'ytmusic_setup', args: { headersRaw: 'Cookie: x' } });
    expect(calls).toContainEqual({ cmd: 'open_external', args: { url: 'https://music.youtube.com' } });
  });

  it('exportOpen y readNotFound se invocan con los comandos correctos', async () => {
    await adapter.exportOpen();
    await adapter.readNotFound();
    expect(calls).toContainEqual({ cmd: 'export_open', args: undefined });
    expect(calls).toContainEqual({ cmd: 'files_not_found', args: undefined });
  });

  it('onSyncLine entrega el payload del canal sync:line', async () => {
    const cb = vi.fn();
    adapter.onSyncLine(cb);
    listeners['sync:line']({ payload: 'PROGRESS 1 2 0' });
    expect(cb).toHaveBeenCalledWith('PROGRESS 1 2 0');
  });

  it('onSyncExit entrega el payload de sync:exit', async () => {
    const cb = vi.fn();
    adapter.onSyncExit(cb);
    listeners['sync:exit']({ payload: { ok: true, code: 0 } });
    expect(cb).toHaveBeenCalledWith({ ok: true, code: 0 });
  });

  it('onAuthLine entrega el payload de auth:line', async () => {
    const cb = vi.fn();
    adapter.onAuthLine(cb);
    listeners['auth:line']({ payload: 'INFO:worker: hola' });
    expect(cb).toHaveBeenCalledWith('INFO:worker: hola');
  });

  it('la suscripción devuelve un unsubscribe que corta la entrega', async () => {
    const cb = vi.fn();
    const off = adapter.onSyncLine(cb);
    listeners['sync:line']({ payload: 'a' });
    off();
    listeners['sync:line']({ payload: 'b' });
    expect(cb).toHaveBeenCalledTimes(1);
    expect(cb).toHaveBeenCalledWith('a');
  });

  it('las operaciones de ventana usan la ventana actual', async () => {
    await adapter.winMinimize();
    await adapter.winMaximize();
    await adapter.winClose();
    expect(windowMock.minimize).toHaveBeenCalledTimes(1);
    expect(windowMock.toggleMaximize).toHaveBeenCalledTimes(1);
    expect(windowMock.close).toHaveBeenCalledTimes(1);
  });
});
