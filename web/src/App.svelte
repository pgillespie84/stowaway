<script>
  async function clearCache() {
    if (!confirm('Delete all converted MP3s? Songs the kids picked will convert again in the background.')) return;
    const r = await api.post('/api/admin/clear-cache');
    alert(`Cleared ${r.removed} songs (${(r.freed_bytes / 1024 ** 3).toFixed(1)} GB).`);
  }

  import { api } from './api.js';
  import * as sync from './sync.js';

  let kids = $state([]);
  let kid = $state(null);
  let view = $state('library'); // library | card | admin
  let albums = $state([]);
  let q = $state('');
  let topH = $state(0); // kid header height, so the search bar can stick right below it
  let sel = $state({ albums: [], tracks: [] });
  let manifest = $state({ files: [] });
  let open = $state(null); // album detail
  let status = $state(null);
  let syncing = $state(null); // { plan, progress, msg, done }
  let adminKid = $state(null);
  let hiddenIds = $state([]);
  let newKid = $state({ name: '', color: '#4f7cff', card_gb: 16 });

  const selAlbums = $derived(new Set(sel.albums));
  const selTracks = $derived(new Set(sel.tracks));
  const usedBytes = $derived(manifest.files.reduce((s, f) => s + f.size, 0));
  const capBytes = $derived(kid ? kid.card_gb * 1e9 * 0.95 : 1);
  const readyCount = $derived(manifest.files.filter((f) => !f.art && f.ready).length);
  const trackCount = $derived(manifest.files.filter((f) => !f.art).length);

  const gb = (b) => (b / 1e9).toFixed(2) + ' GB';
  const mins = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

  async function loadKids() { kids = await api.get('/api/kids'); }
  loadKids();

  async function pollStatus() {
    try { status = await api.get('/api/status'); } catch {}
    if (kid) manifest = await api.get(`/api/kids/${kid.id}/manifest`);
  }
  setInterval(pollStatus, 4000);
  pollStatus();

  async function choose(k) {
    kid = k;
    view = 'library';
    sel = await api.get(`/api/kids/${k.id}/selection`);
    manifest = await api.get(`/api/kids/${k.id}/manifest`);
    await search();
  }

  let t;
  function onSearch() { clearTimeout(t); t = setTimeout(search, 250); }
  async function search() {
    albums = await api.get(`/api/albums?kid=${kid.id}&q=${encodeURIComponent(q)}`);
  }

  async function change(body) {
    sel = await api.post(`/api/kids/${kid.id}/selection`, body);
    manifest = await api.get(`/api/kids/${kid.id}/manifest`);
  }
  function removeAll() {
    if (confirm(`Take everything off ${kid.name}'s card?`))
      return change({ remove_albums: [...sel.albums], remove_tracks: [...sel.tracks] });
  }
  const toggleAlbum =(id) => change(selAlbums.has(id) ? { remove_albums: [id] } : { add_albums: [id] });
  function toggleTrack(album, tr) {
    if (selAlbums.has(album.id)) {
      // album was fully picked: switch to picking every other track
      const rest = album.tracks.filter((x) => x.id !== tr.id).map((x) => x.id);
      return change({ remove_albums: [album.id], add_tracks: rest });
    }
    return change(selTracks.has(tr.id) ? { remove_tracks: [tr.id] } : { add_tracks: [tr.id] });
  }
  function removeFromCard(f) {
    if (!selAlbums.has(f.album_id)) return change({ remove_tracks: [f.track_id] });
    const rest = manifest.files.filter((x) => x.album_id === f.album_id && !x.art && x.track_id !== f.track_id);
    return change({ remove_albums: [f.album_id], add_tracks: rest.map((x) => x.track_id) });
  }
  function addArtist(name) {
    const ids = albums.filter((a) => a.albumartist === name && !selAlbums.has(a.id)).map((a) => a.id);
    if (ids.length) change({ add_albums: ids });
  }
  const albumPartial = (a) => !selAlbums.has(a.id) && manifest.files.some((f) => f.album_id === a.id && !f.art);

  async function openAlbum(a) { open = await api.get(`/api/albums/${a.id}`); }

  // ---- sync ----
  async function startSync() {
    let root;
    try { root = await sync.pickCard(); } catch { return; }
    manifest = await api.get(`/api/kids/${kid.id}/manifest`);
    const p = await sync.plan(root, kid, manifest);
    syncing = { root, plan: p, progress: 0, total: p.add.length + p.remove.length, msg: '', done: false, running: false };
  }
  async function confirmSync() {
    syncing.running = true;
    const ctl = new AbortController();
    syncing.ctl = ctl;
    try {
      await sync.run(syncing.root, kid, syncing.plan, (n, total, msg) => {
        syncing.progress = n; syncing.total = total; syncing.msg = msg;
      }, ctl.signal);
      syncing.msg = ctl.signal.aborted ? 'Stopped. You can sync again to finish.' : 'All done! Safely eject the card.';
    } catch (e) {
      syncing.msg = 'Something went wrong: ' + e.message;
    }
    syncing.done = true;
  }

  // ---- admin ----
  async function addKid() {
    if (!newKid.name.trim()) return;
    await api.post('/api/kids', newKid);
    newKid = { name: '', color: '#4f7cff', card_gb: 16 };
    loadKids();
  }
  async function saveKid(k) { await api.put(`/api/kids/${k.id}`, k); loadKids(); }
  async function deleteKid(k) {
    if (confirm(`Delete ${k.name}'s profile and selection?`)) { await api.del(`/api/kids/${k.id}`); loadKids(); }
  }
  async function pickAdminKid(k) {
    adminKid = k;
    hiddenIds = await api.get(`/api/kids/${k.id}/hidden`);
    if (!albums.length || kid) albums = await api.get(`/api/albums?q=${encodeURIComponent(q)}`);
  }
  async function toggleHidden(a) {
    hiddenIds = await api.post(`/api/kids/${adminKid.id}/hidden`, { album_ids: [a.id], hidden: !hiddenIds.includes(a.id) });
  }
  async function openAdmin() {
    kid = null; view = 'admin'; adminKid = null;
    albums = await api.get('/api/albums');
  }
</script>

{#if !kid && view !== 'admin'}
  <main class="pick">
    <img class="logo" src="/icon-192.png" alt="Stowaway" />
    <h1>Who's listening?</h1>
    <div class="kids">
      {#each kids as k}
        <button class="kid" style="--c:{k.color}" onclick={() => choose(k)}>
          <span class="avatar">{k.name[0]}</span>{k.name}
        </button>
      {/each}
    </div>
    {#if !kids.length}<p>No profiles yet. Add one in the grown-ups area.</p>{/if}
    <button class="link" onclick={openAdmin}>Grown-ups</button>
  </main>
{:else if view === 'admin'}
  <main class="admin">
    <header><h1>Grown-ups</h1><button onclick={() => { view = 'library'; }}>Done</button></header>
    {#if status}
      <section class="card">
        <h2>Library</h2>
        <p>{status.albums} albums · {status.tracks} tracks · cache {status.cache_gb} / {status.cache_cap_gb} GB
          · {status.queued} waiting to convert{status.failed ? ` · ${status.failed} failed` : ''}</p>
        {#if status.scan.running}<p>Scanning {status.scan.scanned} / {status.scan.total}…</p>{/if}
        {#if status.scan.error}<p class="err">Last scan failed: {status.scan.error}</p>{/if}
        <button onclick={() => api.post('/api/admin/rescan')} disabled={status.scan.running}>Rescan now</button>
        <button onclick={clearCache}>Clear cache</button>
      </section>
    {/if}
    <section class="card">
      <h2>Kids</h2>
      {#each kids as k}
        <div class="row">
          <input type="color" bind:value={k.color} onchange={() => saveKid(k)} />
          <input bind:value={k.name} onchange={() => saveKid(k)} />
          <label>Card <input type="number" min="1" bind:value={k.card_gb} onchange={() => saveKid(k)} /> GB</label>
          <button onclick={() => pickAdminKid(k)}>Hidden albums</button>
          <button class="danger" onclick={() => deleteKid(k)}>Delete</button>
        </div>
      {/each}
      <div class="row">
        <input type="color" bind:value={newKid.color} />
        <input placeholder="Name" bind:value={newKid.name} />
        <label>Card <input type="number" min="1" bind:value={newKid.card_gb} /> GB</label>
        <button onclick={addKid}>Add kid</button>
      </div>
    </section>
    {#if adminKid}
      <section class="card">
        <h2>Albums hidden from {adminKid.name}</h2>
        <input class="search" placeholder="Filter…" bind:value={q}
          oninput={async () => (albums = await api.get(`/api/albums?q=${encodeURIComponent(q)}`))} />
        <div class="hidelist">
          {#each albums as a (a.id)}
            <label class:hid={hiddenIds.includes(a.id)}>
              <input type="checkbox" checked={hiddenIds.includes(a.id)} onchange={() => toggleHidden(a)} />
              {a.albumartist} – {a.album}
            </label>
          {/each}
        </div>
      </section>
    {/if}
  </main>
{:else}
  <header class="top" style="--c:{kid.color}" bind:offsetHeight={topH}>
    <button class="who" onclick={() => (kid = null)}><span class="avatar">{kid.name[0]}</span>{kid.name}</button>
    <nav>
      <button class:on={view === 'library'} onclick={() => (view = 'library')}>Music</button>
      <button class:on={view === 'card'} onclick={() => (view = 'card')}>My card ({trackCount})</button>
    </nav>
    <div class="meter" title="{gb(usedBytes)} of {kid.card_gb} GB">
      <div class="fill" class:over={usedBytes > capBytes} style="width:{Math.min(100, (usedBytes / capBytes) * 100)}%"></div>
      <span>{gb(usedBytes)} / {kid.card_gb} GB</span>
    </div>
    <button class="sync" onclick={startSync} disabled={!sync.supported() || usedBytes > capBytes}>Put on my card</button>
  </header>

  {#if !sync.supported()}
    <p class="warn">Card copying needs Edge or Chrome, opened over https.</p>
  {/if}

  {#if view === 'library'}
    <main>
      <div class="searchbar" style="top:{topH}px">
        <input class="search" placeholder="Search artists, albums, songs…" bind:value={q} oninput={onSearch} />
        {#if trackCount > 0}<button class="link" onclick={removeAll}>Remove everything</button>{/if}
      </div>
      <div class="grid">
        {#each albums as a, i (a.id)}
          {#if i === 0 || albums[i - 1].albumartist !== a.albumartist}
            <div class="artist">
              <h2>{a.albumartist}</h2>
              <button class="link" onclick={() => addArtist(a.albumartist)}>+ all</button>
            </div>
          {/if}
          <div class="album" class:picked={selAlbums.has(a.id)} class:partial={albumPartial(a)}>
            <button class="cover" onclick={() => openAlbum(a)}>
              <img loading="lazy" src="/api/art/{a.id}" alt="" onerror={(e) => (e.currentTarget.style.visibility = 'hidden')} />
            </button>
            <div class="meta">
              <b>{a.album}</b><small>{a.year ?? ''} · {a.tracks} songs</small>
            </div>
            <button class="add" onclick={() => toggleAlbum(a.id)} aria-label="toggle album">
              {selAlbums.has(a.id) ? '✓' : '+'}
            </button>
          </div>
        {/each}
      </div>
    </main>
  {:else}
    <main>
      <h2>On my card: {trackCount} songs, {readyCount} ready</h2>
      {#if trackCount === 0}<p>Nothing picked yet. Go to Music and tap + on an album.</p>
      {:else}<button class="link" onclick={removeAll}>Remove everything</button>{/if}
      <ul class="cardlist">
        {#each manifest.files.filter((f) => !f.art) as f (f.dest)}
          <li>
            <span class="dot" class:ready={f.ready}></span>
            <span class="path">{f.dest}</span>
            <button class="link" onclick={() => removeFromCard(f)}>remove</button>
          </li>
        {/each}
      </ul>
    </main>
  {/if}

  {#if open}
    <div class="modal" onclick={(e) => e.target === e.currentTarget && (open = null)} role="presentation">
      <div class="sheet">
        <div class="head">
          <img src="/api/art/{open.id}" alt="" />
          <div>
            <h2>{open.album}</h2><p>{open.albumartist} {open.year ? `· ${open.year}` : ''}</p>
            <button onclick={() => toggleAlbum(open.id)}>{selAlbums.has(open.id) ? 'Remove whole album' : 'Add whole album'}</button>
          </div>
          <button class="close" onclick={() => (open = null)}>✕</button>
        </div>
        <ol>
          {#each open.tracks as tr}
            {@const on = selAlbums.has(open.id) || selTracks.has(tr.id)}
            <li class:on>
              <button onclick={() => toggleTrack(open, tr)}>{on ? '✓' : '+'}</button>
              <span>{tr.discnum && open.tracks.some((x) => x.discnum > 1) ? tr.discnum + '-' : ''}{tr.tracknum ?? ''}</span>
              <span class="title">{tr.title}</span>
              <small>{tr.duration ? mins(tr.duration) : ''}</small>
            </li>
          {/each}
        </ol>
      </div>
    </div>
  {/if}

  {#if syncing}
    <div class="modal" role="presentation">
      <div class="sheet small">
        {#if !syncing.running}
          <h2>Ready to sync</h2>
          {#if syncing.plan.otherKid}<p class="warn">This card belongs to {syncing.plan.otherKid}! Their music will be replaced.</p>{/if}
          <p>Add <b>{syncing.plan.add.filter((f) => !f.art).length}</b> songs, remove <b>{syncing.plan.remove.filter((d) => d.endsWith('.mp3')).length}</b>.</p>
          {#if syncing.plan.add.some((f) => !f.ready && !f.art)}<p><small>Some songs are still converting; they'll be finished during the copy, which will be slower.</small></p>{/if}
          <div class="row"><button onclick={() => (syncing = null)}>Cancel</button><button class="sync" onclick={confirmSync}>Go!</button></div>
        {:else}
          <h2>{syncing.done ? 'Finished' : 'Copying…'}</h2>
          <progress max={syncing.total || 1} value={syncing.progress}></progress>
          <p><small>{syncing.msg}</small></p>
          {#if syncing.done}
            <button onclick={() => (syncing = null)}>Close</button>
          {:else}
            <button onclick={() => syncing.ctl.abort()}>Stop</button>
          {/if}
        {/if}
      </div>
    </div>
  {/if}
{/if}
