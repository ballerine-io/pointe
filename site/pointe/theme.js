// The light/dark toggle on every page (tools/site_theme.py puts the button and this file on each). The <head> already
// set <html data-theme> from the stored choice, else the system, before the CSS painted. A press flips the theme and
// remembers it; until then the page follows the system, live. Pictures whose dark <source> is keyed to the system
// (data-dark) are pointed at the theme; shots with a light and a dark picture are switched by the CSS (.th-l, .th-d).
(() => {
  const root = document.documentElement, button = document.querySelector('[data-theme-toggle]');
  const system = matchMedia('(prefers-color-scheme: dark)');
  const darkSources = [...document.querySelectorAll('source[data-dark]')];
  for (const s of darkSources) s.dataset.media = s.media;
  const stored = () => { try { return localStorage.getItem('pointe-theme'); } catch (e) { return null; } };
  const apply = theme => {
    root.dataset.theme = theme;
    const dark = theme === 'dark';
    if (button) button.setAttribute('aria-pressed', String(dark));
    for (const s of darkSources) {
      const rest = s.dataset.media.replace(/\s*and\s*\(prefers-color-scheme: dark\)|\(prefers-color-scheme: dark\)/, '').trim();
      s.media = dark ? (rest || 'all') : 'not all';
    }
    for (const m of document.querySelectorAll('meta[name="theme-color"]')) { m.content = dark ? '#0A0400' : '#FFFFFF'; m.media = 'all'; }
  };
  apply(root.dataset.theme === 'dark' ? 'dark' : 'light');
  if (button) button.addEventListener('click', () => {
    const theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('pointe-theme', theme); } catch (e) {}
    apply(theme);
  });
  system.addEventListener('change', e => { if (!stored()) apply(e.matches ? 'dark' : 'light'); });
})();
