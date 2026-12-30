// Where you are, what is on the screen, and what happens when you do something with it.

import {Account, Door, People} from './account.js';
import {api, door} from './api.js';
import {Commands} from './commands.js';
import {Editor} from './editor.js';
import {editorPdf, filePdf, setPrintable} from './export.js';
import {FileView, keyOf} from './files.js';
import {AgentLog} from './agentlog.js';
import {Hand} from './hand.js';
import {LOCALE, choose, t} from './i18n.js';
import {hydrateIcons, icon} from './icons.js';
import {showLinks} from './links.js';
import {showDetails} from './inspector.js';
import {closeMenu, FOLDER_MENU, openMenu} from './menu.js';
import {MeaningSettings} from './meaning.js';
import {PhotoEditor} from './photo.js';
import {FolderPicker} from './picker.js';
import {placeCards} from './places.js';
import {Preview} from './preview.js';
import {Privacy} from './privacy.js';
import {ReadingTree} from './reading.js';
import {KINDS, Settings} from './settings.js';
import {ShareDialog, VersionsDialog} from './sharing.js';
import {arrived, askConflict, askName, confirmAction, download, element, failed, plural, toast, showDialog, topDialog} from './ui.js';
import {Uploads, chosenFiles, droppedFiles} from './uploads.js';

const $ = selector => document.querySelector(selector);
const parentOf = path => path.split('/').slice(0, -1).join('/');
const refer = ({root, path}) => ({root, path});
const PAGES = {
  recent: {list: 'activity', title: t('Recent'), copy: t('Go on where you were.'), empty: [t('Nothing recent yet'), t('As soon as you open or edit something, you will find it here.')]},
  starred: {list: 'favorites', title: t('Favourites'), copy: t('The places and files you need often.'), empty: [t('No favourites yet'), t('Give a file or folder a star, and it waits here for you.')]},
  shared: {list: 'shares', title: t('Shared'), copy: t('All your links, and how long they work.'), empty: [t('Nothing shared yet'), t('Choose Share with a file to make a link.')]},
  trash: {list: 'trash', title: t('Trash'), copy: t('Not gone until you say so.'), empty: [t('The trash is empty'), t('Nice and tidy.')]},
};
const INDEX_NOTES = {off: t('The search index is off; switch it on in Settings.'), waiting: t('The index is still being built.'), building: t('The index is still being built.'), error: t('The index is behind; something may be missing.'), limited: t('Not everything fits in the index; something may be missing.')};
const DOCUMENTS = {txt: t('New text file'), md: t('New Markdown document'), docx: t('New Word document'), odt: t('New OpenDocument')};

const MOST = 5000;  // things in one go, as many as the server takes (MAX_SELECTION)

class Loci {
  constructor() {
    this.place = {page: 'files', root: null, path: ''};
    this.roots = [];
    this.entries = [];
    this.round = 0;
    this.settings = new Settings(changed => this.settingsChanged(changed));
    this.view = new FileView($('#file-area'), {
      open: entry => this.open(entry), preview: entry => this.look(entry), action: (name, entry) => this.act(name, entry),
      selection: chosen => this.selectionChanged(chosen), sort: sort => this.sortBy(sort),
      menu: (entry, event) => this.menu(entry, event),
      dropItems: (items, folder) => this.transfer(items, folder.root, folder.path),
      dropFiles: async (transfer, folder) => this.uploads.start(await droppedFiles(transfer), folder.root, folder.path),
    });
    this.photo = new PhotoEditor({onSaved: () => this.refresh()});
    this.preview = new Preview({onEdit: entry => this.edit(entry), onPhoto: entry => this.photo.open(entry), onPdf: (entry, chat) => filePdf(entry, this.settings.values.accent, chat), neighbours: () => this.entries});
    this.editor = new Editor({
      save: (data, document, hash) => api.put('document', {root: data.root, path: data.path, expected_hash: hash, document}),
      autosave: () => this.settings.values.autosave, onClose: () => this.refresh(),
      confirmClose: () => confirmAction(t('Leave without saving?'), t('Your last changes will be lost. What was saved before stays.'), t('Close without saving')),
    });
    this.versions = new VersionsDialog(this.editor, data => this.edit(data));
    this.share = new ShareDialog();
    $('#share-dialog').addEventListener('close', () => { if (this.place.page === 'shared') this.refresh(); });
    this.picker = new FolderPicker();
    this.also = new Set();
    this.privacy = new Privacy(entry => this.reading.open(entry));
    this.meaning = new MeaningSettings();
    this.reading = new ReadingTree(() => { this.refresh(); this.privacy.load(); this.meaning.load(this.user.admin); });
    this.door = new Door();
    this.account = new Account();
    this.log = new AgentLog();
    this.people = new People(() => this.picker.choose({roots: this.roots, start: {root: null, path: ''}, title: t('Which folder?'), submit: t('This folder'), reading: true}), () => this.roots);
    this.uploads = new Uploads(() => this.refresh());
    this.hand = new Hand({onPlace: () => this.placeHand()});
    this.commands = new Commands(() => this.commandList(), text => this.search(text));
  }

  async start() {
    hydrateIcons();
    this.bind();
    door.open = () => this.door.enter();
    try {
      await this.door.welcome();
      const known = await api.get('bootstrap');
      this.roots = known.roots;
      this.hand.only(this.roots);
      const kept = history.state || {};  // a look-alike page of a place that is not here or leaves no trace: its name goes
      if (typeof kept.root === 'string' && !this.roots.some(root => root.id === kept.root && !root.traceless)) history.replaceState({}, '', location.hash);
      this.user = known.user;
      this.collections = known.collections;
      this.alike = known.alike;
      this.door.name = known.user.name;
      this.account.show(known.user);
      this.people.account = known.user.account;
      $('#index-actions').hidden = $('#reading-open').hidden = !known.user.admin;
      $('[data-page="shared"]').hidden = !known.user.sharing;
      const ready = new Set(known.features.filter(feature => feature.ready).map(feature => feature.id));
      this.thumbnails = this.preview.thumbnails = ready.has('thumbnails');
      setPrintable(known.printable);
      document.querySelector('[data-action="editor-pdf"]').hidden = !ready.has('pdf-print');
      this.privacy.features = known.features;
      this.privacy.agents = known.agents;
      choose(known.settings.language || 'auto');
      this.settings.load(known.settings);
      $('#version-text').textContent = `Loci ${known.version.split('+')[0]}`;
      $('#version-text').title = known.version;
      $('#trash-count').textContent = known.trash || '';
      this.buildRoots();
      showLinks(known.links);
      if (!this.roots.length) throw new Error(t('No folder has been prepared for you yet. Ask the administrator.'));
      this.readAddress();
      await this.refresh();
    } catch (error) { this.showProblem(error); }
    arrived();
    navigator.serviceWorker?.register('/sw.js').catch(() => {});
    // Coming back to the screen, and every half minute while it is in view: the places again (see placesAgain).
    // One question at a time (placesAgain), also when the places were all taken away and come back.
    const again = () => { if (document.visibilityState === 'visible') this.placesAgain(); };
    document.addEventListener('visibilitychange', again);
    window.addEventListener('focus', again);
    setInterval(again, 30_000);
  }

  // ---- what people touch ----------------------------------------------------------------------------------------

  bind() {
    const actions = {
      home: () => this.goHome(), new: () => this.new(), 'new-folder': () => this.make('folder'), refresh: () => this.refresh(),
      upload: () => this.chooseUpload('#file-input'), 'upload-folder': () => this.chooseUpload('#folder-input'),
      settings: () => this.openSettings(), people: () => this.people.open(), log: () => this.log.open(), reading: () => this.reading.open(), command: () => this.commands.open(), shortcuts: () => showDialog($('#shortcuts-dialog')),
      'rename-place': () => this.renamePlace(), 'order-places': () => { this.arranging = !this.arranging; this.buildRoots(); }, 'open-sidebar': () => this.sidebar(true), 'close-sidebar': () => this.sidebar(false),
      'toggle-inspector': () => this.settings.update({inspector: !this.settings.values.inspector}), 'close-inspector': () => this.closeDetails(),
      'sort-direction': () => this.settings.update({direction: this.settings.values.direction === 'asc' ? 'desc' : 'asc'}),
      'load-more': () => this.more(), 'look-further': () => this.lookFurther(), 'empty-trash': () => this.emptyTrash(), 'selection-clear': () => this.view.clear(), 'choose-all': () => (this.complete(this.view.selected.size) ? this.view.clear() : this.chooseAll()), 'choose-start': () => this.view.pick(),
      'editor-pdf': () => editorPdf(this.editor, this.settings.values.accent), 'editor-versions': () => this.versions.open(this.editor.data),
    };
    document.addEventListener('click', event => {
      const button = event.target.closest('[data-action], [data-page], [data-view], [data-new-kind], [data-close], [data-selection]');
      if (!button) return;
      const {action, page, view, newKind, close, selection} = button.dataset;
      if (close) $(`#${close}`).close();
      if (page) this.goPage(page);
      else if (view) this.settings.update({view});
      else if (newKind) { $('#new-dialog').close(); this.make(newKind); }
      else if (selection === 'more') this.menu(this.view.chosen()[0], event);
      else if (selection) this.act(selection, this.view.chosen()[0]);
      else actions[action]?.();
    });
    $('#search-form').addEventListener('submit', event => { event.preventDefault(); this.search($('#global-search').value); $('#global-search').blur(); });
    $('#global-search').addEventListener('input', event => { clearTimeout(this.typing); this.typing = setTimeout(() => this.search(event.target.value), 250); });
    $('#sort-select').addEventListener('change', event => this.settings.update({sort: event.target.value}));
    ['#file-input', '#folder-input'].forEach(name => $(name).addEventListener('change', event => {
      const files = chosenFiles(event.target);
      event.target.value = '';
      const {root, path} = this.into || this.place;
      this.into = null;
      this.uploads.start(files, root, path);
    }));
    $('#file-stage').addEventListener('contextmenu', event => { if (event.pointerType !== 'touch' && !event.target.closest('[data-index], .list-header, button')) this.spaceMenu(event); });
    // The last file can always be scrolled above what floats, however much there is.
    const bars = ['#upload-panel', '#hand-bar', '#selection-bar'].map($), room = new ResizeObserver(() => document.body.style.setProperty('--floating', `${bars.reduce((sum, bar) => sum + (bar.offsetHeight ? bar.offsetHeight + 10 : 0), 0)}px`));
    bars.forEach(bar => room.observe(bar));
    document.addEventListener('keydown', event => this.keyboard(event));
    window.addEventListener('popstate', () => { this.readAddress(); this.refresh(); });
    matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => this.settings.apply());
    document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - this.loaded > 60000 && !document.querySelector('dialog[open]')) this.refresh(); });
    this.end = new IntersectionObserver(seen => { if (seen.at(-1).isIntersecting) this.more(); }, {rootMargin: '400px'});
    this.end.observe($('#load-more'));
    this.bindDrop();
  }

  bindDrop() {
    const stage = $('#file-stage'), veil = $('#drop-veil');
    const files = event => [...event.dataTransfer.types].includes('Files');
    let depth = 0;
    const leave = () => { depth = 0; veil.hidden = true; };
    stage.addEventListener('dragenter', event => { if (files(event) && this.canWrite()) { event.preventDefault(); depth += 1; veil.hidden = false; } });
    stage.addEventListener('dragover', event => { if (files(event) && this.canWrite()) event.preventDefault(); });
    stage.addEventListener('dragleave', () => { depth -= 1; if (depth <= 0) leave(); });
    stage.addEventListener('drop', async event => {
      const hadFiles = files(event);
      leave();
      if (event.defaultPrevented || !hadFiles || !this.canWrite()) return;
      event.preventDefault();
      const {root, path} = this.place;  // where it was let go; looking through a large folder takes a while, and one may walk on
      this.uploads.start(await droppedFiles(event.dataTransfer), root, path).catch(failed);
    });
  }

  keyboard(event) {
    if (document.querySelector('dialog[open]')) return;
    const command = event.ctrlKey || event.metaKey;
    if (command && event.key.toLowerCase() === 'k') { event.preventDefault(); this.commands.open(); return; }
    if (event.target.matches('input, textarea, select')) return;
    if (command && event.key.toLowerCase() === 'z' && this.undo) { event.preventDefault(); this.takeBack(this.undo); return; }
    if (command || event.altKey) return;
    const run = {'/': () => $('#global-search').focus(), n: () => this.new(), 1: () => this.settings.update({view: 'list'}), 2: () => this.settings.update({view: 'grid'}), 3: () => this.settings.update({view: 'gallery'})}[event.key.toLowerCase()];
    if (run) { event.preventDefault(); run(); return; }
    // The arrows work wherever the focus is, not only after a first click on a file.
    if (event.key.startsWith('Arrow') && !event.target.closest('#file-area, [role="menu"], nav')) this.view.onKey(event);
  }

  // The back button of a phone first closes what lies on top. True when there was something.
  back() {
    const dialog = topDialog();
    if (!$('#context-menu').hidden) closeMenu();
    else if (dialog?.id === 'door-dialog') return false;
    else if (dialog) { if (dialog.dispatchEvent(new Event('cancel', {cancelable: true}))) dialog.close(); }
    else if ($('#sidebar').classList.contains('open')) this.sidebar(false);
    else if (this.settings.values.inspector && getComputedStyle($('#inspector')).position === 'fixed') this.closeDetails();
    else if (this.view.choosing || this.view.chosen().length > 1) this.view.clear();
    else return false;
    return true;
  }

  sidebar(open) { if (open && this.settings.values.inspector && getComputedStyle($('#inspector')).position === 'fixed') this.closeDetails(); $('#sidebar').classList.toggle('open', open); if (open) $('#sidebar button').focus(); }

  commandList() {
    const command = (label, symbol, run, hint) => ({label, icon: symbol, run, hint});
    return [
      command(t('New document or folder'), 'plus', () => this.new(), 'N'), command(t('Upload files'), 'upload', () => this.chooseUpload('#file-input')), command(t('Upload a folder'), 'upload', () => this.chooseUpload('#folder-input')),
      command(t('Search'), 'search', () => $('#global-search').focus(), '/'), ...(this.several() ? [command(t`Go to ${t('My files')}`, 'folder', () => this.goHome())] : []), ...this.roots.map(root => command(t`Go to ${root.label}`, 'folder', () => this.go(root.id, ''))),
      command(t('Recent'), 'clock', () => this.goPage('recent')), command(t('Favourites'), 'star', () => this.goPage('starred')), command(t('Shared'), 'share', () => this.goPage('shared')), command(t('Trash'), 'trash', () => this.goPage('trash')),
      command(t('List'), 'list', () => this.settings.update({view: 'list'}), '1'), command(t('Grid'), 'grid', () => this.settings.update({view: 'grid'}), '2'), command(t('Gallery'), 'image', () => this.settings.update({view: 'gallery'}), '3'),
      command(t('Settings and privacy'), 'sliders', () => this.openSettings()), command(t('Shortcuts'), 'command', () => showDialog($('#shortcuts-dialog'))),
    ];
  }

  openSettings() { this.settings.open(); this.privacy.load(); this.account.load(); this.meaning.load(this.user.admin); }

  // ---- where you are --------------------------------------------------------------------------------------------

  rootOf(entry) { return this.roots.find(root => root.id === entry.root); }

  canWrite() { return this.place.page === 'files' && !!this.writable; }

  tracelessRoot(id) { return !!this.roots?.find(root => root.id === id)?.traceless; }

  address() {
    const {page, root, path, text} = this.place;
    // What was searched for, and the file whose look-alikes these are, stay out of the address: a browser keeps every address
    // in its history, and may send it to its maker. They travel in the state of the history entry, which stays in this tab.
    if (page === 'search' || page === 'alike') return `#/${page}`;
    if (page === 'home') return '#/';
    // A place that leaves no trace (traceless): only its neutral id; the folders inside stay out of every history.
    if (page === 'files' && this.tracelessRoot(root)) return `#/${encodeURIComponent(root)}`;
    return page === 'files' ? `#/${[root, ...path.split('/').filter(Boolean)].map(encodeURIComponent).join('/')}` : `#/${page}`;
  }

  // Where this is, in full. The address leaves out what may not stand in a history, so two places can share one.
  spot() { return JSON.stringify(this.place); }

  readAddress() {
    clearTimeout(this.typing);
    const [first, ...rest] = location.hash.replace(/^#\//, '').split('/').map(part => { try { return decodeURIComponent(part); } catch { return ''; } });
    const kept = history.state || {}, before = this.place;
    if (first === 'search' && typeof kept.text === 'string' && kept.text) this.place = {page: 'search', root: this.place.root || this.roots[0].id, path: '', text: kept.text, inside: ''};
    else if (first === 'alike' && typeof kept.root === 'string' && typeof kept.path === 'string') this.place = {page: 'alike', root: kept.root, path: kept.path};
    else if (first === 'search' || first === 'alike') this.place = this.several() ? {page: 'home', root: this.roots[0].id, path: ''} : {page: 'files', root: this.roots[0].id, path: ''};
    else if (PAGES[first]) this.place = {page: first, root: this.place.root || this.roots[0].id, path: ''};
    else if (!first && this.several()) this.place = {page: 'home', root: this.roots[0].id, path: ''};
    else if (this.tracelessRoot(first)) {  // an old address with folders in it: not followed, and taken out of the history
      this.place = {page: 'files', root: first, path: ''};
      if (rest.some(Boolean)) history.replaceState({}, '', `#/${encodeURIComponent(first)}`);
    }
    else {
      // A place that is not here (also a traceless one while it is closed): its folders do not stay in the history either.
      if (!this.roots.some(root => root.id === first) && rest.some(Boolean)) history.replaceState({}, '', '#/');
      this.place = {page: 'files', root: (this.roots.find(root => root.id === first) || this.roots[0]).id, path: this.roots.some(root => root.id === first) ? rest.filter(Boolean).join('/') : ''};
    }
    // Back or forward to another search text is another question too: begin again with everything, as search() does.
    if (this.place.page === 'search' && this.place.text !== before.text) Object.assign(this, {also: new Set(), only: 'all', wider: false});
    $('#global-search').value = this.place.text || '';
  }

  moveTo(place, replace = false) {
    clearTimeout(this.typing);  // what was being typed does not call anyone back from where they go now
    this.place = place;
    const kept = place.page === 'search' ? {text: place.text} : place.page === 'alike' ? {root: place.root, path: place.path} : {};
    if (place.page === 'files' && this.tracelessRoot(place.root)) replace = true;  // no history entry per folder in it
    if (replace || this.address() !== location.hash || JSON.stringify(kept) !== JSON.stringify(history.state || {})) history[replace ? 'replaceState' : 'pushState'](kept, '', this.address());
    this.sidebar(false);
    if (place.page !== 'search') $('#global-search').value = '';
    this.view.clear();
    return this.refresh();
  }

  go(root, path) { return this.moveTo({page: 'files', root, path}); }

  // With one storage place there is nothing to choose, and its files are the start.
  several() { return this.roots.length > 1; }

  goHome() { return this.several() ? this.moveTo({page: 'home', root: this.roots[0].id, path: ''}) : this.go(this.roots[0].id, ''); }

  goPage(page) { return this.moveTo({page, root: this.place.root, path: ''}); }

  search(value) {
    clearTimeout(this.typing);
    const text = value.trim(), {page, root, path} = this.place;
    $('#global-search').value = value;
    if (!text) return page !== 'search' ? null : this.place.home ? this.goHome() : this.go(root, this.place.from || '');
    if (page === 'search' && text === this.place.text) return null;
    // Another text is another question: begin again with everything (every search page has the same address, so refresh does not).
    Object.assign(this, {also: new Set(), only: 'all', wider: false});
    const started = page === 'search' ? {from: this.place.from, inside: this.place.inside, home: this.place.home, start: this.place.start} : {from: page === 'files' ? path : '', inside: '', home: page === 'home', start: page};
    return this.moveTo({page: 'search', root, path: '', text, ...started}, page === 'search');
  }

  // ---- what is on the screen ------------------------------------------------------------------------------------

  // Loads the place again. The files on the screen stay until the new ones are there.
  refresh() { return this.arriving = this.arrive(); }

  async arrive() {
    const round = ++this.round, {page} = this.place, where = this.spot(), elsewhere = where !== this.shown;
    if (elsewhere) closeMenu();  // it was about something in the place before
    this.loading = true;
    // On the way somewhere else, what still stands on the screen is of the place before: to look at, not to press.
    if (elsewhere) { Object.assign(this, {only: 'all', wider: false, writable: false}); this.hand.show(false); }
    else { this.writable = this.may; this.hand.show(this.canWrite()); }  // back before one got there: all of it is alive again at once
    $('#main-content').inert = elsewhere;
    this.navigation();
    const waiting = !elsewhere || (page === 'search' && this.shown?.includes('"search"')) ? null : setTimeout(() => { if (round === this.round) this.showState('loading'); }, 180);
    try {
      const result = await this.load(page);
      if (round !== this.round) return;
      this.found = result.entries;
      this.leading = result.first;
      Object.assign(this, {next: result.next ?? null, further: result.further, counts: result.counts});
      this.kinds(page);
      this.total = page === 'files' || page === 'trash' ? result.total : page === 'search' ? this.groups ? this.entries.length : this.counts[this.only] ?? this.entries.length : this.entries.length;
      this.writable = this.may = result.root?.writable;
      this.heading(result);
      this.loaded = Date.now();
      // What was chosen in another place is not chosen here, whichever way one walked (links, the back button).
      if (where !== this.shown) { this.shown = where; this.view.forget(); scrollTo(0, 0); }
      this.render();
      setTimeout(() => this.lookAgain());
    } catch (error) {
      if (round !== this.round) return;
      // A place that is not there any more (a traceless one that was closed): no error, the places again and home.
      if (error.code === 'unknown_root') {
        await this.placesAgain();
        // Somebody else already moved on (another question about the places did): no error over the new page.
        if (round !== this.round || !this.roots.length) return;
        if (!this.roots.some(root => root.id === this.place.root)) return this.goHome();
      }
      this.showProblem(error);
    } finally { clearTimeout(waiting); if (round === this.round) { $('#main-content').inert = false; this.loading = false; } }
  }

  // The places as the server has them now: one that leaves no trace comes and goes while this screen is open.
  // Asked once at a time: coming back fires both focus and visibility, and a screen behind the login door would pile them up.
  // Who asks while an answer is on its way gets a new one after it: the one under way may be older than the question.
  placesAgain() {
    if (this.asking) return this.next ??= this.asking.then(() => { this.next = null; return this.placesAgain(); });
    return this.asking = this.askPlaces().finally(() => { this.asking = null; });
  }

  async askPlaces() {
    let known;
    try { known = await api.get('bootstrap'); } catch { return false; }
    const before = this.roots.map(root => `${root.id}:${root.traceless ? 1 : 0}`).join();
    if (known.roots.map(root => `${root.id}:${root.traceless ? 1 : 0}`).join() === before) return false;
    this.roots = known.roots;
    this.hand.only(this.roots);
    this.buildRoots();
    if (!this.roots.length) { ++this.round; this.showProblem(new Error(t('No folder has been prepared for you yet. Ask the administrator.'))); return true; }
    const gone = !this.roots.some(root => root.id === this.place.root), {page, home} = this.place;
    // Only a page inside the place that went has to leave it; Recent, Trash, Shared and a search everywhere stay.
    if (gone && (page === 'files' || page === 'alike' || (page === 'search' && !home))) await this.goHome();
    else { if (gone) this.place.root = this.roots[0].id; if (gone || page === 'home') await this.refresh(); }
    return true;
  }

  // As much of a folder as was on the screen, in pages: a refresh may not leave out, and so let go of, what was chosen.
  async listing(question, wanted) {
    const result = await api.get('list', {...question, limit: Math.min(500, wanted)});
    while (result.entries.length < Math.min(wanted, result.total)) {
      const next = await api.get('list', {...question, offset: result.entries.length, limit: Math.min(500, wanted - result.entries.length)});
      if (!next.entries.length) break;
      result.entries.push(...next.entries);
    }
    return result;
  }

  // The server says how long a page of answers is; a refresh brings back as many as were on the screen.
  async answers(wanted) {
    const result = await api.get('search', this.question({overview: this.only === 'all', limit: Math.min(500, Math.max(200, wanted))}));
    const known = new Set(result.entries.map(keyOf));
    while (this.only !== 'all' && result.next !== null && result.entries.length < wanted) {
      const more = await api.get('search', this.question({offset: result.next, limit: Math.min(500, wanted - result.entries.length)}));
      if (!more.entries.length) break;
      result.entries.push(...more.entries.filter(entry => !known.has(keyOf(entry)) && known.add(keyOf(entry))));
      Object.assign(result, {next: more.next, further: more.further, counts: more.counts});
    }
    return result;
  }

  load(page) {
    const {show_hidden, sort, direction} = this.settings.values, {root, path, text, inside} = this.place;
    if (page === 'files') return this.listing({root, path, show_hidden, sort, direction}, Math.max(200, this.spot() === this.shown ? this.entries.length : 0));
    if (page === 'home') return Promise.resolve({entries: []});
    if (page === 'alike') return api.get('alike', {root, path});
    if (page === 'search') return this.answers(this.spot() === this.shown && this.only !== 'all' ? this.entries.length : 0);
    return api.get(PAGES[page].list).then(({entries, total}) => ({total, entries: page === 'trash'
      ? entries.map(entry => ({...entry, path: entry.original_path, kind: entry.is_dir ? 'folder' : 'file', extension: entry.is_dir ? '' : (entry.name.match(/\.[^.]+$/) || [''])[0].toLowerCase(), trash: true}))
      : entries.map(entry => (page === 'shared' ? {...entry, shared: true, id: entry.token} : entry))}));
  }

  // Another place to look in is another answer: begin again with some of every kind.
  lookIn(inside) { this.place.inside = inside; Object.assign(this, {only: 'all', wider: false}); this.refresh(); }

  // Where a question looks, on a line of its own above what is shown of it: everywhere, a collection, or where one came from.
  whereabouts() {
    const {page, from, home, start} = this.place, here = page === 'search' && !home && start === 'files';
    const places = [['', t('Everywhere'), 'search'], ...this.collections.map(({label}, index) => [`in:${index}`, label, 'image']),
      ...(here && this.several() ? [['root', this.rootOf(this.place).label, 'folder']] : []), ...(here && from ? [['folder', from.split('/').at(-1), 'folder']] : [])];
    $('#where-filter').hidden = page !== 'search' || places.length < 2;
    $('#where-filter').replaceChildren(...places.map(([value, label, symbol]) => {
      const button = element('button', 'where', label);
      button.prepend(icon(symbol));
      button.setAttribute('aria-pressed', String(value === (this.place.inside || '')));
      button.addEventListener('click', () => this.lookIn(value));
      return button;
    }));
  }

  question(more) {
    const collection = this.collections[this.place.inside?.match(/^in:(\d+)$/)?.[1]];
    const {root, text, inside} = collection ? {...this.place, root: collection.root} : this.place, off = KINDS.filter(kind => !this.settings.values[`find_${kind}`] && !this.also?.has(kind));
    return {q: text, show_hidden: this.settings.values.show_hidden, without: off.join(',') || null, root: inside ? root : null, path: collection ? collection.path : inside === 'folder' ? this.place.from : null, kind: this.only === 'all' ? null : this.only, further: this.wider, ...more};
  }

  // Photos and documents among each other are hard to look through; with one tap there is only one of them.
  kinds(page) {
    const kind = entry => entry.sort || 'documents', labels = {photos: t('Photos'), images: t('Pictures'), documents: t('Documents'), chats: t('Chats'), web: t('Web pages'), folders: t('Folders')};
    const search = page === 'search', sum = name => (search ? this.counts[name] || 0 : this.found.filter(entry => kind(entry) === name).length);
    const choose = name => { this.only = name; this.wider = false; this.view.forget(); if (search) { this.entries = []; this.refresh(); } else { this.kinds(page); this.total = this.entries.length; this.render(); } };
    const counted = KINDS.map(name => [name, labels[name], sum(name)]).filter(([, , count]) => count);
    const off = search ? KINDS.filter(name => !this.settings.values[`find_${name}`] && !this.also.has(name)) : [];
    const useful = ['search', 'recent', 'starred'].includes(page) && (counted.length > 1 || off.length > 0);
    if (counted.length > 1) counted.unshift(['all', t('Everything'), counted.reduce((all, [, , count]) => all + count, 0)]);
    if (!counted.some(([name]) => name === this.only)) this.only = 'all';
    this.entries = search || this.only === 'all' ? this.found : this.found.filter(entry => kind(entry) === this.only);
    this.groups = null;
    if (search && this.only === 'all' && counted.length > 2) {  // folders that are called so, then what the question is about most
      const order = ['folders', ...(this.leading === 'documents' ? ['documents', 'photos'] : ['photos', 'documents']), 'images', 'chats', 'web'];
      const most = {folders: 2, photos: 12, documents: 8}, sorted = order.map(name => [name, this.found.filter(entry => kind(entry) === name)]).filter(([, some]) => some.length);
      this.entries = sorted.flatMap(([name, some]) => some.slice(0, most[name] || 6));
      this.groups = sorted.map(([name, some]) => ({title: labels[name], count: Math.min(some.length, most[name] || 6), more: sum(name) > (most[name] || 6) && {label: t`All ${sum(name).toLocaleString(LOCALE)}`, run: () => { choose(name); scrollTo(0, 0); }}}));
    }
    $('#kind-filter').hidden = !useful;
    $('#kind-filter').replaceChildren(...(useful ? counted : []).map(([name, label, count]) => {
      const button = element('button', 'kind', label);
      button.append(element('span', '', count.toLocaleString(LOCALE)));
      button.setAttribute('aria-pressed', String(name === this.only));
      button.addEventListener('click', () => choose(name));
      return button;
    }), ...off.map(name => {  // left out by the settings; one tap looks there too, for this question
      const button = element('button', 'kind off', labels[name]);
      button.prepend(icon('plus'));
      button.title = t`Look in ${labels[name]} too`;
      button.addEventListener('click', () => { this.also.add(name); this.refresh(); });
      return button;
    }));
  }

  renamePlace() {
    const root = this.rootOf(this.place);
    askName({title: t('Change the name'), eyebrow: t('Only in Loci; the folder itself keeps its name'), initial: root.label, submit: t('Change'), run: async name => {
      const {label} = await api.post('name', {root: root.id, name});
      root.label = label;
      this.buildRoots();
      this.refresh();
      toast(t`This is called ${label} from now on`);
    }});
  }

  render() {
    $('.file-toolbar').hidden = this.place.page === 'home';
    if (this.place.page === 'home') { this.overview(); return; }
    this.showState(this.entries.length ? 'files' : 'empty');
    this.view.render(this.entries, {view: this.settings.values.view, groups: this.groups, thumbnails: this.thumbnails, where: this.place.page !== 'files', rootLabel: id => this.rootOf({root: id})?.label || id});
    $('#load-more').hidden = this.groups || this.place.page === 'trash' || (this.place.page === 'search' ? this.next === null : this.entries.length >= this.total);
    $('#load-more-count').textContent = plural(this.total - this.entries.length, t('more'), t('more'));
    $('#look-further').hidden = this.place.page !== 'search' || !this.further || this.next !== null || Boolean(this.groups) || !this.entries.some(entry => entry.sort === 'photos');
  }

  overview() {
    const {all, hidden} = this.places(), shown = all.filter(root => !hidden.has(root.id)), places = shown.length ? shown : all;
    this.view.render([], {groups: null});  // the groups of a search before would otherwise be drawn without their files
    $('#file-area').replaceChildren(placeCards(places, root => this.go(root.id, '')));
    this.showState('files');
    $('#load-more').hidden = $('#look-further').hidden = true;
    $('#status-text').textContent = plural(places.length, t('folder'), t('folders'));
  }

  // The end of the list is only told about when it comes into view. When it did while something was still loading, or stayed
  // there, nobody would say so again: look once more. Only after something came: without a connection this would go on by
  // itself, as fast as the phone can fail. Then the button is there, and the next scroll.
  lookAgain() { this.end.unobserve($('#load-more')); this.end.observe($('#load-more')); }

  async more(limit = 200) {
    if (this.loading || this.groups) return;
    if (this.place.page === 'search') { this.onward(); return; }
    if (this.place.page !== 'files' || this.entries.length >= this.total) return;
    this.loading = true;
    const round = this.round, {show_hidden, sort, direction} = this.settings.values, {root, path} = this.place;
    try {
      const result = await api.get('list', {root, path, show_hidden, sort, direction, offset: this.entries.length, limit});
      if (round !== this.round) return;
      this.entries.push(...result.entries);
      this.total = result.entries.length ? result.total : this.entries.length;
      this.render();
      setTimeout(() => this.lookAgain());
    } catch (error) { failed(error); } finally { if (round === this.round) this.loading = false; }
  }

  // Of a question it is what is shown: the answer itself has no end. Of a very large folder, as much as goes at once.
  complete(count) { return count > 0 && count >= Math.min(MOST, this.place.page === 'files' ? Math.max(this.total || 0, this.entries.length) : this.entries.length); }

  // Everything means everything in this folder, also what has not come to the screen yet.
  async chooseAll() {
    const trash = this.place.page === 'trash';  // there the keys choose, and Put back takes them all
    if (!trash && !this.choosable()) return;
    const round = this.round, {choosing} = this.view, wait = this.place.page === 'files' && this.entries.length < Math.min(MOST, this.total);
    if (wait) this.view.none();  // until everything is there nothing is chosen: a key pressed meanwhile acts on nothing
    while (this.place.page === 'files' && this.entries.length < Math.min(MOST, this.total)) {
      const before = this.entries.length;
      if (this.loading) await new Promise(resolve => setTimeout(resolve, 60)); else { await this.more(500); if (this.entries.length === before) break; }
      if (round !== this.round) return;
    }
    if (choosing && !this.view.choosing) return;  // stopped meanwhile
    if (this.entries.length) this.view.all(MOST, !trash);
    if (this.entries.length > MOST || (this.place.page === 'files' && this.total > MOST)) toast(t`The first ${MOST.toLocaleString(LOCALE)} are chosen; more cannot go at once`);
  }

  // The trash, the links and a place that leaves no trace go one thing at a time.
  choosable() { return !['home', 'trash', 'shared'].includes(this.place.page) && !(this.place.page === 'files' && this.tracelessRoot(this.place.root)); }

  // The next results of a question. One that moved up in the meantime is not shown twice.
  async onward() {
    if (this.next === null) return;
    this.loading = true;
    const round = this.round;
    try {
      const result = await api.get('search', this.question({offset: this.next}));
      if (round !== this.round) return;
      const known = new Set(this.entries.map(keyOf));
      this.entries.push(...result.entries.filter(entry => !known.has(keyOf(entry))));
      Object.assign(this, {next: result.next, further: result.further, counts: result.counts});
      this.total = result.next === null ? this.entries.length : this.counts[this.only] ?? this.total;
      this.render();
      setTimeout(() => this.lookAgain());
    } catch (error) { failed(error); } finally { if (round === this.round) this.loading = false; }
  }

  // After the photos that fit come those that fit less well, as far as someone wants to walk.
  async lookFurther() {
    if (this.loading) return;
    this.wider = true;
    this.next = Math.max(0, this.entries.length - 20);
    await this.onward();
  }

  showState(name) {
    const parts = {loading: '#loading-state', empty: '#empty-state', problem: '#error-state', files: '#file-area'};
    Object.entries(parts).forEach(([key, selector]) => { $(selector).hidden = key !== name; });
    if (name !== 'empty') return;
    const search = [t`Nothing found for ‘${this.place.text}’`, t('Every word has to occur somewhere: in the name, the folder or the text. Try one fewer.')];
    const [title, copy] = this.place.page === 'search' ? search : PAGES[this.place.page]?.empty || [t('There is room here'), t('Make something new or drag your files here.')];
    $('#empty-title').textContent = title;
    $('#empty-copy').textContent = this.place.page === 'files' && !this.canWrite() ? t('This folder is empty.') : copy;
    $('#empty-new').hidden = !this.canWrite();
  }

  showProblem(error) {
    this.showState('problem');
    $('#load-more').hidden = $('#look-further').hidden = true;
    $('#error-copy').textContent = error.message || t('Something went wrong.');
    this.shown = null;
  }

  heading(result) {
    const {page, path, text} = this.place, special = PAGES[page];
    const trail = page === 'files' ? result.breadcrumbs : [], walk = trail.length && this.several() ? [{name: t('My files'), home: true}, ...trail] : trail;
    $('#breadcrumbs').replaceChildren(...(walk.length > 1 ? walk : []).flatMap((item, index) => {
      const button = element('button', '', item.name);
      button.addEventListener('click', () => (item.home ? this.goHome() : this.go(this.place.root, item.path)));
      if (index === walk.length - 1) button.setAttribute('aria-current', 'page');
      return index ? [icon('chevron'), button] : [button];
    }));
    const title = page === 'home' ? t('My files') : page === 'files' ? (this.tracelessRoot(this.place.root) ? trail[0].name : trail.at(-1).name) : page === 'search' ? `‘${text}’` : page === 'alike' ? t`Like ${path.split('/').at(-1)}` : special.title;
    $('#page-title').textContent = title;
    document.title = `${title} · Loci`;
    const found = t`${plural(page === 'search' ? Object.values(this.counts).reduce((all, count) => all + count, 0) : this.found.length, t('file'), t('files'))} found. ${INDEX_NOTES[result.index] || ''}`;
    $('#page-subtitle').textContent = page === 'home' ? t('Everything in its place.') : page === 'files' ? (result.root.writable ? t('Everything in its place.') : result.root.mirror ? t('Another program keeps this folder. You can look and copy here, not change.') : t('Read-only: look and download, change nothing.')) : page === 'search' ? found : page === 'alike' ? t('Looks like it or is about the same, best first.') : special.copy;
    this.whereabouts();
    if (page === 'trash') $('#trash-count').textContent = this.total || '';
    $('#rename-place').hidden = page !== 'files' || path !== '' || !this.user.admin;
    $('#empty-trash').hidden = page !== 'trash' || !this.entries.length;
    $('#new-folder').hidden = !this.canWrite();
    $('#sort-box').hidden = page !== 'files';
    document.querySelectorAll('[data-action="upload"]').forEach(button => { button.disabled = !this.canWrite(); });
    this.hand.show(this.canWrite());
  }

  navigation() {
    const mark = (button, on) => { button.classList.toggle('active', on); if (on) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current'); };
    document.querySelectorAll('[data-page]').forEach(button => mark(button, button.dataset.page === this.place.page));
    document.querySelectorAll('[data-root]').forEach(button => mark(button, this.place.page === 'files' && button.dataset.root === this.place.root));
    mark($('.mobile-nav [data-action="home"]'), ['home', 'files'].includes(this.place.page));
  }

  // The order and what is left out are of this person; a new place comes last.
  places() {
    const {order, hidden} = this.settings.values.places, place = root => { const at = order.indexOf(root.id); return at < 0 ? order.length : at; };
    return {all: [...this.roots].sort((one, two) => place(one) - place(two)), hidden: new Set(hidden)};
  }

  buildRoots() {
    const {all, hidden} = this.places();
    $('#order-places').hidden = this.roots.length < 2;
    $('#order-places').setAttribute('aria-pressed', String(Boolean(this.arranging)));
    $('#root-nav').classList.toggle('arranging', Boolean(this.arranging));
    if (this.arranging) { $('#root-nav').replaceChildren(...all.map(root => this.arrangeRow(root, hidden.has(root.id)))); return; }
    $('#root-nav').replaceChildren(...all.filter(root => !hidden.has(root.id)).map(root => {
      const button = element('button', 'nav-item');
      button.dataset.root = root.id;
      button.append(icon('folder'), element('span', '', root.label));
      if (!root.writable) { button.append(icon('lock')); button.title = t('Read-only'); }
      button.addEventListener('click', () => this.go(root.id, ''));
      // Files can be dropped on a storage place in the sidebar as well.
      button.addEventListener('dragover', event => { if (root.writable && event.dataTransfer.types.includes('application/x-loci-items')) event.preventDefault(); });
      button.addEventListener('drop', event => { const items = event.dataTransfer.getData('application/x-loci-items'); if (items) { event.preventDefault(); this.transfer(JSON.parse(items), root.id, ''); } });
      return button;
    }));
    this.navigation();
  }

  // A row to take by its grip, with a finger, a mouse or the arrow keys, and an eye to leave it out.
  arrangeRow(root, hidden) {
    const row = element('div', 'nav-item arrange-row'), grip = element('button', 'icon-button grip'), eye = element('button', 'icon-button');
    row.dataset.place = root.id;
    row.classList.toggle('left-out', hidden);
    grip.append(icon('grip'));
    grip.setAttribute('aria-label', t`Move ${root.label}; use the arrow keys or drag`);
    eye.append(icon(hidden ? 'eye-off' : 'eye'));
    eye.setAttribute('aria-label', hidden ? t`Show ${root.label} in the sidebar` : t`Leave ${root.label} out of the sidebar`);
    eye.addEventListener('click', () => { row.classList.toggle('left-out'); this.keepPlaces(); this.buildRoots(); });
    grip.addEventListener('keydown', event => {
      const other = event.key === 'ArrowUp' ? row.previousElementSibling : event.key === 'ArrowDown' ? row.nextElementSibling : null;
      if (!other) return;
      event.preventDefault();
      if (event.key === 'ArrowUp') other.before(row); else other.after(row);
      grip.focus();
      this.keepPlaces();
    });
    grip.addEventListener('pointerdown', event => {
      event.preventDefault();
      grip.setPointerCapture(event.pointerId);
      row.classList.add('held');
      // The others move around this row. Taking the row itself out of the page, even for a moment, would let go of the finger.
      const move = ({clientY}) => {
        const before = row.previousElementSibling, after = row.nextElementSibling, middle = node => { const box = node.getBoundingClientRect(); return box.top + box.height / 2; };
        if (before && clientY < middle(before)) row.after(before); else if (after && clientY > middle(after)) row.before(after);
        const sidebar = $('#sidebar').getBoundingClientRect();
        if (clientY > sidebar.bottom - 60) $('#sidebar').scrollBy(0, 12); else if (clientY < sidebar.top + 60) $('#sidebar').scrollBy(0, -12);
      };
      const drop = () => { grip.removeEventListener('pointermove', move); row.classList.remove('held'); this.keepPlaces(); };
      grip.addEventListener('pointermove', move);
      grip.addEventListener('lostpointercapture', drop, {once: true});
    });
    row.append(grip, element('span', '', root.label), eye);
    return row;
  }

  keepPlaces() {
    const rows = [...document.querySelectorAll('#root-nav [data-place]')];
    this.settings.update({places: {order: rows.map(row => row.dataset.place), hidden: rows.filter(row => row.classList.contains('left-out')).map(row => row.dataset.place)}});
    if (this.place.page === 'home') this.render();
  }

  selectionChanged(chosen) {
    const count = chosen.length, choosable = this.choosable() && !chosen.some(entry => entry.traceless);
    $('#item-count').textContent = count ? t`${count.toLocaleString(LOCALE)} chosen` : plural(this.total || 0, t('item'), t('items'));
    $('#status-text').textContent = $('#item-count').textContent;
    if (!count && this.groups) $('#item-count').textContent = '';  // how many there are is said above, for each kind
    const bar = choosable && (this.view.choosing || count > 1);
    $('#choose-start').hidden = bar || !choosable || !this.entries.length;
    $('#selection-bar').hidden = !bar;
    document.body.classList.toggle('with-bar', bar);
    if (bar) {
      const writable = count > 0 && chosen.every(entry => entry.writable);
      $('#selection-count').textContent = count.toLocaleString(LOCALE);
      $('#choose-all').setAttribute('aria-pressed', String(this.complete(count)));
      document.querySelectorAll('#selection-bar [data-needs="write"]').forEach(button => { button.disabled = !writable; });
      document.querySelectorAll('#selection-bar [data-selection]:not([data-needs])').forEach(button => { button.disabled = !count; });
      if (!this.somewhere()) $('#selection-bar [data-selection="copy-to"]').disabled = true;
    }
    if (this.settings.values.inspector) showDetails(chosen, {thumbnails: this.thumbnails, root: chosen[0] && this.rootOf(chosen[0]), run: (name, entry) => this.act(name, entry)});
  }

  settingsChanged(changed) {
    clearTimeout(this.saving);
    this.pending = {...this.pending, ...changed};
    this.saving = setTimeout(() => { const values = this.pending; this.pending = {}; api.put('settings', values).then(() => { if (values.language) choose(values.language); }).catch(failed); }, 300);
    if (changed.inspector) this.selectionChanged(this.view.chosen());
    if (changed.view) this.render();
    if (this.place.page === 'search' && Object.keys(changed).some(key => key.startsWith('find_'))) this.refresh();
    if ('sort' in changed || 'direction' in changed || 'show_hidden' in changed) this.refresh();
  }

  sortBy(sort) {
    if (this.place.page !== 'files') return;
    const {sort: now, direction} = this.settings.values;
    this.settings.update({sort, direction: sort === now && direction === 'asc' ? 'desc' : 'asc'});
  }

  // ---- what you do with files -----------------------------------------------------------------------------------

  open(entry) {
    if (entry.trash) return;
    if (entry.kind === 'folder') this.go(entry.root, entry.path);
    // JSON is more often something to read (a conversation, most of all) than to write.
    else if (entry.editable && entry.extension !== '.json') this.edit(entry);
    else if (entry.kind === 'file') this.preview.open(entry);
  }

  look(entry) { if (entry.kind === 'folder') this.open(entry); else if (!entry.trash) this.preview.open(entry); }

  // Two quick taps are one request: the second may not open what the first has already closed again.
  async edit(entry) {
    if (this.opening) return;
    this.opening = true;
    const began = this.spot();
    try {
      const found = await api.get('document', {root: entry.root, path: entry.path});
      if (began === this.spot()) this.editor.open(found);
    } catch (error) { failed(error); } finally { this.opening = false; }
  }

  // Is there a folder at all that can receive something?
  somewhere() { return this.roots.some(root => root.writable && !root.traceless); }

  closeDetails() { this.settings.update({inspector: false}); if (this.view.finger && !this.view.choosing) this.view.clear(); }

  menu(entry, event) {
    if (!entry) return;
    const all = this.view.chosen(), chosen = all.includes(entry) ? all : [entry];
    openMenu(entry, chosen.length, event, {writable: chosen.every(item => item.writable), starred: chosen.every(item => item.favorite), somewhere: this.somewhere(), sharing: this.user.sharing, alike: this.alike && entry.kind === 'file', reads: entry.reads, where: this.place.page !== 'files', complete: this.complete(chosen.length)}, name => this.act(name, entry));
  }

  // The folder is fixed when one asks for files, not when they come.
  chooseUpload(input) { if (!this.canWrite()) return; this.into = {...this.place}; $(input).click(); }

  spaceMenu(event) {
    if (this.place.page !== 'files' || this.tracelessRoot(this.place.root)) return;
    event.preventDefault();
    const items = FOLDER_MENU({writable: this.canWrite(), held: this.hand.items.length > 0, some: this.entries.length > 0 && !this.complete(this.view.selected.size)});
    const run = {'new-folder': () => this.make('folder'), upload: () => this.chooseUpload('#file-input'), paste: () => this.placeHand(), 'choose-all': () => this.chooseAll(), refresh: () => this.refresh()};
    openMenu({name: $('#page-title').textContent}, 1, event, {items}, name => run[name]());
  }

  act(name, entry) {
    const chosen = this.view.chosen();
    const all = chosen.includes(entry) ? chosen : [entry].filter(Boolean);
    if (entry?.trash && !['restore', 'up'].includes(name)) { if (['trash', 'delete-trash'].includes(name)) this.deleteForGood(all); return; }
    if (entry?.shared && all.length > 1) return;  // it is about the links here, not about the files behind them
    if (entry?.shared && name === 'trash') { this.revoke(entry); return; }
    if (entry?.shared && !['open', 'preview', 'reveal', 'share', 'revoke', 'up'].includes(name)) return;
    if (entry?.traceless && !['open', 'preview', 'download', 'reveal', 'up'].includes(name)) return;  // to look at only
    const run = {
      open: () => this.open(entry), preview: () => this.look(entry), download: () => this.download(all), pdf: () => filePdf(entry, this.settings.values.accent),
      reading: () => this.reading.open(entry), reveal: () => this.go(entry.root, parentOf(entry.path)), alike: () => this.moveTo({page: 'alike', root: entry.root, path: entry.path}), favorite: () => this.star(all), rename: () => this.rename(entry), share: () => this.share.open(entry), revoke: () => this.revoke(entry), photo: () => this.photo.open(entry),
      choose: () => this.view.pick(entry), 'choose-all': () => this.chooseAll(), details: () => { if (!chosen.includes(entry)) this.view.show(entry); this.settings.update({inspector: true}); }, 'copy-to': () => this.elsewhere(all, true),
      copy: () => this.pickUp(all, true), cut: () => this.pickUp(all, false), paste: () => this.placeHand(), move: () => this.elsewhere(all), trash: () => this.trash(all),
      restore: () => this.restore(all), up: () => { if (this.place.page !== 'files') return; if (this.place.path) this.go(this.place.root, parentOf(this.place.path)); else if (this.several()) this.goHome(); },
    };
    run[name]?.();
  }

  // One file comes as it is; a folder, or several things, as one ZIP.
  async download(entries) {
    if (entries.length < 2) { if (entries[0]) download(api.downloadUrl(entries[0]), entries[0].name); return; }
    try {
      const {ticket} = await api.post('selection', {items: entries.map(({root, path}) => ({root, path}))});
      download(api.selectionUrl(ticket), '');
      toast(t`${entries.length.toLocaleString(LOCALE)} items come as one ZIP`);
    } catch (error) { failed(error); }
  }

  // Runs something that changes files, shows the result, and offers the way back when the server gave one.
  async change(request, message) {
    const began = this.spot();
    try {
      const result = await request;
      this.undo = result.undo || null;
      toast(message(result), {error: Boolean(result.failed), action: this.undo ? {label: t('Undo'), run: () => this.takeBack(result.undo)} : null});
      if (began === this.spot()) this.view.clear();  // what is chosen in another place by now is not about this
      await this.refresh();
      return result;
    } catch (error) {
      if (error.undo) toast(error.message, {action: {label: t('Undo'), run: () => this.takeBack(error.undo)}});
      else failed(error);
      await this.refresh();
      return null;
    }
  }

  async takeBack(id) {
    this.undo = null;
    try { await api.post('undo', {id}); toast(t('Undone')); } catch (error) { failed(error); }
    await this.refresh();
    this.countTrash();
  }

  countTrash() { api.get('trash').then(({total}) => { $('#trash-count').textContent = total || ''; }).catch(() => {}); }

  async new() {
    while (this.loading) await this.arriving;  // pressed on the way: it is about where one arrives
    if (!this.canWrite()) await this.go((this.roots.find(root => root.writable) || this.roots[0]).id, '');
    if (this.canWrite()) showDialog($('#new-dialog'));
  }

  make(kind) {
    const folder = kind === 'folder', {root, path} = this.place;
    askName({title: folder ? t('New folder') : DOCUMENTS[kind], initial: folder ? t('New folder') : `${t('New document')}.${kind}`, submit: t('Create'), run: async name => {
      const made = await api.post(folder ? 'folders' : 'documents', {root, path, name: folder || name.toLowerCase().endsWith(`.${kind}`) ? name : `${name}.${kind}`});
      if (folder) this.change(Promise.resolve(made), () => t`Folder ‘${made.name}’ was made`);
      else { await this.refresh(); this.edit(made); }
    }});
  }

  rename(entry) {
    askName({title: t('Rename'), eyebrow: entry.kind === 'folder' ? t('Folder') : t('File'), initial: entry.name, submit: t('Rename'), run: async name => {
      const result = await api.post('rename', {root: entry.root, path: entry.path, name});
      if (result.undo) this.change(Promise.resolve(result), () => t`Is now called ‘${name}’`);
    }});
  }

  async star(entries) {
    const enabled = !entries.every(entry => entry.favorite);
    try { for (let at = 0; at < entries.length; at += 8) await Promise.all(entries.slice(at, at + 8).map(entry => api.post('favorite', {...refer(entry), enabled}))); toast(enabled ? t('Added to your favourites') : t('Taken from your favourites')); } catch (error) { failed(error); }
    this.refresh();
  }

  async revoke(entry) {
    if (!await confirmAction(t('Revoke the share link?'), t`The link to ${entry.name} will no longer work. The file stays.`, t('Revoke the link'))) return;
    this.change(api.post('shares/revoke', {token: entry.token}), () => t('The link no longer works'));
  }

  async trash(entries) {
    const done = await this.change(api.post('trash', {items: entries.map(refer)}), () => (entries.length === 1 ? t`‘${entries[0].name}’ is in the trash` : t`${entries.length} items are in the trash`));
    if (done) this.countTrash();
  }

  restore(entries) {
    return this.change(this.oneByOne('restore', entries), result => (result.failed ? this.partly(result) : entries.length === 1 ? t`‘${entries[0].name}’ is back in its place` : t`${entries.length} items are back in their place`));
  }

  async deleteForGood(entries) {
    const title = entries.length === 1 ? t`Erase ${entries[0].name} for good?` : t`Erase ${entries.length} items for good?`;
    if (await confirmAction(title, t('The kept versions go as well. Loci cannot undo this.'), t('Erase for good'))) this.change(this.oneByOne('delete-trash', entries), result => (result.failed ? this.partly(result) : t('Erased for good')));
  }

  // What lies in the trash goes by itself, each with its own outcome: one that cannot go does not stop the rest.
  async oneByOne(action, entries) {
    let result = {}, failed = 0, problem;
    for (const entry of entries) try { result = await api.post(action, {id: entry.id}); } catch (error) { failed += 1; problem = error; }
    if (failed === entries.length) throw problem;
    return entries.length === 1 ? result : failed ? {failed, done: entries.length - failed, why: problem.message} : {};
  }

  partly({failed, done, why}) { return t`${done} done, ${failed} not: ${why}`; }

  // Asked at this moment, and of everything: what goes for good is not only what stands on the screen.
  async emptyTrash() {
    let goes, agreement;
    try { ({goes, agreement} = await api.get('trash')); } catch (error) { failed(error); return; }
    if (await confirmAction(t('Empty the trash?'), t`${plural(goes, t('item goes'), t('items go'))} for good, with the kept versions. Loci cannot undo this.`, t('Erase everything'))) this.change(api.post('empty-trash', {agreement}), ({removed}) => t`${plural(removed, t('item'), t('items'))} erased`);
  }

  pickUp(entries, copy) { if (entries.some(entry => entry.traceless)) return; if (entries.length) { this.hand.take(entries, copy); this.hand.show(this.canWrite()); this.view.clear(); } }

  async placeHand() {
    if (!this.hand.items.length || !this.canWrite()) return;
    const {root, path} = this.place, {items} = this.hand;
    if (await this.transfer(items, root, path, this.hand.copy) && this.hand.items === items) this.hand.empty();
  }

  async elsewhere(entries, copy = false) {
    if (!this.somewhere() || entries.some(entry => entry.traceless)) return;
    const one = entries.length === 1, [{name, root, path}] = entries;
    const place = await this.picker.choose({roots: this.roots, without: entries.filter(entry => entry.kind === 'folder'), start: {root, path: parentOf(path)},
      title: copy ? (one ? t`Copy ‘${name}’` : t`Copy ${entries.length} items`) : one ? t`Move ‘${name}’` : t`Move ${entries.length} items`, submit: copy ? t('Copy here') : t('Move here')});
    if (place) this.transfer(entries, place.root, place.path, copy);
  }

  async transfer(items, root, destination, copy = false) {
    const body = {items: items.map(refer), root, destination};
    const send = conflict => api.post(copy ? 'copy' : 'move', {...body, conflict});
    let request = send('fail');
    try { await request; } catch (error) {
      if (error.code === 'conflict' && !error.undo) {  // when a part was moved already, that part is not asked again
        const {choice} = await askConflict(items.length === 1 ? items[0].path.split('/').at(-1) : t('One of the names'), {replace: false});
        if (choice !== 'keep') return null;
        request = send('keep');
      }
    }
    return this.change(request, ({entries}) => `${entries.length === 1 ? `‘${entries[0].path.split('/').at(-1)}’` : plural(entries.length, t('item'), t('items'))} ${copy ? t('copied') : t('moved')}`);
  }
}

window.addEventListener('scroll', closeMenu, {passive: true});
const loci = new Loci();
window.lociBack = () => loci.back();  // for the app on a phone (android/)
loci.start();
