// The questions of the first start (loci/setup.py). The key is in the address, behind the #, so it goes to no server by itself.

import {said, t} from './i18n.js';
import {element} from './ui.js';

const $ = selector => document.querySelector(selector);
const key = new URLSearchParams(location.hash.slice(1)).get('key') || '';
const folders = new Map();  // path -> {name, path, writable, chosen}
let step = 0, place = null;

async function ask(name, body = {}) {
  let response;
  try {
    response = await fetch(`/setup/${name}`, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Loci-Setup': key}, body: JSON.stringify(body)});
  } catch { throw new Error(t('Loci does not answer any more. Open it again.')); }
  const result = await response.json();
  if (!response.ok) throw new Error(said(result));
  return result;
}

const trying = run => async (...given) => {
  $('#problem').textContent = '';
  try { await run(...given); } catch (error) { $('#problem').textContent = error.message; }
};
const chosen = () => [...folders.values()].filter(folder => folder.chosen);
const picked = name => $(`[name="${name}"]:checked`).value === 'yes';

function labels(name, small) {
  const text = element('span');
  text.append(element('strong', '', name), element('small', '', small));
  return text;
}

function showFolders() {
  $('#folders').replaceChildren(...[...folders.values()].map(folder => {
    const row = element('li'), label = element('label'), box = element('input');
    box.type = 'checkbox';
    box.checked = folder.chosen;
    box.addEventListener('change', () => { folder.chosen = box.checked; });
    label.append(box, labels(folder.name, folder.writable ? folder.path : `${folder.path} · ${t('only to look in')}`));
    row.append(label);
    return row;
  }));
}

function go(to) {
  step = to;
  document.querySelectorAll('[data-step]').forEach(section => { section.hidden = Number(section.dataset.step) !== step; });
  document.querySelectorAll('#steps li').forEach((dot, index) => dot.classList.toggle('now', index === Math.min(step, 3)));
  $('#back').hidden = step === 0 || step === 4;
  $('#next').hidden = step === 4;
  $('#next').textContent = step === 0 ? t('Begin') : step === 3 ? t('Start Loci') : t('Next');
  $(`[data-step="${step}"] h1`).focus();
  if (step === 3) {
    const does = `${picked('writable') ? t('Look and change') : t('Only look')} · ${picked('read') ? t('Names and what is inside') : t('Only names')}`;
    $('#summary').replaceChildren(...chosen().map(folder => {
      const row = element('li', 'fixed');
      row.append(labels(folder.name, folder.writable ? does : does.replace(t('Look and change'), t('Only look'))));
      return row;
    }));
  }
}

async function walk(path) {
  place = await ask('folders', {path});
  $('#walk').hidden = false;
  $('#walk-place').textContent = place.path;
  $('#walk-up').disabled = !place.parent;
  $('#walk-list').replaceChildren(...place.folders.map(name => {
    const row = element('li'), button = element('button', '', name);
    button.type = 'button';
    button.addEventListener('click', trying(() => walk(`${place.path.replace(/\/$/, '')}/${name}`)));
    row.append(button);
    return row;
  }));
}

$('#more').addEventListener('click', trying(() => walk(place?.path)));
$('#walk-up').addEventListener('click', trying(() => walk(place.parent)));
$('#walk-choose').addEventListener('click', () => {
  folders.set(place.path, {path: place.path, name: place.name, writable: place.writable, chosen: true});
  $('#walk').hidden = true;
  showFolders();
  $('#folders').lastElementChild.scrollIntoView();
});
$('#back').addEventListener('click', () => { $('#problem').textContent = ''; go(step - 1); });
$('#next').addEventListener('click', trying(async () => {
  if (step === 1 && !chosen().length) throw new Error(t('Choose at least one folder.'));
  if (step < 3) { go(step + 1); return; }
  go(4);
  try {
    const {address} = await ask('finish', {folders: chosen().map(({path}) => ({path, writable: picked('writable'), read: picked('read')}))});
    location.replace(address);
  } catch (error) { go(1); throw error; }
}));

// Chosen at first: the documents and pictures folders, by the names a desktop gives them in English and in Dutch (user-language data).
trying(async () => {
  (await ask('begin')).folders.forEach(folder => folders.set(folder.path, {...folder, chosen: ['Documents', 'Documenten', 'Pictures', 'Afbeeldingen'].includes(folder.name)}));
  showFolders();
})();
go(0);
