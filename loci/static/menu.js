// The menu of one file or of a selection: a list beside the pointer on a desk, a small card with tiles on a phone.

import {canPdf} from './export.js';
import {t} from './i18n.js';
import {icon} from './icons.js';
import {canEditPhoto} from './photo.js';
import {element, plural} from './ui.js';

const menu = document.querySelector('#context-menu');
let opener = null;
// On a phone these are tiles, in this order and with a short word; `open` is left out, because a tap already does that.
const TILES = {preview: t('Look'), download: t('Download'), favorite: t('Star'), share: t('Share'), rename: t('Rename'), copy: t('Copy'), cut: t('Pick up'), move: t('Move')};

function choices(entry, count, {writable, sharing, where, alike, reads}) {
  // A place that leaves no trace (traceless in the configuration) can only be looked at.
  if (entry.traceless) return count > 1 ? [] : [['open', entry.kind === 'file' ? 'file-text' : 'folder', t('Open')], entry.kind === 'file' && ['preview', 'eye', t('Quick Look')], entry.kind === 'file' && ['download', 'download', t('Download')]];
  if (entry.trash) return [['restore', 'undo', t('Put back')], null, ['delete-trash', 'trash', t('Erase for good')]];
  if (count > 1) return [['download', 'download', t('Download as one ZIP')], null, ['copy', 'copy', t('Copy')], writable && ['cut', 'hand', t('Pick up')], writable && ['move', 'folder', t('Move to…')], null, writable && ['trash', 'trash', t('To the trash')]];
  const file = entry.kind === 'file';
  // Among the share links it is about the link; what you do with the file itself is one step away, in its folder.
  if (entry.shared) return [['preview', 'eye', t('Quick Look')], ['reveal', 'folder', t('Show in folder')], sharing && ['share', 'share', t('Make another link…')], null, ['revoke', 'close', t('Revoke the link')]];
  return [
    ['open', file ? 'file-text' : 'folder', t('Open')],
    file && ['preview', 'eye', t('Quick Look')],
    where && ['reveal', 'folder', t('Show in folder')],
    ['download', 'download', file ? t('Download') : t('Download as ZIP')],
    reads && ['reading', {all: 'eye', names: 'tag', none: 'eye-off'}[reads], t('What Loci reads here…')],
    alike && ['alike', 'image', t('More like this')],
    canPdf(entry) && ['pdf', 'file-text', t('Download as PDF')],
    null,
    ['favorite', 'star', entry.favorite ? t('Take the star away') : t('Give a star')],
    file && sharing && ['share', 'share', t('Share…')],
    writable && canEditPhoto(entry) && ['photo', 'crop', t('Edit photo')],
    null,
    writable && ['rename', 'edit', t('Rename')],
    ['copy', 'copy', t('Copy')],
    writable && ['cut', 'hand', t('Pick up')],
    writable && ['move', 'folder', t('Move to…')],
    null,
    writable && ['trash', 'trash', t('To the trash')],
  ];
}

export function closeMenu() {
  if (menu.hidden) return;
  menu.hidden = true;
  if (menu.contains(document.activeElement)) opener?.focus();
}

export function openMenu(entry, count, event, options, run) {
  opener = event.target.closest('button') || document.activeElement;
  const all = choices(entry, count, options).filter(item => item !== false && item !== undefined);
  if (!all.some(Boolean)) return;  // nothing to offer (several things in a traceless place)
  const button = ([action, symbol, label], className) => {
    const node = element('button', className);
    node.setAttribute('role', 'menuitem');
    if (className === 'menu-tile') node.setAttribute('aria-label', label);
    node.append(icon(symbol), element('span', '', className === 'menu-tile' ? TILES[action] : label));
    if (action === 'favorite' && entry.favorite) node.classList.add('on');
    node.addEventListener('click', () => { closeMenu(); run(action); });
    return node;
  };
  const className = ([action]) => (['trash', 'delete-trash', 'revoke'].includes(action) ? 'danger' : '');
  const parts = [element('p', 'menu-title', count > 1 ? plural(count, t('item'), t('items')) : entry.name)];
  if (matchMedia('(max-width: 720px)').matches) {
    const tiles = element('div', 'menu-tiles');
    Object.keys(TILES).forEach(name => { const found = all.find(item => item?.[0] === name); if (found) tiles.append(button(found, 'menu-tile')); });
    const rest = all.filter(item => item && item[0] !== 'open' && !TILES[item[0]]);
    if (!tiles.children.length && !rest.length) return;  // on a phone `open` is the tap itself: nothing else to offer
    parts.push(tiles, ...rest.map(item => button(item, className(item))));
  } else {
    const lines = all.map(item => (item ? button(item, className(item)) : element('hr')));
    parts.push(...lines.filter((node, index) => node.tagName !== 'HR' || (index && index < lines.length - 1 && lines[index - 1].tagName !== 'HR')));
  }
  menu.replaceChildren(...parts);
  menu.hidden = false;
  const box = menu.getBoundingClientRect();
  const anchor = event.clientX || event.clientY ? {x: event.clientX, y: event.clientY} : opener.getBoundingClientRect();
  menu.style.left = `${Math.max(8, Math.min(anchor.x, innerWidth - box.width - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(anchor.y, innerHeight - box.height - 8))}px`;
  menu.querySelector('button').focus({preventScroll: true});
}

// One line is lit, whichever way one got there.
menu.addEventListener('pointerover', event => event.target.closest('button')?.focus({preventScroll: true}));
document.addEventListener('pointerdown', event => { if (!menu.contains(event.target)) closeMenu(); });
window.addEventListener('resize', closeMenu);
menu.addEventListener('keydown', event => {
  const buttons = [...menu.querySelectorAll('button')], at = buttons.indexOf(document.activeElement);
  const to = {ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: buttons.length - 1}[event.key];
  if (to !== undefined) { event.preventDefault(); buttons[(to + buttons.length) % buttons.length].focus(); }
  if (event.key === 'Escape' || event.key === 'Tab') { event.preventDefault(); event.stopPropagation(); closeMenu(); }
});
