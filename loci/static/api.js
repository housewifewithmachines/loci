// Every request to the server. Nothing else in the client builds an address.

import {language, said, t} from './i18n.js';

export class ApiError extends Error {
  constructor(status, code, message, currentHash = null, undo = null) {
    super(message);
    this.status = status;
    this.code = code;
    this.currentHash = currentHash;
    this.undo = undo;  // part of it happened, and that part can be taken back
  }
}

// Set by the application: opens the front door and resolves when someone is let in.
export const door = {open: null};

const OFFLINE = t('No connection with Loci. Are you still logged in? If so, load the page again.');

function query(values = {}) {
  const parameters = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value === undefined || value === null) return;
    parameters.set(key, typeof value === 'boolean' ? (value ? '1' : '0') : String(value));
  });
  const encoded = parameters.toString();
  return encoded ? `?${encoded}` : '';
}

function problem(status, text) {
  try {
    const body = JSON.parse(text);
    return new ApiError(status, body.error, said(body), body.current_hash, body.undo || null);
  } catch {
    // Not our answer: the login page of the proxy, or the proxy itself.
    return new ApiError(status, 'network', OFFLINE);
  }
}

// On this machine itself (http://127.0.0.1) a login is the cookie and a key this page keeps: a browser gives a cookie to
// every port of 127.0.0.1, but keeps what a page stores for that page alone. Elsewhere the server gives no key, and none is sent.
const KEYS = 'loci-keys';
const keys = () => { try { return JSON.parse(localStorage.getItem(KEYS)) || {}; } catch { return {}; } };
const withKey = (headers = {}) => (keys().api ? {...headers, 'X-Loci-Key': keys().api} : headers);
const media = () => keys().media;

async function request(path, options = {}) {
  let response;
  options = {...options, headers: withKey(options.headers)};
  try { response = await fetch(path, options); } catch { throw new ApiError(0, 'network', OFFLINE); }
  if (response.ok) return response;
  const error = problem(response.status, await response.text());
  if (error.code !== 'login' || !door.open) throw error;
  await door.open();
  return request(path, options);
}

async function json(path, options) {
  const response = await request(path, options);
  const text = await response.text();
  let value;
  try { value = JSON.parse(text); } catch { throw new ApiError(response.status, 'network', OFFLINE); }
  if (value && value.keys) {  // a login on this machine: kept here, and not handed on
    try { localStorage.setItem(KEYS, JSON.stringify(value.keys)); } catch { /* private window: the cookie alone then fails here */ }
    delete value.keys;
  }
  return value;
}

// The server keeps what it made for a moment and says where: a phone can fetch from an address, but not save what a page holds.
const pdf = async (path, options) => address('made.pdf') + query({...await json(path, {...options, headers: {...options.headers, 'X-Loci-Keep': '1'}}), k: media()});

const WRITE = {'Content-Type': 'application/json', 'X-Loci-Request': 'fetch'};
const address = name => `/api/v1/${name}`;

// What names a file travels in the body. An address is kept in too many places: here it has at most a reference.
const QUESTIONS = new Set(['list', 'folders', 'search', 'document', 'versions', 'chat', 'alike', 'reading']);
const given = values => JSON.stringify(Object.fromEntries(Object.entries(values).filter(([, value]) => value !== undefined)));
const encoded = value => btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(value))));

export const api = {
  get: (name, parameters = {}) => (QUESTIONS.has(name) ? json(address(`ask/${name}`), {method: 'POST', headers: WRITE, body: given(parameters)}) : json(address(name))),
  post: (name, body = {}) => json(address(name), {method: 'POST', headers: WRITE, body: JSON.stringify(body)}),
  put: (name, body) => json(address(name), {method: 'PUT', headers: WRITE, body: JSON.stringify(body)}),
  documentPdf: body => pdf(address('document/pdf'), {method: 'POST', headers: WRITE, body: JSON.stringify(body)}),
  sourcePdf: (root, path, theme, number) => pdf(address('ask/source-pdf'), {method: 'POST', headers: WRITE, body: given({root, path, theme, language, number})}),

  // XMLHttpRequest, because fetch cannot tell how much of an upload has been sent.
  upload(root, path, file, {conflict = 'fail', progress = null, signal = null, name = file.name} = {}) {
    return new Promise((resolve, reject) => {
      const transfer = new XMLHttpRequest();
      transfer.open('POST', address('upload') + query({conflict}));
      transfer.setRequestHeader('Content-Type', 'application/octet-stream');
      transfer.setRequestHeader('X-Loci-Request', 'fetch');
      if (keys().api) transfer.setRequestHeader('X-Loci-Key', keys().api);
      transfer.setRequestHeader('X-Loci-Place', encoded({root, path, name}));
      if (progress) transfer.upload.addEventListener('progress', event => progress(event.loaded));
      transfer.addEventListener('load', () => {
        if (transfer.status === 201) resolve(JSON.parse(transfer.responseText));
        else {
          const error = problem(transfer.status, transfer.responseText);
          if (error.code !== 'login' || !door.open) reject(error);
          else door.open().then(() => api.upload(root, path, file, {conflict, progress, signal, name})).then(resolve, reject);
        }
      });
      transfer.addEventListener('error', () => reject(new ApiError(0, 'network', OFFLINE)));
      transfer.addEventListener('abort', () => reject(new ApiError(0, 'cancelled', t('Cancelled'))));
      signal?.addEventListener('abort', () => transfer.abort(), {once: true});
      transfer.send(file);
    });
  },

  downloadUrl: entry => address(entry.kind === 'folder' ? 'folder.zip' : 'download') + query({ref: entry.ref, k: media()}),
  selectionUrl: ticket => address('selection.zip') + query({ticket, k: media()}),
  previewUrl: entry => address('preview') + query({ref: entry.ref, k: media()}),
  thumbnailUrl: (entry, size = 'small') => address('thumbnail') + query({ref: entry.ref, size, v: Math.round(entry.modified * 1000), k: media()}),
  versionUrl: (ref, id) => address('version') + query({ref, id, k: media()}),
  forgetKeys: () => { try { localStorage.removeItem(KEYS); } catch { /* nothing kept */ } },
};
