// The overview: every storage place as a card. One click goes in.

import {t} from './i18n.js';
import {icon} from './icons.js';
import {element} from './ui.js';

export function placeCards(places, go) {
  const grid = element('div', 'file-grid place-grid');
  grid.append(...places.map(root => {
    const card = element('article', 'file-card type-folder'), open = element('button', 'file-open file-card-button'), visual = element('div', 'file-visual'), copy = element('div', 'file-card-copy');
    card.setAttribute('role', 'listitem');
    card.dataset.overview = root.id;
    visual.append(icon('folder'));
    copy.append(element('span', 'file-name', root.label), element('span', 'file-meta', root.writable ? t('Folder') : t('Read-only')));
    open.append(visual, copy);
    open.addEventListener('click', () => go(root));
    card.append(open);
    return card;
  }));
  return grid;
}
