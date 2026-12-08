(() => {
  'use strict';
  const api = window.nanqi;
  const verbs = { complete: '完成', reopen: '恢复为待办', delete: '删除' };
  let active = false;

  function ask(preview, action) {
    return new Promise(resolve => {
      const previousFocus = document.activeElement;
      const following = preview.followingCount > 1;
      const legacy = preview.source === 'legacy' && following;
      const dialog = document.createElement('dialog');
      dialog.id = 'task-action-dialog';
      dialog.className = 'task-action-dialog';
      dialog.dataset.action = action;
      dialog.dataset.source = preview.source;
      dialog.setAttribute('aria-labelledby', 'task-action-title');
      dialog.innerHTML = '<form class="task-action-form">' +
        '<div class="task-action-body">' +
        '<h2 id="task-action-title"></h2>' +
        '<div class="task-action-task"><strong id="task-action-task-title"></strong><span id="task-action-task-date"></span></div>' +
        '<p id="task-action-legacy-warning" class="task-action-warning" hidden></p>' +
        '<fieldset id="task-action-scope"><legend>处理范围</legend>' +
        '<label class="task-action-option"><input type="radio" name="task-action-scope" value="single" checked><span>仅此项</span><small>1 项</small></label>' +
        '<label class="task-action-option"><input type="radio" name="task-action-scope" value="following"><span>此项及后续</span><small id="task-action-following-count"></small></label>' +
        '</fieldset>' +
        '<details id="task-action-preview"><summary id="task-action-preview-label"></summary><ol id="task-action-items"></ol></details>' +
        '<p id="task-action-error" role="alert" tabindex="-1"></p>' +
        '</div>' +
        '<div class="task-action-footer"><button type="button" id="task-action-cancel">取消</button><button type="submit" id="task-action-confirm"></button></div>' +
        '</form>';
      const get = selector => dialog.querySelector(selector);
      const form = get('form'), confirm = get('#task-action-confirm'), cancel = get('#task-action-cancel');
      const inputs = [...dialog.querySelectorAll('input[name="task-action-scope"]')];
      let saving = false, settled = false;
      get('#task-action-title').textContent = verbs[action] + (action === 'reopen' ? '？' : '计划？');
      get('#task-action-task-title').textContent = preview.task.title;
      get('#task-action-task-date').textContent = preview.task.date + ' · ' + preview.task.time;
      get('#task-action-scope').hidden = !following;
      get('#task-action-following-count').textContent = preview.followingCount + ' 项';
      get('#task-action-preview').hidden = !following;
      get('#task-action-preview').open = legacy;
      get('#task-action-preview-label').textContent = '核对此项及后续（' + preview.followingCount + ' 项）';
      if (legacy) {
        get('#task-action-legacy-warning').hidden = false;
        get('#task-action-legacy-warning').textContent = '请核对清单。';
        dialog.setAttribute('aria-describedby', 'task-action-legacy-warning');
      }
      const fragment = document.createDocumentFragment();
      for (const item of preview.items || []) {
        const li = document.createElement('li');
        li.dataset.taskId = item.id;
        const title = document.createElement('strong'), meta = document.createElement('span');
        title.textContent = item.title;
        meta.textContent = item.date + ' · ' + item.time + ' · ' + (item.done ? '已完成' : '待办') + (item.id === preview.task.id ? ' · 当前项' : '');
        li.append(title, meta);
        fragment.append(li);
      }
      get('#task-action-items').append(fragment);
      function scope() { return following && inputs[1].checked ? 'following' : 'single'; }
      function updateConfirm() {
        const multiple = scope() === 'following', count = multiple ? preview.followingCount : 1;
        confirm.textContent = saving ? '正在保存…' : verbs[action] + (multiple ? '（' + count + ' 项）' : '');
      }
      function setSaving(value) {
        saving = value;
        dialog.setAttribute('aria-busy', String(value));
        cancel.disabled = confirm.disabled = value;
        inputs.forEach(input => { input.disabled = value; });
        updateConfirm();
      }
      function finish(value) {
        if (settled) return;
        settled = true;
        if (dialog.open) dialog.close();
        dialog.remove();
        if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
        resolve(value);
      }
      inputs.forEach(input => input.addEventListener('change', updateConfirm));
      cancel.onclick = () => { if (!saving) finish(null); };
      dialog.addEventListener('cancel', event => {
        event.preventDefault();
        if (!saving) finish(null);
      });
      dialog.addEventListener('close', () => { if (!settled && !saving) finish(null); });
      form.onsubmit = async event => {
        event.preventDefault();
        if (saving) return;
        const selectedScope = scope();
        get('#task-action-error').textContent = '';
        setSaving(true);
        try {
          const result = await api.applyTaskAction({ id: preview.task.id, action, scope: selectedScope, token: selectedScope === 'following' ? preview.token : preview.singleToken });
          finish(result);
        } catch (error) {
          setSaving(false);
          get('#task-action-error').textContent = '操作未保存，请重试';
          get('#task-action-error').focus({ preventScroll: false });
        }
      };
      updateConfirm();
      document.body.append(dialog);
      dialog.showModal();
      if (following) inputs[0].focus({ preventScroll: true });
      else cancel.focus();
    });
  }

  async function act(id, action) {
    if (!Object.hasOwn(verbs, action)) throw new Error('操作无效');
    if (active) return null;
    active = true;
    try {
      const { preview, snapshot } = await api.beginTaskAction(id, action);
      return preview ? await ask(preview, action) : snapshot;
    } finally {
      active = false;
    }
  }
  window.NanqiTaskActions = Object.freeze({ act });
})();
