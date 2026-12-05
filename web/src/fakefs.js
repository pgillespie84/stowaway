// In-memory stand-in for the File System Access API's directory handles (tests only).

class FakeFile {
  constructor(name) { this.kind = 'file'; this.name = name; this.data = new Uint8Array(); }
  async getFile() {
    const data = this.data;
    return { size: data.length, text: async () => new TextDecoder().decode(data) };
  }
  async createWritable() {
    const chunks = [];
    const file = this;
    const enc = new TextEncoder();
    const commit = () => {
      const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
      let o = 0;
      for (const c of chunks) { out.set(c, o); o += c.length; }
      file.data = out;
    };
    const ws = new WritableStream({
      write(c) { chunks.push(typeof c === 'string' ? enc.encode(c) : new Uint8Array(c)); },
      close: commit,
    });
    ws.write = async (c) => { chunks.push(typeof c === 'string' ? enc.encode(c) : new Uint8Array(c)); };
    return ws;
  }
}

export class FakeDir {
  constructor(name = '') { this.kind = 'directory'; this.name = name; this.children = new Map(); }
  async getFileHandle(name, { create = false } = {}) {
    let h = this.children.get(name);
    if (!h) {
      if (!create) throw new DOMException(name, 'NotFoundError');
      h = new FakeFile(name);
      this.children.set(name, h);
    }
    if (h.kind !== 'file') throw new DOMException(name, 'TypeMismatchError');
    return h;
  }
  async getDirectoryHandle(name, { create = false } = {}) {
    let h = this.children.get(name);
    if (!h) {
      if (!create) throw new DOMException(name, 'NotFoundError');
      h = new FakeDir(name);
      this.children.set(name, h);
    }
    if (h.kind !== 'directory') throw new DOMException(name, 'TypeMismatchError');
    return h;
  }
  async removeEntry(name) {
    const h = this.children.get(name);
    if (!h) throw new DOMException(name, 'NotFoundError');
    if (h.kind === 'directory' && h.children.size) throw new DOMException(name, 'InvalidModificationError');
    this.children.delete(name);
  }
  async *entries() { yield* this.children.entries(); }

  /** Test helpers */
  put(path, text = 'x') {
    const parts = path.split('/');
    let d = this;
    for (const p of parts.slice(0, -1)) {
      if (!d.children.has(p)) d.children.set(p, new FakeDir(p));
      d = d.children.get(p);
    }
    const f = new FakeFile(parts.at(-1));
    f.data = new TextEncoder().encode(text);
    d.children.set(f.name, f);
  }
  list(prefix = '') {
    return [...this.children.values()].flatMap((h) =>
      h.kind === 'file' ? [prefix + h.name] : h.list(prefix + h.name + '/'));
  }
  dirs(prefix = '') {
    return [...this.children.values()].filter((h) => h.kind === 'directory')
      .flatMap((h) => [prefix + h.name, ...h.dirs(prefix + h.name + '/')]);
  }
  read(path) {
    let d = this;
    const parts = path.split('/');
    for (const p of parts.slice(0, -1)) d = d.children.get(p);
    return new TextDecoder().decode(d.children.get(parts.at(-1)).data);
  }
}
