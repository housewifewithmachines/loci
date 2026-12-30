// The files on the screen: cards or rows, what is selected, and how mouse, keyboard and fingers reach them.

import {api} from './api.js';
import {LOCALE, t} from './i18n.js';
import {fileIcon, fileTypeClass, icon} from './icons.js';
import {element, plural} from './ui.js';

const LONG_PRESS = 450;
const ITEMS = 'application/x-loci-items';
const touching = event => event.pointerType === 'touch' || event.pointerType === 'pen';

// Pictures are asked for a few at a time, the ones on the screen first. A phone far away would otherwise hold more
// connections at once than Loci gives one sender, and a refused picture would stay an icon. One that fails is asked again.
const AT_ONCE = 6, AGAIN = [800, 2500], STUCK = 30_000;
const watched = new Set(), waiting = [], flying = new Map();  // flying: a picture that is being fetched, and how it gives its place back
const seen = new IntersectionObserver(found => {
  for (const {target, isIntersecting} of found) {
    if (!isIntersecting) continue;
    seen.unobserve(target);
    watched.delete(target);
    waiting.push(target);
  }
  fetchPictures();
}, {rootMargin: '300px'});

function fetchPictures() {
  // The screen is drawn anew when more results come: a picture that left it gives its place back at once.
  for (const [image, settle] of flying) if (!image.isConnected) settle();
  for (const image of watched) if (!image.isConnected) { seen.unobserve(image); watched.delete(image); }
  while (flying.size < AT_ONCE && waiting.length) {
    const image = waiting.shift();
    if (!image.isConnected) continue;
    const settle = () => { if (flying.delete(image)) { clearTimeout(timer); fetchPictures(); } };
    const timer = setTimeout(settle, STUCK);
    flying.set(image, settle);
    image.addEventListener('load', settle, {once: true});
    image.addEventListener('error', () => {
      settle();
      pictureFailed(image);
    }, {once: true});
    image.src = image.dataset.src;
  }
}

// A picture without a thumbnail is an answer (4xx), and becomes an icon. A busy Loci or a lost connection is not: then it
// is asked again, a little later.
async function pictureFailed(image) {
  const tries = Number(image.dataset.tries || 0);
  let again = tries < AGAIN.length;
  if (again) {
    try {
      const {status} = await fetch(image.dataset.src, {credentials: 'same-origin'});
      again = status < 400 || status >= 500;
    } catch { again = true; }
  }
  if (!again) { image.dispatchEvent(new Event('gone')); return; }
  image.dataset.tries = tries + 1;
  setTimeout(() => {
    if (!image.isConnected) return;
    image.removeAttribute('src');
    waiting.push(image);
    fetchPictures();
  }, AGAIN[tries]);
}

function askPicture(image, address) {
  image.dataset.src = address;
  watched.add(image);
  seen.observe(image);
}

export function formatSize(bytes) {
  if (bytes === null || bytes === undefined) return '—';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['kB', 'MB', 'GB', 'TB'];
  let value = bytes / 1024, unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
  return `${value.toLocaleString(LOCALE, {maximumFractionDigits: value >= 10 ? 0 : 1})} ${units[unit]}`;
}

export function formatDate(timestamp) {
  if (!timestamp) return '—';
  const date = new Date(timestamp * 1000), today = new Date();
  if (date.toDateString() === today.toDateString()) return date.toLocaleTimeString(LOCALE, {hour: '2-digit', minute: '2-digit'});
  return date.toLocaleDateString(LOCALE, {day: 'numeric', month: 'short', year: date.getFullYear() === today.getFullYear() ? undefined : 'numeric'});
}

export const keyOf = entry => entry.id || `${entry.root}:${entry.path}`;

export class FileView {
  // callbacks: open, preview, menu, selection, action, dropItems, dropFiles, sort
  constructor(area, callbacks) {
    Object.assign(this, {area, callbacks, entries: [], selected: new Set(), anchor: null, choosing: false, view: 'grid', options: {}});
    this.bindPointer();
    this.bindDrag();
    area.addEventListener('keydown', event => this.onKey(event));
  }

  at(event) {
    const node = event.target.closest?.('[data-index]');
    return node ? {node, index: Number(node.dataset.index), entry: this.entries[Number(node.dataset.index)]} : null;
  }

  bindPointer() {
    let press = null, pressed = false, touch = false, down = null;
    const release = this.release = () => { clearTimeout(press); press = down = null; };
    // A finger that stays down ticks. The phone can count quicker than Loci: then its own sign of a long press counts.
    this.hold = () => {
      if (!down) return;
      const {index} = down;
      release();
      pressed = this.choosing = true;
      this.toggle(index);
      if (navigator.userActivation?.hasBeenActive) navigator.vibrate?.(12);
    };
    this.area.addEventListener('pointerdown', event => {
      touch = this.finger = touching(event);
      pressed = false;
      const hit = this.at(event), second = down;
      release();
      if (second) return;  // two fingers: that is zooming, not choosing
      if (!touch || !hit || hit.entry.trash || hit.entry.shared || hit.entry.traceless || event.target.closest('.file-menu')) return;
      down = hit;
      press = setTimeout(this.hold, LONG_PRESS);
    });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(name => this.area.addEventListener(name, release));
    this.area.addEventListener('pointermove', event => { if (press && Math.hypot(event.movementX, event.movementY) > 6) release(); });
    this.area.addEventListener('scroll', release, true);
    this.area.addEventListener('click', event => {
      if (pressed) { pressed = false; return; }
      const hit = this.at(event);
      if (!hit) { if (!event.target.closest('.list-header')) this.clear(); return; }
      const action = event.target.closest('[data-file-action]');
      if (action) { this.callbacks.action(action.dataset.fileAction, hit.entry); return; }
      // With a finger, ticked means choosing and nothing else: a menu is about its own file, and ticks nothing.
      if (event.target.closest('.file-menu')) { event.stopPropagation(); if (!touch) this.only(hit.index); this.callbacks.menu(hit.entry, event); return; }
      if (event.target.closest('.file-check')) { if (touch) this.choosing = true; this.toggle(hit.index); return; }
      // A click on the one that is chosen lets it go again. The second click of a double one chooses it, and opens.
      const alone = this.selected.size === 1 && this.selected.has(keyOf(hit.entry));
      if (this.choosing) this.toggle(hit.index);
      else if (!touch && alone && event.detail === 1 && !event.shiftKey && !event.ctrlKey && !event.metaKey) this.clear();
      else if (touch) this.callbacks.open(hit.entry);
      else this.choose(hit.index, event);
    });
    this.area.addEventListener('dblclick', event => { const hit = this.at(event); if (hit && !touch && !event.target.closest('.file-menu, .file-check')) this.callbacks.open(hit.entry); });
    this.area.addEventListener('contextmenu', event => {
      const hit = this.at(event);
      if (!hit) return;
      event.preventDefault();
      if (touch) { this.hold(); return; }
      if (!this.selected.has(keyOf(hit.entry))) this.only(hit.index);
      this.callbacks.menu(hit.entry, event);
    });
  }

  bindDrag() {
    const target = event => { const hit = this.at(event); return hit?.entry.kind === 'folder' && !hit.entry.trash ? hit : null; };
    const accepts = event => [...event.dataTransfer.types].some(type => type === ITEMS || type === 'Files');
    this.area.addEventListener('dragstart', event => {
      const hit = this.at(event);
      if (!hit || this.finger) { event.preventDefault(); this.hold(); return; }  // dragging is for a mouse
      if (!this.selected.has(keyOf(hit.entry))) this.only(hit.index);
      event.dataTransfer.setData(ITEMS, JSON.stringify(this.chosen().map(({root, path}) => ({root, path}))));
      event.dataTransfer.effectAllowed = 'move';
    });
    this.area.addEventListener('dragover', event => { const hit = target(event); if (hit && accepts(event)) { event.preventDefault(); hit.node.classList.add('drop-target'); } });
    this.area.addEventListener('dragleave', event => event.target.closest?.('[data-index]')?.classList.remove('drop-target'));
    this.area.addEventListener('drop', event => {
      const hit = target(event);
      this.area.querySelector('.drop-target')?.classList.remove('drop-target');
      if (!hit || !accepts(event)) return;
      event.preventDefault();
      event.stopPropagation();
      const items = event.dataTransfer.getData(ITEMS);
      if (items) this.callbacks.dropItems(JSON.parse(items), hit.entry); else this.callbacks.dropFiles(event.dataTransfer, hit.entry);
    });
  }

  onKey(event) {
    const command = event.ctrlKey || event.metaKey, key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    const chosen = this.chosen();
    const run = {
      Enter: () => chosen.length && this.callbacks.open(chosen[0]),
      ' ': () => chosen.length && this.callbacks.preview(chosen[0]),
      F2: () => chosen.length === 1 && this.callbacks.action('rename', chosen[0]),
      Delete: () => chosen.length && this.callbacks.action('trash', chosen[0]),
      Backspace: () => this.callbacks.action('up'),
      Escape: () => this.clear(),
      Home: () => this.walk(-Infinity, event), End: () => this.walk(Infinity, event),
      ArrowLeft: () => this.walk(-1, event), ArrowRight: () => this.walk(1, event),
      ArrowUp: () => this.walk(-this.columns(), event), ArrowDown: () => this.walk(this.columns(), event),
    };
    const commands = {
      a: () => this.callbacks.action('choose-all'),
      c: () => chosen.length && this.callbacks.action('copy', chosen[0]),
      x: () => chosen.length && this.callbacks.action('cut', chosen[0]),
      v: () => this.callbacks.action('paste'),
    };
    const found = command ? commands[key] : run[key];
    if (!found || event.altKey) return;
    if (key === 'Enter' && event.target.closest('.file-menu, [data-file-action]')) return;
    event.preventDefault();
    found();
  }

  // How many files stand beside each other: 1 in a list.
  columns() {
    const nodes = [...this.area.querySelectorAll('[data-index]')];
    const next = nodes.findIndex(node => node.offsetTop !== nodes[0].offsetTop);
    return next < 0 ? nodes.length || 1 : next;
  }

  walk(by, event) {
    if (!this.entries.length) return;
    const last = this.entries.length - 1;
    const from = this.anchor === null ? (by > 0 ? -1 : 0) : this.focus ?? this.anchor;
    const step = this.anchor === null ? Math.sign(by) : by;
    const to = Math.max(0, Math.min(last, from + step));
    this.choose(to, {shiftKey: event.shiftKey});
    const node = this.area.querySelector(`[data-index="${to}"]`);
    node?.scrollIntoView({block: 'nearest'});
    node?.querySelector('.file-open').focus({preventScroll: true});
  }

  choose(index, {shiftKey = false, ctrlKey = false, metaKey = false} = {}) {
    if (shiftKey && this.anchor !== null) {
      const [start, end] = [Math.min(index, this.anchor), Math.max(index, this.anchor)];
      if (!ctrlKey && !metaKey) this.selected.clear();
      this.entries.slice(start, end + 1).forEach(entry => this.selected.add(keyOf(entry)));
      this.focus = index;
      this.changed();
    } else if (ctrlKey || metaKey) this.toggle(index);
    else this.only(index);
  }

  toggle(index) {
    const key = keyOf(this.entries[index]);
    if (!this.selected.delete(key)) this.selected.add(key);
    this.anchor = this.focus = index;
    this.changed();
  }

  only(index) {
    this.selected = new Set([keyOf(this.entries[index])]);
    this.anchor = this.focus = index;
    this.changed();
  }

  // From here on a tap ticks, as after a long press.
  pick(entry) { this.choosing = true; if (entry) this.selected.add(keyOf(entry)); this.area.classList.toggle('choosing', true); this.changed(true); }

  all(most, choosing) { this.choosing = choosing; this.selected = new Set(this.entries.slice(0, most).map(keyOf)); this.changed(); }

  // Which file the panel with details is about.
  show(entry) { this.only(this.entries.indexOf(entry)); }

  none() { this.selected.clear(); this.anchor = this.focus = null; this.changed(this.choosing); }

  forget() { this.selected.clear(); this.choosing = false; this.anchor = this.focus = null; }

  clear() { this.selected.clear(); this.anchor = this.focus = null; this.changed(); }

  chosen() { return this.entries.filter(entry => this.selected.has(keyOf(entry))); }

  changed(begun = false) {
    if (!this.selected.size && !begun) this.choosing = false;
    this.area.classList.toggle('choosing', this.choosing);
    this.area.querySelectorAll('[data-index]').forEach(node => {
      const on = this.selected.has(node.dataset.key);
      node.classList.toggle('selected', on);
      node.querySelector('.file-open').setAttribute('aria-pressed', String(on));
    });
    this.callbacks.selection(this.chosen());
  }

  // `options`: view, thumbnails, where (show the folder of each file), rootLabel(id)
  render(entries, options = {}) {
    this.release();  // a finger that is down is on what was there, not on what comes
    Object.assign(this, {entries, options: {...this.options, ...options}});
    this.view = this.options.view;
    const present = new Set(entries.map(keyOf));
    this.selected = new Set([...this.selected].filter(key => present.has(key)));
    if (this.anchor !== null && this.anchor >= entries.length) this.anchor = this.focus = null;
    // `groups`: [{title, count, more()}] one after another; without them everything is one group without a heading.
    const groups = this.options.groups || [{count: entries.length}];
    let index = 0;
    this.area.replaceChildren(...groups.filter(group => group.count).flatMap(({title, count, more}) => {
      const container = this.view === 'list' ? this.list() : element('div', `file-grid ${this.view === 'gallery' ? 'gallery-grid' : ''}`);
      for (const end = index + count; index < end; index += 1) container.append(this.view === 'list' ? this.row(entries[index], index) : this.card(entries[index], index));
      if (!title) return [container];
      const head = element('div', 'group-head');
      head.append(element('h2', '', title));
      if (more) { const button = element('button', 'button button-quiet', more.label); button.addEventListener('click', more.run); head.append(button); }
      return [head, container];
    }));
    this.changed(this.choosing);  // more of the folder came in: still choosing, also with nothing ticked yet
  }

  node(tag, className, entry, index) {
    const node = element(tag, `${className} ${fileTypeClass(entry)}`);
    node.dataset.index = index;
    node.dataset.key = keyOf(entry);
    node.setAttribute('role', 'listitem');
    node.draggable = !entry.trash && !entry.shared && !entry.traceless;
    return node;
  }

  card(entry, index) {
    const card = this.node('article', 'file-card', entry, index);
    const open = element('button', 'file-open file-card-button');
    open.setAttribute('aria-label', this.label(entry));
    const visual = element('div', 'file-visual');
    visual.append(this.picture(entry));
    if (entry.extension) visual.append(element('span', 'file-extension', entry.extension.slice(1)));
    const copy = element('div', 'file-card-copy');
    copy.append(this.name(entry), element('span', 'file-meta', this.facts(entry)));
    if (entry.shared) copy.append(element('span', 'file-where', this.used(entry)));
    if (this.options.where) copy.append(element('span', 'file-where', this.where(entry)));
    if (entry.snippet) copy.append(this.snippet(entry, 'file-snippet'));
    if (entry.by === 'meaning') copy.append(this.reason(entry));
    open.append(visual, copy);
    card.append(open, ...this.marks(entry));
    return card;
  }

  row(entry, index) {
    const row = this.node('article', 'file-row', entry, index);
    const open = element('button', 'file-open file-row-name');
    open.setAttribute('aria-label', this.label(entry));
    const labels = element('span', 'file-row-labels');
    labels.append(this.name(entry));
    if (entry.shared) labels.append(element('span', 'file-where', this.used(entry)));
    if (this.options.where) labels.append(element('span', 'file-where', this.where(entry)));
    if (entry.snippet) labels.append(this.snippet(entry, 'list-snippet'));
    if (entry.by === 'meaning') labels.append(this.reason(entry));
    const visual = element('span', 'file-row-visual');
    visual.append(this.picture(entry));
    open.append(visual, labels);
    row.append(open, element('span', 'file-row-size', entry.kind === 'folder' ? '—' : formatSize(entry.size)),
      element('span', 'file-row-date', formatDate(entry.deleted || (entry.shared && entry.expires) || entry.modified)), ...this.marks(entry));
    return row;
  }

  list() {
    const list = element('div', `file-list ${this.entries[0]?.trash ? 'trash-list' : ''}`);
    const header = element('div', 'list-header');
    [['name', t('Name')], ['size', t('Size')], ['modified', this.entries[0]?.trash ? t('Thrown away') : this.entries[0]?.shared ? t('Works until') : t('Changed')]].forEach(([sort, label]) => {
      const button = element('button', '', label);
      button.addEventListener('click', () => this.callbacks.sort(sort));
      header.append(button);
    });
    list.append(header);
    return list;
  }

  // A folder that is not read says so, for the one who decides that.
  name(entry) {
    const name = element('span', 'file-name', entry.name);
    if (entry.reads === 'names' || entry.reads === 'none') {
      const badge = element('span', 'reading-badge');
      badge.title = entry.reads === 'names' ? t('Loci reads only the names here') : t('Loci does not read this');
      badge.append(icon(entry.reads === 'names' ? 'tag' : 'eye-off'));
      name.append(badge);
    }
    return name;
  }

  label(entry) { return `${entry.kind === 'folder' ? t('Folder') : t('File')} ${entry.name}${entry.favorite ? t(', favourite') : ''}`; }

  facts(entry) {
    if (entry.deleted) return t`Thrown away ${formatDate(entry.deleted)}`;
    if (entry.shared) return t`Works until ${formatDate(entry.expires)}`;
    return entry.kind === 'folder' ? t('Folder') : `${formatSize(entry.size)} · ${formatDate(entry.modified)}`;
  }

  // Of a share link: how often it was used, and whether it asks for a password.
  used(entry) {
    const times = entry.max_downloads ? t`${entry.downloads} of ${entry.max_downloads} downloads` : plural(entry.downloads, t('download'), t('downloads'));
    return entry.password ? `${times} · ${t('with a password')}` : times;
  }

  where(entry) {
    const folders = (entry.original_path || entry.path).split('/').slice(0, -1);
    return [this.options.rootLabel(entry.root), ...folders].join(' › ');
  }

  picture(entry) {
    const symbol = () => icon(fileIcon(entry));
    if (entry.preview !== 'image' || entry.trash || entry.traceless) return symbol();  // of a traceless place no picture is made or kept
    const image = element('img');
    image.alt = '';
    image.decoding = 'async';
    image.draggable = false;
    image.addEventListener('gone', () => image.replaceWith(symbol()), {once: true});
    askPicture(image, this.options.thumbnails ? api.thumbnailUrl(entry, {list: 'small', gallery: 'gallery'}[this.view] || 'card') : api.previewUrl(entry));
    return image;
  }

  // Why it is here, when the words themselves are not in it.
  reason(entry) { return element('span', 'by-meaning', [entry.sure ? t('by meaning') : t('by meaning, perhaps'), entry.copies > 1 ? t`in ${entry.copies} places` : ''].filter(Boolean).join(' · ')); }

  snippet(entry, className) {
    const line = element('span', className);
    entry.snippet.forEach(([text, match]) => line.append(element(match ? 'mark' : 'span', '', text)));
    return line;
  }

  marks(entry) {
    if (entry.trash) {
      const actions = element('div', 'trash-actions');
      [['restore', t('Put back'), 'button'], ['delete-trash', t('Erase'), 'button button-quiet']].forEach(([action, label, className]) => {
        const button = element('button', className, label);
        button.dataset.fileAction = action;
        button.setAttribute('aria-label', `${label} ${entry.name}`);
        actions.append(button);
      });
      return [actions];
    }
    const check = element('span', 'file-check');
    check.append(icon('check'));
    const menu = element('button', 'icon-button file-menu');
    menu.setAttribute('aria-label', t`Menu for ${entry.name}`);
    menu.setAttribute('aria-haspopup', 'menu');
    menu.append(icon('more'));
    if (!entry.favorite) return [check, menu];
    const star = element('span', 'file-favorite');
    star.append(icon('star'));
    return [check, star, menu];
  }
}
