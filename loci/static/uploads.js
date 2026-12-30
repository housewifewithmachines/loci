// Uploads: files and whole folders, a few at a time, with progress, and a question when a name already exists.

import {ApiError, api} from './api.js';
import {t} from './i18n.js';
import {askConflict, failed, plural, toast} from './ui.js';

const $ = selector => document.querySelector(selector);
const AT_ONCE = 3;

// A dropped folder only shows its content through this older interface; it must be asked during the drop itself.
export async function droppedFiles(transfer) {
  const entries = [...transfer.items].map(item => item.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.length) return [...transfer.files].map(file => ({file, folder: ''}));
  const found = [];
  const visit = async (entry, folder) => {
    if (entry.isFile) {
      found.push({file: await new Promise((resolve, reject) => entry.file(resolve, reject)), folder});
      return;
    }
    const reader = entry.createReader();
    const inside = folder ? `${folder}/${entry.name}` : entry.name;
    const before = found.length;
    for (let batch; (batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject))).length;) {
      for (const child of batch) await visit(child, inside);
    }
    if (found.length === before) found.push({file: null, folder: inside});
  };
  for (const entry of entries) await visit(entry, '');
  return found;
}

export function chosenFiles(input) {
  return [...input.files].map(file => ({file, folder: file.webkitRelativePath.split('/').slice(0, -1).join('/')}));
}

export class Uploads {
  constructor(onDone) {
    this.onDone = onDone;
    this.busy = false;
    $('#upload-cancel').addEventListener('click', () => this.abort?.abort());
    window.addEventListener('beforeunload', event => { if (this.busy) event.preventDefault(); });
  }

  // The destination is fixed here: walking to another folder meanwhile changes nothing.
  async start(items, root, destination) {
    if (!items.length) return;
    if (this.busy) { toast(t('An upload is already going on. Wait until it is done.'), {error: true}); return; }
    Object.assign(this, {busy: true, abort: new AbortController(), forAll: null, question: Promise.resolve(), sent: new Map(), done: 0, skipped: 0});
    this.files = items.filter(item => item.file);
    this.total = this.files.reduce((sum, item) => sum + item.file.size, 0);
    $('#upload-panel').hidden = false;
    this.show();
    try {
      await this.makeFolders(items, root, destination);
      const waiting = [...this.files];
      const worker = async () => { while (waiting.length && !this.abort.signal.aborted) await this.send(waiting.shift(), root, destination); };
      await Promise.all(Array.from({length: AT_ONCE}, worker));
      if (this.abort.signal.aborted) toast(t`Stopped. ${plural(this.done, t('file is'), t('files are'))} there already.`);
      else if (this.done || !this.files.length) toast(t`${this.files.length ? plural(this.done, t('file'), t('files')) : t('Folder')} uploaded${this.skipped ? t`, ${this.skipped} skipped` : ''}`);
    } catch (error) { failed(error); } finally {
      this.busy = false;
      $('#upload-panel').hidden = true;
      this.onDone();
    }
  }

  async makeFolders(items, root, destination) {
    const folders = new Set();
    items.forEach(({folder}) => folder.split('/').filter(Boolean).forEach((_, index, parts) => folders.add(parts.slice(0, index + 1).join('/'))));
    for (const folder of [...folders].sort()) {
      const path = [destination, ...folder.split('/').slice(0, -1)].filter(Boolean).join('/');
      try { await api.post('folders', {root, path, name: folder.split('/').at(-1)}); } catch (error) { if (error.code !== 'conflict') throw error; }
    }
  }

  async send(item, root, destination) {
    let arrived = false;
    const path = [destination, item.folder].filter(Boolean).join('/');
    const attempt = conflict => api.upload(root, path, item.file, {
      conflict, signal: this.abort.signal, progress: sent => { this.sent.set(item, Math.min(sent, item.file.size)); this.show(); },
    });
    try {
      try { await attempt(this.forAll === 'skip' ? 'fail' : this.forAll || 'fail'); } catch (error) {
        if (error.code !== 'conflict') throw error;
        const choice = await this.ask(item.file.name);
        if (choice === 'skip') { this.skipped += 1; return; }
        await attempt(choice);
      }
      this.done += 1;
      arrived = true;
    } catch (error) {
      if (error instanceof ApiError && error.code === 'network') { this.abort.abort(); throw error; }
      if (error.code !== 'cancelled') toast(`${item.file.name}: ${error.message}`, {error: true});
    } finally {
      if (arrived) this.sent.set(item, item.file.size); else { this.sent.delete(item); this.total -= item.file.size; }  // skipped or failed: it was not sent
      this.show();
    }
  }

  // Three files are under way at once, but there is one question on the screen at a time.
  ask(name) {
    this.question = this.question.then(async () => {
      if (this.abort.signal.aborted) return 'skip';  // stopped: then nothing is asked any more
      if (this.forAll) return this.forAll;
      const {choice, all} = await askConflict(name, {more: this.files.length > 1});
      if (!choice) { this.abort.abort(); return 'skip'; }
      if (all) this.forAll = choice;
      return choice;
    });
    return this.question;
  }

  show() {
    const sent = [...this.sent.values()].reduce((sum, bytes) => sum + bytes, 0);
    const share = this.total ? Math.round(100 * sent / this.total) : 0;
    $('#upload-text').textContent = this.files.length === 1 ? this.files[0].file.name : t`${this.done + this.skipped} of ${this.files.length} files`;
    $('#upload-share').textContent = `${share}%`;
    $('#upload-progress').value = share;
  }
}
