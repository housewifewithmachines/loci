// The editor keeps a Markdown table as it was written. Where a page is only read, it is shown as a table.

import {element} from './ui.js';

const cells = line => line.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(cell => cell.trim().replaceAll('\\|', '|'));
const RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

// Bold, italic and code within a cell; everything is text, never markup.
function fill(node, text) {
  for (const part of text.split(/(\*\*[^*]+\*\*|`[^`]+`|_[^_\s][^_]*_(?!\w))/)) {
    if (!part) continue;
    if (part.startsWith('**')) node.append(element('strong', '', part.slice(2, -2)));
    else if (part.startsWith('`')) node.append(element('code', '', part.slice(1, -1)));
    else if (/^_.+_$/.test(part)) node.append(element('em', '', part.slice(1, -1)));
    else node.append(part.replace(/<br\s*\/?>/g, '\n').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1'));
  }
}

export function showTables(page) {
  page.querySelectorAll('pre[data-raw]').forEach(block => {
    const written = block.cloneNode(true);
    written.querySelectorAll('br').forEach(line => line.replaceWith('\n'));
    const lines = written.textContent.split('\n').filter(line => line.trim());
    if (lines.length < 2 || !lines[0].includes('|') || !RULE.test(lines[1])) return;
    const box = element('div', 'read-table'), table = element('table'), head = element('thead'), body = element('tbody');
    const row = (line, tag) => { const node = element('tr'); cells(line).forEach(text => { const cell = element(tag); fill(cell, text); node.append(cell); }); return node; };
    head.append(row(lines[0], 'th'));
    body.append(...lines.slice(2).map(line => row(line, 'td')));
    table.append(head, body);
    box.append(table);
    block.replaceWith(box);
  });
}
