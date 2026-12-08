(() => {
  if (typeof HTMLElement.prototype.showPopover !== 'function') return;

  // Keep the select for form values and focus, and render its list in the page
  // to avoid Qt WebEngine leaving old hover colors in the native popup.
  const popup = document.createElement('div');
  popup.id = 'select-popup';
  popup.className = 'select-popup';
  popup.popover = 'manual';
  popup.setAttribute('role', 'listbox');

  let select, activeRow, search = '', searchTime = 0;
  const observer = new MutationObserver(close);
  const resizeObserver = new ResizeObserver(position);

  function position() {
    if (!select) return;
    const rect = select.getBoundingClientRect();
    if (!rect.width || !rect.height || rect.bottom <= 0 || rect.top >= innerHeight) {
      close();
      return;
    }
    const margin = 6;
    const below = innerHeight - rect.bottom - 2 * margin;
    const above = rect.top - 2 * margin;
    const openAbove = below < Math.min(popup.scrollHeight, 300) && above > below;
    popup.style.minWidth = Math.min(rect.width, innerWidth - 2 * margin) + 'px';
    popup.style.maxHeight = Math.max(0, Math.min(openAbove ? above : below, 300)) + 'px';
    popup.style.left = Math.max(margin, Math.min(rect.left, innerWidth - margin - popup.offsetWidth)) + 'px';
    popup.style.top = openAbove ? 'auto' : rect.bottom + margin + 'px';
    popup.style.bottom = openAbove ? innerHeight - rect.top + margin + 'px' : 'auto';
  }

  function close() {
    if (!select) return;
    observer.disconnect();
    resizeObserver.disconnect();
    select.setAttribute('aria-expanded', 'false');
    select.removeAttribute('aria-activedescendant');
    select.removeAttribute('aria-controls');
    popup.hidePopover();
    popup.remove();
    popup.replaceChildren();
    select = activeRow = null;
    search = '';
    searchTime = 0;
  }

  function enabledRows() {
    return [...popup.children].filter(row => !row.hasAttribute('aria-disabled'));
  }

  function activate(row, scroll = false) {
    if (!row || row.hasAttribute('aria-disabled')) return;
    if (row !== activeRow) {
      activeRow?.removeAttribute('data-active');
      activeRow = row;
      row.setAttribute('data-active', '');
      select.setAttribute('aria-activedescendant', row.id);
    }
    if (!scroll) return;
    if (row.offsetTop < popup.scrollTop) popup.scrollTop = row.offsetTop;
    const bottom = row.offsetTop + row.offsetHeight;
    if (bottom > popup.scrollTop + popup.clientHeight) popup.scrollTop = bottom - popup.clientHeight;
  }

  function open(control) {
    if (select === control) {
      close();
      return;
    }
    close();
    if (control.matches(':disabled') || !control.options.length) return;

    for (const [index, option] of [...control.options].entries()) {
      const group = option.closest('optgroup');
      if (option.hidden || group?.hidden) continue;
      const row = document.createElement('div');
      row.id = 'select-option-' + index;
      row.dataset.index = index;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(option.selected));
      if (option.disabled || group?.disabled) row.setAttribute('aria-disabled', 'true');
      row.textContent = option.label;
      popup.append(row);
    }
    if (!popup.childElementCount) return;

    control.focus({preventScroll: true});
    select = control;
    const font = getComputedStyle(select);
    popup.style.fontFamily = font.fontFamily;
    popup.style.fontSize = font.fontSize;
    const label = select.getAttribute('aria-label') || [...select.labels]
      .map(element => [...element.childNodes].filter(node => node.nodeType === Node.TEXT_NODE)
        .map(node => node.textContent.trim()).join(' '))
      .join(' ').trim();
    popup.setAttribute('aria-label', label);
    (select.closest('dialog') || document.body).append(popup);
    popup.showPopover();
    position();
    if (!select) return;
    select.setAttribute('aria-controls', popup.id);
    select.setAttribute('aria-expanded', 'true');
    const rows = enabledRows();
    activate(rows.find(row => row.getAttribute('aria-selected') === 'true') || rows[0], true);
    observer.observe(select, {childList: true, subtree: true, characterData: true,
      attributes: true, attributeFilter: ['disabled', 'hidden', 'selected', 'label', 'value']});
    resizeObserver.observe(select);
  }

  function commit(row) {
    if (!row || row.hasAttribute('aria-disabled')) return;
    const control = select;
    const index = Number(row.dataset.index);
    close();
    if (control.selectedIndex === index) return;
    control.selectedIndex = index;
    control.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
    control.dispatchEvent(new Event('change', {bubbles: true}));
  }

  function handleKey(event) {
    const control = event.currentTarget;
    const {key, altKey, ctrlKey, metaKey, isComposing} = event;
    if (isComposing || ctrlKey || metaKey) return;
    if (select !== control) {
      if (key === ' ' || key === 'Enter' || key === 'F4' || (altKey && key === 'ArrowDown')) {
        event.preventDefault();
        open(control);
      }
      return;
    }
    if (key === 'Tab') {
      close();
      return;
    }
    const rows = enabledRows();
    const index = rows.indexOf(activeRow);
    if (key === 'Escape' || key === 'F4' || (altKey && key === 'ArrowUp')) close();
    else if (key === 'Enter' || key === ' ') commit(activeRow);
    else if (key === 'ArrowUp' || key === 'ArrowDown') {
      const next = index + (key === 'ArrowUp' ? -1 : 1);
      activate(rows[Math.max(0, Math.min(rows.length - 1, next))], true);
    } else if (key === 'Home' || key === 'End') {
      activate(key === 'Home' ? rows[0] : rows.at(-1), true);
    } else if (key === 'PageUp' || key === 'PageDown') {
      const step = Math.max(1, Math.floor(popup.clientHeight / (activeRow?.offsetHeight || 30)) - 1);
      const next = index + (key === 'PageUp' ? -step : step);
      activate(rows[Math.max(0, Math.min(rows.length - 1, next))], true);
    } else if (key.length === 1 && !altKey) {
      const now = performance.now();
      const letter = key.toLocaleLowerCase();
      search = now - searchTime > 700 || search === letter ? letter : search + letter;
      searchTime = now;
      const start = search.length === 1 ? index + 1 : Math.max(index, 0);
      const ordered = [...rows.slice(start), ...rows.slice(0, start)];
      activate(ordered.find(row => row.textContent.trimStart().toLocaleLowerCase().startsWith(search)), true);
    } else return;
    event.preventDefault();
    event.stopPropagation();
  }

  for (const control of document.querySelectorAll('select:not([multiple])')) {
    if (control.size > 1) continue;
    control.setAttribute('aria-expanded', 'false');
    control.addEventListener('mousedown', event => {
      if (event.button === 0) event.preventDefault();
    });
    control.addEventListener('click', event => {
      event.preventDefault();
      open(control);
    });
    control.addEventListener('keydown', handleKey);
    control.addEventListener('blur', () => { if (select === control) close(); });
  }

  // Scrolling under a stationary pointer can fire pointerover during keyboard navigation.
  popup.addEventListener('pointermove', event => activate(event.target.closest('[role=option]')));
  popup.addEventListener('mousedown', event => event.preventDefault());
  popup.addEventListener('click', event => commit(event.target.closest('[role=option]')));
  document.addEventListener('pointerdown', event => {
    if (select && event.target !== select && !popup.contains(event.target)) close();
  }, true);
  document.addEventListener('scroll', event => {
    if (event.target !== popup) position();
  }, true);
  window.addEventListener('resize', position);
  window.addEventListener('blur', close);
})();
