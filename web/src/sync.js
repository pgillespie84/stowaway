// Writes a kid's selection to an SD card with the File System Access API (Edge/Chrome, HTTPS only).
// The card keeps a marker file listing what Stowaway put there, so nothing else on the card is touched.

const MARKER = '.kidsync.json';

export const supported = () => 'showDirectoryPicker' in window;

async function readMarker(root) {
  try {
    const fh = await root.getFileHandle(MARKER);
    return JSON.parse(await (await fh.getFile()).text());
  } catch {
    return null;
  }
}

async function writeMarker(root, marker) {
  const fh = await root.getFileHandle(MARKER, { create: true });
  const w = await fh.createWritable();
  await w.write(JSON.stringify(marker, null, 1));
  await w.close();
}

async function dirFor(root, path, create) {
  const parts = path.split('/');
  let d = root;
  for (const p of parts.slice(0, -1)) d = await d.getDirectoryHandle(p, { create });
  return [d, parts.at(-1)];
}

async function sizeOnCard(root, path) {
  try {
    const [d, name] = await dirFor(root, path, false);
    return (await (await d.getFileHandle(name)).getFile()).size;
  } catch {
    return null;
  }
}

export async function pickCard() {
  return window.showDirectoryPicker({ id: 'stowaway-card', mode: 'readwrite' });
}

/** Works out what to add and remove. */
export async function plan(root, kid, manifest) {
  const marker = (await readMarker(root)) ?? { files: {} };
  const want = new Map(manifest.files.map((f) => [f.dest, f]));
  const add = [];
  for (const f of manifest.files) {
    const had = marker.files[f.dest];
    if (had === undefined) { add.push(f); continue; }
    if (f.ready && !f.art && had !== f.size) { add.push(f); continue; } // re-copy if the cached MP3 changed
    // the marker can outlive the files (card wiped or files deleted by hand): check they're really there
    const onCard = await sizeOnCard(root, f.dest);
    if (onCard !== had) { delete marker.files[f.dest]; add.push(f); }
  }
  const remove = Object.keys(marker.files).filter((d) => !want.has(d));
  return { marker, add, remove, otherKid: marker.kid_id && marker.kid_id !== kid.id ? marker.kid_name : null };
}

export async function run(root, kid, p, onProgress, signal) {
  const marker = { ...p.marker, kid_id: kid.id, kid_name: kid.name, files: { ...p.marker.files } };
  let done = 0;
  const total = p.remove.length + p.add.length;
  const dirs = new Set();

  for (const dest of p.remove) {
    if (signal?.aborted) break;
    try {
      const [d, name] = await dirFor(root, dest, false);
      await d.removeEntry(name);
    } catch { /* already gone */ }
    delete marker.files[dest];
    dirs.add(dest.split('/').slice(0, -1).join('/'));
    onProgress(++done, total, `Removing ${dest}`);
  }
  // tidy empty album and artist folders
  for (const dir of [...dirs].sort((a, b) => b.length - a.length)) {
    const parts = dir.split('/');
    while (parts.length) {
      try {
        const [parent, name] = await dirFor(root, parts.join('/'), false);
        await parent.removeEntry(name); // fails if not empty, which is what we want
      } catch { break; }
      parts.pop();
    }
  }
  await writeMarker(root, marker);

  for (const f of p.add) {
    if (signal?.aborted) break;
    onProgress(done, total, `Copying ${f.dest}`);
    const r = await fetch(f.url, { signal });
    if (!r.ok) { onProgress(++done, total, `Skipped ${f.dest}`); continue; }
    const [d, name] = await dirFor(root, f.dest, true);
    try {
      const fh = await d.getFileHandle(name, { create: true });
      await r.body.pipeTo(await fh.createWritable());
      marker.files[f.dest] = (await fh.getFile()).size;
    } catch (e) {
      // broken download or yanked card: don't leave half a song behind
      try { await d.removeEntry(name); } catch { /* never created */ }
      delete marker.files[f.dest];
      if (signal?.aborted) break;
      onProgress(++done, total, `Skipped ${f.dest} (${e.message})`);
      continue;
    }
    onProgress(++done, total, `Copied ${f.dest}`);
    if (done % 10 === 0) await writeMarker(root, marker); // survive a yanked card
  }
  marker.synced_at = new Date().toISOString();
  await writeMarker(root, marker);
}
