// The log of agents: what they asked, what they were given, and whether the log is still whole.

import {api} from './api.js';
import {LOCALE, t} from './i18n.js';
import {element, failed, plural, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);
const REFUSED = {
  unknown_root: t('outside the allowed folders'), not_found: t('does not exist'), read_only: t('may only look here'), expired: t('the end date has passed'), switched_off: t('is switched off'),
  conflict: t('changed in the meantime, or the name was taken'), no_text: t('no readable text'), invalid_path: t('a path that is not allowed'), in_use: t('someone else’s place'),
};
const RIGHTS = {add: t('added'), change: t('changed'), remove: t('removed'), 'new key': t('given a new key')};
const LOG = {created: t('The log was made'), read: t('The log was read'), refused: t('A wrong password for this log')};
const file = place => (Array.isArray(place) ? place[1] || t('the main folder') : '');

// One event as a sentence and, when there is more to see, the list that belongs to it.
function told(event) {
  const {ask, asked = {}, given = {}} = event;
  if (event.unreadable) return [t('A line that cannot be read'), []];
  if (event.kind === 'log') return [LOG[event.action] || event.action, event.reader ? [t`by ${event.reader}`] : []];
  const about = event.kind === 'rights' ? event.name || t('An agent') : asked.path || asked.q || '';
  if (event.refused) return [t`Refused: ${about || ask}`, [REFUSED[event.refused] || event.refused]];
  if (event.phase === 'before') return [t`Is about to change: ${about}`, []];
  if (event.kind === 'rights') return [t`${event.name || t('An agent')} was ${RIGHTS[event.action] || event.action}`, (event.scopes || []).map(scope => `${scope.folder || scope.root} (${scope.writable ? t('also change') : t('only look')})`)];
  const sentences = {
    places: () => [t('Asked which folders there are'), given.places || []],
    list: () => [t`Looked in ${file(given.in)}`, given.names || []],
    search: () => [t`Searched for ‘${asked.q}’ and saw ${plural((given.found || []).length, t('result'), t('results'))}`, (given.found || []).map(hit => (hit.passage ? `${file(hit.file)}: ${hit.passage}` : file(hit.file)))],
    read: () => [t`Read ${file(given.file)}`, [t`line ${given.lines?.[0]} to ${given.lines?.[1]} of ${given.of}`]],
    file: () => [t`Fetched ${file(given.file)}`, [plural(given.bytes || 0, t('byte'), t('bytes'))]],
    write: () => [t`${given.new ? t('Made') : t('Changed ')} ${file(given.file)}`, []],
    folder: () => [t`Made the folder ${file(given.folder)}`, []],
    move: () => [t`Moved ${about}`, (given.now || []).map(place => t`to ${file(place)}`)],
    rename: () => [t`Renamed ${about}`, [t`to ${file(given.now)}`]],
    trash: () => [t`Threw ${about} in the trash`, []],
  };
  return sentences[ask]?.() || [ask, []];
}

export class AgentLog {
  constructor() {
    $('#log-form').addEventListener('submit', event => { event.preventDefault(); this.enter(); });
    $('#log-filter').addEventListener('submit', event => { event.preventDefault(); this.read(null); });
    $('#log-who').addEventListener('change', () => this.read(null));
    $('#log-more').addEventListener('click', () => this.read(this.next));
    // The password is in memory only while the log is open.
    $('#log-dialog').addEventListener('close', () => { this.password = null; $('#log-password').value = ''; $('#log-list').replaceChildren(); $('#log-open').hidden = true; });
  }

  async open() {
    try { this.state = await api.get('log'); } catch (error) { failed(error); return; }
    const {installed, reachable, exists} = this.state;
    $('#log-copy').textContent = !installed ? t('The log is not switched on in this installation yet. Without a log no agent can come in.')
      : !reachable ? t('The log does not answer. Until it is back, no agent gets to see anything.')
        : exists ? t('That you are looking now is written down as well.')
          : t('Everything an agent sees, searches and changes comes in here. Choose a password that only you know, preferably not your usual one. If you lose it, what is in here can never be read again.');
    $('#log-form').hidden = !reachable;
    $('#log-submit').textContent = exists ? t('Open') : t('Make the log');
    $('#log-password').autocomplete = exists ? 'current-password' : 'new-password';
    $('#log-error').textContent = '';
    $('#log-open').hidden = true;
    showDialog($('#log-dialog'));
    if (reachable) $('#log-password').focus();
  }

  async enter() {
    this.password = $('#log-password').value;
    $('#log-submit').disabled = true;
    $('#log-error').textContent = '';
    try {
      if (!this.state.exists) this.state = await api.post('log/create', {password: this.password});
      const people = (await api.get('users')).entries.filter(person => person.agent);
      $('#log-who').replaceChildren(new Option(t('All agents'), ''), ...people.map(person => new Option(person.name, person.id)));
      $('#log-words').value = '';
      await this.ask(null);
      $('#log-form').hidden = true;
      $('#log-open').hidden = false;
    } catch (error) { $('#log-error').textContent = error.message; $('#log-password').select(); } finally { $('#log-submit').disabled = false; }
  }

  async read(below) { try { await this.ask(below); } catch (error) { failed(error); } }

  async ask(below) {
    const found = await api.post('log/read', {password: this.password, below, who: $('#log-who').value, words: $('#log-words').value.trim()});
    const rows = found.entries.map(event => this.row(event));
    if (below) $('#log-list').append(...rows); else $('#log-list').replaceChildren(...rows);
    if (!$('#log-list').children.length) $('#log-list').append(element('li', 'form-note', t('There is nothing to be found here.')));
    this.next = found.next;
    $('#log-more').hidden = !found.next;
    const {broken, lines} = found.chain;
    $('#log-chain').classList.toggle('broken', !!broken);
    $('#log-chain').textContent = broken ? t`Careful: from line ${broken} on the log is no longer right. Something was changed or taken away.` : t`The log is whole: ${plural(lines, t('line'), t('lines'))}, each tied to the one before.`;
  }

  row(event) {
    const row = element('li', event.refused ? 'log-row refused' : 'log-row'), [sentence, more] = told(event);
    const when = event.at ? new Date(event.at).toLocaleString(LOCALE, {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit'}) : '';
    row.append(element('small', 'log-when', [when, event.kind === 'agent' ? event.name : ''].filter(Boolean).join(' · ')), element('strong', '', sentence));
    if (event.why) row.append(element('em', '', `‘${event.why}’`));
    if (more.length > 3) {
      const details = element('details');
      details.append(element('summary', '', t`See all ${more.length}`), ...more.map(line => element('p', '', line)));
      row.append(details);
    } else row.append(...more.map(line => element('p', '', line)));
    return row;
  }
}
