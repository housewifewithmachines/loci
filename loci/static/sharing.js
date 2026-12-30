// Share links and versions: the two dialogs about one file.

import {api} from './api.js';
import {formatDate, formatSize} from './files.js';
import {LOCALE, t} from './i18n.js';
import {confirmAction, copyText, element, failed, toast, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);

export class ShareDialog {
  constructor() {
    $('#share-form').addEventListener('submit', event => {
      event.preventDefault();
      if (event.submitter?.value === 'cancel') $('#share-dialog').close(); else this.make();
    });
    $('#share-copy').addEventListener('click', () => copyText($('#share-url'), t('Link copied')));
  }

  open(entry) {
    this.entry = entry;
    $('#share-form').reset();
    $('#share-name').textContent = entry.name;
    $('#share-result').hidden = true;
    $('#share-submit').hidden = false;
    showDialog($('#share-dialog'));
  }

  async make() {
    const limit = $('#share-limit').value;
    try {
      const share = await api.post('shares', {
        root: this.entry.root, path: this.entry.path, hours: Number($('#share-hours').value),
        max_downloads: limit ? Number(limit) : null, password: $('#share-password').value || null,
      });
      $('#share-url').value = `${location.origin}/s/${share.token}`;
      $('#share-result').hidden = false;
      $('#share-submit').hidden = true;
      $('#share-copy').focus();
    } catch (error) { failed(error); }
  }
}

export class VersionsDialog {
  // `editor` holds the document the versions belong to; `reopen` loads it again after a restore.
  constructor(editor, reopen) { Object.assign(this, {editor, reopen}); }

  async open(data) {
    $('#versions-name').textContent = data.name;
    $('#versions-list').replaceChildren();
    showDialog($('#versions-dialog'));
    try {
      const {entries} = await api.get('versions', {root: data.root, path: data.path});
      $('#versions-list').replaceChildren(...entries.map(version => this.row(data, version)));
      if (!entries.length) $('#versions-list').append(element('p', 'form-note', t('As soon as you save something, Loci keeps the version before it here. The last twenty stay, and further back the first of every hour and every day.')));
    } catch (error) { failed(error); }
  }

  row(data, version) {
    const row = element('div', 'version-row');
    const labels = element('span');
    labels.append(element('strong', '', new Date(version.created * 1000).toLocaleString(LOCALE, {day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit'})), element('small', '', formatSize(version.size)));
    const look = element('a', 'button button-quiet', t('Download'));
    look.href = api.versionUrl(data.ref, version.id);
    look.download = `${formatDate(version.created)} ${data.name}`;
    const restore = element('button', 'button', t('Put back'));
    restore.addEventListener('click', () => this.restore(data, version));
    row.append(labels, look, restore);
    return row;
  }

  async restore(data, version) {
    if (this.editor.dirty || this.editor.saving) { toast(t('Your last changes are still being saved. Try again in a moment.'), {error: true}); return; }
    if (!await confirmAction(t('Put this version back?'), t('What is there now is first kept as a version itself.'), t('Put back'))) return;
    try {
      await api.post('versions/restore', {root: data.root, path: data.path, id: version.id, expected_hash: this.editor.hash});
      $('#versions-dialog').close();
      await this.reopen(data);
      toast(t('The version is back'));
    } catch (error) { failed(error); }
  }
}
