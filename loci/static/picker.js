// Choosing a folder by walking to it.

import {api} from './api.js';
import {t} from './i18n.js';
import {icon} from './icons.js';
import {askName, element, failed, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);

export class FolderPicker {
  constructor() {
    this.dialog = $('#picker-dialog');
    this.list = $('#picker-list');
    $('#picker-new').addEventListener('click', () => askName({
      title: t('New folder'), initial: t('New folder'), submit: t('Create'),
      run: async name => { const made = await api.post('folders', {root: this.root.id, path: this.path, name}); await this.show(this.root, made.path); },
    }));
  }

  // Resolves with {root, path}, or null when cancelled.
  async choose({roots, start, title, submit, reading = false, without = []}) {
    this.reading = reading;
    this.without = new Set(without.map(entry => `${entry.root}/${entry.path}`));  // a folder cannot go into itself
    this.roots = roots.filter(root => !root.traceless && (reading || root.writable));  // a traceless place is nobody's, and holds nothing new
    $('#picker-title').textContent = title;
    $('#picker-submit').textContent = submit;
    const root = this.roots.find(item => item.id === start.root) || this.roots[0];
    this.dialog.returnValue = '';
    showDialog(this.dialog);
    this.show(root, root.id === start.root ? start.path : '').catch(failed);
    await new Promise(resolve => this.dialog.addEventListener('close', resolve, {once: true}));
    return this.dialog.returnValue === 'choose' ? {root: this.root.id, path: this.path} : null;
  }

  // Until the folder is there, nothing can be put anywhere: a quick press would land in the one before it.
  async show(root, path) {
    const asked = this.asked = {}, before = $('#picker-submit').disabled;
    $('#picker-submit').disabled = true;
    let found;
    try { found = await api.get('folders', {root: root.id, path}); } catch (error) { if (asked === this.asked) $('#picker-submit').disabled = before; throw error; }
    if (asked !== this.asked) return;
    const folders = found.folders.filter(name => !this.without.has(`${root.id}/${path ? `${path}/${name}` : name}`));
    this.root = root;
    this.path = found.path;
    $('#picker-new').hidden = !found.writable;
    $('#picker-submit').disabled = !found.writable && !this.reading;
    this.trail();
    this.list.replaceChildren(...folders.map(name => this.row('folder', name, () => this.show(root, path ? `${path}/${name}` : name))));
    if (!folders.length) this.list.append(element('p', 'picker-empty', t('There are no more folders in here. You can simply choose this one.')));
    this.list.scrollTop = 0;
    this.list.querySelector('button')?.focus();
  }

  row(symbol, label, run) {
    const button = element('button', 'picker-row');
    button.type = 'button';
    button.append(icon(symbol), element('span', '', label), icon('chevron'));
    button.addEventListener('click', () => run().catch(failed));
    return button;
  }

  places() {
    $('#picker-trail').replaceChildren(element('strong', '', t('Storage places')));
    this.list.replaceChildren(...this.roots.map(root => this.row('folder', root.label, () => this.show(root, ''))));
  }

  trail() {
    const parts = this.path.split('/').filter(Boolean);
    const steps = [{label: this.root.label, path: ''}, ...parts.map((label, index) => ({label, path: parts.slice(0, index + 1).join('/')}))];
    const nodes = [];
    if (this.roots.length > 1) nodes.push(this.step(t('Storage places'), () => this.places()));
    steps.forEach(step => nodes.push(this.step(step.label, () => this.show(this.root, step.path).catch(failed))));
    $('#picker-trail').replaceChildren(...nodes.flatMap((node, index) => (index ? [icon('chevron'), node] : [node])));
  }

  step(label, run) {
    const button = element('button', '', label);
    button.type = 'button';
    button.addEventListener('click', run);
    return button;
  }
}
