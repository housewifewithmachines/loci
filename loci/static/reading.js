// What may Loci read? One tree of all folders. A choice holds for everything below it, until another choice deeper down.

import {api} from './api.js';
import {t} from './i18n.js';
import {icon} from './icons.js';
import {element, failed, plural, toast, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);
export const LEVELS = [['all', 'eye', t('Read')], ['names', 'tag', t('Name only')], ['none', 'eye-off', t('Not')]];

export class ReadingTree {
  // `changed` hears that something is read differently, so the screen behind this can show it.
  constructor(changed) {
    this.changed = changed;
    $('#reading-all').addEventListener('click', () => this.open());
    $('#reading-dialog').addEventListener('close', () => { if (this.touched) this.changed(); });
  }

  // Without a folder: everything. With one: that folder and what is in it.
  async open(entry = null) {
    this.touched = false;
    $('#reading-title').textContent = entry ? entry.name : t('What may Loci read?');
    $('#reading-all').hidden = !entry;
    $('#reading-tree').replaceChildren();
    if (!$('#reading-dialog').open) showDialog($('#reading-dialog'));
    try {
      let {folders} = await api.get('reading', {});
      if (entry) {
        const parent = entry.path.split('/').slice(0, -1).join('/');
        folders = (entry.path ? (await api.get('reading', {root: entry.root, path: parent})).folders : folders).filter(folder => folder.root === entry.root && folder.path === entry.path);
      }
      const rows = folders.map(folder => this.row(folder, 0));
      $('#reading-tree').replaceChildren(...rows);
      if (folders.length === 1) rows[0].unfold();
    } catch (error) { failed(error); }
  }

  row(folder, depth) {
    const row = element('li', 'reading-row'), line = element('div', 'reading-line'), fold = element('button', 'icon-button reading-fold'), labels = element('span', 'reading-name'), under = element('ul');
    Object.assign(row, {folder});
    row.style.setProperty('--depth', depth);
    fold.type = 'button';
    fold.append(icon('chevron'));
    fold.setAttribute('aria-label', t`Folders in ${folder.name}`);
    fold.setAttribute('aria-expanded', 'false');
    labels.append(element('strong', '', folder.name), element('small'));
    const choices = element('div', 'reading-choice');
    choices.setAttribute('role', 'radiogroup');
    choices.setAttribute('aria-label', t`What Loci reads of ${folder.name}`);
    LEVELS.forEach(([level, symbol, label]) => {
      const button = element('button', '');
      button.type = 'button';
      button.dataset.level = level;
      button.title = label;
      button.setAttribute('role', 'radio');
      button.append(icon(symbol), element('span', '', label));
      button.addEventListener('click', () => this.choose(row, level));
      choices.append(button);
    });
    line.append(fold, icon('folder'), labels, choices);
    row.append(line, under);
    row.unfold = async () => {
      const open = fold.getAttribute('aria-expanded') !== 'true';
      fold.setAttribute('aria-expanded', String(open));
      under.hidden = !open;
      if (!open || row.filled) return;
      row.filled = true;
      try {
        const {folders} = await api.get('reading', {root: folder.root, path: folder.path});
        under.replaceChildren(...folders.map(item => this.row(item, depth + 1)));
        if (!folders.length) fold.classList.add('empty');
      } catch (error) { row.filled = false; failed(error); }
    };
    fold.addEventListener('click', row.unfold);
    labels.addEventListener('click', row.unfold);
    this.paint(row);
    return row;
  }

  paint(row) {
    const {folder} = row, own = folder.level !== folder.above || folder.path === '';
    row.querySelectorAll(':scope > .reading-line [data-level]').forEach(button => {
      const on = button.dataset.level === folder.level;
      button.classList.toggle('on', on);
      button.classList.toggle('own', on && own);
      button.setAttribute('aria-checked', String(on));
      button.disabled = folder.fixed;
    });
    row.classList.toggle('closed', folder.level === 'none');
    const count = folder.except.length, names = folder.except.slice(0, 2).map(item => item.path.split('/').at(-1)).join(', ');
    row.querySelector(':scope > .reading-line small').textContent = folder.fixed ? t('kept out by the configuration') : !count ? '' : count < 3 ? t`except ${names}` : t`except ${names} and ${plural(count - 2, t('other'), t('others'))}`;
  }

  async choose(row, level) {
    const {folder} = row;
    if (level === folder.level) return;
    try {
      Object.assign(folder, await api.post('reading', {root: folder.root, path: folder.path, level}));
      this.touched = true;
      this.paint(row);
      toast(level === 'all' ? t`Loci reads ${folder.name} from now on` : level === 'names' ? t`Of ${folder.name} Loci only knows the names now` : t`Loci has forgotten what it knew of ${folder.name}`);
      // What hangs below follows, and what is above has one exception more or less.
      await Promise.all([...row.querySelectorAll('.reading-row')].concat(this.above(row)).map(other => this.again(other)));
    } catch (error) { failed(error); }
  }

  above(row) { const found = []; for (let node = row.parentElement.closest('.reading-row'); node; node = node.parentElement.closest('.reading-row')) found.push(node); return found; }

  async again(row) {
    const {folder} = row, parent = folder.path.split('/').slice(0, -1).join('/');
    const {folders} = await (this.asked(folder.path ? {root: folder.root, path: parent} : {}));
    const now = folders.find(item => item.root === folder.root && item.path === folder.path);
    if (now) { Object.assign(folder, now); this.paint(row); }
  }

  // Rows of one folder ask the same question at the same moment; it is sent once.
  asked(question) {
    const key = JSON.stringify(question);
    this.pending ||= new Map();
    if (!this.pending.has(key)) this.pending.set(key, api.get('reading', question).finally(() => this.pending.delete(key)));
    return this.pending.get(key);
  }
}
