// What every page shares: the narrow screen's menu and the Copy buttons. Without it the menu still opens (it is a
// <details>) and the Copy buttons stay hidden.
for (const menu of document.querySelectorAll('[data-menu]')) {
  const close = () => { menu.open = false; };
  menu.addEventListener('click', e => { if (e.target.closest('a')) close(); });
  menu.addEventListener('keydown', e => { if (e.key === 'Escape' && menu.open) { close(); menu.querySelector('summary').focus(); } });
  menu.addEventListener('focusout', e => { if (e.relatedTarget && !menu.contains(e.relatedTarget)) close(); });
  document.addEventListener('pointerdown', e => { if (!menu.contains(e.target)) close(); });
}
if (navigator.clipboard) for (const box of document.querySelectorAll('[data-cmd]')) {
  const button = box.querySelector('button.copy');
  if (!button) continue;
  button.hidden = false;
  if (!button.hasAttribute('aria-label')) button.setAttribute('aria-label', 'Copy the command');
  button.addEventListener('click', async () => {
    const text = (box.querySelector('[data-copy]') || box.querySelector('code')).textContent;  // the line, not its prompt
    try { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; }
    catch { button.textContent = 'Select and copy'; }
    setTimeout(() => { button.textContent = 'Copy'; }, 1800);
  });
}
