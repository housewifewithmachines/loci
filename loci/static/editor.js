// Writing: one surface for text, Markdown, Word and OpenDocument. The server knows the same tree of blocks.

import {LOCALE, t} from './i18n.js';
import {toast, showDialog} from './ui.js';

const BLOCK_TAGS = {P: 'paragraph', BLOCKQUOTE: 'quote', PRE: 'code'};
const MARK_TAGS = {STRONG: 'bold', B: 'bold', EM: 'italic', I: 'italic', U: 'underline', S: 'strike', STRIKE: 'strike', DEL: 'strike', CODE: 'code'};

function textWithBreaks(text) {
  const fragment = document.createDocumentFragment();
  text.split('\n').forEach((line, index) => {
    if (index) fragment.append(document.createElement('br'));
    fragment.append(document.createTextNode(line));
  });
  return fragment;
}

function sameMarks(left, right) {
  const keys = ['bold', 'italic', 'underline', 'strike', 'code', 'href'];
  return keys.every(key => left[key] === right[key]);
}

function renderInline(parts) {
  const fragment = document.createDocumentFragment();
  parts.forEach(part => {
    let node = textWithBreaks(part.text);
    if (part.code) { const wrapper = document.createElement('code'); wrapper.append(node); node = wrapper; }
    if (part.strike) { const wrapper = document.createElement('s'); wrapper.append(node); node = wrapper; }
    if (part.underline) { const wrapper = document.createElement('u'); wrapper.append(node); node = wrapper; }
    if (part.italic) { const wrapper = document.createElement('em'); wrapper.append(node); node = wrapper; }
    if (part.bold) { const wrapper = document.createElement('strong'); wrapper.append(node); node = wrapper; }
    if (part.href) {
      const wrapper = document.createElement('a');
      wrapper.href = part.href;
      wrapper.rel = 'noopener noreferrer';
      wrapper.append(node);
      node = wrapper;
    }
    fragment.append(node);
  });
  return fragment;
}

// The tree of blocks as elements, for the editor and for Quick Look.
export function renderDocument(documentTree) {
  const page = document.createDocumentFragment();
  let activeList = null;
  let activeOrdered = null;
  documentTree.blocks.forEach(block => {
    if (block.type === 'item') {
      if (!activeList || activeOrdered !== block.ordered) {
        activeList = document.createElement(block.ordered ? 'ol' : 'ul');
        activeOrdered = block.ordered;
        page.append(activeList);
      }
      const item = document.createElement('li');
      item.append(renderInline(block.children));
      activeList.append(item);
      return;
    }
    activeList = null;
    activeOrdered = null;
    let element;
    if (block.type === 'heading') element = document.createElement(`h${block.level}`);
    else if (block.type === 'quote') element = document.createElement('blockquote');
    else if (block.type === 'code' || block.type === 'raw') {
      element = document.createElement('pre');
      if (block.type === 'raw') element.dataset.raw = ''; else element.dataset.language = block.language || '';
    } else element = document.createElement('p');
    element.append(renderInline(block.children));
    if (!block.children.some(part => part.text)) element.append(document.createElement('br'));
    page.append(element);
  });
  return page;
}

export class Editor {
  constructor({save, autosave, confirmClose, onClose}) {
    this.dialog = document.querySelector('#editor-dialog');
    this.surface = document.querySelector('#document-editor');
    this.saveRequest = save;
    this.autosave = autosave;
    this.confirmClose = confirmClose;
    this.onClose = onClose;
    this.data = null;
    this.hash = null;
    this.dirty = false;
    this.revision = 0;
    this.timer = null;
    this.reading = false;
    this.bind();
  }

  bind() {
    this.surface.addEventListener('input', () => this.changed());
    this.surface.addEventListener('paste', event => {
      event.preventDefault();
      this.insertText(event.clipboardData.getData('text/plain'));
    });
    this.dialog.addEventListener('cancel', event => { event.preventDefault(); this.close(); });
    document.querySelector('[data-action="close-editor"]').addEventListener('click', () => this.close());
    document.querySelector('[data-action="save-editor"]').addEventListener('click', () => this.save());
    document.querySelector('[data-action="toggle-reading"]').addEventListener('click', () => this.toggleReading());
    document.querySelector('#editor-block').addEventListener('change', event => this.blockStyle(event.target.value));
    document.querySelectorAll('[data-format]').forEach(button => button.addEventListener('click', () => this.format(button.dataset.format)));
    document.addEventListener('selectionchange', () => {
      if (this.dialog.open && this.surface.contains(document.getSelection().anchorNode)) this.updateToolbar();
    });
    document.addEventListener('keydown', event => {
      if (!this.dialog.open) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); this.save(); }
      if ((event.ctrlKey || event.metaKey) && ['b', 'i', 'u'].includes(event.key.toLowerCase())) {
        const mark = {b: 'bold', i: 'italic', u: 'underline'}[event.key.toLowerCase()];
        if (!this.disabled(mark)) { event.preventDefault(); this.format(mark); }
      }
    });
    window.addEventListener('beforeunload', event => { if (this.dirty) event.preventDefault(); });
  }

  open(data) {
    if (this.saving) { toast(t('The last save is still going on; wait a moment before you open another document.'), {error: true}); return; }
    this.data = data;
    this.hash = data.sha256;
    this.dirty = false;
    this.elsewhere = false;  // changed by someone else meanwhile: then saving by itself stops, asking for it still works
    this.revision = 0;
    this.reading = false;
    document.querySelector('#editor-title').textContent = data.name;
    document.querySelector('#editor-path').textContent = data.path === data.name ? '' : data.path;
    document.querySelector('.editor-toolbar').classList.toggle('plain', data.format === 'txt');  // plain text has no styles to choose
    document.querySelector('#editor-format').textContent = {txt: t('Plain text'), markdown: t('Markdown'), docx: 'Word · DOCX', odt: 'OpenDocument · ODT'}[data.format];
    this.surface.dataset.format = data.format;
    this.surface.classList.remove('reading');
    this.surface.replaceChildren(renderDocument(data.document));
    this.setEditable(data.writable);
    const notice = document.querySelector('#editor-notice');
    notice.hidden = !data.read_only_reason;
    document.querySelector('#editor-notice-text').textContent = data.read_only_reason || '';
    this.updateSaveState(t('Saved'));
    if (!this.dialog.open) showDialog(this.dialog);
    this.updateWordCount();
    this.surface.focus();
  }

  setEditable(editable) {
    this.surface.contentEditable = String(editable);
    document.querySelector('[data-action="save-editor"]').disabled = !editable;
    document.querySelector('#editor-block').disabled = !editable || this.data.format === 'txt';
    document.querySelectorAll('[data-format]').forEach(button => { button.disabled = !editable || this.disabled(button.dataset.format); });
    const block = document.querySelector('#editor-block');
    [...block.options].forEach(option => { option.disabled = this.disabled(option.value); });
  }

  disabled(command) {
    const format = this.data?.format;
    if (format === 'txt') return !['undo', 'redo'].includes(command);
    if (format === 'markdown' && command === 'underline') return true;
    if (['docx', 'odt'].includes(format) && ['quote', 'code'].includes(command)) return true;
    if (format === 'docx' && command === 'link') return true;
    return false;
  }

  toDocument() {
    const blocks = [];
    const appendBlock = (element, forcedType = null) => {
      let type = forcedType || BLOCK_TAGS[element.tagName] || 'paragraph';
      let level;
      if (/^H[1-6]$/.test(element.tagName)) { type = 'heading'; level = Number(element.tagName[1]); }
      // Markdown the editor has no form for is edited as the source it is.
      if (element.dataset.raw !== undefined) { blocks.push({type: 'raw', children: [{text: this.readInline(element).map(part => part.text).join('')}]}); return; }
      const children = this.readInline(element);
      const block = {type, children: children.length ? children : [{text: ''}]};
      if (level) block.level = level;
      if (type === 'item') block.ordered = element.closest('ol') !== null;
      if (type === 'code') block.language = element.dataset.language || '';
      blocks.push(block);
    };
    this.surface.childNodes.forEach(node => {
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.textContent) {
          const paragraph = document.createElement('p');
          paragraph.append(document.createTextNode(node.textContent));
          appendBlock(paragraph);
        }
      } else if (node.tagName === 'UL' || node.tagName === 'OL') {
        node.querySelectorAll(':scope > li').forEach(item => appendBlock(item, 'item'));
      } else appendBlock(node);
    });
    return {schema: 1, blocks: blocks.length ? blocks : [{type: 'paragraph', children: [{text: ''}]}]};
  }

  readInline(root, inherited = {}) {
    const result = [];
    const visit = (node, marks) => {
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.textContent) result.push({text: node.textContent, ...marks});
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      if (node.tagName === 'BR') { result.push({text: '\n', ...marks}); return; }
      const current = {...marks};
      const mark = MARK_TAGS[node.tagName];
      if (mark) current[mark] = true;
      if (node.tagName === 'A') {
        const href = node.getAttribute('href') || '';
        if (/^(https?:|mailto:)/i.test(href)) current.href = href;
      }
      node.childNodes.forEach(child => visit(child, current));
    };
    root.childNodes.forEach(child => visit(child, inherited));
    // The last line break of a block is not a line: a browser puts it there to give an empty line its height.
    if (result.length && result.at(-1).text === '\n' && (root.lastChild.tagName === 'BR' || root.lastChild.lastChild?.tagName === 'BR')) result.pop();
    return result.reduce((merged, part) => {
      if (merged.length && sameMarks(merged.at(-1), part)) merged.at(-1).text += part.text;
      else merged.push(part);
      return merged;
    }, []);
  }

  insertText(text) {
    const selection = document.getSelection();
    if (!selection.rangeCount) return;
    const range = selection.getRangeAt(0);
    range.deleteContents();
    const fragment = textWithBreaks(text);
    const last = fragment.lastChild;
    range.insertNode(fragment);
    if (last) { range.setStartAfter(last); range.collapse(true); selection.removeAllRanges(); selection.addRange(range); }
    this.changed();
  }

  format(command) {
    if (!this.data?.writable || this.disabled(command)) return;
    this.surface.focus();
    if (command === 'link') { this.linkDialog(); return; }
    const commands = {bold: 'bold', italic: 'italic', underline: 'underline', strike: 'strikeThrough', unordered: 'insertUnorderedList', ordered: 'insertOrderedList', undo: 'undo', redo: 'redo'};
    if (commands[command]) document.execCommand(commands[command], false);
    this.changed();
    this.updateToolbar();
  }

  blockStyle(value) {
    if (!this.data?.writable || this.disabled(value)) return;
    this.surface.focus();
    const tags = {paragraph: 'p', quote: 'blockquote', code: 'pre'};
    document.execCommand('formatBlock', false, value.startsWith('heading-') ? `h${value.at(-1)}` : tags[value]);
    this.changed();
  }

  linkDialog() {
    const selection = document.getSelection();
    if (!selection.rangeCount) return;
    const saved = selection.getRangeAt(0).cloneRange();
    const dialog = document.createElement('dialog');
    dialog.className = 'modal small-modal';
    const form = document.createElement('form');
    const title = document.createElement('h2');
    title.textContent = t('Add a link');
    const label = document.createElement('label');
    label.className = 'field';
    const caption = document.createElement('span');
    caption.textContent = t('Web address or e-mail address');
    const input = document.createElement('input');
    input.type = 'url';
    input.required = true;
    input.placeholder = 'https://…';
    input.maxLength = 2048;
    label.append(caption, input);
    const actions = document.createElement('div');
    actions.className = 'modal-actions';
    const cancel = document.createElement('button');
    cancel.type = 'button'; cancel.className = 'button'; cancel.textContent = t('Cancel');
    const submit = document.createElement('button');
    submit.type = 'submit'; submit.className = 'button button-primary'; submit.textContent = t('Place the link');
    actions.append(cancel, submit);
    form.append(title, label, actions);
    dialog.append(form);
    document.body.append(dialog);
    cancel.addEventListener('click', () => dialog.close());
    form.addEventListener('submit', event => {
      event.preventDefault();
      let href = input.value.trim();
      input.setCustomValidity('');
      if (/^[^@]+@[^@]+\.[^@]+$/.test(href)) href = `mailto:${href}`;
      if (!/^https?:\/\//i.test(href) && !/^mailto:/i.test(href)) { input.setCustomValidity(t('Use an http, https or mailto link.')); input.reportValidity(); return; }
      const restored = document.getSelection();
      restored.removeAllRanges(); restored.addRange(saved);
      if (saved.collapsed) {
        const anchor = document.createElement('a');
        anchor.href = href; anchor.rel = 'noopener noreferrer'; anchor.textContent = href;
        saved.insertNode(anchor);
        saved.setStartAfter(anchor); saved.collapse(true);
        restored.removeAllRanges(); restored.addRange(saved);
      } else document.execCommand('createLink', false, href);
      this.changed();
      dialog.close();
    });
    dialog.addEventListener('close', () => dialog.remove(), {once: true});
    showDialog(dialog);
    input.focus();
  }

  updateToolbar() {
    let block = document.getSelection().anchorNode;
    while (block && block.parentNode !== this.surface) block = block.parentNode;
    const kind = {BLOCKQUOTE: 'quote', PRE: 'code', H1: 'heading-1', H2: 'heading-2', H3: 'heading-3'}[block?.tagName] || 'paragraph';
    document.querySelector('#editor-block').value = kind;
    document.querySelectorAll('[data-format]').forEach(button => {
      const commands = {bold: 'bold', italic: 'italic', underline: 'underline', strike: 'strikeThrough', unordered: 'insertUnorderedList', ordered: 'insertOrderedList'};
      if (commands[button.dataset.format]) {
        let active = false;
        try { active = document.queryCommandState(commands[button.dataset.format]); } catch { active = false; }
        button.classList.toggle('active', active);
      }
    });
  }

  changed() {
    if (!this.data?.writable) return;
    this.dirty = true;
    this.revision += 1;
    this.updateSaveState(t('Not saved'));
    this.updateWordCount();
    clearTimeout(this.timer);
    if (this.autosave() && !this.elsewhere) this.timer = setTimeout(() => this.save(), 2000);
  }

  updateSaveState(text) {
    const state = document.querySelector('#editor-save-state');
    state.textContent = text;
    state.classList.toggle('dirty', this.dirty);
  }

  updateWordCount() {
    const text = this.surface.innerText.trim();  // not textContent: that glues the lines together
    const words = text ? text.split(/\s+/).length : 0;
    document.querySelector('#editor-word-count').textContent = `${words.toLocaleString(LOCALE)} ${words === 1 ? t('word') : t('words')}`;
  }

  save() {
    if (!this.data?.writable || this.saving) return this.running;
    this.running = this.saveNow();
    return this.running;
  }

  async saveNow() {
    clearTimeout(this.timer);
    this.saving = true;
    let again = 500;
    const revision = this.revision;
    const documentTree = this.toDocument();
    this.updateSaveState(t('Saving…'));
    try {
      const result = await this.saveRequest(this.data, documentTree, this.hash);
      this.hash = result.sha256;
      this.dirty = this.revision !== revision;
      this.updateSaveState(this.dirty ? t('Not saved') : t('Saved'));
    } catch (error) {
      again = 15_000;  // without a connection: now and then, not twice a second
      this.elsewhere = error.code === 'conflict';
      this.updateSaveState(error.code === 'conflict' ? t('Conflict — not overwritten') : t('Saving failed'));
      toast(error.message, {error: true});
      if (error.code === 'conflict') {
        const notice = document.querySelector('#editor-notice');
        notice.hidden = false;
        document.querySelector('#editor-notice-text').textContent = t('There is a newer version. Download or reload it first; your unsaved text stays here.');
      }
    } finally {
      this.saving = false;
      if (this.dirty && this.autosave() && !this.elsewhere) this.timer = setTimeout(() => this.save(), again);
    }
  }

  toggleReading() {
    this.reading = !this.reading;
    this.surface.contentEditable = String(!this.reading && this.data.writable);
    this.surface.classList.toggle('reading', this.reading);
    document.querySelector('[data-action="toggle-reading"]').classList.toggle('active', this.reading);
  }

  // With autosave on, closing is saving. Only what could not be saved leads to a question.
  async close() {
    clearTimeout(this.timer);
    await this.running;
    if (this.dirty && this.autosave()) await this.save();
    if (this.dirty && !(await this.confirmClose())) return;
    this.dialog.close();
    this.data = null;
    this.dirty = false;
    this.onClose();
  }
}
