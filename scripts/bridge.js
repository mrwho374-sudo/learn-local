// Load once at the end of the body. Bundles never contact a server.
(() => {
  const initial = window.__LESSON_INITIAL_DATA__;
  const artifact =
    initial?.mode === 'artifact' ||
    window.origin === 'null' ||
    !/^https?:$/.test(location.protocol);
  const en = /^en\b/i.test(document.documentElement.lang || navigator.language);
  const t = (zh, english) => (en ? english : zh);
  const style = document.createElement('style');
  style.id = 'll-bridge-style';
  style.textContent = `
    html {overflow-x:clip}
    .ll-root {
      --ll-bg:var(--background,#fff); --ll-fg:var(--foreground,#111827);
      --ll-card:var(--card,#f8fafc); --ll-muted:var(--muted-foreground,#475569);
      --ll-line:var(--card-border,var(--border,#cbd5e1));
      --ll-accent:var(--primary,#1d4ed8); --ll-on:var(--primary-foreground,white);
      margin:1.5rem auto 0; padding:clamp(.5rem,2vw,1rem);
      padding-bottom:calc(1.25rem + env(safe-area-inset-bottom,0px));
      max-width:52rem; width:100%; color:var(--ll-fg);
      line-height:1.65; overflow-wrap:anywhere;
    }
    @media(prefers-color-scheme:dark) {
      .ll-root {
        --ll-bg:var(--background,#0f172a); --ll-fg:var(--foreground,#f1f5f9);
        --ll-card:var(--card,#1e293b); --ll-muted:var(--muted-foreground,#cbd5e1);
        --ll-line:var(--card-border,var(--border,#475569));
        --ll-accent:var(--primary,#1d4ed8);
      }
    }
    .ll-root,.ll-root * {box-sizing:border-box; min-width:0}
    .ll-root [hidden] {display:none!important}
    .ll-card {background:var(--ll-card);border:1px solid var(--ll-line);border-radius:14px;padding:1rem}
    .ll-root summary,.ll-root button {min-height:44px;cursor:pointer;touch-action:manipulation;padding:.6rem .9rem}
    .ll-root summary {font-weight:600;color:var(--ll-muted)}
    .ll-item,.ll-root textarea {width:100%;color:var(--ll-fg);background:var(--ll-bg);padding:.75rem;
      border:1px solid var(--ll-line);border-radius:10px;white-space:pre-wrap}
    .ll-root label {font-weight:600}
    .ll-root textarea {font:inherit;font-size:16px;resize:vertical;display:block;margin-top:.6rem}
    .ll-actions {display:flex;flex-wrap:wrap;gap:.6rem;margin-top:.75rem}
    .ll-root button {font:inherit;max-width:100%;white-space:normal;border:1px solid var(--ll-line);
      color:var(--ll-fg);background:transparent;border-radius:10px}
    .ll-root .ll-btn {background:var(--ll-accent);color:var(--ll-on);border:none}
    .ll-root button:disabled {opacity:.6;cursor:wait}
    .ll-note,.ll-warning {display:block;color:var(--ll-muted);font-size:.9rem;margin-top:.6rem}
    @media(max-width:639px){.ll-actions button{flex:1 1 auto}}
  `;
  document.head.append(style);
  const root = document.createElement('section');
  root.className = 'll-root';
  root.innerHTML = `<div class="ll-card">
    <details class="ll-history" hidden><summary></summary><div class="ll-log"></div></details>
    <form>
      <label for="ll-input">${t('回答或追问', 'Your answer or follow-up question')}</label>
      <textarea id="ll-input" class="ll-textarea" rows="3" required></textarea>
      <div class="ll-actions"><button type="submit" class="ll-btn"></button></div>
      <output class="ll-note" aria-live="polite"></output><div class="ll-warning" role="status" hidden></div>
    </form></div>`;
  (document.querySelector('[data-lesson]') || document.body).append(root);
  const find = (selector) => root.querySelector(selector);
  const log = find('.ll-log'),
    form = find('form'),
    history = find('details');
  const field = find('#ll-input'),
    button = find('.ll-btn'),
    note = find('output');
  field.placeholder = t(
    '写下你的判断、疑问或实验发现…',
    'Write your reasoning, prediction or question…',
  );
  button.textContent = artifact
    ? t('复制提交包发给老师', 'Copy sync packet for tutor')
    : t('提交给老师', 'Send to tutor');
  let snapshot = {},
    waiting = null,
    busy = false,
    queue = Promise.resolve(),
    last = '';
  const clone = (value) => JSON.parse(JSON.stringify(value));
  function renderHistory(data) {
    const items = [
      ...(data.answers || []),
      ...(data.pending ? [data.pending] : []),
    ];
    const key = items.map((i) => i.id + ('text' in i ? 'a' : 'q')).join(',');
    if (last === key) return;
    last = key;
    history.hidden = !items.length;
    find('summary').textContent =
      t('过往问答记录', 'Past Q&A') + ' (' + items.length + ')';
    log.replaceChildren();
    for (const item of items) {
      const p = document.createElement('p');
      p.className = 'll-item';
      p.textContent =
        t('你　', 'You: ') +
        item.question +
        (item.text ? '\n' + t('老师　', 'Tutor: ') + item.text : '');
      log.append(p);
    }
    history.open = !!items.length;
  }

  if (artifact) {
    const lessonId =
      initial?.lessonId ||
      document.title.trim() ||
      location.pathname ||
      'lesson';
    const key = 'learn-local:v1:' + lessonId + ':' + (initial?.rev ?? '0');
    const warning = find('.ll-warning');
    function persist() {
      try {
        localStorage.setItem(
          key,
          JSON.stringify({ state: snapshot, updatedAt: Date.now() }),
        );
        warning.hidden = true;
        return true;
      } catch {
        warning.hidden = false;
        warning.textContent = t(
          '浏览器无法暂存。关闭前请复制提交包，粘贴到聊天中保存进度。',
          'Storage unavailable. Copy the packet into chat before leaving.',
        );
        return false;
      }
    }
    snapshot = clone(initial?.state || {});
    try {
      const cached = JSON.parse(localStorage.getItem(key));
      if (
        cached?.state &&
        typeof cached.state === 'object' &&
        !Array.isArray(cached.state)
      )
        snapshot = cached.state;
    } catch {}
    persist();
    renderHistory(initial || {});
    note.textContent = t(
      '单文件模式。复制提交包后，请粘贴回聊天。',
      'Standalone mode. Paste the copied packet into chat.',
    );
    const toggle = document.createElement('button'),
      packet = document.createElement('textarea');
    toggle.className = 'll-btn-secondary ll-toggle-packet';
    toggle.type = 'button';
    toggle.hidden = packet.hidden = true;
    packet.className = 'll-packet-text';
    packet.rows = 5;
    packet.readOnly = true;
    packet.setAttribute('aria-label', t('学习提交包', 'Lesson sync packet'));
    find('.ll-actions').append(toggle);
    form.append(packet);
    function show(visible) {
      packet.hidden = !visible;
      toggle.textContent = visible
        ? t('收起提交包', 'Hide sync packet')
        : t('查看提交包', 'View sync packet');
      if (visible) {
        packet.focus();
        packet.select();
      }
    }
    toggle.onclick = () => show(packet.hidden);
    async function send(question, state) {
      if (!question?.trim()) return false;
      if (state !== undefined) {
        snapshot = clone(state);
        persist();
      }
      const text = [
        '[learn-local-sync]',
        t('课程', 'Lesson') + ': ' + lessonId,
        t('回答/追问', 'Question/Answer') + ': ' + question.trim(),
        t('状态快照', 'State') + ': ' + JSON.stringify(snapshot),
        '[/learn-local-sync]',
      ].join('\n');
      packet.value = text;
      toggle.hidden = false;
      let copied = false;
      try {
        await navigator.clipboard.writeText(text);
        copied = true;
      } catch {
        show(true);
        try {
          copied = document.execCommand('copy');
        } catch {}
      }
      show(!copied);
      note.textContent = copied
        ? t('已复制，请粘贴回聊天发送。', 'Copied. Paste into chat to send.')
        : t(
            '请手动复制下方完整内容，粘贴回聊天。',
            'Copy the entire packet below and paste it into chat.',
          );
      return true;
    }
    // Script-only sandbox previews can block form submission.
    button.type = 'button';
    button.onclick = async (e) => {
      e.preventDefault();
      const value = field.value;
      if ((await send(value)) && field.value === value) field.value = '';
    };
    window.lesson = {
      mode: 'artifact',
      ready: Promise.resolve(clone(snapshot)),
      send,
      async save(state) {
        snapshot = clone(state);
        return { ok: persist(), mode: 'artifact' };
      },
    };
    return;
  }
  button.disabled = true;
  async function request(path, body) {
    const r = await fetch(
      path,
      body
        ? {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
          }
        : { cache: 'no-store' },
    );
    if (!r.ok) throw Error(String(r.status));
    return r.json();
  }
  function post(path, body) {
    const result = queue.then(() => request(path, body));
    queue = result.catch(() => {
      note.textContent = t(
        '保存失败，请检查服务后重试。',
        'Save failed. Check the lesson server.',
      );
    });
    return result;
  }
  function render(data) {
    renderHistory(data);
    waiting = data.pending?.id;
    button.disabled = busy || !!waiting;
    note.textContent = waiting
      ? t(
          '已保存。会话结束后可在聊天中续课。',
          'Saved. Resume in chat if the session ended.',
        )
      : '';
  }
  async function sync() {
    try {
      const data = await request('_status');
      const answer = data.answers.find((a) => a.id === waiting);
      if (answer?.reload) {
        location.reload();
        return;
      }
      render(data);
      if (answer)
        window.dispatchEvent(
          new CustomEvent('lessonreply', { detail: answer }),
        );
    } catch {
      note.textContent = t(
        '服务已断开，请在聊天中续课。',
        'Disconnected. Resume in chat.',
      );
    }
    if (waiting) setTimeout(sync, 1400);
  }
  const ready = request('_status')
    .then((data) => {
      snapshot = data.state;
      render(data);
      if (waiting) setTimeout(sync, 1400);
      return snapshot;
    })
    .catch((e) => {
      note.textContent = t(
        '连接失败，请使用课程链接或索取单文件版。',
        'Use the lesson URL or ask for a standalone file.',
      );
      throw e;
    });
  async function send(question, state) {
    await ready;
    if (waiting || busy || !question.trim()) return false;
    busy = button.disabled = true;
    if (state !== undefined) snapshot = clone(state);
    try {
      const r = await post('_ask', { state: snapshot, question });
      waiting = r.id;
      last = '';
      busy = false;
      await sync();
      return true;
    } catch {
      busy = false;
      button.disabled = false;
      return false;
    }
  }
  form.onsubmit = async (e) => {
    e.preventDefault();
    const value = field.value;
    if ((await send(value)) && field.value === value) field.value = '';
  };
  window.lesson = {
    mode: 'local',
    ready,
    send,
    async save(state) {
      await ready;
      snapshot = clone(state);
      return post('_save', { state: snapshot });
    },
  };
})();
