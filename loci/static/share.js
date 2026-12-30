import {LOCALE, said, t} from './i18n.js';

function size(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  const units = ['kB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = -1;
  do { value /= 1024; unit += 1; } while (value >= 1024 && unit < units.length - 1);
  return `${value.toLocaleString(LOCALE, {maximumFractionDigits: 1})} ${units[unit]}`;
}

async function load() {
  const shareId = location.pathname.split('/').filter(Boolean).at(-1);
  try {
    const response = await fetch(`/s/${encodeURIComponent(shareId)}/info`, {headers: {Accept: 'application/json', 'X-Loci-Request': 'fetch'}});
    const result = await response.json();
    if (response.status === 401) { ask(); return; }
    if (!response.ok) throw new Error(result.message ? said(result) : t('This link is not available.'));
    document.querySelector('#shared-name').textContent = result.name;
    document.querySelector('#shared-meta').textContent = t`${size(result.size)} · changed ${new Date(result.modified * 1000).toLocaleDateString(LOCALE, {day: 'numeric', month: 'long', year: 'numeric'})}`;
    document.querySelector('#shared-download').href = `/s/${encodeURIComponent(shareId)}/download`;
    document.querySelector('#shared-expiry').textContent = t`This link works until ${new Date(result.expires * 1000).toLocaleString(LOCALE, {day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit'})}.`;
    document.querySelector('#share-loading').hidden = document.querySelector('#share-password').hidden = true;
    document.querySelector('#share-content').hidden = false;
    document.title = `${result.name} · Loci`;
  } catch (error) {
    document.querySelector('#share-loading').hidden = document.querySelector('#share-password').hidden = true;
    document.querySelector('#share-error').hidden = false;
    document.querySelector('#shared-error-copy').textContent = error.message;
  }
}

// This link has a password. It travels in the body, and a wrong one is said under the field.
function ask() {
  const form = document.querySelector('#share-password'), field = form.querySelector('input'), problem = form.querySelector('.field-error'), button = form.querySelector('button');
  document.querySelector('#share-loading').hidden = true;
  form.hidden = false;
  field.focus();
  form.onsubmit = async event => {
    event.preventDefault();
    button.disabled = true;
    problem.textContent = '';
    try {
      const response = await fetch(`${location.pathname.replace(/\/$/, '')}/open`, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Loci-Request': 'fetch'}, body: JSON.stringify({password: field.value})});
      if (response.ok) { await load(); return; }
      problem.textContent = said(await response.json());
    } catch { problem.textContent = t('No connection. Try again in a moment.'); } finally { button.disabled = false; }
    field.select();
  };
}

load();
