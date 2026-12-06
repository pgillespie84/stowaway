import { beforeEach, describe, expect, it, vi } from 'vitest';
import { FakeDir } from './fakefs.js';
import { plan, run } from './sync.js';

const kid = { id: 1, name: 'Ana' };
const ben = { id: 2, name: 'Ben' };

// a pretend server: url -> body
let server;
beforeEach(() => {
  server = {};
  vi.stubGlobal('fetch', vi.fn(async (url, opts) => {
    if (opts?.signal?.aborted) throw new DOMException('aborted', 'AbortError');
    const body = server[url];
    if (body === undefined) return new Response('nope', { status: 500 });
    return new Response(body, { headers: { 'content-length': String(body.length) } });
  }));
});

function track(dest, body = 'mp3-' + dest) {
  const url = '/api/tracks/' + encodeURIComponent(dest) + '.mp3';
  server[url] = body;
  return { dest, url, size: body.length, ready: true };
}
function art(dest) {
  const url = '/api/art/' + encodeURIComponent(dest);
  server[url] = 'jpg';
  return { dest, url, size: 60000, ready: true, art: true };
}
const gold = () => [track('Abba/Gold (1992)/01 - A.mp3'), track('Abba/Gold (1992)/02 - B.mp3'), art('Abba/Gold (1992)/folder.jpg')];
const odelay = () => [track('Beck/Odelay (1996)/01 - C.mp3'), art('Beck/Odelay (1996)/folder.jpg')];

async function sync(card, k, files, signal) {
  const p = await plan(card, k, { files });
  await run(card, k, p, () => {}, signal);
  return p;
}
const marker = (card) => JSON.parse(card.read('.kidsync.json'));

describe('card sync', () => {
  it('copies every file on first sync and records them in the marker', async () => {
    const card = new FakeDir();
    await sync(card, kid, [...gold(), ...odelay()]);
    expect(card.list().sort()).toEqual([
      '.kidsync.json',
      'Abba/Gold (1992)/01 - A.mp3', 'Abba/Gold (1992)/02 - B.mp3', 'Abba/Gold (1992)/folder.jpg',
      'Beck/Odelay (1996)/01 - C.mp3', 'Beck/Odelay (1996)/folder.jpg',
    ]);
    expect(card.read('Abba/Gold (1992)/01 - A.mp3')).toBe('mp3-Abba/Gold (1992)/01 - A.mp3');
    expect(marker(card)).toMatchObject({ kid_id: 1, kid_name: 'Ana' });
    expect(Object.keys(marker(card).files)).toHaveLength(5);
  });

  it('does nothing when the card already matches', async () => {
    const card = new FakeDir();
    await sync(card, kid, gold());
    const p = await plan(card, kid, { files: gold() });
    expect([p.add.length, p.remove.length]).toEqual([0, 0]);
  });

  it('re-copies files the marker lists but the card no longer has', async () => {
    const card = new FakeDir();
    await sync(card, kid, gold());
    const [d] = [card.children.get('Abba').children.get('Gold (1992)')];
    await d.removeEntry('01 - A.mp3'); // e.g. card wiped or files deleted by hand, marker left behind
    const p = await plan(card, kid, { files: gold() });
    expect(p.add.map((f) => f.dest)).toEqual(['Abba/Gold (1992)/01 - A.mp3']);
    await run(card, kid, p, () => {});
    expect(card.read('Abba/Gold (1992)/01 - A.mp3')).toBe('mp3-Abba/Gold (1992)/01 - A.mp3');
  });

  it('removes deselected albums and their empty folders', async () => {
    const card = new FakeDir();
    await sync(card, kid, [...gold(), ...odelay()]);
    await sync(card, kid, gold());
    expect(card.list().filter((f) => f.startsWith('Beck'))).toEqual([]);
    expect(card.dirs()).not.toContain('Beck');
  });

  it('never deletes files Stowaway did not put there', async () => {
    const card = new FakeDir();
    card.put('Voice/memo.wav');
    card.put('Beck/Odelay (1996)/my-notes.txt');
    await sync(card, kid, odelay());
    await sync(card, kid, []);
    expect(card.list().sort()).toEqual(['.kidsync.json', 'Beck/Odelay (1996)/my-notes.txt', 'Voice/memo.wav']);
  });

  it('re-copies an MP3 whose converted size changed', async () => {
    const card = new FakeDir();
    await sync(card, kid, gold());
    const changed = gold();
    changed[0] = track('Abba/Gold (1992)/01 - A.mp3', 'new and longer mp3');
    const p = await sync(card, kid, changed);
    expect(p.add.map((f) => f.dest)).toEqual(['Abba/Gold (1992)/01 - A.mp3']);
    expect(card.read('Abba/Gold (1992)/01 - A.mp3')).toBe('new and longer mp3');
  });

  it('does not re-copy unconverted songs just because the size was an estimate', async () => {
    const card = new FakeDir();
    await sync(card, kid, gold());
    const estimated = gold().map((f) => (f.art ? f : { ...f, size: 999999, ready: false }));
    const p = await plan(card, kid, { files: estimated });
    expect(p.add).toEqual([]);
  });

  it("warns when the card belongs to another kid", async () => {
    const card = new FakeDir();
    await sync(card, ben, odelay());
    const p = await plan(card, kid, { files: gold() });
    expect(p.otherKid).toBe('Ben');
    await run(card, kid, p, () => {});
    expect(marker(card).kid_name).toBe('Ana');
    expect(card.list().filter((f) => f.startsWith('Beck'))).toEqual([]);
  });

  it('skips a song the server could not convert and retries it next time', async () => {
    const card = new FakeDir();
    const files = gold();
    delete server[files[1].url];
    await sync(card, kid, files);
    expect(card.list()).not.toContain('Abba/Gold (1992)/02 - B.mp3');
    server[files[1].url] = 'fixed';
    const p = await sync(card, kid, files);
    expect(p.add.map((f) => f.dest)).toEqual(['Abba/Gold (1992)/02 - B.mp3']);
  });

  it('leaves no half-written file behind when a download fails', async () => {
    const card = new FakeDir();
    const files = gold();
    delete server[files[0].url];
    await sync(card, kid, files);
    expect(card.list()).not.toContain('Abba/Gold (1992)/01 - A.mp3');
  });

  it('removes a half-written song and carries on when the download breaks midway', async () => {
    const card = new FakeDir();
    const files = gold();
    const broken = files[0].url;
    const real = fetch;
    vi.stubGlobal('fetch', vi.fn(async (url, opts) => {
      if (url !== broken) return real(url, opts);
      const body = new ReadableStream({
        start(c) { c.enqueue(new TextEncoder().encode('half')); c.error(new TypeError('network lost')); },
      });
      return new Response(body, { headers: { 'content-length': '100' } });
    }));
    await sync(card, kid, files);
    expect(card.list()).not.toContain('Abba/Gold (1992)/01 - A.mp3');
    expect(card.list()).toContain('Abba/Gold (1992)/02 - B.mp3');
    expect(Object.keys(marker(card).files)).not.toContain('Abba/Gold (1992)/01 - A.mp3');
  });

  it('can be stopped and finishes on the next sync', async () => {
    const card = new FakeDir();
    const files = [...gold(), ...odelay()];
    const ctl = new AbortController();
    const p = await plan(card, kid, { files });
    await run(card, kid, p, (n) => { if (n === 2) ctl.abort(); }, ctl.signal);
    expect(Object.keys(marker(card).files).length).toBe(2);
    const p2 = await sync(card, kid, files);
    expect(p2.add.length).toBe(3);
    expect(Object.keys(marker(card).files).length).toBe(5);
  });
});
