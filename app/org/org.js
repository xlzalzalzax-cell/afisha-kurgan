/* Кабинет площадки: разделы списком, события, правка и удаление, статистика. */
(function () {
  'use strict';

  const API_BASE = '/org';
  const KEY = 'afisha-org-session';
  const $ = (sel) => document.querySelector(sel);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // Тип мероприятия → его жанры (подсказки из афишной практики)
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
  const TYPE_SELECT = document.querySelector('#event-type');

  let token = localStorage.getItem(KEY) || '';
  let state = null;
  let currentVenue = '';
  let editingId = '';
  let editingWhere = '';
  const chosenGenres = new Set();

  const fmtDate = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString('ru-RU', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
  };

  async function api(path, options = {}) {
    const res = await fetch(API_BASE + path, {
      ...options,
      headers: { 'Content-Type': 'application/json', 'X-Admin-Token': token, ...(options.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(data.error || `ошибка ${res.status}`);
      error.status = res.status;
      if (res.status === 401 && token) {
        token = '';
        localStorage.removeItem(KEY);
        showAuth();
        const box = $('#login-error');
        box.textContent = 'Сессия истекла — войдите снова, данные сохранены.';
        box.hidden = false;
      }
      throw error;
    }
    return data;
  }

  /* ── экраны ──────────────────────────────────────────── */

  function showAuth() {
    $('#auth-card').hidden = false;
    $('#workspace').hidden = true;
    $('#btn-logout').hidden = true;
    $('#btn-notifications').hidden = true;
    $('#venue-name').textContent = 'Афиша · Курган';
    renderVenueLogo('');
  }

  function showWorkspace(data, silent = false) {
    state = data;
    $('#auth-card').hidden = true;
    $('#workspace').hidden = false;
    $('#btn-logout').hidden = false;
    $('#btn-notifications').hidden = false;

    const organizer = data.organizer || {};
    const venue = data.venue || {};
    currentVenue = data.current_venue || organizer.venue_id || '';
    renderVenueSwitch(data.venues || [], currentVenue);
    $('#venue-name').textContent = venue.name || organizer.org_name || 'Моя площадка';
    renderVenueLogo(venue.logo_url || '');

    const pending = organizer.status !== 'active';
    $('#pending-card').hidden = !pending;
    $('#work-nav').hidden = pending;
    if (pending) {
      ['info', 'requests', 'submit', 'stats', 'published'].forEach((name) => { $(`#section-${name}`).hidden = true; });
      $('#btn-new-event').hidden = true;
      return;
    }
    $('#btn-new-event').hidden = false;

    if (!silent) fillVenueForm(venue);
    renderDashboard(data);
    renderNotifications(data.notifications || [], data.unread || 0);
    renderList('#list-all', data.rejected || [], '#all-empty', true);
    renderList('#submissions', data.submissions || [], '#subs-empty', true);
    renderList('#published', data.published || [], '#pub-empty', true);
    const requestsBadge = $('#requests-badge');
    if (requestsBadge) {
      const total = (data.rejected || []).length + (data.submissions || []).length;
      requestsBadge.textContent = total;
      requestsBadge.hidden = total === 0;
    }
    loadMetrics();
    if (!silent && !editingId) switchSection('info');
  }

  function renderDashboard(data) {
    const drafts = data.submissions || [];
    const published = data.published || [];
    $('#dash-pending').textContent = drafts.length;
    $('#dash-published').textContent = published.length;
    const upcoming = published
      .filter((e) => new Date(e.date_end || e.date_start).getTime() >= Date.now())
      .sort((a, b) => String(a.date_start).localeCompare(String(b.date_start)))[0];
    $('#dash-next').textContent = upcoming ? `${fmtDate(upcoming.date_start)} · ${upcoming.title}` : '—';
    $('#org-dashboard').hidden = false;
  }

  function renderList(selector, items, emptySelector, editable) {
    const list = $(selector);
    const empty = $(emptySelector);
    empty.hidden = items.length > 0;
    list.innerHTML = items.map((e) => {
      const rejected = !!e.rejected_at;
      const draft = e.status === 'draft' && !rejected;
      const mine = (e.submitted_by || '') === ((state.organizer || {}).login || '');
      // активные события площадки правит и удаляет сама площадка,
      // заявки — только их автор
      const canEdit = editable && (mine || rejected || !draft);
      return `
      <li class="item ${rejected ? 'item--rejected' : ''}">
        <div class="item__main">
          <b>${esc(e.title)}</b>
          <span>${esc(fmtDate(e.date_start))}${e.date_end ? ' — ' + esc(fmtDate(e.date_end)) : ''}
            ${e.hall ? ' · ' + esc(e.hall) : ''}
            ${e.price_min != null ? ' · ' + esc(e.price_min) + ' ₽' : e.is_free ? ' · бесплатно' : ''}
            ${(e.genres || []).length ? ' · ' + esc(e.genres.join(', ')) : ''}</span>
          ${e.review_reason ? `<em class="note">${esc(e.review_reason)}</em>` : ''}
          ${rejected ? `<em class="note item__reason">Причина отклонения: ${esc(e.reject_reason || 'не указана')}</em>` : ''}
          ${canEdit ? `<div class="item__actions">
            <button class="btn btn--ghost btn--mini" type="button" data-edit="${esc(e.id)}">Редактировать</button>
            ${draft || rejected ? `<button class="btn btn--ghost btn--mini btn--danger" type="button" data-drop="${esc(e.id)}">Удалить</button>` : ''}
          </div>` : ''}
        </div>
        <span class="badge ${rejected ? 'badge--draft' : draft ? 'badge--draft' : 'badge--ok'}">
          ${rejected ? 'отклонено' : draft ? (e.review_reason ? 'на проверке' : 'черновик') : 'в афише'}
        </span>
      </li>`;
    }).join('');
  }

  function fillVenueForm(venue) {
    const form = $('#venue-form');
    form.name.value = venue.name || '';
    form.short_name.value = venue.short_name || '';
    form.address.value = venue.address || '';
    form.phone.value = venue.phone || '';
    form.site_url.value = venue.site_url || '';
    form.hours.value = venue.hours || '';
    form.office_hours.value = venue.office_hours || '';
    form.description.value = venue.description || '';
    form.logo_url.value = venue.logo_url || '';
    refreshLogoPreview();
    logoStatus.textContent = 'PNG, JPG или WEBP до 5 МБ. Лучше квадратный.';
  }

  /* ── разделы ─────────────────────────────────────────── */

  function switchSection(name) {
    document.querySelectorAll('[data-section]').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.section === name);
    });
    ['info', 'requests', 'submit', 'stats', 'published'].forEach((key) => {
      $(`#section-${key}`).hidden = key !== name;
    });
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  document.querySelectorAll('[data-section]').forEach((btn) => {
    btn.addEventListener('click', () => switchSection(btn.dataset.section));
  });

  $('#btn-new-event').addEventListener('click', () => {
    stopEdit();
    switchSection('submit');
  });

  /* ── уведомления ─────────────────────────────────────── */

  function renderNotifications(items, unread) {
    const count = $('#notif-count');
    if (unread > 0) {
      count.textContent = unread;
      count.hidden = false;
    } else {
      count.hidden = true;
    }
    $('#notifications-list').innerHTML = items.map((n) => `
      <li class="item ${n.read ? '' : 'item--unread'}">
        <div class="item__main"><b>${esc(n.text)}</b><span>${esc(fmtDate(n.created_at))}</span></div>
      </li>`).join('');
    $('#notifications-empty').hidden = items.length > 0;
  }

  $('#btn-notifications').addEventListener('click', () => { $('#notifications-dialog').hidden = false; });
  $('#btn-notif-close').addEventListener('click', () => { $('#notifications-dialog').hidden = true; });
  $('#btn-notif-read').addEventListener('click', async () => {
    try {
      await api('/api/org/notifications/read', { method: 'POST', body: '{}' });
      $('#notif-count').hidden = true;
      await loadState();
    } catch (err) { alert(err.message); }
  });

  /* ── метрики ─────────────────────────────────────────── */

  async function loadMetrics() {
    try {
      const data = await api('/api/org/metrics', { method: 'POST', body: JSON.stringify({ venue_id: currentVenue }) });
      if (!data.configured) return;
      $('#metric-views').textContent = data.views;
      $('#metric-clicks').textContent = data.clicks;
      $('#metrics-list').innerHTML = (data.events || []).slice(0, 10).map((e) => `
        <li class="item"><div class="item__main"><b>${esc(e.title)}</b><span>${e.views} просмотров · ${e.clicks} переходов</span></div></li>`).join('');
      $('#metrics-empty').hidden = (data.events || []).length > 0;
    } catch (_) { /* нет аналитики — молчим */ }
  }

  /* ── площадки аккаунта ───────────────────────────────── */

  function renderVenueSwitch(venues, current) {
    $('#venue-switch-name').textContent = (venues.find((v) => v.id === current) || {}).name || 'Площадка';
    $('#venue-menu-list').innerHTML = venues.map((v) => `
      <div class="venue-switch__row">
        <button class="venue-switch__item${v.id === current ? ' is-active' : ''}" type="button" data-venue-switch="${esc(v.id)}">
          ${esc(v.name)}<em>${esc(v.address || '')}</em>
        </button>
        <button class="venue-switch__remove" type="button" data-remove-venue="${esc(v.id)}" title="Убрать площадку" aria-label="Убрать площадку">×</button>
      </div>`).join('');
  }

  async function switchVenue(venueId) {
    if (!venueId || venueId === currentVenue) return;
    try {
      showWorkspace(await api('/api/org/state', { method: 'POST', body: JSON.stringify({ venue_id: venueId }) }));
      $('#venue-menu').hidden = true;
    } catch (err) { alert(err.message); }
  }

  $('#venue-switch').addEventListener('click', () => {
    const menu = $('#venue-menu');
    menu.hidden = !menu.hidden;
    $('#venue-switch').setAttribute('aria-expanded', String(!menu.hidden));
  });

  let removeVenueId = '';

  $('#venue-menu-list').addEventListener('click', (ev) => {
    const remove = ev.target.closest('[data-remove-venue]');
    if (remove) {
      ev.stopPropagation();
      removeVenueId = remove.dataset.removeVenue;
      const venue = (state.venues || []).find((v) => v.id === removeVenueId);
      $('#remove-venue-text').textContent = venue
        ? `Площадка «${venue.name}» исчезнет из кабинета. События и заявки останутся в афише.`
        : 'Площадка исчезнет из кабинета.';
      $('#remove-venue-error').hidden = true;
      $('#remove-venue-dialog').hidden = false;
      $('#venue-menu').hidden = true;
      return;
    }
    const btn = ev.target.closest('[data-venue-switch]');
    if (btn) switchVenue(btn.dataset.venueSwitch);
  });

  $('#btn-remove-venue-cancel').addEventListener('click', () => { $('#remove-venue-dialog').hidden = true; });

  $('#btn-remove-venue-confirm').addEventListener('click', async () => {
    const error = $('#remove-venue-error');
    error.hidden = true;
    try {
      await api('/api/org/venue/remove', { method: 'POST', body: JSON.stringify({ venue_id: removeVenueId }) });
      $('#remove-venue-dialog').hidden = true;
      if (currentVenue === removeVenueId) currentVenue = '';
      await loadState();
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
    }
  });

  document.addEventListener('click', (ev) => {
    if (!ev.target.closest('#venue-switch-box')) {
      $('#venue-menu').hidden = true;
      $('#venue-switch').setAttribute('aria-expanded', 'false');
    }
  });

  /* ── добавление площадки ─────────────────────────────── */

  async function openAddVenue() {
    $('#add-venue-dialog').hidden = false;
    $('#add-venue-ok').hidden = true;
    $('#add-venue-error').hidden = true;
    try {
      const data = await api('/api/org/venues/available');
      $('#add-venue-select').innerHTML = (data.venues || []).length
        ? data.venues.map((v) => `<option value="${esc(v.id)}">${esc(v.name)}${v.address ? ' — ' + esc(v.address) : ''}</option>`).join('')
        : '<option value="">нет свободных площадок</option>';
    } catch (err) {
      $('#add-venue-error').textContent = err.message;
      $('#add-venue-error').hidden = false;
    }
  }

  $('#btn-add-venue').addEventListener('click', () => { openAddVenue(); $('#venue-menu').hidden = true; });
  $('#btn-add-venue-cancel').addEventListener('click', () => { $('#add-venue-dialog').hidden = true; });
  $('#btn-add-venue-submit').addEventListener('click', async () => {
    const venueId = $('#add-venue-select').value;
    if (!venueId) return;
    try {
      const res = await api('/api/org/venue-request', { method: 'POST', body: JSON.stringify({ venue_id: venueId }) });
      $('#add-venue-ok').textContent = res.message || 'Заявка отправлена';
      $('#add-venue-ok').hidden = false;
      setTimeout(() => { $('#add-venue-dialog').hidden = true; }, 1800);
    } catch (err) {
      $('#add-venue-error').textContent = err.message;
      $('#add-venue-error').hidden = false;
    }
  });

  /* ── жанры и выставка ────────────────────────────────── */

  function fillTypeOptions() {
    TYPE_SELECT.innerHTML = '<option value="">— выберите тип —</option>' +
      Object.keys(EVENT_TYPES).map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join('');
  }

  function currentType() {
    return TYPE_SELECT.value || '';
  }

  function renderGenres() {
    const type = currentType();
    const list = type ? (EVENT_TYPES[type] || []) : [];
    $('#genre-hint').textContent = type ? '' : '(сначала выберите тип мероприятия)';
    $('#genre-chips').innerHTML = list.map((g) => `
      <button class="chip${chosenGenres.has(g) ? ' is-on' : ''}" type="button" data-genre="${esc(g)}"
        aria-pressed="${chosenGenres.has(g)}">${esc(g)}</button>`).join('');
  }

  TYPE_SELECT.addEventListener('change', () => {
    const allowed = EVENT_TYPES[currentType()] || [];
    [...chosenGenres].forEach((g) => { if (!allowed.includes(g)) chosenGenres.delete(g); });
    renderGenres();
    updateCompleteness();
  });

  $('#genre-chips').addEventListener('click', (ev) => {
    const chip = ev.target.closest('[data-genre]');
    if (!chip) return;
    const genre = chip.dataset.genre;
    if (chosenGenres.has(genre)) chosenGenres.delete(genre);
    else chosenGenres.add(genre);
    chip.classList.toggle('is-on', chosenGenres.has(genre));
    chip.setAttribute('aria-pressed', String(chosenGenres.has(genre)));
    updateCompleteness();
  });

  const logoInput = document.querySelector('#venue-form [name=logo_url]');
  const logoFile = document.querySelector('#logo-file');
  const logoPreview = document.querySelector('#logo-preview');
  const logoPreviewBox = document.querySelector('#logo-preview-box');
  const logoRemove = document.querySelector('#logo-remove');
  const logoStatus = document.querySelector('#logo-status');

  function renderVenueLogo(url) {
    const img = $('#venue-logo');
    if (!img) return;
    if (url) {
      img.src = url;
      img.hidden = false;
    } else {
      img.hidden = true;
      img.removeAttribute('src');
    }
  }

  function refreshLogoPreview() {
    const url = logoInput.value.trim();
    logoPreviewBox.hidden = !url;
    logoRemove.hidden = !url;
    if (url) logoPreview.src = url;
    else logoPreview.removeAttribute('src');
  }

  async function uploadLogo(file) {
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) {
      logoStatus.textContent = 'Нужен JPG, PNG или WEBP';
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      logoStatus.textContent = 'Файл больше 5 МБ';
      return;
    }
    logoStatus.textContent = 'Загружаем…';
    try {
      const res = await fetch(API_BASE + '/api/org/upload', {
        method: 'POST',
        headers: {
          'Content-Type': file.type,
          'X-File-Name': file.name || 'logo',
          'X-Admin-Token': token,
        },
        body: file,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `ошибка ${res.status}`);
      logoInput.value = data.url;
      refreshLogoPreview();
      logoStatus.textContent = 'Логотип загружен. Сохраните информацию о площадке.';
    } catch (err) {
      logoStatus.textContent = 'Не получилось: ' + err.message;
    }
  }

  logoFile.addEventListener('change', async () => {
    const file = logoFile.files && logoFile.files[0];
    if (!file) return;
    await uploadLogo(file);
    logoFile.value = '';
  });

  logoRemove.addEventListener('click', () => {
    logoInput.value = '';
    refreshLogoPreview();
    logoStatus.textContent = 'Логотип удалён. Сохраните информацию о площадке.';
  });

  const posterInput = document.querySelector('#event-form [name=image_url]');
  const posterFile = document.querySelector('#poster-file');
  const posterPreview = document.querySelector('#poster-preview');
  const posterThumb = document.querySelector('#poster-thumb');
  const posterDrop = document.querySelector('#poster-drop');
  const uploadStatus = document.querySelector('#upload-status');
  const cropDialog = document.querySelector('#crop-dialog');
  const cropFrame = document.querySelector('#crop-frame');
  const cropImage = document.querySelector('#crop-image');
  const cropZoom = document.querySelector('#crop-zoom');

  const POSTER_FORMATS = {
    square: { w: 1080, h: 1080, label: 'Квадрат 1:1' },
    portrait: { w: 1080, h: 1350, label: 'Вертикальный 4:5' },
  };
  let crop = null;
  let drag = null;
  let lastUploadLabel = '';

  function refreshPosterPreview() {
    const url = posterInput.value.trim();
    if (url) {
      posterPreview.src = url;
      posterThumb.hidden = false;
      posterDrop.hidden = true;
    } else {
      posterThumb.hidden = true;
      posterDrop.hidden = false;
      posterPreview.removeAttribute('src');
    }
  }

  function clampCrop() {
    const W = crop.W;
    const H = crop.H;
    crop.x = Math.min(0, Math.max(W - crop.iw, crop.x));
    crop.y = Math.min(0, Math.max(H - crop.ih, crop.y));
    cropImage.style.width = crop.iw + 'px';
    cropImage.style.height = crop.ih + 'px';
    cropImage.style.transform = `translate(${crop.x}px, ${crop.y}px)`;
  }

  function applyZoom(zoom, anchorX, anchorY) {
    if (!crop) return;
    const px = anchorX == null ? crop.W / 2 : anchorX;
    const py = anchorY == null ? crop.H / 2 : anchorY;
    const ix = (px - crop.x) / crop.scale;
    const iy = (py - crop.y) / crop.scale;
    crop.zoom = Math.min(5, Math.max(1, zoom));
    crop.scale = crop.base * crop.zoom;
    crop.iw = crop.nw * crop.scale;
    crop.ih = crop.nh * crop.scale;
    crop.x = px - ix * crop.scale;
    crop.y = py - iy * crop.scale;
    clampCrop();
  }

  function setCropFormat(format) {
    if (!crop) return;
    crop.format = POSTER_FORMATS[format] ? format : 'square';
    const fmt = POSTER_FORMATS[crop.format];
    const box = cropDialog.querySelector('.dialog__box');
    const maxW = Math.max(200, Math.min(box.clientWidth - 40, 440));
    const maxH = Math.max(200, Math.min(window.innerHeight * 0.5, 440));
    const ratio = fmt.w / fmt.h;
    let h = Math.min(maxH, maxW / ratio);
    let w = h * ratio;
    if (w > maxW) { w = maxW; h = w / ratio; }
    cropFrame.style.width = `${Math.round(w)}px`;
    cropFrame.style.height = `${Math.round(h)}px`;
    cropFrame.style.aspectRatio = 'auto';
    crop.W = Math.round(w);
    crop.H = Math.round(h);
    crop.base = Math.max(crop.W / crop.nw, crop.H / crop.nh);
    crop.zoom = 1;
    crop.scale = crop.base;
    crop.iw = crop.nw * crop.scale;
    crop.ih = crop.nh * crop.scale;
    crop.x = (crop.W - crop.iw) / 2;
    crop.y = (crop.H - crop.ih) / 2;
    document.querySelectorAll('#crop-formats [data-format]').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.format === crop.format);
    });
    clampCrop();
  }

  function openCropper(file) {
    cropDialog.hidden = false;
    const url = URL.createObjectURL(file);
    cropImage.onload = () => {
      const W = cropFrame.clientWidth || 640;
      const H = cropFrame.clientHeight || Math.round(W * 4 / 3);
      crop = {
        nw: cropImage.naturalWidth,
        nh: cropImage.naturalHeight,
        W,
        H,
      };
      crop.format = crop.nh / crop.nw >= 1.15 ? 'portrait' : 'square';
      setCropFormat(crop.format);
      cropZoom.value = '1';
      URL.revokeObjectURL(url);
    };
    cropImage.src = url;
  }

  async function uploadPoster(blob) {
    uploadStatus.textContent = 'Загружаем…';
    try {
      const res = await fetch(API_BASE + '/api/org/upload', {
        method: 'POST',
        headers: {
          'Content-Type': blob.type || 'image/jpeg',
          'X-File-Name': 'poster.jpg',
          'X-Admin-Token': token,
        },
        body: blob,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `ошибка ${res.status}`);
      posterInput.value = data.url;
      refreshPosterPreview();
      updateCompleteness();
      uploadStatus.textContent = `Постер загружен: ${lastUploadLabel}`;
    } catch (err) {
      uploadStatus.textContent = 'Не получилось: ' + err.message;
    }
  }

  posterFile.addEventListener('change', () => {
    const file = posterFile.files && posterFile.files[0];
    if (!file) return;
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) {
      uploadStatus.textContent = 'Нужен JPG, PNG или WEBP';
      posterFile.value = '';
      return;
    }
    if (file.size > 15 * 1024 * 1024) {
      uploadStatus.textContent = 'Файл больше 15 МБ';
      posterFile.value = '';
      return;
    }
    openCropper(file);
    posterFile.value = '';
  });

  document.querySelector('#poster-change').addEventListener('click', () => posterFile.click());
  document.querySelector('#poster-remove').addEventListener('click', () => {
    posterInput.value = '';
    refreshPosterPreview();
    updateCompleteness();
    uploadStatus.textContent = 'Кадрирование: выберите нужную область на фото';
  });

  document.querySelector('#crop-formats').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-format]');
    if (btn && crop) setCropFormat(btn.dataset.format);
  });

  cropZoom.addEventListener('input', () => applyZoom(Number(cropZoom.value)));

  const pointers = new Map();
  let pinch = null;

  const framePoint = (ev) => {
    const rect = cropFrame.getBoundingClientRect();
    return { x: ev.clientX - rect.left, y: ev.clientY - rect.top };
  };
  const pinchDistance = () => {
    const [a, b] = [...pointers.values()];
    return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
  };

  cropFrame.addEventListener('pointerdown', (ev) => {
    if (!crop) return;
    pointers.set(ev.pointerId, { clientX: ev.clientX, clientY: ev.clientY });
    try { cropFrame.setPointerCapture(ev.pointerId); } catch (_) { /* синтетические события */ }
    if (pointers.size === 2) {
      pinch = { dist: Math.max(1, pinchDistance()), zoom: crop.zoom };
      drag = null;
    } else if (pointers.size === 1) {
      drag = { px: ev.clientX, py: ev.clientY, x: crop.x, y: crop.y };
    }
  });

  cropFrame.addEventListener('pointermove', (ev) => {
    if (!crop) return;
    if (pointers.has(ev.pointerId)) {
      pointers.set(ev.pointerId, { clientX: ev.clientX, clientY: ev.clientY });
    }

    if (pinch && pointers.size >= 2) {
      const [a, b] = [...pointers.values()];
      const mid = framePoint({ clientX: (a.clientX + b.clientX) / 2, clientY: (a.clientY + b.clientY) / 2 });
      applyZoom(pinch.zoom * (pinchDistance() / pinch.dist), mid.x, mid.y);
      cropZoom.value = String(crop.zoom);
      return;
    }

    if (!drag) return;
    crop.x = drag.x + (ev.clientX - drag.px);
    crop.y = drag.y + (ev.clientY - drag.py);
    clampCrop();
  });

  const endPointer = (ev) => {
    pointers.delete(ev.pointerId);
    if (pointers.size < 2) pinch = null;
    if (pointers.size === 0) drag = null;
  };
  cropFrame.addEventListener('pointerup', endPointer);
  cropFrame.addEventListener('pointercancel', endPointer);
  cropFrame.addEventListener('pointerleave', endPointer);

  document.querySelector('#crop-cancel').addEventListener('click', () => {
    cropDialog.hidden = true;
    crop = null;
  });

  document.querySelector('#crop-save').addEventListener('click', async () => {
    if (!crop) return;
    const fmt = POSTER_FORMATS[crop.format] || POSTER_FORMATS.square;
    const canvas = document.createElement('canvas');
    canvas.width = fmt.w;
    canvas.height = fmt.h;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(
      cropImage,
      -crop.x / crop.scale,
      -crop.y / crop.scale,
      crop.W / crop.scale,
      crop.H / crop.scale,
      0, 0, fmt.w, fmt.h,
    );
    lastUploadLabel = `${fmt.w}×${fmt.h}`;
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.9));
    cropDialog.hidden = true;
    crop = null;
    if (blob) await uploadPoster(blob);
  });

  const expoCheck = document.querySelector('#expo-check');
  expoCheck.addEventListener('change', () => {
    $('#date-end-field').hidden = !expoCheck.checked;
    $('#date-sep').hidden = !expoCheck.checked;
    if (!expoCheck.checked) $('#event-form').date_end.value = '';
  });

  const workhoursCheck = document.querySelector('#workhours-check');
  const timeInput = document.querySelector('#time-input');
  workhoursCheck.addEventListener('change', () => {
    timeInput.disabled = workhoursCheck.checked;
    if (workhoursCheck.checked) timeInput.value = '';
    $('#time-req').hidden = workhoursCheck.checked;
  });

  const freeCheck = document.querySelector('#free-check');
  const pushkinCheck = document.querySelector('#pushkin-check');
  const priceInput = document.querySelector('#event-form [name=price]');
  function syncFree() {
    const free = freeCheck.checked;
    pushkinCheck.disabled = free;
    if (free) pushkinCheck.checked = false;
    priceInput.disabled = free;
    if (free) priceInput.value = '';
    $('#price-req').hidden = free;
  }
  freeCheck.addEventListener('change', syncFree);

  /* ── авторизация ─────────────────────────────────────── */

  document.querySelectorAll('[data-auth-tab]').forEach((tab) => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('[data-auth-tab]').forEach((t) => {
        const active = t === tab;
        t.classList.toggle('is-active', active);
        t.setAttribute('aria-selected', String(active));
      });
      $('#login-pane').hidden = tab.dataset.authTab !== 'login';
      $('#register-pane').hidden = tab.dataset.authTab !== 'register';
      $('#login-error').hidden = true;
      $('#register-error').hidden = true;
    });
  });

  async function loadVenues() {
    try {
      const data = await api('/api/org/venues');
      $('#venue-select').innerHTML = '<option value="">— выберите —</option>' + (data.venues || [])
        .map((v) => `<option value="${esc(v.id)}">${esc(v.name)}${v.address ? ' — ' + esc(v.address) : ''}</option>`).join('');
    } catch (_) { /* позже */ }
  }

  async function loadState(silent = false) {
    if (!token) { showAuth(); return; }
    try {
      showWorkspace(await api('/api/org/state', {
        method: 'POST',
        body: JSON.stringify(currentVenue ? { venue_id: currentVenue } : {}),
      }), silent);
    } catch (err) {
      if (err.status === 401) {
        token = '';
        localStorage.removeItem(KEY);
        showAuth();
      } else {
        showAuth();
        const box = $('#login-error');
        box.textContent = 'Не удалось загрузить кабинет: ' + err.message;
        box.hidden = false;
      }
    }
  }

  $('#login-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const error = $('#login-error');
    error.hidden = true;
    try {
      const data = await api('/api/org/login', {
        method: 'POST',
        body: JSON.stringify({ login: form.login.value.trim(), password: form.password.value }),
      });
      token = data.token;
      localStorage.setItem(KEY, token);
      form.reset();
      await loadState();
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
    }
  });

  $('#register-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const ok = $('#register-ok');
    const error = $('#register-error');
    ok.hidden = true;
    error.hidden = true;
    try {
      const data = await api('/api/org/register', {
        method: 'POST',
        body: JSON.stringify({
          venue_id: form.venue_id.value,
          org_name: form.org_name.value.trim(),
          contact: form.contact.value.trim(),
          login: form.login.value.trim().toLowerCase(),
          password: form.password.value,
        }),
      });
      form.reset();
      ok.textContent = data.message || 'Заявка отправлена.';
      ok.hidden = false;
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
    }
  });

  $('#btn-logout').addEventListener('click', () => {
    token = '';
    localStorage.removeItem(KEY);
    showAuth();
  });

  /* ── форма события ───────────────────────────────────── */

  function fillEventForm(item) {
    const form = $('#event-form');
    const start = new Date(item.date_start);
    form.title.value = item.title || '';
    form.date.value = Number.isNaN(start.getTime()) ? '' : start.toISOString().slice(0, 10);
    const isWork = item.time_note === 'в часы работы';
    form.workhours.checked = isWork;
    form.workhours.dispatchEvent(new Event('change'));
    form.time.value = !isWork && !Number.isNaN(start.getTime())
      ? `${String(start.getHours()).padStart(2, '0')}:${String(start.getMinutes()).padStart(2, '0')}` : '';
    const expo = !!item.date_end;
    form.is_exhibition.checked = expo;
    form.is_exhibition.dispatchEvent(new Event('change'));
    form.date_end.value = expo ? String(item.date_end).slice(0, 10) : '';
    $('#date-sep').hidden = !expo;
    form.hall.value = item.hall || '';
    form.price.value = item.price_min != null ? item.price_min : '';
    form.is_free.checked = !!item.is_free;
    form.is_pushkin.checked = (item.tags || []).includes('Пушкинская карта');
    syncFree();
    form.age_limit.value = item.age_limit || '';
    form.ticket_url.value = item.ticket_url || '';
    form.image_url.value = item.image_url || '';
    refreshPosterPreview();
    form.description.value = item.description || '';

    chosenGenres.clear();
    const list = item.genres && item.genres.length ? item.genres : (item.genre ? [item.genre] : []);
    list.forEach((g) => chosenGenres.add(g));

    let type = item.event_type || '';
    if (!type) {
      type = Object.keys(EVENT_TYPES).find((t) => EVENT_TYPES[t].some((g) => list.includes(g))) || '';
    }
    TYPE_SELECT.value = type;
    renderGenres();
    updateCompleteness();
    updateCounters();
  }

  function startEdit(id) {
    const all = [...(state.submissions || []), ...(state.rejected || []), ...(state.published || [])];
    const item = all.find((e) => e.id === id);
    if (!item) return;
    editingId = id;
    editingWhere = item.rejected_at ? 'trash' : item.status === 'draft' ? 'draft' : 'published';
    fillEventForm(item);
    $('#submit-title').textContent = editingWhere === 'published' ? 'Правка опубликованного события' : 'Правка заявки';
    $('#submit-hint').textContent = editingWhere === 'published'
      ? 'После сохранения событие уйдёт на модерацию — до подтверждения администратора оно скрыто из афиши.'
      : editingWhere === 'trash'
        ? 'Событие было отклонено. После сохранения оно снова уйдёт на модерацию.'
        : 'Заявка снова уйдёт на модерацию.';
    $('#btn-submit-event').textContent = 'Сохранить и отправить на модерацию';
    $('#btn-cancel-edit').hidden = false;
    $('#delete-row').hidden = false;
    switchSection('submit');
  }

  function stopEdit() {
    editingId = '';
    editingWhere = '';
    $('#event-form').reset();
    $('#submit-title').textContent = 'Подать событие';
    $('#submit-hint').textContent = 'Заявка уходит на модерацию. После проверки событие появится в афише и на карте.';
    $('#btn-submit-event').textContent = 'Отправить на модерацию';
    $('#btn-cancel-edit').hidden = true;
    $('#delete-row').hidden = true;
    $('#date-end-field').hidden = true;
    timeInput.disabled = false;
    posterInput.value = '';
    refreshPosterPreview();
    uploadStatus.textContent = 'JPG, PNG или WEBP до 5 МБ';
    freeCheck.checked = false;
    syncFree();
    chosenGenres.clear();
    TYPE_SELECT.value = '';
    renderGenres();
    updateCompleteness();
  }

  $('#btn-cancel-edit').addEventListener('click', () => { stopEdit(); switchSection('requests'); });

  $('#btn-delete-event').addEventListener('click', async () => {
    if (!editingId) return;
    try {
      await api('/api/org/event/delete', { method: 'POST', body: JSON.stringify({ id: editingId }) });
      stopEdit();
      await loadState();
      switchSection('requests');
    } catch (err) { alert(err.message); }
  });

  const counters = [
    ['#title-input', '#title-counter', 200],
    ['#hall-input', '#hall-counter', 60],
    ['#desc-input', '#desc-counter', 2000],
  ];

  function updateCounters() {
    counters.forEach(([inputSel, counterSel, max]) => {
      const input = document.querySelector(inputSel);
      const counter = document.querySelector(counterSel);
      if (!input || !counter) return;
      const length = input.value.length;
      counter.textContent = `${length} / ${max}`;
      counter.classList.toggle('is-near', length >= max - 10 && length < max);
      counter.classList.toggle('is-over', length >= max);
    });
  }

  function updateCompleteness() {
    const form = $('#event-form');
    const checks = [
      ['постер', !!form.image_url.value.trim()],
      ['описание', form.description.value.trim().length >= 40],
      ['ссылка на билеты', !!form.ticket_url.value.trim() || form.is_free.checked],
      ['жанр', chosenGenres.size > 0],
    ];
    $('#completeness').innerHTML = checks
      .map(([label, done]) => `<span class="${done ? 'is-done' : ''}">${done ? '✓' : '•'} ${label}</span>`)
      .join('');
  }

  document.querySelector('#event-form').addEventListener('input', () => { updateCompleteness(); updateCounters(); });
  document.querySelector('#event-form').addEventListener('change', () => { updateCompleteness(); updateCounters(); });

  $('#event-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const ok = $('#form-ok');
    ok.hidden = true;

    const exhibition = form.is_exhibition.checked;
    if (!TYPE_SELECT.value) { alert('Выберите тип мероприятия'); TYPE_SELECT.focus(); return; }
    if (!form.title.value.trim()) { alert('Укажите название'); form.title.focus(); return; }
    if (!form.date.value) { alert('Укажите дату'); form.date.focus(); return; }
    if (exhibition && !form.date_end.value) {
      alert('Укажите дату окончания выставки');
      form.date_end.focus();
      return;
    }
    if (!form.workhours.checked && !form.time.value) {
      alert('Укажите время или отметьте «В рабочее время»');
      form.time.focus();
      return;
    }
    const free = form.is_free.checked;
    if (!free && form.price.value === '') {
      alert('Укажите цену билета или отметьте «Бесплатно»');
      form.price.focus();
      return;
    }

    const time = form.workhours.checked || !form.time.value ? '10:00' : form.time.value;
    const fields = {
      title: form.title.value.trim(),
      date_start: `${form.date.value}T${time}`,
      workhours: form.workhours.checked,
      date_end: exhibition ? form.date_end.value : null,
      is_exhibition: exhibition,
      event_type: TYPE_SELECT.value,
      hall: form.hall.value.trim() || null,
      price: form.is_free.checked ? null : (form.price.value || null),
      is_free: form.is_free.checked,
      is_pushkin: form.is_free.checked ? false : form.is_pushkin.checked,
      age_limit: form.age_limit.value || null,
      genres: [...chosenGenres],
      ticket_url: form.ticket_url.value.trim() || null,
      image_url: form.image_url.value.trim() || null,
      description: form.description.value.trim() || null,
    };

    try {
      if (editingId) {
        await api('/api/org/event/save', { method: 'POST', body: JSON.stringify({ id: editingId, venue_id: currentVenue, fields }) });
        stopEdit();
      } else {
        await api('/api/org/submit', { method: 'POST', body: JSON.stringify({ venue_id: currentVenue, fields }) });
        form.reset();
        syncFree();
        posterInput.value = '';
        refreshPosterPreview();
        chosenGenres.clear();
        renderGenres();
        $('#date-end-field').hidden = true;
        timeInput.disabled = false;
      }
      ok.hidden = false;
      setTimeout(() => { ok.hidden = true; }, 4000);
      await loadState();
      updateCompleteness();
    } catch (err) { alert(err.message); }
  });

  /* ── списки: правка и удаление ───────────────────────── */

  document.querySelectorAll('#list-all, #submissions, #published').forEach((box) => {
    box.addEventListener('click', async (ev) => {
      const edit = ev.target.closest('[data-edit]');
      if (edit) { startEdit(edit.dataset.edit); return; }

      const drop = ev.target.closest('[data-drop]');
      if (!drop) return;
      try {
        await api('/api/org/event/delete', { method: 'POST', body: JSON.stringify({ id: drop.dataset.drop }) });
        stopEdit();
        await loadState();
      } catch (err) { alert(err.message); }
    });
  });

  /* ── профиль и пароль ────────────────────────────────── */

  $('#venue-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const ok = $('#venue-ok');
    ok.hidden = true;
    try {
      const data = await api('/api/org/profile', {
        method: 'POST',
        body: JSON.stringify({
          venue_id: currentVenue,
          venue: {
            name: form.name.value.trim(),
            short_name: form.short_name.value.trim(),
            address: form.address.value.trim(),
            phone: form.phone.value.trim(),
            site_url: form.site_url.value.trim(),
            hours: form.hours.value.trim(),
            office_hours: form.office_hours.value.trim(),
            description: form.description.value.trim(),
            logo_url: form.logo_url.value.trim(),
          },
        }),
      });
      if (state) state.venue = data.venue;
      $('#venue-name').textContent = data.venue.name;
      renderVenueLogo(data.venue.logo_url || '');
      form.logo_url.value = data.venue.logo_url || '';
      refreshLogoPreview();
      ok.hidden = false;
      setTimeout(() => { ok.hidden = true; }, 3000);
    } catch (err) { alert(err.message); }
  });

  $('#password-form').addEventListener('submit', async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const ok = $('#password-ok');
    const error = $('#password-error');
    ok.hidden = true;
    error.hidden = true;
    if (form.password.value !== form.repeat.value) {
      error.textContent = 'Пароли не совпадают';
      error.hidden = false;
      return;
    }
    try {
      const data = await api('/api/org/password', {
        method: 'POST',
        body: JSON.stringify({ current: form.current.value, password: form.password.value }),
      });
      token = data.token;
      localStorage.setItem(KEY, token);
      form.reset();
      ok.hidden = false;
      setTimeout(() => { ok.hidden = true; }, 3000);
    } catch (err) {
      error.textContent = err.status === 401
        ? 'Сессия истекла — войдите заново и повторите смену пароля.'
        : err.message;
      error.hidden = false;
    }
  });

  /* ── запуск ──────────────────────────────────────────── */

  // автообновление раз в 30 секунд, когда вкладка открыта
  setInterval(() => {
    if (document.hidden || !token) return;
    loadState(true).catch(() => {});
  }, 30000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && token) loadState(true).catch(() => {});
  });

  fillTypeOptions();
  renderGenres();
  syncFree();
  updateCompleteness();
  loadVenues();
  loadState();
})();
