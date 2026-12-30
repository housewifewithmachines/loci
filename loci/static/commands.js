// The command palette: everything Loci can do, by typing a few letters of it.

import {t} from './i18n.js';
import {icon} from './icons.js';
import {element, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);

export class Commands {
  // `list` gives [{label, icon, hint, run}]; `find` searches files with the typed text.
  constructor(list, find) {
    Object.assign(this, {list, find, index: 0, shown: []});
    this.dialog = $('#command-dialog');
    this.input = $('#command-search');
    this.input.addEventListener('input', () => { this.index = 0; this.render(); });
    this.input.addEventListener('keydown', event => {
      const step = {ArrowDown: 1, ArrowUp: -1}[event.key];
      if (step) { event.preventDefault(); this.index = (this.index + step + this.shown.length) % this.shown.length; this.render(); }
      if (event.key === 'Enter') { event.preventDefault(); this.run(this.shown[this.index]); }
    });
  }

  open() { this.index = 0; this.input.value = ''; this.render(); showDialog(this.dialog); this.input.focus(); }

  run(command) { this.dialog.close(); command.run(); }

  render() {
    const text = this.input.value.trim();
    this.shown = this.list().filter(command => command.label.toLowerCase().includes(text.toLowerCase()));
    if (text) this.shown.push({label: t`Search files for ‘${text}’`, icon: 'search', run: () => this.find(text)});
    $('#command-results').replaceChildren(...this.shown.map((command, index) => {
      const button = element('button', `command-result ${index === this.index ? 'active' : ''}`);
      button.id = `command-${index}`;
      button.setAttribute('role', 'option');
      button.setAttribute('aria-selected', String(index === this.index));
      button.tabIndex = -1;
      button.append(icon(command.icon), element('span', '', command.label));
      if (command.hint) button.append(element('kbd', '', command.hint));
      button.addEventListener('click', () => this.run(command));
      return button;
    }));
    this.input.setAttribute('aria-activedescendant', `command-${this.index}`);
    $(`#command-${this.index}`)?.scrollIntoView({block: 'nearest'});
  }
}
