/* Админка афиши: вход по логину, список событий, редактор, публикация.
   Разделы файла:
   вход · загрузка · список · редактор · площадки · источники и проверки ·
   организаторы · статистика · массовые действия · горячие клавиши. */
(function () {
  'use strict';

  const API_BASE = '/admin';

  const $ = (sel) => document.querySelector(sel);
  const TOKEN_KEY = 'afisha-admin-token';
  const USER_KEY = 'afisha-admin-user';

  const state = {
    token: localStorage.getItem(TOKEN_KEY) || null,
    selected: new Set(),
    activeIndex: -1,
    user: null,
    venues: [],
    published: [],
    drafts: [],
    counts: {},
    filter: 'drafts',
    query: '',
    editing: null,
    editingKind: 'draft',
    sources: [],
    sourceGroups: [],
  };

  /* ── Вход ──────────────────────────────────────────── */

  function showLogin(message) {
    $('#modal').hidden = false;
    $('#user-badge').hidden = true;
    $('#btn-logout').hidden = true;
    $('#login-error').hidden = !message;
    if (message) $('#login-error').textContent = message;
    const login = $('#login-form').login;
    if (login) setTimeout(() => login.focus(), 50);
  }

  function hideLogin() {
    $('#modal').hidden = true;
    $('#login-error').hidden = true;
  }

  function setUser(user) {
    state.user = user;
    localStorage.setItem(USER_KEY, JSON.stringify(user || null));
    const badge = $('#user-badge');
    if (user) {
      badge.hidden = false;
      badge.textContent = user.name || user.login;
      badge.title = `${user.login} · ${user.role || 'admin'}`;
      $('#btn-logout').hidden = false;
    } else {
      badge.hidden = true;
      $('#btn-logout').hidden = true;
    }
  }

  $('#login-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const login = form.login.value.trim();
    const password = form.password.value;
    try {
      const res = await fetch(API_BASE + '/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ login, password }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'неверный логин или пароль');
      state.token = data.token;
      localStorage.setItem(TOKEN_KEY, data.token);
      setUser({ login: data.login, name: data.name, role: data.role });
      hideLogin();
      form.password.value = '';
      await load();
      toast(`Здравствуйте, ${data.name || data.login}`);
    } catch (err) {
      showLogin(err.message);
    }
  });

  $('#btn-logout').addEventListener('click', async () => {
    try {
      await fetch(API_BASE + '/api/logout', {
        method: 'POST',
        headers: { 'X-Admin-Token': state.token || '', 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: state.token }),
      });
    } catch (_) { /* всё равно выходим */ }
    state.token = null;
    localStorage.removeItem(TOKEN_KEY);
    setUser(null);
    state.published = [];
    state.drafts = [];
    $('#list').innerHTML = '';
    $('#sub').textContent = 'выход выполнен';
    showLogin();
  });

  /* ── API ───────────────────────────────────────────── */

  async function api(path, { method = 'GET', body } = {}) {
    const headers = { 'X-Admin-Token': state.token || '' };
    if (body) headers['Content-Type'] = 'application/json';
    const res = await fetch(API_BASE + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    if (res.status === 401) {
      setUser(null);
      showLogin('Сессия истекла — войдите снова');
      throw new Error('нужен вход');
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  /* ── Утилиты ───────────────────────────────────────── */

  const WD = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];
  const MON = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];

  function fmtDate(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    const city = new Date(d.toLocaleString('en-US', { timeZone: 'Asia/Yekaterinburg' }));
    const hh = String(city.getHours()).padStart(2, '0');
    const mm = String(city.getMinutes()).padStart(2, '0');
    return `${city.getDate()} ${MON[city.getMonth()]}, ${WD[city.getDay()]} · ${hh}:${mm}`;
  }

  function money(e) {
    if (e.is_free) return 'бесплатно';
    const min = e.price_min, max = e.price_max;
    if (min == null && max == null) return '—';
    if (min != null && max != null && min !== max) return `${min}–${max} ₽`;
    return `${min != null ? min : max} ₽`;
  }

  function venueName(id) {
    const v = state.venues.find((x) => x.id === id);
    return v ? (v.short_name || v.name) : id;
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function toast(msg, ms = 2600) {
    const el = $('#toast');
    el.textContent = msg;
    el.classList.add('is-visible');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.remove('is-visible'), ms);
  }

  /* ── Загрузка и рендер ─────────────────────────────── */

  async function boot() {
    // токен из ссылки (сервисный) — удобно для быстрого доступа
    const url = new URL(location.href);
    const fromUrl = url.searchParams.get('token');
    if (fromUrl) {
      state.token = fromUrl;
      localStorage.setItem(TOKEN_KEY, fromUrl);
      url.searchParams.delete('token');
      history.replaceState(null, '', url.pathname + url.search + url.hash);
    }
    if (!state.token) { showLogin(); return; }

    try {
      const me = await api('/api/me');
      setUser(me.user);
      hideLogin();
      await load();
    } catch (err) {
      if (err.message !== 'нужен вход') showLogin(err.message);
    }
  }

  async function load() {
    try {
      const data = await api('/api/state');
      state.venues = data.venues || [];
      state.published = data.published || [];
      state.drafts = data.drafts || [];
      state.counts = data.counts || {};
      state.trash = data.trash || [];
      renderVenueSelect();
      renderFilters();
      renderList();
      refreshOrgBadge();
      if (!document.querySelector('.keys-hint')) {
        const hint = document.createElement('p');
        hint.className = 'keys-hint';
        hint.innerHTML = 'Клавиши: <b>j</b>/<b>k</b> — выбор · <b>Enter</b> — открыть · <b>P</b> — опубликовать · <b>R</b> — отклонить · <b>/</b> — поиск';
        const toolbar = document.querySelector('.toolbar');
        if (toolbar) toolbar.appendChild(hint);
      }
      const c = state.counts;
      $('#sub').textContent = `${c.published} опубликовано · ${c.drafts} черновиков · ${c.trash || 0} в корзине · ${c.venues} площадок`;
    } catch (err) {
      if (err.message !== 'нужен вход') toast('Не удалось загрузить: ' + err.message, 5000);
    }
  }

  function renderVenueSelect() {
    $('#venue-select').innerHTML = state.venues
      .map((v) => `<option value="${esc(v.id)}">${esc(v.short_name || v.name)} — ${esc(v.address)}</option>`)
      .join('');
  }

  function renderFilters() {
    const counts = {
      drafts: state.drafts.length,
      published: state.published.length,
      trash: (state.trash || []).length,
      review: state.drafts.filter((d) => d.review_reason).length,
      organizer: [...state.drafts, ...state.published].filter((e) => e.source === 'organizer').length,
    };
    const items = [
      ['drafts', 'Черновики', counts.drafts],
      ['review', 'На проверку', counts.review],
      ['organizer', 'От площадок', counts.organizer],
      ['published', 'Опубликованные', counts.published],
      ['all', 'Все', counts.drafts + counts.published],
      ['trash', 'Корзина', counts.trash],
    ];
    $('#filters').innerHTML = items.map(([id, label, n]) => `
      <button class="chip" type="button" role="tab" data-filter="${id}" aria-selected="${state.filter === id}">
        ${label}<span class="n">${n}</span>
      </button>`).join('');
  }

  function visibleItems() {
    const q = state.query.trim().toLowerCase();
    if (state.filter === 'trash') {
      let items = (state.trash || []).map((e) => ({ e, kind: 'trash' }));
      if (q) items = items.filter(({ e }) => [e.title, venueName(e.venue_id)].filter(Boolean).join(' ').toLowerCase().includes(q));
      return items;
    }
    let rows = [];
    if (state.filter === 'review') {
      rows = state.drafts.filter((e) => e.review_reason).map((e) => ({ e, kind: 'draft' }));
    } else if (state.filter === 'organizer') {
      rows = [...state.drafts.filter((e) => e.source === 'organizer').map((e) => ({ e, kind: 'draft' })),
        ...state.published.filter((e) => e.source === 'organizer').map((e) => ({ e, kind: 'published' }))];
    } else {
      if (state.filter !== 'published') rows = rows.concat(state.drafts.map((e) => ({ e, kind: 'draft' })));
      if (state.filter !== 'drafts') rows = rows.concat(state.published.map((e) => ({ e, kind: 'published' })));
    }
    if (q) {
      rows = rows.filter(({ e }) => [e.title, venueName(e.venue_id), e.hall, e.genre, (e.tags || []).join(' ')]
        .filter(Boolean).join(' ').toLowerCase().includes(q));
    }
    rows.sort((a, b) => String(a.e.date_start).localeCompare(String(b.e.date_start)));
    return rows;
  }

  function renderList() {
    const rows = visibleItems();

    if (state.filter === 'trash') {
      $('#list').innerHTML = rows.length
        ? `<div class="trash-head">
             <b>${rows.length} в корзине</b>
             <span>Удаляется автоматически через 7 дней</span>
             <button class="btn btn--ghost" type="button" id="btn-empty-trash">Очистить корзину</button>
           </div>` + rows.map(({ e }) => `
            <div class="item item--trash">
              <div class="item__date">${esc(fmtDate(e.date_start))}</div>
              <div>
                <div class="item__title">${esc(e.title)}</div>
                <div class="item__meta">${esc(venueName(e.venue_id))} · удалено ${esc(String(e.trash_by || ''))} · осталось ${e.trash_days_left} дн.</div>
                ${e.trash_reason ? `<div class="item__meta item__reason">Причина: ${esc(e.trash_reason)}</div>` : ''}
              </div>
              <div class="item__price"></div>
              <div class="item__venue"></div>
              <span class="trash-actions">
                <button class="btn btn--mini" type="button" data-restore="${esc(e.id)}">Восстановить</button>
                <button class="btn btn--mini btn--danger" type="button" data-purge="${esc(e.id)}">Удалить</button>
              </span>
            </div>`).join('')
        : `<div class="empty"><b>Корзина пуста</b><p>Сюда попадают отклонённые события. Они хранятся 7 дней, потом удаляются сами.</p></div>`;
      const clear = $('#btn-empty-trash');
      if (clear) clear.addEventListener('click', emptyTrash);
      return;
    }

    if (!rows.length) {
      $('#list').innerHTML = `<div class="empty"><b>${state.filter === 'drafts' ? 'Черновиков нет' : 'Ничего не найдено'}</b>
        <p>${state.filter === 'drafts'
          ? 'Запустите tools/parse_afisha.py или добавьте событие вручную кнопкой «+ Событие».'
          : 'Попробуйте изменить фильтр или запрос.'}</p></div>`;
      return;
    }
    if (state.activeIndex >= rows.length) state.activeIndex = rows.length - 1;
    $('#list').innerHTML = rows.map(({ e, kind }, index) => `
      <div class="item ${kind === 'draft' ? 'item--draft' : ''}" role="button" tabindex="0" data-id="${esc(e.id)}" data-kind="${kind}" data-index="${index}">
        <label class="item__pick"><input type="checkbox" data-pick="${esc(e.id)}" ${state.selected.has(e.id) ? 'checked' : ''} aria-label="Выбрать"></label>
        ${e.image_url ? `<img class="item__thumb" src="${esc(e.image_url)}" alt="" loading="lazy">` : '<span class="item__thumb item__thumb--empty"></span>'}
        <div class="item__date">${esc(fmtDate(e.date_start))}</div>
        <div class="item__main">
          <div class="item__title">${esc(e.title)}</div>
          <div class="item__meta">${esc(e.genre || '')}${e.hall ? ' · ' + esc(e.hall) : ''} · ${esc(venueName(e.venue_id))}${e.source === 'organizer' ? ' · от площадки' : e.source === 'suggest' ? ' · предложка' : ''}</div>
        </div>
        <div class="item__price">${esc(money(e))}</div>
        <div class="item__venue">${esc(e.age_limit || '')}</div>
        <span class="status status--${kind === 'draft' ? (e.review_reason ? 'review' : 'draft') : 'published'}">${
          kind === 'draft' ? (e.review_reason ? 'на проверку' : 'черновик') : 'опубликовано'}</span>
      </div>`).join('');
    renderBulk();
    highlightActive();
  }

  /* ── Редактор ──────────────────────────────────────── */

  const EVENT_TYPES = {
    'Концерт': ['Классическая музыка', 'Эстрада', 'Рок', 'Джаз', 'Фолк', 'Хип-хоп', 'Электронная музыка',
      'Органная музыка', 'Хор', 'Бард', 'Шансон', 'Инструментальная'],
    'Спектакль': ['Драма', 'Комедия', 'Трагедия', 'Мюзикл', 'Балет', 'Опера', 'Кукольный',
      'Моноспектакль', 'Экспериментальный', 'Детский спектакль'],
    'Лекция': ['История', 'Искусство', 'Наука', 'Психология', 'Краеведение', 'Литература',
      'Медицина', 'Экономика', 'Философия'],
    'Мастер-класс': ['Творчество', 'Музыка', 'Танцы', 'Театр', 'Фотография', 'Кулинария',
      'Ремёсла', 'Компьютеры и IT', 'Детям', 'Здоровье'],
    'Выставка': ['Живопись', 'Графика', 'Скульптура', 'Фотография', 'Декоративно-прикладное',
      'Современное искусство', 'История', 'Краеведение', 'Детская', 'Иконы'],
    'Экскурсия': ['Городская', 'Музейная', 'Пешеходная', 'Автобусная', 'Тематическая',
      'Природа', 'Краеведение', 'Для детей'],
    'Фестиваль': ['Музыкальный', 'Театральный', 'Литературный', 'Гастрономический',
      'Фольклорный', 'Культурный', 'Детский'],
    'Кинопоказ': ['Художественное кино', 'Документальное', 'Анимация', 'Классика', 'Детское'],
    'Встреча': ['Творческий вечер', 'Клуб', 'Лекторий', 'Литературная', 'Игровая', 'Дискуссия'],
    'Детям': ['Сказка', 'Игры', 'Творчество', 'Музыка', 'Наука', 'Детский спектакль'],
    'Другое': ['Разное'],
  };
  const GENRES = Object.values(EVENT_TYPES).flat().filter((g, i, all) => all.indexOf(g) === i);

  function fillTypeControls() {
    const typeSelect = $('#event-type-select');
    if (typeSelect) {
      typeSelect.innerHTML = '<option value="">— не указан —</option>' +
        Object.keys(EVENT_TYPES).map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join('');
    }
    const list = $('#genre-list');
    if (list) {
      list.innerHTML = GENRES.map((g) => `<option value="${esc(g)}"></option>`).join('');
    }
  }

  function renderGenreBox(selected) {
    const box = $('#genres-box');
    if (!box) return;
    const chosen = new Set(selected || []);
    box.innerHTML = GENRES.map((g) => `
      <label class="genre-chip">
        <input type="checkbox" name="genres" value="${esc(g)}"${chosen.has(g) ? ' checked' : ''}>
        <span>${esc(g)}</span>
      </label>`).join('');
  }

  function readGenres() {
    return [...document.querySelectorAll('#genres-box input[name="genres"]:checked')].map((i) => i.value);
  }

  function openEditor(record, kind) {
    state.editing = record;
    state.editingKind = kind;
    const form = $('#form');
    const isNew = kind === 'new';

    $('#editor-kicker').textContent = isNew ? 'Новое событие' : kind === 'draft' ? 'Черновик' : 'Опубликовано';
    $('#editor-title').textContent = isNew ? 'Добавить вручную' : record.title;
    $('#btn-publish').hidden = isNew || kind === 'published';
    $('#btn-reject').hidden = isNew;
    $('#btn-save').textContent = isNew ? 'Добавить и опубликовать' : 'Сохранить';

    form.title.value = record.title || '';
    form.date_start.value = record.date_start ? String(record.date_start).slice(0, 16) : '';
    if (form.date_end) form.date_end.value = record.date_end ? String(record.date_end).slice(0, 16) : '';
    form.genre.value = record.genre || '';
    if (form.district) form.district.value = record.district || '';
    if (form.event_type) form.event_type.value = record.event_type || '';
    form.venue_id.value = record.venue_id || (state.venues[0] && state.venues[0].id) || '';
    form.hall.value = record.hall || '';
    form.price_min.value = record.price_min ?? '';
    form.price_max.value = record.price_max ?? '';
    form.is_free.checked = !!record.is_free;
    form.age_limit.value = record.age_limit || '';
    form.tags.value = (record.tags || []).join(', ');
    form.ticket_url.value = record.ticket_url || '';
    form.description.value = record.description || '';
    if (form.performers) {
      form.performers.value = (record.performers || [])
        .map((p) => [p.name, p.role, p.genre, p.note].filter(Boolean).join(' | '))
        .join('\n');
    }
    if (form.announce) form.announce.value = record.announce || '';
    renderGenreBox(record.genres || []);

    const src = record.source_url
      ? `Источник: <a href="${esc(record.source_url)}" target="_blank" rel="noopener">${esc(record.source || 'сайт площадки')}</a>`
      : 'Источник: добавлено вручную';
    const review = record.review_note
      ? `<div class="review-note"><b>${esc(record.review_reason || 'на проверку')}</b>${esc(record.review_note)}</div>`
      : '';
    $('#source-hint').innerHTML = `${review}${src}${record.id ? ' · id <code>' + esc(record.id) + '</code>' : ''}`;

    $('#editor').hidden = false;
  }

  function closeEditor() {
    $('#editor').hidden = true;
    state.editing = null;
  }

  function parsePerformers(text) {
    return String(text || '').split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .slice(0, 20)
      .map((line) => {
        const parts = line.split('|').map((p) => p.trim());
        return { name: parts[0] || '', role: parts[1] || '', genre: parts[2] || '', note: parts[3] || '' };
      })
      .filter((p) => p.name);
  }

  function readForm() {
    const form = $('#form');
    let dateValue = form.date_start.value;
    if (dateValue && dateValue.length === 16) dateValue += ':00+05:00';
    let endValue = form.date_end ? form.date_end.value : '';
    if (endValue && endValue.length === 16) endValue += ':00+05:00';
    return {
      title: form.title.value,
      date_start: dateValue,
      date_end: endValue || null,
      genre: form.genre.value,
      district: form.district ? form.district.value : '',
      event_type: form.event_type ? (form.event_type.value || null) : undefined,
      venue_id: form.venue_id.value,
      hall: form.hall.value,
      price_min: form.price_min.value === '' ? null : Number(form.price_min.value),
      price_max: form.price_max.value === '' ? null : Number(form.price_max.value),
      is_free: form.is_free.checked,
      age_limit: form.age_limit.value,
      tags: form.tags.value,
      genres: readGenres(),
      ticket_url: form.ticket_url.value,
      description: form.description.value,
      performers: parsePerformers(form.performers ? form.performers.value : ''),
      announce: form.announce ? form.announce.value : '',
    };
  }

  /* ── Сообщение площадке ────────────────────────────── */

  async function messageVenue() {
    const record = state.editing;
    if (!record || !record.venue_id) {
      toast('Сначала выберите событие площадки');
      return;
    }
    const text = window.prompt('Сообщение площадке:', `Про «${record.title}»: `);
    if (!text) return;
    try {
      const result = await api('/api/notify', { method: 'POST', body: { venue_id: record.venue_id, text } });
      toast(result.sent ? 'Сообщение отправлено' : 'Не отправлено: ' + (result.reason || 'нет канала'));
    } catch (err) {
      toast('Ошибка: ' + err.message);
    }
  }

  /* ── Статистика ────────────────────────────────────── */

  function openStats() {
    const modal = $('#stats-modal');
    const summary = $('#stats-summary');
    const tbody = $('#stats-table tbody');
    modal.hidden = false;
    summary.textContent = 'загрузка…';
    tbody.innerHTML = '';

    api('/api/stats').then((data) => {
      if (!data.configured) {
        summary.textContent = 'Сервис аналитики не подключён. Задайте AFISHA_ANALYTICS_URL и AFISHA_ANALYTICS_TOKEN при запуске админки.';
        return;
      }
      if (data.error) {
        summary.textContent = 'Не удалось получить статистику: ' + data.error;
        return;
      }
      const rows = data.events || [];
      summary.textContent = `Просмотров: ${data.total_views || 0} · переходов «Купить»: ${data.total_clicks || 0} · обновлено ${(data.updated || '').replace('T', ' ').slice(0, 16)}`;
      if (!rows.length) {
        summary.textContent += ' · пока нет данных';
        return;
      }
      tbody.innerHTML = rows.slice(0, 100).map((r) => {
        const ctr = r.views ? Math.round((r.clicks / r.views) * 100) + '%' : '—';
        return `<tr><td>${esc(r.title || r.id)}</td><td>${esc(fmtDate(r.date_start))}</td>
          <td>${r.views}</td><td>${r.clicks}</td><td>${ctr}</td></tr>`;
      }).join('');
    }).catch((err) => {
      summary.textContent = 'Ошибка: ' + err.message;
    });
  }

  $('#btn-stats').addEventListener('click', openStats);
  $('#btn-message').addEventListener('click', messageVenue);
  $('#btn-stats-close').addEventListener('click', () => { $('#stats-modal').hidden = true; });
  $('#stats-modal').addEventListener('click', (ev) => {
    if (ev.target === $('#stats-modal')) $('#stats-modal').hidden = true;
  });

  /* ── Действия ──────────────────────────────────────── */

  async function save(ev) {
    ev.preventDefault();
    const fields = readForm();
    try {
      if (state.editingKind === 'new') {
        const created = await api('/api/create', { method: 'POST', body: { fields } });
        toast('Событие добавлено: ' + created.title);
      } else {
        await api('/api/update', { method: 'POST', body: { id: state.editing.id, fields } });
        toast('Сохранено');
      }
      closeEditor();
      await load();
    } catch (err) {
      if (err.message !== 'нужен вход') toast('Ошибка: ' + err.message, 5000);
    }
  }

  async function restoreFromTrash(id) {
    try {
      await api('/api/restore', { method: 'POST', body: { id } });
      toast('Возвращено в черновики');
      await load();
    } catch (err) {
      toast('Ошибка: ' + err.message, 5000);
    }
  }

  async function purgeFromTrash(id) {
    const ok = await askConfirm('Удалить событие навсегда? Восстановить будет нельзя.',
      { danger: true, yes: 'Удалить' });
    if (!ok) return;
    try {
      await api('/api/purge', { method: 'POST', body: { id } });
      toast('Удалено навсегда');
      await load();
    } catch (err) {
      toast('Ошибка: ' + err.message, 5000);
    }
  }

  async function emptyTrash() {
    const ok = await askConfirm('Очистить корзину полностью? Все записи удалятся навсегда.',
      { danger: true, yes: 'Очистить' });
    if (!ok) return;
    try {
      const res = await api('/api/empty-trash', { method: 'POST', body: {} });
      toast('Удалено: ' + res.removed);
      await load();
    } catch (err) {
      toast('Ошибка: ' + err.message, 5000);
    }
  }

  function askConfirm(message, options = {}) {
    return new Promise((resolve) => {
      const overlay = document.createElement('div');
      overlay.className = 'confirm';
      overlay.innerHTML = `
        <div class="confirm__box" role="dialog" aria-modal="true">
          <p class="confirm__text">${esc(message)}</p>
          <div class="confirm__actions">
            <button class="btn btn--ghost" type="button" data-answer="no">Отмена</button>
            <button class="btn ${options.danger ? 'btn--danger' : 'btn--ok'}" type="button" data-answer="yes">${esc(options.yes || 'Да')}</button>
          </div>
        </div>`;
      const finish = (answer) => {
        overlay.remove();
        document.removeEventListener('keydown', onKey);
        resolve(answer);
      };
      const onKey = (ev) => {
        if (ev.key === 'Escape') finish(false);
        if (ev.key === 'Enter') finish(true);
      };
      overlay.addEventListener('click', (ev) => {
        if (ev.target === overlay) finish(false);
        const btn = ev.target.closest('[data-answer]');
        if (!btn) return;
        finish(btn.dataset.answer === 'yes');
      });
      document.addEventListener('keydown', onKey);
      document.body.appendChild(overlay);
      const yes = overlay.querySelector('[data-answer="yes"]');
      if (yes) yes.focus();
    });
  }

  function renderBulk() {
    const bar = $('#bulk');
    if (!bar) return;
    const list = ['drafts', 'review', 'organizer', 'all'].includes(state.filter);
    bar.hidden = !list;
    $('#bulk-count').textContent = state.selected.size ? `выбрано ${state.selected.size}` : 'ничего не выбрано';
    const all = visibleItems();
    const allPicked = all.length > 0 && all.every(({ e }) => state.selected.has(e.id));
    const pickAll = $('#pick-all');
    if (pickAll) pickAll.checked = allPicked;
  }

  async function bulkAction(status) {
    const ids = [...state.selected];
    if (!ids.length) { toast('Сначала выберите события'); return; }
    const verb = status === 'published' ? 'опубликовать' : status === 'rejected' ? 'отклонить' : 'снять с публикации';
    let reason = '';
    if (status === 'rejected') {
      reason = await askReason(`Причина отклонения ${ids.length} событий:`, { danger: true });
      if (reason === null) return;
    } else {
      const ok = await askConfirm(`${verb} ${ids.length} шт.?`, { yes: 'Да' });
      if (!ok) return;
    }
    try {
      const res = await api('/api/bulk', { method: 'POST', body: { ids, status, reason } });
      toast(`Готово: ${res.done}${res.failed ? `, не удалось: ${res.failed}` : ''}`);
      state.selected.clear();
      await load();
    } catch (err) {
      toast('Ошибка: ' + err.message, 6000);
    }
  }

  function highlightActive() {
    document.querySelectorAll('#list .item').forEach((row) => {
      row.classList.toggle('item--active', Number(row.dataset.index) === state.activeIndex);
    });
    const active = document.querySelector('#list .item--active');
    if (active) active.scrollIntoView({ block: 'nearest' });
  }

  async function quickStatus(status) {
    const row = document.querySelector('#list .item--active');
    if (!row) { toast('Выберите строку: j / k'); return; }
    let reason = '';
    if (status === 'rejected') {
      reason = await askReason('Причина отклонения — её увидит площадка:', { danger: true });
      if (reason === null) return;
    }
    try {
      await api('/api/status', { method: 'POST', body: { id: row.dataset.id, status } });
      toast(status === 'published' ? 'Опубликовано' : status === 'rejected' ? 'Отклонено · в корзине' : 'Возвращено в черновики');
      await load();
    } catch (err) {
      toast('Ошибка: ' + err.message, 6000);
    }
  }

  document.addEventListener('keydown', (ev) => {
    const tag = (ev.target.tagName || '').toLowerCase();
    const typing = ['input', 'textarea', 'select'].includes(tag);
    const anyModal = [...document.querySelectorAll('.modal')].some((m) => !m.hidden);

    if (ev.key === 'Escape') {
      if (anyModal) {
        document.querySelectorAll('.modal').forEach((m) => { if (m.id !== 'modal') m.hidden = true; });
        return;
      }
      if (!$('#editor').hidden) { closeEditor(); return; }
      state.activeIndex = -1;
      highlightActive();
      return;
    }

    if (typing || anyModal) return;

    if (ev.key === '/') {
      ev.preventDefault();
      $('#search').focus();
      return;
    }

    const rows = [...document.querySelectorAll('#list .item')];
    if (!rows.length) return;

    if (ev.key === 'j' || ev.key === 'k') {
      ev.preventDefault();
      const step = ev.key === 'j' ? 1 : -1;
      state.activeIndex = Math.min(rows.length - 1, Math.max(0, (state.activeIndex < 0 ? 0 : state.activeIndex + step)));
      highlightActive();
      return;
    }

    if (ev.key === 'Enter') {
      const row = document.querySelector('#list .item--active');
      if (row) { ev.preventDefault(); row.click(); }
      return;
    }

    if (ev.key === 'p') { ev.preventDefault(); quickStatus('published'); }
    if (ev.key === 'r') { ev.preventDefault(); quickStatus('rejected'); }
    if (ev.key === 'x') {
      const row = document.querySelector('#list .item--active');
      const pick = row && row.querySelector('[data-pick]');
      if (pick) { ev.preventDefault(); pick.checked = !pick.checked; pick.dispatchEvent(new Event('change', { bubbles: true })); }
    }
  });

  function askReason(message, options = {}) {
    return new Promise((resolve) => {
      const overlay = document.createElement('div');
      overlay.className = 'confirm';
      overlay.innerHTML = `
        <div class="confirm__box" role="dialog" aria-modal="true">
          <p class="confirm__text">${esc(message)}</p>
          <textarea class="confirm__input" rows="3" maxlength="300" placeholder="Например: не хватает описания и постера"></textarea>
          <div class="confirm__actions">
            <button class="btn btn--ghost" type="button" data-answer="no">Отмена</button>
            <button class="btn ${options.danger ? 'btn--danger' : 'btn--ok'}" type="button" data-answer="yes">${esc(options.yes || 'Отклонить')}</button>
          </div>
        </div>`;
      const box = overlay.querySelector('.confirm__input');
      const finish = (value) => {
        overlay.remove();
        document.removeEventListener('keydown', onKey);
        resolve(value);
      };
      const onKey = (ev) => {
        if (ev.key === 'Escape') finish(null);
        if (ev.key === 'Enter' && ev.ctrlKey) finish(box.value.trim() || 'не указана');
      };
      overlay.addEventListener('click', (ev) => {
        if (ev.target === overlay) finish(null);
        const btn = ev.target.closest('[data-answer]');
        if (!btn) return;
        finish(btn.dataset.answer === 'yes' ? (box.value.trim() || 'не указана') : null);
      });
      document.addEventListener('keydown', onKey);
      document.body.appendChild(overlay);
      box.focus();
    });
  }

  async function setStatus(status) {
    if (!state.editing) return;
    let reason = '';
    if (status === 'rejected') {
      reason = await askReason('Причина отклонения — её увидит площадка:', { danger: true });
      if (reason === null) return;
    }
    try {
      await api('/api/status', { method: 'POST', body: { id: state.editing.id, status, reason } });
      toast(status === 'published' ? 'Опубликовано' : status === 'rejected' ? 'Отклонено · в корзине' : 'Возвращено в черновики');
      closeEditor();
      await load();
    } catch (err) {
      if (err.message !== 'нужен вход') toast('Ошибка: ' + err.message, 5000);
    }
  }

  /* ── Организаторы площадок ─────────────────────────── */

  let pendingOrgs = 0;

  async function refreshOrgBadge() {
    try {
      const data = await api('/api/organizers');
      pendingOrgs = (data.organizers || []).filter((o) => o.status === 'pending').length;
      const btn = $('#btn-orgs');
      if (btn) btn.textContent = pendingOrgs ? `Организаторы · ${pendingOrgs}` : 'Организаторы';
    } catch (_) { /* нет доступа — молчим */ }
  }

  async function openOrganizers() {
    const modal = $('#orgs-modal');
    const list = $('#orgs-list');
    modal.hidden = false;
    list.innerHTML = '<p class="hint">Загрузка…</p>';
    try {
      const [data, requests] = await Promise.all([api('/api/organizers'), api('/api/venue-requests')]);
      const reqBox = $('#venue-requests');
      const reqItems = requests.requests || [];
      reqBox.innerHTML = reqItems.map((r) => `
        <div class="vr-row">
          <div>
            <b>${esc(r.login)}</b> просит привязать площадку <b>${esc(r.venue)}</b>
          </div>
          <div class="org-actions">
            <button class="btn btn--ok btn--mini" type="button" data-vr="${esc(r.id)}" data-vr-act="approve">Одобрить</button>
            <button class="btn btn--ghost btn--mini" type="button" data-vr="${esc(r.id)}" data-vr-act="reject">Отклонить</button>
          </div>
        </div>`).join('');
      if (reqItems.length) {
        reqBox.insertAdjacentHTML('afterbegin', '<p class="hint">Заявки на дополнительные площадки</p>');
      }

      const items = data.organizers || [];
      if (!items.length) {
        list.innerHTML = '<p class="hint">Заявок пока нет. Ссылка для площадок: <code>/org/</code></p>';
        return;
      }
      list.innerHTML = items.map((o) => `
        <div class="org-row">
          <div class="org-row__main">
            <b>${esc(o.org_name || o.login)}</b>
            <span>${esc(o.venue)} · ${esc(o.contact || '')} · логин ${esc(o.login)}</span>
          </div>
          <span class="org-status org-status--${esc(o.status)}">${o.status === 'active' ? 'доступ открыт' : o.status === 'pending' ? 'на проверке' : 'заблокирован'}</span>
          <div class="org-actions">
            ${o.status === 'pending' ? `<button class="btn btn--ok btn--mini" type="button" data-org="${esc(o.id)}" data-act="approve">Одобрить</button>` : ''}
            ${o.status === 'active' ? `<button class="btn btn--ghost btn--mini" type="button" data-org="${esc(o.id)}" data-act="block">Заблокировать</button>` : ''}
            ${o.status === 'blocked' ? `<button class="btn btn--ghost btn--mini" type="button" data-org="${esc(o.id)}" data-act="unblock">Разблокировать</button>` : ''}
            <button class="btn btn--ghost btn--mini" type="button" data-org="${esc(o.id)}" data-act="reset">Новый пароль</button>
          </div>
        </div>`).join('');
    } catch (err) {
      list.innerHTML = `<p class="modal__error">${esc(err.message)}</p>`;
    }
  }

  async function orgAction(id, action) {
    if (action === 'block' && !(await askConfirm('Заблокировать площадку? Она не сможет подавать события.', { danger: true, yes: 'Заблокировать' }))) return;
    try {
      const res = await api('/api/organizers/action', { method: 'POST', body: { id, action } });
      if (res.password) {
        await askConfirm(`Новый пароль: ${res.password}

Передайте его площадке.`, { yes: 'Понятно' });
      } else {
        toast(action === 'approve' ? 'Доступ открыт' : action === 'block' ? 'Заблокировано' : action === 'unblock' ? 'Разблокировано' : 'Готово');
      }
      await openOrganizers();
      await refreshOrgBadge();
    } catch (err) {
      toast('Ошибка: ' + err.message, 6000);
    }
  }

  /* ── Площадки ──────────────────────────────────────── */

  function fillVenueForm(venue) {
    const form = $('#venue-form');
    form.id.value = venue.id || '';
    form.name.value = venue.name || '';
    form.short_name.value = venue.short_name || '';
    form.address.value = venue.address || '';
    form.lat.value = venue.lat ?? '';
    form.lng.value = venue.lng ?? '';
    form.phone.value = venue.phone || '';
    form.site_url.value = venue.site_url || '';
    form.hours.value = venue.hours || '';
    form.office_hours.value = venue.office_hours || '';
  }

  function openVenues() {
    $('#venues-modal').hidden = false;
    const list = $('#venues-list');
    list.innerHTML = state.venues.map((v) => `
      <button class="venue-row" type="button" data-venue="${esc(v.id)}">
        <b>${esc(v.short_name || v.name)}</b>
        <span>${esc(v.address || '')}</span>
      </button>`).join('');
    fillVenueForm({});
  }

  async function saveVenue(ev) {
    ev.preventDefault();
    const form = ev.target;
    const payload = {
      id: form.id.value.trim() || undefined,
      name: form.name.value.trim(),
      short_name: form.short_name.value.trim(),
      address: form.address.value.trim(),
      lat: form.lat.value.trim(),
      lng: form.lng.value.trim(),
      phone: form.phone.value.trim(),
      site_url: form.site_url.value.trim(),
      hours: form.hours.value.trim(),
      office_hours: form.office_hours.value.trim(),
    };
    try {
      const res = await api('/api/venues/save', { method: 'POST', body: { venue: payload } });
      toast('Площадка сохранена: ' + (res.venue.short_name || res.venue.name));
      await load();
      openVenues();
    } catch (err) {
      toast('Ошибка: ' + err.message, 6000);
    }
  }

  let deploying = false;

  async function deploySite() {
    if (deploying) return;
    deploying = true;
    const btn = $('#btn-deploy');
    const label = btn ? btn.textContent : '';
    if (btn) { btn.disabled = true; btn.textContent = 'Выкладываю…'; }
    toast('Собираю данные и выкладываю на сайт — это 20–40 секунд', 6000);
    try {
      const res = await api('/api/deploy', { method: 'POST', body: {} });
      if (res.ok) {
        toast('Готово: ' + (res.url || 'сайт обновлён'), 6000);
      } else {
        const step = (res.steps || []).find((s) => !s.ok) || {};
        const tail = (step.tail || []).join(' · ');
        toast('Не получилось: ' + (step.step || 'ошибка') + (tail ? ' — ' + tail : ''), 8000);
      }
      await load();
    } catch (err) {
      toast('Ошибка выкладки: ' + err.message, 8000);
    } finally {
      deploying = false;
      if (btn) { btn.disabled = false; btn.textContent = label || 'Выложить на сайт'; }
    }
  }

  async function exportXlsx() {
    try {
      const res = await api('/api/export', { method: 'POST' });
      toast('Файл: ' + res.file, 6000);
    } catch (err) {
      if (err.message !== 'нужен вход') toast('Ошибка выгрузки: ' + err.message, 5000);
    }
  }

  /* ── Источники информации ──────────────────────────── */

  const SOURCE_KINDS = ['Афиша', 'ВКонтакте', 'Музей', 'Билеты', 'Кино', 'Площадка', 'Другое'];

  function sourceList() {
    return state.sources;
  }

  function fillSourceVenues() {
    const select = $('#source-form').venue_id;
    if (!select) return;
    select.innerHTML = '<option value="">Без привязки к площадке</option>' + state.venues
      .slice().sort((a, b) => String(a.short_name || a.name).localeCompare(String(b.short_name || b.name)))
      .map((v) => `<option value="${esc(v.id)}">${esc(v.short_name || v.name)}</option>`).join('');
  }

  function fillSourceGroups() {
    const select = $('#source-form').group_id;
    if (!select) return;
    select.innerHTML = '<option value="">Без группы</option>' + state.sourceGroups
      .map((g) => `<option value="${esc(g.id)}">${esc(g.name)}</option>`).join('');
  }

  function fillSourceForm(item = {}) {
    const form = $('#source-form');
    form.id.value = item.id || '';
    form.scope.value = 'events';
    form.name.value = item.name || '';
    form.url.value = item.url || '';
    form.kind.value = SOURCE_KINDS.includes(item.kind) ? item.kind : 'Другое';
    if (form.venue_id) form.venue_id.value = item.venue_id || '';
    if (form.group_id) form.group_id.value = item.group_id || '';
    form.note.value = item.note || '';
    form.active.checked = item.active !== false;
  }

  function sourceGroupName(id) {
    const group = state.sourceGroups.find((g) => g.id === id);
    return group ? group.name : '';
  }

  function sourceCheckLabel(s) {
    const status = s.last_check_status;
    if (status === 'queued') return 'Проверка в очереди';
    if (status === 'running') return 'Идёт проверка…';
    if (s.last_checked) {
      return `Проверено: ${fmtDate(s.last_checked)}${s.last_check_note ? ' · ' + s.last_check_note : ''}`;
    }
    return 'Ещё не проверялось';
  }

  function renderSources() {
    const list = $('#sources-list');
    const items = sourceList();
    const note = $('#sources-check-note');
    if (note) {
      const pending = items.find((s) => s.last_check_status === 'queued' || s.last_check_status === 'running');
      const checked = items.filter((s) => s.last_checked).sort((a, b) => String(b.last_checked).localeCompare(String(a.last_checked)));
      if (pending) note.textContent = pending.last_check_status === 'running' ? 'Идёт проверка…' : 'Проверка в очереди';
      else if (checked.length) note.textContent = `Последнее обновление: ${fmtDate(checked[0].last_checked)}`;
      else note.textContent = '';
    }
    const allBtn = $('#sources-check-all');
    if (allBtn) allBtn.textContent = '↻ Проверить все площадки';
    if (!items.length) {
      list.innerHTML = '<p class="hint">Пока нет источников — добавьте первый справа.</p>';
      return;
    }
    list.innerHTML = items.map((s) => `
      <div class="source-row">
        <div class="source-row__main">
          <b>${esc(s.name)}</b>
          <a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.url)}</a>
          <span>${esc(s.kind || 'Другое')}${s.venue_id ? ' · ' + esc(venueName(s.venue_id)) : ''}${s.group_id ? ' · правила: ' + esc(sourceGroupName(s.group_id)) : ''}${s.note ? ' · ' + esc(s.note) : ''}</span>
          <small class="source-row__check source-row__check--${esc(s.last_check_status || 'never')}">${esc(sourceCheckLabel(s))}</small>
        </div>
        <span class="source-status ${s.active === false ? 'source-status--off' : ''}">${s.active === false ? 'выключен' : 'используется'}</span>
        <div class="org-actions">
          <button class="btn btn--ghost btn--mini btn--icon" type="button" data-source-check="${esc(s.id)}" title="Проверить источник · ${esc(sourceCheckLabel(s))}" aria-label="Проверить источник">↻</button>
          <button class="btn btn--ghost btn--mini" type="button" data-source-edit="${esc(s.id)}">Изменить</button>
          <button class="btn btn--danger btn--mini" type="button" data-source-del="${esc(s.id)}">Удалить</button>
        </div>
      </div>`).join('');
  }

  function applySources(data) {
    state.sources = data.items || [];
    renderSources();
  }

  let sourcePollTimer = null;

  function startSourcePolling() {
    if (sourcePollTimer) return;
    let ticks = 0;
    sourcePollTimer = setInterval(async () => {
      ticks += 1;
      if ($('#sources-modal').hidden || ticks > 120) {
        stopSourcePolling();
        return;
      }
      try {
        const data = await api('/api/sources');
        applySources(data);
      } catch (err) {
        // следующая попытка через 3 секунды
      }
    }, 3000);
  }

  function stopSourcePolling() {
    if (!sourcePollTimer) return;
    clearInterval(sourcePollTimer);
    sourcePollTimer = null;
  }

  async function queueSourceCheck(id) {
    const body = { scope: 'events' };
    if (id) body.id = id;
    try {
      await api('/api/sources/check', { method: 'POST', body });
      applySources(await api('/api/sources'));
      startSourcePolling();
      toast(id ? 'Проверка источника запущена' : 'Проверка всех площадок запущена', 3500);
    } catch (err) {
      toast('Ошибка проверки: ' + err.message, 6000);
    }
  }

  async function openSources() {
    const modal = $('#sources-modal');
    modal.hidden = false;
    $('#sources-list').innerHTML = '<p class="hint">Загрузка…</p>';
    try {
      const [sourcesData, groupsData] = await Promise.all([api('/api/sources'), api('/api/source-groups')]);
      state.sourceGroups = groupsData.groups || [];
      applySources(sourcesData);
      fillSourceVenues();
      fillSourceGroups();
      fillSourceForm({});
      if (sourceList().some((s) => s.last_check_status === 'queued' || s.last_check_status === 'running')) startSourcePolling();
    } catch (err) {
      $('#sources-list').innerHTML = `<p class="modal__error">${esc(err.message)}</p>`;
    }
  }

  async function saveSource(ev) {
    ev.preventDefault();
    const form = ev.target;
    const body = {
      action: form.id.value ? 'update' : 'add',
      scope: 'events',
      id: form.id.value || undefined,
      name: form.name.value.trim(),
      url: form.url.value.trim(),
      kind: form.kind.value,
      note: form.note.value.trim(),
      venue_id: form.venue_id ? form.venue_id.value : '',
      group_id: form.group_id ? form.group_id.value : '',
      active: form.active.checked,
    };
    try {
      await api('/api/sources', { method: 'POST', body });
      applySources(await api('/api/sources'));
      fillSourceForm({});
      toast(body.action === 'update' ? 'Источник обновлён' : 'Источник добавлен');
    } catch (err) {
      toast('Ошибка: ' + err.message, 6000);
    }
  }

  async function deleteSource(id) {
    const item = sourceList().find((s) => s.id === id);
    if (!item) return;
    if (!(await askConfirm(`Удалить источник «${item.name}»?`, { danger: true, yes: 'Удалить' }))) return;
    try {
      await api('/api/sources', { method: 'POST', body: { action: 'delete', id, scope: 'events' } });
      applySources(await api('/api/sources'));
      fillSourceForm({});
      toast('Источник удалён');
    } catch (err) {
      toast('Ошибка: ' + err.message, 6000);
    }
  }

  /* ── Текст для поста ──────────────────────────────── */

  function buildPostText(record) {
    const venue = state.venues.find((v) => v.id === record.venue_id);
    const when = record.date_start ? fmtDate(record.date_start) : '';
    const price = money(record);
    const lines = [record.title, ''];
    if (when) lines.push('Когда: ' + when);
    if (venue) lines.push('Где: ' + (venue.short_name || venue.name));
    if (price && price !== '—') lines.push('Цена: ' + price);
    if (record.age_limit) lines.push('Возраст: ' + record.age_limit);
    if (record.description) lines.push('', record.description.slice(0, 500).trim());
    if (record.id) lines.push('', 'Подробнее: https://afisha-kurgan.ru/#/event/' + record.id);
    lines.push('', '#Курган #АфишаКургана');
    return lines.join('\n').replace(/\n{3,}/g, '\n\n');
  }

  function makePost() {
    const record = state.editing || {};
    const text = buildPostText({ ...record, ...readForm() });
    $('#form').announce.value = text;
    toast('Текст собран — можно поправить и скопировать');
  }

  async function copyPost() {
    const value = $('#form').announce.value.trim();
    if (!value) { toast('Сначала соберите текст'); return; }
    try {
      await navigator.clipboard.writeText(value);
      toast('Пост скопирован');
    } catch (_) {
      $('#form').announce.select();
      document.execCommand('copy');
      toast('Пост скопирован');
    }
  }

  /* ── События интерфейса ────────────────────────────── */

  $('#filters').addEventListener('click', (ev) => {
    const chip = ev.target.closest('[data-filter]');
    if (!chip) return;
    state.filter = chip.dataset.filter;
    renderFilters();
    renderList();
  });

  $('#search').addEventListener('input', (ev) => {
    state.query = ev.target.value;
    renderList();
  });

  $('#list').addEventListener('change', (ev) => {
    const pick = ev.target.closest('[data-pick]');
    if (!pick) return;
    if (pick.checked) state.selected.add(pick.dataset.pick);
    else state.selected.delete(pick.dataset.pick);
    renderBulk();
  });

  $('#pick-all').addEventListener('change', (ev) => {
    const all = visibleItems();
    if (ev.target.checked) all.forEach(({ e }) => state.selected.add(e.id));
    else all.forEach(({ e }) => state.selected.delete(e.id));
    renderList();
  });

  $('#bulk').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-bulk]');
    if (btn) bulkAction(btn.dataset.bulk);
  });

  $('#list').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-pick]')) return;
    const restore = ev.target.closest('[data-restore]');
    if (restore) { restoreFromTrash(restore.dataset.restore); return; }

    const purge = ev.target.closest('[data-purge]');
    if (purge) { purgeFromTrash(purge.dataset.purge); return; }

    const item = ev.target.closest('.item');
    if (!item) return;
    const pool = item.dataset.kind === 'draft' ? state.drafts : state.published;
    const record = pool.find((e) => e.id === item.dataset.id);
    if (record) openEditor(record, item.dataset.kind);
  });

  $('#btn-close').addEventListener('click', closeEditor);
  $('#form').addEventListener('submit', save);
  $('#btn-publish').addEventListener('click', () => setStatus('published'));
  $('#btn-reject').addEventListener('click', () => setStatus('rejected'));
  $('#btn-refresh').addEventListener('click', load);
  $('#btn-export').addEventListener('click', exportXlsx);
  $('#btn-deploy')?.addEventListener('click', deploySite);
  $('#btn-orgs').addEventListener('click', openOrganizers);
  $('#btn-orgs-close').addEventListener('click', () => { $('#orgs-modal').hidden = true; });
  $('#venue-requests').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-vr]');
    if (!btn) return;
    try {
      await api('/api/venue-requests/action', { method: 'POST', body: { id: btn.dataset.vr, action: btn.dataset.vrAct } });
      toast(btn.dataset.vrAct === 'approve' ? 'Площадка привязана' : 'Заявка отклонена');
      await openOrganizers();
    } catch (err) {
      toast('Ошибка: ' + err.message, 6000);
    }
  });

  $('#orgs-list').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-org]');
    if (btn) orgAction(btn.dataset.org, btn.dataset.act);
  });
  $('#btn-venues').addEventListener('click', openVenues);
  $('#btn-venues-close').addEventListener('click', () => { $('#venues-modal').hidden = true; });
  $('#venue-form').addEventListener('submit', saveVenue);
  $('#btn-venue-new').addEventListener('click', () => fillVenueForm({}));
  $('#venues-list').addEventListener('click', (ev) => {
    const row = ev.target.closest('[data-venue]');
    if (!row) return;
    const venue = state.venues.find((v) => v.id === row.dataset.venue);
    if (venue) fillVenueForm(venue);
  });
  $('#btn-sources').addEventListener('click', openSources);
  $('#sources-check-all').addEventListener('click', () => queueSourceCheck(''));
  $('#btn-sources-close').addEventListener('click', () => {
    $('#sources-modal').hidden = true;
    stopSourcePolling();
  });
  $('#source-form').addEventListener('submit', saveSource);
  $('#btn-source-new').addEventListener('click', () => fillSourceForm({}));
  $('#btn-make-post').addEventListener('click', makePost);
  $('#btn-copy-post').addEventListener('click', copyPost);
  $('#sources-list').addEventListener('click', (ev) => {
    const check = ev.target.closest('[data-source-check]');
    if (check) {
      queueSourceCheck(check.dataset.sourceCheck);
      return;
    }
    const edit = ev.target.closest('[data-source-edit]');
    if (edit) {
      const item = state.sources.find((s) => s.id === edit.dataset.sourceEdit);
      if (item) fillSourceForm(item);
      return;
    }
    const del = ev.target.closest('[data-source-del]');
    if (del) deleteSource(del.dataset.sourceDel);
  });
  $('#btn-new').addEventListener('click', () => openEditor({}, 'new'));

  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') closeEditor();
  });

  fillTypeControls();
  // автообновление админки: раз в минуту, если не открыт редактор
  function adminCanAutoRefresh() {
    if (document.hidden || !state.token) return false;
    if (!$('#editor').hidden) return false;
    if ([...document.querySelectorAll('.confirm')].some((el) => el.isConnected)) return false;
    return true;
  }
  setInterval(() => {
    if (adminCanAutoRefresh()) load().catch(() => {});
  }, 60000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && state.token && $('#editor').hidden) load().catch(() => {});
  });

  boot();
})();
