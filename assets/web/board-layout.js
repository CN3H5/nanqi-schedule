(() => {
  'use strict';

  if (!CSS.supports('content-visibility', 'auto') ||
      !CSS.supports('contain-intrinsic-height', '1px')) return;

  const cache = new Map();
  const active = new Map();
  let configuration;
  let idle;
  let frame;
  let last = {};
  const stats = { hits: 0, misses: 0, resumed: 0, measured: 0, completed: 0, invalidated: {} };

  const style = document.createElement('style');
  style.textContent = `
    :is(.board-card, .list-view .task-row)[data-board-layout] {
      content-visibility: auto;
      contain-intrinsic-height: var(--board-layout-height);
    }
    :is(.board-card, .list-view .task-row)[data-board-layout]:is(:hover, :focus-within, :active, .dragging) {
      content-visibility: visible;
    }
  `;
  document.head.append(style);

  function viewport() {
    return [window.innerWidth, window.innerHeight, window.devicePixelRatio,
      document.documentElement.dataset.theme].join('|');
  }

  function geometry(list, owner) {
    const sizes = [list.clientWidth, list.clientHeight, list.scrollWidth, list.scrollHeight];
    if (owner) sizes.push(owner.clientWidth, owner.clientHeight, owner.scrollWidth, owner.scrollHeight);
    return sizes;
  }

  function sameGeometry(list, column, entering = false) {
    return geometry(list, column.owner).every((value, index) =>
      (entering && index === 7) || value === column.expected[index]);
  }

  function enterAnimation(list) {
    return list.parentElement.getAnimations().find(animation =>
      animation.animationName === 'nanqi-view-enter' &&
      (animation.pending || animation.playState === 'running'));
  }

  function afterEnter(list, column, animation, callback) {
    column.waiting = true;
    const settle = () => {
      if (active.get(list) !== column || !list.isConnected) return;
      const replacement = enterAnimation(list);
      if (replacement) {
        afterEnter(list, column, replacement, callback);
        return;
      }
      column.waiting = false;
      callback();
    };
    // Re-rendering an unchanged view can remove the CSS animation before it finishes.
    // Use the same static geometry check once any replacement animation settles.
    animation.finished.then(settle, settle);
  }

  function sameSignature(left, right) {
    return left === right || (Array.isArray(left) && Array.isArray(right) &&
      left.length === right.length && left.every((part, index) => part === right[index]));
  }

  function clearCards(column) {
    for (const card of column.styled) {
      card.removeAttribute('data-board-layout');
      card.style.removeProperty('--board-layout-height');
      if (!card.getAttribute('style')) card.removeAttribute('style');
    }
    column.styled.length = 0;
  }

  const resizeObserver = new ResizeObserver(entries => {
    for (const { target } of entries) {
      const column = active.get(target);
      if (column?.expected && target.isConnected &&
          target.clientWidth !== column.expected[0]) {
        invalidate('column-width');
        return;
      }
    }
  });

  function cancelMeasurement() {
    if (frame) cancelAnimationFrame(frame);
    if (idle) {
      if (window.cancelIdleCallback) window.cancelIdleCallback(idle);
      else clearTimeout(idle);
    }
    frame = idle = 0;
  }

  function leave() {
    cancelMeasurement();
    resizeObserver.disconnect();
    for (const column of active.values()) clearCards(column);
    active.clear();
  }

  function invalidate(reason) {
    leave();
    cache.clear();
    configuration = undefined;
    stats.invalidated[reason] = (stats.invalidated[reason] || 0) + 1;
  }

  window.addEventListener('resize', () => invalidate('resize'));
  for (const event of ['loading', 'loadingdone', 'loadingerror']) {
    document.fonts?.addEventListener(event, () => invalidate('font-' + event));
  }
  new MutationObserver(() => {
    if (configuration && viewport() !== configuration) invalidate('theme');
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  function simpleCard(card) {
    if (!card.matches('.board-card[draggable="true"]') || card.childElementCount !== 1) return false;
    const row = card.firstElementChild;
    if (!row.matches('.task-row') || row.childElementCount !== 2) return false;
    const [check, info] = row.children;
    if (!check.matches('button.task-check') || !info.matches('.task-info') ||
        info.childElementCount !== 3) return false;
    const [title, meta, tag] = info.children;
    return title.matches('strong') && !title.childElementCount &&
      meta.matches('p') && meta.childElementCount === 1 &&
      meta.firstElementChild.matches('.due-date, .overdue-date') &&
      !meta.firstElementChild.childElementCount &&
      tag.matches('span.tag') && !tag.childElementCount;
  }

  function measureCard(card, index, listRow) {
    if (listRow ? !card.matches('.task-row') : !simpleCard(card)) return null;
    const { width, height } = card.getBoundingClientRect();
    const computed = getComputedStyle(card);
    const cssHeight = Number.parseFloat(computed.height);
    const edges = [computed.paddingTop, computed.paddingBottom,
      computed.borderTopWidth, computed.borderBottomWidth];
    if (width <= 0 || height <= 0 ||
        !(Math.abs(cssHeight - height) <= 0.001) ||
        computed.boxSizing !== 'border-box' || computed.transform !== 'none' ||
        card.scrollWidth !== card.clientWidth) return null;
    const edgeSizes = edges.map(value => Number.parseFloat(value));
    if (edgeSizes.some(value => !Number.isFinite(value)) ||
        (listRow ? edgeSizes.reduce((sum, value) => sum + value, 0) >= cssHeight
                 : edgeSizes.some(value => value !== 0))) return null;
    // The intrinsic size is for the content box. Keep CSS's serialized used sizes
    // so fractional CSS pixels and borders are resolved by the layout engine.
    const intrinsic = listRow ? 'calc(' + [computed.height, ...edges].join(' - ') + ')' : computed.height;
    return { index, width, height, cssWidth: computed.width, cssHeight: computed.height, intrinsic };
  }

  function sameCardSize(card, record) {
    const { width, height } = card.getBoundingClientRect();
    if (width === record.width && height === record.height) return true;
    // A translating ancestor can round rect coordinates at different animation positions.
    // Require the browser's actual CSS sizes to agree before accepting subpixel rect noise.
    if (Math.abs(width - record.width) >= 0.01 || Math.abs(height - record.height) >= 0.01) return false;
    const computed = getComputedStyle(card);
    return computed.width === record.cssWidth && computed.height === record.cssHeight;
  }

  function scheduleIdle(callback) {
    if (window.requestIdleCallback) idle = window.requestIdleCallback(callback, { timeout: 32 });
    else idle = setTimeout(() => callback({ timeRemaining: () => 8 }), 16);
  }

  function measureLater() {
    if (frame || idle || ![...active.values()].some(column => column.measure && !column.waiting)) return;
    // Schedule after the board has had a chance to paint. Slice reads across idle callbacks.
    frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        frame = 0;
        scheduleIdle(measure);
      });
    });
  }

  function measure(deadline) {
    idle = 0;
    if (viewport() !== configuration || document.fonts?.status === 'loading') {
      invalidate('measurement-environment');
      return;
    }
    const started = performance.now();
    for (const [list, column] of active) {
      if (!column.measure || column.waiting || !list.isConnected) continue;
      if (!column.expected) {
        const entering = column.owner && enterAnimation(list);
        if (entering) {
          afterEnter(list, column, entering, measureLater);
          continue;
        }
        column.expected = geometry(list, column.owner);
        const saved = column.partial;
        if (saved && column.expected.every((value, index) => value === saved.geometry[index])) {
          column.cursor = saved.cursor;
          column.records = saved.cards.slice();
          stats.resumed++;
        }
        column.partial = null;
      }
      const items = column.items || list.children;
      while (column.cursor < items.length) {
        const index = column.cursor++;
        const record = measureCard(items[index], index, Boolean(column.items));
        if (record) column.records.push(record);
        stats.measured++;
        if (performance.now() - started >= 5 ||
            (!deadline.didTimeout && deadline.timeRemaining() < 1)) {
          cache.set(column.priority, {
            signature: column.signature, geometry: column.expected,
            cards: column.records, cursor: column.cursor, complete: false,
          });
          scheduleIdle(measure);
          return;
        }
      }
      column.measure = false;
      if (sameGeometry(list, column)) {
        cache.set(column.priority, {
          signature: column.signature, geometry: column.expected, cards: column.records, complete: true,
        });
        stats.completed++;
      } else {
        cache.delete(column.priority);
        stats.invalidated['measurement-geometry'] = (stats.invalidated['measurement-geometry'] || 0) + 1;
        stats.measurementGeometry = {
          priority: column.priority, expected: column.expected, actual: geometry(list, column.owner),
        };
      }
    }
  }

  function reconcile(calendar, signatures) {
    if (window.nanqiRenderMode !== 'gpu' || !signatures) {
      leave();
      last = {};
      return;
    }
    const started = performance.now();
    const current = viewport();
    if (configuration !== current) {
      if (configuration !== undefined) invalidate('viewport');
      configuration = current;
    }
    if (document.fonts?.status === 'loading') return;
    const targets = [];
    if (Array.isArray(signatures)) {
      const lists = [...calendar.querySelectorAll('.board-grid .board-list')];
      for (const [index, list] of lists.entries()) {
        const priority = list.parentElement.dataset.priority;
        if (priority === 'normal' || priority === 'low') {
          targets.push({ list, priority, signature: signatures[index] });
        }
      }
    } else if (signatures.kind === 'list' && ['calendar', 'today', 'done'].includes(signatures.key)) {
      const list = calendar.querySelector('.list-view');
      if (typeof list?.parentElement?.getAnimations === 'function') targets.push({ list, owner: calendar, priority: 'list-' + signatures.key,
        signature: signatures.parts });
    }
    for (const [list, column] of active) {
      if (targets.some(target => target.list === list && target.priority === column.priority &&
          sameSignature(target.signature, column.signature))) continue;
      resizeObserver.unobserve(list);
      clearCards(column);
      active.delete(list);
    }
    if (targets.some(({ list }) => !active.has(list))) cancelMeasurement();

    const installed = [];
    for (const { list, owner, priority, signature } of targets) {
      if (active.has(list)) continue;
      const saved = cache.get(priority);
      const match = saved && sameSignature(saved.signature, signature);
      const column = {
        priority, signature, owner, cursor: 0, records: [], styled: [], measure: true,
        items: owner ? list.querySelectorAll(':scope > :is(.list-day-group, .today-group) > .task-row') : null,
        partial: match && !saved.complete ? saved : null,
      };
      active.set(list, column);
      resizeObserver.observe(list);
      if (!match || !saved.complete) {
        stats.misses++;
        continue;
      }
      stats.hits++;
      column.expected = saved.geometry;
      column.measure = false;
      const items = column.items || list.children;
      for (const { index, intrinsic } of saved.cards) {
        const card = items[index];
        if (!card) continue;
        // Rect dimensions can lose precision as a card's document coordinates grow.
        card.style.setProperty('--board-layout-height', intrinsic);
        card.setAttribute('data-board-layout', '');
        column.styled.push(card);
      }
      const entering = owner && enterAnimation(list);
      installed.push({ list, column, items, records: saved.cards, entering });
    }

    // Batch placeholder writes before checking the new layout.
    const invalid = installed.find(({ list, column, items, records, entering }) =>
      !sameGeometry(list, column, Boolean(entering)) ||
      records.some(record => !items[record.index] || !sameCardSize(items[record.index], record)));
    if (invalid) {
      const reason = sameGeometry(invalid.list, invalid.column, Boolean(invalid.entering)) ? 'card-geometry' : 'column-geometry';
      last = { geometryMismatch: true, reason, expected: invalid.column.expected,
        actual: geometry(invalid.list, invalid.column.owner) };
      invalidate(reason);
      return;
    }
    for (const { list, column, entering } of installed) {
      if (!entering) continue;
      // The entry translation affects only the scroll owner's vertical overflow.
      // Compare that dimension against the static measurement when translation ends.
      afterEnter(list, column, entering, () => {
        if (!sameGeometry(list, column)) {
          last = { geometryMismatch: true, reason: 'enter-geometry', expected: column.expected,
            actual: geometry(list, column.owner) };
          invalidate('enter-geometry');
        }
      });
    }
    last = {
      optimized: installed.reduce((count, entry) => count + entry.records.length, 0),
      pending: [...active.values()].filter(column => column.measure).length,
      cached: [...cache.values()].filter(record => record.complete).length,
      elapsedMs: performance.now() - started,
    };
    measureLater();
  }

  window.NanqiBoardLayout = { reconcile, get last() { return last; }, stats };
})();
