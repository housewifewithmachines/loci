// What reads my files? The answer from the server itself, with the two buttons that go with it.

import {api} from './api.js';
import {formatDate, formatSize} from './files.js';
import {LOCALE, t} from './i18n.js';
import {icon} from './icons.js';
import {confirmAction, element, failed, plural, toast} from './ui.js';

const $ = selector => document.querySelector(selector);
const STATES = {
  waiting: t('waiting for the first round'), building: t('being built'), refreshing: t('being updated'), ready: t('up to date'), limited: t('too large, not everything is in it'),
  error: t('does not work now'), off: t('off'),
};
const WHERE = {machine: t('on this machine'), network: t('in your own network'), external: t('outside your own network')};
const FEATURES = {
  files: [t('Files')], search: [t('Search')], editor: [t('Writing')], sharing: [t('Sharing')], thumbnails: [t('Thumbnails'), t('photos load more slowly')], 'pdf-text': [t('Search inside PDF'), t('by name only')],
  'pdf-print': [t('Beautiful PDF'), t('no PDF button')], agents: [t('Agents with a log'), t('agents cannot come in')], meaning: [t('Search by meaning')],
};

export class Privacy {
  // `choose` opens the tree in which the owner decides what is read.
  constructor(choose) {
    this.choose = choose;
    $('#index-rebuild').addEventListener('click', () => this.control('rebuild', t('The index is being built again')));
    $('#index-clear').addEventListener('click', async () => {
      if (await confirmAction(t('Erase the search index?'), t('Everything Loci remembered from your files goes, and search is off until you build it again. Your files themselves stay untouched.'), t('Erase the index'))) {
        this.control('clear', t('The index is erased'));
      }
    });
  }

  async load() { try { this.show(await api.get('index')); } catch (error) { failed(error); } }

  async control(action, message) {
    try { this.show(await api.post('index', {action})); toast(message); } catch (error) { failed(error); }
  }

  show(overview) {
    $('#feature-list').replaceChildren(...this.features.map(feature => {
      const row = element('div', 'feature-row');
      const [title, off] = FEATURES[feature.id];
      // Installed is not the same as in use: a model has to be connected, and agents need their log.
      const waiting = {meaning: !overview.model, agents: !this.agents}[feature.id];
      row.append(element('span', '', title), element('span', 'privacy-state', feature.ready ? (waiting ? t('not set up') : t('on')) : feature.built ? t`off: ${off}` : t('still to come')));
      return row;
    }));
    $('#privacy-summary').textContent = overview.paused
      ? t('The index is off. Loci reads your files only when you open them.')
      : overview.model
        ? t`The index is on this device (${formatSize(overview.bytes)}). ${overview.model.label} reads along to search by meaning; it runs ${WHERE[overview.model.where]}.`
        : t`The index is on this device (${formatSize(overview.bytes)}) and goes nowhere. No language model is looking.`;
    // Said as it is: a closed folder is not read for search or by a model, but Loci does compare its files, to know a copy.
    $('#privacy-closed-note').textContent = t('A folder you close is not read for search or by a model. Loci does look at the sizes of its files, and opens one only to recognise a copy of it somewhere else, so that a copy of something closed stays closed too. Nothing of it leaves this device.');
    // In full what is read; of the rest only what it is called. The folders themselves are in the tree of choices.
    const read = overview.roots.filter(root => root.level === 'all'), short = [['names', t('Name only')], ['none', t('Not')]];
    $('#privacy-roots').replaceChildren(...read.map(root => this.root(root)), ...short.flatMap(([level, label]) => {
      const some = overview.roots.filter(root => root.level === level);
      if (!some.length) return [];
      const row = element('div', 'privacy-root');
      row.append(element('strong', '', label), element('small', '', some.map(root => root.label).join(', ')));
      return [row];
    }));
    $('#index-clear').disabled = overview.paused;
    $('#index-rebuild').textContent = overview.paused ? t('Switch the index on') : t('Build again');
  }
  root(root) {
    const row = element('div', 'privacy-root'), closed = root.excluded.length;
    row.append(element('strong', '', root.label), element('span', 'privacy-state', root.state === 'ready' && root.finished ? t`up to date, ${formatDate(root.finished)}` : STATES[root.state]));
    const facts = [plural(root.items, t('item'), t('items')), t`the text of ${root.text.toLocaleString(LOCALE)} of them too`];
    if (root.skipped + root.failed) facts.push(t`${root.skipped + root.failed} passed over`);
    const line = element('small', '', facts.join(' · '));
    if (root.skipped + root.failed) line.title = t`${root.skipped} too large, ${root.failed} not readable`;
    row.append(line);
    if (closed) {
      const button = element('button', 'privacy-closed', plural(closed, t('folder in it is not read'), t('folders in it are not read')));
      button.type = 'button';
      button.append(icon('chevron'));
      button.addEventListener('click', () => this.choose({root: root.id, path: '', name: root.label}));
      row.append(button);
    }
    return row;
  }
}
