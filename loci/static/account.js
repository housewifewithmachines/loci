// People: the front door, your own account, and for the administrator everyone else.

import {api} from './api.js';
import {formatDate} from './files.js';
import {LOCALE, t} from './i18n.js';
import {icon} from './icons.js';
import {confirmAction, copyText, element, failed, plural, toast, showDialog} from './ui.js';

const $ = selector => document.querySelector(selector);
const WELCOME = '#welcome=';

// The door stands in front of everything until someone is let in. What was open stays open behind it.
export class Door {
  constructor() {
    this.dialog = $('#door-dialog');
    this.dialog.addEventListener('cancel', event => event.preventDefault());
    this.dialog.addEventListener('keydown', event => { if (event.key === 'Escape') event.preventDefault(); });
    $('#door-form').addEventListener('submit', event => { event.preventDefault(); this.knock(); });
    $('#door-show').addEventListener('change', event => { $('#door-password').type = event.target.checked ? 'text' : 'password'; });
  }

  // Someone with an invitation in the address chooses a password first.
  async welcome() {
    if (!location.hash.startsWith(WELCOME)) return;
    const code = location.hash.slice(WELCOME.length);
    history.replaceState({}, '', '/');
    try {
      const {name} = await api.post('welcome', {code});
      await this.open({code, name});
    } catch (error) { await this.open({note: error.message}); }
  }

  // Many requests can find the door closed at the same moment; they wait for the same answer.
  enter() {
    this.waiting ||= this.open({}).finally(() => { this.waiting = null; });
    return this.waiting;
  }

  open({code = null, name = '', note = ''}) {
    this.code = code;
    const known = name || this.name || '';
    $('#door-title').textContent = code ? (name ? t`Welcome, ${name}` : t('Welcome to Loci')) : t('Good to see you');
    $('#door-copy').textContent = code ? t('Choose a password that only you know. A whole sentence is fine, and easier to remember.') : t('Log in, and everything is as you left it.');
    $('#door-name').value = known;
    $('#door-name').readOnly = !!(code && name);
    $('#door-password').value = '';
    $('#door-password').autocomplete = code ? 'new-password' : 'current-password';
    $('#door-hint').hidden = !code;
    $('#door-submit').textContent = code ? t('To my files') : t('Log in');
    $('#door-error').textContent = note;
    if (!this.dialog.open) showDialog(this.dialog);
    $(known ? '#door-password' : '#door-name').focus();
    return new Promise(resolve => { this.done = resolve; });
  }

  async knock() {
    const name = $('#door-name').value.trim(), password = $('#door-password').value;
    $('#door-submit').disabled = true;
    $('#door-error').textContent = '';
    try {
      await api.post(this.code ? 'welcome' : 'login', {code: this.code, name, password});
      $('#door-password').value = '';
      // Someone else than before: nothing of the first person may stay on the screen.
      if (this.name && this.name.toLowerCase() !== name.toLowerCase()) { location.replace('/'); return; }
      this.dialog.close();
      this.done();
    } catch (error) {
      $('#door-error').textContent = error.message;
      $('#door-password').select();
    } finally { $('#door-submit').disabled = false; }
  }
}

export class Account {
  constructor() {
    $('#account-logout').addEventListener('click', async () => { try { await api.post('logout'); api.forgetKeys(); location.replace('/'); } catch (error) { failed(error); } });
    $('#account-password').addEventListener('click', () => { $('#password-form').reset(); $('#password-error').textContent = ''; showDialog($('#password-dialog')); });
    $('#password-form').addEventListener('submit', event => {
      event.preventDefault();
      if (event.submitter?.value === 'cancel') $('#password-dialog').close(); else this.changePassword();
    });
  }

  show(user) {
    $('#account-section').hidden = !user.account;
    $('#account-name').textContent = user.name;
    $('#people-section').hidden = !user.admin;
    $('#account-kind').textContent = user.admin ? t('Administrator') : t('Your own place in Loci');
    this.user = user;
  }

  async load() {
    if (!this.user?.account) return;
    try {
      const {entries} = await api.get('sessions');
      $('#account-devices').replaceChildren(...entries.map(session => this.device(session)));
    } catch (error) { failed(error); }
  }

  device(session) {
    const row = element('div', 'device-row'), labels = element('span');
    labels.append(element('strong', '', t`${session.device.split(' on ')[0]} on ${session.device.split(' on ')[1] || '?'}`), element('small', '', session.current ? t('This device') : t`Last used ${formatDate(session.seen)}`));
    row.append(labels);
    if (!session.current) {
      const end = element('button', 'button button-quiet', t('Log out'));
      end.type = 'button';
      end.addEventListener('click', async () => { try { await api.post('sessions/end', {id: session.id}); row.remove(); } catch (error) { failed(error); } });
      row.append(end);
    }
    return row;
  }

  async changePassword() {
    const button = $('#password-submit');
    button.disabled = true;
    $('#password-error').textContent = '';
    try {
      await api.post('password', {current: $('#password-current').value, password: $('#password-new').value});
      $('#password-dialog').close();
      toast(t('Your new password counts. Other devices have to log in again.'));
      this.load();
    } catch (error) { $('#password-error').textContent = error.message; } finally { button.disabled = false; }
  }
}

// A day in the field of a date, and the end of that day as the server keeps it.
const dayOf = seconds => { const day = new Date(seconds * 1000); return new Date(day - day.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
const endOf = day => new Date(`${day}T23:59:59`).getTime() / 1000;

export class People {
  // `choose` walks to a folder and resolves with {root, path}.
  constructor(choose, roots) {
    Object.assign(this, {choose, roots});
    $('#people-new').addEventListener('click', () => this.edit(null));
    $('#agent-new').addEventListener('click', () => this.edit(null, null, true));
    $('#person-add-folder').addEventListener('click', () => this.addFolder());
    $('#person-invite').addEventListener('click', () => this.invite());
    $('#person-remove').addEventListener('click', () => this.remove());
    $('#person-link-copy').addEventListener('click', () => copyText($('#person-link'), t('Copied')));
    $('#person-admin').addEventListener('change', () => this.folders());
    $('#person-form').addEventListener('submit', event => {
      event.preventDefault();
      if (event.submitter?.value === 'cancel') $('#person-dialog').close(); else this.save();
    });
  }

  async open() {
    showDialog($('#people-dialog'));
    $('#people-new').hidden = !this.account;
    await this.load();
    try {
      const log = await api.get('log');
      $('#agent-new').hidden = !log.exists;
      $('#people-note').hidden = log.exists;
      $('#people-note').textContent = log.installed ? t('An agent can only come in once there is a log. Open the log in Settings.') : t('Agents need the log, and it is not switched on in this installation yet.');
    } catch (error) { failed(error); }
  }

  async load() {
    try {
      const {entries} = await api.get('users');
      $('#people-list').replaceChildren(...entries.map(person => this.row(person)));
    } catch (error) { failed(error); }
  }

  row(person) {
    const button = element('button', 'person-row'), labels = element('span');
    const where = person.admin ? t('Everything') : person.scopes.length ? person.scopes.map(scope => scope.label).join(', ') : t('No folder yet');
    const state = person.agent ? (person.disabled ? t('switched off') : person.expires * 1000 < Date.now() ? t('expired') : t`agent, until ${new Date(person.expires * 1000).toLocaleDateString(LOCALE, {day: 'numeric', month: 'long'})}`) : person.disabled ? t('switched off') : person.ready ? (person.seen ? t`last seen ${formatDate(person.seen)}` : t('not logged in')) : person.invited ? t('invited') : this.account ? t('invitation expired') : '';
    labels.append(element('strong', '', person.name || t('Owner')), element('small', '', [where, state].filter(Boolean).join(' · ')));
    const mark = element('span', 'person-mark', person.agent ? null : (person.name || 'E')[0].toUpperCase());
    if (person.agent) mark.append(icon('spark'));
    button.append(mark, labels, icon('chevron'));
    button.classList.toggle('off', person.disabled);
    button.addEventListener('click', () => this.edit(person));
    return button;
  }

  edit(person, secret = null, agent = !!person?.agent) {
    this.person = person;
    this.agent = agent;
    this.scopes = (person?.scopes || []).map(scope => ({...scope}));
    $('#person-title').textContent = person ? person.name || t('Owner') : agent ? t('Add an agent') : t('Add someone');
    $('#person-name').value = person?.name || '';
    $('#person-places-title').textContent = agent ? t('Where may this agent go?') : t('What does this person see?');
    $('#person-expires-row').hidden = !agent;
    $('#person-sharing-row').hidden = $('#person-admin-row').hidden = agent;
    $('#person-expires').min = dayOf(Date.now() / 1000);
    $('#person-expires').value = dayOf(person?.expires || Date.now() / 1000 + 30 * 86400);
    $('#person-sharing').checked = person ? person.sharing : false;
    $('#person-admin').checked = !!person?.admin;
    $('#person-admin').disabled = $('#person-enabled').disabled = !!person?.owner;
    $('#person-enabled').checked = !person?.disabled;
    $('#person-enabled-row').hidden = $('#person-manage').hidden = !person;
    $('#person-remove').hidden = !!person?.owner;
    $('#person-invite').hidden = !agent && !this.account;
    $('#person-invite').textContent = agent ? t('New key') : person?.ready ? t('Let them choose a new password') : t('New invitation');
    $('#person-submit').textContent = person ? t('Save') : t('Add');
    $('#person-error').textContent = '';
    this.showSecret(secret);
    this.folders();
    if (!$('#person-dialog').open) showDialog($('#person-dialog'));
    if (!person) $('#person-name').focus();
  }

  // An invitation or a key: this is the only moment at which it can be seen.
  showSecret(secret) {
    $('#person-link-box').hidden = !secret;
    if (!secret) return;
    $('#person-link-title').textContent = this.agent ? t('The key of this agent') : t('Pass on this link');
    $('#person-link-copy-text').textContent = this.agent ? t('Put it in a file that only the agent can read. It cannot be looked up after this.') : t('With it, that person chooses their own password. It works once, for a week, and cannot be looked up after this.');
    $('#person-link').value = this.agent ? secret : `${location.origin}/#welcome=${secret}`;
    $('#person-link-box').scrollIntoView({block: 'nearest'});
  }

  folders() {
    const everything = $('#person-admin').checked;
    $('#person-add-folder').hidden = everything;
    $('#person-folders').replaceChildren(...(everything ? [element('p', 'form-note', t('An administrator sees everything and can add people.'))] : this.scopes.map(scope => this.folder(scope))));
    if (!everything && !this.scopes.length) $('#person-folders').append(element('p', 'form-note', t('Choose at least one folder. The rest of your files does not exist here then.')));
  }

  folder(scope) {
    const row = element('div', 'scope-row'), labels = element('span'), select = element('select'), remove = element('button', 'icon-button');
    const root = this.roots().find(item => item.id === scope.root);
    labels.append(element('strong', '', scope.label), element('small', scope.exists === false ? 'field-error' : '', scope.exists === false ? t('This folder is no longer there') : [root?.label || scope.root, scope.folder].filter(Boolean).join(' / ')));
    select.setAttribute('aria-label', t`What is allowed in ${scope.label}`);
    select.append(new Option(t('Only look'), ''), new Option(t('Also change'), 'yes'));
    select.value = scope.writable ? 'yes' : '';
    select.addEventListener('change', () => { scope.writable = !!select.value; });
    remove.type = 'button';
    remove.setAttribute('aria-label', t`Take ${scope.label} away`);
    remove.append(icon('close'));
    remove.addEventListener('click', () => { this.scopes = this.scopes.filter(item => item !== scope); this.folders(); });
    row.append(labels, select, remove);
    return row;
  }

  async addFolder() {
    const place = await this.choose();
    if (!place) return;
    if (this.scopes.some(scope => scope.root === place.root && scope.folder === place.path)) { toast(t('This folder was already there')); return; }
    const root = this.roots().find(item => item.id === place.root);
    this.scopes.push({root: place.root, folder: place.path, label: place.path.split('/').pop() || root.label, writable: false});
    this.folders();
  }

  async save() {
    const button = $('#person-submit');
    button.disabled = true;
    $('#person-error').textContent = '';
    try {
      const body = {
        name: $('#person-name').value, admin: $('#person-admin').checked, sharing: $('#person-sharing').checked, disabled: !$('#person-enabled').checked,
        scopes: $('#person-admin').checked ? [] : this.scopes.map(({root, folder, label, writable}) => ({root, folder, label, writable})),
      };
      if (this.agent) Object.assign(body, {agent: true, admin: false, sharing: false, expires: endOf($('#person-expires').value)});
      const {id, code, key} = await api.put('users', this.person ? {...body, id: this.person.id} : body);
      await this.load();
      if (code || key) this.edit((await api.get('users')).entries.find(person => person.id === id), code || key);
      else { $('#person-dialog').close(); toast(t('Saved')); }
    } catch (error) { $('#person-error').textContent = error.message; } finally { button.disabled = false; }
  }

  async invite() {
    if (this.agent && !await confirmAction(t('A new key?'), t('The key this agent has now will stop working at once.'), t('New key'))) return;
    try {
      const {code, key} = await api.post(this.agent ? 'users/key' : 'users/invite', {id: this.person.id});
      this.showSecret(code || key);
      this.load();
    } catch (error) { failed(error); }
  }

  async remove() {
    const {name, scopes} = this.person;
    if (!await confirmAction(t`Remove ${name}?`, this.agent ? t`The key stops working at once. What ${name} saw and did stays in the log.` : t`${name} can no longer log in, and their share links end. The files in ${plural(scopes.length, t('folder'), t('folders'))} simply stay.`, t('Remove'))) return;
    try { await api.post('users/remove', {id: this.person.id}); $('#person-dialog').close(); await this.load(); } catch (error) { failed(error); }
  }
}
