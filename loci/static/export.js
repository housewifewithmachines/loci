// PDF of a file or of what is in the editor. Which files can be printed is told by the server; without the add-on that is none.

import {api} from './api.js';
import {language, t} from './i18n.js';
import {download, failed, toast} from './ui.js';

const printable = new Set();

export function setPrintable(extensions) { printable.clear(); extensions.forEach(extension => printable.add(extension)); }

export const canPdf = entry => entry.kind === 'file' && printable.has(entry.extension);

async function offer(request, name) {
  toast(t('The PDF is being made…'));
  try {
    download(await request, `${name.replace(/\.[^.]+$/, '')}.pdf`);
    toast(t('The PDF is ready'));
  } catch (error) { failed(error); }
}

export const editorPdf = (editor, theme) => editor.data && !editor.data.traceless && offer(api.documentPdf({name: editor.data.name, root: editor.data.root, path: editor.data.path, document: editor.toDocument(), theme, language}), editor.data.name);
// `chat` is a conversation that was opened out of an export: {number, title}.
export const filePdf = (entry, theme, chat = null) => offer(api.sourcePdf(entry.root, entry.path, theme, chat?.number), chat ? `${chat.title}.json` : entry.name);
