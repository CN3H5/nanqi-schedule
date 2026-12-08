(() => {
  const {icon} = window.NanqiIcons;
  const pad = value => String(value).padStart(2, '0');
  const dateKey = date => String(date.getFullYear()).padStart(4, '0') + '-' +
    pad(date.getMonth() + 1) + '-' + pad(date.getDate());
  const dateFromKey = key => new Date(key + 'T12:00:00');
  const inRange = date => date.getFullYear() >= 1 && date.getFullYear() <= 9999;
  const addDays = (date, days) => {
    const next = new Date(date);
    next.setDate(next.getDate() + days);
    return next;
  };

  function monthEditor(button, current, apply) {
    const field = document.createElement('input');
    field.type = 'text';
    field.className = 'picker-month-input';
    field.setAttribute('aria-label', '输入年月，例如 2026-12');
    field.title = '输入年月，例如 2026-12';
    field.maxLength = 16;
    field.hidden = true;
    button.after(field);

    function finish(save, refocus) {
      if (field.hidden) return;
      const match = /^\s*(\d{1,4})\s*[-./年 ]\s*(\d{1,2})\s*月?\s*$/.exec(field.value);
      const year = Number(match?.[1]), month = Number(match?.[2]);
      const valid = year >= 1 && month >= 1 && month <= 12;
      if (save && !valid && refocus) {
        field.setAttribute('aria-invalid', 'true');
        return;
      }
      field.hidden = true;
      field.removeAttribute('aria-invalid');
      button.hidden = false;
      if (save && valid) apply(dateFromKey(String(year).padStart(4, '0') + '-' + pad(month) + '-01'));
      if (refocus) button.focus({preventScroll: true});
    }

    button.onclick = () => {
      field.value = dateKey(current()).slice(0, 7);
      button.hidden = true;
      field.hidden = false;
      field.focus({preventScroll: true});
      field.select();
    };
    field.addEventListener('input', () => field.removeAttribute('aria-invalid'));
    field.addEventListener('keydown', event => {
      if (event.isComposing || !['Enter', 'Escape'].includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      finish(event.key === 'Enter', true);
    });
    field.addEventListener('blur', () => finish(true, false));
    return () => finish(false, false);
  }

  window.NanqiDateTimePicker = Object.freeze({monthEditor});
  if (typeof HTMLElement.prototype.showPopover !== 'function') return;

  const popup = document.createElement('div');
  popup.className = 'date-time-picker';
  popup.id = 'date-time-picker';
  popup.popover = 'manual';
  popup.setAttribute('role', 'dialog');
  popup.innerHTML = `
    <div class="picker-calendar">
      <div class="date-picker-header">
        <button type="button" class="icon-button" data-month-step="-1" aria-label="上个月">${icon('left')}</button>
        <button type="button" class="picker-month-toggle" title="编辑年月" aria-label="编辑年月"></button>
        <button type="button" class="icon-button" data-month-step="1" aria-label="下个月">${icon('right')}</button>
      </div>
      <div class="date-picker-week" aria-hidden="true">${[...'一二三四五六日'].map(day => '<span>' + day + '</span>').join('')}</div>
      <div class="date-picker-days"></div>
    </div>
    <div class="picker-clock">
      <div class="time-picker-columns">
        ${['小时', '分钟'].map((label, index) => `
          <div class="time-picker-column" data-time-column="${index}" role="group" aria-label="${label}">
            <div class="time-picker-label" aria-hidden="true">${label}</div>
            ${[-2, -1, 0, 1, 2].map(step => `<button type="button" data-time-step="${step}" tabindex="${step === 0 ? '0' : '-1'}" aria-pressed="${step === 0}"></button>`).join('')}
          </div>`).join('')}
      </div>
    </div>
    <div class="picker-actions">
      <button type="button" class="text-button" data-picker-action="clear">清除</button>
      <button type="button" class="small-button" data-picker-action="confirm">确定</button>
    </div>`;

  const calendar = popup.querySelector('.picker-calendar');
  const clock = popup.querySelector('.picker-clock');
  const days = popup.querySelector('.date-picker-days');
  const title = calendar.querySelector('.picker-month-toggle');
  const [prev, next] = calendar.querySelectorAll('[data-month-step]');
  const columns = [...popup.querySelectorAll('[data-time-column]')];
  const actions = popup.querySelector('.picker-actions');
  const clear = actions.querySelector('[data-picker-action=clear]');
  const confirm = actions.querySelector('[data-picker-action=confirm]');
  let active, shown, draftTime;
  const cancelMonth = monthEditor(title, () => shown, date => {
    shown = date;
    renderCalendar(false);
  });
  const observer = new ResizeObserver(position);

  function allowed(value) {
    const {min, max} = active.input;
    return (!min || value >= min) && (!max || value <= max);
  }

  function renderCalendar(focus) {
    const year = shown.getFullYear(), month = shown.getMonth();
    const first = new Date(shown);
    first.setDate(1);
    const start = addDays(first, -((first.getDay() + 6) % 7));
    const today = dateKey(new Date());
    const shownKey = dateKey(shown), selected = active.input.value;
    const cells = Array.from({length: 42}, (_, index) => addDays(start, index));
    const available = cells.find(day => dateKey(day) === shownKey && allowed(shownKey)) ||
      cells.find(day => day.getMonth() === month && allowed(dateKey(day)));
    const tabStop = available && dateKey(available);
    title.textContent = year + '年 ' + (month + 1) + '月';
    title.setAttribute('aria-label', '编辑年月，当前为' + title.textContent);
    prev.disabled = year === 1 && month === 0;
    next.disabled = year === 9999 && month === 11;
    days.innerHTML = cells.map(day => {
      if (!inRange(day)) return '<span></span>';
      const key = dateKey(day);
      return '<button type="button" data-picker-day="' + key + '" aria-label="' + key +
        '" aria-pressed="' + (key === selected) + '" tabindex="' + (key === tabStop ? 0 : -1) + '"' +
        (key === today ? ' aria-current="date"' : '') + (day.getMonth() !== month ? ' class="outside"' : '') +
        (allowed(key) ? '' : ' disabled') + '>' + day.getDate() + '</button>';
    }).join('');
    if (focus) (days.querySelector('[tabindex="0"]') || title).focus({preventScroll: true});
  }

  const wrap = (value, limit) => (value + limit) % limit;
  function renderTime(column) {
    const value = draftTime[column], limit = column === 0 ? 24 : 60;
    const label = column === 0 ? '小时' : '分钟';
    for (const row of columns[column].querySelectorAll('[data-time-step]')) {
      const text = pad(wrap(value + Number(row.dataset.timeStep), limit));
      row.textContent = text;
      row.setAttribute('aria-label', label + ' ' + text);
    }
  }

  function position() {
    if (!active) return;
    const {input, field} = active;
    const rect = field.getBoundingClientRect();
    if (!rect.width || !rect.height || input.disabled || rect.bottom <= 0 || rect.top >= innerHeight) {
      close();
      return;
    }
    const {width, height} = popup.getBoundingClientRect();
    const below = rect.bottom + 6, above = rect.top - height - 6;
    const top = below + height <= innerHeight - 8 ? below : above;
    popup.style.left = Math.max(8, Math.min(rect.left, innerWidth - width - 8)) + 'px';
    popup.style.top = Math.max(8, Math.min(top, innerHeight - height - 8)) + 'px';
  }

  function close(restoreFocus = false) {
    if (!active) return;
    const {trigger} = active;
    active = null;
    observer.disconnect();
    cancelMonth();
    trigger.setAttribute('aria-expanded', 'false');
    popup.hidePopover();
    popup.remove();
    if (restoreFocus) trigger.focus({preventScroll: true});
  }

  function open(field, input, trigger) {
    if (active?.trigger === trigger) return close(true);
    close();
    if (input.matches(':disabled, [readonly]') || !field.getClientRects().length) return;
    active = {input, field, trigger};
    const isDate = input.type === 'date';
    calendar.hidden = !isDate;
    clock.hidden = isDate;
    clear.hidden = !input.hasAttribute('data-picker-clear');
    confirm.hidden = isDate;
    actions.hidden = clear.hidden && confirm.hidden;
    popup.classList.toggle('is-clock', !isDate);
    popup.setAttribute('aria-label', trigger.getAttribute('aria-label'));
    (trigger.closest('dialog, .widget') || document.body).append(popup);
    if (isDate) {
      let value = input.value || dateKey(new Date());
      if (input.min && value < input.min) value = input.min;
      if (input.max && value > input.max) value = input.max;
      shown = dateFromKey(value);
      renderCalendar(false);
    } else {
      const now = new Date();
      draftTime = input.value ? input.value.split(':').slice(0, 2).map(Number) : [now.getHours(), now.getMinutes()];
      renderTime(0);
      renderTime(1);
    }
    popup.showPopover();
    trigger.setAttribute('aria-expanded', 'true');
    position();
    if (!active) return;
    observer.observe(field);
    const focus = isDate ? days.querySelector('[tabindex="0"]') || title : columns[0].querySelector('[data-time-step="0"]');
    focus.focus({preventScroll: true});
  }

  function commit(value) {
    const {input} = active;
    close(true);
    if (input.value === value) return;
    input.value = value;
    input.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
    input.dispatchEvent(new Event('change', {bubbles: true}));
  }

  function stepTime(column, step) {
    draftTime[column] = wrap(draftTime[column] + step, column === 0 ? 24 : 60);
    renderTime(column);
  }

  const commitTime = () => commit(draftTime.map(pad).join(':'));
  popup.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    const {pickerDay, monthStep, timeStep, pickerAction} = button.dataset;
    if (pickerDay) commit(pickerDay);
    if (monthStep) {
      shown.setDate(1);
      shown.setMonth(shown.getMonth() + Number(monthStep));
      renderCalendar(false);
      if (button.disabled) title.focus({preventScroll: true});
    }
    if (timeStep !== undefined) {
      const column = Number(button.closest('[data-time-column]').dataset.timeColumn);
      stepTime(column, Number(timeStep));
      columns[column].querySelector('[data-time-step="0"]').focus({preventScroll: true});
    }
    if (pickerAction === 'clear') commit('');
    if (pickerAction === 'confirm') commitTime();
  });

  const dateKeys = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7};
  popup.addEventListener('keydown', event => {
    if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return;
    const {key, target} = event;
    const day = target.dataset.pickerDay;
    const column = target.closest('[data-time-column]');
    if (key === 'Escape') close(true);
    else if (day && dateKeys[key]) {
      const date = addDays(dateFromKey(day), dateKeys[key]);
      if (inRange(date) && allowed(dateKey(date))) {
        shown = date;
        renderCalendar(true);
      }
    } else if (column && ['ArrowUp', 'ArrowDown', 'Enter'].includes(key)) {
      if (key === 'Enter') commitTime();
      else stepTime(Number(column.dataset.timeColumn), key === 'ArrowDown' ? 1 : -1);
    } else return;
    event.preventDefault();
    event.stopPropagation();
  });

  for (const column of columns) {
    column.addEventListener('wheel', event => {
      if (!active || !event.deltaY || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      stepTime(Number(column.dataset.timeColumn), Math.sign(event.deltaY));
    }, {passive: false});
  }

  for (const field of document.querySelectorAll('.picker-field')) {
    const input = field.querySelector('input');
    let trigger = field.querySelector('.picker-toggle');
    if (!trigger) {
      trigger = document.createElement('button');
      trigger.type = 'button';
      trigger.className = 'icon-button picker-toggle';
      const name = input.getAttribute('aria-label') || input.labels[0]?.textContent;
      trigger.setAttribute('aria-label', '选择' + name);
      trigger.innerHTML = icon(input.type === 'date' ? 'calendar' : 'clock');
      field.append(trigger);
    }
    trigger.setAttribute('aria-controls', popup.id);
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-haspopup', 'dialog');
    trigger.addEventListener('click', () => open(field, input, trigger));
    input.addEventListener('keydown', event => {
      if (!(event.key === 'F4' || (event.altKey && event.key === 'ArrowDown'))) return;
      event.preventDefault();
      open(field, input, trigger);
    });
  }

  document.addEventListener('pointerdown', event => {
    if (active && !popup.contains(event.target) && !active.trigger.contains(event.target)) close();
  }, true);
  document.addEventListener('focusin', event => {
    if (active && !popup.contains(event.target) && event.target !== active.trigger) close();
  });
  document.addEventListener('scroll', event => { if (event.target !== popup) position(); }, true);
  window.addEventListener('resize', position);
  window.addEventListener('blur', () => close());
})();
