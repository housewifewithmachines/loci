// Search by meaning: which model, what it would read, and the switch. Nothing is sent before the owner has seen that.

import {api} from './api.js';
import {formatSize} from './files.js';
import {LOCALE, t} from './i18n.js';
import {element, failed, plural, toast, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);
const WHERE = {machine: t('on this machine'), network: t('in your own network'), external: t('outside your own network')};
const number = value => value.toLocaleString(LOCALE);

export class MeaningSettings {
  constructor() {
    $('#meaning-on').addEventListener('click', () => this.ask().catch(failed));
    $('#meaning-off').addEventListener('click', () => this.stop().catch(failed));
    $('#meaning-model').addEventListener('change', () => this.place());
  }

  async load(administrator) {
    $('#meaning-section').hidden = !administrator;
    clearTimeout(this.timer);
    if (!administrator) return;
    try { this.show(await api.get('meaning')); } catch (error) { failed(error); }
  }

  show(state) {
    this.state = state;
    const on = !!state.active, total = this.total(state.kinds), read = state.done + state.failed;
    $('#meaning-row').hidden = !state.services.length;
    $('#meaning-model').replaceChildren(...state.services.map(service => new Option(service.label, service.id)));
    if (on) $('#meaning-model').value = state.active;
    $('#meaning-copy').textContent = !state.services.length ? t('No model is connected. Then Loci finds names and words. docs/MODELS.md says how to connect one.')
      : !on ? t('Finds what you mean, also when it says so in other words. It is off: nothing goes to a model.')
        : state.state === 'changed' ? t('A different model answers now than the one you chose. It gets nothing from Loci. If you meant to change it, switch it on again; then everything is read again.')
          : state.state === 'unavailable' ? t('The model does not answer now. Loci goes on as soon as it does; until then you search by words.')
          : read < total ? t`Reading: ${number(read)} of ${number(total)} files. What is ready can already be found.` : t`On, and up to date: ${number(state.done)} files, ${formatSize(state.bytes)}.`;
    $('#meaning-progress').hidden = !on || read >= total;
    $('#meaning-progress i').style.width = `${total ? Math.round(100 * read / total) : 0}%`;
    $('#meaning-off').hidden = !on && !state.pieces;
    this.place();
    if (on && read < total && $('#settings-dialog').open) this.timer = setTimeout(() => this.load(true), 4000);
  }

  total(kinds) { return this.state.folders.reduce((sum, folder) => sum + folder.texts + (kinds.includes('image') ? folder.pictures : 0), 0); }

  chosen() { return this.state.services.find(service => service.id === $('#meaning-model').value); }

  place() {
    const service = this.chosen();
    $('#meaning-on').hidden = !service || (service.id === this.state.active && this.state.state !== 'changed');
    $('#meaning-on').disabled = !service?.reachable;
    $('#meaning-where').textContent = service ? `${WHERE[service.where]}${service.reachable ? '' : ` · ${t('does not answer')}`}` : '';
  }

  // Everything that matters, before the first file is read.
  async ask() {
    const service = this.chosen(), pictures = service.kinds.includes('image');
    const facts = [
      [t('Runs'), `${WHERE[service.where]} (${service.address})`], [t('Reads'), pictures ? t('texts and photos') : t('texts')],
      [t('Folders'), this.state.folders.map(folder => `${folder.label} (${number(folder.texts + (pictures ? folder.pictures : 0))})`).join(', ') || t('none')],
      [t('Never'), t('what is kept out of search')], [t('Keeps'), t`passages and numbers on this machine, about ${formatSize(this.total(service.kinds) * 6000)}`],
    ];
    if (this.state.pieces && (this.state.active !== service.id || this.state.state === 'changed')) facts.push([t('Note'), t('What another model made is thrown away; everything is read again.')]);
    const telling = this.state.telling, first = ['choose', t('First choose what it reads'), telling.length ? 'button-primary' : ''];
    if (telling.length) facts.splice(3, 0, [t('Looks private'), telling.slice(0, 6).join(', ') + (telling.length > 6 ? t` and ${number(telling.length - 6)} more` : '')]);
    const choices = [...(telling.length ? [first] : []), ['on', t('Switch on'), telling.length ? '' : 'button-primary'], ...(telling.length ? [] : [first]), ['', t('Not now'), 'button-quiet']];
    const answer = await this.dialog(service.label, facts, choices, service.where === 'external');
    if (answer === 'choose') document.querySelector('[data-action="reading"]').click();
    if (answer !== 'on') return;
    this.show(await api.post('meaning', {action: 'on', id: service.id}));
    toast(t('Loci reads along now'));
  }

  async stop() {
    const facts = [[t('From now on'), t('nothing goes to the model any more')], [t('What was made'), t`${number(this.state.pieces)} passages, ${formatSize(this.state.bytes)}`]];
    const answer = await this.dialog(t('Switch off search by meaning?'), facts, [['delete', t('Switch off and throw away what was made'), 'button-primary'], ...(this.state.active ? [['keep', t('Switch off, keep it for later'), '']] : []), ['', t('Cancel'), 'button-quiet']]);
    if (answer) this.show(await api.post('meaning', {action: 'off', delete: answer === 'delete'}));
  }

  dialog(title, facts, choices, warning = false) {
    const dialog = $('#meaning-dialog');
    $('#meaning-title').textContent = title;
    $('#meaning-facts').replaceChildren(...(warning ? [element('p', 'meaning-warning', t('This model runs outside your own network. The text of your files, and small copies of your photos, would leave your house.'))] : []),
      ...facts.map(([term, value]) => { const row = element('p'); row.append(element('strong', '', term), element('span', '', value)); return row; }));
    $('#meaning-choices').replaceChildren(...choices.map(([value, label, kind]) => { const button = element('button', `button ${kind}`, label); button.value = value; return button; }));
    dialog.returnValue = '';
    showDialog(dialog);
    return new Promise(resolve => dialog.addEventListener('close', () => resolve(dialog.returnValue), {once: true}));
  }
}
