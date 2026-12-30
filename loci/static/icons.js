const PATHS = {
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.8a3.5 3.5 0 0 1 0 6.4M18 14.2a6.5 6.5 0 0 1 3.5 5.8"/>',
  spark: '<path d="M12 3c.8 4.9 3.1 7.2 8 8-4.9.8-7.2 3.1-8 8-.8-4.9-3.1-7.2-8-8 4.9-.8 7.2-3.1 8-8ZM19 17v4M17 19h4"/>',
  book: '<path d="M5 4h13a1 1 0 0 1 1 1v15H6.5A2.5 2.5 0 0 1 4 17.5V5a1 1 0 0 1 1-1ZM4 17.5A2.5 2.5 0 0 1 6.5 15H19M8 8h7"/>',
  'eye-off': '<path d="m4 4 16 16M9.9 5.8A9 9 0 0 1 12 5.500c6 0 9.500 6.500 9.500 6.500a17 17 0 0 1-2.700 3.500M6.600 7.500A17 17 0 0 0 2.500 12S6 18.500 12 18.500a9 9 0 0 0 4.200-1M10 10a3 3 0 0 0 4.100 4.100"/>',
  tag: '<path d="M3.500 11V4.500a1 1 0 0 1 1-1H11l9.500 9.500-7.500 7.500Z"/><circle cx="8" cy="8" r="1.300"/>',
  star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9Z"/>',
  share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 10.5 6.8-4M8.6 13.5l6.8 4"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
  'folder-plus': '<path d="M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/><path d="M12 11v6M9 14h6"/>',
  trash: '<path d="M4 7h16M9 3h6l1 4H8ZM6 7l1 14h10l1-14M10 11v6M14 11v6"/>',
  sliders: '<path d="M4 7h7m4 0h5M4 17h3m4 0h9"/><circle cx="13" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/>',
  upload: '<path d="M12 16V4m-4 4 4-4 4 4M4 15v5h16v-5"/>',
  download: '<path d="M12 4v12m-4-4 4 4 4-4M4 15v5h16v-5"/>',
  command: '<path d="M9 6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3Z"/>',
  panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6.1 8a7 7 0 0 1 11.5-1L20 12M4 12l2.4 5a7 7 0 0 0 11.5-1"/>',
  grip: '<path d="M5 9h14M5 15h14"/>',
  sort: '<path d="M8 5v14m-3-3 3 3 3-3M16 19V5m-3 3 3-3 3 3"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
  'list-bullet': '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
  'list-ordered': '<path d="M10 6h10M10 12h10M10 18h10M4 4v4M3 4h2M3 11h2l-2 3h2M3 17h2v2H3v2h2"/>',
  grid: '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m3 17 5-5 4 4 3-3 6 6"/>',
  alert: '<path d="M12 3 2.5 20h19ZM12 9v5M12 17v.1"/>',
  cursor: '<path d="m5 3 14 9-7 1-3 7Z"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',
  'file-text': '<path d="M6 3h8l4 4v14H6ZM14 3v5h4M9 12h6M9 16h6"/>',
  markdown: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M5 15V9l2.5 3L10 9v6M14 12h4m-2-2v5"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2"/>',
  save: '<path d="M5 3h12l3 3v15H4V3ZM8 3v6h8V3M8 21v-7h8v7"/>',
  back: '<path d="m10 5-7 7 7 7M3 12h18"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  bold: '<path d="M7 4h6a4 4 0 0 1 0 8H7Zm0 8h7a4 4 0 0 1 0 8H7ZM7 4v16"/>',
  italic: '<path d="M10 4h8M6 20h8M14 4 10 20"/>',
  underline: '<path d="M7 4v7a5 5 0 0 0 10 0V4M5 21h14"/>',
  strike: '<path d="M4 12h16M17 7c0-2-2-3-5-3S7 5 7 7c0 4 10 2 10 7 0 2-2 3-5 3s-5-1-5-3"/>',
  link: '<path d="m10 14 4-4M8 16l-1 1a3.5 3.5 0 0 1-5-5l3-3a3.5 3.5 0 0 1 5 0M16 8l1-1a3.5 3.5 0 0 1 5 5l-3 3a3.5 3.5 0 0 1-5 0" transform="translate(-1)"/>',
  undo: '<path d="m9 4-5 5 5 5M4 9h9a7 7 0 0 1 7 7v3"/>',
  redo: '<path d="m15 4 5 5-5 5M20 9h-9a7 7 0 0 0-7 7v3"/>',
  book: '<path d="M3 5a4 4 0 0 1 4-2h5v17H7a4 4 0 0 0-4 2ZM21 5a4 4 0 0 0-4-2h-5v17h5a4 4 0 0 1 4 2Z"/>',
  checks: '<path d="m2 12 5 5L17 7M12 16l1 1L23 7"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  more: '<circle cx="5" cy="12" r="1" fill="currentColor"/><circle cx="12" cy="12" r="1" fill="currentColor"/><circle cx="19" cy="12" r="1" fill="currentColor"/>',
  edit: '<path d="m4 16-1 5 5-1L20 8l-4-4ZM14 6l4 4"/>',
  move: '<path d="M12 3v18M3 12h18M8 7l4-4 4 4M8 17l4 4 4-4M7 8l-4 4 4 4M17 8l4 4-4 4"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  home: '<path d="m3 11 9-8 9 8M5 10v11h14V10M10 21v-7h4v7"/>',
  chevron: '<path d="m9 5 7 7-7 7"/>',
  restore: '<path d="M4 10a8 8 0 1 1 2 7M4 4v6h6M12 8v5l3 2"/>',
  'rotate-left': '<path d="M4 8a8 8 0 1 1 1 8M4 3v5h5M12 8v8M8 12h8"/>',
  'rotate-right': '<path d="M20 8a8 8 0 1 0-1 8M20 3v5h-5M12 8v8M8 12h8"/>',
  hand: '<path d="M8 12V5.5a1.5 1.5 0 0 1 3 0V11m0-6.500V4a1.5 1.5 0 0 1 3 0v7m0-5a1.5 1.5 0 0 1 3 0v6m0-3a1.5 1.5 0 0 1 3 0v5a7 7 0 0 1-7 7h-1a7 7 0 0 1-5.5-2.7L4 14.500a1.5 1.5 0 0 1 2.4-1.8L8 14"/>',
  left: '<path d="m15 5-7 7 7 7"/>',
  shield: '<path d="M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6ZM9 12l2 2 4-4"/>',
  audio: '<path d="M9 18V5l11-2v13"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
  video: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m10 9 5 3-5 3Z"/>',
  pdf: '<path d="M6 3h8l4 4v14H6ZM14 3v5h4"/><path d="M9 17c2-1 3-4 3-6 0 3 1 5 3 5-2-.5-4 0-6 1Z"/>',
  crop: '<path d="M6 3v15a2 2 0 0 0 2 2h13M3 6h15a2 2 0 0 1 2 2v13M6 6h12v12"/>',
};

export function icon(name, className = '') {
  const paths = PATHS[name] || PATHS['file-text'];
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('class', `icon ${className}`.trim());
  svg.innerHTML = paths;
  return svg;
}

export function hydrateIcons(root = document) {
  root.querySelectorAll('[data-icon]').forEach(element => {
    if (!element.querySelector('svg')) element.append(icon(element.dataset.icon));
  });
}

export function fileIcon(entry) {
  if (entry.kind === 'folder') return 'folder';
  if (['image', 'video', 'audio', 'pdf'].includes(entry.preview)) return entry.preview;
  const extension = (entry.extension || entry.name?.split('.').pop() || '').replace('.', '').toLowerCase();
  if (extension === 'md' || extension === 'markdown') return 'markdown';
  return 'file-text';
}

export function fileTypeClass(entry) {
  if (entry.kind === 'folder') return 'type-folder';
  if (entry.preview === 'audio' || entry.preview === 'video' || entry.preview === 'image') return 'type-media';
  return `type-${(entry.extension || '').slice(1).replace(/[^a-z0-9]/g, '') || 'file'}`;
}
