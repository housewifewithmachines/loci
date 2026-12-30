// Pages beside Loci, on the same address, that the owner put in the configuration (`links`): shown below the overviews in the sidebar.
import {icon} from './icons.js';

export function showLinks(links) {
  document.querySelector('.primary-nav').append(...links.map(({label, path}) => {
    const link = document.createElement('a');
    const text = document.createElement('span');
    link.className = 'nav-item';
    link.href = path;
    text.textContent = label;
    link.append(icon('link'), text);
    return link;
  }));
}
