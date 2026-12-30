// Messages and the small dialogs that ask one thing and give one answer.

import {LOCALE, t} from './i18n.js';
import {icon} from './icons.js';

const $ = selector => document.querySelector(selector);
let toastTimer = null;

export function element(tag, className = '', text = null) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== null) node.textContent = text;
  return node;
}

export function plural(count, one, many) { return `${count.toLocaleString(LOCALE)} ${count === 1 ? one : many}`; }

// One message at a time. `action` is {label, run}: undo, for instance.
export function toast(message, {error = false, action = null} = {}) {
  clearTimeout(toastTimer);
  const box = element('div', `toast ${error ? 'error' : ''}`);
  box.setAttribute('role', error ? 'alert' : 'status');
  box.append(icon(error ? 'alert' : 'check'), element('span', '', message));
  if (action) {
    const button = element('button', 'toast-action', action.label);
    button.addEventListener('click', () => { box.remove(); action.run(); });
    box.append(button);
  }
  const close = element('button', 'icon-button');
  close.setAttribute('aria-label', t('Close the message'));
  close.append(icon('close'));
  close.addEventListener('click', () => box.remove());
  box.append(close);
  (topDialog() || $('#dock')).prepend($('#toast-region'));  // behind an open window nobody could read or press it
  $('#toast-region').replaceChildren(box);
  toastTimer = setTimeout(() => box.remove(), action || error ? 9000 : 4000);
}

export const failed = error => { if (error.code !== 'cancelled') toast(error.message, {error: true}); };

// The window itself gets the focus: a ring around its close button, before anyone pressed a key, looks like a mistake.
const opened = [];
// There is something to see: the app on a phone (android/) lifts its own screen then, and not a moment before.
export function arrived() { document.documentElement.dataset.arrived = ''; }

export function showDialog(dialog) {
  dialog.showModal();
  arrived();
  dialog.focus({preventScroll: true});
  opened.push(dialog);
  if ($('#toast-region').children.length) dialog.prepend($('#toast-region'));  // what was being said stays readable
  dialog.addEventListener('close', () => { if (dialog.contains($('#toast-region'))) (topDialog() || $('#dock')).prepend($('#toast-region')); }, {once: true});
}

// The window that lies on top, the last one that was opened.
export function topDialog() {
  while (opened.length && !opened.at(-1).open) opened.pop();
  return opened.at(-1) || null;
}

// Opens a dialog and resolves with the value of the button that closed it ('' for Escape).
function answer(dialog) {
  dialog.returnValue = '';
  showDialog(dialog);
  return new Promise(resolve => dialog.addEventListener('close', () => resolve(dialog.returnValue), {once: true}));
}

export async function confirmAction(title, copy, submit) {
  $('#confirm-title').textContent = title;
  $('#confirm-copy').textContent = copy;
  $('#confirm-submit').textContent = submit;
  return await answer($('#confirm-dialog')) === 'yes';
}

// What to do with a name that exists: 'replace', 'keep', 'skip' or '' (stop), and whether that goes for the rest too.
export async function askConflict(name, {replace = true, more = false} = {}) {
  $('#conflict-title').textContent = t`${name} already exists`;
  $('#conflict-replace').hidden = !replace;
  $('#conflict-copy').textContent = replace ? t('If you replace it, Loci keeps the old content as a version.') : t('Keeping both gives the new one a number after its name.');
  $('#conflict-rest').hidden = !more;
  $('#conflict-all').checked = false;
  const choice = await answer($('#conflict-dialog'));
  return {choice, all: $('#conflict-all').checked};
}

// Asks for a name and keeps asking until `run` accepts it or the person cancels.
export function askName({title, eyebrow = t('A good place starts with a name'), initial = '', submit, run}) {
  const dialog = $('#name-dialog'), input = $('#name-input'), button = $('#name-submit'), problem = $('#name-error');
  $('#name-dialog-title').textContent = title;
  $('#name-dialog-eyebrow').textContent = eyebrow;
  button.textContent = submit;
  input.value = initial;
  problem.textContent = '';
  $('#name-form').onsubmit = async event => {
    event.preventDefault();
    if (event.submitter?.value === 'cancel') { dialog.close(); return; }
    button.disabled = true;
    problem.textContent = '';
    try { await run(input.value.trim()); dialog.close(); } catch (error) { problem.textContent = error.message; input.focus(); } finally { button.disabled = false; }
  };
  showDialog(dialog);
  input.focus();
  // Select the name without its extension: that is the part someone wants to change.
  const dot = initial.lastIndexOf('.');
  input.setSelectionRange(0, dot > 0 ? dot : initial.length);
}

export async function copyText(input, message) {
  try { await navigator.clipboard.writeText(input.value); toast(message); } catch { input.select(); toast(t('The text is selected; copy it with Ctrl C.')); }
}

export function download(url, name) {
  const link = element('a');
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
}
