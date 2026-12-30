// The look someone chose, before anything is drawn. It lives with their settings on the server, and that answer comes later than
// the first picture: so what this device saw last is worn from the start, and the answer changes something only when it differs.
// Loaded in the head and not as a module: a module waits until the page has been drawn.
{
  const root = document.documentElement, night = matchMedia('(prefers-color-scheme: dark)').matches;
  let kept = {};
  try { kept = JSON.parse(localStorage.getItem('loci-look')) || {}; } catch { /* nothing usable was kept */ }
  root.dataset.theme = kept.theme === 'dark' || (kept.theme !== 'light' && night) ? 'dark' : 'light';
  if (typeof kept.accent === 'string') root.dataset.accent = kept.accent;
  if (typeof kept.density === 'string') root.dataset.density = kept.density;
}
