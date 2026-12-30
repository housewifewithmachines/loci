// A conversation from an export, shown as the conversation it was. A file with many of them starts with a list.

import {api} from './api.js';
import {renderDocument} from './editor.js';
import {LOCALE, t} from './i18n.js';
import {icon} from './icons.js';
import {showTables} from './tables.js';
import {element, failed, plural} from './ui.js';

const day = at => new Date(at * 1000).toLocaleDateString(LOCALE, {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
const hour = at => new Date(at * 1000).toLocaleTimeString(LOCALE, {hour: '2-digit', minute: '2-digit'});

export class ChatView {
  // Puts itself in `host`; `current` tells whether the person is still looking at this file.
  // `shown` hears which conversation is open, or null for the list.
  constructor(host, entry, current, shown) { Object.assign(this, {host, entry, current, shown}); }

  // False when there is no conversation in the file: then it is shown as text.
  async open() {
    let found;
    try { found = await this.ask({}); } catch (error) { if (error.code === 'no_chat') return false; throw error; }
    if (!this.current()) return true;
    this.all = found.conversations;
    if (this.all.length === 1) await this.show(0); else this.list();
    return true;
  }

  ask(more) { return api.get('chat', {root: this.entry.root, path: this.entry.path, ...more}); }

  list() {
    const page = element('div', 'chat-list'), head = element('header'), find = element('input'), rows = element('div');
    const makers = [...new Set(this.all.map(item => item.maker).filter(Boolean))];
    head.append(element('h2', '', makers.join(', ') || t('Conversations')), element('p', '', plural(this.all.length, t('conversation'), t('conversations'))));
    find.type = 'search';
    find.placeholder = t('Search in the titles');
    find.setAttribute('aria-label', find.placeholder);
    const fill = () => {
      const words = find.value.trim().toLowerCase();
      let year = null;
      rows.replaceChildren();
      this.all.forEach((item, number) => {
        if (words && !item.title.toLowerCase().includes(words)) return;
        const started = item.at ? new Date(item.at * 1000) : null;
        if (started && started.getFullYear() !== year) { year = started.getFullYear(); rows.append(element('h3', '', String(year))); }
        const row = element('button', 'chat-row');
        row.append(element('strong', '', item.title || t('Without a title')), element('small', '', [started?.toLocaleDateString(LOCALE, {day: 'numeric', month: 'long'}), plural(item.count, t('message'), t('messages'))].filter(Boolean).join(' · ')));
        row.addEventListener('click', () => this.show(number).catch(failed));
        rows.append(row);
      });
      if (!rows.children.length) rows.append(element('p', 'form-note', t('There is nothing to be found here.')));
    };
    find.addEventListener('input', fill);
    fill();
    page.append(head, find, rows);
    this.host.replaceChildren(page);
    this.shown(null);
    if (this.scrolled) this.host.scrollTop = this.scrolled;
  }

  async show(number) {
    const found = await this.ask({number, offset: 0});
    if (!this.current()) return;
    this.scrolled = this.all.length > 1 ? this.host.scrollTop : 0;
    Object.assign(this, {day: '', speaker: null, model: null});
    const page = element('article', 'chat'), head = element('header');
    if (this.all.length > 1) {
      const back = element('button', 'button button-quiet');
      back.append(icon('back'), element('span', '', t('All conversations')));
      back.addEventListener('click', () => this.list());
      page.append(back);
    }
    head.append(element('h2', '', found.title || t('Without a title')));
    head.append(element('p', '', [found.maker, plural(found.count, t('message'), t('messages')), found.branches ? t('the last version of every question') : ''].filter(Boolean).join(' · ')));
    page.append(head);
    this.add(page, found);
    this.host.replaceChildren(page);
    this.shown({number, title: found.title || this.entry.name});
    this.host.scrollTop = 0;
  }

  add(page, found) {
    page.append(...found.messages.flatMap(message => this.message(message, found.maker)));
    if (!found.more) return;
    const more = element('button', 'button chat-more', t('Show more'));
    more.addEventListener('click', async () => {
      more.disabled = true;
      try { const next = await this.ask({number: found.number, offset: found.offset + found.messages.length}); more.remove(); this.add(page, next); } catch (error) { more.disabled = false; failed(error); }
    });
    page.append(more);
  }

  message(message, maker) {
    const nodes = [], row = element('section', `chat-message ${message.who}`), today = message.at ? day(message.at) : '';
    if (today && today !== this.day) { this.day = today; this.speaker = null; nodes.push(element('p', 'chat-day', today)); }
    // Whoever answers always has the same name; the model is told beside it when it is another one than before.
    const other = message.model && message.model !== this.model;
    if (message.who !== this.speaker || other) {
      const head = element('header', '', message.who === 'person' ? t('You') : maker || t('Assistant'));
      if (other) head.append(element('span', '', message.model));
      if (message.at) head.append(element('time', '', hour(message.at)));
      row.append(head);
    } else row.classList.add('goes-on');
    this.speaker = message.who;
    if (message.model) this.model = message.model;
    if (message.thoughts) {
      const thoughts = element('details', 'chat-thoughts');
      thoughts.append(element('summary', '', t('Thoughts')), element('p', '', message.thoughts));
      row.append(thoughts);
    }
    if (message.document) {
      const body = element('div', message.name ? 'chat-body chat-document' : 'chat-body');
      if (message.name) body.append(element('p', 'chat-name', message.name));
      body.append(renderDocument(message.document)); showTables(body);
      row.append(body);
    }
    (message.pictures || []).forEach(ref => {
      if (!ref) { row.append(element('p', 'chat-chip', t('A picture that is not beside this file'))); return; }
      const picture = element('img');
      picture.loading = 'lazy';
      picture.alt = t('Picture');
      picture.src = api.previewUrl({ref});
      row.append(picture);
    });
    const chips = [...(message.files || []), ...new Set(message.tools || [])];
    if (chips.length) { const line = element('p', 'chat-chips'); line.append(...chips.map(name => element('span', 'chat-chip', name))); row.append(line); }
    return [...nodes, row];
  }
}
