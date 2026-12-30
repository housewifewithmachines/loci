// The panel with the details of one file.

import {api} from './api.js';
import {formatDate, formatSize} from './files.js';
import {t} from './i18n.js';
import {fileIcon, icon} from './icons.js';
import {element, plural} from './ui.js';

const $ = selector => document.querySelector(selector);

export function showDetails(entries, {thumbnails, root, run}) {
  const [entry] = entries;
  $('#inspector-empty').hidden = entries.length > 0;
  $('#inspector-content').hidden = !entries.length;
  if (!entry) return;
  if (entries.length > 1) {
    const size = entries.reduce((sum, item) => sum + (item.size || 0), 0);
    $('#inspector-content').replaceChildren(element('h2', 'inspector-title', plural(entries.length, t('item'), t('items'))), element('p', 'inspector-kind', size ? t`Together ${formatSize(size)}` : ''));
    return;
  }
  const visual = element('div', 'inspector-preview');
  if (entry.preview === 'image' && !entry.trash) {
    const image = element('img');
    image.alt = '';
    image.addEventListener('error', () => image.replaceWith(icon(fileIcon(entry))), {once: true});
    image.src = thumbnails ? api.thumbnailUrl(entry, 'card') : api.previewUrl(entry);
    visual.append(image);
  } else visual.append(icon(fileIcon(entry)));
  const actions = element('div', 'inspector-actions');
  const choices = entry.trash ? [['restore', t('Put back')], ['delete-trash', t('Erase for good')]]
    : [['open', t('Open')], ['download', t('Download')], ['favorite', entry.favorite ? t('Take the star away') : t('Give a star')], entry.writable && ['rename', t('Rename')]];
  choices.filter(Boolean).forEach(([action, label]) => {
    const button = element('button', 'button', label);
    button.addEventListener('click', () => run(action, entry));
    actions.append(button);
  });
  const details = element('dl', 'detail-list');
  const folder = (entry.original_path || entry.path).split('/').slice(0, -1);
  [[t('Kind'), entry.kind === 'folder' ? t('Folder') : (entry.extension || '').slice(1).toUpperCase() || t('File')], [t('Size'), entry.kind === 'folder' ? null : formatSize(entry.size)],
    [t('Changed'), entry.modified && formatDate(entry.modified)], [t('Place'), [root?.label || entry.root, ...folder].join(' › ')],
    [t('Access'), entry.writable ? t('Read and write') : t('Read-only')]].filter(([, value]) => value).forEach(([term, value]) => {
    const row = element('div');
    row.append(element('dt', '', term), element('dd', '', value));
    details.append(row);
  });
  $('#inspector-content').replaceChildren(visual, element('h2', 'inspector-title', entry.name), actions, details);
}
