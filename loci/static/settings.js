import {t} from './i18n.js';
import {showDialog} from './ui.js';

const THEME_COLORS = {
  saffron: ['#173b33', '#0d1713'], coral: ['#56342e', '#211311'],
  sage: ['#35402e', '#10160d'], blue: ['#1f3c52', '#0d151c'],
  lavender: ['#483653', '#120e17'], graphite: ['#32373b', '#101214'],
  signature: ['#2b1517', '#120d0b'],
};

const THEME_NAMES = {saffron: t('House'), coral: t('Coral'), sage: t('Sage'), blue: t('Ocean'), lavender: t('Lavender'), graphite: t('Graphite'), signature: t('Signature')};

export const KINDS = ['photos', 'images', 'documents', 'chats', 'web', 'folders'];
export const DEFAULT_SETTINGS = {
  language: 'auto',
  theme: 'system', density: 'comfortable', accent: 'saffron', view: 'grid',
  find_photos: true, find_images: true, find_documents: true, find_chats: true, find_web: false, find_folders: true, places: {order: [], hidden: []},
  show_hidden: false, sort: 'name', direction: 'asc', inspector: false, autosave: true,
};

export class Settings {
  constructor(onChange) {
    this.values = {...DEFAULT_SETTINGS};
    this.onChange = onChange;
    this.dialog = document.querySelector('#settings-dialog');
    const fields = {
      'setting-language': 'language', 'setting-theme': 'theme', 'setting-density': 'density',
      'setting-view': 'view', 'setting-hidden': 'show_hidden', 'setting-autosave': 'autosave',
      ...Object.fromEntries(KINDS.map(kind => [`find-${kind}`, `find_${kind}`])),
    };
    document.querySelector('#setting-accent').addEventListener('change', event => this.update({accent: event.target.value}));
    Object.entries(fields).forEach(([id, key]) => {
      document.querySelector(`#${id}`).addEventListener('change', event => {
        const value = event.target.type === 'checkbox' ? event.target.checked : event.target.value;
        this.update({[key]: value});
      });
    });
  }

  // A colour this version does not know (written by a newer one) falls back to the default instead of breaking the screen.
  load(values) {
    const known = {...values};
    if (known.accent !== undefined && !THEME_COLORS[known.accent]) delete known.accent;
    this.values = {...DEFAULT_SETTINGS, ...known}; this.apply();
  }

  open() {
    const values = this.values;
    document.querySelector('#setting-language').value = values.language;
    document.querySelector('#setting-theme').value = values.theme;
    document.querySelector('#setting-density').value = values.density;
    document.querySelector(`#setting-accent [value="${values.accent}"]`).checked = true;
    document.querySelector('#setting-view').value = values.view;
    document.querySelector('#setting-hidden').checked = values.show_hidden;
    document.querySelector('#setting-autosave').checked = values.autosave;
    KINDS.forEach(kind => { document.querySelector(`#find-${kind}`).checked = values[`find_${kind}`]; });
    showDialog(this.dialog);
  }

  update(values) {
    Object.assign(this.values, values);
    this.apply();
    this.onChange(values);
  }

  apply() {
    const dark = this.values.theme === 'dark' || (this.values.theme === 'system' && matchMedia('(prefers-color-scheme: dark)').matches);
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    document.documentElement.dataset.density = this.values.density;
    document.documentElement.dataset.accent = this.values.accent;
    const {theme, accent, density} = this.values;
    localStorage.setItem('loci-look', JSON.stringify({theme, accent, density}));  // for the next start (dress.js)
    document.querySelector('#accent-name').textContent = THEME_NAMES[this.values.accent];
    const colors = THEME_COLORS[this.values.accent] || THEME_COLORS.saffron;
    document.querySelector('meta[name="theme-color"]').content = colors[dark ? 1 : 0];
    document.querySelectorAll('[data-view]').forEach(button => {
      button.classList.toggle('active', button.dataset.view === this.values.view);
      button.setAttribute('aria-pressed', String(button.dataset.view === this.values.view));
    });
    document.querySelector('#sort-select').value = this.values.sort;
    document.querySelector('#sort-direction').classList.toggle('turned', this.values.direction === 'desc');
    document.querySelector('#inspector').classList.toggle('open', this.values.inspector);
  }
}
