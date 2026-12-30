// The language of the interface. English is in the code and in the pages; every other language is one file in lang/.
// Which one it is, is known before anything is shown: what was chosen on this device, or else what the browser prefers.

import nl from './lang/nl.js';

const LANGUAGES = {en: {locale: 'en-GB', texts: {}}, nl: {locale: 'nl-NL', texts: nl}};
const KEPT = 'loci-language';

function wanted(choice) {
  if (LANGUAGES[choice]) return choice;
  return navigator.languages.map(name => name.slice(0, 2).toLowerCase()).find(name => LANGUAGES[name]) || 'en';
}

export const language = wanted(localStorage.getItem(KEPT));
export const LOCALE = LANGUAGES[language].locale;

const texts = LANGUAGES[language].texts;
const filled = (text, values) => text.replace(/\{(\w+)\}/g, (hole, name) => values[name] ?? hole);

// t('Close') or t`Go to ${label}`; in a catalogue the second is 'Go to {0}'.
export function t(text, ...values) {
  if (typeof text === 'string') return texts[text] ?? text;
  const key = text.reduce((all, part, index) => `${all}{${index - 1}}${part}`);
  return filled(texts[key] ?? key, values);
}

// What the server says. When something is filled in, it sends the sentence and the values apart.
export const said = ({message, template, values}) => (template ? filled(texts[template] ?? template, values) : texts[message] ?? message);

// The choice of a person goes along to each device. The page is read again only when that makes a difference.
export function choose(choice) {
  localStorage.setItem(KEPT, choice);
  if (wanted(choice) !== language) location.reload();
}

function translatePage() {
  document.documentElement.lang = language;
  if (language !== 'en') {
    const walker = document.createTreeWalker(document, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = node.data.trim();
      if (text && texts[text]) node.data = node.data.replace(text, () => texts[text]);
    }
    for (const name of ['aria-label', 'title', 'placeholder', 'alt']) {
      document.querySelectorAll(`[${name}]`).forEach(node => { const text = texts[node.getAttribute(name)]; if (text) node.setAttribute(name, text); });
    }
  }
  document.documentElement.classList.remove('waiting');
}

translatePage();
