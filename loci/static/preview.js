// Quick Look: see a file without opening an editor, and walk on to the next one.

import {api} from './api.js';
import {ChatView} from './chat.js';
import {renderDocument} from './editor.js';
import {canPdf} from './export.js';
import {t} from './i18n.js';
import {icon, fileIcon} from './icons.js';
import {canEditPhoto} from './photo.js';
import {showTables} from './tables.js';
import {element, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);
const TEXT_BYTES = 256 * 1024;

export class Preview {
  // `neighbours` gives the list that is on the screen; `thumbnails` tells whether the server can make small pictures.
  constructor({onEdit, onPhoto, onPdf, neighbours}) {
    Object.assign(this, {onEdit, onPhoto, neighbours, thumbnails: false, entry: null});
    this.dialog = $('#quicklook-dialog');
    this.content = $('#quicklook-content');
    $('#quicklook-edit').addEventListener('click', () => { const entry = this.entry; this.dialog.close(); if (entry.editable) this.onEdit(entry); else this.onPhoto(entry); });
    $('#quicklook-pdf').addEventListener('click', () => onPdf(this.entry, this.chat));
    $('#quicklook-previous').addEventListener('click', () => this.step(-1));
    $('#quicklook-next').addEventListener('click', () => this.step(1));
    this.dialog.addEventListener('close', () => this.content.replaceChildren());
    this.dialog.addEventListener('keydown', event => {
      if (event.target.matches('audio, video, input')) return;
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') { event.preventDefault(); this.step(event.key === 'ArrowLeft' ? -1 : 1); }
      if (event.key === ' ' && !event.target.closest('button, a, summary')) { event.preventDefault(); this.dialog.close(); }
    });
    let from = null;
    this.content.addEventListener('pointerdown', event => { from = event.pointerType === 'touch' ? {x: event.clientX, y: event.clientY} : null; });
    this.content.addEventListener('pointerup', event => {
      if (!from) return;
      const across = event.clientX - from.x, down = event.clientY - from.y;
      from = null;
      if (Math.abs(across) > 60 && Math.abs(across) > 2 * Math.abs(down)) this.step(across > 0 ? -1 : 1);
    });
  }

  open(entry) {
    this.entry = entry;
    this.chat = null;
    const around = this.files();
    const place = around.findIndex(item => item.root === entry.root && item.path === entry.path);
    $('#quicklook-name').textContent = entry.name;
    $('#quicklook-place').textContent = around.length > 1 && place >= 0 ? t`${place + 1} of ${around.length}` : '';
    $('#quicklook-previous').disabled = place <= 0;
    $('#quicklook-next').disabled = place < 0 || place >= around.length - 1;
    $('#quicklook-edit').hidden = !entry.editable && !canEditPhoto(entry);
    $('#quicklook-pdf').hidden = !canPdf(entry) || entry.preview === 'image';
    $('#quicklook-download').href = api.downloadUrl(entry);
    $('#quicklook-download').download = entry.name;
    this.content.replaceChildren();
    if (!this.dialog.open) showDialog(this.dialog);
    this.show(entry).catch(error => { if (this.entry === entry) this.content.replaceChildren(element('p', '', t`The preview did not work: ${error.message}`)); });
  }

  files() { return this.neighbours().filter(entry => entry.kind === 'file'); }

  step(by) {
    const around = this.files();
    const place = around.findIndex(item => item.root === this.entry.root && item.path === this.entry.path);
    const next = place < 0 ? null : around[place + by];
    if (next) this.open(next);
  }

  async show(entry) {
    if (['.md', '.markdown', '.docx', '.odt'].includes(entry.extension)) { await this.page(entry); return; }
    if (['.json', '.jsonl'].includes(entry.extension) && await this.chats(entry)) return;
    if (entry.preview === 'text') { await this.text(entry); return; }
    if (entry.preview === 'image') { this.image(entry); return; }
    if (entry.preview === 'pdf' && navigator.pdfViewerEnabled) {
      const frame = element('iframe');
      frame.src = api.previewUrl(entry);
      frame.title = entry.name;
      this.content.append(frame);
      return;
    }
    if (entry.preview === 'audio' || entry.preview === 'video') {
      const media = element(entry.preview);
      media.src = api.previewUrl(entry);
      media.controls = true;
      media.addEventListener('error', () => { if (this.entry === entry) { this.content.replaceChildren(); this.card(entry); } }, {once: true});
      this.content.append(media);
      return;
    }
    this.card(entry);
  }

  // The PDF button prints the conversation that is open; a list of them is not a document.
  chats(entry) {
    const view = new ChatView(this.content, entry, () => this.entry === entry && this.dialog.open, chat => {
      this.chat = chat;
      $('#quicklook-edit').hidden = true; // nobody edits a conversation that was had
      $('#quicklook-pdf').hidden = !chat || !canPdf({...entry, extension: '.md'});
    });
    return view.open();
  }

  // First the picture that is already here, then a sharp one that fits the screen.
  image(entry) {
    const picture = element('img');
    picture.alt = entry.name;
    const sharp = () => { picture.src = this.thumbnails ? api.thumbnailUrl(entry, 'page') : api.previewUrl(entry); };
    // Longer than any screen: then it is as wide as the screen and one scrolls through it, instead of a thread one cannot read.
    picture.addEventListener('load', () => picture.classList.toggle('long', picture.naturalHeight > 2.6 * picture.naturalWidth));
    let fallback = false;
    picture.addEventListener('error', () => {
      if (fallback) { if (this.entry === entry) { this.content.replaceChildren(); this.card(entry); } return; }
      fallback = true;
      picture.src = api.previewUrl(entry);
    });
    sharp();
    this.content.append(picture);
  }

  async page(entry) {
    const data = await api.get('document', {root: entry.root, path: entry.path});
    if (this.entry !== entry) return;
    const page = element('article', 'document-page quicklook-page');
    page.dataset.format = data.format;
    page.append(renderDocument(data.document));
    showTables(page);
    this.content.append(page);
  }

  async text(entry) {
    const response = await fetch(api.previewUrl(entry), {headers: {Range: `bytes=0-${TEXT_BYTES - 1}`}});
    if (!response.ok) throw new Error(t('the file could not be read'));
    const text = await response.text();
    if (this.entry !== entry) return;
    const whole = Number((response.headers.get('Content-Range') || '').split('/')[1] || 0) <= TEXT_BYTES;
    this.content.append(element('pre', 'quicklook-text', text || t('This file is empty.')));
    if (!whole) this.content.lastChild.append(element('span', 'quicklook-more', t('\n\n… This is the beginning. Download the file for the rest.')));
  }

  card(entry) {
    const card = element('div', 'quicklook-document');
    card.append(icon(fileIcon(entry)), element('h2', '', entry.name));
    card.append(element('p', '', t('The browser cannot show this kind of file.')));
    const button = element('a', 'button button-primary', t('Download'));
    button.href = api.downloadUrl(entry);
    button.download = entry.name;
    card.append(button);
    this.content.append(card);
  }
}
