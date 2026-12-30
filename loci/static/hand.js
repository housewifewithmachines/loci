// "In your hand": what you picked up stays with you while you walk to another folder, also on a phone and after a reload.

import {t} from './i18n.js';
import {icon} from './icons.js';
import {plural} from './ui.js';

const $ = selector => document.querySelector(selector);
const KEPT = 'loci-hand';

export class Hand {
  constructor({onPlace}) {
    this.items = [];
    this.copy = false;
    $('#hand-place').addEventListener('click', onPlace);
    $('#hand-drop').addEventListener('click', () => this.empty());
    try { Object.assign(this, JSON.parse(sessionStorage.getItem(KEPT)) || {}); } catch { /* nothing usable was kept */ }
  }

  take(entries, copy) {
    this.items = entries.map(({root, path, name}) => ({root, path, name}));
    this.copy = copy;
    this.keep();
  }

  empty() { this.items = []; this.keep(); }

  // What was picked up in a place that is not here (any more), or that leaves no trace, is not kept in this tab.
  only(roots) {
    const fine = new Set(roots.filter(root => !root.traceless).map(root => root.id));
    if (this.items.some(item => !fine.has(item.root))) { this.items = this.items.filter(item => fine.has(item.root)); this.keep(); }
  }

  keep() {
    if (this.items.length) sessionStorage.setItem(KEPT, JSON.stringify({items: this.items, copy: this.copy}));
    else sessionStorage.removeItem(KEPT);
    this.show(this.possible);
  }

  // `possible`: the folder on the screen can receive files.
  show(possible) {
    this.possible = possible;
    $('#hand-bar').hidden = !this.items.length;
    if (!this.items.length) return;
    $('#hand-icon').replaceChildren(icon(this.copy ? 'copy' : 'hand'));
    $('#hand-text').textContent = this.items.length === 1 ? this.items[0].name : plural(this.items.length, t('item'), t('items'));
    $('#hand-kind').textContent = this.copy ? t('to copy') : t('to move');
    $('#hand-place').disabled = !possible;
  }
}
